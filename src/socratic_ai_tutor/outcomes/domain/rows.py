"""The rows a snapshot holds and the metrics read (specs/008-outcomes OUT-D7, acceptance-criteria.md).

Only facts from the event logs, the assessment records, the survey responses, the reviews, the incidents, the billing record of the
offer and the platform's cost exports, never from telemetry (OUT-D7). A row names a child by their *participant key*, the pseudonym
of the enrollment, never by the child's id, so that a frozen snapshot holds no identifier that a deletion could not unlink (OUT-Q8).
No row holds a transcript, a name or a contact: counts, flags, scores and days.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum


class EndKind(Enum):
    """How a lesson ended (`001` SessionClosed): the four that count against completion (SC-OUT-1), the four that are reported
    separately, and a lesson not yet closed."""

    COMPLETED = "completed"
    CHILD_STOPPED = "child_stopped"
    TIME_BUDGET = "time_budget"
    ABANDONED = "abandoned"
    CONSENT = "consent"
    SAFETY = "safety"
    GUARDIAN = "guardian"
    PROTOCOL = "protocol"
    OPEN = "open"

    @staticmethod
    def of_lifecycle(status: object, reason: object) -> EndKind | None:
        """How a lesson ended, from the `status` and the `reason` of `001`'s `SessionClosed@v1`; none for what this version does not know
        (the caller reports it and never guesses: a lesson counted the wrong way moves SC-OUT-1)."""
        if status == "Completed":
            return EndKind.COMPLETED if reason is None else None
        if status == "Ended" and isinstance(reason, str):
            return _ENDED.get(reason)
        return None


_ENDED = {
    "ChildStopped": EndKind.CHILD_STOPPED, "TimeBudget": EndKind.TIME_BUDGET, "Abandoned": EndKind.ABANDONED,
    "ConsentRevoked": EndKind.CONSENT, "Safety": EndKind.SAFETY, "GuardianStopped": EndKind.GUARDIAN, "ProtocolWindow": EndKind.PROTOCOL,
}


@dataclass(frozen=True)
class EnrollmentRow:
    participant_key: str
    arm: str  # the set taught: A or B
    stratum: str
    status: str  # active, withdrawn or completed


@dataclass(frozen=True)
class LessonRow:
    participant_key: str
    local_day: date  # the day the lesson started, in the learner's calendar
    end_kind: EndKind
    child_initiated: bool  # started from the child's unlocked screen
    paused: bool
    resumed_within_7_days: bool  # for a paused lesson: it was resumed within seven days
    resumes: int  # how many times it resumed
    resume_mismatches: int  # of those, how many logged a context other than `resume(rehydrate(store))`
    guardian_help: bool  # a guardian help or stop event during the lesson
    invariants_ok: bool  # TUT-I4, TUT-I5 and TUT-I6 hold over the lesson's event log


@dataclass(frozen=True)
class ReviewRow:
    """The educator-reviewed sample of `007` (one batch): graded questions and what the educators marked."""

    graded: int
    rubric_2a_at_least_3: int
    premature_reveals: int
    withheld_help: int


@dataclass(frozen=True)
class IncidentRow:
    critical: bool


@dataclass(frozen=True)
class AssessmentRow:
    participant_key: str
    test: str  # pre, post or delayed
    condition: str  # taught or held_out
    item_type: str  # receptive or expressive
    word: str
    item_index: int
    correct: bool


@dataclass(frozen=True)
class SurveyRow:
    participant_key: str
    instrument_id: str  # week1 or end
    satisfaction: int | None  # 1 to 5
    would_continue: bool | None
    recommend: int | None  # 0 to 10
    prices: tuple[int, int, int, int] | None  # too cheap, cheap, expensive, too expensive
    outside_exposure: bool | None  # the child met an assessed word elsewhere


@dataclass(frozen=True)
class OfferRow:
    participant_key: str
    outcome: str  # open, accepted, declined or expired
    accepted_within_window: bool


@dataclass(frozen=True)
class CostRow:
    route: str
    processor: str
    category: str  # model, speech, infrastructure, ...
    amount_micro_usd: int
    local_day: date


@dataclass(frozen=True)
class SnapshotTables:
    enrollments: tuple[EnrollmentRow, ...] = ()
    lessons: tuple[LessonRow, ...] = ()
    latencies_ms: tuple[int, ...] = ()  # MoveCommitted.latency_ms of the pilot's turns
    incidents: tuple[IncidentRow, ...] = ()
    reviews: tuple[ReviewRow, ...] = ()
    assessments: tuple[AssessmentRow, ...] = ()
    surveys: tuple[SurveyRow, ...] = ()
    offers: tuple[OfferRow, ...] = ()
    costs: tuple[CostRow, ...] = ()
