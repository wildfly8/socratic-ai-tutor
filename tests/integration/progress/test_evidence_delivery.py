"""LRN-P1 through the application layer: the evidence consumer, the store and the child gate, with at-least-once, unordered
deliveries, crashes between statements, revocations racing the consumer and a redelivery after a purge.

The oracle is the ghost record of `AuditedUnitOfWork`: for every record a committed transaction added, what the gate said inside
that transaction. P (c) holds exactly when every stamp is `Granted` with the `core` scope.
"""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.progress.application.consumer import DeletionResult, DeliveryResult
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.word import fold
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, Crash, FaultPlan
from tests.integration.progress.harness import World, closed_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, intro, lesson, recall

EVIDENCE = "tutoring.evidence"
I = Outcome.INDEPENDENT


def applied(event_id: str, topic: str = EVIDENCE) -> ProcessedRecord:
    return ProcessedRecord(event_id, topic, Handled.APPLIED, None, LEARNER)


async def deliver(world: World, *records) -> list[DeliveryResult]:
    return [await world.consumer.handle(evidence_row(r)) for r in records]


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_delivery_is_applied_once_with_its_processed_row_in_the_same_transaction() -> None:
    async def scenario() -> None:
        world = World()
        (result,) = await deliver(world, intro("evt-1"))
        assert result == DeliveryResult(Handled.APPLIED)
        state = await world.progress()
        assert sorted(state.evidence) == ["evt-1"] and state.version == 1
        assert await world.store.processed_records() == [applied("evt-1")]
        assert world.uow.commits == 1 and world.gate.share_locks_taken == 1

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_duplicate_and_out_of_order_deliveries_leave_the_state_of_one_in_order_delivery() -> None:
    async def scenario() -> None:
        records = [intro("evt-1", 0), recall("evt-2", I, 1), recall("evt-3", I, 25, session="sess-2")]
        once, messy = World(), World()
        await deliver(once, *records)
        results = await deliver(messy, records[2], records[0], records[2], records[1], records[0], records[1], records[2])
        assert [r.handled for r in results] == [Handled.APPLIED, Handled.APPLIED, Handled.DUPLICATE, Handled.APPLIED,
                                                Handled.DUPLICATE, Handled.DUPLICATE, Handled.DUPLICATE]
        a, b = await once.progress(), await messy.progress()
        assert a.words == b.words and {k: v.evidence for k, v in a.evidence.items()} == {k: v.evidence for k, v in b.evidence.items()}
        assert b.word("item-brave") == fold(records) and oracles.j1(b)
        assert len(await messy.store.processed_records()) == 3  # one row per event, however often it came

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_an_event_id_redelivered_with_other_content_is_a_conflict_and_changes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, recall("evt-2", I, 1))
        (result,) = await deliver(world, recall("evt-2", Outcome.FAILED, 1))
        assert result.handled is Handled.CONFLICT
        assert (await world.progress()).evidence["evt-2"].evidence.outcome is I
        assert world.consumer.counts["conflict"] == 1

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
@pytest.mark.parametrize("status,reason", [
    (REVOKED, "consent_revoked"), (DELETED, "consent_deleted"), (NONE, "no_consent")])
