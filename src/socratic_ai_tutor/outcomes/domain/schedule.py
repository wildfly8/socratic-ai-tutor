"""The protocol's calendar (specs/008-outcomes FR-OUT-5, pilot-protocol.md "Procedure"; local dates in Korea).

Korea has no daylight saving time, so the local day is the UTC time plus a fixed offset (540 minutes for the pilot): no time-zone
database is read. The windows are inclusive. The pre-test (day 0) is taken in the enrollment week, the immediate post-test right
after the teaching window, the delayed post-test at least seven days after the delay window opens (OUT-I4), and no assessment is
given on a blackout day (Seollal).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

MIN_EXPOSURE_GAP_DAYS = 7  # OUT-I4: a delayed item waits 7 days after the word's last exposure
TEACHING_DAYS = 14  # FR-OUT-5: the teaching window is days 1 to 14, the fourteen days that SC-OUT-5 counts (OUT-D18)


class AssessmentKind(Enum):
    PRE = "pre"  # day 0
    POST = "post"  # the immediate post-test, day 15
    DELAYED = "delayed"  # the delayed post-test


@dataclass(frozen=True)
class DateWindow:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("a window ends on or after the day it starts")

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class ScheduleRules:
    utc_offset_minutes: int
    enrollment: DateWindow  # enrollment, onboarding and the pre-test
    teaching: DateWindow  # days 1 to 14
    immediate_post: DateWindow
    delay_window_start: date
    delayed_post: DateWindow
    blackout: tuple[date, ...] = ()

    def local_day(self, at: datetime) -> date:
        """The learners' calendar day of a UTC time."""
        return (at + timedelta(minutes=self.utc_offset_minutes)).date()

    def window_for(self, kind: AssessmentKind) -> DateWindow:
        if kind is AssessmentKind.PRE:
            return self.enrollment
        if kind is AssessmentKind.POST:
            return self.immediate_post
        return self.delayed_post

    def assessment_allowed(self, kind: AssessmentKind, at: datetime) -> bool:
        """Whether an assessment of this kind may be given at this time: inside its window and not on a blackout day."""
        day = self.local_day(at)
        return self.window_for(kind).contains(day) and day not in self.blackout

    def problems(self) -> tuple[str, ...]:
        """Why this calendar cannot be locked: the steps are out of order, or the delayed test cannot satisfy the seven days."""
        problems = []
        if not (self.enrollment.end < self.teaching.start and self.teaching.end < self.immediate_post.start
                and self.teaching.end < self.delay_window_start):
            problems.append("schedule_out_of_order")
        if self.delayed_post.start < self.delay_window_start + timedelta(days=MIN_EXPOSURE_GAP_DAYS):
            problems.append("delayed_test_too_soon")
        if (self.teaching.end - self.teaching.start).days + 1 != TEACHING_DAYS:
            problems.append("teaching_window_length")
        return tuple(problems)
