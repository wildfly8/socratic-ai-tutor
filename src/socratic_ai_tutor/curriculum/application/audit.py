"""The audits of the curriculum (specs/003-curriculum SC-CUR-2, SC-CUR-4, SC-CUR-5; tasks T090, T110).

Each audit reads what is stored and names what breaks a success criterion, by id and reason, never by text; none changes anything.

* `audit_retrieval` (SC-CUR-2): every material a retrieval returned must be a row of the pinned version's index, attached to the question
  asked about, of a usage the phase allows. A draft has no rows (they are written only by the publication transaction, S1), an assessment
  question has the usage `assessment` and an explanation material is not allowed in the phase `pre`: each is a violation.
* `audit_approvals` (SC-CUR-4): every unit of a published or retired version that the drafting step proposed has a reviewer's approval of
  its published hash. The authorship of a unit that no record names counts as unknown and is reported too.
* `audit_provenance` (SC-CUR-5): every published or retired inquiry's provenance names an essay the admission policy admits from the
  export. What changed in the essay since is the drift check's (`importer.drift`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ..domain.content import ALLOWED_USAGES, Authorship, provenance_ok
from ..domain.inquiry import FROZEN
from .admission import Excluded, consider
from .ports import InquiryRepository, KnowledgeBase, RetrievalIndex, RetrievalLogEntry, ReviewerDirectory

# --- SC-CUR-2 ----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    entry: RetrievalLogEntry
    material_id: str
    reason: Literal["not_in_index", "usage_not_allowed"]


def audit_retrieval(entries: Iterable[RetrievalLogEntry], index: RetrievalIndex) -> list[Violation]:
    found: list[Violation] = []
    for entry in entries:
        allowed = ALLOWED_USAGES.get(entry.phase, ())
        rows = {row.unit_id: row for row in index.rows_of(entry.inquiry_id, entry.version, entry.content_hash)
                if row.question_id == entry.question_id}
        for material_id in entry.material_ids:
            row = rows.get(f"material.{material_id}")
            if row is None:
                found.append(Violation(entry, material_id, "not_in_index"))
            elif row.usage not in allowed:
                found.append(Violation(entry, material_id, "usage_not_allowed"))
    return found


# --- SC-CUR-4 ----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ApprovalGap:
    inquiry_id: str
    version: int
    unit_id: str
    reason: Literal["unapproved", "not_a_reviewer", "authorship_unknown"]


def audit_approvals(inquiries: InquiryRepository, reviewers: ReviewerDirectory | None = None) -> list[ApprovalGap]:
    """Every AI-drafted unit of every published or retired version, checked for an approval at its published hash. With a directory, the
    approval must also be a person's of the directory (A4)."""
    found: list[ApprovalGap] = []
    for state in inquiries.all_versions():
        if state.status not in FROZEN:
            continue
        for unit in state.content.units:
            author = state.author_of(unit.unit_id)
            if author is None:
                found.append(ApprovalGap(state.inquiry_id, state.version, unit.unit_id, "authorship_unknown"))
                continue
            if author.authorship is not Authorship.AI_DRAFTED:
                continue
            signers = [a.reviewer_id for a in state.approvals if a.unit_id == unit.unit_id and a.hash == unit.hash]
            if not signers:
                found.append(ApprovalGap(state.inquiry_id, state.version, unit.unit_id, "unapproved"))
            elif reviewers is not None and not any(reviewers.is_reviewer(signer) for signer in signers):
                found.append(ApprovalGap(state.inquiry_id, state.version, unit.unit_id, "not_a_reviewer"))
    return found


# --- SC-CUR-5 ----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProvenanceGap:
    inquiry_id: str
    version: int
    reason: Literal["no_provenance", "not_in_export", "not_admitted"]
    detail: str | None = None  # the admission policy's reason for `not_admitted`


def audit_provenance(inquiries: InquiryRepository, kb: KnowledgeBase) -> list[ProvenanceGap]:
    """Every published or retired version's provenance, checked against the export: well formed, listed by the export and admitted."""
    listed = {document.document_id: document for document in kb.documents()}
    found: list[ProvenanceGap] = []
    for state in inquiries.all_versions():
        if state.status not in FROZEN:
            continue
        origin = state.content.source.origin
        if origin is None or not provenance_ok(origin):
            found.append(ProvenanceGap(state.inquiry_id, state.version, "no_provenance"))
            continue
        document = listed.get(origin.document_id)
        if document is None:
            found.append(ProvenanceGap(state.inquiry_id, state.version, "not_in_export"))
            continue
        decision, _ = consider(kb, document)
        if isinstance(decision, Excluded):
            found.append(ProvenanceGap(state.inquiry_id, state.version, "not_admitted", decision.reason))
    return found
