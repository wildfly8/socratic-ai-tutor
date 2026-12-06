"""The audits of the success criteria (specs/003-curriculum SC-CUR-2, SC-CUR-4, SC-CUR-5): what is stored is read and what breaks a criterion is
named by id and reason, never by text, and nothing is changed.

A catalog the aggregate keeps is clean by construction, so the failing cases are made the way a real one would go wrong: a store edited by hand
(the approvals of a published version dropped), a reviewers' directory that changed after an approval, an export that lost an essay.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.adapters.kb_directory import body_hash
from socratic_ai_tutor.curriculum.adapters.memory import InMemoryReviewers, utc
from socratic_ai_tutor.curriculum.application.audit import (
    ApprovalGap,
    ProvenanceGap,
    Violation,
    audit_approvals,
    audit_provenance,
    audit_retrieval,
)
from socratic_ai_tutor.curriculum.application.ports import RetrievalLogEntry
from socratic_ai_tutor.curriculum.domain.content import ORIGIN_SYSTEM, Provenance
from socratic_ai_tutor.curriculum.domain.inquiry import Approval, InquiryVersion, Status, ai_drafted
from tests.integration.curriculum.fakes import BODY, REF, essay, export
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.property.curriculum.builders import DRAFTER, NOW, OWN, REVIEWER, SECOND_REVIEWER, build_content

CONTENT = build_content(2)


def entry(state: InquiryVersion, question: str, phase: str, *material_ids: str, content_hash: str | None = None) -> RetrievalLogEntry:
    return RetrievalLogEntry(state.inquiry_id, state.version, content_hash or str(state.published_hash), question, phase, material_ids)  # type: ignore[arg-type]


# --- SC-CUR-2: what retrieval returned ----------------------------------------------------------------------------------------------------


def published_with_retrievals() -> tuple[Rig, InquiryVersion]:
    rig = Rig()
    state = rig.publish_new(CONTENT)
    ref = rig.ref(state)
    for question in ("q1", "q2"):
        for phase in ("pre", "explain"):
            rig.retrieval.retrieve(ref, question, 5, phase=phase)  # type: ignore[arg-type]
    return rig, state


def test_what_retrieval_returned_in_both_phases_for_every_question_passes_the_audit() -> None:
    rig, _ = published_with_retrievals()
    assert len(rig.log.entries) == 4 and any(e.material_ids for e in rig.log.entries)
    assert audit_retrieval(rig.log.entries, rig.catalog) == [] and audit_retrieval([], rig.catalog) == []


def test_a_material_that_is_not_a_row_of_the_pinned_versions_index_is_a_violation() -> None:
    rig, state = published_with_retrievals()
    draft = rig.draft(CONTENT, "inquiry-2")  # a draft has no rows: they are written only by the publication transaction
    for bad in (
        entry(state, "q1", "pre", "m9z"),  # a material nobody wrote
        entry(state, "q1", "pre", "m2a"),  # a material of another question
        entry(state, "q1", "pre", "x1"),  # an assessment question
        entry(state, "q1", "pre", "m1a", content_hash="sha256:" + "0" * 64),  # another content hash than the pinned version's
        RetrievalLogEntry("inquiry-2", 1, draft.content.hash, "q1", "pre", ("m1a",)),  # a draft
        RetrievalLogEntry("inquiry-7", 1, "sha256:" + "7" * 64, "q1", "pre", ("m1a",)),  # an inquiry that does not exist
    ):
        material = bad.material_ids[0]
        assert audit_retrieval([bad], rig.catalog) == [Violation(bad, material, "not_in_index")], bad


def test_an_explanation_material_before_the_explanation_and_any_material_in_a_phase_that_does_not_exist_are_violations() -> None:
    rig, state = published_with_retrievals()
    before = entry(state, "q1", "pre", "m1a", "m1b")
    assert audit_retrieval([before], rig.catalog) == [Violation(before, "m1b", "usage_not_allowed")]  # the scaffold alone is allowed
    after = entry(state, "q1", "explain", "m1a", "m1b")
    assert audit_retrieval([after], rig.catalog) == []
    unknown = entry(state, "q1", "later", "m1a")
    assert audit_retrieval([unknown], rig.catalog) == [Violation(unknown, "m1a", "usage_not_allowed")]


def test_every_bad_material_of_every_entry_is_named_in_order_and_the_good_ones_are_not() -> None:
    rig, state = published_with_retrievals()
    first = entry(state, "q1", "pre", "m1a", "nothing", "m1b")
    second = entry(state, "q2", "pre", "m2b", "m2a")
    assert audit_retrieval([first, second], rig.catalog) == [
        Violation(first, "nothing", "not_in_index"), Violation(first, "m1b", "usage_not_allowed"), Violation(second, "m2b", "usage_not_allowed")]
    assert audit_retrieval(iter([second, first]), rig.catalog)[0].entry is second  # any iterable, read once, in order


def test_the_audit_names_ids_and_reasons_and_never_a_text() -> None:
    rig, state = published_with_retrievals()
    [violation] = audit_retrieval([entry(state, "q1", "pre", "m1b")], rig.catalog)
    shown = repr(violation)
    assert CONTENT.materials[1].text not in shown and CONTENT.title not in shown and violation.reason == "usage_not_allowed"


# --- SC-CUR-4: the approval of every AI-drafted unit that is published ----------------------------------------------------------------------


def published_ai_drafted(rig: Rig | None = None, inquiry_id: str = INQUIRY) -> tuple[Rig, InquiryVersion]:
    rig = rig or Rig()
    draft = rig.workflow.create_draft(inquiry_id, CONTENT, ai_drafted(CONTENT, REF))
    assert isinstance(draft, InquiryVersion)
    rig.approve_all(inquiry_id, draft.version)
    rig.workflow.submit(inquiry_id, draft.version)
    published = rig.workflow.publish(inquiry_id, draft.version)
    assert isinstance(published, InquiryVersion) and published.status is Status.PUBLISHED
    return rig, published


def units_of(state: InquiryVersion) -> list[str]:
    return [unit.unit_id for unit in state.content.units]


def test_an_ai_drafted_unit_that_a_reviewer_approved_at_its_published_hash_passes_with_and_without_the_directory() -> None:
    rig, _ = published_ai_drafted()
    assert audit_approvals(rig.catalog) == [] and audit_approvals(rig.catalog, rig.reviewers) == []
    assert audit_approvals(Rig().catalog) == []  # nothing stored


def test_a_published_version_whose_approvals_were_lost_is_reported_for_each_ai_drafted_unit_by_unit_id() -> None:
    rig, state = published_ai_drafted()
    rig.catalog.save(replace(state, approvals=frozenset()))  # the store was edited by hand
    gaps = audit_approvals(rig.catalog)
    assert gaps == [ApprovalGap(INQUIRY, 1, unit, "unapproved") for unit in units_of(state)]


def test_an_approval_of_an_older_hash_of_the_unit_does_not_count() -> None:
    rig, state = published_ai_drafted()
    stale = frozenset(Approval(unit.unit_id, "sha256:" + "0" * 64, REVIEWER, NOW) for unit in state.content.units)
    rig.catalog.save(replace(state, approvals=stale))
    assert {gap.reason for gap in audit_approvals(rig.catalog)} == {"unapproved"} and len(audit_approvals(rig.catalog)) == len(state.content.units)


def test_an_approval_by_someone_the_directory_does_not_name_is_reported_only_when_a_directory_is_given() -> None:
    rig, state = published_ai_drafted()
    assert audit_approvals(rig.catalog) == []  # without a directory only the existence of an approval at the hash is checked
    changed = InMemoryReviewers([SECOND_REVIEWER])  # the reviewers' directory changed after the approval by reviewer-1
    assert audit_approvals(rig.catalog, changed) == [ApprovalGap(INQUIRY, 1, unit, "not_a_reviewer") for unit in units_of(state)]
    drafter_signed = frozenset(Approval(unit.unit_id, unit.hash, DRAFTER, NOW) for unit in state.content.units)
    rig.catalog.save(replace(state, approvals=drafter_signed))  # the drafting step's own id is never in the directory (A4)
    assert {gap.reason for gap in audit_approvals(rig.catalog, rig.reviewers)} == {"not_a_reviewer"}


def test_one_reviewer_of_the_directory_among_the_signers_of_a_unit_is_enough() -> None:
    rig, state = published_ai_drafted()
    both = frozenset(a for unit in state.content.units for a in (Approval(unit.unit_id, unit.hash, DRAFTER, NOW), Approval(unit.unit_id, unit.hash, REVIEWER, NOW)))
    rig.catalog.save(replace(state, approvals=both))
    assert audit_approvals(rig.catalog, rig.reviewers) == []


def test_a_unit_no_record_names_the_author_of_is_reported_as_unknown_and_a_persons_unit_needs_no_audit() -> None:
    rig, state = published_ai_drafted()
    rig.catalog.save(replace(state, authorship=state.authorship[:-1]))
    missing = state.authorship[-1].unit_id
    assert audit_approvals(rig.catalog) == [ApprovalGap(INQUIRY, 1, missing, "authorship_unknown")]
    person = Rig()
    published = person.publish_new(CONTENT)
    person.catalog.save(replace(published, approvals=frozenset()))  # a person's units are not this audit's business (CUR-D31)
    assert audit_approvals(person.catalog) == []


def test_only_a_published_or_a_retired_version_is_audited() -> None:
    rig, state = published_ai_drafted()
    draft = rig.workflow.create_draft("inquiry-2", CONTENT, ai_drafted(CONTENT, REF))
    assert isinstance(draft, InquiryVersion) and draft.approvals == frozenset()  # a draft is not yet published
    assert audit_approvals(rig.catalog) == []
    retired = rig.workflow.retire(INQUIRY, 1)
    assert isinstance(retired, InquiryVersion) and retired.status is Status.RETIRED
    rig.catalog.save(replace(retired, approvals=frozenset()))
    assert {(gap.inquiry_id, gap.version) for gap in audit_approvals(rig.catalog)} == {(INQUIRY, 1)} and state.status is Status.PUBLISHED


# --- SC-CUR-5: the essay each published inquiry comes from -----------------------------------------------------------------------------------


def published_from(rig: Rig, document_id: str, name: str, inquiry_id: str = INQUIRY) -> InquiryVersion:
    origin = Provenance(ORIGIN_SYSTEM, document_id, name, utc(2026, 11, 2, 18, 4), body_hash(BODY))
    return rig.publish_new(replace(CONTENT, source=replace(OWN, origin=origin)), inquiry_id)


def test_a_published_inquiry_from_an_essay_the_export_lists_and_the_policy_admits_passes() -> None:
    rig = Rig()
    published_from(rig, "kb-1", "essay.md")
    assert audit_provenance(rig.catalog, export(essay("kb-1", "essay.md"))) == []
    assert audit_provenance(Rig().catalog, export()) == []


@pytest.mark.parametrize(("document", "reason", "detail"), [
    (essay("kb-1", "README.md"), "not_admitted", "readme"),
    (essay("kb-1", "essay.md", folder=("archive",)), "not_admitted", "not_top_level"),
    (essay("kb-1", "essay.txt"), "not_admitted", "not_markdown"),
    (essay("kb-1", "essay.md", body="\n"), "not_admitted", "empty"),
    (essay("kb-2", "essay.md"), "not_in_export", None),
])
def test_a_published_inquiry_whose_essay_the_export_lacks_or_the_policy_excludes_is_reported_with_the_reason(document, reason, detail) -> None:
    rig = Rig()
    published_from(rig, "kb-1", "essay.md")
    assert audit_provenance(rig.catalog, export(document)) == [ProvenanceGap(INQUIRY, 1, reason, detail)]


def test_a_published_version_with_no_well_formed_provenance_is_reported() -> None:
    rig = Rig()
    published = published_from(rig, "kb-1", "essay.md")
    bare = replace(published, inquiry_id="inquiry-2", content=replace(CONTENT, source=replace(OWN, origin=None)))  # a version nobody could publish
    rig.catalog.save(bare)
    unstamped = replace(published, inquiry_id="inquiry-3", content=replace(CONTENT, source=replace(OWN, origin=replace(
        OWN.origin, content_hash=""))))  # an origin whose hash was never completed
    rig.catalog.save(unstamped)
    kb = export(essay("kb-1", "essay.md"))
    assert audit_provenance(rig.catalog, kb) == [ProvenanceGap("inquiry-2", 1, "no_provenance"), ProvenanceGap("inquiry-3", 1, "no_provenance")]


def test_a_draft_is_not_audited_and_a_retired_version_is() -> None:
    rig = Rig()
    rig.draft(replace(CONTENT, source=replace(OWN, origin=Provenance(ORIGIN_SYSTEM, "kb-9", "gone.md", utc(2026, 11, 2), body_hash(BODY)))), "inquiry-2")
    published_from(rig, "kb-1", "essay.md")
    gone = export()
    assert audit_provenance(rig.catalog, gone) == [ProvenanceGap(INQUIRY, 1, "not_in_export")]
    rig.workflow.retire(INQUIRY, 1)
    assert audit_provenance(rig.catalog, gone) == [ProvenanceGap(INQUIRY, 1, "not_in_export")]  # still part of what was served
    assert audit_provenance(rig.catalog, export(essay("kb-1", "essay.md"))) == []


def test_the_audit_does_not_follow_a_changed_essay_that_is_the_drift_checks_and_changes_nothing() -> None:
    rig = Rig()
    published = published_from(rig, "kb-1", "essay.md")
    before = rig.catalog.all_versions()
    assert audit_provenance(rig.catalog, export(essay("kb-1", "renamed.md", "# Another invented essay\n"))) == []
    assert rig.catalog.all_versions() == before and rig.catalog.get(INQUIRY, 1) == published
