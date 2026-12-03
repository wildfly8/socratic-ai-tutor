"""Decide in the transaction (TUT-D13, TUT-D3, FAM-D3; A1, A2; TUT-P2 S-P2.2, S-P2.3; TUT-P1 S-P1.3; SAF-P1 S1, S4; LRN-P1) over the
in-memory store and the fake child gate: what the committer does that the aggregate does not."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.safety.contracts import BlockRefused, Escalation
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.memory import MemoryStore
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.committer import SessionCommitter, outbox_payload
from socratic_ai_tutor.tutoring.application.ports import StoreBusy, StoreConflict
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    MoveType,
    PauseReason,
    PauseSession,
    RecordResponse,
    ResponseMeta,
    StartSession,
    Status,
    rehydrate,
)
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeChildGate, FakeEscalationRecording
from tests.fixtures.tutoring.lesson import BASE, CONSENT_EPOCH, LEARNER, PLAN_REF, SESSION, TEXTS, at, brave_plan, verdict
from tests.fixtures.tutoring.world import SCOPE

START = ids.start_id(SESSION)


class Rig:
    """The committer over a store and a gate that granted the lesson its lease at the consent epoch it starts under."""

    def __init__(self, *, interleave=None, attempts: int = 5) -> None:
        self.store, self.gate = MemoryStore(), FakeChildGate()
        self.escalations = FakeEscalationRecording(self.gate)
        self.committer = SessionCommitter(self.store, self.gate, self.escalations, SequentialIds("evt"), attempts=attempts, interleave=interleave)
        self.tick = 0

    def start(self) -> None:
        with self.store.begin(SCOPE) as t:
            grant = self.gate.acquire_for_start(t.tx, LEARNER, SESSION, 720)
            assert not isinstance(grant, GateRefusal)
            command = StartSession(START, 1, at(0), SESSION, LEARNER, PLAN_REF, brave_plan(), grant.consent_epoch)
            result = self.committer.run(t, SCOPE, SESSION, command)
            assert result.ok and not result.adopted

    def move(self, move: MoveType, step: int | None, level: int | None = None, *, cause: str = START):
        text = TEXTS[(step, move, level)]
        self.tick += 2
        return self.committer.execute(SCOPE, SESSION, CommitMove(ids.move_id(SESSION, cause), 1, at(self.tick), move, text,
                                                                 verdict(text, "Preapproved")))

    def response(self, text: str, classification: Classification, pid: str, *, number: int = 1, meta: ResponseMeta | None = None):
        self.tick += 2
        return self.committer.execute(SCOPE, SESSION, RecordResponse(
            ids.response_id(SESSION, f"u-{number}"), 1, at(self.tick), pid, RedactedText(text), classification, None, meta or ResponseMeta()))

    def state(self):
        return rehydrate(s.event for s in self.store.read(SCOPE, SESSION))


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_command_is_decided_appended_and_its_events_come_back_stored_with_ids_and_versions() -> None:
    rig = Rig()
    rig.start()
    result = rig.move(MoveType.NARRATE, 0)
    assert result.ok and not result.adopted
    [stored] = result.events
    assert (stored.version, stored.event_id, stored.session_id) == (2, "evt-2", SESSION)
    assert result.state is not None and result.state.version == 2 and result.state.cursor == 1
    assert [s.version for s in rig.store.read(SCOPE, SESSION)] == [1, 2]


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_command_id_applied_twice_is_adopted_with_the_first_events_and_writes_nothing() -> None:
    """S-P2.2: the first writer wins; whoever asks again gets what was stored under the id, text and event id included."""
    rig = Rig()
    rig.start()
    first = rig.move(MoveType.NARRATE, 0)
    commits = rig.store.commits
    text = "Another text for the same command."
    again = rig.committer.execute(SCOPE, SESSION, CommitMove(ids.move_id(SESSION, START), 1, at(99), MoveType.NARRATE, text, verdict(text)))
    assert again.ok and again.adopted
    assert again.events == first.events and again.events[0].event.text == TEXTS[(0, MoveType.NARRATE, None)]  # type: ignore[union-attr]
    assert rig.store.commits == commits and len(rig.store.read(SCOPE, SESSION)) == 2


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_rejection_is_the_domains_and_writes_nothing() -> None:
    rig = Rig()
    rig.start()
    result = rig.move(MoveType.WRAP_UP, None)  # not in the envelope: the story is due
    assert result.rejection is not None and result.rejection.code == "move_not_allowed" and result.events == () and not result.ok
    assert len(rig.store.read(SCOPE, SESSION)) == 1 and rig.committer.execute(SCOPE, "nobody", PauseSession(
        "c-1", 1, at(1), PauseReason.DISCONNECTED)).rejection.code == "unknown_session"  # type: ignore[union-attr]


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_stream_that_moves_between_the_read_and_the_write_is_decided_again_on_fresh_state() -> None:
    """S-P2.3: a conflicting writer (a stuck worker and its replacement) is retried on the state as it now is."""
    holder: list[Rig] = []

    def concurrent_writer() -> None:  # commits the very same command first, behind the committer's back
        rig = holder[0]
        text = TEXTS[(0, MoveType.NARRATE, None)]
        with rig.store.begin(SCOPE) as t:
            rig.committer.run(t, SCOPE, SESSION, CommitMove(ids.move_id(SESSION, START), 1, at(50), MoveType.NARRATE, text, verdict(text)))

    rig = Rig()
    holder.append(rig)
    rig.start()
    rig.committer._interleave = concurrent_writer  # armed for the next command: it is a test's concurrent writer
    result = rig.move(MoveType.NARRATE, 0)
    assert result.ok and result.adopted  # the retry found the id applied and adopted the other writer's event
    assert len(rig.store.read(SCOPE, SESSION)) == 2 and result.events[0].event.at == at(50)


@pytest.mark.invariant("TUT-P2", "unit")
def test_writers_that_never_stop_conflicting_end_in_store_busy_after_the_allowed_attempts() -> None:
    attempts: list[int] = []

    class AlwaysConflicting(MemoryStore):
        def begin(self, scope):  # type: ignore[no-untyped-def]
            attempts.append(1)
            raise StoreConflict("another writer got in first")

    committer = SessionCommitter(AlwaysConflicting(), FakeChildGate(), FakeEscalationRecording(FakeChildGate()), SequentialIds("evt"), attempts=3)
    with pytest.raises(StoreBusy, match="^no commit within the attempts$"):
        committer.execute(SCOPE, SESSION, PauseSession("c-1", 1, at(1), PauseReason.DISCONNECTED))
    assert len(attempts) == 3
    with pytest.raises(ValueError, match="^a command is tried at least once$"):
        SessionCommitter(MemoryStore(), FakeChildGate(), FakeEscalationRecording(FakeChildGate()), SequentialIds("evt"), attempts=0)


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_child_gate_speaks_first_for_a_lessons_writes_and_a_refusal_writes_nothing() -> None:
    rig = Rig()
    rig.start()
    rig.gate.revoke_consent(LEARNER)
    result = rig.move(MoveType.NARRATE, 0)
    assert result.refusal == GateRefusal("consent-not-granted") and result.rejection is None and not result.ok and result.events == ()
    assert len(rig.store.read(SCOPE, SESSION)) == 1 and ("commit_refused", LEARNER, "consent-not-granted") in rig.gate.log
    again = rig.committer.execute(SCOPE, SESSION, CommitMove(ids.move_id(SESSION, START), 1, at(9), MoveType.NARRATE, "x y", verdict("x y")))
    assert again.refusal is not None  # a lesson whose consent changed is refused whatever the command (FAM-P1)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_duplicate_is_adopted_without_asking_the_gate_and_an_end_is_accepted_whatever_the_consent() -> None:
    rig = Rig()
    rig.start()
    rig.move(MoveType.NARRATE, 0)
    rig.gate.revoke_consent(LEARNER)
    text = TEXTS[(0, MoveType.NARRATE, None)]
    adopted = rig.committer.execute(SCOPE, SESSION, CommitMove(ids.move_id(SESSION, START), 1, at(9), MoveType.NARRATE, text, verdict(text)))
    assert adopted.ok and adopted.adopted  # no write, so nothing for the gate to refuse
    ended = rig.committer.execute(SCOPE, SESSION, EndSession(ids.end_id(SESSION, "ConsentRevoked"), 1, at(60), EndReason.CONSENT_REVOKED))
    assert ended.ok and rig.state().status is Status.ENDED  # type: ignore[union-attr]
    assert ("released", LEARNER, "60") in rig.gate.log  # the lease is released with the seconds the lesson was active


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_start_is_not_checked_by_the_gate_the_caller_holds_the_grant() -> None:
    rig = Rig()
    rig.start()  # `acquire_for_start` is the only gate call of a start
    assert [kind for kind, *_ in rig.gate.log] == ["start_granted"]
    assert rig.state().epoch == 1 and rig.state().consent_epoch_at_start == CONSENT_EPOCH - 2  # type: ignore[union-attr]  (the fake gate's epoch)


@pytest.mark.invariant("TUT-P1", "unit")
def test_an_unsafe_response_sets_the_safety_block_and_writes_its_row_in_its_own_transaction() -> None:
    """SAF-P1 S1, S4: the event, the block and the `tutoring.safety` row commit together."""
    rig = Rig()
    rig.start()
    rig.move(MoveType.NARRATE, 0)
    ask = rig.move(MoveType.ASK, 1, cause="c-ask")
    pid = ask.events[0].event.pid  # type: ignore[union-attr]
    meta = ResponseMeta(0.9, None, None, None, False, "verdict-in-1", "disclosure_of_harm")
    result = rig.response("my dad hit me", Classification.UNSAFE, pid, meta=meta)
    assert result.ok
    unsafe_event_id = result.events[0].event_id
    assert rig.gate.gate(LEARNER).blocks == frozenset({unsafe_event_id})
    topics = [row.topic for row in rig.store.outbox]
    assert topics.count("tutoring.safety") == 1
    row = next(r for r in rig.store.outbox if r.topic == "tutoring.safety")
    assert row.payload == {"session_id": SESSION, "learner_id": LEARNER, "event_id": unsafe_event_id,
                           "input_verdict_ref": {"id": "verdict-in-1"}, "category": "disclosure_of_harm"}
    assert rig.escalations.recorded == [Escalation(SESSION, LEARNER, unsafe_event_id, "verdict-in-1", rig.escalations.recorded[0].category)]


@pytest.mark.parametrize("meta", [ResponseMeta(0.9), ResponseMeta(0.9, input_verdict_ref="verdict-in-1"), ResponseMeta(0.9, category="distress"),
                                  ResponseMeta(0.9, input_verdict_ref="verdict-in-1", category="not-a-category")])
def test_an_unsafe_response_that_names_no_verdict_or_category_does_not_commit(meta: ResponseMeta) -> None:
    rig = Rig()
    rig.start()
    rig.move(MoveType.NARRATE, 0)
    ask = rig.move(MoveType.ASK, 1, cause="c-ask")
    result = rig.response("my dad hit me", Classification.UNSAFE, ask.events[0].event.pid, meta=meta)  # type: ignore[union-attr]
    assert result.refusal == GateRefusal("invalid-request") and result.events == ()
    assert len(rig.store.read(SCOPE, SESSION)) == 3 and rig.gate.gate(LEARNER).blocks == frozenset()


def test_a_gate_that_refuses_the_block_stops_the_commit_and_writes_no_row() -> None:
    rig = Rig()
    rig.start()
    rig.move(MoveType.NARRATE, 0)
    ask = rig.move(MoveType.ASK, 1, cause="c-ask")

    class Refusing:
        def record(self, tx, escalation) -> None:  # type: ignore[no-untyped-def]
            raise BlockRefused("unknown-child")

    rig.committer._escalations = Refusing()  # type: ignore[assignment]
    meta = ResponseMeta(0.9, input_verdict_ref="verdict-in-1", category="distress")
    result = rig.response("i am sad", Classification.UNSAFE, ask.events[0].event.pid, meta=meta)  # type: ignore[union-attr]
    assert result.refusal == GateRefusal("unknown-child") and result.events == ()
    assert len(rig.store.read(SCOPE, SESSION)) == 3 and [r.topic for r in rig.store.outbox] == ["tutoring.lifecycle"]


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_closing_command_releases_the_lease_with_the_active_seconds_and_a_refusal_rolls_the_close_back() -> None:
    rig = Rig()
    rig.start()
    rig.tick = 100
    ended = rig.committer.execute(SCOPE, SESSION, EndSession("end-1", 1, at(300), EndReason.GUARDIAN_STOPPED))
    assert ended.ok and ("released", LEARNER, "300") in rig.gate.log and rig.gate.gate(LEARNER).lease is None
    refusing = Rig()
    refusing.start()

    class NoRelease(FakeChildGate):
        def release(self, tx, child_id, session_id, used_s):  # type: ignore[no-untyped-def]
            return GateRefusal("unknown-child")

    refusing.committer._gate = NoRelease()
    result = refusing.committer.execute(SCOPE, SESSION, EndSession("end-1", 1, at(300), EndReason.GUARDIAN_STOPPED))
    assert result.refusal == GateRefusal("unknown-child") and refusing.state().status is Status.ACTIVE  # type: ignore[union-attr]


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_outbox_carries_the_envelope_the_learner_and_the_published_payload_of_the_evidence_and_the_lifecycle() -> None:
    rig = Rig()
    rig.start()
    rig.move(MoveType.NARRATE, 0)
    ask = rig.move(MoveType.ASK, 1, cause="c-ask")
    rig.response("brave", Classification.CORRECT, ask.events[0].event.pid)  # type: ignore[union-attr]
    # grade is exactly for Correct: the command above lacked it, so it was rejected; send a graded one
    pid = ask.events[0].event.pid  # type: ignore[union-attr]
    rig.tick += 2
    graded = rig.committer.execute(SCOPE, SESSION, RecordResponse(ids.response_id(SESSION, "u-2"), 1, at(rig.tick), pid, RedactedText("brave"),
                                                                  Classification.CORRECT, _confident(), ResponseMeta(0.9)))
    assert graded.ok
    rig.tick += 2
    text = TEXTS[(1, MoveType.CONFIRM, None)]
    confirmed = rig.committer.execute(SCOPE, SESSION, CommitMove(ids.move_id(SESSION, graded.events[0].event.cmd_id), 1, at(rig.tick),  # type: ignore[union-attr]
                                                                 MoveType.CONFIRM, text, verdict(text, "Preapproved")))
    assert confirmed.ok
    rows = rig.store.outbox
    assert [r.topic for r in rows] == ["tutoring.lifecycle", "tutoring.evidence"]
    evidence = rows[1].payload
    resolved = confirmed.events[1]
    assert set(evidence) == {"event_id", "session_id", "learner_id", "schema", "at", "payload"}
    assert (evidence["event_id"], evidence["session_id"], evidence["learner_id"], evidence["schema"]) == (
        resolved.event_id, SESSION, LEARNER, "QuestionResolved@v1")
    assert evidence["payload"]["outcome"] == "Correct" and evidence["payload"]["grade"] == "Confident" and evidence["payload"]["kind"] == "Elicit"
    assert evidence["at"] == resolved.event.at.isoformat()
    assert outbox_payload(SESSION, LEARNER, resolved) == evidence
    assert json.loads(json.dumps(evidence)) == evidence  # JSON the way a jsonb column holds it


def _confident():  # type: ignore[no-untyped-def]
    from socratic_ai_tutor.tutoring.domain import Grade

    return Grade.CONFIDENT


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_index_row_follows_the_lesson_with_its_status_its_last_time_and_its_plan() -> None:
    rig = Rig()
    rig.start()
    [row] = rig.store.index_rows()
    assert (row.session_id, row.learner_id, row.status, row.updated_at, row.plan_id) == (SESSION, LEARNER, "Active", BASE, PLAN_REF.plan_id)
    rig.committer.execute(SCOPE, SESSION, PauseSession("pause-1", 1, at(30), PauseReason.DISCONNECTED))
    [row] = rig.store.index_rows()
    assert (row.status, row.updated_at) == ("Paused", at(30))
    assert rig.store.completed_plans(SCOPE) == frozenset()
    rig.committer.execute(SCOPE, SESSION, EndSession("end-1", 1, at(60), EndReason.GUARDIAN_STOPPED))
    assert rig.store.index_rows()[0].status == "Ended" and rig.store.completed_plans(SCOPE) == frozenset()  # an ended lesson did not complete the plan


@pytest.mark.invariant("TUT-P2", "unit")
def test_what_a_scope_reads_is_its_own_children_s_rows_only() -> None:
    rig = Rig()
    rig.start()
    other = type(SCOPE)("child-synthetic-2")
    assert rig.store.read(other, SESSION) == () and rig.store.completed_plans(other) == frozenset()
    result = rig.committer.execute(other, SESSION, PauseSession("pause-1", 1, at(1), PauseReason.DISCONNECTED))
    assert result.rejection is not None and result.rejection.code == "unknown_session"  # another child's session does not exist for this scope
    assert BASE + timedelta(0) == at(0)
