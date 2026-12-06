"""The lesson's use cases: start, attach and resume, pause, end (specs/001-tutoring FR-TUT-1, FR-TUT-10, FR-TUT-12, TUT-D3, TUT-D11,
TUT-D37, FAM-D3; T049, T061, T070, T124).

`start` first reads what does not depend on the transaction (`LessonAssembler.gather`: `002` and `003`), then, in one transaction,
acquires the learner gate (consent active, no safety block, no lease, minutes left: FAM-I3; the budget reserved and capped by the day's
remainder: FAM-I2; the gate reads the learner's time zone itself for the day it charges, FAM-D37, so none is passed to it) and reads the
learner's profile for the jurisdiction. The audience is the band the gate granted the lesson for; a band that is not known is read as a
minor, the stricter (SAF-D32). A lesson does not start where no approved safe response exists for that audience and jurisdiction: the
unsafe path (FR-TUT-13) must always have its pre-approved line (fail closed). The plan is then built (`LessonAssembler.build`: the
held-out claims read in this very transaction, OUT-P1 S1), its budget capped by what the gate reserved, and `StartSession` committed with
it: the plan holds the audience, the jurisdiction and the pinned inquiries with their content hashes, and the consent epoch the gate
granted is kept as `epochAtStart` (FAM-D3). A refusal says why, as the gate's own code or the assembler's, to the learner's own screens
(for a minor, the guardian's) and never in the tutor's voice and never with words; nothing is written when it comes (the transaction is
rolled back, and the gate's reservation with it). A start that is asked for again (the answer was lost) finds the session stored and says
what it is: the gate would refuse it, for its lease is held.

`attach` is what a connection does when it opens (`connection_opened`): the first connection of a lesson that has only started takes epoch 1
without a command; every later one commits `ResumeSession` (epoch + 1, the old connection fenced, the gap measured from the last event,
its id derived from the `connectionId`: a redelivered open is a no-op and gets the epoch it got the first time) and the tutor's first move
is `ReEngage` (FR-TUT-10). `pause`, `end` and `end_session` (the learner gate's `LessonCloser`: a revocation ends the lesson) are idempotent
commands with ids derived from their cause.

Synchronous, except `start` (the progress query is `async`): a caller on an event loop runs the rest in a thread.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from socratic_ai_tutor.family.contracts import GateGrant, GateRefusal, LearnerProfiles
from socratic_ai_tutor.safety.contracts import Audience as SafetyAudience
from socratic_ai_tutor.safety.contracts import SafeResponseSource
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Command,
    EndReason,
    EndSession,
    InquiryRef,
    PauseReason,
    PauseSession,
    ResumeSession,
    SessionPlan,
    SessionResumed,
    StartSession,
    rehydrate,
)

from . import ids
from .assembler import AssemblyRefused, LeftOut, LessonAssembler
from .committer import SessionCommitter
from .ports import CommitResult, LearnerGate, SessionStore, StoreConflict

ATTEMPTS = 3  # a command whose epoch the lesson moved past is read again this many times


def audience_of(band: str) -> Audience:
    """The audience of a lesson: the learner's declared band (`004`); a band that is not known is read as a minor, the stricter
    (SAF-D32)."""
    return Audience.ADULT if band == Audience.ADULT.value else Audience.MINOR


@dataclass(frozen=True)
class Started:
    """A lesson that started: its epoch (the first connection's), the inquiry its plan starts with, the budget the gate reserved, the
    command the tutor's first move is derived from, the due reviews the plan leaves out (codes and concept ids) and whether this is the
    answer to a
    start that was asked for before."""

    session_id: str
    epoch: int
    inquiry: InquiryRef
    budget_s: int
    cause: str
    left_out: tuple[LeftOut, ...] = ()
    retried: bool = False


@dataclass(frozen=True)
class StartRefused:
    """A start that did not happen, and why: the learner gate's code (`consent-not-granted`, `safety-block`, `lease-held`,
    `no-minutes-left`,
    ...), the assembler's, the domain's (`ill_formed_plan`), `safe_response_unavailable`, `session_exists` or `conflict`. Never a text."""

    code: str


@dataclass(frozen=True)
class Attached:
    """A connection that may now write: its epoch, whether it resumed the lesson, the command its first move is derived from and the
    gap it measured (none for the first connection of a new lesson)."""

    session_id: str
    connection_id: str
    epoch: int
    resumed: bool
    cause: str
    gap_s: int | None = None


@dataclass(frozen=True)
class NotAttached:
    code: str  # `unknown_session`, `closed`, `busy`, or the gate's or the aggregate's code


class LessonService:
    def __init__(
        self,
        store: SessionStore,
        committer: SessionCommitter,
        assembler: LessonAssembler,
        gate: LearnerGate,
        profiles: LearnerProfiles,
        safe: SafeResponseSource,
        clock: Clock,
    ) -> None:
        self._store, self._committer, self._assembler, self._gate = store, committer, assembler, gate
        self._profiles, self._safe, self._clock = profiles, safe, clock

    # --- start (FR-TUT-1, FAM-D3) --------------------------------------------------------------------------------------------------

    async def start(self, scope: LearnerScope, session_id: str, course_id: str) -> Started | StartRefused:
        earlier = self._earlier(scope, session_id)
        if earlier is not None:
            return earlier
        gathered = await self._assembler.gather(scope, course_id)
        if isinstance(gathered, AssemblyRefused):
            return StartRefused(gathered.reason)
        learner = scope.learner_id
        try:
            with self._store.begin(scope) as t:
                grant = self._gate.acquire_for_start(t.tx, learner, session_id, gathered.budget_s)
                if isinstance(grant, GateRefusal):
                    t.rollback()
                    return StartRefused(grant.code)
                audience = audience_of(grant.band)
                profile = self._profiles.profile_of(t.tx, learner)
                jurisdiction = None if profile is None else profile.jurisdiction
                if self._safe.safe_response(SafetyAudience(audience.value), jurisdiction) is None:
                    t.rollback()
                    return StartRefused("safe_response_unavailable")
                built = self._assembler.build(gathered, scope, t.tx, audience=audience, jurisdiction=jurisdiction)
                if isinstance(built, AssemblyRefused):
                    t.rollback()
                    return StartRefused(built.reason)
                command = StartSession(
                    ids.start_id(session_id), 1, self._clock.now(), session_id, learner, _capped(built.plan, grant), grant.consent_epoch
                )
                result = self._committer.run(t, scope, session_id, command)  # rolls the transaction back when it writes nothing
                if result.refusal is not None:
                    return StartRefused(result.refusal.code)
                if result.rejection is not None:
                    return StartRefused(result.rejection.code)
                lesson = result.state
                assert lesson is not None  # a start that was accepted, or found applied, leaves a lesson
                return Started(session_id, 1, lesson.plan.steps[0].inquiry, lesson.plan.params.budget_s, command.cmd_id, built.left_out)
        except StoreConflict:
            return StartRefused("conflict")

    def _earlier(self, scope: LearnerScope, session_id: str) -> Started | StartRefused | None:
        """What a start that is asked for again gets: the answer of the one that was stored, or `session_exists` for a session that is
        not that start's or is over. Nothing when the session has not started."""
        stored = self._store.read(scope, session_id)
        if not stored:
            return None
        lesson = rehydrate(item.event for item in stored)
        assert lesson is not None  # a stored session rehydrates
        if stored[0].event.cmd_id != ids.start_id(session_id) or lesson.status.terminal:
            return StartRefused("session_exists")
        return Started(
            session_id, lesson.epoch, lesson.plan.steps[0].inquiry, lesson.plan.params.budget_s, stored[0].event.cmd_id, retried=True
        )

    # --- connections (FR-TUT-10, TUT-D11) -----------------------------------------------------------------------------------------

    def attach(
        self, scope: LearnerScope, session_id: str, connection_id: str, *, last_activity: datetime | None = None
    ) -> Attached | NotAttached:
        """A connection opens. The epoch it may write under, and what the tutor's first move is derived from."""
        for _ in range(ATTEMPTS):
            stored = self._store.read(scope, session_id)
            state = rehydrate(item.event for item in stored)
            if state is None:
                return NotAttached("unknown_session")
            if state.status.terminal:
                return NotAttached("closed")
            if len(stored) == 1:  # a lesson that has only started: its first connection takes the epoch it began with
                return Attached(session_id, connection_id, state.epoch, False, stored[0].event.cmd_id)
            now = max(self._clock.now(), state.last_now)
            gap = max(0, int((now - (last_activity or state.last_now)).total_seconds()))
            command = ResumeSession(ids.resume_id(session_id, connection_id), state.epoch + 1, now, connection_id, gap)
            result = self._committer.execute(scope, session_id, command)
            if result.refusal is not None:
                return NotAttached(result.refusal.code)
            if result.rejection is not None:
                if result.rejection.code == "stale_epoch":  # another connection got in first: read again, take the next epoch
                    continue
                return NotAttached(result.rejection.code)
            resumed = next(item.event for item in result.events if isinstance(item.event, SessionResumed))
            return Attached(session_id, connection_id, resumed.epoch, True, resumed.cmd_id, resumed.gap_s)
        return NotAttached("busy")

    # --- commands the guardian or the platform give (FR-TUT-12) -------------------------------------------------------------------

    def pause(self, scope: LearnerScope, session_id: str, reason: PauseReason, cause: str) -> CommitResult:
        """Pause the lesson (a disconnection, the guardian); `cause` is the input that asked for it, so that asking twice is one pause."""
        return self._command(scope, session_id, lambda epoch, now: PauseSession(ids.pause_id(session_id, cause), epoch, now, reason))

    def end(self, scope: LearnerScope, session_id: str, reason: EndReason) -> CommitResult:
        """End the lesson for a reason that is not the lesson's own (the guardian, a revocation, abandonment, the protocol window).
        Idempotent: ending a lesson that is over answers `terminal`, which is also what was asked."""
        return self._command(scope, session_id, lambda epoch, now: EndSession(ids.end_id(session_id, reason.value), epoch, now, reason))

    def end_session(self, learner_id: str, session_id: str, reason: str) -> None:
        """`004-family`'s `LessonCloser`: end the lesson of a learner whose consent was revoked. Idempotent; raises when it cannot, so that
        the outbox delivers the revocation again."""
        result = self.end(LearnerScope(LearnerId(learner_id)), session_id, EndReason(reason))
        if result.refusal is not None:
            raise RuntimeError(result.refusal.code)
        if result.rejection is not None and result.rejection.code not in ("terminal", "unknown_session"):
            raise RuntimeError(result.rejection.code)

    def _command(self, scope: LearnerScope, session_id: str, make: Callable[[int, datetime], Command]) -> CommitResult:
        result = CommitResult()
        for _ in range(ATTEMPTS):
            state = rehydrate(item.event for item in self._store.read(scope, session_id))
            if state is None:
                return CommitResult(rejection=Rejection("unknown_session", "the session has not started"))
            command = make(state.epoch, max(self._clock.now(), state.last_now))
            result = self._committer.execute(scope, session_id, command)
            if result.rejection is None or result.rejection.code != "stale_epoch":
                return result
        return result


def _capped(plan: SessionPlan, grant: GateGrant) -> SessionPlan:
    """The plan with its budget capped by what the gate reserved (FAM-I2: the day's remainder, when it is less than the plan's budget)."""
    if grant.budget_s >= plan.params.budget_s:
        return plan
    return replace(plan, params=replace(plan.params, budget_s=grant.budget_s))
