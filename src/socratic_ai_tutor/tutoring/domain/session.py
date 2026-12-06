"""`LessonSession`: `decide` and `evolve` (specs/001-tutoring data-model.md §4, §5, §5a, §5b, §7; TUT-I1 to TUT-I10).

`decide(state, command) -> events | Rejection` is pure and total: for every command it is given it returns the events the
command produces, an empty tuple for a command id that was applied before (the caller reads the events first committed under
that id: first writer wins, TUT-D3), or a `Rejection` with a stable code; it never raises. `evolve(state, event) -> state` is
pure; the state is `fold(evolve, ⊥, log)`, which is also how the repository rehydrates it (O4), and `evolve` reads only the
state and the event: it never calls the term matcher, it reads what `decide` recorded (`found`, `reading`, `grade`).

`decide` reads the learner's words against the open question (`read_response`, §5a) and values a resolved question (§5b); the
words, the rubric and the misconceptions of the open question are all it reads of the world.

Rejection codes: `unknown_command`, `unknown_session`, `session_exists`, `terminal`, `stale_epoch`, `clock_regression`,
`ill_formed_plan`, `not_active`, `not_awaiting`, `wrong_prompt`, `reengage_pending`, `label_text_mismatch`, `move_not_allowed`,
`no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`, `end_reason`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, TypeVar

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import covers, states
from socratic_ai_tutor.shared.result import Rejection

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
from .plan import SessionPlan, problems
from .state import LessonSession, Prompt, Question, Response
from .values import (
    AWAIT_ANSWER,
    AWAIT_OPEN,
    END_COMMAND_REASONS,
    READY,
    SPEAKABLE_KINDS,
    STATES_FROM,
    Band,
    EndReason,
    Evidence,
    Grade,
    Label,
    MoveType,
    OutcomeKind,
    PhaseKind,
    Reading,
    Status,
    VerdictRef,
    responded,
    text_hash,
    weight,
)

_ZERO = timedelta(0)
T = TypeVar("T")


def _elapsed(s: LessonSession, at: datetime) -> timedelta:
    """§5 rule 5: the active time a command received at `at` adds: none while the session is paused."""
    return _ZERO if s.status is Status.PAUSED else at - s.last_now


# --- how a contribution is read (§5a) and what a resolved question is worth (§5b) -------------------------------------------


@dataclass(frozen=True)
class Findings:
    """What the domain found in a contribution: the ids of the rubric elements its words cover (sorted), the first misconception
    whose trigger it states, the reading and, for a covering one, the grade. The reading is none in `AwaitOpen` (no question)."""

    found: tuple[str, ...] = ()
    misconception: str | None = None
    reading: Reading | None = None
    grade: Grade | None = None


def read_response(plan: SessionPlan, q: Question | None, text: RedactedText | None, label: Label, band: Band) -> Findings:
    """The rule of §5a. `q` is the open question when the session awaits its answer (`AwaitAnswer`), none for the reply to a check-in
    (`AwaitOpen`, which has no reading). Only a `Claim` or an `Uncertain` contribution is an attempt at the claim: a question or a
    remark is not, whatever words it happens to hold. A contribution that states a known error never covers."""
    if q is None:
        return Findings()
    claim = plan.claim(q.claim)
    attempt = label in (Label.CLAIM, Label.UNCERTAIN) and text is not None
    said = text.reveal() if attempt and text is not None else ""
    found = tuple(sorted(e.id for e in claim.rubric if attempt and covers(said, e.accepts)))
    error = next((m.id for m in claim.misconceptions if attempt and states(said, m.trigger)), None)
    if len(found) == len(claim.rubric) and error is None:
        reading = Reading.COVERS
    elif not found:
        reading = Reading.MISSES
    else:
        reading = Reading.PARTIAL
    return Findings(found, error, reading, _grade(label, band) if reading is Reading.COVERS else None)


def _grade(label: Label, band: Band) -> Grade | None:
    """`Confident` for a claim heard with confidence; `Doubtful` for a hedge or a low band; the learner gets the benefit of the doubt
    in the conversation, the record does not (TUT-D7)."""
    if label is Label.CLAIM and band is Band.HIGH:
        return Grade.CONFIDENT
    if label is Label.UNCERTAIN or band is Band.LOW:
        return Grade.DOUBTFUL
    return None


def _evidence(ladder: int, grade: Grade | None) -> Evidence:
    """§5b: an articulation before the tutor stated or modelled the claim (below level `S`) is `Independent` when confidently heard
    and `Unverified` when hedged; from level `S` on it is `Supported`."""
    if ladder >= STATES_FROM:
        return Evidence.SUPPORTED
    return Evidence.INDEPENDENT if grade is Grade.CONFIDENT else Evidence.UNVERIFIED


# --- decide ---------------------------------------------------------------------------------------------------------------


def decide(state: LessonSession | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events `command` produces in `state` (`None`: the session does not exist yet), `()` for a command id that was
    applied before, or why it is refused. The generic rules of §5 come first, then the command's own guard."""
    if not isinstance(command, COMMANDS):
        return Rejection("unknown_command", "that is not a command of the session")
    if state is None:
        if isinstance(command, StartSession):
            return _start(command)
        return Rejection("unknown_session", "the session has not started")
    if command.cmd_id in state.applied:
        return ()
    if isinstance(command, StartSession):
        return Rejection("session_exists", "the session has started")
    if state.status.terminal:
        return Rejection("terminal", "the session is over")
    expected = state.epoch + 1 if isinstance(command, ResumeSession) else state.epoch
    if command.epoch != expected:
        return Rejection("stale_epoch", "the command's epoch is not the epoch in force")
    if command.now < state.last_now:
        return Rejection("clock_regression", "the command is older than the last accepted command")
    return _GUARDS[type(command)](state, command)


