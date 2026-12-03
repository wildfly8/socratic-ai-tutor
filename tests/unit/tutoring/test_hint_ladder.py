"""TUT-I4: the hint ladder (specs/001-tutoring invariants.md; data-model §6 rules 8c and 8d, §7): levels 1, 2, ..., H in order, bounded
reactions, the question always ends."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import Classification, MoveType, OutcomeKind, PlanParams, Question, StepKind, allowed
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, KIND, Lesson, brave_plan, two_words_plan

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I4", "unit")

NOT_ALLOWED = Rejection("move_not_allowed", "that move is not in the envelope")
HINT_TEXTS = ("Think of a bird flying for the first time.", "It means trying even when you are scared.", "It starts with the sound b.")


def with_params(**params) -> Lesson:
    return Lesson(brave_plan(params=PlanParams(**params)), step_s=1).to_question()  # Ask c2 on the Elicit of step 1


def test_three_wrong_answers_give_hints_one_two_three_then_the_reveal() -> None:
    L = Lesson(step_s=1).to_question()
    levels = []
    for number, text in enumerate(HINT_TEXTS, start=1):
        L.hear(C.INCORRECT)
        assert allowed(L.state) == {M.HINT}
        out = L.say(M.HINT, text)
        levels.append((out[0].hint_after, out[0].frus_after, L.state.q.hint, L.state.q.redirects))
        assert out[0].pid == f"c{3 + 2 * number - 1}" and out[0].qid == "c2"
    assert levels == [(1, 0, 1, 0), (2, 0, 2, 0), (3, 0, 3, 0)]
    L.hear(C.INCORRECT)
    assert allowed(L.state) == {M.REVEAL} and L.say(M.HINT, "A fourth hint?") == NOT_ALLOWED  # the ladder is spent
    out = L.say(M.REVEAL, "It is brave! Can you say it?")
    assert (out[1].outcome, out[1].hint, out[1].frus) == (OutcomeKind.REVEALED, 3, 0) and L.state.q is None
    assert o.j4(L.state, L.log) and o.i4_p(L.state, L.log)


def test_a_hint_records_the_level_it_reaches_and_the_frustration_it_carries() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.DONT_KNOW)  # weight 1
    first = L.say(M.HINT, HINT_TEXTS[0])[0]
    assert (first.hint_after, first.redirects_after, first.frus_after) == (1, None, 1) and L.state.q.frus == 1
    L.hear(C.PARTIAL)  # weight 0
    second = L.say(M.HINT, HINT_TEXTS[1])[0]
    assert (second.hint_after, second.frus_after) == (2, 1) and L.state.q == Question("c2", 1, BRAVE.o, StepKind.ELICIT, 2, 0, 1)


def test_a_redirect_is_a_reaction_that_adds_no_level() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REDIRECT, M.HINT}
    out = L.say(M.REDIRECT, "Let us try once more.")
    assert (out[0].redirects_after, out[0].hint_after, out[0].frus_after, out[0].pid, out[0].qid) == (1, None, 1, "c4", "c2")
    assert L.state.q.redirects == 1 and L.state.q.hint == 0 and L.state.q.frus == 1


def test_redirects_stop_at_r_and_the_ladder_goes_on() -> None:
    L = with_params(redirects=2, frustration_threshold=9)
    for expected in (1, 2):
        L.hear(C.SILENCE, text=None)
        assert M.REDIRECT in allowed(L.state)
        assert L.say(M.REDIRECT, "Let us try once more.")[0].redirects_after == expected
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.HINT} and L.say(M.REDIRECT, "Once more?") == NOT_ALLOWED
    assert L.say(M.HINT, HINT_TEXTS[0])[0].hint_after == 1


def test_no_redirect_at_all_when_r_is_zero() -> None:
    L = with_params(redirects=0)
    L.hear(C.OFF_TOPIC)
    assert allowed(L.state) == {M.HINT}


def test_a_redirect_is_for_silence_and_an_off_topic_answer_only() -> None:
    for c in (C.INCORRECT, C.PARTIAL, C.DONT_KNOW, C.FRUSTRATED):
        L = with_params(frustration_threshold=9)
        L.hear(c)
        assert M.REDIRECT not in allowed(L.state), c
    for c in (C.SILENCE, C.OFF_TOPIC):
        L = with_params(frustration_threshold=9)
        L.hear(c)
        assert allowed(L.state) == {M.REDIRECT, M.HINT}, c


def test_the_ladder_has_h_rungs() -> None:
    L = with_params(hint_levels=1, redirects=0)
    L.hear(C.INCORRECT)
    assert L.say(M.HINT, HINT_TEXTS[0])[0].hint_after == 1
    L.hear(C.INCORRECT)
    assert allowed(L.state) == {M.REVEAL}
    five = with_params(hint_levels=5, redirects=0, frustration_threshold=99)
    for level in range(1, 6):
        five.hear(C.PARTIAL)
        assert five.say(M.HINT, "Try again.")[0].hint_after == level
    five.hear(C.PARTIAL)
    assert allowed(five.state) == {M.REVEAL}


def test_with_the_ladder_spent_a_silence_may_still_be_redirected() -> None:
    L = with_params(hint_levels=1, redirects=1, frustration_threshold=9)
    L.hear(C.INCORRECT)
    L.say(M.HINT, HINT_TEXTS[0])
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REDIRECT, M.REVEAL}  # 8c: the rung beyond the ladder is the reveal
    L.say(M.REDIRECT, "Let us try once more.")
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REVEAL}  # the redirects are spent too


def test_a_question_gets_at_most_h_plus_r_reactions() -> None:
    L = with_params(hint_levels=2, redirects=1, frustration_threshold=99)
    reactions = 0
    for c, move in ((C.SILENCE, M.REDIRECT), (C.PARTIAL, M.HINT), (C.PARTIAL, M.HINT)):
        L.hear(c, text=None if c is C.SILENCE else "word")
        assert isinstance(L.say(move, "Try again."), tuple)
        reactions += 1
    L.hear(C.PARTIAL)
    assert reactions == 3 == L.state.plan.params.hint_levels + L.state.plan.params.redirects and allowed(L.state) == {M.REVEAL}
    assert o.i4_p(L.state, L.log) and o.i4_s4_1(L.state, L.log)


def test_a_new_question_restarts_at_level_zero() -> None:
    L = Lesson(two_words_plan(), step_s=1)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")  # c2
    L.hear(C.INCORRECT)
    L.say(M.HINT, HINT_TEXTS[0])
    L.hear(C.SILENCE, text=None)
    L.say(M.REDIRECT, "Let us try once more.")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert L.state.q is None and L.state.resolutions[0].hint == 1
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")
    L.hear(C.PARTIAL)
    L.say(M.ACKNOWLEDGE, "That sounds lovely.")
    L.say(M.NARRATE, "A girl helped her friend who fell.")
    L.say(M.ASK, "What do we call someone who helps others?")
    assert L.state.q == Question(L.state.q.qid, 4, KIND.o, StepKind.ELICIT, 0, 0, 0) and L.state.q.qid != "c2"


def test_a_question_that_is_confirmed_ends_at_the_level_it_reached() -> None:
    L = Lesson(step_s=1).to_question()
    for text in HINT_TEXTS[:2]:
        L.hear(C.INCORRECT)
        L.say(M.HINT, text)
    L.hear(C.CORRECT)
    out = L.say(M.CONFIRM, "Yes, brave!")
    assert (out[1].outcome, out[1].hint, out[1].frus) == (OutcomeKind.CORRECT, 2, 0) and L.state.q is None
    assert o.i4_s4_1(L.state, L.log) and o.i4_a(L.state)


def test_a_hint_is_refused_when_no_question_is_open_and_when_the_envelope_has_none() -> None:
    L = Lesson(step_s=1)
    assert L.say(M.HINT, HINT_TEXTS[0]) == NOT_ALLOWED
    L.to_question()
    assert L.say(M.HINT, HINT_TEXTS[0]) == NOT_ALLOWED  # waiting for the child's answer: the envelope is empty
    assert allowed(L.state) == frozenset()


def test_a_hint_after_a_frustrated_answer_climbs_one_level_not_more() -> None:
    L = with_params(frustration_threshold=4)  # 0 + 3 < 4: a hint, not a reveal
    L.hear(C.FRUSTRATED)
    out = L.say(M.HINT, HINT_TEXTS[0])
    assert (out[0].hint_after, out[0].frus_after, L.state.q.hint, L.state.q.frus) == (1, 3, 1, 3)