def test_nothing_is_applied_without_active_consent_and_the_drop_is_recorded_without_the_learner(status, reason) -> None:
    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, status=status)
        (result,) = await deliver(world, intro("evt-1"))
        assert result == DeliveryResult(Handled.DROPPED, reason)
        assert (await world.progress()).version == 0 and await world.store.learner_ids() == []
        assert await world.store.processed_records() == [ProcessedRecord("evt-1", EVIDENCE, Handled.DROPPED, reason, None)]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_core_scope_is_needed() -> None:
    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, scopes=frozenset({"audio"}))
        (result,) = await deliver(world, intro("evt-1"))
        assert result == DeliveryResult(Handled.DROPPED, "core_scope_missing") and (await world.progress()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_every_delivery_asks_the_gate_again_so_a_revocation_between_deliveries_is_seen() -> None:
    async def scenario() -> None:
        world = World()
        first, second, third = intro("evt-1", 0), recall("evt-2", I, 1), recall("evt-3", I, 2)
        assert (await deliver(world, first))[0].handled is Handled.APPLIED
        await world.gate.change(LEARNER, status=REVOKED)
        assert (await deliver(world, second))[0] == DeliveryResult(Handled.DROPPED, "consent_revoked")
        await world.gate.change(LEARNER, status=GRANTED)  # re-consent: later deliveries apply again
        assert (await deliver(world, third))[0].handled is Handled.APPLIED
        assert sorted((await world.progress()).evidence) == ["evt-1", "evt-3"]
        assert world.gate.share_locks_taken == 3

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_consumer_killed_at_any_statement_leaves_nothing_and_the_redelivery_applies_once() -> None:
    async def scenario() -> None:
        for point in ("load", "save", "record_processed", "commit"):
            world = World(faults=FaultPlan({point: 1}))
            with pytest.raises(Crash):
                await world.consumer.handle(evidence_row(intro("evt-1")))
            assert (await world.progress()).version == 0 and await world.store.processed_records() == [], point
            assert world.uow.stamps == {} and world.uow.commits == 0
            (result,) = await deliver(world, intro("evt-1"))  # the relay redelivers: no crash this time
            assert result.handled is Handled.APPLIED and sorted((await world.progress()).evidence) == ["evt-1"], point
            assert await world.store.processed_records() == [applied("evt-1")]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_consumer_killed_after_the_commit_is_redelivered_a_duplicate_and_the_effect_is_still_once() -> None:
    async def scenario() -> None:
        world = World(faults=FaultPlan({"after_commit": 1}))
        with pytest.raises(Crash):
            await world.consumer.handle(evidence_row(intro("evt-1")))  # committed, but the relay was not told
        assert world.consumer.counts == {}  # nothing was counted for a delivery whose handling did not finish
        (result,) = await deliver(world, intro("evt-1"))
        assert result.handled is Handled.DUPLICATE and (await world.progress()).version == 1
        assert await world.store.processed_records() == [applied("evt-1")]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_revocation_racing_the_consumer_serializes_with_it_and_nothing_is_applied_after_it() -> None:
    async def scenario() -> None:
        for revoke_after in range(0, 5):
            world = World()
            records = [intro(f"evt-{n}", n) for n in range(4)]

            async def consume() -> None:
                for number, record in enumerate(records):
                    await world.consumer.handle(evidence_row(record))
                    await asyncio.sleep(0)

            async def revoke() -> None:
                for _ in range(revoke_after):
                    await asyncio.sleep(0)
                await world.gate.change(LEARNER, status=REVOKED)

            await asyncio.gather(consume(), revoke())
            assert all(t.consent_granted and t.consent_status == GRANTED and "core" in t.scopes for t in world.uow.stamps.values())
            applied_ids = set(world.uow.stamps)
            assert sorted((await world.progress()).evidence) == sorted(applied_ids)
            records_by_id = {r.event_id: r for r in await world.store.processed_records()}
            for record in records:
                row = records_by_id[record.event_id]
                assert (row.handled is Handled.APPLIED) == (record.event_id in applied_ids)
                assert row.reason in (None, "consent_revoked")

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_two_consumers_of_one_learner_never_lose_an_update() -> None:
    async def scenario() -> None:
        world = World()
        records = [intro("evt-1", 0), recall("evt-2", I, 1), recall("evt-3", I, 25, session="sess-2"), intro("evt-4", 2, item="item-calm")]
        await asyncio.gather(*(world.consumer.handle(evidence_row(r)) for r in records))
        state = await world.progress()
        assert sorted(state.evidence) == ["evt-1", "evt-2", "evt-3", "evt-4"] and state.version == 4 and oracles.j1(state)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_redelivery_after_a_purge_does_not_bring_the_data_back() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, intro("evt-1", 0), recall("evt-2", I, 1))
        await world.consumer.handle(closed_row(lesson("life-1")))
        await world.gate.change(LEARNER, status=DELETED)  # S4: the gate is Deleted before the purge
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.store.learner_ids() == [] and await world.store.processed_records() == []
        results = await deliver(world, intro("evt-1", 0), recall("evt-2", I, 1))  # the relay redelivers its rows
        assert [r.reason for r in results] == ["consent_deleted", "consent_deleted"]
        assert await world.store.learner_ids() == [] and (await world.progress()).version == 0
        assert all(r.learner_id is None for r in await world.store.processed_records())  # nothing about the child is written
        await world.gate.change(LEARNER, status=GRANTED)  # a deleted gate stays deleted
        assert (await deliver(world, intro("evt-1", 0)))[0].reason == "consent_deleted"

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_purge_is_refused_while_the_gate_is_not_deleted() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, intro("evt-1"))
        for status in (GRANTED, REVOKED, NONE):
            await world.gate.change(LEARNER, status=status)
            assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.NOT_DELETED
        assert (await world.progress()).version == 1  # a revoked child's data stays until deletion is requested
        assert world.consumer.counts["purge_refused"] == 3

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_deletion_is_idempotent_and_leaves_other_learners_alone() -> None:
    async def scenario() -> None:
        world = World()
        other = "child-synthetic-2"
        await world.consumer.handle(evidence_row(intro("evt-1")))
        await world.consumer.handle(evidence_row(intro("evt-9"), learner=other))
        await world.gate.change(LEARNER, status=DELETED)
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert await world.store.learner_ids() == [other] and (await world.progress(other)).version == 1
        assert world.consumer.counts["purged"] == 2

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_lesson_facts_take_the_same_road_gate_duplicates_and_all() -> None:
    async def scenario() -> None:
        world = World()
        fact = lesson("life-1", seconds=540)
        first, again = await world.consumer.handle(closed_row(fact)), await world.consumer.handle(closed_row(fact))
        assert (first.handled, again.handled) == (Handled.APPLIED, Handled.DUPLICATE)
        state = await world.progress()
        assert sorted(state.lessons) == ["life-1"] and state.version == 1
        await world.gate.change(LEARNER, status=REVOKED)
        dropped = await world.consumer.handle(closed_row(lesson("life-2")))
        assert dropped == DeliveryResult(Handled.DROPPED, "consent_revoked") and sorted((await world.progress()).lessons) == ["life-1"]
        assert {r.event_id: r.topic for r in await world.store.processed_records()} == {
            "life-1": "tutoring.lifecycle", "life-2": "tutoring.lifecycle"}

    run(scenario())