def _start(cmd: StartSession) -> tuple[Event, ...] | Rejection:
    if cmd.epoch != 1:
        return Rejection("stale_epoch", "a session starts at epoch 1")
    found = problems(cmd.plan)
    if found:
        shown = ", ".join(str(problem) for problem in found[:5])
        return Rejection("ill_formed_plan", f"{len(found)} problem(s): {shown}")
    return (SessionStarted(cmd.cmd_id, cmd.now, cmd.session_id, cmd.learner_id, cmd.plan, cmd.consent_epoch_at_start),)


def _record(s: LessonSession, cmd: RecordResponse) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the session is not active")
    if not s.phase.awaiting:
        return Rejection("not_awaiting", "the session is not waiting for a contribution")
    if s.last_prompt is None or cmd.pid != s.last_prompt.pid:
        return Rejection("wrong_prompt", "the contribution is not to the prompt the session awaits")
    if s.reengage:
        return Rejection("reengage_pending", "the tutor has not welcomed the learner back yet")
    if (cmd.text is None) != (cmd.label is Label.SILENCE):
        return Rejection("label_text_mismatch", "words go with every contribution but a silence")
    q = s.q if s.phase.kind is PhaseKind.AWAIT_ANSWER else None
    found = read_response(s.plan, q, cmd.text, cmd.label, cmd.band)
    return (
        ResponseRecorded(
            cmd.cmd_id,
            cmd.now,
            cmd.pid,
            s.last_prompt.qid,
            cmd.text,
            cmd.label,
            cmd.band,
            found.found,
            found.misconception,
            found.reading,
            found.grade,
            cmd.meta,
        ),
    )


def _move(s: LessonSession, cmd: CommitMove) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the session is not active")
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
    if any(states(cmd.text, term) for term in forbidden(s, cmd.move)):
        return Rejection("leak", "the text states a term that must not be stated yet")
    chosen = choose(s, moves, rule)
    reason = chosen.reason if chosen.move is cmd.move else "override"
    shown = tuple(sorted(moves))  # a `StrEnum` is ordered by its wire word
    return _committed(s, cmd, verdict, shown, reason)


