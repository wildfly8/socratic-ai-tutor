"""T123: lesson assembly (FR-TUT-2, TUT-D33, TUT-Q11, TUT-Q17, TUT-I6, TUT-P3; OUT-P1): the course's next published inquiry for the learner's
progress, the questions that are left to teach, the due reviews, the held-out claims read in the start transaction, the audience and the
jurisdiction, the mapping onto the domain's plan with every pre-approved fallback and the refusal of what is not well formed. The inquiries
are the curriculum's synthetic ones (`curriculum.contracts.fakes`), the progress, the held-out set and the verdicts are the fakes of
`tutoring/testing`: no vendor, no real learner."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.contracts import ClaimRef as PublishedClaimRef
from socratic_ai_tutor.curriculum.contracts import ConceptRef, InquiryRef, ProgressView, PublishedInquiry
from socratic_ai_tutor.curriculum.contracts.fakes import FakeCurriculum, fallback, synthetic_inquiry
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.assembler import (
    DEFAULT_PARAMS,
    MAX_REVIEWS,
    Assembled,
    AssemblyRefused,
    Gathered,
    LeftOut,
    LessonAssembler,
    ReviewPlacement,
)
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    ClaimRef,
    MoveType,
    PlanParams,
    SessionPlan,
    StepKind,
    problems,
)
from socratic_ai_tutor.tutoring.domain.values import text_hash
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeFallbackVerdicts, FakeHeldOut, FakeProgress

LEARNER = "learner-synthetic-1"
SCOPE = LearnerScope(LearnerId(LEARNER))
COURSE = "course-1"


def only(inquiry: PublishedInquiry, claim_id: str) -> PublishedInquiry:
    """The inquiry cut down to one of its claims and that claim's teaching question."""
    claim = inquiry.claim(claim_id)
    assert claim is not None
    return replace(inquiry, claims=(claim,), questions=tuple(q for q in inquiry.questions if q.claim_id == claim_id),
                   concepts=tuple(c for c in inquiry.concepts if c.concept_id in claim.concepts))


# the inquiries of these tests: LOGIC1 teaches validity only, LOGIC2 validity, soundness and fallacy, FALLACIES fallacy alone; the concealed
# terms of a validity claim are the same in both of the first two, so a review of validity collides with the inquiry's own claim
LOGIC1 = synthetic_inquiry("logic-1", claims=1)
LOGIC2 = synthetic_inquiry("logic-2", claims=3)
FALLACIES = only(synthetic_inquiry("fallacies-1", claims=3), "c3")
THREE = synthetic_inquiry("logic-3", claims=3)


class Rig:
    """The assembler over fakes, with every fake kept by name."""

    def __init__(self, main: PublishedInquiry = LOGIC1, others: Sequence[PublishedInquiry] = (), *, params: PlanParams = DEFAULT_PARAMS,
                 placement: ReviewPlacement = "after_last_question", max_reviews: int = MAX_REVIEWS, strict: bool = False) -> None:
        self.main = main
        self.clock = ManualClock()
        self.curriculum = FakeCurriculum([main, *others], courses={COURSE: [main.ref.inquiry_id]})
        self.progress = FakeProgress(self.clock)
        self.held = FakeHeldOut()
        self.verdicts = FakeFallbackVerdicts(strict=strict)
        self.assembler = LessonAssembler(self.curriculum, self.progress, self.held, self.verdicts, params=params,
                                         review_placement=placement, max_reviews=max_reviews)

    def gather(self, course: str = COURSE) -> Gathered | AssemblyRefused:
        return asyncio.run(self.assembler.gather(SCOPE, course))

    def build(self, gathered: Gathered, audience: Audience = Audience.ADULT, jurisdiction: str | None = "US",
              tx: object = None) -> Assembled | AssemblyRefused:
        return self.assembler.build(gathered, SCOPE, tx, audience=audience, jurisdiction=jurisdiction)  # type: ignore[arg-type]

    def assemble(self, audience: Audience = Audience.ADULT, jurisdiction: str | None = "US") -> Assembled | AssemblyRefused:
        gathered = self.gather()
        assert isinstance(gathered, Gathered), gathered
        return self.build(gathered, audience, jurisdiction)

    def due(self, *concepts: tuple[str, str]) -> None:
        for concept, inquiry in concepts:
            self.progress.met(LEARNER, concept, inquiry_id=inquiry)

    def planned(self) -> SessionPlan:
        built = self.assemble()
        assert isinstance(built, Assembled), built
        return built.plan


