"""The guardian report: a closed record of typed fields, built from facts only (specs/002-learner-progress LRN-D6, LRN-I4,
FR-LRN-6).

A report states which words the child met (and the day), which words the child recalled on their own (and the day), which
words are mastered, and how many lessons were completed and how many whole active minutes were spent. It has no field for a
feeling, attention, effort, frustration, comparison, score or free text, and no model writes or rephrases it; the Korean
and English wording is a fixed template over these fields (`application/templates.py`).

`build_report` is a pure function of the evidence, the word snapshots and the lesson facts of one snapshot of the
learner's progress (S4.1, S4.2); the cut-off is that snapshot's version.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from socratic_ai_tutor.shared.ids import require_id

from .evidence import Evidence, LessonFact, Outcome
from .word import WordSnapshot, WordState


@dataclass(frozen=True)
class DatedItem:
    item_id: str
    day: date  # the learner's local day


@dataclass(frozen=True)
class ReportPeriod:
    """A run of local days, both ends included: the week of a weekly report."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if any(not isinstance(day, date) or isinstance(day, datetime) for day in (self.start, self.end)):
            raise ValueError("a period starts and ends on dates")
        if self.end < self.start:
            raise ValueError("a period ends on or after its start day")

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    @classmethod
    def week_of(cls, day: date) -> ReportPeriod:
        """The week, Monday to Sunday, that holds `day`."""
        monday = day - timedelta(days=day.weekday())
        return cls(monday, monday + timedelta(days=6))


@dataclass(frozen=True)
class GuardianReport:
    learner_id: str
    cut_off: int  # the version of the snapshot rendered: the evidence and lesson facts applied up to it (LRN-I4)
    period: ReportPeriod | None  # the lessons and minutes are those of this period; none means the whole history
    met: tuple[DatedItem, ...]  # every item with evidence, with the day of the first
    recalled: tuple[DatedItem, ...]  # every item with an independent recall, with the day of the first
    mastered: tuple[str, ...]  # every item whose word is mastered
    lessons_completed: int
    active_minutes: int  # whole minutes of the active time of every closed lesson

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        for name in ("cut_off", "lessons_completed", "active_minutes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} is a non-negative integer")


def build_report(learner_id: str, version: int, evidence: Iterable[Evidence], words: Mapping[str, WordSnapshot],
                 lessons: Iterable[LessonFact], period: ReportPeriod | None) -> GuardianReport:
    met: dict[str, date] = {}
    recalled: dict[str, date] = {}
    for e in sorted(evidence, key=lambda record: record.key):  # the first evidence of an item, in canonical order
        met.setdefault(e.item_id, e.local_day)
        if e.outcome is Outcome.INDEPENDENT:
            recalled.setdefault(e.item_id, e.local_day)
    closed = [fact for fact in lessons if period is None or period.contains(fact.local_day)]
    return GuardianReport(
        learner_id=learner_id,
        cut_off=version,
        period=period,
        met=_dated(met),
        recalled=_dated(recalled),
        mastered=tuple(sorted(item for item, word in words.items() if word.state is WordState.MASTERED)),
        lessons_completed=sum(1 for fact in closed if fact.completed),
        active_minutes=sum(fact.active_seconds for fact in closed) // 60,
    )


def _dated(days: Mapping[str, date]) -> tuple[DatedItem, ...]:
    return tuple(DatedItem(item, day) for day, item in sorted((day, item) for item, day in days.items()))
