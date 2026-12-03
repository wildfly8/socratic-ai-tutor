"""Retrieval of approved teaching assets for a step of a pinned plan version (specs/003-curriculum FR-CUR-5, CUR-P1, CUR-D5).

The MVP is structured, not semantic: the assets attached to the step, in the order of the plan. The index returns only rows
of exactly the pinned version, with its content hash, and only teaching assets (S3); this service trusts that predicate and
adds the learner's interests: variants tagged with an interest of the learner come first, assets tagged only for other
interests are left out, untagged assets follow. Semantic retrieval over approved assets is P2 behind the same port (CUR-Q4).
"""

from __future__ import annotations

from ..contracts import types as published
from . import published as mapping
from .ports import RetrievalIndex, RetrievalLog, RetrievalLogEntry


class RetrievalService:
    def __init__(self, index: RetrievalIndex, log: RetrievalLog | None = None) -> None:
        self._index = index
        self._log = log

    def retrieve(
        self, plan_ref: published.PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()
    ) -> list[published.Asset]:
        rows = self._index.query(plan_ref.plan_id, plan_ref.version, plan_ref.content_hash, step)
        assets = [mapping.asset(row.asset) for row in rows]
        preferred = [found for found in assets if found.tags & interests]
        generic = [found for found in assets if not found.tags]
        chosen = (preferred + generic)[: max(k, 0)]
        if self._log is not None:
            self._log.record(RetrievalLogEntry(plan_ref.plan_id, plan_ref.version, plan_ref.content_hash, step,
                                               tuple(found.asset_id for found in chosen)))
        return chosen
