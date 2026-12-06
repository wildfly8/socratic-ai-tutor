"""Retrieval of approved teaching material of the pinned version, by question and phase (specs/003-curriculum FR-CUR-5, CUR-D35, SC-CUR-2;
invariants.md CUR-P1). Every inquiry is invented and nothing reads `content/`.
"""

from __future__ import annotations

from dataclasses import fields, replace

import pytest

from socratic_ai_tutor.curriculum.application.audit import Violation, audit_retrieval
from socratic_ai_tutor.curriculum.application.ports import RetrievalLogEntry
from socratic_ai_tutor.curriculum.application.retrieval import RetrievalService
from socratic_ai_tutor.curriculum.contracts.types import InquiryRef
from socratic_ai_tutor.curriculum.contracts.types import Material as PublishedMaterial
from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import MaterialKind, Usage
from socratic_ai_tutor.curriculum.domain.inquiry import Material, Status
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.property.curriculum.builders import build_content, with_material


def ids(materials) -> list[str]:
    return [material.material_id for material in materials]


def published(rig: Rig | None = None, content=None):
    rig = rig or Rig()
    state = rig.publish_new(content)
    return rig, state, rig.ref(state)


# --- what is returned ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "integration")
def test_before_the_explanation_only_the_scaffold_is_returned_and_for_the_explanation_the_scaffold_comes_first() -> None:
    rig, _, pin = published()
    assert ids(rig.retrieval.retrieve(pin, "q1", 5)) == ["m1a"] and ids(rig.retrieval.retrieve(pin, "q1", 5, phase="pre")) == ["m1a"]
    assert ids(rig.retrieval.retrieve(pin, "q1", 5, phase="explain")) == ["m1a", "m1b"]
    assert ids(rig.retrieval.retrieve(pin, "q2", 5)) == ["m2a"] and ids(rig.retrieval.retrieve(pin, "q2", 5, phase="explain")) == ["m2a", "m2b"]
    assert ids(rig.reader.retrieve(pin, "q2", 5, phase="explain")) == ["m2a", "m2b"]  # the port of the reader is the same service


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_caller_that_names_no_phase_gets_the_phase_before_the_explanation() -> None:
    rig, _, pin = published()
    assert ids(rig.retrieval.retrieve(pin, "q1", 5)) == ids(rig.retrieval.retrieve(pin, "q1", 5, phase="pre")) == ["m1a"]


@pytest.mark.invariant("CUR-P1", "unit")
def test_an_assessment_question_is_never_returned_for_teaching_though_the_index_holds_its_row() -> None:
    rig, state, pin = published()
    assessed = {row.question_id for row in rig.catalog.rows_of(INQUIRY, 1, state.content_hash) if row.usage is Usage.ASSESSMENT}
    assert assessed == {"x1", "y1", "x2", "y2"}
    for question in assessed:
        for phase in ("pre", "explain"):
            assert rig.retrieval.retrieve(pin, question, 9, phase=phase) == [], (question, phase)


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_draft_a_version_in_review_and_a_reference_that_names_none_have_nothing_to_retrieve() -> None:
    rig = Rig()
    draft = rig.draft()
    pin = InquiryRef(INQUIRY, 1, draft.content_hash)
    assert rig.retrieval.retrieve(pin, "q1", 5, phase="explain") == []
    rig.approve_all(INQUIRY, 1)
    assert not isinstance(rig.workflow.submit(INQUIRY, 1), Rejection)
    assert rig.catalog.get(INQUIRY, 1).status is Status.IN_REVIEW and rig.retrieval.retrieve(pin, "q1", 5, phase="explain") == []
    assert rig.workflow.publish(INQUIRY, 1).status is Status.PUBLISHED
    assert ids(rig.retrieval.retrieve(pin, "q1", 5, phase="explain")) == ["m1a", "m1b"]
    for other in (InquiryRef(INQUIRY, 1, "sha256:" + "0" * 64), InquiryRef(INQUIRY, 2, draft.content_hash), InquiryRef("inquiry-9", 1, draft.content_hash)):
        assert rig.retrieval.retrieve(other, "q1", 5, phase="explain") == [], other


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_reference_with_the_hash_of_another_version_of_the_same_inquiry_has_nothing() -> None:
    rig, first, pin = published()
    second = rig.workflow.fork(INQUIRY, 1)
    rig.workflow.edit(INQUIRY, 2, with_material(second.content, "m1a", text="Think of a friend who tells you about a film you have not seen."))
    rig.approve_all(INQUIRY, 2)
    rig.workflow.submit(INQUIRY, 2)
    new = rig.workflow.publish(INQUIRY, 2)
    assert new.content_hash != first.content_hash
    assert rig.retrieval.retrieve(InquiryRef(INQUIRY, 1, new.content_hash), "q1", 5) == []  # the hash of version 2 is not version 1's
    assert rig.retrieval.retrieve(InquiryRef(INQUIRY, 2, first.content_hash), "q1", 5) == []
    assert ids(rig.retrieval.retrieve(pin, "q1", 5)) == ["m1a"] and ids(rig.retrieval.retrieve(rig.ref(new), "q1", 5)) == ["m1a"]