def shape(plan: SessionPlan) -> list[str]:
    """The steps as `Frame`, `Summarise`, `inquiry/claim` for a question and `inquiry/claim*` for a review."""
    return [{StepKind.FRAME: "Frame", StepKind.SUMMARISE: "Summarise"}.get(s.kind) or f"{s.inquiry.inquiry_id}/{s.claim}{'*' if s.review else ''}"
            for s in plan.steps]


# --- the next inquiry and the questions left to teach ------------------------------------------------------------------------------


def test_the_plan_is_a_frame_the_inquirys_questions_in_order_and_a_summary():
    rig = Rig(THREE)
    plan = rig.planned()
    assert shape(plan) == ["Frame", "logic-3/c1", "logic-3/c2", "logic-3/c3", "Summarise"]
    assert [(s.question, s.claim) for s in plan.steps if s.kind is StepKind.GUIDE] == [("q1", "c1"), ("q2", "c2"), ("q3", "c3")]
    assert all(not s.review for s in plan.steps)
    assert problems(plan) == ()


def test_gather_reads_progress_once_and_gives_the_curriculum_the_ids_of_the_published_language_and_nothing_more():
    seen: list[ProgressView] = []

    class Spy(FakeCurriculum):
        def next_inquiry(self, course_id, progress):  # type: ignore[no-untyped-def]
            seen.append(progress)
            return super().next_inquiry(course_id, progress)

    rig = Rig(THREE)
    rig.curriculum = Spy([THREE], courses={COURSE: ["logic-3"]})
    rig.assembler = LessonAssembler(rig.curriculum, rig.progress, rig.held, rig.verdicts)
    rig.progress.met(LEARNER, "validity", inquiry_id="logic-3", due_in_s=3600)
    rig.progress.resolve(LEARNER, "logic-3", "c1")
    assert isinstance(rig.gather(), Gathered)
    (view,) = seen
    assert dict(view.resolved_claims) == {"logic-3": frozenset({"c1"})} and view.met_concepts == frozenset({"validity"})
    assert [(query, limit) for query, _, limit in rig.progress.asked] == [("progress_view", None), ("due_reviews", MAX_REVIEWS)]
    assert {learner for _, learner, _ in rig.progress.asked} == {LEARNER}


def test_an_inquiry_an_earlier_session_left_unfinished_continues_at_its_first_unresolved_question_with_a_fresh_frame():  # TUT-Q17
    rig = Rig(THREE)
    rig.progress.resolve(LEARNER, "logic-3", "c1")
    plan = rig.planned()
    assert shape(plan) == ["Frame", "logic-3/c2", "logic-3/c3", "Summarise"]
    assert [c.ref.claim_id for c in plan.claims] == ["c2", "c3"]  # a resolved claim is no longer concealed: the tutor may name its terms
    assert plan.fallback(0, MoveType.FRAME) is not None  # the fresh Frame


def test_a_resolved_claim_after_an_unresolved_one_is_not_asked_again_either():
    rig = Rig(THREE)
    rig.progress.resolve(LEARNER, "logic-3", "c2")
    assert shape(rig.planned()) == ["Frame", "logic-3/c1", "logic-3/c3", "Summarise"]


def test_the_claims_resolved_of_another_inquiry_change_nothing():
    rig = Rig(THREE)
    rig.progress.resolve(LEARNER, "logic-9", "c1", "c2", "c3")
    assert shape(rig.planned()) == ["Frame", "logic-3/c1", "logic-3/c2", "logic-3/c3", "Summarise"]


def test_an_inquiry_with_nothing_left_to_teach_is_no_lesson():
    class Always(FakeCurriculum):
        def next_inquiry(self, course_id, progress):  # type: ignore[no-untyped-def]
            return LOGIC1

    rig = Rig()
    rig.assembler = LessonAssembler(Always([LOGIC1]), rig.progress, rig.held, rig.verdicts)
    rig.progress.resolve(LEARNER, "logic-1", "c1")
    assert rig.gather() == AssemblyRefused("nothing_to_teach")


