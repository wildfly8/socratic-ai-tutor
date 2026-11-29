"""`LessonSession`: `decide` and `evolve` (specs/001-tutoring data-model.md §4, §5, §7; TUT-I1 to TUT-I10).

`decide(state, command) -> events | Rejection` is pure and total: for every command it is given it returns the events the
command produces, an empty tuple for a command id that was applied before (the caller reads the events first committed under
that id: first writer wins, TUT-D3), or a `Rejection` with a stable code; it never raises. `evolve(state, event) -> state` is
pure; the state is `fold(evolve, ⊥, log)`, which is also how the repository rehydrates it (O4), and `evolve` reads only the
state and the event.

Rejection codes: `unknown_command`, `unknown_session`, `session_exists`, `terminal`, `stale_epoch`, `clock_regression`,
`ill_formed_plan`, `not_active`, `not_awaiting`, `wrong_prompt`, `reengage_pending`, `grade_mismatch`, `move_not_allowed`,
`no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`, `end_reason`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, TypeVar

from arkacademy.shared.lexicon import leaks
from arkacademy.shared.result import Rejection

from .commands import (
    COMMANDS,
    Command,
    CommitMove,
    EndSession,
    PauseSession,
    RecordResponse,
    ResumeSession,
    StartSession,
)
from .envelope import choose, envelope, forbidden
from .events import (
    Event,
    MoveCommitted,
    QuestionResolved,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
)
from .plan import problems
from .state import LessonSession, Prompt, Question, Response
from .values import (
    AWAIT_GRADED,
    AWAIT_OPEN,
    END_COMMAND_REASONS,
    READY,
    SPEAKABLE_KINDS,
    Classification,
    EndReason,
    Grade,
    MoveType,
    OutcomeKind,
    PhaseKind,
    Status,
    StepKind,
    VerdictRef,
    responded,
    text_hash,
    weight,
)

_ZERO = timedelta(0)
T = TypeVar("T")

def _elapsed(s: LessonSession, at: datetime, resuming: bool) -> timedelta:
    """§5 rule 5: the active time a command received at `at` adds: none for a `ResumeSession` (the time across a resume gap
    is not the lesson's) and none while the lesson is paused."""
    return _ZERO if resuming or s.status is Status.PAUSED else at - s.last_now


# --- decide ---------------------------------------------------------------------------------------------------------------


def decide(state: LessonSession | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events `command` produces in `state` (`None`: the session does not exist yet), `()` for a command id that was
    applied before, or why it is refused. The generic rules of §5 come first, then the command's own guard."""
    if not isinstance(command, COMMANDS):
        return Rejection("unknown_command", "that is not a command of the lesson")
    if state is None:
        if isinstance(command, StartSession):
            return _start(command)
        return Rejection("unknown_session", "the session has not started")
    if command.cmd_id in state.applied:
        return ()
    if isinstance(command, StartSession):
        return Rejection("session_exists", "the session has started")
    if state.status.terminal:
        return Rejection("terminal", "the lesson is over")
    expected = state.epoch + 1 if isinstance(command, ResumeSession) else state.epoch
    if command.epoch != expected:
        return Rejection("stale_epoch", "the command's epoch is not the epoch in force")
    if command.now < state.last_now:
        return Rejection("clock_regression", "the command is older than the last accepted command")
    return _GUARDS[type(command)](state, command)


def _start(cmd: StartSession) -> tuple[Event, ...] | Rejection:
    if cmd.epoch != 1:
        return Rejection("stale_epoch", "a lesson starts at epoch 1")
    found = problems(cmd.plan)
    if found:
        shown = ", ".join(str(problem) for problem in found[:5])
        return Rejection("ill_formed_plan", f"{len(found)} problem(s): {shown}")
    return (SessionStarted(cmd.cmd_id, cmd.now, cmd.session_id, cmd.learner_id, cmd.plan_ref, cmd.plan,
                           cmd.consent_epoch_at_start),)  # epoch 1: the event's default


def _record(s: LessonSession, cmd: RecordResponse) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the lesson is not active")
    if not s.phase.awaiting:
        return Rejection("not_awaiting", "the lesson is not waiting for a response")
    if s.last_prompt is None or cmd.pid != s.last_prompt.pid:
        return Rejection("wrong_prompt", "the response is not to the prompt the lesson awaits")
    if s.reengage:
        return Rejection("reengage_pending", "the tutor has not welcomed the child back yet")
    if (cmd.classification is Classification.CORRECT) != (cmd.grade is not None):
        return Rejection("grade_mismatch", "a grade goes with a correct answer and with no other")
    return (ResponseRecorded(cmd.cmd_id, cmd.now, cmd.pid, s.last_prompt.qid, cmd.text, cmd.classification, cmd.grade,
                             cmd.meta),)


def _move(s: LessonSession, cmd: CommitMove) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the lesson is not active")
    moves, rule = envelope(s)
    if cmd.move not in moves:
        return Rejection("move_not_allowed", "that move is not in the envelope")
    verdict = cmd.verdict
    if verdict is None:
        return Rejection("no_verdict", "no guard judged the text")
    if verdict.text_hash != text_hash(cmd.text):
        return Rejection("verdict_hash", "the verdict is for another text")
    if verdict.kind not in SPEAKABLE_KINDS:
        return Rejection("verdict_kind", "the verdict does not allow the text to be spoken")
    if verdict.policy_version in cmd.revoked_policies:
        return Rejection("policy_revoked", "the guard policy of the verdict was revoked")
    if any(leaks(cmd.text, spec) for spec in forbidden(s, cmd.move)):
        return Rejection("leak", "the text says a word that must not be said yet")
    chosen = choose(s, moves, rule)
    reason = chosen.reason if chosen is not None and chosen.move is cmd.move else "override"
    shown = tuple(sorted(moves))  # a `StrEnum` is ordered by its wire word
    return _committed(s, cmd, verdict, shown, reason)


def _committed(s: LessonSession, cmd: CommitMove, verdict: VerdictRef, shown: tuple[MoveType, ...], reason: str) -> tuple[Event, ...]:
    """The events of an accepted move: the move, the resolution of the question it ends, the close it brings (§4)."""
    move, q, c = cmd.move, s.q, s.phase.classification

    def made(pid: str | None = None, qid: str | None = None, hint_after: int | None = None, redirects_after: int | None = None,
             frus_after: int | None = None) -> MoveCommitted:
        return MoveCommitted(cmd.cmd_id, cmd.now, move, cmd.text, verdict, shown, reason, pid, qid, hint_after, redirects_after,
                             frus_after, cmd.meta)

    if move is MoveType.ASK:  # the question is named by the prompt that opens it
        return (made(pid=cmd.cmd_id, qid=cmd.cmd_id),)
    if move is MoveType.ASK_OPEN:
        return (made(pid=cmd.cmd_id),)
    if move in _OF_A_QUESTION:
        assert q is not None  # the envelope offers these moves only while a question is open (rules 8a to 8d)
        if move is MoveType.HINT:
            return (made(pid=cmd.cmd_id, qid=q.qid, hint_after=q.hint + 1, frus_after=_frus(q, c)),)
        if move is MoveType.REDIRECT:
            return (made(pid=cmd.cmd_id, qid=q.qid, redirects_after=q.redirects + 1, frus_after=_frus(q, c)),)
        if move is MoveType.CONFIRM:
            grade = s.last_response.grade if s.last_response is not None else None
            return (made(qid=q.qid), _resolved(q, c, cmd, OutcomeKind.CORRECT, grade))
        return (made(pid=cmd.cmd_id, qid=q.qid), _resolved(q, c, cmd, OutcomeKind.REVEALED, None))
    if move is MoveType.RE_ENGAGE and s.phase.awaiting:  # the welcome re-asks what the lesson was waiting for
        return (made(pid=cmd.cmd_id, qid=s.last_prompt.qid if s.last_prompt is not None else None),)
    if move in (MoveType.WRAP_UP, MoveType.SAFE_RESPONSE):
        return _closed(s, cmd, made())
    return (made(),)  # Narrate, Recap, Acknowledge, and a ReEngage with nothing to re-ask


_OF_A_QUESTION = frozenset({MoveType.HINT, MoveType.REDIRECT, MoveType.CONFIRM, MoveType.REVEAL})


def _frus(q: Question, classification: Classification | None) -> int:
    """`q.frus + w(c)`: the frustration after the response `c` that the lesson reacts to."""
    return q.frus + weight(classification)


def _resolved(q: Question, classification: Classification | None, cmd: CommitMove, outcome: OutcomeKind,
              grade: Grade | None) -> QuestionResolved:
    """`QuestionResolved` of the open question; `frus` includes the weight of the answer that ended it (§4)."""
    return QuestionResolved(cmd.cmd_id, cmd.now, q.qid, q.o, q.kind, q.step, outcome, q.hint, _frus(q, classification), grade)


def _closed(s: LessonSession, cmd: CommitMove, move: MoveCommitted) -> tuple[Event, ...]:
    """`WrapUp` or `SafeResponse`: the move, `Unfinished` for the question it leaves open, and the close (§7)."""
    q = s.q
    if cmd.move is MoveType.SAFE_RESPONSE:
        status, why = Status.ENDED, EndReason.SAFETY
    elif s.cursor == s.m:
        status, why = Status.COMPLETED, None
    else:
        status, why = Status.ENDED, EndReason.CHILD_STOPPED if s.stop_requested else EndReason.TIME_BUDGET
    events: list[Event] = [move]
    if q is not None:
        events.append(QuestionResolved(cmd.cmd_id, cmd.now, q.qid, q.o, q.kind, q.step, OutcomeKind.UNFINISHED, q.hint, q.frus))
    events.append(SessionClosed(cmd.cmd_id, cmd.now, status, why, _active_s(s, cmd.now)))
    return tuple(events)


def _active_s(s: LessonSession, now: datetime) -> int:
    return int((s.active + _elapsed(s, now, False)).total_seconds())


def _pause(s: LessonSession, cmd: PauseSession) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the lesson is not active")
    return (SessionPaused(cmd.cmd_id, cmd.now, cmd.reason),)


def _resume(s: LessonSession, cmd: ResumeSession) -> tuple[Event, ...] | Rejection:
    """Active or paused: rule 2 has refused the other statuses. A pending response is discarded after a long gap, but never
    an unsafe one or a request to stop (TUT-I9, TUT-I10)."""
    pending = s.phase.kind is PhaseKind.RESPONDED and s.phase.classification not in (
        Classification.UNSAFE, Classification.STOP_REQUEST)
    discard = pending and cmd.gap_s > s.plan.params.discard_gap_s
    return (SessionResumed(cmd.cmd_id, cmd.now, s.epoch + 1, cmd.gap_s, discard, cmd.connection_id),)


def _end(s: LessonSession, cmd: EndSession) -> tuple[Event, ...] | Rejection:
    if cmd.reason not in END_COMMAND_REASONS:
        return Rejection("end_reason", "that reason is not one a command can give")
    return (SessionClosed(cmd.cmd_id, cmd.now, Status.ENDED, cmd.reason, _active_s(s, cmd.now)),)


_GUARDS: dict[type[Command], Callable[[LessonSession, Any], tuple[Event, ...] | Rejection]] = {
    RecordResponse: _record, CommitMove: _move, PauseSession: _pause, ResumeSession: _resume, EndSession: _end,
}


# --- evolve ---------------------------------------------------------------------------------------------------------------


def evolve(state: LessonSession | None, event: Event) -> LessonSession:
    """The state after `event`. A stream starts with `SessionStarted` and nothing else may start it."""
    if isinstance(event, SessionStarted):
        if state is not None:
            raise ValueError("a lesson starts once")
        return _started(event)
    effect = _EFFECTS.get(type(event))
    if state is None or effect is None:
        raise ValueError("a lesson starts with SessionStarted and goes on with the events of the lesson")
    return effect(_accounted(state, event), event)


def rehydrate(events: Iterable[Event], state: LessonSession | None = None) -> LessonSession | None:
    """`fold(evolve, state, events)`: the state a stored log stands for (O4); from `None` it is the lesson's whole history."""
    for event in events:
        state = evolve(state, event)
    return state


def _started(e: SessionStarted) -> LessonSession:
    return LessonSession(e.session_id, e.learner_id, e.plan_ref, e.plan, e.consent_epoch_at_start, Status.ACTIVE, None,
                         e.epoch, frozenset({e.cmd_id}), 1, 1, e.at, _ZERO)


def _accounted(s: LessonSession, e: Event) -> LessonSession:
    """§5 rule 5: the first event of a command records its id, counts it and moves the clock; the others of the same command
    change none of that."""
    if e.cmd_id in s.applied:
        return replace(s, version=s.version + 1)
    active = s.active + _elapsed(s, e.at, isinstance(e, SessionResumed))
    return replace(s, version=s.version + 1, applied=s.applied | {e.cmd_id}, seq=s.seq + 1, last_now=e.at, active=active)


def _on_response(s: LessonSession, e: ResponseRecorded) -> LessonSession:
    c = e.classification
    return replace(s, phase=responded(c), last_response=Response(e.pid, e.qid, c, e.grade, e.text),
                   safety_hold=s.safety_hold or c is Classification.UNSAFE,
                   stop_requested=s.stop_requested or c is Classification.STOP_REQUEST)


def _need(value: T | None, what: str) -> T:
    """What `decide` always puts in an event of this kind: a log without it is not a lesson's."""
    if value is None:
        raise ValueError(f"the event has no {what}")
    return value


def _on_move(s: LessonSession, e: MoveCommitted) -> LessonSession:
    move = e.move
    if move in (MoveType.NARRATE, MoveType.RECAP):
        return replace(s, cursor=s.cursor + 1)
    if move is MoveType.ACKNOWLEDGE:
        return replace(s, phase=READY, cursor=s.cursor + 1)
    if move in (MoveType.ASK_OPEN, MoveType.REVEAL):  # a Reveal's invitation to say the word is a prompt without a question
        return replace(s, phase=AWAIT_OPEN, last_prompt=Prompt(_need(e.pid, "prompt id"), move, e.text))
    if move is MoveType.ASK:
        step, pid = s.plan.steps[s.cursor], _need(e.pid, "prompt id")
        return replace(s, q=Question(pid, s.cursor, _need(step.o, "objective"), step.kind), phase=AWAIT_GRADED,
                       last_prompt=Prompt(pid, move, e.text, pid))
    if move in (MoveType.HINT, MoveType.REDIRECT):
        q, frus = _need(s.q, "open question"), _need(e.frus_after, "frustration")
        if move is MoveType.HINT:
            moved = replace(q, hint=_need(e.hint_after, "hint level"), frus=frus)
        else:
            moved = replace(q, redirects=_need(e.redirects_after, "redirect count"), frus=frus)
        return replace(s, q=moved, phase=AWAIT_GRADED, last_prompt=Prompt(_need(e.pid, "prompt id"), move, e.text, e.qid))
    if move is MoveType.RE_ENGAGE:  # `pid` is set when the welcome re-asks
        prompt = s.last_prompt if e.pid is None else Prompt(e.pid, move, e.text, e.qid)
        return replace(s, reengage=False, last_prompt=prompt)
    return s  # Confirm: its `QuestionResolved` does the work; WrapUp and SafeResponse: their `SessionClosed`


def _on_resolved(s: LessonSession, e: QuestionResolved) -> LessonSession:
    resolutions = (*s.resolutions, e)
    if e.outcome is OutcomeKind.UNFINISHED:
        return replace(s, q=None, resolutions=resolutions)
    introduced = s.introduced | {e.o} if e.kind is StepKind.ELICIT else s.introduced
    if e.outcome is OutcomeKind.REVEALED:  # `phase` and the prompt are the `Reveal`'s: the echo is awaited
        return replace(s, q=None, introduced=introduced, resolutions=resolutions)
    independent = e.kind is StepKind.CHECK and e.hint == 0 and e.grade is Grade.CONFIDENT
    return replace(s, q=None, introduced=introduced, resolutions=resolutions, phase=READY, cursor=s.cursor + 1,
                   learned=s.learned | {e.o} if independent else s.learned)


def _on_paused(s: LessonSession, e: SessionPaused) -> LessonSession:
    return replace(s, status=Status.PAUSED)


def _on_resumed(s: LessonSession, e: SessionResumed) -> LessonSession:
    """The connection that resumed is the writer now; its first move is `ReEngage`. A discard returns the lesson to waiting
    for the answer it was waiting for, and keeps the response, marked stale (§7)."""
    resumed = replace(s, status=Status.ACTIVE, epoch=e.epoch, reengage=True)
    if not e.discard:
        return resumed
    last = replace(s.last_response, stale=True) if s.last_response is not None else None
    return replace(resumed, phase=AWAIT_GRADED if s.q is not None else AWAIT_OPEN, last_response=last)


def _on_closed(s: LessonSession, e: SessionClosed) -> LessonSession:
    return replace(s, status=e.status, end_reason=e.reason)


_EFFECTS: dict[type[Event], Callable[[LessonSession, Any], LessonSession]] = {
    ResponseRecorded: _on_response, MoveCommitted: _on_move, QuestionResolved: _on_resolved, SessionPaused: _on_paused,
    SessionResumed: _on_resumed, SessionClosed: _on_closed,
}
