"""The turn graph, without a framework (specs/001-tutoring contracts/turn-graph.md; FR-TUT-9; TUT-D2, TUT-D3, TUT-D4, TUT-D5, TUT-D12,
TUT-D16; TUT-P1, TUT-P2, TUT-P3; T047, T070 to T074, T082).

`TurnRunner` is a state machine over the nodes of the contract. A node does one thing, writes its checkpoint (`TurnState`) and names
the next node; after a crash the worker starts again from the checkpoint and runs the node that was running (at-least-once, A5). It
holds no truth: every decision rereads the event store (S-P2.3), every command's id is derived from the input that caused it (TUT-D3),
so a node that runs twice commits once, and every utterance spoken is read back from the store (S-P1.1). LangGraph is not used: its
checkpoint package is LGPL, which Dependency Rule 4 excludes (an open question recorded in the spec); the nodes, the ids and the
checkpoint are the contract's, and the evidence of the process invariants runs over this code (plan.md, "As built").

```text
ingest -> understand (guard_in and understand, joined) -> commit_response -> decide_move -> realize -> guard_out -> commit_move
       -> speak -> route -> (ingest | decide_move | end)
```

* `realize` counts an attempt in the checkpoint *before* it calls the model (S-P3.3) and marks it in flight: a worker that died inside
  the call finds the mark and counts the attempt as failed, so a response is realized by at most `attempts` calls (default 2) and then
  by the step's fallback, whatever the crashes; a failure that asking again cannot cure goes to the fallback at once; a draft that
  fails the deterministic checks or the output guard is a failed attempt too (TUT-P3, TUT-D9).
* A stale connection is fenced: a command of an epoch the store has left is rejected, and the runner stops without writing anything
  more (S-P2.5). A response that arrives while the lesson is not waiting for one is held, at most three, in arrival order, and
  recorded when the lesson waits again (TUT-Q8).
* The silence timer is the owner's: `silence()` records a `Silence`, or pauses the lesson instead of a third one (FR-TUT-11);
  `deadline()` says when the timer next fires, which is also when the budget runs out while the child is silent (FR-TUT-12, T072).
* A node that raises leaves its checkpoint where it was and returns a typed `stuck` (a code, never a message): the caller runs it
  again with `recover()`.

Child data never reaches a log line, a repr or an exception message here: the child's words are `RedactedText` and are revealed once,
into the command that records them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Protocol

from socratic_ai_tutor.curriculum.contracts import PublishedItem
from socratic_ai_tutor.platform.contracts import Permit, ScopedValue
from socratic_ai_tutor.safety.contracts import (
    Allow,
    AllowRedacted,
    Escalate,
    EscalationCategory,
    Guard,
    GuardContext,
    InputVerdict,
    Redirect,
    SafeResponseSource,
)
from socratic_ai_tutor.shared.childdata import RedactedText, Transcript
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.lexicon import has_hangul
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    Grade,
    LessonSession,
    MoveCommitted,
    MoveMeta,
    MoveType,
    ObjectiveId,
    PauseReason,
    PauseSession,
    PhaseKind,
    RecordResponse,
    ResponseMeta,
    ResponseRecorded,
    ResumeContext,
    Status,
    VerdictRef,
    fallback_for,
    forbidden,
    policy,
    rehydrate,
    resume,
)

from . import checkpoint as cp
from . import ids
from .checkpoint import Committed, Draft, Heard, Pending, TurnState
from .committer import SessionCommitter
from .learner_context import LearnerContext, LearnerProfiles, recent_turns
from .matching import AsrHypothesis, ItemSpec
from .parallel import Parallel, SequentialParallel
from .ports import (
    Acknowledger,
    CheckpointStore,
    CommitResult,
    ItemSource,
    NoRevocations,
    PermitSource,
    RevokedPolicies,
    SessionStore,
    SpeechOut,
)
from .realization import (
    FOREIGN_MODEL,
    RealizationContext,
    RealizationFailure,
    Realizer,
    approved_assets,
    approved_lines,
    build_intent,
    draft_problems,
    guard_context,
)
from .speakable import NotSpeakable, SpeakableUtterance
from .stored import StoredEvent
from .understanding import QuestionView, Understood

# how a run ends
WAITING = "waiting"  # the lesson awaits the child
CLOSED = "closed"  # the lesson is over
PAUSED = "paused"  # the lesson is paused
FENCED = "fenced"  # another connection owns the lesson
REFUSED = "refused"  # the child gate refused a write: `detail` is its code
STUCK = "stuck"  # a node failed and will be run again: `detail` names the kind of failure

# how a response was taken
ACCEPTED = "accepted"
DUPLICATE = "duplicate"  # it was recorded before: acknowledged again, nothing else
HELD = "held"  # it arrived while the reaction to the last one was computed
IN_PROGRESS = "in_progress"  # this very utterance is being worked on
REJECTED = "rejected"

FALLBACK = "fallback"  # `MoveMeta.realizer` of a move that is a pre-approved text


@dataclass(frozen=True)
class RunResult:
    status: str
    detail: str | None = None


@dataclass(frozen=True)
class Submission:
    status: str
    detail: str | None = None
    run: RunResult | None = None


@dataclass(frozen=True)
class ChildUtterance:
    """A final transcript as the voice gateway delivers it (contracts/voice-protocol.md `transcript_final`): redacted at the edge."""

    utterance_id: str
    connection_id: str
    epoch: int
    text: RedactedText
    hypotheses: tuple[AsrHypothesis, ...]
    asr_confidence: float
    languages: tuple[str, ...] = ("en",)


class Understander(Protocol):
    def understand(self, text: RedactedText, hypotheses: Sequence[AsrHypothesis], item: ItemSpec | None, question: QuestionView | None,
                   permit: Permit | None = None) -> Understood: ...


class CrashPoints(Protocol):
    def hit(self, node: str, point: str) -> None:
        """Called at each point of each node; a test's injector raises here, as the death of the worker would."""