@pytest.mark.parametrize(("why", "main", "course", "setup"), [
    ("unknown_course", LOGIC1, "course-9", lambda rig: None),
    ("course_complete", LOGIC1, COURSE, lambda rig: rig.progress.resolve(LEARNER, "logic-1", "c1")),
])
def test_a_course_that_has_no_next_inquiry_is_refused_with_the_curriculums_reason(why, main, course, setup):
    rig = Rig(main)
    setup(rig)
    assert rig.gather(course) == AssemblyRefused(f"no_inquiry:{why}")


def test_an_inquiry_that_is_not_yet_published_or_is_blocked_by_a_prerequisite_is_refused_with_the_reason():
    blocked = synthetic_inquiry("logic-2", prerequisites=["logic-1"])
    rig = Rig(LOGIC1)
    rig.curriculum = FakeCurriculum([LOGIC1, blocked], courses={COURSE: ["logic-2", "logic-1"]})
    rig.assembler = LessonAssembler(rig.curriculum, rig.progress, rig.held, rig.verdicts)
    assert rig.gather() == AssemblyRefused("no_inquiry:blocked")
    rig.curriculum = FakeCurriculum([LOGIC1], courses={COURSE: ["logic-2", "logic-1"]})
    rig.assembler = LessonAssembler(rig.curriculum, rig.progress, rig.held, rig.verdicts)
    assert rig.gather() == AssemblyRefused("no_inquiry:unpublished")


def test_gather_reads_no_held_out_set_and_commits_to_no_audience_that_is_for_the_start_transaction():
    rig = Rig()
    assert isinstance(rig.gather(), Gathered)
    assert rig.held.reads == []


# --- the review questions ---------------------------------------------------------------------------------------------------------


def test_a_due_concept_is_reviewed_by_the_question_of_the_newest_inquiry_whose_claim_bears_on_it_placed_after_the_last_question():
    rig = Rig(LOGIC1, [LOGIC2])
    rig.due(("soundness", "logic-2"))
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == ()
    assert shape(built.plan) == ["Frame", "logic-1/c1", "logic-2/c2*", "Summarise"]
    review = built.plan.steps[2]
    assert (review.kind, review.question, review.claim, review.review) == (StepKind.GUIDE, "q2", "c2", True)
    assert review.inquiry.version == 1
    assert built.plan.claim(ClaimRef("logic-2", 1, "c2")).concepts == ("soundness",)
    assert problems(built.plan) == ()


def test_the_reviews_come_in_the_order_they_are_due_and_there_are_at_most_two():
    rig = Rig(LOGIC1, [LOGIC2, FALLACIES])
    rig.progress.met(LEARNER, "soundness", inquiry_id="logic-2", due_in_s=-100)
    rig.progress.met(LEARNER, "fallacy", inquiry_id="fallacies-1", due_in_s=-5000)  # more overdue: first
    rig.progress.met(LEARNER, "validity", inquiry_id="logic-1", due_in_s=-50)  # the third: not asked for
    built = rig.assemble()
    assert isinstance(built, Assembled)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "fallacies-1/c3*", "logic-2/c2*", "Summarise"]
    assert built.left_out == ()


def test_a_concept_that_is_not_due_yet_is_not_reviewed():
    rig = Rig(LOGIC1, [LOGIC2])
    rig.progress.met(LEARNER, "soundness", inquiry_id="logic-2", due_in_s=3600)
    assert shape(rig.planned()) == ["Frame", "logic-1/c1", "Summarise"]


def test_the_number_of_reviews_asked_of_progress_is_the_limit_the_assembler_was_given():
    rig = Rig(LOGIC1, [LOGIC2, FALLACIES], max_reviews=1)
    rig.progress.met(LEARNER, "soundness", inquiry_id="logic-2", due_in_s=-100)
    rig.progress.met(LEARNER, "fallacy", inquiry_id="fallacies-1", due_in_s=-5000)
    assert shape(rig.planned()) == ["Frame", "logic-1/c1", "fallacies-1/c3*", "Summarise"]
    assert ("due_reviews", LEARNER, 1) in rig.progress.asked
    assert MAX_REVIEWS == 2


