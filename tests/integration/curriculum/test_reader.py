"""`CurriculumReader`, the `CurriculumPort`, the `AssessmentPort` and `ConceptLabels` over the in-memory adapters: the next inquiry, the pinned
versions, the concealed terms, the assessment questions and the labels (specs/003-curriculum contracts/curriculum-api.md, FR-CUR-5, FR-CUR-18,
FR-CUR-20, CUR-D19, CUR-D37; invariants.md CUR-I3). Every inquiry is invented and nothing reads `content/`.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.contracts.types import (
    AssessmentQuestion,
    ClaimRef,
    ConceptRef,
    InquiryRef,
    NoInquiry,
    ProgressView,
    PublishedInquiry,
    UnknownInquiry,
)
from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.course import Course
from socratic_ai_tutor.curriculum.domain.inquiry import Concept, InquiryContent, Status
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.property.curriculum.builders import build_content

SECOND = "inquiry-2"
COURSE = "course-1"


def only(*claims: str) -> InquiryContent:
    """The inquiry of the invented claims named (of `c1` to `c4`) with their concepts, questions and materials."""
    full = build_content(4)
    kept = tuple(claim for claim in full.claims if claim.claim_id in claims)
    concepts = {concept for claim in kept for concept in claim.concepts}
    questions = tuple(question for question in full.questions if question.claim_id in claims)
    asked = {question.question_id for question in questions}
    return replace(full, concepts=tuple(c for c in full.concepts if c.concept_id in concepts), claims=kept, questions=questions,
                   materials=tuple(m for m in full.materials if m.question_id in asked))


FIRST_CONTENT = only("c1", "c2")  # evidence, sampling
SECOND_CONTENT = only("c3", "c4")  # correlation, definition


def course(rig: Rig, *members: str, edges: tuple[tuple[str, str], ...] = ()) -> None:
    rig.courses.save(Course(COURSE, members, frozenset(edges)))


def two_published(rig: Rig | None = None) -> tuple[Rig, InquiryRef, InquiryRef]:
    rig = rig or Rig()
    first = rig.publish_new(FIRST_CONTENT, INQUIRY)
    rig.clock.advance(60)
    second = rig.publish_new(SECOND_CONTENT, SECOND)
    course(rig, INQUIRY, SECOND, edges=((INQUIRY, SECOND),))
    return rig, rig.ref(first), rig.ref(second)


def progress(**resolved: list[str]) -> ProgressView:
    return ProgressView({name.replace("_", "-"): claims for name, claims in resolved.items()})


def offered(outcome: object) -> PublishedInquiry:
    assert isinstance(outcome, PublishedInquiry), outcome
    return outcome


# --- the next inquiry ------------------------------------------------------------------------------------------------------------------


def test_the_next_inquiry_is_the_first_the_learner_has_not_done_in_the_courses_order() -> None:
    rig, first, second = two_published()
    assert offered(rig.reader.next_inquiry(COURSE, ProgressView())).ref == first
    assert offered(rig.reader.next_inquiry(COURSE, progress(inquiry_1=["c1"]))).ref == first  # one of its two claims is not yet resolved
    assert offered(rig.reader.next_inquiry(COURSE, progress(inquiry_1=["c1", "c2"]))).ref == second
    assert offered(rig.reader.next_inquiry(COURSE, progress(inquiry_1=["c2", "c1", "c9"], inquiry_2=["c3"]))).ref == second
    assert rig.reader.next_inquiry(COURSE, progress(inquiry_1=["c1", "c2"], inquiry_2=["c3", "c4"])) == NoInquiry("course_complete")


def test_the_published_inquiry_carries_what_the_tutoring_context_assembles_a_session_from() -> None:
    rig, _, _ = two_published()
    inquiry = offered(rig.reader.next_inquiry(COURSE, ProgressView()))
    content = rig.catalog.get(INQUIRY, 1).content
    assert inquiry.title.text == content.title and inquiry.title.text_hash == sha256_hex(content.title) and inquiry.title.verdict_ref.startswith("verdict-")
    assert [q.question_id for q in inquiry.questions] == ["q1", "q2"] and [q.position for q in inquiry.questions] == [1, 2]
    assert [claim.claim_id for claim in inquiry.claims] == ["c1", "c2"] and inquiry.claims[0].concealed == content.claims[0].concealed
    assert inquiry.for_minors is False and inquiry.source.origin.document_id == content.source.origin.document_id
    assert inquiry.fallbacks.frame.text == content.fallbacks.frame and all(f.verdict_ref for f in (inquiry.fallbacks.frame, inquiry.fallbacks.probe))
    assert not hasattr(inquiry, "materials") and not hasattr(inquiry, "assessment_questions")  # materials are retrieved, assessment is another port


def test_a_course_that_does_not_exist_and_a_member_that_is_not_published_have_none_to_give() -> None:
    rig = Rig()
    assert rig.reader.next_inquiry("nowhere", ProgressView()) == NoInquiry("unknown_course")
    rig.draft(FIRST_CONTENT)
    course(rig, INQUIRY)
    assert rig.reader.next_inquiry(COURSE, ProgressView()) == NoInquiry("unpublished")  # a draft is not offered
    rig.approve_all(INQUIRY, 1)
    rig.workflow.submit(INQUIRY, 1)
    assert rig.reader.next_inquiry(COURSE, ProgressView()) == NoInquiry("unpublished")  # nor is a version in review
    rig.workflow.publish(INQUIRY, 1)
    assert isinstance(rig.reader.next_inquiry(COURSE, ProgressView()), PublishedInquiry)


def test_a_member_whose_published_version_declares_a_prerequisite_that_is_not_done_is_blocked() -> None:
    rig = Rig()
    rig.publish_new(replace(FIRST_CONTENT, prerequisites=(SECOND,)), INQUIRY)
    rig.publish_new(SECOND_CONTENT, SECOND)
    course(rig, INQUIRY, SECOND)  # no edge in the course: the version's own declaration blocks
    assert rig.reader.next_inquiry(COURSE, ProgressView()) == NoInquiry("blocked")
    assert rig.reader.next_inquiry(COURSE, progress(inquiry_2=["c3", "c4"])).ref.inquiry_id == INQUIRY


def test_a_prerequisite_edge_of_the_course_blocks_until_the_prerequisite_is_complete() -> None:
    rig = Rig()
    rig.publish_new(FIRST_CONTENT, INQUIRY)
    rig.publish_new(SECOND_CONTENT, SECOND)
    course(rig, SECOND, INQUIRY, edges=((SECOND, INQUIRY),))  # the order itself puts the prerequisite first
    assert offered(rig.reader.next_inquiry(COURSE, ProgressView())).ref.inquiry_id == SECOND
    assert offered(rig.reader.next_inquiry(COURSE, progress(inquiry_2=["c3", "c4"]))).ref.inquiry_id == INQUIRY


def test_a_version_whose_claims_are_not_all_resolved_is_not_complete_and_one_with_no_teaching_question_is_never_complete() -> None:
    rig = Rig()
    rig.publish_new(FIRST_CONTENT, INQUIRY)
    course(rig, INQUIRY)
    assert offered(rig.reader.next_inquiry(COURSE, progress(inquiry_1=[]))).ref.inquiry_id == INQUIRY
    assert offered(rig.reader.next_inquiry(COURSE, ProgressView({INQUIRY: {"c1"}}))).ref.inquiry_id == INQUIRY
    assert rig.reader.next_inquiry(COURSE, ProgressView({INQUIRY: {"c1", "c2"}})) == NoInquiry("course_complete")


def test_a_retired_version_is_not_offered_and_the_newest_published_is() -> None:
    rig, first, _ = two_published()
    rig.workflow.retire(INQUIRY, 1)
    assert rig.reader.next_inquiry(COURSE, ProgressView()) == NoInquiry("unpublished")  # the only version of the first inquiry is retired
    republished = rig.workflow.fork(INQUIRY, 1)
    rig.approve_all(INQUIRY, republished.version)
    rig.workflow.submit(INQUIRY, republished.version)
    rig.clock.advance(60)
    rig.workflow.publish(INQUIRY, republished.version)
    assert offered(rig.reader.next_inquiry(COURSE, ProgressView())).ref.version == 2 and first.version == 1


# --- a session keeps its version (CUR-I3) ---------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_session_started_on_version_one_keeps_it_when_version_two_is_published_overnight() -> None:
    rig, first, _ = two_published()
    started = offered(rig.reader.next_inquiry(COURSE, ProgressView()))
    assert started.ref == first
    draft = rig.workflow.fork(INQUIRY, 1)
    rig.workflow.edit(INQUIRY, draft.version, replace(draft.content, title="How do we come to trust what we are told?"))
    rig.approve_all(INQUIRY, draft.version)
    rig.workflow.submit(INQUIRY, draft.version)
    rig.clock.advance(8 * 3600)
    rig.workflow.publish(INQUIRY, draft.version)
    [pinned] = rig.reader.inquiries([first])
    assert pinned == started and pinned.title.text == FIRST_CONTENT.title  # the pin returns exactly what was offered
    newer = offered(rig.reader.next_inquiry(COURSE, ProgressView()))  # a new session is offered the newer version
    assert newer.ref.version == 2 and newer.ref != first and newer.title.text == "How do we come to trust what we are told?"
    assert [c.text for c in rig.reader.retrieve(first, "q1", 5)] == [FIRST_CONTENT.materials[0].text]


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_reference_is_exact_a_wrong_hash_an_unpublished_version_and_an_unknown_inquiry_are_refused_by_id() -> None:
    rig, first, _ = two_published()
    draft = rig.workflow.fork(INQUIRY, 1)
    for bad in (replace(first, content_hash="sha256:" + "0" * 64), InquiryRef(INQUIRY, 9, first.content_hash), InquiryRef("inquiry-9", 1, first.content_hash),
                InquiryRef(INQUIRY, draft.version, draft.content_hash)):
        with pytest.raises(UnknownInquiry) as raised:
            rig.reader.inquiries([first, bad])
        assert bad.inquiry_id in str(raised.value) and str(bad.version) in str(raised.value)
    assert [inquiry.ref for inquiry in rig.reader.inquiries([first])] == [first] and rig.reader.inquiries([]) == []


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_retired_version_stays_resolvable_by_its_exact_reference() -> None:
    rig, first, _ = two_published()
    rig.workflow.retire(INQUIRY, 1)
    assert [inquiry.ref for inquiry in rig.reader.inquiries([first])] == [first]
    assert rig.catalog.get(INQUIRY, 1).status is Status.RETIRED


# --- concealed terms and claims ----------------------------------------------------------------------------------------------------------


def test_the_concealed_terms_of_a_claim_are_those_of_that_version_in_order_without_repeats() -> None:
    rig, first, _ = two_published()
    content = rig.catalog.get(INQUIRY, 1).content
    assert rig.reader.claim_terms([ClaimRef(first, "c1")]) == list(content.claims[0].concealed)
    assert rig.reader.claim_terms([ClaimRef(first, "c1"), ClaimRef(first, "c2"), ClaimRef(first, "c1")]) == [*content.claims[0].concealed, *content.claims[1].concealed]
    assert rig.reader.claim_terms([]) == []
    for bad in (ClaimRef(first, "c9"), ClaimRef(replace(first, version=7), "c1"), ClaimRef(replace(first, content_hash="sha256:" + "1" * 64), "c1")):
        with pytest.raises(UnknownInquiry):
            rig.reader.claim_terms([bad])


def test_the_terms_concealed_for_a_concept_are_those_of_every_claim_that_bears_on_it_in_the_newest_version_of_each_inquiry() -> None:
    rig, _, _ = two_published()
    content = rig.catalog.get(INQUIRY, 1).content
    assert rig.reader.concealed_terms([ConceptRef("evidence")]) == list(content.claims[0].concealed)
    assert rig.reader.concealed_terms([ConceptRef("evidence"), ConceptRef("sampling")]) == [*content.claims[0].concealed, *content.claims[1].concealed]
    assert rig.reader.concealed_terms([ConceptRef("evidence"), ConceptRef("evidence")]) == list(content.claims[0].concealed)
    assert rig.reader.concealed_terms([ConceptRef("nothing-of-the-sort")]) == [] and rig.reader.concealed_terms([]) == []
    rig.workflow.retire(INQUIRY, 1)
    assert rig.reader.concealed_terms([ConceptRef("evidence")]) == list(content.claims[0].concealed)  # a retired version still conceals
    draft = rig.workflow.create_draft("inquiry-3", only("c1"))  # a draft conceals nothing and hides nothing
    assert draft.status is Status.DRAFT and rig.reader.concealed_terms([ConceptRef("evidence")]) == list(content.claims[0].concealed)


def test_a_concept_is_taught_by_the_newest_published_version_that_teaches_it() -> None:
    rig, first, second = two_published()
    assert [inquiry.ref for inquiry in rig.reader.inquiries_for([ConceptRef("evidence")])] == [first]
    assert [inquiry.ref for inquiry in rig.reader.inquiries_for([ConceptRef("correlation"), ConceptRef("evidence")])] == [second, first]
    assert [inquiry.ref for inquiry in rig.reader.inquiries_for([ConceptRef("evidence"), ConceptRef("sampling")])] == [first]  # one inquiry, listed once
    assert rig.reader.inquiries_for([ConceptRef("unknown")]) == [] and rig.reader.inquiries_for([]) == []
    rig.clock.advance(3600)
    again = rig.publish_new(replace(FIRST_CONTENT, title="A second inquiry about the same idea"), "inquiry-3")  # a later one that teaches it too
    assert [inquiry.ref for inquiry in rig.reader.inquiries_for([ConceptRef("evidence")])] == [rig.ref(again)]
    rig.workflow.retire("inquiry-3", 1)
    assert [inquiry.ref for inquiry in rig.reader.inquiries_for([ConceptRef("evidence")])] == [first]  # a retired version is not recommended


def test_a_concept_that_only_a_claim_without_a_teaching_question_bears_on_is_not_taught() -> None:
    rig = Rig()
    content = only("c1")
    content = replace(content, questions=tuple(q for q in content.questions if q.question_id.startswith(("x", "y"))), materials=())
    # no teaching question: the version cannot be published, so the question is about what a published one with another claim teaches
    assert rig.workflow.create_draft(INQUIRY, content).status is Status.DRAFT and rig.reader.inquiries_for([ConceptRef("evidence")]) == []


# --- assessment questions ----------------------------------------------------------------------------------------------------------------------


def test_the_assessment_questions_of_a_published_version_come_with_their_claims_rubric_options_and_concealed_terms() -> None:
    rig, first, _ = two_published()
    questions = rig.reader.assessment_questions([first])
    assert [q.question_id for q in questions] == ["x1", "y1", "x2", "y2"] and all(isinstance(q, AssessmentQuestion) and q.inquiry == first for q in questions)
    explain, choice = questions[0], questions[1]
    content = rig.catalog.get(INQUIRY, 1).content
    assert (explain.format, explain.claim_id, explain.concepts) == ("explain", "c1", ("evidence",)) and explain.options == ()
    assert explain.rubric[0].element_id == "e1" and explain.concealed == content.claims[0].concealed and explain.text.verdict_ref
    assert choice.format == "choice" and [o.option_id for o in choice.options] == ["o1", "o2", "o3"] and [o.correct for o in choice.options] == [True, False, False]
    assert sum(o.correct for o in choice.options) == 1 and all(o.text.verdict_ref for o in choice.options)


def test_no_assessment_question_is_offered_for_a_retired_version_an_unknown_reference_or_nothing() -> None:
    rig, first, second = two_published()
    assert rig.reader.assessment_questions([]) == []
    assert rig.reader.assessment_questions([replace(first, version=9), replace(first, content_hash="sha256:" + "0" * 64)]) == []
    both = rig.reader.assessment_questions([first, second])
    assert [q.question_id for q in both] == ["x1", "y1", "x2", "y2", "x3", "y3", "x4", "y4"]
    rig.workflow.retire(INQUIRY, 1)
    assert [q.question_id for q in rig.reader.assessment_questions([first, second])] == ["x3", "y3", "x4", "y4"]


# --- labels ----------------------------------------------------------------------------------------------------------------------------------------


def labels(rig: Rig, *concept_ids: str) -> dict[str, str]:
    return dict(asyncio.run(rig.reader.labels(list(concept_ids))))


def test_the_labels_give_the_label_of_each_concept_by_id_and_leave_out_the_rest() -> None:
    rig, _, _ = two_published()
    assert labels(rig, "evidence", "correlation", "nothing") == {"evidence": "support from a result", "correlation": "things that vary together"}
    assert labels(rig) == {}


def test_a_retired_versions_label_is_still_given_and_the_newest_publication_names_the_concept() -> None:
    rig, _, _ = two_published()
    rig.workflow.retire(SECOND, 1)
    assert labels(rig, "definition") == {"definition": "what makes a definition good"}
    renamed = replace(FIRST_CONTENT, concepts=(Concept("evidence", "what a result gives us"), *FIRST_CONTENT.concepts[1:]))
    draft = rig.workflow.fork(INQUIRY, 1)
    rig.workflow.edit(INQUIRY, draft.version, renamed)
    rig.approve_all(INQUIRY, draft.version)
    rig.workflow.submit(INQUIRY, draft.version)
    rig.clock.advance(3600)
    rig.workflow.publish(INQUIRY, draft.version)
    assert labels(rig, "evidence") == {"evidence": "what a result gives us"}


def test_a_version_that_is_not_published_does_not_name_a_concept() -> None:
    rig = Rig()
    rig.draft(FIRST_CONTENT)
    assert labels(rig, "evidence") == {}