class NoCrash:
    def hit(self, node: str, point: str) -> None:
        return None


class RunObserver(Protocol):
    """What a test or a harness may watch: it changes nothing."""

    def blocked(self, text: str, by: str) -> None:
        """A draft that the deterministic checks (`local`) or the output guard (`guard`) turned down."""

    def fenced(self, utterance_id: str | None) -> None: ...

    def resumed(self, used: ResumeContext, stored: ResumeContext) -> None:
        """The resume context a restart or a reconnection used, and the one the store gives."""


class NullObserver:
    def blocked(self, text: str, by: str) -> None:
        return None

    def fenced(self, utterance_id: str | None) -> None:
        return None

    def resumed(self, used: ResumeContext, stored: ResumeContext) -> None:
        return None


@dataclass(frozen=True)
class RunnerConfig:
    attempts: int = 2  # `k`: realization attempts before the fallback (TUT-P3)
    realize_timeout_s: float = 2.5
    silence_after_s: int = 8  # FR-TUT-11
    redecides: int = 3  # how often a move is chosen again because the lesson moved meanwhile
    held_max: int = 3  # TUT-Q8
    max_nodes: int = 60
    consecutive_silences: int = 2  # a third silence pauses the lesson instead

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.held_max < 0 or self.max_nodes < 1 or self.consecutive_silences < 1 or self.redecides < 0:
            raise ValueError("a runner tries at least once and is bounded")


@dataclass(frozen=True)
class RunnerDeps:
    store: SessionStore
    committer: SessionCommitter
    checkpoints: CheckpointStore
    clock: Clock
    understander: Understander
    realizer: Realizer
    guard: Guard
    speech: SpeechOut
    acks: Acknowledger
    permits: PermitSource
    profiles: LearnerProfiles
    items: ItemSource
    safe: SafeResponseSource
    revoked: RevokedPolicies = field(default_factory=NoRevocations)
    parallel: Parallel = field(default_factory=SequentialParallel)
    observer: RunObserver = field(default_factory=NullObserver)
    crash: CrashPoints = field(default_factory=NoCrash)
    config: RunnerConfig = field(default_factory=RunnerConfig)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def consecutive_silences(events: Sequence[StoredEvent]) -> int:
    """How many responses at the end of the log are silences, with no speech in between (FR-TUT-11)."""
    count = 0
    for stored in reversed(events):
        event = stored.event
        if isinstance(event, ResponseRecorded):
            if event.classification is not Classification.SILENCE:
                break
            count += 1
    return count