def test_a_review_may_be_placed_after_the_frame_instead_and_is_then_checked_for_collisions_where_it_sits():
    rig = Rig(LOGIC1, [FALLACIES], placement="after_frame")
    rig.due(("fallacy", "fallacies-1"))
    assert shape(rig.planned()) == ["Frame", "fallacies-1/c3*", "logic-1/c1", "Summarise"]
    # soundness's question states "valid", a term of the inquiry's own claim, which is still concealed when the review comes first (WF5)
    rig = Rig(LOGIC1, [LOGIC2], placement="after_frame")
    rig.due(("soundness", "logic-2"))
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("soundness", "ill_formed:WF5"),)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "Summarise"]


def test_the_sources_are_the_inquiries_of_the_plan_once_each_the_inquirys_own_first_with_the_hash_as_plain_hexadecimal():
    rig = Rig(LOGIC1, [LOGIC2, FALLACIES])
    rig.progress.met(LEARNER, "soundness", inquiry_id="logic-2", due_in_s=-100)
    rig.progress.met(LEARNER, "fallacy", inquiry_id="fallacies-1", due_in_s=-5000)
    plan = rig.planned()
    assert [(s.inquiry_id, s.version) for s in plan.sources] == [("logic-1", 1), ("fallacies-1", 1), ("logic-2", 1)]
    assert [s.content_hash for s in plan.sources] == [i.ref.content_hash.removeprefix("sha256:") for i in (LOGIC1, FALLACIES, LOGIC2)]
    assert all(len(s.content_hash) == 64 and s.content_hash == s.content_hash.lower() for s in plan.sources)


def test_a_due_concept_that_no_inquiry_teaches_is_left_out_and_reported():
    rig = Rig()
    rig.due(("astronomy", "elsewhere"))
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("astronomy", "no_question"),)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "Summarise"]


def test_the_question_of_the_inquirys_own_unfinished_claim_is_not_a_review_of_it():
    rig = Rig(THREE)
    rig.due(("validity", "logic-3"))  # logic-3's own question q1 bears on it and is in the plan already
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("validity", "in_plan"),)
    assert shape(built.plan) == ["Frame", "logic-3/c1", "logic-3/c2", "logic-3/c3", "Summarise"]


def test_two_due_concepts_of_one_question_make_one_review_and_the_second_is_reported_as_already_in_the_plan():
    claim = replace(LOGIC2.claims[1], concepts=("soundness", "fallacy"))
    shared = replace(LOGIC2, claims=(claim,), questions=LOGIC2.questions[1:2])
    rig = Rig(LOGIC1, [shared])
    rig.due(("fallacy", "logic-2"), ("soundness", "logic-2"))
    built = rig.assemble()
    assert isinstance(built, Assembled) and shape(built.plan) == ["Frame", "logic-1/c1", "logic-2/c2*", "Summarise"]
    assert built.left_out == (LeftOut("soundness", "in_plan"),)


def test_the_question_of_a_claim_resolved_before_is_a_review_in_the_same_inquiry_when_nothing_collides():
    two = replace(THREE, claims=(THREE.claims[0], THREE.claims[2]), questions=(THREE.questions[0], THREE.questions[2]))  # validity, fallacy
    rig = Rig(two)
    rig.progress.resolve(LEARNER, "logic-3", "c1")
    rig.due(("validity", "logic-3"))
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == ()
    assert shape(built.plan) == ["Frame", "logic-3/c3", "logic-3/c1*", "Summarise"]  # c1 is concealed again until its review question
    assert [s.review for s in built.plan.steps if s.kind is StepKind.GUIDE] == [False, True]
    assert [src.inquiry_id for src in built.plan.sources] == ["logic-3"]  # the one inquiry, once


def test_the_principal_concept_of_a_claim_chooses_the_question_before_the_other_claims_that_bear_on_it():
    first = replace(LOGIC2.claims[0], concepts=("validity", "soundness"))
    second = LOGIC2.claims[1]  # principal: soundness
    inquiry = replace(LOGIC2, claims=(first, second, LOGIC2.claims[2]))
    rig = Rig(only(synthetic_inquiry("logic-4", claims=3), "c3"), [inquiry])
    rig.due(("soundness", "logic-2"))
    plan = rig.planned()
    assert [(s.claim, s.review) for s in plan.steps if s.review] == [("c2", True)]
    # no principal claim: the first that bears on it
    inquiry = replace(LOGIC2, claims=(first, replace(second, concepts=("validity",)), LOGIC2.claims[2]))
    rig = Rig(only(synthetic_inquiry("logic-4", claims=3), "c3"), [inquiry])
    rig.due(("soundness", "logic-2"))
    assert [(s.claim, s.review) for s in rig.planned().steps if s.review] == [("c1", True)]


