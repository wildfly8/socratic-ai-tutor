"""The ports other contexts call (001-tutoring contracts/ports.md, curriculum-api.md): types only, no behaviour."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from .types import (
    AssessmentAssets,
    Asset,
    ItemRef,
    NoPlan,
    PlanRef,
    ProgressView,
    PublishedItem,
    PublishedPlan,
)


class Retrieval(Protocol):
    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]:
        """Approved teaching assets of the pinned plan version only, for a step (CUR-P1); variants tagged with the
        learner's interests first. A reference that names no published version gets an empty list."""


class CurriculumPort(Protocol):
    def next_plan(self, course_id: str, progress: ProgressView) -> PublishedPlan | NoPlan: ...

    def items(self, refs: Sequence[ItemRef]) -> list[PublishedItem]:
        """The published items, with leak specs and fallbacks; raises `UnknownItem` for a reference no published plan holds."""

    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]: ...


class AssessmentPort(Protocol):
    def assessment_assets(self, word_set: str) -> list[AssessmentAssets]:
        """The assessment pictures and prompts of the published words of set A or B (`008-outcomes`)."""


class WordLabels(Protocol):
    async def labels(self, item_ids: Sequence[str]) -> Mapping[str, str]:
        """The word each item teaches, as written in English, by item id: what `002-learner-progress` puts in the guardian's
        text. An id that no published plan holds is left out of the answer, not an error."""
