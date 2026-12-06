"""The authoring and publication workflow over the in-memory adapters (specs/003-curriculum CUR-D2, CUR-D7, CUR-D36, FR-CUR-3, FR-CUR-4;
invariants.md CUR-I2, CUR-I3, CUR-P1). Every inquiry is invented: there is no learner and no real essay in it, and nothing reads `content/`.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.application.ports import ApprovalRef, FrozenVersionError, Preapproved
from socratic_ai_tutor.curriculum.application.workflow import InquiryWorkflow, approval_id
from socratic_ai_tutor.curriculum.contracts.types import InquiryRef
from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryVersion, Status, ai_drafted
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import INQUIRY, NOT_A_REVIEWER, Rig
from tests.property.curriculum.builders import NOW, REVIEWER, SECOND_REVIEWER, UNLICENSED, build_content, principal, say, with_question

ASSISTANT = DraftRef("assistant-session", "none", "none")


def refused(outcome: object, code: str, detail: str | None = None) -> Rejection:
    assert isinstance(outcome, Rejection), outcome
    assert outcome.code == code, outcome
    if detail is not None:
        assert detail in outcome.detail, outcome
    return outcome


def units_of(state: InquiryVersion) -> dict:
    return {unit.unit_id: unit for unit in state.content.units}


def state_of(rig: Rig, version: int = 1) -> InquiryVersion:
    state = rig.catalog.get(INQUIRY, version)
    assert state is not None
    return state


def submitted(rig: Rig, version: int = 1) -> InquiryVersion:
    outcome = rig.workflow.submit(INQUIRY, version)
    assert not isinstance(outcome, Rejection), outcome
    return outcome


# --- publication (CUR-I2) ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_inquiry_is_published_from_a_draft_through_approval_the_verdicts_of_005_and_review() -> None:
    rig = Rig()
    draft = rig.draft()
    assert draft.status is Status.DRAFT and draft.version == 1
    reviewed = rig.approve_all(INQUIRY, 1)
    assert len(reviewed.approvals) == len(draft.content.units) and {a.reviewer_id for a in reviewed.approvals} == {REVIEWER}
    assert len(reviewed.preapprovals) == len({sha256_hex(item.text) for item in draft.content.text_items if item.preapproved})
    in_review = submitted(rig)
    assert in_review.status is Status.IN_REVIEW and in_review.submitted_hash == draft.content_hash
    published = rig.workflow.publish(INQUIRY, 1)
    assert isinstance(published, InquiryVersion)
    assert published.status is Status.PUBLISHED and published.published_hash == published.content_hash == draft.content_hash
    assert published.published_at == NOW and rig.catalog.get(INQUIRY, 1) == published
    assert len(rig.catalog.rows_of(INQUIRY, 1, published.content_hash)) == 8  # four materials and four assessment questions


@pytest.mark.invariant("CUR-I2", "integration")
def test_nothing_is_published_before_it_is_submitted_or_without_the_approvals() -> None:
    rig = Rig()
    rig.draft()
    refused(rig.workflow.publish(INQUIRY, 1), "not_in_review")
    submitted(rig)
    refused(rig.workflow.publish(INQUIRY, 1), "unapproved", "unapproved ")
    state = state_of(rig)
    assert state.status is Status.IN_REVIEW and state.published_hash is None and rig.catalog.rows_of(INQUIRY, 1, state.content_hash) == []


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_time_of_publication_is_the_time_of_the_clock_when_it_happens() -> None:
    rig = Rig()
    rig.draft()
    rig.approve_all(INQUIRY, 1)
    submitted(rig)
    rig.clock.advance(7200)
    assert rig.workflow.publish(INQUIRY, 1).published_at == rig.clock.now() and rig.clock.now() > NOW


@pytest.mark.invariant("CUR-I2", "integration")
def test_a_text_changed_after_approval_blocks_publication_until_it_is_approved_and_pre_approved_again() -> None:
    rig = Rig()
    draft = rig.draft()
    rig.approve_all(INQUIRY, 1)
    edited = rig.workflow.edit(INQUIRY, 1, with_question(draft.content, "q1", l1="Which part of that would you check first?"))
    assert edited.status is Status.DRAFT and len(edited.approvals) == len(draft.content.units)  # the old approvals stay, bound to their hashes
    submitted(rig)
    outcome = refused(rig.workflow.publish(INQUIRY, 1), "unapproved")
    assert "unapproved q1.l1" in outcome.detail and "not_preapproved q1.l1" in outcome.detail
    unit = units_of(edited)["q1.l1"]
    assert not isinstance(rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, REVIEWER), Rejection)
    outcome = refused(rig.workflow.publish(INQUIRY, 1), "unapproved", "not_preapproved q1.l1")  # approved, but 005 has not judged the new words
    assert "unapproved q1.l1" not in outcome.detail
    assert rig.workflow.preapprove(INQUIRY, 1)[1].recorded == ("q1.l1",)
    assert rig.workflow.publish(INQUIRY, 1).status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_output_guard_can_refuse_a_text_and_publication_is_blocked_until_the_text_is_changed() -> None:
    content = build_content(2)
    rig = Rig(refuse=frozenset({content.teaching[0].l3}))
    rig.draft(content)
    for unit in content.units:
        assert not isinstance(rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, REVIEWER), Rejection)
    _, report = rig.workflow.preapprove(INQUIRY, 1)
    assert report.refused == ("q1.l3",) and report.unapproved == () and "q1.l3" not in report.recorded
    submitted(rig)
    refused(rig.workflow.publish(INQUIRY, 1), "unapproved", "not_preapproved q1.l3")
    assert not isinstance(rig.workflow.send_back(INQUIRY, 1), Rejection)
    rewritten = rig.workflow.edit(INQUIRY, 1, with_question(content, "q1", l3="What is the smallest example that would show it?"))
    unit = units_of(rewritten)["q1.l3"]
    rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, REVIEWER)
    assert rig.workflow.preapprove(INQUIRY, 1)[1].recorded == ("q1.l3",)
    submitted(rig)
    assert rig.workflow.publish(INQUIRY, 1).status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_inquiry_under_a_licence_the_table_lacks_is_refused_at_publication_and_writes_no_row() -> None:
    rig = Rig()
    rig.draft(build_content(2, source=UNLICENSED))
    rig.approve_all(INQUIRY, 1)
    submitted(rig)
    refused(rig.workflow.publish(INQUIRY, 1), "unlicensed")
    assert rig.catalog.rows_of(INQUIRY, 1, state_of(rig).content_hash) == []


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_incomplete_inquiry_and_one_that_leaks_a_term_are_refused_at_publication_whatever_was_approved() -> None:
    base = build_content(2)
    for code, content in (("incomplete", replace(base, for_minors=None)),
                          ("leak", with_question(base, "q1", l2=say(base.teaching[0].l2, principal(base, "c1"))))):
        rig = Rig()
        rig.draft(content)
        rig.approve_all(INQUIRY, 1)
        submitted(rig)
        refused(rig.workflow.publish(INQUIRY, 1), code)
        assert state_of(rig).status is Status.IN_REVIEW and rig.catalog.rows_of(INQUIRY, 1, content.hash) == []


# --- approval by a person (CUR-D36, A4) --------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "integration")
def test_approvals_come_from_the_people_of_the_directory_and_never_from_the_drafting_step() -> None:
    rig = Rig()
    content = build_content(2)
    drafted = rig.workflow.create_draft(INQUIRY, content, ai_drafted(content, ASSISTANT))
    assert isinstance(drafted, InquiryVersion)
    unit = units_of(drafted)["claim.c1"]
    for who in (NOT_A_REVIEWER, "nobody", ""):
        refused(rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, who), "unknown_reviewer")
    refused(rig.workflow.approve(INQUIRY, 1, unit.unit_id, "not-a-hash", REVIEWER), "invalid_approval")
    refused(rig.workflow.approve(INQUIRY, 1, "Bad Id", unit.hash, REVIEWER), "invalid_approval")
    refused(rig.workflow.approve(INQUIRY, 1, unit.unit_id, "sha256:" + "0" * 64, REVIEWER), "stale_hash")
    refused(rig.workflow.approve(INQUIRY, 1, "nowhere", unit.hash, REVIEWER), "unknown_unit")
    assert state_of(rig).approvals == frozenset()  # nothing refused left a trace
    approved = rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, SECOND_REVIEWER)
    assert {a.reviewer_id for a in approved.approvals} == {SECOND_REVIEWER}


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_inquiry_the_model_drafted_is_published_only_after_a_person_approved_every_unit() -> None:
    rig = Rig()
    content = build_content(2)
    drafted = rig.workflow.create_draft(INQUIRY, content, ai_drafted(content, ASSISTANT))
    assert all(author.authorship is Authorship.AI_DRAFTED and author.draft_ref == ASSISTANT for author in drafted.authorship)
    submitted(rig)
    refused(rig.workflow.publish(INQUIRY, 1), "unapproved")
    assert not isinstance(rig.workflow.send_back(INQUIRY, 1), Rejection)
    rig.approve_all(INQUIRY, 1)
    submitted(rig)
    published = rig.workflow.publish(INQUIRY, 1)
    assert published.status is Status.PUBLISHED and all(a.reviewer_id == REVIEWER for a in published.approvals)
    assert all(author.authorship is Authorship.AI_DRAFTED for author in published.authorship)  # approval does not turn the model's words into a person's


def test_a_text_no_reviewer_has_approved_is_not_sent_to_the_output_guard() -> None:
    rig = Rig()
    draft = rig.draft()
    title = units_of(draft)["title"]
    rig.workflow.approve(INQUIRY, 1, title.unit_id, title.hash, REVIEWER)
    _, report = rig.workflow.preapprove(INQUIRY, 1)
    assert report.recorded == ("title",) and "q1.text" in report.unapproved and report.refused == ()
    assert [text for text, _ in rig.preapproval.asked] == [draft.content.title]


def test_the_output_guard_is_asked_with_the_exact_text_and_the_approval_it_follows_from() -> None:
    rig = Rig()
    draft = rig.draft()
    title = units_of(draft)["title"]
    rig.workflow.approve(INQUIRY, 1, title.unit_id, title.hash, REVIEWER)
    rig.workflow.preapprove(INQUIRY, 1)
    assert rig.preapproval.asked == [(draft.content.title, ApprovalRef(approval_id(INQUIRY, 1, "title", title.hash), sha256_hex(draft.content.title)))]
    assert approval_id(INQUIRY, 1, "title", title.hash).startswith("cur-") and approval_id(INQUIRY, 1, "title", title.hash) != approval_id(INQUIRY, 2, "title", title.hash)


def test_a_verdict_for_other_text_is_not_trusted() -> None:
    class WrongText:
        def preapprove(self, text: str, approval_ref: ApprovalRef) -> Preapproved:
            return Preapproved("verdict-1", sha256_hex(text + " "))

    rig = Rig()
    draft = rig.draft()
    workflow = InquiryWorkflow(rig.catalog, WrongText(), rig.reviewers, rig.clock)
    title = units_of(draft)["title"]
    workflow.approve(INQUIRY, 1, title.unit_id, title.hash, REVIEWER)
    state, report = workflow.preapprove(INQUIRY, 1)
    assert report.refused == ("title",) and report.recorded == () and state.preapprovals == frozenset()


def test_the_report_names_the_texts_still_waiting_for_a_reviewer() -> None:
    rig = Rig()
    draft = rig.draft()
    _, report = rig.workflow.preapprove(INQUIRY, 1)
    assert report.recorded == () and report.refused == ()
    assert set(report.unapproved) == {item.text_id for item in draft.content.text_items if item.preapproved}
    assert rig.preapproval.asked == []


def test_one_question_is_asked_per_distinct_text_however_many_units_share_it() -> None:
    rig = Rig()
    twins = with_question(build_content(2), "q1", l1="Same words?", l2="Same words?")
    draft = rig.draft(twins)
    for unit in draft.content.units:
        rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, REVIEWER)
    rig.workflow.preapprove(INQUIRY, 1)
    assert [text for text, _ in rig.preapproval.asked].count("Same words?") == 1


def test_a_material_is_never_sent_to_the_output_guard_and_a_blank_text_is_not_either() -> None:
    rig = Rig()
    draft = rig.draft()
    rig.approve_all(INQUIRY, 1)
    asked = {text for text, _ in rig.preapproval.asked}
    assert not asked & {material.text for material in draft.content.materials} and "" not in asked


def test_every_workflow_step_refuses_an_unknown_version() -> None:
    rig = Rig()
    content = build_content(1, extras=False)
    workflow = rig.workflow
    steps = (
        lambda: workflow.edit(INQUIRY, 9, content), lambda: workflow.approve(INQUIRY, 9, "title", "sha256:" + "a" * 64, REVIEWER),
        lambda: workflow.preapprove(INQUIRY, 9), lambda: workflow.submit(INQUIRY, 9), lambda: workflow.send_back(INQUIRY, 9),
        lambda: workflow.retire(INQUIRY, 9), lambda: workflow.fork(INQUIRY, 9), lambda: workflow.publish(INQUIRY, 9),
    )
    for step in steps:
        refused(step(), "unknown_version")


def test_a_version_in_review_can_be_sent_back_edited_and_submitted_again() -> None:
    rig = Rig()
    draft = rig.draft()
    rig.approve_all(INQUIRY, 1)
    submitted(rig)
    refused(rig.workflow.edit(INQUIRY, 1, draft.content), "not_draft")  # in review the content is not changed under the reviewers' hands
    returned = rig.workflow.send_back(INQUIRY, 1)
    assert returned.status is Status.DRAFT and returned.submitted_hash is None and returned.approvals == state_of(rig).approvals
    changed = with_question(draft.content, "q2", acknowledge="That helps. Hold on to it.")
    assert rig.workflow.edit(INQUIRY, 1, changed).content == changed
    assert submitted(rig).submitted_hash == changed.hash


def test_a_new_draft_is_numbered_after_the_last_version_of_its_inquiry() -> None:
    rig = Rig()
    rig.draft()
    assert rig.draft().version == 2 and rig.draft().version == 3
    assert rig.draft(inquiry_id="inquiry-2").version == 1 and [v.version for v in rig.catalog.versions(INQUIRY)] == [1, 2, 3]


# --- a published version does not change (CUR-I3) ------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_session_pinned_to_a_version_keeps_it_when_the_next_one_is_published() -> None:
    rig = Rig()
    first = rig.publish_new()
    pin = rig.ref(first)
    second_draft = rig.workflow.fork(INQUIRY, 1)
    assert second_draft.version == 2 and second_draft.approvals == frozenset() and second_draft.content == first.content
    rig.workflow.edit(INQUIRY, 2, replace(second_draft.content, title="How do we come to trust what we are told?"))
    rig.clock.advance(3600)
    rig.approve_all(INQUIRY, 2)
    submitted(rig, 2)
    second = rig.workflow.publish(INQUIRY, 2)
    assert second.status is Status.PUBLISHED and rig.ref(second) != pin
    [pinned] = rig.reader.inquiries([pin])
    assert pinned.ref == pin and pinned.title.text == first.content.title
    assert state_of(rig, 1) == first and [m.material_id for m in rig.reader.retrieve(pin, "q1", 5)] == ["m1a"]


@pytest.mark.invariant("CUR-I3", "integration")
def test_the_store_refuses_to_change_the_content_of_a_published_version() -> None:
    rig = Rig()
    published = rig.publish_new()
    for forbidden in (replace(published, content=replace(published.content, title="Another title")), replace(published, status=Status.DRAFT),
                      replace(published, published_hash="sha256:" + "0" * 64)):
        with pytest.raises(FrozenVersionError):
            rig.catalog.save(forbidden)
    assert state_of(rig) == published
    rig.catalog.save(published)  # the same state is no change
    retired = rig.workflow.retire(INQUIRY, 1)
    assert retired.status is Status.RETIRED and retired.content == published.content and retired.published_hash == published.published_hash
    with pytest.raises(FrozenVersionError):
        rig.catalog.save(replace(retired, status=Status.DRAFT))
    refused(rig.workflow.edit(INQUIRY, 1, published.content), "not_draft")


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_fork_numbers_after_the_last_version_and_only_a_published_or_retired_version_forks() -> None:
    rig = Rig()
    draft = rig.draft()
    refused(rig.workflow.fork(INQUIRY, 1), "cannot_fork")
    rig.approve_all(INQUIRY, 1)
    submitted(rig)
    refused(rig.workflow.fork(INQUIRY, 1), "cannot_fork")
    rig.workflow.publish(INQUIRY, 1)
    two, three = rig.workflow.fork(INQUIRY, 1), rig.workflow.fork(INQUIRY, 1)
    assert (two.version, three.version) == (2, 3) and two.status is Status.DRAFT and two.content == draft.content and two.approvals == frozenset()
    assert two.preapprovals == frozenset() and two.published_hash is None and two.authorship == state_of(rig, 1).authorship
    assert rig.workflow.retire(INQUIRY, 1).status is Status.RETIRED
    assert rig.workflow.fork(INQUIRY, 1).version == 4
    assert state_of(rig, 1).published_hash == draft.content_hash  # the source is as it was published


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_correction_is_a_new_version_and_the_published_one_stays_as_it_was() -> None:
    rig = Rig()
    first = rig.publish_new()
    corrected = with_question(first.content, "q1", l1="A corrected first question?")
    refused(rig.workflow.edit(INQUIRY, 1, corrected), "not_draft")
    new = rig.workflow.create_draft(INQUIRY, corrected)
    assert new.version == 2 and new.content_hash != first.content_hash and state_of(rig, 1) == first
    assert rig.catalog.rows_of(INQUIRY, 2, new.content_hash) == []  # a draft has no rows


@pytest.mark.invariant("CUR-I3", "integration")
def test_only_the_publication_of_a_version_writes_its_rows_and_they_are_never_changed_after() -> None:
    rig = Rig()
    first = rig.publish_new()
    before = rig.catalog.rows_of(INQUIRY, 1, first.content_hash)
    rig.workflow.fork(INQUIRY, 1)
    rig.workflow.edit(INQUIRY, 2, replace(first.content, materials=()))
    assert rig.catalog.rows_of(INQUIRY, 1, first.content_hash) == before and rig.catalog.rows_of(INQUIRY, 2, first.content_hash) == []
    rig.workflow.retire(INQUIRY, 1)
    assert rig.catalog.rows_of(INQUIRY, 1, first.content_hash) == before


# --- the publication transaction (CUR-P1) ----------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "integration")
def test_a_publication_killed_between_the_rows_and_the_status_leaves_neither() -> None:
    attempts: list[int] = []

    def crash() -> None:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("the process died")

    rig = Rig(crash=crash)
    rig.draft()
    rig.approve_all(INQUIRY, 1)
    in_review = submitted(rig)
    with pytest.raises(RuntimeError):
        rig.workflow.publish(INQUIRY, 1)
    state = state_of(rig)
    assert state.status is Status.IN_REVIEW and state.published_hash is None and rig.catalog.rows_of(INQUIRY, 1, state.content_hash) == []
    assert rig.retrieval.retrieve(InquiryRef(INQUIRY, 1, in_review.content_hash), "q1", 5, phase="explain") == []
    published = rig.workflow.publish(INQUIRY, 1)  # the second attempt goes through, with the status and the rows together
    assert published.status is Status.PUBLISHED and len(rig.catalog.rows_of(INQUIRY, 1, published.content_hash)) == 8 and len(attempts) == 2


@pytest.mark.invariant("CUR-P1", "integration")
def test_the_rows_of_a_publication_are_those_of_the_content_that_was_published() -> None:
    rig = Rig()
    published = rig.publish_new(build_content(3))
    rows = rig.catalog.rows_of(INQUIRY, 1, published.content_hash)
    assert {(row.question_id, row.usage.value) for row in rows} == {
        ("q1", "scaffold"), ("q1", "explanation"), ("q2", "scaffold"), ("q2", "explanation"), ("q3", "scaffold"), ("q3", "explanation"),
        ("x1", "assessment"), ("y1", "assessment"), ("x2", "assessment"), ("y2", "assessment"), ("x3", "assessment"), ("y3", "assessment"),
    }
    assert {(row.inquiry_id, row.version, row.content_hash) for row in rows} == {(INQUIRY, 1, published.content_hash)}
