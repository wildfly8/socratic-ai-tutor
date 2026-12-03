"""The frozen session plan and WF1 to WF5 (data-model §2; TUT-I6 S6.3, TUT-I7 WF2, TUT-P3 WF5)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.tutoring.domain import (
    Fallback,
    L1Lines,
    MoveType,
    ObjectiveId,
    PlanParams,
    PlanRef,
    SessionPlan,
    Step,
    StepKind,
    VerdictRef,
    Word,
    problems,
)
from socratic_ai_tutor.tutoring.domain.plan import describe, hidden_objectives, required_fallbacks, static_forbidden
from tests.property.tutoring.factories import (
    ASK_OPEN,
    BRAVE,
    CALM,
    HELD,
    KIND,
    NEUTRAL,
    RECAP,
    brave_plan,
    check,
    elicit,
    narrate,
    neutral_fallbacks,
    oid,
    plan_of,
    two_words_plan,
    verdict,
)

M = MoveType


def codes(plan: SessionPlan) -> list[str]:
    return [str(p) for p in problems(plan)]


def fallback_of(plan: SessionPlan, step: int | None, move: MoveType, level: int | None = None) -> Fallback:
    found = plan.fallback(step, move, level)
    assert found is not None
    return found


def without(plan: SessionPlan, *keys: tuple) -> SessionPlan:
    return replace(plan, fallbacks=tuple(f for f in plan.fallbacks if f.key not in keys))


def with_text(plan: SessionPlan, step: int | None, move: MoveType, text: str, level: int | None = None, kind: str = "Preapproved",
              judged: str | None = None) -> SessionPlan:
    changed = Fallback(step, move, level, text, verdict(text if judged is None else judged, kind, verdict_id="fb-x"))
    return replace(plan, fallbacks=tuple(changed if f.key == changed.key else f for f in plan.fallbacks))


# --- structure ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("args,message", [
    ((StepKind.ELICIT,), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.CHECK,), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.RECAP, BRAVE.o), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.ASK_OPEN, BRAVE.o), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.NARRATE, BRAVE.o, False), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.NARRATE, None, True), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.ELICIT, "w-brave"), "a graded step and a concealing story have an objective, no other step does"),
    ((StepKind.ELICIT, BRAVE.o, True), "only a story can conceal a word"),
    ((StepKind.CHECK, BRAVE.o, "yes"), "only a story can conceal a word"),
    (("Narrate",), "a step has a kind"),
    ((StepKind.NARRATE, None, False, "lines"), "a step's first-language lines are L1Lines")])
def test_a_step_refuses_what_no_plan_can_use(args: tuple, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        Step(*args)


def test_the_steps_that_exist() -> None:
    assert Step(StepKind.NARRATE).o is None and Step(StepKind.NARRATE, BRAVE.o, True).conceals
    assert Step(StepKind.ELICIT, BRAVE.o).o == BRAVE.o and Step(StepKind.CHECK, CALM.o, l1=L1Lines("a", "b", "c")).l1.meaning_cue == "b"


@pytest.mark.parametrize("fields", [(" ",), ("", None, None), (None, 3, None)])
def test_a_first_language_line_is_a_non_empty_text(fields: tuple) -> None:
    with pytest.raises(ValueError, match="^a first-language line is a non-empty text$"):
        L1Lines(*fields)


def test_a_word_is_an_objective_and_its_leak_spec() -> None:
    with pytest.raises(ValueError, match="^a word is an objective and its leak spec$"):
        Word("w-brave", LeakSpec("brave"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a word is an objective and its leak spec$"):
        Word(oid("w-brave"), "brave")  # type: ignore[arg-type]


@pytest.mark.parametrize("field,value", [("hint_levels", True), ("redirects", 1.5), ("frustration_threshold", "3"), ("budget_s", None),
                                         ("wrap_up_reserve_s", 6.0), ("discard_gap_s", False), ("l1_support", "all")])
def test_plan_parameters_are_whole_numbers_and_l1_support_is_none_or_hints(field: str, value: object) -> None:
    with pytest.raises(ValueError, match="^plan parameters are whole numbers, and l1_support is none or hints$"):
        PlanParams(**{field: value})  # type: ignore[arg-type]


def test_the_default_parameters_are_those_of_tut_d6() -> None:
    p = PlanParams()
    assert (p.hint_levels, p.redirects, p.frustration_threshold, p.budget_s, p.wrap_up_reserve_s, p.discard_gap_s, p.l1_support) == (
        3, 2, 3, 720, 60, 30, "none")
    assert PlanParams(l1_support="hints").l1_support == "hints"


@pytest.mark.parametrize("fields,message", [
    (("", 1, "a" * 64), "a plan id is a short identifier"),
    (("p", 0, "a" * 64), "a plan version is a positive integer"),
    (("p", True, "a" * 64), "a plan version is a positive integer"),
    (("p", 1, "A" * 64), "a content hash is 64 lower-case hexadecimal digits"),
    (("p", 1, "a" * 63), "a content hash is 64 lower-case hexadecimal digits"),
    (("p", 1, None), "a content hash is 64 lower-case hexadecimal digits")])
def test_a_plan_reference_refuses_a_bad_field(fields: tuple, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        PlanRef(*fields)


@pytest.mark.parametrize("fields,message", [
    ((-1, M.NARRATE, None, "x", verdict("x", "Preapproved")), "a fallback's step is an index of the plan"),
    ((1.5, M.NARRATE, None, "x", verdict("x", "Preapproved")), "a fallback's step is an index of the plan"),
    ((None, M.NARRATE, None, "x", verdict("x", "Preapproved")), "a fallback without a step is for the closing and resume moves"),
    ((0, "Narrate", None, "x", verdict("x", "Preapproved")), "a fallback without a step is for the closing and resume moves"),
    ((0, M.HINT, None, "x", verdict("x", "Preapproved")), "a hint fallback has a level from 1, no other fallback has one"),
    ((0, M.HINT, 0, "x", verdict("x", "Preapproved")), "a hint fallback has a level from 1, no other fallback has one"),
    ((0, M.ASK, 1, "x", verdict("x", "Preapproved")), "a hint fallback has a level from 1, no other fallback has one"),
    ((0, M.ASK, None, " ", verdict("x", "Preapproved")), "a fallback is a text and its verdict"),
    ((0, M.ASK, None, "x", "verdict"), "a fallback is a text and its verdict")])
def test_a_fallback_refuses_what_it_cannot_be(fields: tuple, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        Fallback(*fields)


def test_a_fallback_knows_where_it_is() -> None:
    v = verdict("x", "Preapproved")
    assert Fallback(3, M.HINT, 2, "x", v).where == "step 3 Hint 2" and Fallback(3, M.HINT, 2, "x", v).key == (3, M.HINT, 2)
    assert Fallback(0, M.ASK, None, "x", v).where == "step 0 Ask"
    assert Fallback(None, M.WRAP_UP, None, "x", v).where == "session WrapUp"
    assert describe(None, M.RE_ENGAGE, None) == "session ReEngage" and describe(2, M.REVEAL, None) == "step 2 Reveal"
    assert "not shown" not in repr(Fallback(0, M.ASK, None, "a text that is not shown", v))


def test_a_plan_refuses_what_no_code_could_run_on() -> None:
    steps = (narrate(BRAVE), elicit(BRAVE))
    with pytest.raises(ValueError, match="^a plan has steps and parameters$"):
        SessionPlan(("step",), (BRAVE,))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a plan has steps and parameters$"):
        SessionPlan(steps, (BRAVE,), params="params")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the words of a plan are Words$"):
        SessionPlan(steps, (BRAVE, "brave"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the words of a plan are Words$"):
        SessionPlan(steps, (BRAVE,), held_out=("gentle",))  # type: ignore[arg-type]
    for words in ((), (BRAVE, BRAVE), (BRAVE, KIND)):
        with pytest.raises(ValueError, match="^the words of a plan are exactly the objectives of its steps, each once$"):
            SessionPlan(steps, words)
    late = Fallback(2, M.ASK, None, NEUTRAL, verdict(NEUTRAL, "Preapproved"))
    with pytest.raises(ValueError, match="^a fallback is for a step of the plan$"):
        SessionPlan(steps, (BRAVE,), fallbacks=(late,))
    with pytest.raises(ValueError, match="^a fallback is for a step of the plan$"):
        SessionPlan(steps, (BRAVE,), fallbacks=("text",))  # type: ignore[arg-type]
    twice = Fallback(1, M.ASK, None, NEUTRAL, verdict(NEUTRAL, "Preapproved"))
    with pytest.raises(ValueError, match="^a plan has one fallback for each move of a step$"):
        SessionPlan(steps, (BRAVE,), fallbacks=(twice, twice))


def test_a_plan_made_of_lists_is_made_of_tuples() -> None:
    plan = SessionPlan([narrate(BRAVE), elicit(BRAVE)], [BRAVE], [HELD], PlanParams(), [])  # type: ignore[arg-type]
    assert isinstance(plan.steps, tuple) and isinstance(plan.words, tuple) and isinstance(plan.held_out, tuple)
    assert isinstance(plan.fallbacks, tuple)


# --- what a plan says ---------------------------------------------------------------------------------------------------------


def test_the_new_and_the_review_objectives_come_from_the_steps() -> None:
    plan = two_words_plan()
    assert plan.new_objectives == {BRAVE.o, KIND.o} and plan.review_objectives == {CALM.o}
    assert brave_plan().review_objectives == frozenset()
    assert plan.leak(KIND.o) == KIND.leak
    with pytest.raises(KeyError):
        plan.leak(oid("w-other"))


def test_the_elicit_step_of_an_objective() -> None:
    plan = two_words_plan()
    assert plan.elicit_index(BRAVE.o) == 1 and plan.elicit_index(KIND.o) == 4
    assert plan.elicit_index(CALM.o) is None and plan.elicit_index(oid("w-other")) is None
    assert two_words_plan().elicit_index(BRAVE.o) == 1


def test_a_fallback_is_found_by_step_move_and_level() -> None:
    plan = brave_plan()
    assert fallback_of(plan, 1, M.HINT, 3).where == "step 1 Hint 3" and plan.fallback(1, M.HINT, 4) is None
    assert plan.fallback(1, M.HINT) is None and plan.fallback(0, M.ASK) is None
    assert fallback_of(plan, None, M.WRAP_UP).text == NEUTRAL


def test_what_a_text_may_not_say_along_the_plan() -> None:
    plan = two_words_plan()  # 0 story(brave) 1 elicit(brave) 2 ask-open 3 story(kind) 4 elicit(kind) 5 ask-open 6 check(calm)
    #                          7 check(brave) 8 check(kind) 9 recap
    both, kind = {BRAVE.o, KIND.o}, {KIND.o}
    assert hidden_objectives(plan, 0, M.NARRATE) == both
    assert hidden_objectives(plan, 1, M.ASK) == both and hidden_objectives(plan, 1, M.HINT) == both
    assert hidden_objectives(plan, 1, M.REDIRECT) == both
    assert hidden_objectives(plan, 1, M.CONFIRM) == kind and hidden_objectives(plan, 1, M.REVEAL) == kind
    assert hidden_objectives(plan, 1, M.ACKNOWLEDGE) == kind
    assert hidden_objectives(plan, 2, M.ASK_OPEN) == kind and hidden_objectives(plan, 2, M.ACKNOWLEDGE) == kind
    assert hidden_objectives(plan, 3, M.NARRATE) == kind
    assert hidden_objectives(plan, 4, M.ASK) == kind and hidden_objectives(plan, 4, M.CONFIRM) == frozenset()
    assert hidden_objectives(plan, 5, M.ASK_OPEN) == frozenset()
    # a check hides its own word until the move that resolves it, even when it is a word already introduced
    assert hidden_objectives(plan, 6, M.ASK) == {CALM.o} and hidden_objectives(plan, 6, M.HINT) == {CALM.o}
    assert hidden_objectives(plan, 6, M.CONFIRM) == frozenset() and hidden_objectives(plan, 6, M.ACKNOWLEDGE) == frozenset()
    assert hidden_objectives(plan, 7, M.ASK) == {BRAVE.o} and hidden_objectives(plan, 7, M.REVEAL) == frozenset()
    assert hidden_objectives(plan, 9, M.RECAP) == frozenset()


def test_two_elicits_in_a_row_hide_the_second_word_until_its_own_question() -> None:
    plan = plan_of([elicit(BRAVE), elicit(KIND), check(BRAVE), check(KIND)], [BRAVE, KIND])
    both = {BRAVE.o, KIND.o}
    assert hidden_objectives(plan, 0, M.ASK) == both and hidden_objectives(plan, 0, M.HINT) == both
    assert hidden_objectives(plan, 0, M.CONFIRM) == {KIND.o} and hidden_objectives(plan, 0, M.REVEAL) == {KIND.o}
    assert hidden_objectives(plan, 1, M.ASK) == {KIND.o} and hidden_objectives(plan, 1, M.CONFIRM) == frozenset()
    assert hidden_objectives(plan, 2, M.ASK) == {BRAVE.o} and hidden_objectives(plan, 3, M.ASK) == {KIND.o}
    assert hidden_objectives(plan, 3, M.CONFIRM) == frozenset()


def test_a_move_of_no_step_may_name_no_word_of_the_plan() -> None:
    plan = two_words_plan()
    everything = {BRAVE.o, KIND.o, CALM.o}
    assert hidden_objectives(plan, None, M.WRAP_UP) == everything and hidden_objectives(plan, None, M.RE_ENGAGE) == everything


def test_the_forbidden_specs_are_the_hidden_words_in_order_and_every_held_out_word() -> None:
    plan = two_words_plan(held_out=[HELD])
    assert static_forbidden(plan, 4, M.ASK) == (KIND.leak, HELD.leak)
    assert static_forbidden(plan, 0, M.NARRATE) == (BRAVE.leak, KIND.leak, HELD.leak)
    assert static_forbidden(plan, 9, M.RECAP) == (HELD.leak,)
    assert static_forbidden(two_words_plan(), 9, M.RECAP) == ()
    assert static_forbidden(plan, None, M.WRAP_UP) == (BRAVE.leak, CALM.leak, KIND.leak, HELD.leak)


# --- WF1 to WF5 ---------------------------------------------------------------------------------------------------------------


def test_a_well_formed_plan_has_no_problem() -> None:
    assert problems(brave_plan()) == () and problems(two_words_plan(held_out=[HELD])) == ()
    assert problems(plan_of([check(CALM)], [CALM])) == ()  # a lesson of one review check is a plan


def test_wf1_an_objective_has_one_elicit() -> None:
    plan = plan_of([elicit(BRAVE), elicit(BRAVE), elicit(KIND)], [BRAVE, KIND])
    assert codes(plan) == ["WF1 w-brave@1"]
    assert codes(plan_of([elicit(BRAVE), elicit(KIND)], [BRAVE, KIND])) == []


def test_wf2_a_check_of_a_new_word_comes_after_its_elicit() -> None:
    assert codes(plan_of([check(BRAVE), elicit(BRAVE)], [BRAVE])) == ["WF2 step 0"]
    assert codes(plan_of([elicit(BRAVE), check(BRAVE)], [BRAVE])) == []
    assert codes(plan_of([check(CALM), elicit(BRAVE), check(BRAVE)], [CALM, BRAVE])) == []  # a review word has no elicit


def test_wf2_a_concealing_story_comes_before_the_elicit_of_its_word() -> None:
    assert codes(plan_of([elicit(BRAVE), narrate(BRAVE)], [BRAVE])) == ["WF2 step 1"]
    assert codes(plan_of([narrate(BRAVE), elicit(BRAVE)], [BRAVE])) == []
    assert codes(plan_of([narrate(CALM), check(CALM)], [CALM])) == ["WF2 step 0"]  # a story that hides a word nobody elicits
    assert codes(plan_of([narrate(BRAVE), elicit(KIND)], [BRAVE, KIND])) == ["WF2 step 0"]


def test_wf3_two_objectives_may_not_share_a_lexeme() -> None:
    twin = Word(oid("w-brave", 2), LeakSpec("Brave"))  # the same word, whatever its case, in another version
    plan = plan_of([elicit(BRAVE), elicit(twin)], [BRAVE, twin])
    assert codes(plan) == ["WF3 w-brave@1", "WF3 w-brave@2"]
    assert codes(plan_of([elicit(BRAVE), elicit(KIND)], [BRAVE, KIND])) == []


def test_wf3_a_held_out_word_is_no_word_of_the_plan() -> None:
    twin = Word(oid("w-held"), LeakSpec("  BRAVE!"))  # read the way leak detection reads it
    assert codes(plan_of([narrate(BRAVE), elicit(BRAVE)], [BRAVE], held_out=[twin])) == ["WF3 w-brave@1"]
    assert codes(plan_of([narrate(BRAVE), elicit(BRAVE)], [BRAVE], held_out=[HELD])) == []
    assert codes(plan_of([narrate(BRAVE), elicit(BRAVE)], [BRAVE], held_out=[HELD, HELD])) == []  # held out twice is no conflict


@pytest.mark.parametrize("name,steps,params", [
    ("steps", [], PlanParams()),
    ("hint_levels", [elicit(BRAVE)], PlanParams(hint_levels=0)),
    ("redirects", [elicit(BRAVE)], PlanParams(redirects=-1)),
    ("frustration_threshold", [elicit(BRAVE)], PlanParams(frustration_threshold=0)),
    ("budget", [elicit(BRAVE)], PlanParams(budget_s=60, wrap_up_reserve_s=60)),
    ("budget", [elicit(BRAVE)], PlanParams(budget_s=100, wrap_up_reserve_s=-1)),
    ("discard_gap", [elicit(BRAVE)], PlanParams(discard_gap_s=-1))])
def test_wf4_the_parameters_have_sense(name: str, steps: list, params: PlanParams) -> None:
    words = [BRAVE] if steps else []
    found = [str(p) for p in problems(SessionPlan(tuple(steps), tuple(words), (), params, ()) if not steps else plan_of(steps, words, params=params))]
    assert f"WF4 {name}" in found


def test_wf4_accepts_the_edges() -> None:
    edge = PlanParams(hint_levels=1, redirects=0, frustration_threshold=1, budget_s=1, wrap_up_reserve_s=0, discard_gap_s=0)
    assert problems(plan_of([elicit(BRAVE)], [BRAVE], params=edge)) == ()


def test_the_fallbacks_a_plan_must_carry() -> None:
    plan = brave_plan(params=PlanParams(hint_levels=2, redirects=0))
    needed = required_fallbacks(plan)
    assert needed == [(0, M.NARRATE, None),
                      (1, M.ASK, None), (1, M.HINT, 1), (1, M.HINT, 2), (1, M.REVEAL, None), (1, M.CONFIRM, None), (1, M.ACKNOWLEDGE, None),
                      (2, M.ASK_OPEN, None), (2, M.ACKNOWLEDGE, None),
                      (3, M.ASK, None), (3, M.HINT, 1), (3, M.HINT, 2), (3, M.REVEAL, None), (3, M.CONFIRM, None), (3, M.ACKNOWLEDGE, None),
                      (4, M.RECAP, None), (None, M.WRAP_UP, None), (None, M.RE_ENGAGE, None)]
    assert (1, M.REDIRECT, None) in required_fallbacks(brave_plan()) and len(required_fallbacks(brave_plan())) == 22


def test_wf5_every_fallback_must_be_there() -> None:
    plan = brave_plan()
    assert codes(without(plan, (1, M.HINT, 2))) == ["WF5 missing step 1 Hint 2"]
    assert codes(without(plan, (None, M.WRAP_UP, None))) == ["WF5 missing session WrapUp"]
    assert codes(without(plan, (4, M.RECAP, None), (2, M.ACKNOWLEDGE, None))) == ["WF5 missing step 2 Acknowledge",
                                                                                   "WF5 missing step 4 Recap"]
    assert len(codes(replace(plan, fallbacks=()))) == 22
    assert codes(plan_of([narrate(BRAVE), elicit(BRAVE)], [BRAVE], params=PlanParams(redirects=0))) == []


def test_wf5_a_single_redirect_still_needs_its_fallback() -> None:
    plan = brave_plan(params=PlanParams(redirects=1))
    assert (1, M.REDIRECT, None) in required_fallbacks(plan) and (3, M.REDIRECT, None) in required_fallbacks(plan)
    assert codes(without(plan, (1, M.REDIRECT, None))) == ["WF5 missing step 1 Redirect"]
    assert codes(without(plan, (3, M.REDIRECT, None))) == ["WF5 missing step 3 Redirect"]


def test_wf5_a_fallback_must_carry_a_preapproved_verdict_for_its_text() -> None:
    plan = brave_plan()
    assert codes(with_text(plan, 0, M.NARRATE, NEUTRAL, kind="Allow")) == ["WF5 step 0 Narrate is not pre-approved"]
    assert codes(with_text(plan, 0, M.NARRATE, NEUTRAL, judged=NEUTRAL + "!")) == ["WF5 step 0 Narrate has another text's verdict"]
    assert codes(with_text(plan, 0, M.NARRATE, "Another line.")) == []


def test_wf5_a_fallback_may_not_say_a_word_hidden_at_its_step() -> None:
    plan = brave_plan(held_out=[HELD])
    assert codes(with_text(plan, 0, M.NARRATE, "The bird was brave.")) == ["WF5 step 0 Narrate leaks a word"]
    assert codes(with_text(plan, 1, M.HINT, "It starts with b-r-a-v-e", level=1)) == ["WF5 step 1 Hint 1 leaks a word"]
    assert codes(with_text(plan, 1, M.ASK, "Is it 브레이브?")) == ["WF5 step 1 Ask leaks a word"]
    assert codes(with_text(plan, 2, M.ASK_OPEN, "Use the word you learned.")) == []
    assert codes(with_text(plan, 4, M.RECAP, "We learned brave today.")) == []  # said after its question: not hidden at the recap
    assert codes(with_text(plan, 4, M.RECAP, "Be gentle.")) == ["WF5 step 4 Recap leaks a word"]  # a held-out word, never
    assert codes(with_text(plan, None, M.WRAP_UP, "Bye, brave one.")) == ["WF5 session WrapUp leaks a word"]
    assert codes(with_text(plan, None, M.RE_ENGAGE, "Welcome back, gentle child.")) == ["WF5 session ReEngage leaks a word"]


def test_wf5_a_resolving_move_may_say_the_word_and_a_check_may_not_ask_with_it() -> None:
    plan = brave_plan()
    for move in (M.CONFIRM, M.REVEAL, M.ACKNOWLEDGE):
        assert codes(with_text(plan, 1, move, "Yes, brave!")) == [], move
    for move in (M.ASK, M.REDIRECT):
        assert codes(with_text(plan, 3, move, "Is it brave?")) == [f"WF5 step 3 {move.value} leaks a word"], move
    assert codes(with_text(plan, 3, M.CONFIRM, "Yes, brave!")) == []
    assert codes(with_text(plan, 3, M.HINT, "Say brave", level=2)) == ["WF5 step 3 Hint 2 leaks a word"]


def test_a_plan_with_a_review_word_hides_it_only_at_its_own_check() -> None:
    plan = two_words_plan()
    assert codes(with_text(plan, 6, M.ASK, "Is it calm?")) == ["WF5 step 6 Ask leaks a word"]
    assert codes(with_text(plan, 5, M.ASK_OPEN, "Think of calm.")) == []  # accepted limitation of research.md: not hidden before its check
    assert codes(with_text(plan, 6, M.CONFIRM, "Calm, yes.")) == []


def test_the_verdict_of_a_fallback_is_a_verdict_ref() -> None:
    fb = neutral_fallbacks((narrate(BRAVE), elicit(BRAVE)), PlanParams(), (BRAVE,))[0]
    assert isinstance(fb.verdict, VerdictRef) and fb.verdict.kind == "Preapproved" and fb.text == NEUTRAL
    assert ObjectiveId("w-brave", 1) == BRAVE.o and RECAP.kind is StepKind.RECAP and ASK_OPEN.kind is StepKind.ASK_OPEN
