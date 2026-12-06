"""The inquiry version aggregate: its commands, the events they yield and the codes they are refused with (specs/003-curriculum data-model.md §3,
invariants.md CUR-I2 and CUR-I3). `decide` is pure; `evolve` folds events; `apply` is the two together.

Every inquiry is invented (`tests/property/curriculum/builders.py`). The property tests (`tests/property/curriculum/test_publication.py`,
`test_immutability.py`) draw states and commands at random and compare with independent oracles; these tests pin the individual rules.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import reduce

import pytest

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef
from socratic_ai_tutor.curriculum.domain.inquiry import (
    FROZEN,
    OPEN,
    Approval,
    ApprovalRecorded,
    Approve,
    CreateDraft,
    DraftCreated,
    Edit,
    Edited,
    Fork,
    Forked,
    InquiryVersion,
    Preapproval,
    PreapprovalRecorded,
    Preapprove,
    Publish,
    Published,
    Reject,
    Retire,
    Retired,
    Returned,
    Status,
    Submit,
    Submitted,
    UnitAuthor,
    ai_drafted,
    apply,
    decide,
    evolve,
    forked_draft,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import (
    INQUIRY_ID,
    NOW,
    REVIEWER,
    SECOND_REVIEWER,
    UNLICENSED,
    build_content,
    full_evidence,
    principal,
    say,
    with_claim,
    with_question,
)
from tests.property.curriculum.steps import in_review, persons

CONTENT = build_content(2)
APPROVALS, VERDICTS = full_evidence(CONTENT)
LATER = NOW + timedelta(hours=3)
REF = DraftRef("curriculum.draft", "c" * 64, "r" * 64)


def drafted(content=CONTENT, version=1, authorship=None) -> InquiryVersion:
    return ok(apply(None, CreateDraft(INQUIRY_ID, version, content, authorship)))[0]


def reviewed(content=CONTENT) -> InquiryVersion:
    approvals, verdicts = full_evidence(content)
    return in_review(content, approvals, verdicts)


def published(content=CONTENT) -> InquiryVersion:
    return ok(apply(reviewed(content), Publish(NOW)))[0]


def retired(content=CONTENT) -> InquiryVersion:
    return ok(apply(published(content), Retire()))[0]


def ok(outcome):
    assert not isinstance(outcome, Rejection), outcome
    return outcome


def refused(state, command) -> Rejection:
    outcome = apply(state, command)
    assert isinstance(outcome, Rejection), (command, outcome)
    assert decide(state, command) == outcome
    return outcome


def approval_of(content, unit_id, reviewer=REVIEWER) -> Approval:
    unit = next(unit for unit in content.units if unit.unit_id == unit_id)
    return Approval(unit.unit_id, unit.hash, reviewer, NOW)


EVERY_COMMAND = (
    CreateDraft(INQUIRY_ID, 1, CONTENT), Edit(CONTENT), Approve(approval_of(CONTENT, "title")), Preapprove(next(iter(VERDICTS))), Submit(), Reject(),
    Publish(NOW), Retire(), Fork(9),
)


# --- the values the commands are made of -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("make", [
    lambda: Approval("Bad Id", "sha256:" + "a" * 64, REVIEWER, NOW), lambda: Approval("title", "a" * 64, REVIEWER, NOW),
    lambda: Approval("title", "sha256:" + "a" * 64, "", NOW), lambda: Approval("title", "sha256:" + "a" * 64, REVIEWER, datetime(2027, 1, 1)),
    lambda: Approval("title", "sha256:" + "a" * 64, REVIEWER, datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=1)))),
    lambda: Preapproval("a" * 63, "verdict-1"), lambda: Preapproval("A" * 64, "verdict-1"), lambda: Preapproval("sha256:" + "a" * 64, "verdict-1"),
    lambda: Preapproval("a" * 64, ""), lambda: Preapproval(None, "verdict-1"),
    lambda: Publish(datetime(2027, 1, 1)), lambda: Publish(datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=-8)))),
    lambda: InquiryVersion("Bad", 1, Status.DRAFT, CONTENT), lambda: InquiryVersion(INQUIRY_ID, 0, Status.DRAFT, CONTENT),
    lambda: InquiryVersion(INQUIRY_ID, True, Status.DRAFT, CONTENT), lambda: InquiryVersion(INQUIRY_ID, 1.0, Status.DRAFT, CONTENT),
])
def test_what_no_reviewer_or_command_can_mean_is_refused(make) -> None:
    with pytest.raises(ValueError):
        make()


def test_an_approval_is_for_one_unit_at_one_hash_by_one_reviewer_at_one_time() -> None:
    approval = approval_of(CONTENT, "q1.l1")
    assert (approval.unit_id, approval.reviewer_id, approval.at) == ("q1.l1", REVIEWER, NOW) and approval.hash.startswith("sha256:")
    assert approval != approval_of(CONTENT, "q1.l1", SECOND_REVIEWER) and approval == approval_of(CONTENT, "q1.l1")


def test_a_preapproval_is_the_bare_hash_of_a_text_and_a_reference_to_the_verdict() -> None:
    digest = sha256_hex("What would change your mind?")
    assert Preapproval(digest, "verdict-9").text_hash == digest


def test_the_statuses_that_take_evidence_and_the_statuses_that_are_frozen_do_not_overlap() -> None:
    assert OPEN == (Status.DRAFT, Status.IN_REVIEW) and FROZEN == (Status.PUBLISHED, Status.RETIRED)
    assert set(OPEN).isdisjoint(FROZEN) and set(OPEN) | set(FROZEN) == set(Status)
    assert [status.value for status in Status] == ["draft", "in_review", "published", "retired"]


def test_every_event_has_a_versioned_type_reference() -> None:
    events = (DraftCreated, Edited, ApprovalRecorded, PreapprovalRecorded, Submitted, Returned, Published, Retired, Forked)
    assert [event.type_ref for event in events] == [
        "DraftCreated@v1", "Edited@v1", "ApprovalRecorded@v1", "PreapprovalRecorded@v1", "Submitted@v1", "Returned@v1", "Published@v1", "Retired@v1",
        "Forked@v1",
    ]


# --- creating a draft ---------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_draft_starts_with_the_content_no_evidence_and_every_unit_a_persons() -> None:
    state, events = ok(apply(None, CreateDraft(INQUIRY_ID, 1, CONTENT)))
    assert events == (DraftCreated(INQUIRY_ID, 1, CONTENT, persons(CONTENT)),)
    assert (state.inquiry_id, state.version, state.status, state.content) == (INQUIRY_ID, 1, Status.DRAFT, CONTENT)
    assert state.approvals == frozenset() and state.preapprovals == frozenset() and state.submitted_hash is None
    assert state.published_hash is None and state.published_at is None and state.content_hash == CONTENT.hash
    assert all(state.author_of(unit.unit_id) == UnitAuthor(unit.unit_id, Authorship.PERSON) for unit in CONTENT.units)
    assert state.author_of("nowhere") is None


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_draft_may_state_which_units_the_model_proposed() -> None:
    state = drafted(authorship=ai_drafted(CONTENT, REF))
    assert all(state.author_of(unit.unit_id) == UnitAuthor(unit.unit_id, Authorship.AI_DRAFTED, REF) for unit in CONTENT.units)
    partial = drafted(authorship=(UnitAuthor("title", Authorship.AI_DRAFTED, REF),))
    assert partial.author_of("title").authorship is Authorship.AI_DRAFTED and partial.author_of("q1.l1").authorship is Authorship.PERSON


@pytest.mark.invariant("CUR-I3", "unit")
def test_a_version_that_exists_cannot_be_created_again() -> None:
    for state in (drafted(), reviewed(), published(), retired()):
        assert refused(state, CreateDraft(INQUIRY_ID, state.version, CONTENT)).code == "exists"
        assert refused(state, CreateDraft(INQUIRY_ID, state.version + 1, CONTENT)).code == "exists"  # the aggregate is the version: any create is refused


@pytest.mark.parametrize("command", [command for command in EVERY_COMMAND if not isinstance(command, CreateDraft)], ids=lambda c: type(c).__name__)
def test_a_version_that_does_not_exist_takes_no_command_but_creation(command) -> None:
    assert refused(None, command).code == "unknown_version"


# --- editing ---------------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_edit_replaces_the_content_of_a_draft_and_keeps_the_evidence() -> None:
    state = ok(apply(drafted(), Approve(approval_of(CONTENT, "title"))))[0]
    edited = with_question(CONTENT, "q1", l1="Which part of that would you test first?")
    new, events = ok(apply(state, Edit(edited)))
    assert isinstance(events[0], Edited) and new.content == edited and new.status is Status.DRAFT
    assert new.approvals == state.approvals and new.preapprovals == state.preapprovals  # the approval of the title is kept: only a stale hash is not counted


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [reviewed(), published(), retired()], ids=["in_review", "published", "retired"])
def test_only_a_draft_can_be_edited(state) -> None:
    refusal = refused(state, Edit(with_question(CONTENT, "q1", l1="A changed question?")))
    assert refusal.code == "not_draft"
    assert apply(state, Edit(state.content)) == refusal  # not even the same content


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_edit_gives_a_changed_or_new_unit_to_a_person_and_leaves_an_unchanged_unit_with_its_author() -> None:
    state = drafted(authorship=ai_drafted(CONTENT, REF))
    edited = with_question(CONTENT, "q1", l1="A question the reviewer rewrote?")
    new = ok(apply(state, Edit(edited)))[0]
    assert new.author_of("q1.l1") == UnitAuthor("q1.l1", Authorship.PERSON)
    assert new.author_of("q1.l2") == UnitAuthor("q1.l2", Authorship.AI_DRAFTED, REF) and new.author_of("title").draft_ref == REF
    again = ok(apply(new, Edit(CONTENT)))[0]  # put the old words back: that is a change too, so a person's
    assert again.author_of("q1.l1") == UnitAuthor("q1.l1", Authorship.PERSON)
    wider = replace(CONTENT, concepts=(*CONTENT.concepts, replace(CONTENT.concepts[0], concept_id="newcomer")))
    assert ok(apply(state, Edit(wider)))[0].author_of("concept.newcomer") == UnitAuthor("concept.newcomer", Authorship.PERSON)


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_edit_may_state_the_authorship_of_the_units_it_brings_and_a_stated_one_wins() -> None:
    state = drafted()
    edited = with_question(CONTENT, "q1", l1="A question the model proposed again?")
    new = ok(apply(state, Edit(edited, (UnitAuthor("q1.l1", Authorship.AI_DRAFTED, REF),))))[0]
    assert new.author_of("q1.l1") == UnitAuthor("q1.l1", Authorship.AI_DRAFTED, REF) and new.author_of("q1.l2").authorship is Authorship.PERSON
    assert [author.unit_id for author in new.authorship] == sorted(unit.unit_id for unit in edited.units)  # one per unit, in id order


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_authorship_of_a_unit_that_no_longer_exists_is_dropped() -> None:
    state = drafted(authorship=ai_drafted(CONTENT, REF))
    narrower = replace(CONTENT, materials=CONTENT.materials[:3])
    new = ok(apply(state, Edit(narrower)))[0]
    assert new.author_of("material.m2b") is None and len(new.authorship) == len(narrower.units)


# --- approving ---------------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("state", [drafted(), reviewed()], ids=["draft", "in_review"])
def test_a_reviewer_approves_the_current_hash_of_a_unit_of_an_open_version(state) -> None:
    approval = approval_of(CONTENT, "q2.l3")
    new, events = ok(apply(state, Approve(approval)))
    assert events == (ApprovalRecorded(approval),) and approval in new.approvals and state.approvals <= new.approvals
    assert new.status is state.status and new.content == state.content


@pytest.mark.invariant("CUR-I2", "unit")
def test_two_reviewers_may_approve_the_same_unit_and_the_same_approval_twice_is_one() -> None:
    state = drafted()
    for reviewer in (REVIEWER, SECOND_REVIEWER, REVIEWER):
        state = ok(apply(state, Approve(approval_of(CONTENT, "title", reviewer))))[0]
    assert {approval.reviewer_id for approval in state.approvals} == {REVIEWER, SECOND_REVIEWER} and len(state.approvals) == 2


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_approval_of_a_unit_the_version_does_not_hold_or_of_another_hash_is_refused() -> None:
    state = drafted()
    assert refused(state, Approve(Approval("nowhere.text", "sha256:" + "a" * 64, REVIEWER, NOW))).code == "unknown_unit"
    stale = Approval("title", "sha256:" + "a" * 64, REVIEWER, NOW)
    assert refused(state, Approve(stale)).code == "stale_hash"
    other_units_hash = next(unit.hash for unit in CONTENT.units if unit.unit_id == "q1.l1")
    assert refused(state, Approve(Approval("title", other_units_hash, REVIEWER, NOW))).code == "stale_hash"  # a hash of another unit does not do


@pytest.mark.invariant("CUR-I2", "unit")
def test_after_an_edit_the_old_hash_of_a_unit_can_no_longer_be_approved() -> None:
    old = approval_of(CONTENT, "q1.l1")
    state = ok(apply(drafted(), Edit(with_question(CONTENT, "q1", l1="A different question?"))))[0]
    assert refused(state, Approve(old)).code == "stale_hash"
    assert ok(apply(state, Approve(approval_of(state.content, "q1.l1"))))[0].approvals


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [published(), retired()], ids=["published", "retired"])
def test_a_frozen_version_takes_no_approval_and_no_preapproval(state) -> None:
    assert refused(state, Approve(approval_of(CONTENT, "title"))).code == "not_open"
    assert refused(state, Preapprove(next(iter(VERDICTS)))).code == "not_open"


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("state", [drafted(), reviewed()], ids=["draft", "in_review"])
def test_a_verdict_of_005_is_recorded_on_an_open_version_and_may_be_for_any_text(state) -> None:
    verdict = Preapproval(sha256_hex("any text at all"), "verdict-x")
    new, events = ok(apply(state, Preapprove(verdict)))
    assert events == (PreapprovalRecorded(verdict),) and verdict in new.preapprovals and state.preapprovals <= new.preapprovals


# --- submitting and sending back ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_submitting_a_draft_puts_it_in_review_at_the_hash_of_its_content() -> None:
    state = ok(apply(drafted(), Approve(approval_of(CONTENT, "title"))))[0]
    new, events = ok(apply(state, Submit()))
    assert events == (Submitted(CONTENT.hash),) and new.status is Status.IN_REVIEW and new.submitted_hash == CONTENT.hash
    assert new.approvals == state.approvals and new.content == CONTENT and new.published_hash is None


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_draft_that_is_not_complete_may_still_be_submitted_for_review_the_gate_is_publication() -> None:
    incomplete = replace(CONTENT, for_minors=None)
    assert ok(apply(drafted(incomplete), Submit()))[0].status is Status.IN_REVIEW


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [reviewed(), published(), retired()], ids=["in_review", "published", "retired"])
def test_only_a_draft_can_be_submitted(state) -> None:
    assert refused(state, Submit()).code == "not_draft"


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_version_sent_back_is_a_draft_again_and_keeps_every_approval_and_verdict() -> None:
    state = reviewed()
    new, events = ok(apply(state, Reject()))
    assert events == (Returned(),) and new.status is Status.DRAFT and new.submitted_hash is None
    assert new.approvals == state.approvals == APPROVALS and new.preapprovals == state.preapprovals == VERDICTS and new.content == state.content


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [drafted(), published(), retired()], ids=["draft", "published", "retired"])
def test_only_a_version_in_review_can_be_sent_back(state) -> None:
    assert refused(state, Reject()).code == "not_in_review"


# --- publishing -----------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_a_version_in_review_that_passes_every_check_is_published_at_the_hash_of_its_content() -> None:
    state = reviewed()
    new, events = ok(apply(state, Publish(LATER)))
    assert events == (Published(CONTENT.hash, LATER),)
    assert new.status is Status.PUBLISHED and new.published_hash == CONTENT.hash == new.content_hash and new.published_at == LATER
    assert (new.content, new.authorship, new.approvals, new.preapprovals, new.submitted_hash) == (
        state.content, state.authorship, state.approvals, state.preapprovals, state.submitted_hash)


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("state", [drafted(), published(), retired()], ids=["draft", "published", "retired"])
def test_only_a_version_in_review_can_be_published(state) -> None:
    assert refused(state, Publish(NOW)).code == "not_in_review"


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_draft_with_all_its_evidence_is_still_not_published_without_being_submitted() -> None:
    approvals, verdicts = full_evidence(CONTENT)
    state = replace(drafted(), approvals=approvals, preapprovals=verdicts)
    assert refused(state, Publish(NOW)).code == "not_in_review"


def with_evidence(content):
    approvals, verdicts = full_evidence(content)
    return in_review(content, approvals, verdicts)


DEFECTS = {
    "incomplete": lambda c: replace(c, for_minors=None),
    "leak": lambda c: with_question(c, "q1", l2=say(c.teaching[0].l2, principal(c, "c1"))),
    "unreadable": lambda c: with_question(c, "q2", text="One. Two. Three. Four."),
    "unlicensed": lambda c: replace(c, source=UNLICENSED),
}


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("code", list(DEFECTS))
def test_each_predicate_of_publication_refuses_with_its_own_code_though_everything_is_approved(code) -> None:
    content = DEFECTS[code](CONTENT)
    outcome = refused(with_evidence(content), Publish(NOW))
    assert outcome.code == code and outcome.detail.startswith(f"{code} (")


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_approval_is_missing_for_a_unit_a_verdict_is_missing_for_a_text_and_either_refuses_with_unapproved() -> None:
    for unit in ("title", "q1.l1", "claim.c1", "material.m1a", "structure"):
        state = replace(reviewed(), approvals=frozenset(a for a in APPROVALS if a.unit_id != unit))
        outcome = refused(state, Publish(NOW))
        assert outcome.code == "unapproved" and f"unapproved {unit}" in outcome.detail, unit
    missing = sha256_hex(CONTENT.teaching[0].l1)
    state = replace(reviewed(), preapprovals=frozenset(v for v in VERDICTS if v.text_hash != missing))
    outcome = refused(state, Publish(NOW))
    assert outcome.code == "unapproved" and "not_preapproved q1.l1" in outcome.detail


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_material_needs_a_reviewers_approval_but_no_verdict_of_005() -> None:
    state = replace(reviewed(), preapprovals=frozenset(v for v in VERDICTS if v.text_hash != sha256_hex(CONTENT.materials[0].text)))
    assert ok(apply(state, Publish(NOW)))[0].status is Status.PUBLISHED  # the material's text has no verdict and none is asked for
    state = replace(reviewed(), approvals=frozenset(a for a in APPROVALS if a.unit_id != "material.m1a"))
    assert refused(state, Publish(NOW)).code == "unapproved"


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_approval_of_an_older_hash_does_not_count_for_the_edited_unit() -> None:
    stale_title = Approval("title", "sha256:" + sha256_hex("an older title"), REVIEWER, NOW)
    approvals = frozenset(a for a in APPROVALS if a.unit_id != "title") | {stale_title}
    outcome = refused(replace(reviewed(), approvals=approvals), Publish(NOW))
    assert outcome.code == "unapproved" and "unapproved title" in outcome.detail


@pytest.mark.invariant("CUR-I2", "unit")
def test_two_units_that_say_the_same_words_are_two_units_and_the_approval_of_one_does_not_cover_the_other() -> None:
    twins = with_question(CONTENT, "q1", l1="Same words?", l2="Same words?")
    first, second = (next(unit for unit in twins.units if unit.unit_id == unit_id) for unit_id in ("q1.l1", "q1.l2"))
    assert first.hash != second.hash  # the id of the unit is part of what is hashed
    approvals, verdicts = full_evidence(twins)
    outcome = refused(in_review(twins, frozenset(a for a in approvals if a.unit_id != "q1.l2"), verdicts), Publish(NOW))
    assert outcome.code == "unapproved" and outcome.detail == "unapproved (1): unapproved q1.l2"


@pytest.mark.invariant("CUR-I2", "unit")
def test_when_several_predicates_fail_the_first_in_order_names_the_refusal_and_the_detail_lists_them_all() -> None:
    content = CONTENT
    for defect in DEFECTS.values():
        content = defect(content)
    state = in_review(content, frozenset(), frozenset())
    outcome = refused(state, Publish(NOW))
    positions = [outcome.detail.index(f"{code} (") for code in ("incomplete", "leak", "unreadable", "unlicensed", "unapproved")]
    assert outcome.code == "incomplete" and positions == sorted(positions)
    repaired = content  # repair them one at a time, in order: the next one in line names the refusal
    for repair, expected_next in ((lambda c: replace(c, for_minors=True), "leak"), (lambda c: with_question(c, "q1", l2=CONTENT.teaching[0].l2), "unreadable"),
                                  (lambda c: with_question(c, "q2", text=CONTENT.teaching[1].text), "unlicensed"), (lambda c: replace(c, source=CONTENT.source), "unapproved")):
        repaired = repair(repaired)
        assert refused(in_review(repaired, frozenset(), frozenset()), Publish(NOW)).code == expected_next
    assert refused(in_review(repaired, frozenset(), frozenset()), Publish(NOW)).detail.startswith("unapproved (")
    approvals, verdicts = full_evidence(repaired)
    assert ok(apply(in_review(repaired, approvals, verdicts), Publish(NOW)))[0].status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_detail_of_a_refusal_counts_the_problems_and_names_at_most_five() -> None:
    outcome = refused(in_review(CONTENT, frozenset(), frozenset()), Publish(NOW))
    assert outcome.code == "unapproved" and outcome.detail.startswith(f"unapproved ({len(CONTENT.units) + len(VERDICTS)}): ")
    assert outcome.detail.count("unapproved ") + outcome.detail.count("not_preapproved ") == 5 + 1  # the header names the code once more


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_refused_publication_leaves_the_version_in_review_with_its_evidence() -> None:
    state = in_review(DEFECTS["leak"](CONTENT), *full_evidence(DEFECTS["leak"](CONTENT)))
    assert refused(state, Publish(NOW)).code == "leak"
    assert state.status is Status.IN_REVIEW and state.published_hash is None and state.published_at is None


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_evidence_of_another_hash_of_the_same_content_is_not_asked_for_and_extra_evidence_does_no_harm() -> None:
    approvals, verdicts = full_evidence(CONTENT, SECOND_REVIEWER)
    state = in_review(CONTENT, APPROVALS | approvals | {Approval("title", "sha256:" + sha256_hex("another"), REVIEWER, NOW)}, VERDICTS | verdicts)
    assert ok(apply(state, Publish(NOW)))[0].status is Status.PUBLISHED


# --- retiring and forking ---------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I3", "unit")
def test_a_published_version_is_retired_and_nothing_else_about_it_changes() -> None:
    state = published()
    new, events = ok(apply(state, Retire()))
    assert events == (Retired(),) and new.status is Status.RETIRED
    assert replace(new, status=Status.PUBLISHED) == state  # the content, the hash, the time and the evidence are as published


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [drafted(), reviewed(), retired()], ids=["draft", "in_review", "retired"])
def test_only_a_published_version_can_be_retired(state) -> None:
    assert refused(state, Retire()).code == "not_published"


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [published(), retired()], ids=["published", "retired"])
def test_a_frozen_version_is_forked_into_a_later_version_number(state) -> None:
    new, events = ok(apply(state, Fork(state.version + 1)))
    assert events == (Forked(state.version + 1),) and new == state  # the source is untouched
    draft = forked_draft(state, events[0])
    assert (draft.inquiry_id, draft.version, draft.status) == (INQUIRY_ID, state.version + 1, Status.DRAFT)
    assert draft.content == state.content and draft.authorship == state.authorship
    assert draft.approvals == frozenset() and draft.preapprovals == frozenset()  # none of the approvals goes with it (CUR-I3)
    assert draft.published_hash is None and draft.published_at is None and draft.submitted_hash is None


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [published(), retired()], ids=["published", "retired"])
def test_a_fork_into_the_same_or_an_earlier_version_number_is_refused(state) -> None:
    for number in (state.version, state.version - 1, 0, -3):
        assert refused(state, Fork(number)).code == "cannot_fork", number
    assert ok(apply(state, Fork(state.version + 7)))[1] == (Forked(state.version + 7),)


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("state", [drafted(), reviewed()], ids=["draft", "in_review"])
def test_only_a_frozen_version_can_be_forked(state) -> None:
    assert refused(state, Fork(5)).code == "cannot_fork"


@pytest.mark.invariant("CUR-I3", "unit")
def test_the_fork_of_a_version_leaves_the_source_hash_where_it_was_and_an_edit_of_the_fork_does_not_touch_the_source() -> None:
    source = published()
    draft = forked_draft(source, ok(apply(source, Fork(2)))[1][0])
    edited = ok(apply(draft, Edit(with_claim(CONTENT, "c1", statement="A claim that has been reworded for the next version."))))[0]
    assert edited.content_hash != source.content_hash and source.content == CONTENT and source.published_hash == CONTENT.hash
    assert ok(apply(draft, Submit()))[0].status is Status.IN_REVIEW and refused(draft, Publish(NOW)).code == "not_in_review"


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize(("state", "allowed"), [(published(), (Fork, Retire)), (retired(), (Fork,))], ids=["published", "retired"])
def test_a_frozen_version_takes_a_fork_and_a_published_one_a_retirement_and_nothing_else(state, allowed) -> None:
    for command in EVERY_COMMAND:
        outcome = apply(state, command)
        assert isinstance(outcome, Rejection) != isinstance(command, allowed), command
        if isinstance(outcome, Rejection):
            assert state.content_hash == CONTENT.hash and state.published_hash == CONTENT.hash and state.content == CONTENT


@pytest.mark.invariant("CUR-I3", "unit")
def test_a_retired_version_is_not_published_again_and_a_published_one_is_not_published_twice() -> None:
    assert refused(published(), Publish(LATER)).code == "not_in_review" and refused(retired(), Publish(LATER)).code == "not_in_review"


# --- evolve and apply ----------------------------------------------------------------------------------------------------------------------------------------


def test_the_first_event_of_a_version_is_the_draft_and_the_rest_fold_over_it() -> None:
    events = (
        DraftCreated(INQUIRY_ID, 1, CONTENT, persons(CONTENT)), ApprovalRecorded(approval_of(CONTENT, "title")),
        PreapprovalRecorded(next(iter(VERDICTS))), Submitted(CONTENT.hash), Returned(), Submitted(CONTENT.hash), Published(CONTENT.hash, LATER), Retired(),
    )
    state = reduce(evolve, events, None)
    assert state.status is Status.RETIRED and state.published_hash == CONTENT.hash and state.published_at == LATER and state.submitted_hash == CONTENT.hash
    assert len(state.approvals) == 1 and len(state.preapprovals) == 1


def test_a_version_starts_with_a_draft_created_event_and_not_with_any_other() -> None:
    with pytest.raises(AssertionError):
        evolve(None, Submitted(CONTENT.hash))


def test_an_edit_event_replaces_the_content_and_the_authorship_and_a_fork_event_changes_nothing() -> None:
    state = drafted()
    other = with_question(CONTENT, "q1", l1="Another first hint?")
    assert evolve(state, Edited(other, persons(other))) == replace(state, content=other, authorship=persons(other))
    assert evolve(published(), Forked(2)) == published()


def test_apply_returns_the_state_after_the_command_and_the_events_that_led_there() -> None:
    state = drafted()
    command = Approve(approval_of(CONTENT, "title"))
    new, events = ok(apply(state, command))
    assert events == ok(decide(state, command)) and new == reduce(evolve, events, state)


@pytest.mark.parametrize("command", EVERY_COMMAND, ids=lambda c: type(c).__name__)
def test_a_rejection_changes_nothing_and_decide_does_not_mutate_its_input(command) -> None:
    for state in (None, drafted(), reviewed(), published(), retired()):
        before = state
        outcome = decide(state, command)
        assert state == before
        if isinstance(outcome, Rejection):
            assert apply(state, command) == outcome and outcome.code and outcome.detail


def test_the_aggregate_refuses_with_these_codes_and_no_others() -> None:
    states = (None, drafted(), reviewed(), published(), retired(), in_review(CONTENT, frozenset(), frozenset()),
              *(with_evidence(defect(CONTENT)) for defect in DEFECTS.values()))
    extra = (Approve(Approval("nowhere", "sha256:" + "a" * 64, REVIEWER, NOW)), Approve(Approval("title", "sha256:" + "a" * 64, REVIEWER, NOW)), Fork(0))
    seen = {outcome.code for state in states for command in (*EVERY_COMMAND, *extra) if isinstance(outcome := decide(state, command), Rejection)}
    assert seen == {"exists", "unknown_version", "not_draft", "not_open", "unknown_unit", "stale_hash", "not_in_review", "not_published", "cannot_fork",
                    "incomplete", "leak", "unreadable", "unlicensed", "unapproved"}
