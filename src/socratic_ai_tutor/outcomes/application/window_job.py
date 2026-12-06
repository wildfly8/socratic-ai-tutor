"""The delay-window job, as a function (specs/008-outcomes OUT-P1 S3, FR-OUT-5; T033, T103).

From the day of the learner's schedule on which the delay window starts, a learner is taught nothing that they will be tested on: set C
only, the assessed claims concealed. The window opens for a learner only after every open session of theirs that does not conceal all
the taught claims has been ended (`EndSession(ProtocolWindow)`), so that no session carries a taught claim into the window (OUT-D22: not
only the sessions whose plan has one). `run_for` does that for one learner in one transaction: it takes the register lock and then the
learner's lock exclusively (a session's start, which holds the lock shared, finishes first or waits), asks `001` to end those sessions,
reads `001`'s session index again, and opens the window only if none remains; a session that could not be ended (a typed failure) keeps
the window shut and is reported. It is idempotent, so a crash between ending and opening is repaired by running it again.

It is a function to be called, not a scheduled task: nothing here runs on its own (AGENTS.md; the platform's scheduler, when it exists,
calls it).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.enrollment import EnrollmentStatus
from socratic_ai_tutor.outcomes.domain.held_out import lessons_to_end
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .ports import (
    PILOT_PROTOCOL_ID,
    PILOT_REGISTER_ID,
    EndResult,
    LessonControl,
    LessonIndex,
    OutcomesUnitOfWork,
    protocol_stream,
    register_stream,
)


class WindowStatus(Enum):
    OPENED = "opened"
    ALREADY_OPEN = "already_open"
    SKIPPED = "skipped"  # not enrolled, not active, or the window's day has not come
    BLOCKED = "blocked"  # a session that could state a taught claim could not be ended: the window stays shut


@dataclass(frozen=True)
class WindowResult:
    learner_id: str
    status: WindowStatus
    ended: tuple[str, ...] = ()  # the sessions this run ended
    blocked_by: tuple[str, ...] = ()  # the sessions still open that could state a taught claim


class DelayWindowJob:
    def __init__(self, uow: OutcomesUnitOfWork, lessons: LessonIndex, control: LessonControl, clock: Clock, *,
                 protocol_id: str = PILOT_PROTOCOL_ID, register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._lessons, self._control, self._clock = uow, lessons, control, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def run_for(self, learner_id: str) -> WindowResult:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            await tx.lock_learner(learner_id, exclusive=True)
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            stream = register_stream(self._register_id)
            log = list(await tx.read(stream))
            register = E.fold(log)
            enrollment = None if register is None else register.of(learner_id)
            if protocol is None or enrollment is None or enrollment.status is not EnrollmentStatus.ACTIVE:  # no register has no enrollment
                return WindowResult(learner_id, WindowStatus.SKIPPED)
            if enrollment.window_opened_at is not None:
                return WindowResult(learner_id, WindowStatus.ALREADY_OPEN)
            now = self._clock.now()
            if protocol.content.schedule.day_of(enrollment.enrolled_at, now) < protocol.content.schedule.delay_window_start:
                return WindowResult(learner_id, WindowStatus.SKIPPED)
            taught = [claim.ref for claim in protocol.content.item_sets.taught(enrollment.arm)]
            ended = []
            # `since` is now: the sessions that are open, and none that closed before now
            for session_id in lessons_to_end(await self._lessons.sessions(tx, learner_id, now), taught):
                if await self._control.end_session(session_id) is EndResult.ENDED:
                    ended.append(session_id)
            remaining = lessons_to_end(await self._lessons.sessions(tx, learner_id, now), taught)
            # the time is read again: the sessions were ended after `now` was read
            outcome = E.decide(register, E.OpenDelayWindow(learner_id, remaining, self._clock.now()), protocol)
            if isinstance(outcome, Rejection):
                return WindowResult(learner_id, WindowStatus.BLOCKED, tuple(ended), remaining)
            await tx.append(stream, outcome)
            return WindowResult(learner_id, WindowStatus.OPENED, tuple(ended))

    async def run_all(self) -> tuple[WindowResult, ...]:
        """Every active learner of the register, one transaction each."""
        async with self._uow.begin() as tx:
            register = E.fold(await tx.read(register_stream(self._register_id)))
        if register is None:
            return ()
        return tuple([await self.run_for(e.learner_id) for e in register.enrollments if e.status is EnrollmentStatus.ACTIVE])
