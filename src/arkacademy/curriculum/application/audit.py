"""The audit of retrieval logs against the index (specs/003-curriculum SC-CUR-2, task T090).

Every asset a retrieval returned must be a teaching row of the pinned version, attached to the step asked for. A violation is
reported by asset id; the log carries no learner and no interests.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..domain.content import Usage
from .ports import RetrievalIndex, RetrievalLogEntry


@dataclass(frozen=True)
class Violation:
    entry: RetrievalLogEntry
    asset_id: str
    reason: str  # not_in_index or not_teaching


def audit_retrieval(entries: Iterable[RetrievalLogEntry], index: RetrievalIndex) -> list[Violation]:
    found: list[Violation] = []
    for entry in entries:
        rows = {row.asset.asset_id: row for row in index.rows_of(entry.plan_id, entry.version, entry.content_hash)
                if row.step == entry.step}
        for asset_id in entry.asset_ids:
            row = rows.get(asset_id)
            if row is None:
                found.append(Violation(entry, asset_id, "not_in_index"))
            elif row.asset.usage is not Usage.TEACHING:
                found.append(Violation(entry, asset_id, "not_teaching"))
    return found