def test_a_review_whose_terms_share_a_form_with_the_inquirys_own_is_left_out_and_reported_and_the_lesson_goes_on():
    rig = Rig(LOGIC1, [LOGIC2])
    rig.due(("validity", "logic-2"))  # logic-2's validity claim has the very concealed terms of logic-1's
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("validity", "ill_formed:WF3"),)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "Summarise"]
    assert problems(built.plan) == ()


def test_a_review_that_states_a_term_the_inquiry_still_conceals_is_left_out_and_reported():  # WF5
    rig = Rig(THREE)
    rig.progress.resolve(LEARNER, "logic-3", "c1")
    rig.due(("validity", "logic-3"))  # the question of c1 is a review now, but c2's texts say "valid" while c1 is concealed again
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("validity", "ill_formed:WF5"),)
    assert shape(built.plan) == ["Frame", "logic-3/c2", "logic-3/c3", "Summarise"]


def test_of_two_reviews_that_collide_with_each_other_the_more_overdue_stays():
    twin = replace(FALLACIES, ref=InquiryRef("fallacies-2", 1, FALLACIES.ref.content_hash))
    rig = Rig(LOGIC1, [FALLACIES, twin])
    rig.progress.met(LEARNER, "fallacy", inquiry_id="fallacies-1", due_in_s=-100)
    rig.progress.met(LEARNER, "fallacy-twin", inquiry_id="fallacies-2", due_in_s=-50)
    twin_claims = tuple(replace(c, concepts=("fallacy-twin",)) for c in twin.claims)
    rig.curriculum = FakeCurriculum([LOGIC1, FALLACIES, replace(twin, claims=twin_claims)], courses={COURSE: ["logic-1"]})
    rig.assembler = LessonAssembler(rig.curriculum, rig.progress, rig.held, rig.verdicts)
    built = rig.assemble()
    assert isinstance(built, Assembled)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "fallacies-1/c3*", "Summarise"]
    assert built.left_out == (LeftOut("fallacy-twin", "ill_formed:WF3"),)


def test_a_review_with_a_fallback_nobody_approved_is_left_out_and_the_inquirys_own_unapproved_one_refuses_the_start():
    rig = Rig(LOGIC1, [FALLACIES])
    rig.due(("fallacy", "fallacies-1"))
    rig.verdicts.withdraw(FALLACIES.questions[0].redirect.verdict_ref)
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("fallacy", "fallback_unapproved"),)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "Summarise"]
    rig.verdicts.withdraw(LOGIC1.fallbacks.frame.verdict_ref)
    assert rig.assemble() == AssemblyRefused("fallback_unapproved")


def test_a_review_uses_the_generic_follow_up_of_its_own_inquiry_and_its_own_questions_texts():
    review = replace(FALLACIES, fallbacks=replace(FALLACIES.fallbacks, probe=fallback("Tell me more about that one, please?")))
    rig = Rig(LOGIC1, [review])
    rig.due(("fallacy", "fallacies-1"))
    plan = rig.planned()
    index = next(j for j, s in enumerate(plan.steps) if s.review)
    assert plan.fallback(index, MoveType.PROBE).text == "Tell me more about that one, please?"  # type: ignore[union-attr]
    assert plan.fallback(1, MoveType.PROBE).text == LOGIC1.fallbacks.probe.text  # type: ignore[union-attr]
    assert plan.fallback(index, MoveType.ASK).text == review.questions[0].text.text  # type: ignore[union-attr]
    assert plan.fallback(None, MoveType.WRAP_UP).text == LOGIC1.fallbacks.wrap_up.text  # type: ignore[union-attr]


# --- the mapping onto the plan -------------------------------------------------------------------------------------------------------