@pytest.mark.invariant("CUR-P1", "integration")
def test_retrieval_after_a_fork_returns_the_material_of_the_pinned_version() -> None:
    rig, first, pin = published()
    second = rig.workflow.fork(INQUIRY, 1)
    reworded = "Think of a friend who tells you about a film you have not seen."
    rig.workflow.edit(INQUIRY, 2, with_material(second.content, "m1a", text=reworded))
    assert ids(rig.retrieval.retrieve(pin, "q1", 5)) == ["m1a"] and rig.retrieval.retrieve(pin, "q1", 5)[0].text == first.content.materials[0].text
    rig.clock.advance(60)
    rig.approve_all(INQUIRY, 2)
    rig.workflow.submit(INQUIRY, 2)
    new = rig.workflow.publish(INQUIRY, 2)
    assert rig.retrieval.retrieve(pin, "q1", 5)[0].text == first.content.materials[0].text
    assert rig.retrieval.retrieve(rig.ref(new), "q1", 5)[0].text == reworded


@pytest.mark.invariant("CUR-P1", "integration")
def test_a_retired_version_is_still_served_to_the_session_that_pinned_it() -> None:
    rig, _, pin = published()
    assert rig.workflow.retire(INQUIRY, 1).status is Status.RETIRED
    assert ids(rig.retrieval.retrieve(pin, "q1", 5, phase="explain")) == ["m1a", "m1b"]


@pytest.mark.invariant("CUR-P1", "unit")
def test_k_limits_the_number_and_zero_or_less_returns_nothing() -> None:
    rig, _, pin = published()
    assert ids(rig.retrieval.retrieve(pin, "q1", 1, phase="explain")) == ["m1a"] and ids(rig.retrieval.retrieve(pin, "q1", 2, phase="explain")) == ["m1a", "m1b"]
    assert rig.retrieval.retrieve(pin, "q1", 0, phase="explain") == [] and rig.retrieval.retrieve(pin, "q1", -3, phase="explain") == []
    assert rig.retrieval.retrieve(pin, "q-none", 5, phase="explain") == []


@pytest.mark.invariant("CUR-P1", "unit")
def test_within_a_usage_the_materials_come_in_the_order_of_the_inquiry_and_the_scaffold_before_the_explanation() -> None:
    base = build_content(2)
    extra = Material("m1c", "q1", Usage.SCAFFOLD, MaterialKind.ANALOGY, "Think of a friend who tells you about a film you have not seen.")
    earlier = Material("m1d", "q1", Usage.EXPLANATION, MaterialKind.COUNTER_EXAMPLE, "A case where the usual rule fails.")
    content = replace(base, materials=(base.materials[1], earlier, base.materials[0], extra, *base.materials[2:]))  # m1b, m1d, m1a, m1c, ...
    rig, _, pin = published(content=content)
    assert ids(rig.retrieval.retrieve(pin, "q1", 9)) == ["m1a", "m1c"]
    assert ids(rig.retrieval.retrieve(pin, "q1", 9, phase="explain")) == ["m1a", "m1c", "m1b", "m1d"]


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_retrieved_material_is_the_published_language_with_the_hash_of_its_text_and_where_it_sits_in_the_essay() -> None:
    rig, state, pin = published()
    scaffold, explanation = rig.retrieval.retrieve(pin, "q1", 5, phase="explain")
    assert isinstance(scaffold, PublishedMaterial)
    assert (scaffold.material_id, scaffold.question_id, scaffold.usage, scaffold.kind, scaffold.locator) == ("m1a", "q1", "scaffold", "example", None)
    assert (explanation.usage, explanation.kind, explanation.locator) == ("explanation", "excerpt", "Section 2")
    assert scaffold.text == state.content.materials[0].text and scaffold.text_hash == sha256_hex(scaffold.text)


