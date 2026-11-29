"""The delay-window job, as a function (specs/008-outcomes OUT-P1 S3, FR-OUT-5; T033).

From the day the protocol's delay window starts, a child is taught nothing that they will be tested on: set C only, the assessed words
concealed. The window opens for a child only after every open lesson of theirs that does not conceal all the taught words has been ended
(`EndSession(ProtocolWindow)`), so that no lesson carries a taught word into the window (OUT-D22: not only the lessons whose plan
has one). `run_for` does that for one child in one transaction: it takes the register lock and then the child's lock exclusively (a
lesson's start, which holds the lock shared, finishes first or waits), asks `001` to end those lessons, reads `001`'s session index
again, and opens the window only if none remains; a lesson that could not be ended (a typed failure) keeps the window shut and is
reported. It is idempotent, so a crash between ending and opening is repaired by running it again.

It is a function to be called, not a scheduled task: nothing here runs on its own (AGENTS.md; the platform's scheduler, when it exists,
calls it).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import Enum

from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain import protocol as P
from arkacademy.outcomes.domain.enrollment import EnrollmentStatus
from arkacademy.outcomes.domain.held_out import lessons_to_end
from arkacademy.shared.clock import Clock
from arkacademy.shared.result import Rejection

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

LOOKBACK = timedelta(days=1)  # `001`'s index is asked for open lessons; a day's closed ones come with them and are ignored


class WindowStatus(Enum):
    OPENED = "opened"
    ALREADY_OPEN = "already_open"
    SKIPPED = "skipped"  # not enrolled, not active, or the window's day has not come
    BLOCKED = "blocked"  # a lesson with a taught word could not be ended: the window stays shut


@dataclass(frozen=True)
class WindowResult:
    child_id: str
    status: WindowStatus
    ended: tuple[str, ...] = ()  # the lessons this run ended
    blocked_by: tuple[str, ...] = ()  # the lessons still open with a taught word


class DelayWindowJob:
    def __init__(self, uow: OutcomesUnitOfWork, lessons: LessonIndex, control: LessonControl, clock: Clock, *,
                 protocol_id: str = PILOT_PROTOCOL_ID, register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._lessons, self._control, self._clock = uow, lessons, control, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def run_for(self, child_id: str) -> WindowResult:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            await tx.lock_child(child_id, exclusive=True)
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            stream = register_stream(self._register_id)
            log = list(await tx.read(stream))
            register = E.fold(log)
            enrollment = None if register is None else register.of(child_id)
            if protocol is None or register is None or enrollment is None or enrollment.status is not EnrollmentStatus.ACTIVE:
                return WindowResult(child_id, WindowStatus.SKIPPED)
            if enrollment.window_opened_at is not None:
                return WindowResult(child_id, WindowStatus.ALREADY_OPEN)
            now = self._clock.now()
            if protocol.content.schedule.local_day(now) < protocol.content.schedule.delay_window_start:
                return WindowResult(child_id, WindowStatus.SKIPPED)
            taught = protocol.content.word_sets.taught(enrollment.arm)
            ended = []
            for session_id in lessons_to_end(await self._lessons.sessions(tx, child_id, now - LOOKBACK), taught):
                if await self._control.end_session(session_id) is EndResult.ENDED:
                    ended.append(session_id)
            remaining = lessons_to_end(await self._lessons.sessions(tx, child_id, now - LOOKBACK), taught)
            # the time is read again: the lessons were ended after `now` was read
            outcome = E.decide(register, E.OpenDelayWindow(child_id, remaining, self._clock.now()), protocol)
            if isinstance(outcome, Rejection):
                return WindowResult(child_id, WindowStatus.BLOCKED, tuple(ended), remaining)
            await tx.append(stream, outcome)
            return WindowResult(child_id, WindowStatus.OPENED, tuple(ended))

    async def run_all(self) -> tuple[WindowResult, ...]:
        """Every active child of the register, one transaction each."""
        async with self._uow.begin() as tx:
            register = E.fold(await tx.read(register_stream(self._register_id)))
        if register is None:
            return ()
        return tuple([await self.run_for(e.child_id) for e in register.enrollments if e.status is EnrollmentStatus.ACTIVE])
