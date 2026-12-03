"""What the progress context offers other contexts: the only module other contexts may import from it (constitution, Dependency
Rules). Types and Protocols only; the standard library, the shared kernel and the contracts of the contexts it conforms to.

- `ProgressPort`: what `001-tutoring`'s lesson assembly reads (specs/001-tutoring contracts/ports.md): the words due for review
  (`due_reviews`) and the learner's progress (`progress_view`). Progress is kept per curriculum item, so a word carries the version
  the child last met, not a version of its own.
- `ProgressView.for_curriculum`: the conversion into the `ProgressView` that `003-curriculum`'s `next_plan` takes (the two types are
  two contexts' languages: progress knows words, the curriculum asks which items are introduced and which plans are completed;
  LRN-2026-11-29, CUR-Q7). Progress does not see plans, so the plans a learner has completed are the caller's to name: `001` knows
  the plan of every lesson it closed `Completed`.
- `GuardianReports`: what the parent portal of `004-family` serves a guardian (FR-LRN-6, FR-LRN-7): a closed record of facts
  (`GuardianReportView`) and its Korean or English text from fixed templates. A guardian is served only a child in their
  `GuardianScope` (`009-platform` PLT-P2).

`ItemRef` is `curriculum.contracts.ItemRef` (progress conforms to it: LRN-2026-11-29, specs/003-curriculum contracts/curriculum-api.md).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from socratic_ai_tutor.curriculum.contracts import ItemRef
from socratic_ai_tutor.curriculum.contracts import ProgressView as CurriculumProgressView
from socratic_ai_tutor.shared.childdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope

__all__ = [
    "DatedWord", "DueReviews", "GuardianReportView", "GuardianReports", "ItemRef", "Language", "ProgressPort", "ProgressView",
    "ReportPeriodView", "WordProgress", "WordStateName",
]

Language = Literal["ko", "en"]
WordStateName = Literal["Introduced", "Practicing", "Mastered"]


@dataclass(frozen=True)
class WordProgress:
    """One word the child has met: where it stands and when it is due for review."""

    item_id: str
    version: int  # the version of the item the child last met
    state: WordStateName
    box: int  # Leitner box 1 to 5
    last_at: datetime  # UTC: the time of the last evidence
    next_review_at: datetime  # UTC


@dataclass(frozen=True)
class ProgressView:
    learner_id: str
    words: tuple[WordProgress, ...]  # the words with evidence, by item id

    def word(self, item_id: str) -> WordProgress | None:
        return next((w for w in self.words if w.item_id == item_id), None)

    def met(self) -> frozenset[str]:
        return frozenset(w.item_id for w in self.words)

    def mastered(self) -> frozenset[str]:
        return frozenset(w.item_id for w in self.words if w.state == "Mastered")

    def for_curriculum(self, completed_plans: Iterable[str] = ()) -> CurriculumProgressView:
        """What `CurriculumPort.next_plan` takes: the items the learner has met (a word with evidence is introduced) and the plans
        the caller says are completed. Ids only: no learner, no state and no time cross to the curriculum."""
        return CurriculumProgressView(completed_plans=frozenset(completed_plans), introduced_items=self.met())


@dataclass(frozen=True)
class DatedWord:
    item_id: str
    day: date  # the learner's local day


@dataclass(frozen=True)
class ReportPeriodView:
    start: date
    end: date  # both days included


@dataclass(frozen=True)
class GuardianReportView:
    """What a guardian report states, and nothing else: no feeling, attention, effort, frustration, comparison, score or text
    that a model wrote (LRN-I4). The fields are those of the report the progress context stores, fact for fact."""

    learner_id: str
    cut_off: int  # the evidence and lesson facts applied up to this version are the ones it states
    period: ReportPeriodView | None  # the lessons and minutes are those of this period; none: the whole history
    met: tuple[DatedWord, ...]  # words met, each with the day of the first evidence
    recalled: tuple[DatedWord, ...]  # words recalled on their own (independent, confidently heard), with the first such day
    mastered: tuple[str, ...]
    lessons_completed: int
    active_minutes: int  # whole minutes


class ProgressPort(Protocol):
    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ItemRef]:
        """The words whose next review time has come, most overdue first, at most `limit` (FR-LRN-4); none for a learner whose
        consent is not active."""

    async def progress_view(self, learner_id: str) -> ProgressView: ...


DueReviews = ProgressPort  # the name `001`'s relation table uses for the same port


class GuardianReports(Protocol):
    async def view(self, scope: GuardianScope, child_id: str, period: ReportPeriodView | None = None) -> GuardianReportView:
        """The report of the child's current progress; raises `ScopeError` for a child who is not in the guardian's scope."""

    async def text(self, scope: GuardianScope, child_id: str, language: Language, period: ReportPeriodView | None = None,
                   child_name: Nickname | None = None) -> str:
        """The same report in Korean or English, from fixed templates (LRN-D6)."""