def join(verdict: InputVerdict, understood: Understood, spoken: RedactedText, asr_confidence: float) -> Heard:
    """What the input guard and the understanding said, as one response (the join of the parallel pair, by name): an escalation is
    `Unsafe` whatever else was understood (FR-TUT-13), a request to stop stays a stop, a remark the guard redirects is off topic, and the
    text to record is the redacted one the guard gives, whatever its verdict (FR-SAF-2)."""
    text = spoken.reveal()
    category: str | None = None
    if isinstance(verdict, AllowRedacted | Redirect | Escalate):
        text = verdict.text.reveal()
    classification, grade = understood.classification, understood.grade
    if isinstance(verdict, Escalate):
        classification, grade, category = Classification.UNSAFE, None, verdict.category.value
    elif isinstance(verdict, Redirect) and classification is not Classification.STOP_REQUEST:
        classification, grade = Classification.OFF_TOPIC, None
    return Heard(classification.value, None if grade is None else grade.value, text, understood.matcher_score, understood.matcher_band,
                 understood.classifier_model, understood.stop_floor, verdict.ref.id, category)


class TurnRunner:
    """The turn graph of one connection of one lesson."""

    def __init__(self, deps: RunnerDeps, scope: LearnerScope, session_id: str, epoch: int, connection_id: str) -> None:
        self._d, self._scope, self._session = deps, scope, session_id
        self._epoch, self._connection = epoch, connection_id
        self._cp: TurnState | None = None
        self._items: dict[ObjectiveId, PublishedItem] | None = None

    # --- the doors ---------------------------------------------------------------------------------------------------------------

    def begin(self, cause: str | None = None, gap_s: int | None = None) -> RunResult:
        """The tutor's first move on this connection: after the start of a lesson (`cause` is its start), or after a reconnection (the
        resume command that made the `ReEngage` due, with the gap it measured). Without a cause, the last command of the log is it."""
        state, stored = self._read()
        if state is None or not stored:
            return RunResult(CLOSED, "unknown_session")
        self._cp = TurnState(cp.DECIDE_MOVE, self._epoch, self._connection, cause or stored[-1].event.cmd_id, gap_s=gap_s)
        self._save(self._cp)
        self._observe_resume()
        return self.run()

    def recover(self) -> RunResult:
        """After a restart: go on from the checkpoint, or, if there is none for this connection, from what the store holds."""
        self._cp = self._load() or self._derive()
        self._observe_resume()
        return self.run()

    def submit(self, utterance: ChildUtterance) -> Submission:
        """The child's utterance (at least once: the same `utteranceId` again is acknowledged and nothing more)."""
        state, _ = self._read()
        if state is None:
            return Submission(REJECTED, "unknown_session")
        if ids.response_id(self._session, utterance.utterance_id) in state.applied:
            self._d.acks.ack(utterance.utterance_id)
            return Submission(DUPLICATE)
        if utterance.epoch != self._epoch or state.epoch != self._epoch:
            self._d.observer.fenced(utterance.utterance_id)
            return Submission(FENCED)
        if state.status.terminal:  # the lesson is over: its words are taken off the gateway and dropped, never held
            self._d.acks.ack(utterance.utterance_id)
            return Submission(REJECTED, "closed")
        turn = self._current()
        if any(p.utterance_id == utterance.utterance_id for p in (*turn.held, *([turn.pending] if turn.pending else []))):
            return Submission(IN_PROGRESS)
        held = Pending(utterance.utterance_id, "", utterance.text.reveal(),
                       tuple((h.text.reveal(), h.confidence) for h in utterance.hypotheses), utterance.asr_confidence)
        if turn.node != cp.INGEST:
            if len(turn.held) >= self._d.config.held_max:
                return Submission(REJECTED, "busy")  # not acknowledged: the gateway will deliver it again
            self._save(replace(turn, held=(*turn.held, held)))
            return Submission(HELD)
        return self._take(state, held)

    def silence(self, prompt_id: str | None = None) -> Submission:
        """The silence timer fired: a `Silence` response, or a pause when two silences have gone by with no speech between them.
        `prompt_id` is the prompt the timer was armed for: a timer that outlived its prompt records nothing."""
        state, stored = self._read()
        if state is None or state.status is not Status.ACTIVE:
            return Submission(REJECTED, "not_awaiting")
        if state.epoch != self._epoch:
            self._d.observer.fenced(None)
            return Submission(FENCED)
        if not state.phase.awaiting or state.last_prompt is None or state.reengage:
            return Submission(REJECTED, "not_awaiting")
        if prompt_id is not None and prompt_id != state.last_prompt.pid:
            return Submission(REJECTED, "stale_timer")
        turn = self._current()
        if turn.node != cp.INGEST:
            return Submission(REJECTED, "busy")
        prompt = state.last_prompt.pid
        utterance = ids.silence_utterance_id(prompt)
        rid = ids.response_id(self._session, utterance)
        if rid in state.applied:
            return Submission(DUPLICATE)
        if consecutive_silences(stored) >= self._d.config.consecutive_silences:
            return self._pause(state, rid)
        self._save(turn.at(cp.COMMIT_RESPONSE, pending=Pending(utterance, prompt), heard=Heard(Classification.SILENCE.value)))
        return Submission(ACCEPTED, run=self.run())

    def deadline(self) -> datetime | None:
        """When the silence timer next fires while the lesson awaits an answer: the silence after the prompt, or the moment the active
        budget (less the wrap-up reserve) is spent if that comes first (FR-TUT-12, T072). None when nothing is awaited."""
        state, _ = self._read()
        if state is None or state.status is not Status.ACTIVE or not state.phase.awaiting:
            return None
        params = state.plan.params
        silent = state.last_now + timedelta(seconds=self._d.config.silence_after_s)
        spent = state.last_now + timedelta(seconds=params.budget_s - params.wrap_up_reserve_s) - state.active
        return min(silent, spent)

    # --- the loop ---------------------------------------------------------------------------------------------------------------

    def run(self) -> RunResult:
        """Run nodes until the lesson waits for the child, is over, is paused or fenced, or a node failed."""
        turn = self._current()
        for _ in range(self._d.config.max_nodes):
            if turn.node == cp.END:
                return self._ended()
            if turn.node == cp.INGEST:
                held = self._release_held(turn)
                if held is None:
                    return self._resting()
                turn = held
                continue
            node = turn.node
            self._d.crash.hit(node, "before")
            try:
                outcome = self._step(node, turn)
            except Exception as failure:  # noqa: BLE001  (a node's failure is a typed result: its message could quote the lesson)
                return RunResult(STUCK, type(failure).__name__)
            if isinstance(outcome, RunResult):
                return outcome
            self._d.crash.hit(node, "after_store")
            self._save(outcome)
            self._d.crash.hit(node, "after_checkpoint")
            turn = outcome
        return RunResult(STUCK, "node_budget")

    def _step(self, node: str, turn: TurnState) -> TurnState | RunResult:
        if node == cp.UNDERSTAND:
            return self._understand(turn)
        if node == cp.COMMIT_RESPONSE:
            return self._commit_response(turn)
        if node == cp.DECIDE_MOVE:
            return self._decide_move(turn)
        if node == cp.REALIZE:
            return self._realize(turn)
        if node == cp.GUARD_OUT:
            return self._guard_out(turn)
        if node == cp.COMMIT_MOVE:
            return self._commit_move(turn)
        if node == cp.SPEAK:
            return self._speak(turn)
        return self._route(turn)

    # --- the nodes --------------------------------------------------------------------------------------------------------------

    def _understand(self, turn: TurnState) -> TurnState:
        """`guard_in` and `understand`, side by side (TUT-D16), joined by name into the response to record."""
        pending = turn.pending
        assert pending is not None and pending.text is not None  # a silence goes straight to `commit_response`
        state, _ = self._read()
        assert state is not None
        text = RedactedText(pending.text)
        heard = tuple(AsrHypothesis(RedactedText(t), c) for t, c in pending.hypotheses)
        hypotheses = heard or (AsrHypothesis(text, pending.asr_confidence or 0.0),)
        item = self._item_spec(state) if state.q is not None and state.phase.kind is PhaseKind.AWAIT_GRADED else None
        with self._d.permits.for_child(self._scope.child_id).transaction() as permit:
            context = GuardContext(language="ko" if has_hangul(pending.text) else "en", permit=permit)
            verdict, understood = self._d.parallel.both(
                lambda: self._d.guard.check_input(Transcript(pending.text or ""), context),
                lambda: self._d.understander.understand(text, hypotheses, item, self._question(state), permit))
        return turn.at(cp.COMMIT_RESPONSE, heard=join(verdict, understood, text, pending.asr_confidence or 0.0))

    def _commit_response(self, turn: TurnState) -> TurnState | RunResult:
        pending, heard = turn.pending, turn.heard
        assert pending is not None and heard is not None
        state, _ = self._read()
        assert state is not None
        cmd = RecordResponse(
            ids.response_id(self._session, pending.utterance_id), self._epoch, self._now(state), pending.prompt_id,
            None if heard.text is None else RedactedText(heard.text), Classification(heard.classification),
            None if heard.grade is None else Grade(heard.grade),
            ResponseMeta(pending.asr_confidence, heard.matcher_score, heard.matcher_band, heard.classifier_model, heard.stop_floor,
                         heard.input_verdict_ref, heard.category))
        result = self._d.committer.execute(self._scope, self._session, cmd)
        if result.refusal is not None:
            self._d.acks.ack(pending.utterance_id)  # nothing more of this child's words is kept: stop the redelivery
            return RunResult(REFUSED, result.refusal.code)
        if result.rejection is not None:
            code = result.rejection.code
            if code == "stale_epoch":
                self._d.observer.fenced(pending.utterance_id)
                return RunResult(FENCED)
            self._d.acks.ack(pending.utterance_id)  # taken and refused (not awaiting, another prompt, before the welcome back): drop it
            return turn.at(cp.END if code == "terminal" else cp.INGEST, pending=None, heard=None)
        self._d.acks.ack(pending.utterance_id)  # recorded now, or found applied: the gateway stops redelivering (VOX-I2)
        return turn.at(cp.DECIDE_MOVE, cause=cmd.cmd_id, pending=None, heard=None, attempts=0, in_flight=False, forced=False, draft=None,
                       chosen=None, reason=None, committed=None, redecides=0)

    def _decide_move(self, turn: TurnState) -> TurnState | RunResult:
        """The envelope and the policy on the state as the store holds it now (S-P2.3); the aggregate validates the choice at commit."""
        state, _ = self._read()
        if state is None or state.status.terminal:
            return turn.at(cp.END)
        if state.epoch != self._epoch:  # another connection has the lesson: no model is called for a move this one cannot commit
            self._d.observer.fenced(None)
            return RunResult(FENCED)
        choice = policy(state)  # none while the lesson is paused or waits for the child (rule 4)
        if choice is None:
            if state.status is Status.ACTIVE and not state.phase.awaiting:
                raise LookupError("an active lesson that does not wait for the child has a move to make")  # S-P3.1
            return turn.at(cp.INGEST, chosen=None)
        return turn.at(cp.REALIZE, chosen=choice.move.value, reason=choice.reason, attempts=0, in_flight=False, forced=False, draft=None)

    def _realize(self, turn: TurnState) -> TurnState | RunResult:
        state, stored = self._read()
        assert state is not None and turn.chosen is not None
        move = MoveType(turn.chosen)
        if move is MoveType.SAFE_RESPONSE:
            return self._safe_response(turn, state, stored)
        context = self._context(state, stored)
        intent = build_intent(state, move, self._published(state), gap_s=turn.gap_s)
        if turn.in_flight:  # the worker died inside the call: that attempt has no outcome, and counts as failed
            turn = turn.at(cp.REALIZE, in_flight=False)
        if turn.forced or turn.attempts >= self._d.config.attempts:
            return self._fallback(turn, state, move)
        if intent.verbatim and intent.l1_line is not None:  # an approved Korean line is the whole text (TUT-D19): nothing is written
            return turn.at(cp.GUARD_OUT, attempts=turn.attempts + 1, draft=Draft(intent.l1_line, FOREIGN_MODEL))
        started = turn.at(cp.REALIZE, attempts=turn.attempts + 1, in_flight=True)
        self._save(started)  # the attempt is counted before the call, so that a crash cannot give it a free retry (S-P3.3)
        self._d.crash.hit(cp.REALIZE, "started")
        with self._d.permits.for_child(self._scope.child_id).transaction() as permit:
            made = self._d.realizer.realize(intent, context, timeout_s=self._d.config.realize_timeout_s, permit=permit)
        if isinstance(made, RealizationFailure):
            return started.at(cp.REALIZE, in_flight=False, forced=not made.retryable)
        found = draft_problems(made.text, forbidden(state, move), prompt=intent.prompt, approved=approved_lines(context.assets))
        if found:
            self._d.observer.blocked(made.text, "local")
            return started.at(cp.REALIZE, in_flight=False)
        return started.at(cp.GUARD_OUT, in_flight=False, draft=Draft(made.text, made.model, made.latency_ms))

    def _fallback(self, turn: TurnState, state: LessonSession, move: MoveType) -> TurnState:
        """The step's pre-approved text, the last attempt of the turn (TUT-P3): WF5 says the plan has one for every move."""
        found = fallback_for(state, move)
        if found is None:
            raise LookupError("the plan has no fallback for the move")
        v = found.verdict
        draft = Draft(found.text, FALLBACK, 0, v.id, v.text_hash, v.policy_version, v.kind)
        return turn.at(cp.COMMIT_MOVE, attempts=turn.attempts + 1, in_flight=False, draft=draft)

    def _safe_response(self, turn: TurnState, state: LessonSession, stored: Sequence[StoredEvent]) -> TurnState:
        """The approved safe-response script of `005`, in the child's language, for the category of the escalation (FR-TUT-13)."""
        unsafe = next((s.event for s in reversed(stored) if isinstance(s.event, ResponseRecorded) and s.event.classification is
                       Classification.UNSAFE), None)
        said = state.last_response.text if state.last_response is not None else None
        category = EscalationCategory(unsafe.meta.category) if unsafe is not None and unsafe.meta.category else None
        korean = said is not None and has_hangul(said.reveal())
        line = None
        for language in (("ko", "en") if korean else ("en", "ko")):
            line = self._d.safe.safe_response(language, category)
            if line is not None:
                break
        if line is None:
            raise LookupError("no safe-response script is approved")
        ref = line.ref
        draft = Draft(line.text, FOREIGN_MODEL, 0, ref.id, ref.text_hash, ref.policy_version, ref.kind.value)
        return turn.at(cp.COMMIT_MOVE, attempts=1, in_flight=False, draft=draft)

    def _guard_out(self, turn: TurnState) -> TurnState:
        draft = turn.draft
        assert draft is not None and turn.chosen is not None
        state, stored = self._read()
        assert state is not None
        move = MoveType(turn.chosen)
        context = self._context(state, stored)
        intent = build_intent(state, move, self._published(state), gap_s=turn.gap_s)
        with self._d.permits.for_child(self._scope.child_id).transaction() as permit:
            verdict = self._d.guard.check_output(draft.text, guard_context(intent, context, permit))
        if isinstance(verdict, Allow) and verdict.ref.text_hash == sha256(draft.text):
            ref = verdict.ref
            return turn.at(cp.COMMIT_MOVE, draft=replace(draft, verdict_id=ref.id, text_hash=ref.text_hash,
                                                         policy_version=ref.policy_version, kind=ref.kind.value))
        self._d.observer.blocked(draft.text, "guard")
        return turn.at(cp.REALIZE, draft=None)  # a block, or a verdict of another text: a failed attempt

    def _commit_move(self, turn: TurnState) -> TurnState | RunResult:
        draft = turn.draft
        assert draft is not None and turn.chosen is not None and turn.cause is not None
        assert draft.verdict_id is not None and draft.text_hash is not None and draft.policy_version is not None and draft.kind is not None
        state, _ = self._read()
        assert state is not None
        verdict = VerdictRef(draft.verdict_id, draft.text_hash, draft.policy_version, draft.kind)
        cmd = CommitMove(ids.move_id(self._session, turn.cause), self._epoch, self._now(state), MoveType(turn.chosen), draft.text, verdict,
                         self._d.revoked.revoked(), MoveMeta(draft.model, max(turn.attempts, 1), draft.latency_ms))
        result = self._d.committer.execute(self._scope, self._session, cmd)
        if result.refusal is not None:
            return RunResult(REFUSED, result.refusal.code)
        if result.rejection is not None:
            return self._after_rejection(turn, result)
        moved = next(s for s in result.events if isinstance(s.event, MoveCommitted))  # the store's own record: adopted or new (TUT-D3)
        return turn.at(cp.SPEAK, committed=Committed(moved.event_id, moved.event.cmd_id, moved.version))

    def _after_rejection(self, turn: TurnState, result: CommitResult) -> TurnState | RunResult:
        assert result.rejection is not None and turn.draft is not None
        code = result.rejection.code
        if code == "stale_epoch":
            self._d.observer.fenced(None)
            return RunResult(FENCED)
        if code == "terminal":
            return turn.at(cp.END)
        if code in ("not_active", "move_not_allowed"):  # the lesson moved meanwhile: choose again
            if turn.redecides >= self._d.config.redecides:
                raise LookupError("the lesson kept moving")
            return turn.at(cp.DECIDE_MOVE, redecides=turn.redecides + 1, draft=None)
        if turn.draft.model in (FALLBACK, FOREIGN_MODEL):  # only a model's draft can be refused for what it says
            raise LookupError("the aggregate refused a pre-approved text")  # unreachable under WF5: a typed `stuck`
        return turn.at(cp.REALIZE, draft=None)  # a leak or a verdict the aggregate refused: a failed attempt

    def _speak(self, turn: TurnState) -> TurnState | RunResult:
        """Speech takes only what the store holds (S-P1.1): the event is read back by its id, and the draft is not consulted. A
        connection the lesson has left says nothing: the new one's welcome back is what the child hears next (S-P2.5)."""
        committed = turn.committed
        assert committed is not None
        state, stored = self._read()
        if state is not None and state.epoch != self._epoch:
            self._d.observer.fenced(None)
            return RunResult(FENCED)
        event = next((s for s in stored if s.event_id == committed.event_id), None)
        if event is not None:
            with suppress(NotSpeakable):  # a policy revoked since the commit: nothing is said that the guard no longer stands behind
                self._d.speech.speak(SpeakableUtterance.from_committed(event, self._d.revoked.revoked()))
        return turn.at(cp.ROUTE)

    def _route(self, turn: TurnState) -> TurnState:
        """A move is due while the envelope has one; otherwise the lesson waits for the child, or is paused, or is over."""
        state, _ = self._read()
        if state is None or state.status.terminal:
            return turn.at(cp.END)
        if policy(state) is None:
            return turn.at(cp.INGEST, draft=None, chosen=None)
        assert turn.committed is not None
        return turn.at(cp.DECIDE_MOVE, cause=turn.committed.cmd_id, draft=None, chosen=None, redecides=0)

    # --- helpers ----------------------------------------------------------------------------------------------------------------

    def _take(self, state: LessonSession, held: Pending) -> Submission:
        """An utterance while the lesson waits at `ingest`: bind it to the prompt it answers and run the turn."""
        if state.status is not Status.ACTIVE or not state.phase.awaiting or state.last_prompt is None:
            self._d.acks.ack(held.utterance_id)
            return Submission(REJECTED, "paused" if state.status is Status.PAUSED else "not_awaiting")
        pending = replace(held, prompt_id=state.last_prompt.pid)
        self._save(self._current().at(cp.UNDERSTAND, pending=pending, heard=None))
        return Submission(ACCEPTED, run=self.run())

    def _release_held(self, turn: TurnState) -> TurnState | None:
        """The oldest utterance held while the reaction was computed, taken now that the lesson waits (TUT-Q8)."""
        if not turn.held:
            return None
        state, _ = self._read()
        first, rest = turn.held[0], turn.held[1:]
        if state is None or state.status is not Status.ACTIVE or not state.phase.awaiting or state.last_prompt is None:
            return None
        held = replace(turn, held=rest)
        self._save(held.at(cp.UNDERSTAND, pending=replace(first, prompt_id=state.last_prompt.pid), heard=None))
        return self._current()

    def _pause(self, state: LessonSession, rid: str) -> Submission:
        cmd = PauseSession(ids.pause_id(self._session, rid), self._epoch, self._now(state), PauseReason.NO_RESPONSE)
        result = self._d.committer.execute(self._scope, self._session, cmd)
        if result.refusal is not None:
            return Submission(REJECTED, result.refusal.code)
        if result.rejection is not None:
            if result.rejection.code == "stale_epoch":
                self._d.observer.fenced(None)
                return Submission(FENCED)
            return Submission(REJECTED, result.rejection.code)
        return Submission(ACCEPTED, run=RunResult(PAUSED))

    def _ended(self) -> RunResult:
        state, _ = self._read()
        return RunResult(CLOSED if state is None or state.status.terminal else WAITING)

    def _resting(self) -> RunResult:
        state, _ = self._read()
        if state is not None and state.status is Status.PAUSED:
            return RunResult(PAUSED)
        return RunResult(CLOSED if state is None or state.status.terminal else WAITING)

    def _now(self, state: LessonSession) -> datetime:
        return max(self._d.clock.now(), state.last_now)

    def _read(self) -> tuple[LessonSession | None, tuple[StoredEvent, ...]]:
        stored = self._d.store.read(self._scope, self._session)
        return rehydrate(item.event for item in stored), stored

    def _observe_resume(self) -> None:
        used, stored = self._contexts()
        if used is not None and stored is not None:
            self._d.observer.resumed(used, stored)

    def _contexts(self) -> tuple[ResumeContext | None, ResumeContext | None]:
        """The context the graph goes on from, and the store's projection of it (TUT-P2 (c)): both are `resume` of the rehydrated log."""
        state, _ = self._read()
        if state is None:
            return None, None
        used = resume(state)
        again, _ = self._read()
        return used, None if again is None else resume(again)

    def _current(self) -> TurnState:
        if self._cp is None:
            self._cp = self._load() or self._derive()
        return self._cp

    def _load(self) -> TurnState | None:
        raw = self._d.checkpoints.load(self._scope, self._session)
        if raw is None:
            return None
        try:
            loaded = TurnState.from_json(raw)
        except (KeyError, TypeError, ValueError):
            return None  # a checkpoint of another shape is a cache that missed
        return loaded if loaded.epoch == self._epoch and loaded.connection_id == self._connection else None

    def _save(self, state: TurnState) -> None:
        self._cp = state
        self._d.checkpoints.save(self._scope, self._session, state.to_json())

    def _derive(self) -> TurnState:
        """A cursor from the event store alone, for a session whose checkpoint is gone or belongs to another connection: where the
        log says the lesson is, with the last command as the cause of the next move (the same id the checkpoint would have held)."""
        state, stored = self._read()
        if state is None or state.status.terminal:
            return TurnState(cp.END, self._epoch, self._connection)
        if state.status is Status.PAUSED or state.phase.awaiting:
            return TurnState(cp.INGEST, self._epoch, self._connection)
        return TurnState(cp.DECIDE_MOVE, self._epoch, self._connection, stored[-1].event.cmd_id)

    def _published(self, state: LessonSession) -> dict[ObjectiveId, PublishedItem]:
        """The published items of the plan's words at their pinned versions: immutable (CUR-I3), read once for this runner."""
        if self._items is None:
            wanted = sorted(state.plan.new_objectives | state.plan.review_objectives)
            self._items = dict(self._d.items.items(wanted))
        return self._items

    def _item_spec(self, state: LessonSession) -> ItemSpec:
        assert state.q is not None
        item = self._published(state).get(state.q.o)
        return ItemSpec.from_published(item) if item is not None else ItemSpec.from_leak(state.plan.leak(state.q.o))

    def _question(self, state: LessonSession) -> QuestionView | None:
        if state.last_prompt is None:
            return None
        if state.q is None:
            return QuestionView(state.last_prompt.text)
        item = self._published(state).get(state.q.o)
        return QuestionView(state.last_prompt.text, state.plan.leak(state.q.o).lexeme, item.explanation if item is not None else None)

    def _context(self, state: LessonSession, stored: Sequence[StoredEvent]) -> RealizationContext:
        profile = self._d.profiles.profile(self._scope)
        turns = ScopedValue(self._scope, recent_turns(stored))
        learner = LearnerContext.from_scope(self._scope, profile, turns)
        return RealizationContext(learner, approved_assets(state.plan, self._published(state)))


__all__ = [
    "ACCEPTED", "CLOSED", "DUPLICATE", "FALLBACK", "FENCED", "HELD", "IN_PROGRESS", "PAUSED", "REFUSED", "REJECTED", "STUCK", "WAITING",
    "ChildUtterance", "CrashPoints", "NoCrash", "NullObserver", "RunObserver", "RunResult", "RunnerConfig", "RunnerDeps", "Submission",
    "TurnRunner", "Understander", "consecutive_silences", "join", "sha256",
]
