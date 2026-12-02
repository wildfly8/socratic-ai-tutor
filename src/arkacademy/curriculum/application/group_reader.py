"""`GroupPlanPort`: what `011-facilitation` reads of a published group plan (specs/003-curriculum contracts/facilitation-moves.md; CUR-D20,
CUR-D25).

A class pins the plan version it starts on; a published version never changes (CUR-I3). Every text of a seed or an unreviewed plan carries
the `draft` mark until the owner approves it (CUR-D25): a **production** profile refuses to load a published plan that holds one, so that a
draft cannot reach a real class unmarked (`DraftTextRefused`; the mechanism of `004` FAM-D22). The default profile is production, so a
caller that forgets to choose is refused."""

from __future__ import annotations

from ..contracts import group as published_group
from ..domain.group import GroupPlanContent, draft_problems
from ..domain.plan import PlanVersion, Status
from . import published as mapping
from .ports import PlanRepository

FROZEN = (Status.PUBLISHED, Status.RETIRED)
PROFILES = ("development", "test", "production")


class GroupPlanReader:
    def __init__(self, plans: PlanRepository, profile: str = "production") -> None:
        if profile not in PROFILES:
            raise ValueError("a profile is development, test or production")
        self._plans = plans
        self._profile = profile

    def _check(self, version: PlanVersion) -> published_group.PublishedGroupPlan:
        content = version.content
        if self._profile == "production" and isinstance(content, GroupPlanContent) and (drafts := draft_problems(content)):
            raise published_group.DraftTextRefused(len(drafts))
        return mapping.group_plan(version)

    def published_plan(self, plan_id: str, version: int, content_hash: str) -> published_group.PublishedGroupPlan:
        """The published version a class pinned: exactly this version and this content hash, or `UnknownGroupPlan`."""
        found = self._plans.get(plan_id, version)
        if (found is None or found.status not in FROZEN or not isinstance(found.content, GroupPlanContent)
                or found.content_hash != content_hash):
            raise published_group.UnknownGroupPlan
        return self._check(found)

    def next_plan(self, course_id: str, roster_size: int) -> published_group.PublishedGroupPlan | None:
        """The newest published group plan of a course, or `None` when the roster is empty or there is none. (Which plan suits a roster of
        a given size, and twins by word set, are the class pilot's to decide, CUR-Q11.)"""
        if roster_size < 1:
            return None
        current = [v for v in self._plans.all_versions()
                   if v.status is Status.PUBLISHED and isinstance(v.content, GroupPlanContent) and v.content.course_id == course_id]
        if not current:
            return None
        return self._check(max(current, key=lambda version: (version.version, version.plan_id)))
