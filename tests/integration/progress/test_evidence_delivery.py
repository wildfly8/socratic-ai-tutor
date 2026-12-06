"""LRN-P1 through the application layer: the evidence consumer, the store and the learner gate, with at-least-once, unordered
deliveries, crashes between statements and between the records of one event, revocations racing the consumer and a redelivery after
a purge. Synthetic data only.

The oracle is the ghost record of `AuditedUnitOfWork`: for every record a committed transaction added, what the gate said inside that
transaction. P (c) holds exactly when every stamp is `Granted` with the `core` scope.
"""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.progress.application.consumer import DeletionResult, DeliveryResult
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord
from socratic_ai_tutor.progress.domain.concept import fold
from socratic_ai_tutor.progress.domain.evidence import Outcome, SessionFact
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, Crash, FaultPlan
from tests.integration.progress.harness import World, closed_row, event_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, event_records, independent, session_fact, supported

EVIDENCE, LIFECYCLE = "tutoring.evidence", "tutoring.lifecycle"
CONCEPT = "c-modus-ponens"
THREE = ("c-modus-ponens", "c-valid-argument", "c-fallacy")


def applied(event_id: str, topic: str = EVIDENCE) -> ProcessedRecord:
    return ProcessedRecord(event_id, topic, Handled.APPLIED, None, LEARNER)


def row_of(record):
    """The outbox row of an evidence record, of an event (a tuple of records), or of a session fact."""
    if isinstance(record, SessionFact):
        return closed_row(record)
    return event_row(list(record)) if isinstance(record, tuple) else evidence_row(record)


async def deliver(world: World, *records) -> list[DeliveryResult]:
    return [await world.consumer.handle(row_of(r)) for r in records]