def test_every_claim_of_a_guide_step_carries_its_rubric_its_concealed_terms_and_its_known_errors_as_published():
    plan = Rig(LOGIC2).planned()
    assert [c.ref for c in plan.claims] == [ClaimRef("logic-2", 1, f"c{n}") for n in (1, 2, 3)]
    for claim, published in zip(plan.claims, LOGIC2.claims, strict=True):
        assert claim.concepts == published.concepts and claim.terms == published.concealed
        assert [(e.id, e.accepts) for e in claim.rubric] == [(e.element_id, e.accepts) for e in published.rubric]
        assert [(m.id, m.trigger) for m in claim.misconceptions] == [(m.misconception_id, m.trigger) for m in published.misconceptions]


def test_every_move_a_step_can_produce_has_its_published_text_with_a_preapproved_verdict_bound_to_it():
    plan = Rig(LOGIC1).planned()
    q, f = LOGIC1.questions[0], LOGIC1.fallbacks
    m = LOGIC1.claims[0].misconceptions[0]
    expected = {
        (0, MoveType.FRAME, None): f.frame, (2, MoveType.SUMMARISE, None): f.summarise, (1, MoveType.ASK, None): q.text,
        (1, MoveType.SCAFFOLD, 1): q.ladder.l1, (1, MoveType.SCAFFOLD, 2): q.ladder.l2, (1, MoveType.SCAFFOLD, 3): q.ladder.l3,
        (1, MoveType.SCAFFOLD, 4): q.ladder.l4, (1, MoveType.EXPLAIN, None): q.explanation, (1, MoveType.ACKNOWLEDGE, None): q.acknowledge,
        (1, MoveType.PROBE, None): f.probe, (1, MoveType.PROBE, m.misconception_id): m.probe,
        (1, MoveType.CHALLENGE, m.misconception_id): m.challenge, (1, MoveType.REDIRECT, None): q.redirect,
        (None, MoveType.WRAP_UP, None): f.wrap_up, (None, MoveType.RE_ENGAGE, None): f.re_engage,
    }
    assert {fb.key: fb.text for fb in plan.fallbacks} == {key: value.text for key, value in expected.items()}
    for fb in plan.fallbacks:
        assert (fb.verdict.kind, fb.verdict.text_hash) == ("Preapproved", text_hash(fb.text))
        assert fb.verdict.id == expected[fb.key].verdict_ref and fb.verdict.policy_version == FakeFallbackVerdicts().policy_version


def test_a_plan_with_no_redirects_or_follow_ups_carries_no_texts_for_them():
    plan = Rig(LOGIC1, params=PlanParams(redirects=0, follow_ups=0)).planned()
    moves = {fb.move for fb in plan.fallbacks}
    assert not moves & {MoveType.REDIRECT, MoveType.PROBE, MoveType.CHALLENGE}
    assert MoveType.SCAFFOLD in moves and MoveType.ASK in moves
    assert plan.params == PlanParams(redirects=0, follow_ups=0)


def test_the_parameters_are_the_defaults_of_tut_d6_unless_the_assembler_was_given_others():
    assert Rig().planned().params == PlanParams(2, 2, 3, 1800, 60, 30) == DEFAULT_PARAMS
    other = PlanParams(redirects=1, follow_ups=3, frustration_threshold=2, budget_s=900, wrap_up_reserve_s=30, discard_gap_s=10)
    rig = Rig(params=other)
    gathered = rig.gather()
    assert isinstance(gathered, Gathered) and gathered.budget_s == 900
    assert rig.planned().params == other


def test_the_audience_and_the_jurisdiction_are_frozen_into_the_plan():
    rig = Rig(replace(LOGIC1, for_minors=True))
    for audience in (Audience.ADULT, Audience.MINOR):
        built = rig.assemble(audience, "US-CA")
        assert isinstance(built, Assembled) and (built.plan.audience, built.plan.jurisdiction) == (audience, "US-CA")
    built = rig.assemble(Audience.ADULT, None)
    assert isinstance(built, Assembled) and built.plan.jurisdiction is None


def test_a_verdict_is_read_once_for_each_text_in_a_build_and_again_in_the_next_one():
    rig = Rig(LOGIC1, [LOGIC2, FALLACIES])
    rig.due(("soundness", "logic-2"), ("fallacy", "fallacies-1"))
    assert isinstance(rig.assemble(), Assembled)
    first = list(rig.verdicts.asked)
    assert len(first) == len(set(first)) and len(first) > 30  # the inquiry's own, then each review's, no text twice
    assert isinstance(rig.assemble(), Assembled)
    assert len(rig.verdicts.asked) == 2 * len(first)  # nothing is kept from one start to the next: a policy can be revoked in between


