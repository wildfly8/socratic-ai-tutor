"""What the progress context offers other contexts: the only module other contexts may import from it (constitution, Dependency
Rules). Types and Protocols only; the standard library, the shared kernel and the contracts of the contexts it conforms to
(specs/002-learner-progress contracts/progress-api.md).

- `ProgressPort`: what `001-tutoring`'s session assembly reads (specs/001-tutoring contracts/ports.md): the concepts due for review
  (`due_reviews`, as `ConceptRef`s) and the learner's progress (`progress_view`). Progress is kept per concept (LRN-D4), so a concept
  carries the inquiry and version in which it was last met, and the view lists the claims resolved per inquiry.
- `ProgressView.for_curriculum`: the conversion into the `ProgressView` that `003-curriculum`'s `next_inquiry` takes (the two types are
  two contexts' languages: progress knows concepts with their state, confidence and schedule, the curriculum asks which concepts are
  met and which claims are resolved, ids only; LRN-D12). The curriculum, which knows the claims of an inquiry, decides that an inquiry
  is complete.
- `LearnerReports`: what the learner's screen and the guardian portal of `004-family` serve (FR-LRN-6, FR-LRN-7): a closed record of
  facts (`ReportView`) and its text from fixed English templates, for the learner and, for a minor, the guardian (LRN-D16). A report
  is served only to the learner it concerns and a minor's guardian (`009-platform` PLT-P2).

`ConceptRef` is `curriculum.contracts.ConceptRef` (progress conforms to it).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Literal, Protocol

from socratic_ai_tutor.curriculum.contracts import ConceptRef
from socratic_ai_tutor.curriculum.contracts import ProgressView as CurriculumProgressView
from socratic_ai_tutor.shared.learnerdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

__all__ = [
    "Audience", "ConceptProgress", "ConceptRef", "ConceptStateName", "DatedConcept", "DueReviews", "LearnerReports", "ProgressPort",
    "ProgressView", "ReportPeriodView", "ReportView",
]

Audience = Literal["learner", "guardian"]
ConceptStateName = Literal["Met", "Practicing", "Understood"]


@dataclass(frozen=True)
class ConceptProgress:
    """One concept the learner has evidence for: where it stands and when it is due for review."""

    concept_id: str
    inquiry_id: str  # the inquiry and version in which the concept was last met, as `001` carries them on a claim
    inquiry_version: int
    state: ConceptStateName
    confidence: Literal["low", "high"]  # derived (LRN-D15); a concept with evidence is never "none"
    box: int  # Leitner box 1 to 5
    last_at: datetime  # UTC: the time of the last evidence
    next_review_at: datetime  # UTC


@dataclass(frozen=True)
class ProgressView:
    learner_id: str
    concepts: tuple[ConceptProgress, ...]  # the concepts with evidence, by concept id
    resolved_claims: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # inquiry id -> claim ids with evidence, any outcome

    def __post_init__(self) -> None:
        claims = {inquiry: tuple(ids) for inquiry, ids in self.resolved_claims.items()}
        object.__setattr__(self, "resolved_claims", MappingProxyType(claims))  # a copy that the caller's collections cannot change

    def concept(self, concept_id: str) -> ConceptProgress | None:
        return next((c for c in self.concepts if c.concept_id == concept_id), None)

    def met(self) -> frozenset[str]:
        return frozenset(c.concept_id for c in self.concepts)

    def understood(self) -> frozenset[str]:
        return frozenset(c.concept_id for c in self.concepts if c.state == "Understood")

    def for_curriculum(self) -> CurriculumProgressView:
        """What `CurriculumPort.next_inquiry` takes: the concepts the learner has met (a concept with evidence is met) and the claims
        resolved per inquiry. Ids only: no learner, no state, no time and no box cross to the curriculum."""
        return CurriculumProgressView(resolved_claims={inquiry: frozenset(claims) for inquiry, claims in self.resolved_claims.items()},
                                      met_concepts=self.met())


class ProgressPort(Protocol):
    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ConceptRef]:
        """The concepts whose next review time has come, most overdue first, at most `limit` (FR-LRN-4); none for a learner whose
        consent is not active."""

    async def progress_view(self, learner_id: str) -> ProgressView:
        """The learner's progress; empty for a learner whose consent is not active."""


DueReviews = ProgressPort  # the name some relation tables use for the same port


@dataclass(frozen=True)
class DatedConcept:
    concept_id: str
    day: date  # the learner's local day


@dataclass(frozen=True)
class ReportPeriodView:
    start: date
    end: date  # both days included


@dataclass(frozen=True)
class ReportView:
    """What a report states, and nothing else: no feeling, attention, effort, difficulty, comparison, score, percentage, ranking,
    streak or text that a model wrote (LRN-I4). The fields are those of the report the progress context stores, fact for fact."""

    learner_id: str
    cut_off: int  # the evidence and session facts applied up to this version are the ones it states
    period: ReportPeriodView | None  # the sessions and minutes are those of this period; none: the whole history
    met: tuple[DatedConcept, ...]  # every concept with evidence, with the day of the first
    articulated: tuple[DatedConcept, ...]  # concepts put into the learner's own words (an independent articulation), first such day
    understood: tuple[str, ...]
    sessions_completed: int
    active_minutes: int  # whole minutes


class LearnerReports(Protocol):
    async def view(self, scope: LearnerScope | GuardianScope, learner_id: str, period: ReportPeriodView | None = None) -> ReportView:
        """The report of the learner's current progress; raises `ScopeError` for a learner who is not in the scope: the learner
        themself, or the guardian of a minor."""

    async def text(self, scope: LearnerScope | GuardianScope, learner_id: str, audience: Audience,
                   period: ReportPeriodView | None = None, name: Nickname | None = None) -> str:
        """The same report from the fixed English templates (LRN-D6); the guardian's copy names the learner."""
