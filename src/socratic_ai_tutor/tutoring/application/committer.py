"""Decide in the transaction (specs/001-tutoring TUT-D13, TUT-D3, FAM-D3; invariants A1, A2, TUT-P2 S-P2.2, S-P2.3, TUT-P1 S-P1.3; T124).

`SessionCommitter.execute(scope, session_id, command)` is the one way a session's log grows. In one transaction of the learner's scope it
loads the stream, rehydrates the state at the version it read, takes the learner gate's share lock, decides the command on that state
(never on a cached snapshot: S-P2.3), appends the events with an expected-version check, writes the session's index row and the outbox
rows, and commits:

* a command id that was applied before decides to no events: nothing is written and the events first stored under it come back,
  `adopted` (the first writer wins, TUT-D3, S-P2.2);
* a stream that moved since it was read, or an id that another writer stored meanwhile, is a `StoreConflict`: the transaction is
  rolled back and the command is decided again on fresh state, up to the allowed attempts (then `StoreBusy`);
* the learner gate speaks first for everything a session writes after its start: consent, `core`, the lease and the consent epoch the
  session started under (`check_for_commit`, FOR SHARE); a refusal is a value and nothing is written. A start's grant is the caller's
  (`LessonService.start`, `run` inside its own transaction); an end is accepted whatever the consent, so that a session ended by a
  revocation can close;
* the co-transactions of FAM-D3: a recorded `Disclosure` sets the learner's safety block and writes its `tutoring.safety` row, which
  carries the audience the session recorded in its plan, in the same transaction (`EscalationRecording`, SAF-P1 S1, S4), and a
  `SessionClosed` releases the learner's lease with the active seconds the session used (`LearnerGate.release`); a refusal of either
  rolls the whole commit back;
* the evidence of a resolved question and the lifecycle of the session leave through the outbox in the committing transaction
  (LRN-P1), each row carrying the session's `learner_id`.

`CommitResult.version` is the number of events the session holds after the command (as read, when nothing was written): what the turn graph
records as `store_version` and validates a checkpoint by (TUT-P2 S-P2.4). A disclosure that no input verdict names cannot be recorded (the
incident needs one), and one that names no category is recorded as `distress`, the least specific of `005`'s categories (provisional: it
is the safe direction, TUT-Q18).

Nothing here reads a clock or draws a random number: the ids of stored events come from the injected generator, and the time of a
command is the caller's.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from socratic_ai_tutor.safety.contracts import Audience as SafetyAudience
from socratic_ai_tutor.safety.contracts import BlockRefused, Escalation, EscalationCategory, EscalationRecording
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.contracts import encode_event, topic_of
from socratic_ai_tutor.tutoring.domain import (
    Command,
    EndSession,
    Label,
    LessonSession,
    ResponseRecorded,
    SessionClosed,
    SessionStarted,
    StartSession,
    decide,
    rehydrate,
)

from .ports import CommitResult, GateRefusal, LearnerGate, SessionStore, StoreBusy, StoreConflict, StoreTx
from .stored import NewEvent, StoredEvent

INVALID_ESCALATION = "invalid-request"  # the gate's own word for a request the caller got wrong
DEFAULT_CATEGORY = EscalationCategory.DISTRESS  # PROVISIONAL (TUT-Q18): a disclosure that came with no category (a classifier's)


def outbox_payload(session_id: str, learner_id: str, stored: StoredEvent) -> dict[str, Any]:
    """An outbox row's payload as the consumers read it: the envelope, the learner, and the event's own published payload."""
    encoded = encode_event(stored.event)
    return {
        "event_id": stored.event_id,
        "session_id": session_id,
        "learner_id": learner_id,
        "schema": encoded.type_ref,
        "at": encoded.at.isoformat(),
        "payload": encoded.payload,
    }


def plan_id_of(state: LessonSession | SessionStarted) -> str:
    """The `plan_id` of the session's index row: the inquiry the plan starts with, as `<inquiry id>:<version>` (no DDL change: the column
    of the withdrawn design keeps its meaning of "which plan")."""
    first = state.plan.steps[0].inquiry
    return f"{first.inquiry_id}:{first.version}"


class SessionCommitter:
    def __init__(
        self,
        store: SessionStore,
        gate: LearnerGate,
        escalations: EscalationRecording,
        ids: IdGenerator,
        *,
        attempts: int = 5,
        interleave: Callable[[], None] | None = None,
    ) -> None:
        if attempts < 1:
            raise ValueError("a command is tried at least once")
        self._store, self._gate, self._escalations, self._ids = store, gate, escalations, ids
        self._attempts, self._interleave = attempts, interleave  # `interleave`: a test's concurrent writer, between the read and the write

    def execute(self, scope: LearnerScope, session_id: str, command: Command) -> CommitResult:
        """The command's result; a conflicting writer is retried on fresh state, `StoreBusy` when none of the attempts committed."""
        for _ in range(self._attempts):
            try:
                with self._store.begin(scope) as t:
                    return self.run(t, scope, session_id, command)
            except StoreConflict:
                continue
        raise StoreBusy("no commit within the attempts")

    def run(self, t: StoreTx, scope: LearnerScope, session_id: str, command: Command) -> CommitResult:
        """The command inside an open transaction `t` of `scope` (the caller commits it, or `run` rolls it back when it wrote nothing)."""
        learner = scope.learner_id
        stored = t.load(session_id)
        state = rehydrate(item.event for item in stored)
        decided = decide(state, command)
        if isinstance(decided, Rejection):
            t.rollback()
            return CommitResult(rejection=decided, state=state, version=len(stored))
        if not decided:  # the id was applied before: the first writer's events are the answer, whoever asks again
            t.rollback()
            return CommitResult(
                tuple(item for item in stored if item.event.cmd_id == command.cmd_id), True, state=state, version=len(stored)
            )
        refusal = self._checked(t, learner, session_id, state, command)
        if refusal is not None:
            t.rollback()
            return CommitResult(refusal=refusal, state=state, version=len(stored))
        if self._interleave is not None:
            hook, self._interleave = self._interleave, None
            hook()  # a concurrent writer gets in here, once
        appended = t.append(session_id, learner, len(stored), tuple(NewEvent(self._ids.new(), event) for event in decided))
        after = rehydrate((item.event for item in appended), state)
        assert after is not None  # the events of a command that was accepted leave a session
        refusal = self._published(t, learner, session_id, appended, after)
        if refusal is not None:
            t.rollback()
            return CommitResult(refusal=refusal, state=state, version=len(stored))
        return CommitResult(appended, False, state=after, version=len(stored) + len(appended))

    def _checked(self, t: StoreTx, learner: str, session_id: str, state: LessonSession | None, command: Command) -> GateRefusal | None:
        """The learner gate's word on a session's write, under its share lock. Not for a start (the caller holds the grant) and not for
        an end (a session ended by a revocation must be able to close)."""
        if state is None or isinstance(command, StartSession | EndSession):
            return None
        verdict = self._gate.check_for_commit(t.tx, learner, session_id, state.consent_epoch_at_start)
        return verdict if isinstance(verdict, GateRefusal) else None

    def _published(
        self, t: StoreTx, learner: str, session_id: str, appended: tuple[StoredEvent, ...], after: LessonSession
    ) -> GateRefusal | None:
        """The index row, the outbox rows and the co-transactions of what was appended; a refusal of the gate is returned, and the
        caller rolls the transaction back."""
        for item in appended:
            event = item.event
            if isinstance(event, ResponseRecorded) and event.label is Label.DISCLOSURE:
                refusal = self._escalate(t, learner, session_id, item, event, after)  # the recorder writes the `tutoring.safety` row
                if refusal is not None:
                    return refusal
                continue
            topic = topic_of(event)
            if topic is not None:
                t.add_outbox(topic, outbox_payload(session_id, learner, item))
        for item in appended:
            if isinstance(item.event, SessionClosed):
                released = self._gate.release(t.tx, learner, session_id, item.event.active_s)
                if released is not None:
                    return released
        t.set_index(session_id, learner, after.status.value, appended[-1].event.at, plan_id_of(after))
        return None

    def _escalate(
        self, t: StoreTx, learner: str, session_id: str, item: StoredEvent, event: ResponseRecorded, after: LessonSession
    ) -> GateRefusal | None:
        """The disclosure's block and its `tutoring.safety` row (with the audience the plan froze), in this transaction (SAF-P1 S1, S4). A
        disclosure that names no verdict cannot be recorded, so the response does not commit."""
        verdict = event.meta.input_verdict_ref
        try:
            category = EscalationCategory(event.meta.category) if event.meta.category else DEFAULT_CATEGORY
            escalation = Escalation(session_id, learner, item.event_id, verdict or "", category, SafetyAudience(after.plan.audience.value))
        except ValueError:
            return GateRefusal(INVALID_ESCALATION)
        try:
            self._escalations.record(t.tx, escalation)
        except BlockRefused as refused:
            return GateRefusal(refused.code)
        return None
