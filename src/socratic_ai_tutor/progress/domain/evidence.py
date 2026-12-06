"""Evidence records and session facts: all that the progress context keeps of a session (specs/002-learner-progress
invariants.md, "The model"; LRN-D4, LRN-D6, LRN-D14, LRN-I4 S4.4).

An evidence record has exactly the fields below: the understanding evidence of one resolved question about one concept
(`001-tutoring`'s `QuestionResolved@v2`, whose `evidence` is decided by its domain and read here as it is, LRN-D14). The
tutoring context also publishes the scaffold level, the follow-up and frustration counts, the grade and the label of every
contribution; intake drops them (S4.4), so no feeling, attention or perception value exists here to be reported. Progress is kept
per concept: the inquiry and its version are carried only so that the progress view can say where a concept was last met and
which claims were resolved (LRN-D4).

Nothing here does I/O or reads a clock; the learner's local day is computed at intake (`application/intake.py`) and arrives as a
value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id


class Outcome(Enum):
    INDEPENDENT = "independent"  # the learner's own words, covering the claim, confidently heard, little scaffolding
    UNVERIFIED = "unverified"  # the same, but hedged or not confidently heard: not good enough to promote or to demote
    SUPPORTED = "supported"  # an articulation after an example or a partial explanation
    EXPLAINED = "explained"  # the tutor explained the claim


EvidenceKey = tuple[datetime, str, str]  # the canonical order of evidence: `(occurredAt, eventId, concept)` (LRN-D1)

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
    concept_id: str
    session_id: str
    inquiry_id: str
    inquiry_version: int
    claim_id: str
    outcome: Outcome
    occurred_at: datetime
    local_day: date

    def __post_init__(self) -> None:
        require_id(self.event_id, "an event id")
        require_id(self.concept_id, "a concept id")
        require_id(self.session_id, "a session id")
        require_id(self.inquiry_id, "an inquiry id")
        if isinstance(self.inquiry_version, bool) or not isinstance(self.inquiry_version, int) or self.inquiry_version < 1:
            raise ValueError("an inquiry version is a positive integer")
        require_id(self.claim_id, "a claim id")
        if not isinstance(self.outcome, Outcome):
            raise ValueError("outcome is one of the four outcomes")
        require_utc(self.occurred_at, "occurred_at")
        require_local_day(self.local_day, self.occurred_at)

    @property
    def key(self) -> EvidenceKey:
        return (self.occurred_at, self.event_id, self.concept_id)

    @property
    def identity(self) -> tuple[str, str]:
        """What makes two records the same record: the event and the concept (LRN-I1 S1; A1)."""
        return (self.event_id, self.concept_id)


@dataclass(frozen=True)
class SessionFact:
    """A closed session, from `tutoring.lifecycle`: the facts of `Life` in LRN-I4 (sessions completed, active time)."""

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