def _committed(s: LessonSession, cmd: CommitMove, verdict: VerdictRef, shown: tuple[MoveType, ...], reason: str) -> tuple[Event, ...]:
    """The events of an accepted move: the move, the resolution of the question it ends, the close it brings (§4)."""
    move, q, c, response = cmd.move, s.q, s.phase.label, s.last_response

    def made(
        pid: str | None = None,
        qid: str | None = None,
        ladder_after: int | None = None,
        redirects_after: int | None = None,
        follow_after: int | None = None,
        frus_after: int | None = None,
        misconception: str | None = None,
    ) -> MoveCommitted:
        return MoveCommitted(
            cmd.cmd_id,
            cmd.now,
            move,
            cmd.text,
            verdict,
            shown,
            reason,
            pid,
            qid,
            ladder_after,
            redirects_after,
            follow_after,
            frus_after,
            misconception,
            cmd.meta,
        )

    if move is MoveType.ASK:  # the question is named by the prompt that opens it
        return (made(pid=cmd.cmd_id, qid=cmd.cmd_id),)
    if q is None:  # no question is open: the move of a step, the welcome, the reply to a check-in, the close
        if move is MoveType.RE_ENGAGE and s.reengage and s.phase.awaiting:  # the welcome re-asks what the session awaits
            return (made(pid=cmd.cmd_id, qid=s.last_prompt.qid if s.last_prompt is not None else None),)
        if move in (MoveType.WRAP_UP, MoveType.SAFE_RESPONSE):
            return _closed(s, cmd, made())
        return (made(),)  # Frame, Summarise, Acknowledge of a check-in, a welcome with nothing to re-ask
    frus = q.frus + weight(c)  # the frustration after the contribution the move reacts to
    if move is MoveType.SCAFFOLD:
        return (made(pid=cmd.cmd_id, qid=q.qid, ladder_after=q.ladder + 1, frus_after=frus),)
    if move in (MoveType.PROBE, MoveType.CHALLENGE):
        error = response.misconception if response is not None else None
        return (made(pid=cmd.cmd_id, qid=q.qid, follow_after=q.follow + 1, frus_after=frus, misconception=error),)
    if move is MoveType.REDIRECT:
        return (made(pid=cmd.cmd_id, qid=q.qid, redirects_after=q.redirects + 1, frus_after=frus),)
    if move is MoveType.ACKNOWLEDGE:
        grade = response.grade if response is not None else None  # a credit weighs nothing: `frus` stays as it was
        return (made(qid=q.qid), _resolved(s, q, cmd, OutcomeKind.ARTICULATED, q.frus, _evidence(q.ladder, grade), grade))
    if move is MoveType.EXPLAIN:
        return (made(pid=cmd.cmd_id, qid=q.qid), _resolved(s, q, cmd, OutcomeKind.EXPLAINED, frus, Evidence.EXPLAINED, None))
    if move is MoveType.RE_ENGAGE:
        if s.reengage and s.phase.awaiting:
            return (made(pid=cmd.cmd_id, qid=s.last_prompt.qid if s.last_prompt is not None else None),)
        if s.reengage:
            return (made(),)  # the welcome, before the contribution it leaves pending is answered
        return (made(pid=cmd.cmd_id, qid=q.qid, redirects_after=q.redirects + 1, frus_after=frus),)  # the nudge after a silence (rule 8c)
    return _closed(s, cmd, made())  # WrapUp and SafeResponse with the question open


def _resolved(
    s: LessonSession, q: Question, cmd: CommitMove, outcome: OutcomeKind, frus: int, evidence: Evidence | None, grade: Grade | None
) -> QuestionResolved:
    """`QuestionResolved` of the open question; `frus` includes the weight of the contribution an explanation reacted to (§4)."""
    return QuestionResolved(
        cmd.cmd_id,
        cmd.now,
        q.qid,
        q.claim,
        s.plan.claim(q.claim).concepts,
        q.step,
        s.plan.steps[q.step].review,
        outcome,
        evidence,
        grade,
        q.ladder,
        q.follow,
        frus,
    )


def _closed(s: LessonSession, cmd: CommitMove, move: MoveCommitted) -> tuple[Event, ...]:
    """`WrapUp` or `SafeResponse`: the move, `Unfinished` for the question it leaves open, and the close (§7)."""
    q = s.q
    if cmd.move is MoveType.SAFE_RESPONSE:
        status, why = Status.ENDED, EndReason.SAFETY
    elif s.cursor == s.m:
        status, why = Status.COMPLETED, None
    else:
        status, why = Status.ENDED, EndReason.LEARNER_STOPPED if s.stop_requested else EndReason.TIME_BUDGET
    events: list[Event] = [move]
    if q is not None:
        events.append(_resolved(s, q, cmd, OutcomeKind.UNFINISHED, q.frus, None, None))
    events.append(SessionClosed(cmd.cmd_id, cmd.now, status, why, _active_s(s, cmd.now)))
    return tuple(events)


def _active_s(s: LessonSession, now: datetime) -> int:
    return int((s.active + _elapsed(s, now)).total_seconds())


def _pause(s: LessonSession, cmd: PauseSession) -> tuple[Event, ...] | Rejection:
    if s.status is not Status.ACTIVE:
        return Rejection("not_active", "the session is not active")
    return (SessionPaused(cmd.cmd_id, cmd.now, cmd.reason),)