def test_a_phase_that_is_neither_pre_nor_explain_and_a_k_that_is_not_a_number_are_refused() -> None:
    rig, _, pin = published()
    with pytest.raises(ValueError):
        rig.retrieval.retrieve(pin, "q1", 5, phase="assess")  # type: ignore[arg-type]
    for bad in (True, 2.5, "3", None):
        with pytest.raises(ValueError):
            rig.retrieval.retrieve(pin, "q1", bad, phase="pre")  # type: ignore[arg-type]


# --- an index that lies ----------------------------------------------------------------------------------------------------------------


class LyingIndex:
    """An index that ignores the question and the usages it is asked for and returns every row of the version (a broken predicate)."""

    def __init__(self, rig: Rig) -> None:
        self._rig = rig

    def query(self, inquiry_id, version, content_hash, question_id, usages):
        return self._rig.catalog.rows_of(inquiry_id, version, content_hash)

    def rows_of(self, inquiry_id, version, content_hash):
        return self._rig.catalog.rows_of(inquiry_id, version, content_hash)


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_service_does_not_hand_out_what_a_broken_index_predicate_would_let_through() -> None:
    rig, _, pin = published()
    service = RetrievalService(rig.catalog, LyingIndex(rig))
    assert ids(service.retrieve(pin, "q1", 9, phase="pre")) == ["m1a"]
    assert ids(service.retrieve(pin, "q1", 9, phase="explain")) == ["m1a", "m1b"]
    assert service.retrieve(pin, "x1", 9, phase="explain") == []  # an assessment question has no material, whatever the index says
    assert service.retrieve(InquiryRef(INQUIRY, 1, "sha256:" + "0" * 64), "q1", 9) == []


# --- the log and its audit (SC-CUR-2) -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "integration")
def test_every_retrieval_is_logged_by_ids_alone_and_the_audit_finds_nothing_wrong_with_an_honest_log() -> None:
    rig, state, pin = published()
    rig.retrieval.retrieve(pin, "q1", 5)
    rig.retrieval.retrieve(pin, "q1", 5, phase="explain")
    rig.retrieval.retrieve(pin, "q2", 5, phase="explain")
    rig.retrieval.retrieve(pin, "x1", 5)
    h = state.content_hash
    assert rig.log.entries == [
        RetrievalLogEntry(INQUIRY, 1, h, "q1", "pre", ("m1a",)), RetrievalLogEntry(INQUIRY, 1, h, "q1", "explain", ("m1a", "m1b")),
        RetrievalLogEntry(INQUIRY, 1, h, "q2", "explain", ("m2a", "m2b")), RetrievalLogEntry(INQUIRY, 1, h, "x1", "pre", ()),
    ]
    assert {field.name for field in fields(RetrievalLogEntry)} == {"inquiry_id", "version", "content_hash", "question_id", "phase", "material_ids"}
    assert audit_retrieval(rig.log.entries, rig.catalog) == []


def test_a_retrieval_that_found_no_version_leaves_no_entry() -> None:
    rig = Rig()
    rig.retrieval.retrieve(InquiryRef(INQUIRY, 1, "sha256:" + "0" * 64), "q1", 5)
    assert rig.log.entries == []


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_audit_names_every_material_a_retrieval_should_not_have_returned_with_the_entry_it_was_found_in() -> None:
    rig, state, _ = published()
    h = state.content_hash
    wrong = [
        RetrievalLogEntry(INQUIRY, 1, h, "q1", "pre", ("m1b",)),  # an explanation before the explanation
        RetrievalLogEntry(INQUIRY, 1, h, "q1", "explain", ("m2a",)),  # a material of another question
        RetrievalLogEntry(INQUIRY, 1, h, "q1", "pre", ("m9z",)),  # a material that is not in the index at all
        RetrievalLogEntry(INQUIRY, 2, h, "q1", "pre", ("m1a",)),  # a version that has no rows
        RetrievalLogEntry(INQUIRY, 1, "sha256:" + "0" * 64, "q1", "pre", ("m1a",)),  # rows of another hash
        RetrievalLogEntry(INQUIRY, 1, h, "x1", "explain", ("x1.text",)),  # an assessment question taken for a material
    ]
    honest = RetrievalLogEntry(INQUIRY, 1, h, "q1", "explain", ("m1a", "m1b"))
    found = audit_retrieval([honest, *wrong], rig.catalog)
    assert [(violation.entry, violation.material_id, violation.reason) for violation in found] == [
        (wrong[0], "m1b", "usage_not_allowed"), (wrong[1], "m2a", "not_in_index"), (wrong[2], "m9z", "not_in_index"), (wrong[3], "m1a", "not_in_index"),
        (wrong[4], "m1a", "not_in_index"), (wrong[5], "x1.text", "not_in_index"),
    ]
    assert all(isinstance(violation, Violation) for violation in found)