def keys(progress) -> list[tuple[str, str]]:
    return sorted(progress.evidence)


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_delivery_is_applied_once_with_its_processed_row_in_the_same_transaction() -> None:
    async def scenario() -> None:
        world = World()
        (result,) = await deliver(world, independent("evt-1"))
        assert result == DeliveryResult(Handled.APPLIED)
        state = await world.progress()
        assert keys(state) == [("evt-1", CONCEPT)] and state.version == 1
        assert await world.store.processed_records() == [applied("evt-1")]
        assert world.uow.commits == 1 and world.gate.share_locks_taken == 1

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_duplicate_and_out_of_order_deliveries_leave_the_state_of_one_in_order_delivery() -> None:
    async def scenario() -> None:
        records = [supported("evt-1", 0), independent("evt-2", 1), independent("evt-3", 25, session="sess-2")]
        once, messy = World(), World()
        await deliver(once, *records)
        results = await deliver(messy, records[2], records[0], records[2], records[1], records[0], records[1], records[2])
        assert [r.handled for r in results] == [Handled.APPLIED, Handled.APPLIED, Handled.DUPLICATE, Handled.APPLIED,
                                                Handled.DUPLICATE, Handled.DUPLICATE, Handled.DUPLICATE]
        a, b = await once.progress(), await messy.progress()
        assert a.concepts == b.concepts and {k: v.evidence for k, v in a.evidence.items()} == {k: v.evidence for k, v in b.evidence.items()}
        assert b.concept(CONCEPT) == fold(records) and oracles.j1(b)
        assert len(await messy.store.processed_records()) == 3  # one row per event, however often it came

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_an_event_id_redelivered_with_other_content_is_a_conflict_and_changes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, independent("evt-2", 1))
        (result,) = await deliver(world, supported("evt-2", 1))
        assert result.handled is Handled.CONFLICT
        assert (await world.progress()).evidence[("evt-2", CONCEPT)].evidence.outcome is Outcome.INDEPENDENT
        assert world.consumer.counts["conflict"] == 1
        assert await world.store.processed_records() == [applied("evt-2")]  # the applied row stands: the conflict does not replace it

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
@pytest.mark.parametrize(("status", "reason"), [(REVOKED, "consent_revoked"), (DELETED, "consent_deleted"), (NONE, "no_consent")])
def test_nothing_is_applied_without_active_consent_and_the_drop_is_recorded_without_the_learner(status: str, reason: str) -> None:
    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, status=status)
        (result,) = await deliver(world, independent("evt-1"), )
        assert result == DeliveryResult(Handled.DROPPED, reason)
        assert (await world.progress()).version == 0 and await world.store.learner_ids() == []
        assert await world.store.processed_records() == [ProcessedRecord("evt-1", EVIDENCE, Handled.DROPPED, reason, None)]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_core_scope_is_needed() -> None:
    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, scopes=frozenset({"audio"}))
        (result,) = await deliver(world, independent("evt-1"))
        assert result == DeliveryResult(Handled.DROPPED, "core_scope_missing") and (await world.progress()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_every_delivery_asks_the_gate_again_so_a_revocation_between_deliveries_is_seen() -> None:
    async def scenario() -> None:
        world = World()
        first, second, third = independent("evt-1", 0), supported("evt-2", 1), independent("evt-3", 2)
        assert (await deliver(world, first))[0].handled is Handled.APPLIED
        await world.gate.change(LEARNER, status=REVOKED)
        assert (await deliver(world, second))[0] == DeliveryResult(Handled.DROPPED, "consent_revoked")
        await world.gate.change(LEARNER, status=GRANTED)  # re-consent: later deliveries apply again
        assert (await deliver(world, third))[0].handled is Handled.APPLIED
        assert keys(await world.progress()) == [("evt-1", CONCEPT), ("evt-3", CONCEPT)]
        assert world.gate.share_locks_taken == 3

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_an_event_dropped_for_lack_of_consent_and_delivered_again_under_a_new_consent_ends_up_applied() -> None:
    async def scenario() -> None:
        world = World()
        record = independent("evt-1")
        await world.gate.change(LEARNER, status=REVOKED)
        await deliver(world, record)
        await world.gate.change(LEARNER, status=GRANTED)
        assert (await deliver(world, record))[0].handled is Handled.APPLIED  # the relay retries a row it had not finished
        assert await world.store.processed_records() == [applied("evt-1")] and keys(await world.progress()) == [("evt-1", CONCEPT)]
        await world.gate.change(LEARNER, status=REVOKED)
        await deliver(world, record)  # and a later drop of the same event does not replace the applied row
        assert await world.store.processed_records() == [applied("evt-1")]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_consumer_killed_at_any_statement_leaves_nothing_and_the_redelivery_applies_once() -> None:
    async def scenario() -> None:
        for point in ("load", "save", "record", "record_processed", "commit"):
            world = World(faults=FaultPlan({point: 1}))
            with pytest.raises(Crash):
                await world.consumer.handle(evidence_row(independent("evt-1")))
            assert (await world.progress()).version == 0 and await world.store.processed_records() == [], point
            assert world.uow.stamps == {} and world.uow.commits == 0
            (result,) = await deliver(world, independent("evt-1"))  # the relay redelivers: no crash this time
            assert result.handled is Handled.APPLIED and keys(await world.progress()) == [("evt-1", CONCEPT)], point
            assert await world.store.processed_records() == [applied("evt-1")]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_an_event_that_credits_several_concepts_takes_effect_wholly_or_not_at_all_whichever_record_the_consumer_dies_at() -> None:
    """A5: the records of one event are one transaction with the event's processed row, so a consumer killed between two of them
    commits none of them, and the redelivery applies all three, once."""

    async def scenario() -> None:
        for point, number in (("record", 1), ("record", 2), ("record", 3), ("save", 1), ("record_processed", 1), ("commit", 1)):
            world = World(faults=FaultPlan({point: number}))
            event = event_records("evt-1", Outcome.INDEPENDENT, THREE)
            with pytest.raises(Crash):
                await world.consumer.handle(row_of(event))
            state = await world.progress()
            assert state.evidence == {} and state.concepts == {} and state.version == 0, (point, number)
            assert await world.store.processed_records() == [] and world.uow.stamps == {}, (point, number)
            (result,) = await deliver(world, event)
            assert result.handled is Handled.APPLIED
            state = await world.progress()
            assert keys(state) == sorted(("evt-1", c) for c in THREE) and state.version == 3 and oracles.j1(state), (point, number)
            assert await world.store.processed_records() == [applied("evt-1")]
            assert (await deliver(world, event))[0].handled is Handled.DUPLICATE and (await world.progress()).version == 3

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_consumer_killed_after_the_commit_is_redelivered_a_duplicate_and_the_effect_is_still_once() -> None:
    async def scenario() -> None:
        world = World(faults=FaultPlan({"after_commit": 1}))
        event = event_records("evt-1", Outcome.SUPPORTED, THREE[:2])
        with pytest.raises(Crash):
            await world.consumer.handle(row_of(event))  # committed, but the relay was not told
        assert world.consumer.counts == {}  # nothing was counted for a delivery whose handling did not finish
        (result,) = await deliver(world, event)
        assert result.handled is Handled.DUPLICATE and (await world.progress()).version == 2
        assert await world.store.processed_records() == [applied("evt-1")]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_revocation_racing_the_consumer_serializes_with_it_and_nothing_is_applied_after_it() -> None:
    async def scenario() -> None:
        for revoke_after in range(5):
            world = World()
            events = [event_records(f"evt-{n}", Outcome.INDEPENDENT, THREE[:2], hours=n) for n in range(4)]

            async def consume(world=world, events=events) -> None:
                for event in events:
                    await world.consumer.handle(row_of(event))
                    await asyncio.sleep(0)

            async def revoke(world=world, revoke_after=revoke_after) -> None:
                for _ in range(revoke_after):
                    await asyncio.sleep(0)
                await world.gate.change(LEARNER, status=REVOKED)

            await asyncio.gather(consume(), revoke())
            assert all(t.consent_granted and t.consent_status == GRANTED and "core" in t.scopes for t in world.uow.stamps.values())
            stored = {event_id for event_id, _ in (await world.progress()).evidence}
            stamped = {key[1] for key in world.uow.stamps if key[0] == "evidence"}
            assert stored == stamped  # every record applied was stamped with active consent, in the transaction that applied it
            processed = {r.event_id: r for r in await world.store.processed_records()}
            for event in events:
                row = processed[event[0].event_id]
                assert (row.handled is Handled.APPLIED) == (event[0].event_id in stored)
                assert row.reason in (None, "consent_revoked")
            for event_id in stored:  # an event is applied with all of its records
                assert {c for e, c in (await world.progress()).evidence if e == event_id} == set(THREE[:2])

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_two_consumers_of_one_learner_never_lose_an_update() -> None:
    async def scenario() -> None:
        world = World()
        records = [independent("evt-1", 0), supported("evt-2", 1), independent("evt-3", 25, session="sess-2"),
                   independent("evt-4", 2, concept="c-valid-argument")]
        await asyncio.gather(*(world.consumer.handle(evidence_row(r)) for r in records))
        state = await world.progress()
        assert [e for e, _ in keys(state)] == ["evt-1", "evt-2", "evt-3", "evt-4"] and state.version == 4 and oracles.j1(state)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_redelivery_after_a_purge_does_not_bring_the_data_back() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, independent("evt-1", 0), supported("evt-2", 1), session_fact("close-1"))
        await world.gate.change(LEARNER, status=DELETED)  # S4: the gate is Deleted before the purge
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.store.learner_ids() == [] and await world.store.processed_records() == []
        results = await deliver(world, independent("evt-1", 0), supported("evt-2", 1))  # the relay redelivers its rows
        assert [r.reason for r in results] == ["consent_deleted", "consent_deleted"]
        assert await world.store.learner_ids() == [] and (await world.progress()).version == 0
        assert all(r.learner_id is None for r in await world.store.processed_records())  # nothing about the learner is written
        await world.gate.change(LEARNER, status=GRANTED)  # a deleted gate stays deleted
        assert (await deliver(world, independent("evt-1", 0)))[0].reason == "consent_deleted"

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_purge_is_refused_while_the_gate_is_not_deleted() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, independent("evt-1"))
        for status in (GRANTED, REVOKED, NONE):
            await world.gate.change(LEARNER, status=status)
            assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.NOT_DELETED
        assert (await world.progress()).version == 1  # a revoked learner's data stays until deletion is requested
        assert world.consumer.counts["purge_refused"] == 3

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_deletion_is_idempotent_and_leaves_other_learners_alone() -> None:
    async def scenario() -> None:
        world = World()
        other = "learner-synthetic-2"
        await world.consumer.handle(evidence_row(independent("evt-1")))
        await world.consumer.handle(evidence_row(independent("evt-9"), learner=other))
        await world.gate.change(LEARNER, status=DELETED)
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.store.learner_ids() == [other] and (await world.progress(other)).version == 1
        assert world.consumer.counts["purged"] == 2

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_session_facts_take_the_same_road_gate_duplicates_and_all() -> None:
    async def scenario() -> None:
        world = World()
        fact = session_fact("close-1", seconds=540)
        first, again = await world.consumer.handle(closed_row(fact)), await world.consumer.handle(closed_row(fact))
        assert (first.handled, again.handled) == (Handled.APPLIED, Handled.DUPLICATE)
        state = await world.progress()
        assert sorted(state.sessions) == ["close-1"] and state.version == 1
        await world.gate.change(LEARNER, status=REVOKED)
        dropped = await world.consumer.handle(closed_row(session_fact("close-2")))
        assert dropped == DeliveryResult(Handled.DROPPED, "consent_revoked") and sorted((await world.progress()).sessions) == ["close-1"]
        assert {r.event_id: r.topic for r in await world.store.processed_records()} == {"close-1": LIFECYCLE, "close-2": LIFECYCLE}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_lifecycle_events_that_are_not_closes_are_ignored_and_leave_no_trace_of_the_learner() -> None:
    async def scenario() -> None:
        world = World()
        from socratic_ai_tutor.progress.application.intake import Delivery
        started = Delivery(LIFECYCLE, "life-1", LEARNER, "sess-1", "SessionStarted@v2", session_fact().closed_at, {"plan": "p"})
        assert (await world.consumer.handle(started)).handled is Handled.IGNORED
        assert (await world.progress()).version == 0 and await world.store.processed_records() == []  # an ignored event is not recorded
        await world.gate.change(LEARNER, status=REVOKED)
        dropped = await world.consumer.handle(started)  # the consent decides first: without it nothing is read
        assert dropped == DeliveryResult(Handled.DROPPED, "consent_revoked")

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_delivery_that_names_no_learner_or_no_event_does_not_open_a_transaction() -> None:
    async def scenario() -> None:
        world = World()
        good = evidence_row(independent("evt-1"))
        from dataclasses import replace
        for bad in (replace(good, learner_id="has space"), replace(good, event_id=""), replace(good, topic="tutoring.other")):
            result = await world.consumer.handle(bad)
            assert result.handled is Handled.DROPPED and result.reason in ("malformed", "unknown_topic")
        assert world.uow.commits == 0 and world.gate.share_locks_taken == 0 and await world.store.processed_records() == []

    run(scenario())


def test_the_records_of_one_event_are_applied_each_with_its_own_version_in_the_order_of_the_published_concepts() -> None:
    async def scenario() -> None:
        world = World()
        event = event_records("evt-1", Outcome.INDEPENDENT, THREE)
        await deliver(world, event)
        state = await world.progress()
        assert sorted(a.seq for a in state.evidence.values()) == [1, 2, 3]
        assert [concept for (_, concept), a in sorted(state.evidence.items(), key=lambda item: item[1].seq)] == list(THREE)

    run(scenario())
