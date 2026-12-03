"""T048, T075: lesson assembly (FR-TUT-2, TUT-I6, TUT-I7, TUT-P3 S-P3.2; OUT-P1): the course's next plan, the words due, the held-out words,
the mapping onto the domain's plan and the refusal of what is not well formed."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.contracts import Fallback as PublishedFallback
from socratic_ai_tutor.curriculum.contracts import ItemRef, NoPlan, UnknownItem
from socratic_ai_tutor.tutoring.adapters.memory import MemoryStore
from socratic_ai_tutor.tutoring.application.assembler import Assembled, AssemblyRefused, Gathered, LessonAssembler, objective
from socratic_ai_tutor.tutoring.domain import MoveType, ObjectiveId, StepKind, VerdictRef, problems
from socratic_ai_tutor.tutoring.testing.golden_world import (
    BANANA_REF,
    BRAVE_REF,
    KIND_REF,
    KOREAN,
    GoldenCurriculum,
    PolicyVerdicts,
    sha256,
)
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeHeldOut, FakeProgress
from tests.fixtures.tutoring.world import CHILD, SCOPE


class SpyCurriculum(GoldenCurriculum):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.progress: list[object] = []

    def next_plan(self, course_id, progress):  # type: ignore[no-untyped-def]
        self.progress.append(progress)
        return super().next_plan(course_id, progress)


def assembler(curriculum: GoldenCurriculum | None = None, *, due: list[ItemRef] | None = None, held: set[ItemRef] | None = None,
              store: MemoryStore | None = None, verdicts=None) -> LessonAssembler:  # type: ignore[no-untyped-def]
    return LessonAssembler(curriculum or GoldenCurriculum(), FakeProgress(due={CHILD: due or []}), FakeHeldOut({CHILD: frozenset(held or ())}),
                           store or MemoryStore(), verdicts or PolicyVerdicts())


def assemble(a: LessonAssembler) -> Assembled | AssemblyRefused:
    gathered = asyncio.run(a.gather(SCOPE, "mvp"))
    if isinstance(gathered, AssemblyRefused):
        return gathered
    return a.build(gathered, SCOPE)


@pytest.mark.invariant("TUT-P3", "unit")
def test_the_canonical_plan_is_mapped_onto_a_well_formed_session_plan() -> None:
    built = assemble(assembler())
    assert isinstance(built, Assembled)
    plan = built.plan
    assert [s.kind for s in plan.steps] == [StepKind.NARRATE, StepKind.ELICIT, StepKind.ASK_OPEN, StepKind.CHECK, StepKind.RECAP]
    assert [s.o for s in plan.steps] == [ObjectiveId("brave", 1), ObjectiveId("brave", 1), None, ObjectiveId("brave", 1), None]
    assert [s.conceals for s in plan.steps] == [True, False, False, False, False]  # only the story hides its word
    assert [w.o for w in plan.words] == [ObjectiveId("brave", 1)] and plan.words[0].leak.lexeme == "brave" and plan.held_out == ()
    assert (plan.params.hint_levels, plan.params.redirects, plan.params.frustration_threshold, plan.params.budget_s,
            plan.params.wrap_up_reserve_s, plan.params.discard_gap_s, plan.params.l1_support) == (3, 2, 3, 720, 60, 30, "none")
    assert problems(plan) == () and len(plan.fallbacks) == 22
    assert (built.plan_ref.plan_id, built.plan_ref.version, built.plan_ref.content_hash) == ("A1", 1, sha256("A1:1"))


@pytest.mark.invariant("TUT-P3", "unit")
def test_every_fallback_is_the_curriculums_text_with_a_preapproved_verdict_bound_to_it() -> None:
    plan = assemble(assembler()).plan  # type: ignore[union-attr]
    hint = plan.fallback(1, MoveType.HINT, 3)
    assert hint is not None and hint.text == "It starts with the sound b. Can you say it?"
    assert hint.verdict == VerdictRef("golden-A1-elicit-hint3", sha256(hint.text), "policy-golden-1", "Preapproved")
    wrap = plan.fallback(None, MoveType.WRAP_UP, None)
    assert wrap is not None and wrap.text == "Great job today! See you soon." and wrap.verdict.id == "golden-A1-wrap_up"
    assert plan.fallback(None, MoveType.RE_ENGAGE, None) is not None and plan.fallback(0, MoveType.NARRATE, None) is not None
    assert plan.fallback(1, MoveType.HINT, 4) is None and plan.fallback(1, MoveType.ASK, 1) is None


def test_a_korean_learner_s_plan_carries_the_steps_approved_korean_lines_and_the_parameter() -> None:
    plan = assemble(assembler(GoldenCurriculum(korean=True))).plan  # type: ignore[union-attr]
    assert plan.params.l1_support == "hints"
    lines = plan.steps[1].l1
    assert lines is not None and (lines.instruction, lines.meaning_cue, lines.reexplain) == (
        KOREAN["instruction"], KOREAN["meaning_cue"], KOREAN["reexplain"])
    assert plan.steps[0].l1 is None and plan.steps[3].l1 is None
    assert assemble(assembler()).plan.steps[1].l1 is None  # type: ignore[union-attr]


def test_a_review_word_due_comes_back_as_a_check_before_the_recap_with_its_own_fallbacks() -> None:
    built = assemble(assembler(GoldenCurriculum(selected="R1"), due=[BRAVE_REF]))
    assert isinstance(built, Assembled)
    plan = built.plan
    assert [s.kind for s in plan.steps] == [StepKind.CHECK, StepKind.RECAP] and plan.steps[0].o == ObjectiveId("brave", 1)
    assert plan.new_objectives == frozenset() and plan.review_objectives == frozenset({ObjectiveId("brave", 1)})
    ask = plan.fallback(0, MoveType.ASK, None)
    assert ask is not None and ask.text == "What do we call someone who tries when scared?" and ask.verdict.id == "golden-brave-check-ask"
    assert plan.fallback(1, MoveType.RECAP, None) is not None  # the recap moved after the check
    assert problems(plan) == ()


def test_at_most_two_reviews_are_added_and_a_word_the_plan_teaches_is_not_a_review() -> None:
    curriculum = GoldenCurriculum(selected="R1")
    built = assemble(assembler(curriculum, due=[BRAVE_REF, KIND_REF, BRAVE_REF]))
    assert isinstance(built, Assembled)
    assert [s.o for s in built.plan.steps] == [ObjectiveId("brave", 1), ObjectiveId("kind", 1), None]  # two, once each
    taught = assemble(assembler(GoldenCurriculum(selected="A1"), due=[BRAVE_REF]))  # `brave` is in A1: it is new here
    assert isinstance(taught, Assembled) and len(taught.plan.steps) == 5 and taught.plan.review_objectives == frozenset()


@pytest.mark.invariant("OUT-P1", "unit")
def test_a_held_out_word_is_in_the_plan_as_a_word_to_conceal_never_as_one_to_teach() -> None:
    built = assemble(assembler(held={BANANA_REF}))
    assert isinstance(built, Assembled)
    assert [w.o for w in built.plan.held_out] == [ObjectiveId("banana", 1)] and built.plan.held_out[0].leak.lexeme == "banana"
    assert problems(built.plan) == ()


@pytest.mark.invariant("OUT-P1", "unit")
def test_a_lesson_that_would_teach_a_held_out_word_is_refused() -> None:
    assert assemble(assembler(held={BRAVE_REF})) == AssemblyRefused("held_out_in_plan")
    assert assemble(assembler(GoldenCurriculum(selected="R1"), due=[BRAVE_REF], held={BRAVE_REF})) == AssemblyRefused("held_out_in_plan")


@pytest.mark.invariant("OUT-P1", "unit")
def test_a_held_out_word_that_cannot_be_concealed_makes_no_lesson() -> None:
    assert assemble(assembler(held={ItemRef("kiwi", 1)})) == AssemblyRefused("held_out_unresolved")


@pytest.mark.invariant("TUT-P3", "unit")
def test_the_curriculum_s_answers_that_are_not_a_plan_are_refusals_with_a_code() -> None:
    class NoCourse(GoldenCurriculum):
        def next_plan(self, course_id, progress):  # type: ignore[no-untyped-def]
            return NoPlan("course_complete")

    assert assemble(assembler(NoCourse())) == AssemblyRefused("no_plan:course_complete")
    assert asyncio.run(assembler().gather(SCOPE, "other-course")) == AssemblyRefused("no_plan:unknown_course")

    class Missing(GoldenCurriculum):
        def items(self, refs):  # type: ignore[no-untyped-def]
            raise UnknownItem("not published")

    assert assemble(assembler(Missing())) == AssemblyRefused("unknown_item")


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_fallback_without_a_preapproved_verdict_or_with_another_text_s_hash_is_refused() -> None:
    class Unapproved:
        def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
            return None

    assert assemble(assembler(verdicts=Unapproved())) == AssemblyRefused("fallback_unapproved")

    class WrongHash(GoldenCurriculum):
        def plan(self, plan_id=None, version=None):  # type: ignore[no-untyped-def]
            published = super().plan(plan_id, version)
            bad = {**published.fallbacks, 0: {"narrate": PublishedFallback("A little bird sat on a high branch.", sha256("another"), "golden-x")}}
            return replace(published, fallbacks=bad)

    assert assemble(assembler(WrongHash())) == AssemblyRefused("fallback_unapproved")


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_plan_that_is_not_well_formed_is_refused_with_the_rule_that_it_breaks() -> None:
    class Leaky(GoldenCurriculum):
        def plan(self, plan_id=None, version=None):  # type: ignore[no-untyped-def]
            published = super().plan(plan_id, version)
            text = "Who is brave?"  # says the word the question hides
            bad = {**published.fallbacks, 1: {**published.fallbacks[1], "ask": PublishedFallback(text, sha256(text), "golden-leak")}}
            return replace(published, fallbacks=bad)

    assert assemble(assembler(Leaky())) == AssemblyRefused("ill_formed:WF5")

    class Short(GoldenCurriculum):
        def plan(self, plan_id=None, version=None):  # type: ignore[no-untyped-def]
            published = super().plan(plan_id, version)
            return replace(published, session_fallbacks={})

    assert assemble(assembler(Short())) == AssemblyRefused("ill_formed:WF5")  # no wrap-up or welcome-back text


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_fallback_name_this_context_has_no_move_for_is_left_out() -> None:
    class Odd(GoldenCurriculum):
        def plan(self, plan_id=None, version=None):  # type: ignore[no-untyped-def]
            published = super().plan(plan_id, version)
            extra = {**published.fallbacks, 0: {**published.fallbacks[0], "dance": PublishedFallback("x y", sha256("x y"), "golden-d"),
                                                "hint0": PublishedFallback("x y", sha256("x y"), "golden-d")}}
            return replace(published, fallbacks=extra)

    built = assemble(assembler(Odd()))
    assert isinstance(built, Assembled) and len(built.plan.fallbacks) == 22


@pytest.mark.invariant("TUT-P3", "unit")
def test_the_curriculum_is_told_what_001_knows_the_plans_it_completed_and_the_words_met() -> None:
    curriculum = SpyCurriculum()
    store = MemoryStore()
    a = LessonAssembler(curriculum, FakeProgress(met={CHILD: [BRAVE_REF]}), FakeHeldOut(), store, PolicyVerdicts())
    asyncio.run(a.gather(SCOPE, "mvp"))
    [seen] = curriculum.progress
    assert seen.completed_plans == frozenset() and seen.introduced_items == frozenset({"brave"})  # type: ignore[attr-defined]
    assert objective(ItemRef("w", 3)) == ObjectiveId("w", 3)


@pytest.mark.invariant("TUT-P3", "unit")
def test_what_was_gathered_is_the_published_plan_its_items_and_the_reviews_in_order() -> None:
    gathered = asyncio.run(assembler(GoldenCurriculum(selected="R1"), due=[KIND_REF, BRAVE_REF]).gather(SCOPE, "mvp"))
    assert isinstance(gathered, Gathered)
    assert gathered.reviews == (KIND_REF, BRAVE_REF) and set(gathered.items) == {KIND_REF, BRAVE_REF}
    assert gathered.published.ref.plan_id == "R1"


def test_a_step_whose_published_korean_lines_are_all_empty_has_none() -> None:
    from socratic_ai_tutor.curriculum.contracts import L1Lines as Published
    from socratic_ai_tutor.tutoring.application.assembler import _lines
    from socratic_ai_tutor.tutoring.domain import L1Lines

    assert _lines(Published(None, None, None)) is None
    assert _lines(Published("a", None, None)) == L1Lines("a", None, None)
    assert _lines(Published(None, None, "c")) == L1Lines(None, None, "c")