# --- the minors, the held-out claims ------------------------------------------------------------------------------------------------


def test_an_inquiry_that_is_not_published_for_minors_is_never_planned_for_a_minor():
    rig = Rig(LOGIC1)
    gathered = rig.gather()
    assert isinstance(gathered, Gathered)
    assert rig.build(gathered, Audience.MINOR) == AssemblyRefused("not_for_minors")
    assert isinstance(rig.build(gathered, Audience.ADULT), Assembled)
    rig = Rig(replace(LOGIC1, for_minors=True))
    assert isinstance(rig.assemble(Audience.MINOR), Assembled)


def test_a_review_of_an_inquiry_that_is_not_published_for_minors_is_left_out_for_a_minor():
    rig = Rig(replace(LOGIC1, for_minors=True), [FALLACIES])  # FALLACIES is for adults only
    rig.due(("fallacy", "fallacies-1"))
    built = rig.assemble(Audience.MINOR)
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("fallacy", "not_for_minors"),)
    adult = rig.assemble(Audience.ADULT)
    assert isinstance(adult, Assembled) and adult.left_out == () and shape(adult.plan)[2] == "fallacies-1/c3*"


def claim_ref(inquiry: PublishedInquiry, claim_id: str) -> PublishedClaimRef:
    return PublishedClaimRef(inquiry.ref, claim_id)


def test_the_held_out_set_is_read_in_the_transaction_it_is_given_for_the_learner_of_the_scope_every_time():
    rig = Rig()
    gathered = rig.gather()
    assert isinstance(gathered, Gathered)
    tx = object()
    rig.build(gathered, tx=tx)
    rig.build(gathered, tx=tx)
    assert rig.held.reads == [(LEARNER, tx), (LEARNER, tx)]  # nothing cached: OUT-P1 S1


def test_the_held_out_claims_of_an_enrolled_learner_are_frozen_into_the_plan_with_their_concealed_terms():
    rig = Rig(LOGIC1, [LOGIC2])
    rig.held.enroll(LEARNER, [claim_ref(LOGIC2, "c3"), claim_ref(LOGIC2, "c2")])
    plan = rig.planned()  # an inquiry that holds a held-out claim is no part of the plan, but its terms are never stated
    assert [h.ref for h in plan.held_out] == [ClaimRef("logic-2", 1, "c2"), ClaimRef("logic-2", 1, "c3")]
    assert [h.terms for h in plan.held_out] == [LOGIC2.claims[1].concealed, LOGIC2.claims[2].concealed]
    assert problems(plan) == ()
    assert Rig().planned().held_out == ()


def test_an_inquiry_that_holds_a_held_out_claim_is_refused_whatever_the_version_and_whichever_claim():
    rig = Rig(LOGIC1)
    rig.held.enroll(LEARNER, [PublishedClaimRef(InquiryRef("logic-1", 7, LOGIC1.ref.content_hash), "c1")])
    assert rig.assemble() == AssemblyRefused("held_out_in_plan")
    rig = Rig(THREE)
    rig.held.enroll(LEARNER, [claim_ref(THREE, "c3")])  # the held-out claim is not the first
    assert rig.assemble() == AssemblyRefused("held_out_in_plan")
    rig = Rig(THREE)
    rig.held.enroll("another-learner", [claim_ref(THREE, "c3")])  # another learner's set is not this learner's
    assert isinstance(rig.assemble(), Assembled)


def test_a_review_of_an_inquiry_that_holds_a_held_out_claim_is_left_out_and_reported():
    rig = Rig(LOGIC1, [FALLACIES])
    rig.due(("fallacy", "fallacies-1"))
    rig.held.enroll(LEARNER, [claim_ref(FALLACIES, "c3")])
    built = rig.assemble()
    assert isinstance(built, Assembled) and built.left_out == (LeftOut("fallacy", "held_out"),)
    assert shape(built.plan) == ["Frame", "logic-1/c1", "Summarise"]
    assert [h.ref.claim_id for h in built.plan.held_out] == ["c3"]


