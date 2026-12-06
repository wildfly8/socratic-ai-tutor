"""The protocol's calendar, relative to each learner's enrollment (specs/008-outcomes FR-OUT-5, OUT-Q5, pilot-protocol.md "Procedure").

Day 0 is the day a learner is enrolled and sits the pre-test; days 1 to 14 are the teaching window; day 15 is the immediate post-test and
the first day of the delay window; the delayed post-test comes at least seven days after the last exposure of each assessed claim (OUT-I4),
so at the earliest on day 22. Every number here counts days from the learner's own enrollment day. The only calendar dates are the owner's
(OUT-Q5): the days on which enrollment is open and the blackout days on which no assessment is given; the draft has none of them, and a
protocol without the enrollment days cannot be locked.

The day is the learners' calendar day: the UTC time plus a fixed offset in minutes (zero unless the owner decides otherwise), so that no
time-zone database is read and a day never depends on the machine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

MIN_EXPOSURE_GAP_DAYS = 7  # OUT-I4: a delayed question waits 7 days after the claim's last exposure
TEACHING_DAYS = 14  # FR-OUT-5: the teaching window is days 1 to 14, the fourteen days that SC-OUT-5 counts (OUT-D18)


class AssessmentKind(Enum):
    PRE = "pre"  # day 0
    POST = "post"  # the immediate post-test, day 15
    DELAYED = "delayed"  # the delayed post-test


@dataclass(frozen=True)
class DayWindow:
    """Days from the learner's enrollment day, inclusive; no `last` is a window that stays open."""

    first: int
    last: int | None = None

    def __post_init__(self) -> None:
        if self.first < 0 or (self.last is not None and self.last < self.first):
            raise ValueError("a window starts on or after day 0 and ends on or after the day it starts")

    def contains(self, day: int) -> bool:
        return self.first <= day and (self.last is None or day <= self.last)

    @property
    def length(self) -> int | None:
        return None if self.last is None else self.last - self.first + 1


@dataclass(frozen=True)
class CalendarWindow:
    """The owner's dates on which enrollment is open, inclusive."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("a window ends on or after the day it starts")

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class ScheduleRules:
    utc_offset_minutes: int = 0
    pre: DayWindow = DayWindow(0, 0)
    teaching: DayWindow = DayWindow(1, TEACHING_DAYS)
    immediate_post: DayWindow = DayWindow(15, 15)
    delay_window_start: int = 15  # the day from which a learner's sessions are of set C only
    delayed_post: DayWindow = DayWindow(15 + MIN_EXPOSURE_GAP_DAYS)
    enrollment: CalendarWindow | None = None  # the owner's dates (OUT-Q5)
    blackout: tuple[date, ...] = ()  # the owner's days with no assessment

    def local_day(self, at: datetime) -> date:
        """The learners' calendar day of a UTC time."""
        return (at + timedelta(minutes=self.utc_offset_minutes)).date()

    def day_of(self, enrolled_at: datetime, at: datetime) -> int:
        """The day number of `at` for a learner enrolled at `enrolled_at`: 0 on the enrollment day."""
        return (self.local_day(at) - self.local_day(enrolled_at)).days

    def window_for(self, kind: AssessmentKind) -> DayWindow:
        if kind is AssessmentKind.PRE:
            return self.pre
        if kind is AssessmentKind.POST:
            return self.immediate_post
        return self.delayed_post

    def assessment_allowed(self, kind: AssessmentKind, enrolled_at: datetime, at: datetime) -> bool:
        """Whether an assessment of this kind may be given to this learner at this time: on a day of its window, not on a blackout day."""
        return self.window_for(kind).contains(self.day_of(enrolled_at, at)) and self.local_day(at) not in self.blackout

    def enrollment_open(self, at: datetime) -> bool:
        return self.enrollment is not None and self.enrollment.contains(self.local_day(at))

    def problems(self) -> tuple[str, ...]:
        """Why this calendar cannot be locked: no enrollment days, the steps out of order, a delayed test that cannot keep the seven
        days, a teaching window that is not fourteen days."""
        problems = []
        if self.enrollment is None:
            problems.append("enrollment_days_missing")
        if not (self.pre.last is not None and self.pre.last < self.teaching.first and self.teaching.last is not None
                and self.teaching.last < self.immediate_post.first and self.teaching.last < self.delay_window_start):
            problems.append("schedule_out_of_order")
        if self.delayed_post.first < self.delay_window_start + MIN_EXPOSURE_GAP_DAYS:
            problems.append("delayed_test_too_soon")
        if self.teaching.length != TEACHING_DAYS:
            problems.append("teaching_window_length")
        return tuple(problems)
