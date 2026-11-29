"""`CurriculumPort`, `AssessmentPort` and `WordLabels`: what `001-tutoring`, `002` and `008-outcomes` read (contracts/curriculum-api.md).

A session pins the plan version it starts on; `next_plan` returns the latest published version of the course's next plan, and
the session never sees a later one (CUR-I3). Items are read from the published version that holds them; an item version is
published once and says the same in every plan version that includes it (`PlanWorkflow.publish` enforces that).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..contracts import types as published
from ..domain.plan import PlanVersion, Status
from . import published as mapping
from .ports import CourseRepository, PlanRepository
from .retrieval import RetrievalService

FROZEN = (Status.PUBLISHED, Status.RETIRED)


class CurriculumReader:
    def __init__(self, plans: PlanRepository, courses: CourseRepository, retrieval: RetrievalService) -> None:
        self._plans = plans
        self._courses = courses
        self._retrieval = retrieval

    def next_plan(self, course_id: str, progress: published.ProgressView) -> published.PublishedPlan | published.NoPlan:
        course = self._courses.get(course_id)
        if course is None:
            return published.NoPlan("unknown_course")
        upcoming = next((plan for plan in course.plans if plan.plan_id not in progress.completed_plans), None)
        if upcoming is None:
            return published.NoPlan("course_complete")
        needed = {first for first, then in course.prerequisites if then in upcoming.introduces}
        if not needed <= progress.introduced_items:
            return published.NoPlan("blocked")
        current = [v for v in self._plans.versions(upcoming.plan_id) if v.status is Status.PUBLISHED]
        if not current:
            return published.NoPlan("unpublished")
        return mapping.plan(max(current, key=lambda version: version.version))

    def _holder(self, ref: published.ItemRef) -> PlanVersion | None:
        holders = [v for v in self._plans.all_versions() if v.status in FROZEN and any(
            (item.ref.item_id, item.ref.version) == (ref.item_id, ref.version) for item in v.content.items)]
        return min(holders, key=lambda version: (version.plan_id, version.version), default=None)

    def items(self, refs: Sequence[published.ItemRef]) -> list[published.PublishedItem]:
        found = []
        for ref in refs:
            holder = self._holder(ref)
            if holder is None:
                raise published.UnknownItem(f"{ref.item_id}@{ref.version}")
            source = next(item for item in holder.content.items if item.ref.item_id == ref.item_id and item.ref.version == ref.version)
            found.append(mapping.item(holder, source))
        return found

    def retrieve(
        self, plan_ref: published.PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()
    ) -> list[published.Asset]:
        return self._retrieval.retrieve(plan_ref, step, k, interests=interests)

    def assessment_assets(self, word_set: str) -> list[published.AssessmentAssets]:
        """The assessment pictures of the words of `word_set` that a published plan holds, once per item version."""
        latest: dict[tuple[str, int], tuple[PlanVersion, object]] = {}
        for version in sorted(self._plans.all_versions(), key=lambda v: (v.plan_id, v.version)):
            if version.status is not Status.PUBLISHED:
                continue
            for source in version.content.items:
                if source.word_set == word_set and source.assessment is not None:
                    latest.setdefault((source.ref.item_id, source.ref.version), (version, source))
        found = []
        for _, (version, source) in sorted(latest.items()):
            spec = source.assessment  # type: ignore[attr-defined]
            found.append(published.AssessmentAssets(
                mapping.item_ref(source.ref),  # type: ignore[attr-defined]
                word_set,
                tuple(mapping.asset(version.content.asset(a)) for a in spec.choices),  # type: ignore[arg-type]
                spec.target,
                version.content.asset(spec.prompt).content if spec.prompt else None,
            ))
        return found

    async def labels(self, item_ids: Sequence[str]) -> Mapping[str, str]:
        """The word each item teaches, by item id (`WordLabels`, progress T040): the lexeme of its newest published or
        retired version. An id that no published plan holds is left out."""
        wanted = set(item_ids)
        rows = sorted(
            (item.ref.version, item.item_id, item.leak_spec.lexeme)
            for version in self._plans.all_versions()
            if version.status in FROZEN
            for item in version.content.items
            if item.item_id in wanted
        )
        return {item_id: lexeme for _, item_id, lexeme in rows}  # the newest version's row comes last and wins