def test_a_held_out_claim_that_no_published_version_holds_makes_no_lesson():
    rig = Rig()
    rig.held.enroll(LEARNER, [PublishedClaimRef(InquiryRef("unknown", 1, LOGIC1.ref.content_hash), "c1")])
    assert rig.assemble() == AssemblyRefused("held_out_unresolved")


def test_an_inquiry_claim_that_shares_a_form_with_a_held_out_claim_of_another_inquiry_refuses_the_start():  # WF3
    rig = Rig(LOGIC1, [LOGIC2])
    rig.held.enroll(LEARNER, [claim_ref(LOGIC2, "c1")])  # the same concealed terms as logic-1's validity claim
    assert rig.assemble() == AssemblyRefused("ill_formed:WF3")


# --- what the domain cannot hold, and what it refuses -------------------------------------------------------------------------------


@pytest.mark.parametrize(("make", "code"), [
    (lambda i: replace(i, ref=replace(i.ref, content_hash="sha256:not-hexadecimal")), "plan_invalid"),
    (lambda i: replace(i, ref=replace(i.ref, inquiry_id="a b")), "plan_invalid"),
    (lambda i: replace(i, claims=(replace(i.claims[0], rubric=(replace(i.claims[0].rubric[0], accepts=()),)),)), "plan_invalid"),
    (lambda i: replace(i, questions=(replace(i.questions[0], claim_id="c-unknown"),)), "plan_invalid"),
    (lambda i: replace(i, claims=(replace(i.claims[0], rubric=()),)), "ill_formed:WF1"),
    (lambda i: replace(i, fallbacks=replace(i.fallbacks, frame=fallback("Today we study validity, the very idea of an argument."))),
     "ill_formed:WF5"),
])
def test_an_inquiry_the_domain_cannot_hold_or_refuses_is_a_refusal_with_a_code_never_an_exception(make, code):
    rig = Rig(make(LOGIC1))
    gathered = rig.gather()
    assert isinstance(gathered, Gathered)
    assert rig.build(gathered) == AssemblyRefused(code)


def test_a_jurisdiction_the_domain_cannot_hold_and_parameters_that_break_wf4_refuse_the_start():
    rig = Rig()
    gathered = rig.gather()
    assert isinstance(gathered, Gathered)
    assert rig.build(gathered, jurisdiction="not a code") == AssemblyRefused("plan_invalid")
    bad = Rig(params=PlanParams(budget_s=60, wrap_up_reserve_s=60))
    assert bad.assemble() == AssemblyRefused("ill_formed:WF4")


def test_two_claims_of_the_inquiry_that_share_a_form_refuse_the_start():  # WF3
    clash = replace(THREE, claims=(THREE.claims[0], replace(THREE.claims[1], concealed=THREE.claims[0].concealed), THREE.claims[2]))
    assert Rig(clash).assemble() == AssemblyRefused("ill_formed:WF3")


def test_the_plan_is_never_returned_unless_it_is_well_formed():
    for rig in (Rig(THREE), Rig(LOGIC1, [LOGIC2, FALLACIES])):
        rig.due(("soundness", "logic-2"), ("fallacy", "fallacies-1"))
        built = rig.assemble()
        assert isinstance(built, Assembled) and problems(built.plan) == ()


def test_a_review_that_was_left_out_is_reported_with_a_code_and_a_concept_id_and_nothing_else():
    rig = Rig(LOGIC1, [LOGIC2])
    rig.due(("validity", "logic-2"))
    built = rig.assemble()
    assert isinstance(built, Assembled)
    (left,) = built.left_out
    assert set(vars(left)) == {"concept_id", "reason"} and left.concept_id == "validity"
    refused = AssemblyRefused("held_out_in_plan")
    assert set(vars(refused)) == {"reason"}


def test_a_concept_that_progress_names_twice_is_one_review():
    class Twice(FakeProgress):
        async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ConceptRef]:
            return [ConceptRef("soundness"), ConceptRef("soundness")]

    rig = Rig(LOGIC1, [LOGIC2])
    rig.progress = Twice(rig.clock)
    rig.assembler = LessonAssembler(rig.curriculum, rig.progress, rig.held, rig.verdicts)
    gathered = rig.gather()
    assert isinstance(gathered, Gathered) and [r.concept_id for r in gathered.reviews] == ["soundness"] and gathered.left_out == ()
