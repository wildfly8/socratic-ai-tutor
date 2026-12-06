"""The evidence consumer's edges: what it does with a delivery that is not evidence, that names no one, that is malformed, or that
credits several concepts (LRN-P1, A5; FR-LRN-1, FR-LRN-5). Over the in-memory store with a fake gate; synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, tzinfo

import pytest

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.consumer import DeletionResult, DeliveryResult, EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import Delivery
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord, drop_reason
from socratic_ai_tutor.progress.domain.concept import Articulation
from socratic_ai_tutor.progress.domain.evidence import Outcome
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, AuditedUnitOfWork, FakeGate
from tests.integration.progress.harness import World, closed_row, event_row, evidence_row, run
from tests.property.progress.strategies import LEARNER, ZONE, at, event_records, explained, independent, session_fact, supported

EVIDENCE = "tutoring.evidence"
LIFECYCLE = "tutoring.lifecycle"
TWO = ("c-modus-ponens", "c-valid-argument")


def with_changes(delivery: Delivery, **changes) -> Delivery:
    return dataclasses.replace(delivery, **changes)


class Zones:
    """A learner-zone port that remembers who it was asked about."""

    def __init__(self, zones: dict[str, tzinfo] | None = None, default: tzinfo = UTC) -> None:
        self.zones, self.default, self.asked = zones or {}, default, []

    async def zone_of(self, learner_id: str) -> tzinfo:
        self.asked.append(learner_id)
        return self.zones.get(learner_id, self.default)


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_delivery_of_another_topic_is_dropped_without_a_transaction() -> None:
    async def scenario() -> None:
        world = World()
        result = await world.consumer.handle(with_changes(evidence_row(independent("evt-1")), topic="tutoring.safety"))
        assert result == DeliveryResult(Handled.DROPPED, "unknown_topic")
        assert world.gate.share_locks_taken == 0 and world.uow.commits == 0 and await world.store.processed_records() == []
        assert world.consumer.counts == {"dropped": 1, "dropped:unknown_topic": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.parametrize("changes", [{"learner_id": "has space"}, {"learner_id": ""}, {"event_id": "has space"}, {"event_id": ""},
                                     {"learner_id": "x" * 101}])
def test_a_row_that_names_no_valid_learner_or_event_is_dropped_without_a_transaction(changes: dict) -> None:
    async def scenario() -> None:
        world = World()
        result = await world.consumer.handle(with_changes(evidence_row(independent("evt-1")), **changes))
        assert result == DeliveryResult(Handled.DROPPED, "malformed")
        assert world.gate.share_locks_taken == 0 and await world.store.processed_records() == []
        assert world.consumer.counts == {"dropped": 1, "dropped:malformed": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_malformed_payload_is_dropped_and_recorded_with_its_learner_while_consent_is_active() -> None:
    async def scenario() -> None:
        world = World()
        row = with_changes(evidence_row(independent("evt-1")), payload={"outcome": "Articulated", "evidence": "Mastered"})
        assert await world.consumer.handle(row) == DeliveryResult(Handled.DROPPED, "malformed")
        assert await world.store.processed_records() == [ProcessedRecord("evt-1", EVIDENCE, Handled.DROPPED, "malformed", LEARNER)]
        assert (await world.progress()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_an_unknown_schema_an_unfinished_question_and_a_question_without_concepts_are_dropped_with_their_reasons() -> None:
    async def scenario() -> None:
        world = World()
        withdrawn = with_changes(evidence_row(independent("evt-1")), schema="QuestionResolved@v1")
        unfinished = with_changes(evidence_row(independent("evt-2")), payload={"outcome": "Unfinished", "concepts": ["c-a"]})
        empty = evidence_row(independent("evt-3"))
        empty = with_changes(empty, payload={**empty.payload, "concepts": []})
        assert (await world.consumer.handle(withdrawn)).reason == "unknown_schema"
        assert (await world.consumer.handle(unfinished)).reason == "no_evidence"
        assert (await world.consumer.handle(empty)).reason == "no_concepts"
        assert {r.event_id: r.reason for r in await world.store.processed_records()} == {
            "evt-1": "unknown_schema", "evt-2": "no_evidence", "evt-3": "no_concepts"}
        assert (await world.progress()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.parametrize("schema", ["SessionStarted@v2", "SessionPaused@v2", "SessionResumed@v2"])
def test_a_lifecycle_event_that_is_not_a_session_closing_is_ignored_and_not_recorded(schema: str) -> None:
    async def scenario() -> None:
        zones = Zones()
        world = World(zones=zones)
        started = Delivery(LIFECYCLE, "evt-5", LEARNER, "sess-1", schema, at(0), {"epoch": 1})
        result = await world.consumer.handle(started)
        assert result == DeliveryResult(Handled.IGNORED) and result.reason is None
        assert await world.store.processed_records() == [] and (await world.progress()).version == 0
        assert world.consumer.counts == {"ignored": 1}
        assert world.gate.share_locks_taken == 1  # it was read under the gate like any delivery
        assert zones.asked == []  # and the learner's zone, which an ignored event does not need, was not read

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_session_close_without_active_time_is_dropped_with_its_reason_and_applies_nothing() -> None:
    async def scenario() -> None:
        world = World()
        row = with_changes(closed_row(session_fact("close-1")), payload={"status": "Completed"})
        assert await world.consumer.handle(row) == DeliveryResult(Handled.DROPPED, "missing_active_time")
        assert (await world.progress()).sessions == {}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_session_close_is_applied_once_and_a_second_delivery_is_a_duplicate() -> None:
    async def scenario() -> None:
        world = World()
        fact = session_fact("close-1", hours=3, seconds=600)
        assert await world.consumer.handle(closed_row(fact)) == DeliveryResult(Handled.APPLIED)
        assert await world.consumer.handle(closed_row(fact)) == DeliveryResult(Handled.DUPLICATE)
        progress = await world.progress()
        assert progress.version == 1 and [a.fact for a in progress.sessions.values()] == [fact]
        records = await world.store.processed_records()
        assert records == [ProcessedRecord("close-1", LIFECYCLE, Handled.APPLIED, None, LEARNER)]
        other = session_fact("close-1", hours=3, seconds=601)  # the same event with other content: the first record stands
        assert await world.consumer.handle(closed_row(other)) == DeliveryResult(Handled.CONFLICT)
        assert [a.fact for a in (await world.progress()).sessions.values()] == [fact]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_counts_say_how_each_delivery_ended_and_never_what_it_held() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(evidence_row(independent("evt-1")))
        await world.consumer.handle(evidence_row(independent("evt-1")))
        await world.consumer.handle(evidence_row(supported("evt-1", hours=3)))  # the id again with other content
        await world.gate.change(LEARNER, status=REVOKED)
        await world.consumer.handle(evidence_row(independent("evt-2")))
        await world.consumer.handle(evidence_row(independent("evt-3")))
        assert world.consumer.counts == {"applied": 1, "duplicate": 1, "conflict": 1, "dropped": 2, "dropped:consent_revoked": 2}
        world.consumer.counts["applied"] = 99  # a copy: the caller cannot change the consumer's counters
        assert world.consumer.counts["applied"] == 1

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_deletion_for_an_invalid_learner_is_refused_without_a_transaction() -> None:
    async def scenario() -> None:
        world = World()
        for bad in ("", "has space", "x" * 101):
            assert await world.consumer.handle_deletion(bad) is DeletionResult.INVALID
        assert world.gate.share_locks_taken == 0 and world.consumer.counts == {}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_deletion_purges_inside_the_gate_transaction_and_only_when_the_gate_says_deleted() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(evidence_row(independent("evt-1")))
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.NOT_DELETED
        assert (await world.progress()).version == 1 and world.consumer.counts["purge_refused"] == 1
        await world.gate.change(LEARNER, status=DELETED)
        before = world.gate.share_locks_taken
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        assert world.gate.share_locks_taken == before + 1 and (await world.progress()).version == 0
        assert world.consumer.counts == {"applied": 1, "purge_refused": 1, "purged": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.parametrize(("token", "reason"), [
    (GateToken(True, frozenset({"core", "audio"}), 1, consent_status=GRANTED), None),
    (GateToken(True, frozenset({"audio"}), 1, consent_status=GRANTED), "core_scope_missing"),
    (GateToken(True, frozenset(), 1, consent_status=GRANTED), "core_scope_missing"),
    (GateToken(False, frozenset(), 2, consent_status=REVOKED), "consent_revoked"),
    (GateToken(False, frozenset({"core"}), 2, consent_status=REVOKED), "consent_revoked"),  # scopes do not matter without consent
    (GateToken(False, frozenset(), 3, consent_status=DELETED), "consent_deleted"),
    (GateToken(False, frozenset(), 0, consent_status=NONE), "no_consent"),
    (GateToken(False, frozenset(), 0), "no_consent"),  # a token that says nothing of why: nothing is applied
    (GateToken(False, frozenset({"core"}), 1, consent_status="a status nobody knows"), "no_consent"),
    (GateToken(False, frozenset({"core"}), 1, consent_status=GRANTED), "no_consent"),  # `granted` that is not granted is not believed
    (GateToken(True, frozenset({"core"}), 1), None),  # a bare token (a stand-in of a test): `consent_granted` is what counts
])
def test_the_drop_reasons_of_the_gate(token: GateToken, reason: str | None) -> None:
    assert drop_reason(token) == reason


# --- an event that credits several concepts (A5) ------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.invariant("LRN-I1", "unit")
def test_an_event_that_credits_two_concepts_is_applied_for_both_with_one_processed_row() -> None:
    async def scenario() -> None:
        world = World()
        records = event_records("evt-1", Outcome.INDEPENDENT, TWO)
        assert await world.consumer.handle(event_row(records)) == DeliveryResult(Handled.APPLIED)
        progress = await world.progress()
        assert progress.version == 2 and set(progress.evidence) == {("evt-1", "c-modus-ponens"), ("evt-1", "c-valid-argument")}
        assert [a.evidence for a in progress.evidence.values()] == list(records)
        assert [a.seq for a in progress.evidence.values()] == [1, 2]  # applied one after the other: the next versions, no gap
        assert await world.store.processed_records() == [ProcessedRecord("evt-1", EVIDENCE, Handled.APPLIED, None, LEARNER)]
        assert world.consumer.counts == {"applied": 1}  # one delivery, however many records it held

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.invariant("LRN-I1", "unit")
def test_an_event_delivered_again_is_a_duplicate_for_every_record_and_changes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        row = event_row(event_records("evt-1", Outcome.SUPPORTED, TWO))
        await world.consumer.handle(row)
        before = await world.progress()
        assert await world.consumer.handle(row) == DeliveryResult(Handled.DUPLICATE)
        assert await world.progress() == before
        assert world.uow.commits == 2 and world.consumer.counts == {"applied": 1, "duplicate": 1}
        assert [r.handled for r in await world.store.processed_records()] == [Handled.APPLIED]  # an applied row is never replaced

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_an_event_that_arrives_again_with_a_new_concept_applies_the_new_record_and_leaves_the_old_one() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(event_row(event_records("evt-1", Outcome.INDEPENDENT, TWO[:1])))
        assert await world.consumer.handle(event_row(event_records("evt-1", Outcome.INDEPENDENT, TWO))) == DeliveryResult(Handled.APPLIED)
        progress = await world.progress()
        assert progress.version == 2 and [a.seq for a in progress.evidence.values()] == [1, 2]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.invariant("LRN-I1", "unit")
def test_a_conflict_in_one_record_is_the_result_of_the_event_and_the_other_record_is_still_applied() -> None:
    async def scenario() -> None:
        world = World()
        first = independent("evt-1", concept=TWO[0])
        await world.consumer.handle(evidence_row(first))
        changed = event_row([dataclasses.replace(first, outcome=Outcome.SUPPORTED), dataclasses.replace(first, concept_id=TWO[1],
                                                                                                       outcome=Outcome.SUPPORTED)])
        assert await world.consumer.handle(changed) == DeliveryResult(Handled.CONFLICT)  # a conflict is not hidden by a success
        progress = await world.progress()
        assert progress.evidence[("evt-1", TWO[0])].evidence == first  # the first record stands
        assert progress.evidence[("evt-1", TWO[1])].evidence.outcome is Outcome.SUPPORTED  # the new concept of the event is applied
        assert progress.version == 2 and world.consumer.counts == {"applied": 1, "conflict": 1}
        assert [r.handled for r in await world.store.processed_records()] == [Handled.APPLIED]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_two_events_of_a_learner_apply_in_the_order_they_arrive_with_the_next_versions() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(event_row(event_records("evt-2", Outcome.EXPLAINED, TWO, hours=2)))
        await world.consumer.handle(evidence_row(independent("evt-1", 1)))
        progress = await world.progress()
        assert {key: a.seq for key, a in progress.evidence.items()} == {
            ("evt-2", TWO[0]): 1, ("evt-2", TWO[1]): 2, ("evt-1", "c-modus-ponens"): 3}
        # the late record (hour 1) took its place before the explanation (hour 2): the fold is in canonical order, whatever the arrival
        snapshot = progress.concept("c-modus-ponens")
        assert (snapshot.box, snapshot.last_articulation, snapshot.last_key) == (1, Articulation.EXPLAINED, (at(2), "evt-2", "c-modus-ponens"))

    run(scenario())


# --- the learner's zone -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_local_day_is_the_day_in_the_zone_the_port_gives_for_that_learner() -> None:
    async def scenario() -> None:
        zones = Zones({"learner-west": ZONE}, default=UTC)  # 21:30 on the 17th in the west, 05:30 on the 18th in UTC
        world = World(zones=zones)
        record = independent("evt-1", hours=-2.5)  # 05:30 UTC on the 18th (BASE is 08:00 UTC)
        await world.consumer.handle(evidence_row(record, learner="learner-west"))
        await world.consumer.handle(with_changes(evidence_row(record), event_id="evt-2"))
        west = (await world.progress("learner-west")).evidence[("evt-1", record.concept_id)].evidence
        other = (await world.progress()).evidence[("evt-2", record.concept_id)].evidence
        assert (west.local_day, other.local_day) == (date(2027, 1, 17), date(2027, 1, 18))
        assert zones.asked == ["learner-west", LEARNER]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_zone_is_asked_for_each_delivery_that_is_decoded_and_for_no_other() -> None:
    async def scenario() -> None:
        zones = Zones()
        world = World(zones=zones)
        await world.consumer.handle(evidence_row(independent("evt-1")))
        await world.consumer.handle(closed_row(session_fact("close-1")))
        assert zones.asked == [LEARNER, LEARNER]
        await world.consumer.handle(with_changes(evidence_row(independent("evt-2")), topic="tutoring.safety"))
        await world.consumer.handle(with_changes(evidence_row(independent("evt-3")), learner_id=""))
        await world.gate.change(LEARNER, status=REVOKED)  # a learner whose consent is not active: nothing about them is read
        await world.consumer.handle(evidence_row(independent("evt-4")))
        assert zones.asked == [LEARNER, LEARNER]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_default_zone_is_utc() -> None:
    async def scenario() -> None:
        gate = FakeGate()
        store = InMemoryProgressStore(gate)
        consumer = EvidenceConsumer(AuditedUnitOfWork(store))
        late = independent("evt-1", hours=-0.5)  # 07:30 UTC: still the day before in the test zone, the 18th in UTC
        await consumer.handle(evidence_row(late))
        async with store.begin(LEARNER, read_only=True) as tx:
            assert (await tx.load()).evidence[("evt-1", late.concept_id)].evidence.local_day == date(2027, 1, 18)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_zone_port_that_fails_commits_nothing_and_the_delivery_can_be_retried() -> None:
    class Broken:
        calls = 0

        async def zone_of(self, learner_id: str) -> tzinfo:
            Broken.calls += 1
            raise RuntimeError("the zone port is down")

    async def scenario() -> None:
        world = World(zones=Broken())
        with pytest.raises(RuntimeError, match="^the zone port is down$"):
            await world.consumer.handle(evidence_row(independent("evt-1")))
        assert world.uow.commits == 0 and await world.store.processed_records() == [] and (await world.progress()).version == 0
        assert world.consumer.counts == {}  # nothing is counted that did not commit

    run(scenario())


def test_a_stamp_is_kept_for_every_record_the_event_added_with_the_gate_as_it_was_read() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(event_row(event_records("evt-1", Outcome.INDEPENDENT, TWO)))
        await world.consumer.handle(closed_row(session_fact("close-1")))
        assert set(world.uow.stamps) == {("evidence", "evt-1", TWO[0]), ("evidence", "evt-1", TWO[1]), ("session", "close-1")}
        assert all(token.consent_granted and "core" in token.scopes for token in world.uow.stamps.values())

    run(scenario())


def test_the_explained_row_published_by_the_harness_decodes_to_the_record_it_was_made_from() -> None:
    async def scenario() -> None:
        world = World()
        record = explained("evt-1", 4)
        await world.consumer.handle(evidence_row(record))
        assert (await world.progress()).evidence[("evt-1", record.concept_id)].evidence == record

    run(scenario())