def _resume(s: LessonSession, cmd: ResumeSession) -> tuple[Event, ...] | Rejection:
    """Active or paused: rule 2 has refused the other statuses. A pending contribution is discarded after a long gap, but never a
    disclosure or a request to stop (TUT-I9, TUT-I10)."""
    pending = s.phase.kind is PhaseKind.RESPONDED and s.phase.label not in (Label.DISCLOSURE, Label.STOP)
    discard = pending and cmd.gap_s > s.plan.params.discard_gap_s
    return (SessionResumed(cmd.cmd_id, cmd.now, s.epoch + 1, cmd.gap_s, discard, cmd.connection_id),)


def _end(s: LessonSession, cmd: EndSession) -> tuple[Event, ...] | Rejection:
    if cmd.reason not in END_COMMAND_REASONS:
        return Rejection("end_reason", "that reason is not one a command can give")
    return (SessionClosed(cmd.cmd_id, cmd.now, Status.ENDED, cmd.reason, _active_s(s, cmd.now)),)


_GUARDS: dict[type[Command], Callable[[LessonSession, Any], tuple[Event, ...] | Rejection]] = {
    RecordResponse: _record,
    CommitMove: _move,
    PauseSession: _pause,
    ResumeSession: _resume,
    EndSession: _end,
}


# --- evolve ---------------------------------------------------------------------------------------------------------------


def evolve(state: LessonSession | None, event: Event) -> LessonSession:
    """The state after `event`. A stream starts with `SessionStarted` and nothing else may start it; an event `decide` could not have
    written for that state is a `ValueError`."""
    if isinstance(event, SessionStarted):
        if state is not None:
            raise ValueError("a session starts once")
        return _started(event)
    effect = _EFFECTS.get(type(event))
    if state is None or effect is None:
        raise ValueError("a session starts with SessionStarted and goes on with the events of the session")
    try:
        return effect(_accounted(state, event), event)
    except (KeyError, IndexError, AttributeError) as error:  # an event that names what the state has not: a log decide never wrote
        raise ValueError("the event does not follow from the state of the session") from error


def rehydrate(events: Iterable[Event], state: LessonSession | None = None) -> LessonSession | None:
    """`fold(evolve, state, events)`: the state a stored log stands for (O4); from `None` it is the session's whole history."""
    for event in events:
        state = evolve(state, event)
    return state


def _started(e: SessionStarted) -> LessonSession:
    return LessonSession(
        e.session_id, e.learner_id, e.plan, e.consent_epoch_at_start, Status.ACTIVE, None, e.epoch, frozenset({e.cmd_id}), 1, 1, e.at, _ZERO
    )


def _accounted(s: LessonSession, e: Event) -> LessonSession:
    """§5 rule 5: the first event of a command records its id, counts it and moves the clock; the others of the same command
    change none of that."""
    if e.cmd_id in s.applied:
        return replace(s, version=s.version + 1)
    # a resume adds no time (the gap across it is not the session's); any other command adds the time since the last one
    active = s.active if isinstance(e, SessionResumed) else s.active + _elapsed(s, e.at)
    return replace(s, version=s.version + 1, applied=s.applied | {e.cmd_id}, seq=s.seq + 1, last_now=e.at, active=active)


def _need(value: T | None, what: str) -> T:
    """What `decide` always puts in an event of this kind: a log without it is not a session's."""
    if value is None:
        raise ValueError(f"the event has no {what}")
    return value


def _on_response(s: LessonSession, e: ResponseRecorded) -> LessonSession:
    response = Response(e.pid, e.qid, e.text, e.label, e.found, e.misconception, e.band, e.reading, e.grade)
    return replace(
        s,
        phase=responded(e.label),
        last_response=response,
        safety_hold=s.safety_hold or e.label is Label.DISCLOSURE,
        stop_requested=s.stop_requested or e.label is Label.STOP,
    )


