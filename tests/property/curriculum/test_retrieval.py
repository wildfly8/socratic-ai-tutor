"""CUR-P1: retrieval returns only approved teaching material of the pinned version, and none that states the answer before the explanation
(specs/003-curriculum invariants.md).

The oracle (`oracles.expected_retrieval`, `expected_rows`) computes from the pinned version alone what `retrieve(ref, question, k, phase)` must return:
nothing unless the version is published or retired and the reference carries its content hash; else the materials of its frozen content attached to
the question whose usage the phase allows, `scaffold` before `explanation`, in the inquiry's order, at most `k`. Beside it, P itself is checked on
whatever comes back: it belongs to the version, is attached to the question, never has the usage `assessment` and for the phase `pre` never the
usage `explanation`, is approved for its hash, and for `pre` states no term still concealed at the question.

pt-init: an empty catalog returns nothing. pt-step: from catalogs of published and retired versions of different contents, drafts, versions in
review and a fork, every retrieval (every pin, question, phase and k) and every index query; the index rows of a publication are the frozen content's
and nothing else's. pt-trace: random histories of two inquiries through the workflow and the catalog, with the index and the log audited after every step.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.curriculum.application.audit import audit_retrieval
from socratic_ai_tutor.curriculum.contracts.types import InquiryRef
from socratic_ai_tutor.curriculum.domain.content import ALLOWED_USAGES, Usage
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryVersion, Status, index_rows
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum import oracles
from tests.property.curriculum.builders import REVIEWER, build_content
from tests.property.curriculum.strategies import contents, scenarios

FROZEN = (Status.PUBLISHED, Status.RETIRED)
INQUIRIES = ("inquiry-1", "inquiry-2")
NO_SUCH_HASH = "sha256:" + "0" * 64
PHASES = ("pre", "explain")


def check_retrieval(rig: Rig, inquiry_id: str, version: int, content_hash: str, question_id: str, k: int, phase: str) -> list[str]:
    """One retrieval, compared with the oracle, with P checked on what came back. Returns the ids."""
    state = rig.catalog.get(inquiry_id, version)
    found = rig.retrieval.retrieve(InquiryRef(inquiry_id, version, content_hash), question_id, k, phase=phase)  # type: ignore[arg-type]
    ids = [material.material_id for material in found]
    assert ids == oracles.expected_retrieval(state, content_hash, question_id, k, phase), (inquiry_id, version, question_id, k, phase)
    assert len(ids) <= max(k, 0)
    if ids:
        assert state is not None and state.status in FROZEN and state.published_hash == content_hash
        said, approved = oracles.oracle_texts(state.content), oracles.approved_units(state)
        for material_id in ids:
            material = next(m for m in state.content.materials if m.material_id == material_id)
            assert material.question_id == question_id  # (a) it belongs to the version and is attached to the question
            assert material.usage in ALLOWED_USAGES[phase] and material.usage is not Usage.ASSESSMENT  # (b)
            assert phase == "explain" or material.usage is Usage.SCAFFOLD
            assert f"material.{material_id}" in approved  # (c) approved for its hash in that version
            if phase == "pre":  # (d) it says no term that is still concealed at the question
                assert not any(oracles.oracle_states(material.text, spec) for spec in said[f"material.{material_id}"].forbidden)
    return ids


def check_index(rig: Rig, state: InquiryVersion, question_id: str, phase: str) -> None:
    """The index query of S3 for one version and question: the rows of the frozen content's materials of the usages the phase allows, and for a
    version that is not frozen no row at all."""
    usages = ALLOWED_USAGES[phase]
    rows = rig.catalog.query(state.inquiry_id, state.version, state.content_hash, question_id, usages)
    expected = {f"material.{m.material_id}" for m in state.content.materials if m.question_id == question_id and m.usage in usages}
    assert {row.unit_id for row in rows} == (expected if state.status in FROZEN else set()), (state.version, question_id, phase)
    assert all(row.inquiry_id == state.inquiry_id and row.version == state.version and row.content_hash == state.content_hash
               and row.question_id == question_id and row.usage in usages for row in rows)
    assert rig.catalog.query(state.inquiry_id, state.version, NO_SUCH_HASH, question_id, usages) == []
    assert rig.catalog.query(state.inquiry_id, state.version + 100, state.content_hash, question_id, usages) == []
    assert rig.catalog.query("inquiry-other", state.version, state.content_hash, question_id, usages) == []


def question_ids(rig: Rig) -> list[str]:
    found = {question.question_id for state in rig.catalog.all_versions() for question in state.content.questions}
    return sorted(found | {"q99"})


def every_pin_and_question(rig: Rig) -> None:
    """Every version of the catalog with every content hash in it (and one that no version has) as the pin, every question, phase and k."""
    versions = rig.catalog.all_versions()
    hashes = sorted({state.content_hash for state in versions} | {NO_SUCH_HASH})
    for state in versions:
        for content_hash, question_id, phase, k in itertools.product(hashes, question_ids(rig), PHASES, (0, 1, 3, 9)):
            check_retrieval(rig, state.inquiry_id, state.version, content_hash, question_id, k, phase)
        for question_id, phase in itertools.product(question_ids(rig), PHASES):
            check_index(rig, state, question_id, phase)
    assert check_retrieval(rig, "inquiry-1", 99, NO_SUCH_HASH, "q1", 3, "pre") == []  # a pin that names no version
    assert audit_retrieval(rig.log.entries, rig.catalog) == []


# --- pt-init -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "pt-init")
@given(st.sampled_from(PHASES), st.integers(-2, 5), st.sampled_from(["q1", "q99", "x1"]))
def test_an_empty_catalog_returns_nothing_for_any_pin(phase, k, question_id) -> None:
    rig = Rig()
    assert check_retrieval(rig, "inquiry-1", 1, NO_SUCH_HASH, question_id, k, phase) == []
    assert rig.catalog.rows_of("inquiry-1", 1, NO_SUCH_HASH) == [] and rig.log.entries == []


# --- pt-step -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "pt-step")
@given(contents(), contents(), contents(), st.data())
def test_retrieval_from_a_catalog_of_published_retired_draft_and_forked_versions_is_the_oracles(first, second, third, data) -> None:
    rig = Rig()
    one = rig.publish_new(first)
    forked = rig.workflow.fork("inquiry-1", one.version)
    assert not isinstance(forked, Rejection)
    rig.workflow.edit("inquiry-1", forked.version, second)
    rig.approve_all("inquiry-1", forked.version)
    rig.workflow.submit("inquiry-1", forked.version)
    published = rig.workflow.publish("inquiry-1", forked.version)
    assert not isinstance(published, Rejection)
    if data.draw(st.booleans(), label="retire the first"):
        rig.workflow.retire("inquiry-1", one.version)
    rig.draft(third, "inquiry-1")  # a draft: its material is never retrieved, whatever the pin says
    if data.draw(st.booleans(), label="another inquiry"):
        rig.publish_new(second, "inquiry-2")
    every_pin_and_question(rig)


@pytest.mark.invariant("CUR-P1", "pt-step")
@given(contents(), contents())
def test_the_rows_of_a_publication_are_the_frozen_contents_and_not_the_latest_drafts(published_content, other) -> None:
    """The counter-example to an index built from the latest draft: version 1 is published while version 2 (another content) is a draft."""
    rig = Rig()
    one = rig.draft(published_content, "inquiry-1")
    rig.draft(other, "inquiry-1")  # version 2, a draft with a content of its own
    rig.approve_all("inquiry-1", one.version)
    assert not isinstance(rig.workflow.submit("inquiry-1", one.version), Rejection)
    state = rig.workflow.publish("inquiry-1", one.version)
    assert not isinstance(state, Rejection)
    rows = rig.catalog.rows_of("inquiry-1", 1, state.content_hash)
    assert {(row.unit_id, row.usage) for row in rows} == oracles.expected_rows(state)
    assert tuple(rows) == index_rows("inquiry-1", 1, state.content_hash, published_content)
    assert rig.catalog.rows_of("inquiry-1", 2, rig.catalog.get("inquiry-1", 2).content_hash) == []
    every_pin_and_question(rig)


@pytest.mark.invariant("CUR-P1", "pt-step")
@given(contents(), contents())
def test_the_index_query_names_the_version_and_the_hash_and_the_question_and_the_usage(first, second) -> None:
    """Two published versions of one inquiry with different contents: a query for one never returns a row of the other, whatever the question."""
    rig = Rig()
    one = rig.publish_new(first)
    forked = rig.workflow.fork("inquiry-1", 1)
    assert not isinstance(forked, Rejection)
    rig.workflow.edit("inquiry-1", forked.version, second)
    rig.approve_all("inquiry-1", forked.version)
    rig.workflow.submit("inquiry-1", forked.version)
    two = rig.workflow.publish("inquiry-1", forked.version)
    assert not isinstance(two, Rejection)
    for state in (one, two):
        for question_id, phase in itertools.product(question_ids(rig), PHASES):
            check_index(rig, state, question_id, phase)
    if one.content_hash != two.content_hash:
        assert rig.catalog.query("inquiry-1", 1, two.content_hash, "q1", (Usage.SCAFFOLD, Usage.EXPLANATION)) == []
        assert rig.catalog.query("inquiry-1", 2, one.content_hash, "q1", (Usage.SCAFFOLD, Usage.EXPLANATION)) == []


@pytest.mark.invariant("CUR-P1", "pt-step")
@given(contents(), st.data())
def test_an_assessment_question_and_an_explanation_before_its_phase_are_never_returned(content, data) -> None:
    rig = Rig()
    state = rig.publish_new(content)
    ref = InquiryRef(state.inquiry_id, state.version, state.content_hash)
    assessment_ids = {q.question_id for q in state.content.questions if q.question_id[0] in "xy"}
    for question_id in sorted(assessment_ids | {q.question_id for q in state.content.teaching}):
        for phase, k in itertools.product(PHASES, (1, 9)):
            found = rig.retrieval.retrieve(ref, question_id, k, phase=phase)  # type: ignore[arg-type]
            assert all(m.usage != Usage.ASSESSMENT for m in found) and (question_id not in assessment_ids or found == [])
            if phase == "pre":
                assert all(m.usage == Usage.SCAFFOLD for m in found)  # the published language names the usage as text
    rows = rig.catalog.rows_of(state.inquiry_id, state.version, state.content_hash)
    assert {row.usage for row in rows} <= {Usage.SCAFFOLD, Usage.EXPLANATION, Usage.ASSESSMENT}
    assert {row.question_id for row in rows if row.usage is Usage.ASSESSMENT} == assessment_ids or not assessment_ids
    assert data.draw(st.booleans()) in (True, False)


# --- pt-trace ----------------------------------------------------------------------------------------------------------------------------


class RetrievalTrace(RuleBasedStateMachine):
    """Random histories of two inquiries through the workflow over the in-memory catalog. After every step: the index holds rows for exactly the
    published and retired versions, they are the frozen contents' and never change, and the log of the retrievals audits clean."""

    def __init__(self) -> None:
        super().__init__()
        self.rig = Rig()
        self.rows: dict[tuple[str, int], frozenset] = {}

    def versions(self) -> list[InquiryVersion]:
        return self.rig.catalog.all_versions()

    def approve_everything(self, inquiry: str, version: int) -> None:
        state = self.rig.catalog.get(inquiry, version)
        assert state is not None
        for unit in state.content.units:
            self.rig.workflow.approve(inquiry, version, unit.unit_id, unit.hash, REVIEWER)
        self.rig.workflow.preapprove(inquiry, version)

    @rule(inquiry=st.sampled_from(INQUIRIES), scenario=scenarios())
    def new_draft(self, inquiry, scenario) -> None:
        self.rig.workflow.create_draft(inquiry, scenario.content)

    @rule(inquiry=st.sampled_from(INQUIRIES), content=contents())
    def write_a_good_inquiry_and_publish_it(self, inquiry, content) -> None:
        self.rig.publish_new(content, inquiry)

    @precondition(lambda self: bool(self.versions()))
    @rule(data=st.data(), content=contents())
    def work_on_a_version(self, data, content) -> None:
        state = data.draw(st.sampled_from(self.versions()))
        action = data.draw(st.sampled_from(["edit", "approve", "submit", "send_back", "publish", "retire", "fork", "prepare_and_publish"]))
        inquiry, version = state.inquiry_id, state.version
        workflow = self.rig.workflow
        if action == "edit":
            workflow.edit(inquiry, version, content)
        elif action == "approve":
            self.approve_everything(inquiry, version)
        elif action == "submit":
            workflow.submit(inquiry, version)
        elif action == "send_back":
            workflow.send_back(inquiry, version)
        elif action == "publish":
            workflow.publish(inquiry, version)
        elif action == "retire":
            workflow.retire(inquiry, version)
        elif action == "fork":
            workflow.fork(inquiry, version)
        else:
            workflow.edit(inquiry, version, content)
            self.approve_everything(inquiry, version)
            workflow.submit(inquiry, version)
            workflow.publish(inquiry, version)

    @precondition(lambda self: bool(self.versions()))
    @rule(data=st.data())
    def retrieve(self, data) -> None:
        versions = self.versions()
        state = data.draw(st.sampled_from(versions))
        content_hash = data.draw(st.sampled_from([state.content_hash, NO_SUCH_HASH, *[other.content_hash for other in versions]]))
        question_id = data.draw(st.sampled_from(question_ids(self.rig)))
        phase, k = data.draw(st.sampled_from(PHASES)), data.draw(st.integers(-1, 5))
        check_retrieval(self.rig, state.inquiry_id, state.version, content_hash, question_id, k, phase)
        check_index(self.rig, state, question_id, phase)

    @invariant()
    def the_index_holds_the_frozen_contents_and_only_theirs_and_the_log_audits_clean(self) -> None:
        for state in self.versions():
            rows = self.rig.catalog.rows_of(state.inquiry_id, state.version, state.content_hash)
            if state.status in FROZEN:
                assert {(row.unit_id, row.usage) for row in rows} == oracles.expected_rows(state)
                assert self.rows.setdefault((state.inquiry_id, state.version), frozenset(rows)) == frozenset(rows)  # S2: never updated
            else:
                assert rows == []  # S1: only a publication writes rows
        assert audit_retrieval(self.rig.log.entries, self.rig.catalog) == []


TestRetrievalTrace = RetrievalTrace.TestCase
TestRetrievalTrace.settings = settings(max_examples=40, stateful_step_count=20, deadline=None)
TestRetrievalTrace.pytestmark = [pytest.mark.invariant("CUR-P1", "pt-trace")]


def test_the_oracles_catalog_content_has_materials_of_both_usages_for_the_property_tests_to_tell_apart() -> None:
    """A guard on the generators: the contents have scaffold and explanation material at every question, and assessment questions to leave out."""
    content = build_content(2)
    assert {m.usage for m in content.materials} == {Usage.SCAFFOLD, Usage.EXPLANATION}
    assert any(q.question_id[0] in "xy" for q in content.questions)
