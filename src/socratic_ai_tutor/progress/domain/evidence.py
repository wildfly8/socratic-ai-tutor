"""Evidence records and lesson facts: all that the progress context keeps of a lesson (specs/002-learner-progress
invariants.md, "The model"; LRN-D4, LRN-D6, LRN-I4 S4.4).

An evidence record has exactly the fields below. The tutoring context also publishes the hint level, the frustration
count, the grade and the classification of an answer; intake drops them (S4.4), so no feeling, attention or perception
value exists here to be reported. Progress is kept per curriculum item: the item's version is carried only so that a
due review can say which version the child last met (LRN-D4).

Nothing here does I/O or reads a clock; the learner's local day is computed at intake (`application/intake.py`) and
arrives as a value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id


class Kind(Enum):
    INTRODUCTION = "introduction"  # the word's `Elicit` question was resolved
    RECALL = "recall"  # a `Check` question was resolved


class Outcome(Enum):
    ANSWERED = "answered"  # introduction: the child answered, after any number of hints
    REVEALED = "revealed"  # introduction: the tutor said the word
    INDEPENDENT = "independent"  # recall: no hint and a confidently heard answer
    UNVERIFIED = "unverified"  # recall: no hint, but the answer was heard doubtfully
    SUPPORTED = "supported"  # recall: correct after one or more hints
    FAILED = "failed"  # recall: the tutor said the word


OUTCOMES_OF = {
    Kind.INTRODUCTION: frozenset({Outcome.ANSWERED, Outcome.REVEALED}),
    Kind.RECALL: frozenset({Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED}),
}

EvidenceKey = tuple[datetime, str]  # the canonical order of evidence: `(occurredAt, eventId)` (LRN-D1)

MAX_ACTIVE_SECONDS = 86_400


def require_utc(value: object, what: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"{what} is a UTC time")


def require_local_day(day: object, at: datetime) -> None:
    """The local day is a date within a day of the UTC date: every time zone is within 14 hours of UTC."""
    if not isinstance(day, date) or isinstance(day, datetime) or abs((day - at.date()).days) > 1:
        raise ValueError("local_day is the local calendar day of the time")


@dataclass(frozen=True)
class Evidence:
    event_id: str
    session_id: str
    item_id: str
    item_version: int
    kind: Kind
    outcome: Outcome
    occurred_at: datetime
    local_day: date

    def __post_init__(self) -> None:
        require_id(self.event_id, "an event id")
        require_id(self.session_id, "a session id")
        require_id(self.item_id, "an item id")
        if isinstance(self.item_version, bool) or not isinstance(self.item_version, int) or self.item_version < 1:
            raise ValueError("an item version is a positive integer")
        if not isinstance(self.kind, Kind):
            raise ValueError("kind is an introduction or a recall")
        if not isinstance(self.outcome, Outcome) or self.outcome not in OUTCOMES_OF[self.kind]:
            raise ValueError("the outcome does not fit the kind")
        require_utc(self.occurred_at, "occurred_at")
        require_local_day(self.local_day, self.occurred_at)

    @property
    def key(self) -> EvidenceKey:
        return (self.occurred_at, self.event_id)


@dataclass(frozen=True)
class LessonFact:
    """A closed lesson, from `tutoring.lifecycle`: the facts of `Life` in LRN-I4 (lessons completed, active time)."""

    event_id: str
    session_id: str
    closed_at: datetime
    local_day: date
    completed: bool
    active_seconds: int

    def __post_init__(self) -> None:
        require_id(self.event_id, "an event id")
        require_id(self.session_id, "a session id")
        require_utc(self.closed_at, "closed_at")
        require_local_day(self.local_day, self.closed_at)
        if not isinstance(self.completed, bool):
            raise ValueError("completed is true or false")
        if (isinstance(self.active_seconds, bool) or not isinstance(self.active_seconds, int)
                or not 0 <= self.active_seconds <= MAX_ACTIVE_SECONDS):
            raise ValueError(f"active_seconds is between 0 and {MAX_ACTIVE_SECONDS}")
