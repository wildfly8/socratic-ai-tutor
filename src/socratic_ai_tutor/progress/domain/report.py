"""The progress report: a closed record of typed fields, built from facts only (specs/002-learner-progress LRN-D6, LRN-D16, LRN-I4,
FR-LRN-6).

A report states which concepts the learner met (and the day), which concepts the learner put into their own words (and the day),
which concepts are understood, and how many sessions were completed and how many whole active minutes were spent. It has no field
for a feeling, attention, effort, difficulty, comparison, score, percentage, ranking, streak or free text, and no model writes or
rephrases it; the English wording is a fixed template over these fields (`application/templates.py`). The learner and, for a
minor, the guardian are audiences of the rendering, not fields: one snapshot gives both texts (LRN-D16).

`build_report` is a pure function of the evidence, the concept snapshots and the session facts of one snapshot of the learner's
progress (S4.1, S4.2); the cut-off is that snapshot's version.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from socratic_ai_tutor.shared.ids import require_id

from .concept import ConceptSnapshot, ConceptState
from .evidence import Evidence, Outcome, SessionFact


@dataclass(frozen=True)
class DatedConcept:
    concept_id: str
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
class ProgressReport:
    learner_id: str
    cut_off: int  # the version of the snapshot rendered: the evidence and session facts applied up to it (LRN-I4)
    period: ReportPeriod | None  # the sessions and minutes are those of this period; none means the whole history
    met: tuple[DatedConcept, ...]  # every concept with evidence, with the day of the first
    articulated: tuple[DatedConcept, ...]  # every concept with an independent record, with the day of the first
    understood: tuple[str, ...]  # every concept whose fold is understood
    sessions_completed: int
    active_minutes: int  # whole minutes of the active time of every closed session

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        for name in ("cut_off", "sessions_completed", "active_minutes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} is a non-negative integer")


def build_report(learner_id: str, version: int, evidence: Iterable[Evidence], concepts: Mapping[str, ConceptSnapshot],
                 sessions: Iterable[SessionFact], period: ReportPeriod | None) -> ProgressReport:
    met: dict[str, date] = {}
    articulated: dict[str, date] = {}
    for e in sorted(evidence, key=lambda record: record.key):  # the first evidence of a concept, in canonical order
        met.setdefault(e.concept_id, e.local_day)
        if e.outcome is Outcome.INDEPENDENT:
            articulated.setdefault(e.concept_id, e.local_day)
    closed = [fact for fact in sessions if period is None or period.contains(fact.local_day)]
    return ProgressReport(
        learner_id=learner_id,
        cut_off=version,
        period=period,
        met=_dated(met),
        articulated=_dated(articulated),
        understood=tuple(sorted(c for c, snapshot in concepts.items() if snapshot.state is ConceptState.UNDERSTOOD)),
        sessions_completed=sum(1 for fact in closed if fact.completed),
        active_minutes=sum(fact.active_seconds for fact in closed) // 60,
    )


def _dated(days: Mapping[str, date]) -> tuple[DatedConcept, ...]:
    return tuple(DatedConcept(concept, day) for day, concept in sorted((day, concept) for concept, day in days.items()))