def _on_move(s: LessonSession, e: MoveCommitted) -> LessonSession:
    move = e.move
    if move in (MoveType.FRAME, MoveType.SUMMARISE):
        return replace(s, cursor=s.cursor + 1)
    if move is MoveType.ASK:
        pid = _need(e.pid, "prompt id")
        question = Question(pid, s.cursor, _need(s.plan.steps[s.cursor].claim_ref, "claim"))
        return replace(s, q=question, phase=AWAIT_ANSWER, last_prompt=Prompt(pid, move, e.text, pid))
    if move is MoveType.ACKNOWLEDGE:  # with a question open, its `QuestionResolved` does the work
        return s if e.qid is not None else replace(s, phase=READY, cursor=s.cursor + 1)  # the reply to a check-in: the session goes on
    if move is MoveType.EXPLAIN:  # the check-in: no question is open after it, and its reply is credited to none
        return replace(s, phase=AWAIT_OPEN, last_prompt=Prompt(_need(e.pid, "prompt id"), move, e.text))
    if move is MoveType.RE_ENGAGE:
        return _on_welcome(s, e)
    if move in (MoveType.SCAFFOLD, MoveType.PROBE, MoveType.CHALLENGE, MoveType.REDIRECT):
        return _on_reaction(s, e)
    return s  # WrapUp and SafeResponse: their `SessionClosed`


def _on_reaction(s: LessonSession, e: MoveCommitted) -> LessonSession:
    """`Scaffold`, `Probe`, `Challenge`, `Redirect`: one counter of the question moves, the frustration is the event's, the
    session awaits the answer to the prompt the move asks."""
    q, frus = _need(s.q, "open question"), _need(e.frus_after, "frustration")
    if e.move is MoveType.SCAFFOLD:
        moved = replace(q, ladder=_need(e.ladder_after, "ladder level"), frus=frus)
    elif e.move is MoveType.REDIRECT:
        moved = replace(q, redirects=_need(e.redirects_after, "redirect count"), frus=frus)
    else:
        moved = replace(q, follow=_need(e.follow_after, "follow-up count"), frus=frus)
    return replace(s, q=moved, phase=AWAIT_ANSWER, last_prompt=Prompt(_need(e.pid, "prompt id"), e.move, e.text, q.qid))


def _on_welcome(s: LessonSession, e: MoveCommitted) -> LessonSession:
    """`ReEngage`: the welcome after a resume (it re-asks the prompt the session awaits) or the nudge after a silence (it moves
    `redirects` and asks the question again, rule 8c); either way the resume's welcome is done."""
    if e.redirects_after is not None:
        q, frus = _need(s.q, "open question"), _need(e.frus_after, "frustration")
        moved = replace(q, redirects=e.redirects_after, frus=frus)
        return replace(s, reengage=False, q=moved, phase=AWAIT_ANSWER, last_prompt=Prompt(_need(e.pid, "prompt id"), e.move, e.text, q.qid))
    if s.phase.awaiting:
        return replace(s, reengage=False, last_prompt=Prompt(_need(e.pid, "prompt id"), e.move, e.text, e.qid))
    return replace(s, reengage=False)


def _on_resolved(s: LessonSession, e: QuestionResolved) -> LessonSession:
    resolutions = (*s.resolutions, e)
    if e.outcome is OutcomeKind.UNFINISHED:
        return replace(s, q=None, resolutions=resolutions)
    released = s.released | {e.claim}
    if e.outcome is OutcomeKind.EXPLAINED:  # `phase` and the prompt are the `Explain`'s: the check-in's reply is awaited
        return replace(s, q=None, released=released, resolutions=resolutions)
    articulated = s.articulated | {e.claim} if e.evidence is Evidence.INDEPENDENT else s.articulated
    return replace(s, q=None, released=released, articulated=articulated, resolutions=resolutions, phase=READY, cursor=s.cursor + 1)


def _on_paused(s: LessonSession, e: SessionPaused) -> LessonSession:
    return replace(s, status=Status.PAUSED)


def _on_resumed(s: LessonSession, e: SessionResumed) -> LessonSession:
    """The connection that resumed is the writer now; its first move is `ReEngage`. A discard returns the session to waiting for
    the answer it was waiting for, and keeps the contribution, marked stale (§7)."""
    resumed = replace(s, status=Status.ACTIVE, epoch=e.epoch, reengage=True)
    if not e.discard:
        return resumed
    last = replace(s.last_response, stale=True) if s.last_response is not None else None
    return replace(resumed, phase=AWAIT_ANSWER if s.q is not None else AWAIT_OPEN, last_response=last)


def _on_closed(s: LessonSession, e: SessionClosed) -> LessonSession:
    return replace(s, status=e.status, end_reason=e.reason)


_EFFECTS: dict[type[Event], Callable[[LessonSession, Any], LessonSession]] = {
    ResponseRecorded: _on_response,
    MoveCommitted: _on_move,
    QuestionResolved: _on_resolved,
    SessionPaused: _on_paused,
    SessionResumed: _on_resumed,
    SessionClosed: _on_closed,
}
