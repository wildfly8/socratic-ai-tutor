"""Retrieval by question and phase (specs/003-curriculum FR-CUR-5, CUR-D35, invariants.md CUR-P1).

`retrieve(ref, question_id, k, phase)` returns approved teaching material of the pinned version attached to the question: the `scaffold`
materials for the phase `pre` (the default, so that a caller that names no phase cannot be handed the explanation), the `scaffold` and
then the `explanation` materials for `explain`; never a draft, never an assessment question; at most `k`; an empty list for a reference
that names no published or retired version or whose content hash is not that version's.

The index is read with the predicate of S3 (inquiry id, version, content hash, question and the usages the phase allows); the version's
stored content then gives each row its material, in the inquiry's order. Rows exist only for versions the `Publish` transaction wrote (S1).
"""

from __future__ import annotations

from ..contracts.types import InquiryRef, Material
from ..domain.content import ALLOWED_USAGES, Phase
from ..domain.inquiry import FROZEN
from .ports import InquiryRepository, RetrievalIndex, RetrievalLog, RetrievalLogEntry
from .published import material_of


class RetrievalService:
    def __init__(self, inquiries: InquiryRepository, index: RetrievalIndex, log: RetrievalLog | None = None) -> None:
        self._inquiries = inquiries
        self._index = index
        self._log = log

    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        usages = ALLOWED_USAGES.get(phase)
        if usages is None:
            raise ValueError("a phase is pre or explain")
        if isinstance(k, bool) or not isinstance(k, int):
            raise ValueError("k is a whole number")
        state = self._inquiries.get(ref.inquiry_id, ref.version)
        if state is None or state.status not in FROZEN:
            return []
        if state.published_hash != ref.content_hash or state.content_hash != ref.content_hash:
            return []
        rows = self._index.query(ref.inquiry_id, ref.version, ref.content_hash, question_id, usages)
        wanted = {row.unit_id for row in rows}
        held = [(usages.index(material.usage), position, material) for position, material in enumerate(state.content.materials)
                if f"material.{material.material_id}" in wanted and material.question_id == question_id and material.usage in usages]
        held.sort(key=lambda entry: entry[:2])
        found = [material_of(material) for _, _, material in held[: max(k, 0)]]
        if self._log is not None:
            ids = tuple(material.material_id for material in found)
            self._log.record(RetrievalLogEntry(ref.inquiry_id, ref.version, ref.content_hash, question_id, phase, ids))
        return found
