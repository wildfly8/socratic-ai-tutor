"""The evidence consumer's edges: what it does with a delivery that is not evidence, that names no one, or that is malformed
(LRN-P1; FR-LRN-1, FR-LRN-5). Over the in-memory store with a fake gate; synthetic data only."""

from __future__ import annotations

import dataclasses

import pytest

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.application.consumer import DeletionResult, DeliveryResult
from socratic_ai_tutor.progress.application.intake import Delivery
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord, drop_reason
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED
from tests.integration.progress.harness import World, closed_row, evidence_row, run
from tests.property.progress.strategies import LEARNER, intro, lesson, recall

EVIDENCE = "tutoring.evidence"
LIFECYCLE = "tutoring.lifecycle"


def with_changes(delivery: Delivery, **changes) -> Delivery:
    return dataclasses.replace(delivery, **changes)


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_delivery_of_another_topic_is_dropped_without_a_transaction() -> None:
    async def scenario() -> None:
        world = World()
        result = await world.consumer.handle(with_changes(evidence_row(intro("evt-1")), topic="tutoring.safety"))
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
        result = await world.consumer.handle(with_changes(evidence_row(intro("evt-1")), **changes))
        assert result == DeliveryResult(Handled.DROPPED, "malformed")
        assert world.gate.share_locks_taken == 0 and await world.store.processed_records() == []
        assert world.consumer.counts == {"dropped": 1, "dropped:malformed": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_malformed_payload_is_dropped_and_recorded_with_its_learner_while_consent_is_active() -> None:
    async def scenario() -> None:
        world = World()
        row = with_changes(evidence_row(intro("evt-1")), payload={"kind": "Check", "outcome": "Correct"})
        assert await world.consumer.handle(row) == DeliveryResult(Handled.DROPPED, "malformed")
        assert await world.store.processed_records() == [ProcessedRecord("evt-1", EVIDENCE, Handled.DROPPED, "malformed", LEARNER)]
        assert (await world.progress()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_an_unknown_schema_and_an_unfinished_question_are_dropped_with_their_reasons() -> None:
    async def scenario() -> None:
        world = World()
        future = with_changes(evidence_row(intro("evt-1")), schema="QuestionResolved@v2")
        unfinished = with_changes(evidence_row(intro("evt-2")), payload={"kind": "Check", "outcome": "Unfinished", "hint": 1})
        assert (await world.consumer.handle(future)).reason == "unknown_schema"
        assert (await world.consumer.handle(unfinished)).reason == "no_evidence"
        assert {r.event_id: r.reason for r in await world.store.processed_records()} == {"evt-1": "unknown_schema", "evt-2": "no_evidence"}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_lifecycle_event_that_is_not_a_lesson_closing_is_ignored_and_not_recorded() -> None:
    async def scenario() -> None:
        world = World()
        started = Delivery(LIFECYCLE, "evt-5", LEARNER, "sess-1", "SessionStarted@v1", intro("evt-1").occurred_at, {"epoch": 1})
        result = await world.consumer.handle(started)
        assert result == DeliveryResult(Handled.IGNORED) and result.reason is None
        assert await world.store.processed_records() == [] and (await world.progress()).version == 0
        assert world.consumer.counts == {"ignored": 1}
        assert world.gate.share_locks_taken == 1  # it was read under the gate like any delivery

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_lesson_close_without_active_time_is_dropped_with_its_reason_and_applies_nothing() -> None:
    async def scenario() -> None:
        world = World()
        row = with_changes(closed_row(lesson("life-1")), payload={"status": "Completed"})
        assert await world.consumer.handle(row) == DeliveryResult(Handled.DROPPED, "missing_active_time")
        assert (await world.progress()).lessons == {}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_counts_say_how_each_delivery_ended_and_never_what_it_held() -> None:
    async def scenario() -> None:
        world = World()
        await world.consumer.handle(evidence_row(intro("evt-1")))
        await world.consumer.handle(evidence_row(intro("evt-1")))
        await world.consumer.handle(evidence_row(recall("evt-1", hours=3)))  # the id again with other content
        await world.gate.change(LEARNER, status=REVOKED)
        await world.consumer.handle(evidence_row(intro("evt-2")))
        await world.consumer.handle(evidence_row(intro("evt-3")))
        assert world.consumer.counts == {"applied": 1, "duplicate": 1, "conflict": 1, "dropped": 2, "dropped:consent_revoked": 2}
        assert world.consumer.counts is not world.consumer.counts  # a copy: the caller cannot change the consumer's counters
        world.consumer.counts["applied"] = 99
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
        await world.consumer.handle(evidence_row(intro("evt-1")))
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
