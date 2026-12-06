"""The reader and the fake the other contexts test on behave the same (specs/003-curriculum contracts/curriculum-api.md, CUR-D37).

`001-tutoring`, `002-learner-progress` and `008-outcomes` run their tests against `FakeCurriculum` and ship against the real
`CurriculumReader`. The fake is only worth having if a test that passes on it would pass on the reader, so one catalog (published versions of
two inquiries, a newer version of the first, a retired inquiry, a draft, a version in review, courses that are complete, blocked, unpublished
or unknown) is held by the real reader and the fake, and every call of the three ports is made on both: the answers, the order of the answers
and the refusals must be equal. The fake is fed the published inquiries and the materials the reader serves, so what is compared is the
selection (which version, which claims, which order, what is refused), not the conversion of a version into the published language.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest

from socratic_ai_tutor.curriculum.contracts import (
    ClaimRef,
    ConceptRef,
    FakeCurriculum,
    InquiryRef,
    NoInquiry,
    ProgressView,
    PublishedInquiry,
    UnknownInquiry,
)
from socratic_ai_tutor.curriculum.domain.course import Course
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryContent
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import build_content

PHASES = ("pre", "explain")


def only(*claims: str) -> InquiryContent:
    """The invented inquiry of the claims named (of `c1` to `c4`) with their concepts, questions and materials."""
    full = build_content(4)
    kept = tuple(claim for claim in full.claims if claim.claim_id in claims)
    concepts = {concept for claim in kept for concept in claim.concepts}
    questions = tuple(question for question in full.questions if question.claim_id in claims)
    asked = {question.question_id for question in questions}
    return replace(full, concepts=tuple(c for c in full.concepts if c.concept_id in concepts), claims=kept, questions=questions,
                   materials=tuple(m for m in full.materials if m.question_id in asked))


@dataclass(frozen=True)
class World:
    rig: Rig
    real: Any  # the CurriculumReader
    fake: FakeCurriculum
    refs: dict[str, InquiryRef]  # "inquiry-1@1" -> its reference
    unknown: list[InquiryRef]  # references no published or retired version holds


def published(rig: Rig, content: InquiryContent, inquiry_id: str) -> InquiryRef:
    ref = rig.ref(rig.publish_new(content, inquiry_id))
    rig.clock.advance(60)  # publication order is publication time
    return ref


def build_world() -> World:
    rig = Rig()
    refs: dict[str, InquiryRef] = {}
    refs["inquiry-1@1"] = published(rig, only("c1", "c2"), "inquiry-1")  # evidence, sampling
    refs["inquiry-2@1"] = published(rig, replace(only("c3", "c4"), prerequisites=("inquiry-1",)), "inquiry-2")  # correlation, definition
    refs["inquiry-3@1"] = published(rig, only("c1"), "inquiry-3")  # evidence again, then retired
    rig.workflow.retire("inquiry-3", 1)
    rig.workflow.fork("inquiry-1", 1)
    newer = only("c1", "c2")
    rig.workflow.edit("inquiry-1", 2, replace(newer, concepts=tuple(replace(c, label=f"{c.label} (second edition)") for c in newer.concepts)))
    rig.approve_all("inquiry-1", 2)
    rig.workflow.submit("inquiry-1", 2)
    rig.workflow.publish("inquiry-1", 2)
    refs["inquiry-1@2"] = rig.ref(rig.catalog.get("inquiry-1", 2))
    rig.clock.advance(60)
    rig.draft(only("c2"), "inquiry-4")  # a draft: never read
    rig.draft(only("c3"), "inquiry-5")
    rig.approve_all("inquiry-5", 1)
    rig.workflow.submit("inquiry-5", 1)  # in review: never read
    rig.courses.save(Course("course-1", ("inquiry-1", "inquiry-2")))
    rig.courses.save(Course("course-retired", ("inquiry-3", "inquiry-1")))
    rig.courses.save(Course("course-draft", ("inquiry-4",)))
    rig.courses.save(Course("course-backwards", ("inquiry-2", "inquiry-1")))  # inquiry-2 declares inquiry-1 as a prerequisite it comes before
    rig.courses.save(Course("course-empty"))
    real = rig.reader
    ordered = [refs[key] for key in ("inquiry-1@1", "inquiry-2@1", "inquiry-3@1", "inquiry-1@2")]  # oldest publication first
    inquiries = real.inquiries(ordered)
    materials = [(ref, material) for ref, inquiry in zip(ordered, inquiries, strict=True) for question in inquiry.questions
                 for material in real.retrieve(ref, question.question_id, 99, phase="explain")]
    assessments = real.assessment_questions([ref for ref in ordered if ref != refs["inquiry-3@1"]])
    fake = FakeCurriculum(
        inquiries,
        courses={"course-1": ["inquiry-1", "inquiry-2"], "course-retired": ["inquiry-3", "inquiry-1"], "course-draft": ["inquiry-4"],
                 "course-backwards": ["inquiry-2", "inquiry-1"], "course-empty": []},
        retired=[refs["inquiry-3@1"]], materials=materials, assessments=assessments,
    )
    stranger = InquiryRef("inquiry-9", 1, "sha256:" + "9" * 64)
    drafted = InquiryRef("inquiry-4", 1, "sha256:" + "4" * 64)
    wrong_hash = replace(refs["inquiry-1@1"], content_hash="sha256:" + "0" * 64)
    return World(rig, real, fake, refs, [stranger, drafted, wrong_hash, replace(refs["inquiry-1@1"], version=7)])


@pytest.fixture(scope="module")
def world() -> World:
    return build_world()


def both(world: World, call: Callable[[Any], Any]) -> tuple[Any, Any]:
    """What the reader and the fake answer to one call: the answer, or the refusal as `("refused", message)`."""
    answers = []
    for port in (world.real, world.fake):
        try:
            answers.append(call(port))
        except UnknownInquiry as problem:
            answers.append(("refused", str(problem)))
    return answers[0], answers[1]


def same(world: World, call: Callable[[Any], Any]) -> Any:
    real, fake = both(world, call)
    assert real == fake
    return real


# --- CurriculumPort ----------------------------------------------------------------------------------------------------------------------


COURSES = ("course-1", "course-retired", "course-draft", "course-backwards", "course-empty", "course-nobody")
PROGRESS = [
    ProgressView(),
    ProgressView({"inquiry-1": ["c1"]}),
    ProgressView({"inquiry-1": ["c1", "c2"]}),
    ProgressView({"inquiry-1": ["c1", "c2"], "inquiry-2": ["c3"]}),
    ProgressView({"inquiry-1": ["c1", "c2"], "inquiry-2": ["c3", "c4"]}),
    ProgressView({"inquiry-2": ["c3", "c4"]}),
    ProgressView({"inquiry-3": ["c1"], "inquiry-4": ["c2"]}, ["evidence"]),
]


def test_the_next_inquiry_is_the_same_for_every_course_and_every_progress(world: World) -> None:
    seen = set()
    for course_id in COURSES:
        for progress in PROGRESS:
            answer = same(world, lambda port, c=course_id, p=progress: port.next_inquiry(c, p))
            seen.add(answer.reason if isinstance(answer, NoInquiry) else f"{answer.ref.inquiry_id}@{answer.ref.version}")
    # the comparison is not vacuous: inquiries were offered, at the newest version, and every reason was given
    assert seen == {"inquiry-1@2", "inquiry-2@1", "unknown_course", "course_complete", "unpublished", "blocked"}


@pytest.mark.parametrize("concept", ["evidence", "sampling", "correlation", "definition", "nothing-teaches-this"])
def test_the_inquiry_that_teaches_a_concept_is_the_same(world: World, concept: str) -> None:
    answer = same(world, lambda port: port.inquiries_for([ConceptRef(concept)]))
    assert [inquiry.ref.inquiry_id for inquiry in answer] == ([] if concept == "nothing-teaches-this" else [answer[0].ref.inquiry_id])


def test_several_concepts_give_each_inquiry_once_in_the_order_of_the_concepts(world: World) -> None:
    concepts = [ConceptRef(name) for name in ("correlation", "evidence", "definition", "sampling", "evidence")]
    answer = same(world, lambda port: port.inquiries_for(concepts))
    assert [(inquiry.ref.inquiry_id, inquiry.ref.version) for inquiry in answer] == [("inquiry-2", 1), ("inquiry-1", 2)]
    assert same(world, lambda port: port.inquiries_for([])) == []


def test_a_reference_gives_the_version_it_names_whether_published_or_retired_and_refuses_the_rest_by_id(world: World) -> None:
    for key, ref in world.refs.items():
        answer = same(world, lambda port, r=ref: port.inquiries([r]))
        assert isinstance(answer[0], PublishedInquiry) and answer[0].ref == ref, key
    for ref in world.unknown:
        assert same(world, lambda port, r=ref: port.inquiries([r]))[0] == "refused"
    mixed = [world.refs["inquiry-2@1"], world.refs["inquiry-1@1"], world.refs["inquiry-3@1"]]
    assert [inquiry.ref for inquiry in same(world, lambda port: port.inquiries(mixed))] == mixed  # in the order asked
    assert same(world, lambda port: port.inquiries([*mixed, world.unknown[0]])) == ("refused", "inquiry-9@1")
    assert same(world, lambda port: port.inquiries([])) == []


def test_the_concealed_terms_of_a_claim_are_those_of_the_version_pinned_and_a_missing_claim_is_refused(world: World) -> None:
    for key, ref in world.refs.items():
        for claim in world.real.inquiries([ref])[0].claims:
            assert same(world, lambda port, r=ref, c=claim: port.claim_terms([ClaimRef(r, c.claim_id)])) == list(claim.concealed), key
    both_claims = [ClaimRef(world.refs["inquiry-1@1"], "c1"), ClaimRef(world.refs["inquiry-1@2"], "c1"), ClaimRef(world.refs["inquiry-1@1"], "c2")]
    assert len(same(world, lambda port: port.claim_terms(both_claims))) == 4  # the same forms of two versions are told once
    assert same(world, lambda port: port.claim_terms([ClaimRef(world.refs["inquiry-1@1"], "c9")]))[0] == "refused"
    assert same(world, lambda port: port.claim_terms([ClaimRef(world.unknown[0], "c1")]))[0] == "refused"
    assert same(world, lambda port: port.claim_terms([])) == []


@pytest.mark.parametrize("concepts", [["evidence"], ["sampling"], ["correlation"], ["definition"], ["evidence", "correlation"], [], ["nothing"]])
def test_the_terms_concealed_for_concepts_are_those_of_the_newest_version_of_each_inquiry_that_teaches_them(world: World, concepts: list[str]) -> None:
    answer = same(world, lambda port: port.concealed_terms([ConceptRef(name) for name in concepts]))
    taught = [name for name in concepts if name != "nothing"]
    assert len(answer) == len(set(answer)) and bool(answer) == bool(taught)  # each term once; none for a concept nothing teaches


# --- Retrieval -----------------------------------------------------------------------------------------------------------------------------


def test_retrieval_gives_the_same_materials_in_the_same_order_for_every_question_phase_and_count(world: World) -> None:
    served = 0
    for key, ref in world.refs.items():
        for question in world.real.inquiries([ref])[0].questions:
            for phase in PHASES:
                for k in (0, 1, 2, 3, 99):
                    answer = same(world, lambda port, r=ref, q=question, n=k, ph=phase: port.retrieve(r, q.question_id, n, phase=ph))
                    served += len(answer)
                    assert len(answer) <= k and all(m.question_id == question.question_id for m in answer), key
    assert served > 0


def test_retrieval_before_the_explanation_gives_scaffolds_only_and_after_it_the_scaffolds_then_the_explanation(world: World) -> None:
    ref = world.refs["inquiry-1@1"]
    first = world.real.inquiries([ref])[0].questions[0].question_id
    assert [m.usage for m in same(world, lambda port: port.retrieve(ref, first, 9))] == ["scaffold"]
    assert [m.usage for m in same(world, lambda port: port.retrieve(ref, first, 9, phase="explain"))] == ["scaffold", "explanation"]
    assert [m.usage for m in same(world, lambda port: port.retrieve(ref, first, 1, phase="explain"))] == ["scaffold"]


def test_retrieval_for_a_reference_no_version_holds_or_a_question_it_does_not_have_gives_nothing(world: World) -> None:
    for ref in world.unknown:
        assert same(world, lambda port, r=ref: port.retrieve(r, "q1", 9, phase="explain")) == []
    assert same(world, lambda port: port.retrieve(world.refs["inquiry-1@1"], "x1", 9, phase="explain")) == []  # an assessment question has none
    assert same(world, lambda port: port.retrieve(world.refs["inquiry-1@1"], "q9", 9)) == []


# --- AssessmentPort --------------------------------------------------------------------------------------------------------------------------


def test_the_assessment_questions_are_those_of_the_published_versions_asked_for_and_nothing_for_a_retired_or_unknown_one(world: World) -> None:
    for ref in (*world.refs.values(), *world.unknown):
        answer = same(world, lambda port, r=ref: port.assessment_questions([r]))
        assert (len(answer) > 0) == (ref in world.refs.values() and ref != world.refs["inquiry-3@1"]) and all(q.inquiry == ref for q in answer)
    every = [*world.refs.values(), *world.unknown]
    assert len(same(world, lambda port: port.assessment_questions(every))) > 0
    assert same(world, lambda port: port.assessment_questions([])) == []


# --- ConceptLabels ---------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ids", [["evidence"], ["sampling", "definition"], ["evidence", "correlation", "nothing"], [], ["nothing"]])
def test_the_labels_are_those_of_the_newest_publication_that_names_the_concept_and_an_unknown_id_is_left_out(world: World, ids: list[str]) -> None:
    real, fake = (asyncio.run(port.labels(ids)) for port in (world.real, world.fake))
    assert real == fake and set(real) == {name for name in ids if name != "nothing"}
    if "evidence" in ids:
        assert real["evidence"].endswith("(second edition)")  # the second version of inquiry-1 names it last
