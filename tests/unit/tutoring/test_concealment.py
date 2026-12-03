"""TUT-I6: concealment, the answer is not said before its time (specs/001-tutoring invariants.md; data-model §6; TUT-2026-11-28 b).

The leak guard of `CommitMove` over `forbidden(s, move)`: a word is not said before its question is resolved, except by the move that
resolves it; the word of a graded step is hidden from the `Ask` that opens it; a held-out word is never said."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import Classification, MoveType, allowed, forbidden
from socratic_ai_tutor.tutoring.domain.plan import static_forbidden
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, CALM, HELD, KIND, Lesson, brave_plan, two_words_plan

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I6", "unit")

LEAK = Rejection("leak", "the text says a word that must not be said yet")


def two_words(**options) -> Lesson:
    return Lesson(two_words_plan(**options), step_s=1)


def to_the_second_story(L: Lesson) -> Lesson:
    """Brave introduced (step 0 story, step 1 question answered, step 2 use question): the lesson is at the story of kind."""
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")
    L.hear(C.PARTIAL)
    L.say(M.ACKNOWLEDGE, "That sounds lovely.")
    return L


def to_the_checks(L: Lesson) -> Lesson:
    to_the_second_story(L)
    L.say(M.NARRATE, "A girl helped her friend who had fallen.")
    L.say(M.ASK, "What do we call someone who helps others?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, kind!")
    L.say(M.ASK_OPEN, "Who was kind to you today?")
    L.hear(C.PARTIAL)
    L.say(M.ACKNOWLEDGE, "How lovely.")
    return L


# --- a story that conceals a word ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "The bird was brave.", "The bird was BRAVE!", "She is braver than me.", "The bravest bird.", "It starts with b-r-a-v-e.",
    "B R A V E", "It is 브레이브.", "It is 브레이브한 새.", "The bird, brave, flew."])
def test_a_story_that_says_the_word_in_any_form_is_refused(text: str) -> None:
    L = Lesson(step_s=1)
    assert L.say(M.NARRATE, text) == LEAK and L.state.cursor == 0


@pytest.mark.parametrize("text", [
    "A little bird sat on a tall branch.", "It tried even though it was scared.", "It is 용감한.", "It starts with the sound b.",
    "The bird had bravery in its heart.", "br-ave", "the bird was bra ve"])
def test_a_story_that_does_not_say_the_word_is_accepted(text: str) -> None:
    """A gloss in Korean, an initial-sound cue and a partly spelled word are not leaks by design (invariants.md, TUT-I6 O3)."""
    L = Lesson(step_s=1)
    assert isinstance(L.say(M.NARRATE, text), tuple)


def test_every_new_word_is_hidden_until_its_question_is_resolved() -> None:
    L = two_words()
    assert L.say(M.NARRATE, "A kind bird sat on a branch.") == LEAK  # the second word, before its time
    assert L.say(M.NARRATE, "A bird sat on a branch, brave and kind.") == LEAK  # both words
    assert isinstance(L.say(M.NARRATE, "A little bird sat on a tall branch."), tuple)


def test_an_allow_pattern_makes_a_homograph_pass() -> None:
    L = two_words_plan()
    G = Lesson(L, step_s=1)
    to_the_second_story(G)
    assert isinstance(G.say(M.NARRATE, "She was kind of sad, so a girl came."), tuple)  # "kind of" is not the word
    H = Lesson(L, step_s=1)
    to_the_second_story(H)
    assert H.say(M.NARRATE, "She was kind, so a girl came.") == LEAK
    assert H.say(M.NARRATE, "She was kind of kind.") == LEAK  # one match outside the pattern is enough


def test_a_word_may_be_said_once_its_question_is_resolved() -> None:
    L = to_the_second_story(two_words())
    assert isinstance(L.say(M.NARRATE, "Remember brave? A girl helped her friend."), tuple)
    assert L.say(M.ASK, "Who helps others, like kind?") == LEAK  # the second word is still hidden, and the question of the step


def test_the_hint_and_the_redirect_may_not_say_the_word_of_the_open_question() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.INCORRECT)
    assert L.say(M.HINT, "It is brave, you know.") == LEAK  # refused: the response is still pending, nothing changed
    assert isinstance(L.say(M.HINT, "It starts with br-ave."), tuple)  # a partly spelled word is a cue, not a leak
    L.hear(C.SILENCE, text=None)
    assert L.say(M.REDIRECT, "Is it braver?") == LEAK
    assert isinstance(L.say(M.REDIRECT, "Let us try once more."), tuple)


def test_the_move_that_resolves_a_question_may_say_its_word_and_no_other_may() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.CORRECT)
    assert isinstance(L.say(M.CONFIRM, "Yes, brave! Well done."), tuple)
    R = Lesson(step_s=1).to_question()
    R.hear(C.FRUSTRATED)
    assert isinstance(R.say(M.REVEAL, "It is brave. Can you say it?"), tuple)


def test_the_resolving_move_still_hides_the_other_words() -> None:
    L = two_words(held_out=[HELD])
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    assert L.say(M.CONFIRM, "Yes, brave, and kind!") == LEAK  # the word of the next story
    assert L.say(M.CONFIRM, "Yes, brave, and gentle!") == LEAK  # a held-out word
    assert isinstance(L.say(M.CONFIRM, "Yes, brave!"), tuple)


# --- the ask of a recall ------------------------------------------------------------------------------------------------------


def test_the_ask_of_a_check_may_not_say_the_word_it_asks_for() -> None:
    """TUT-2026-11-28 b: a recall whose question says the answer is no evidence of recall."""
    L = to_the_checks(two_words())
    assert (L.state.cursor, L.state.phase.kind.value, L.state.q) == (6, "Ready", None)
    assert L.say(M.ASK, "What was the word, calm?") == LEAK  # a review word, hidden at its own check
    assert L.say(M.ASK, "What is the word that means calmer?") == LEAK
    assert isinstance(L.say(M.ASK, "What do we call someone who stays quiet and peaceful?"), tuple)


def test_the_ask_of_a_check_of_a_word_met_in_the_lesson_hides_it_as_well() -> None:
    L = to_the_checks(two_words())
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, calm!")
    assert L.state.cursor == 7 and "w-brave" in {x.item_id for x in L.state.introduced}
    assert L.say(M.ASK, "Do you remember brave?") == LEAK  # the word of this check
    assert isinstance(L.say(M.ASK, "What do we call someone who tries when scared?"), tuple)


def test_a_check_hides_its_word_until_the_move_that_resolves_it() -> None:
    L = to_the_checks(two_words())
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.INCORRECT)
    assert L.say(M.HINT, "It sounds like calm.") == LEAK
    assert isinstance(L.say(M.HINT, "It is the opposite of excited."), tuple)
    L.hear(C.CORRECT)
    assert L.say(M.CONFIRM, "Yes, calm! And brave too.")[0].move is M.CONFIRM  # an introduced word may be said


def test_a_review_word_may_be_said_before_its_check_is_asked() -> None:
    """The accepted limitation of research.md: a review word is hidden only from its own check on."""
    L = to_the_second_story(two_words())
    assert isinstance(L.say(M.NARRATE, "A girl who was calm helped her friend."), tuple)


def test_a_word_may_be_said_in_the_recap_after_its_question_is_resolved() -> None:
    L = Lesson(brave_plan(), step_s=1)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")
    L.hear(C.PARTIAL)
    L.say(M.ACKNOWLEDGE, "That sounds lovely.")
    L.say(M.ASK, "What was the word for the bird that tried?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert isinstance(L.say(M.RECAP, "Today we met brave."), tuple)


# --- a word held out ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("move", [M.NARRATE])
def test_a_held_out_word_is_never_said(move: MoveType) -> None:
    L = Lesson(brave_plan(held_out=[HELD]), step_s=1)
    for text in ("The bird was gentle.", "A gentler bird.", "g-e-n-t-l-e"):
        assert L.say(move, text) == LEAK, text


def test_a_held_out_word_is_not_said_by_the_resolving_move_nor_in_a_closing_move() -> None:
    L = Lesson(brave_plan(held_out=[HELD]), step_s=1).to_question()
    L.hear(C.CORRECT)
    assert L.say(M.CONFIRM, "Yes, brave and gentle!") == LEAK
    assert isinstance(L.say(M.CONFIRM, "Yes, brave!"), tuple)
    S = Lesson(brave_plan(held_out=[HELD]), step_s=1).to_question()
    S.hear(C.STOP_REQUEST)
    assert S.say(M.WRAP_UP, "Bye, gentle friend.") == LEAK and isinstance(S.say(M.WRAP_UP, "Bye, friend."), tuple)


def test_the_closing_moves_hide_the_word_of_the_open_question() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    assert L.say(M.WRAP_UP, "Goodbye, brave one!") == LEAK  # a wrap-up does not resolve the question
    U = Lesson(step_s=1).to_question()
    U.hear(C.UNSAFE)
    assert U.say(M.SAFE_RESPONSE, "Talk to a grown-up, brave child.") == LEAK
    assert isinstance(U.say(M.SAFE_RESPONSE, "It is good to tell a grown-up you trust."), tuple)


def test_a_welcome_back_hides_what_is_hidden_at_that_point() -> None:
    L = Lesson(step_s=1).to_question()
    L.resume(5)
    assert L.say(M.RE_ENGAGE, "Welcome back, brave child!") == LEAK
    assert isinstance(L.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries when scared?"), tuple)


# --- forbidden(s, move) -------------------------------------------------------------------------------------------------------


def test_what_is_forbidden_in_each_state_of_a_lesson() -> None:
    L = two_words(held_out=[HELD])
    s = L.state
    assert forbidden(s, M.NARRATE) == (BRAVE.leak, KIND.leak, HELD.leak)  # both new words and the held-out one, in order
    assert forbidden(s, M.RE_ENGAGE) == forbidden(s, M.WRAP_UP) == (BRAVE.leak, KIND.leak, HELD.leak)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    assert forbidden(L.state, M.ASK) == (BRAVE.leak, KIND.leak, HELD.leak)
    L.say(M.ASK, "What do we call someone who tries when scared?")
    assert forbidden(L.state, M.HINT) == (BRAVE.leak, KIND.leak, HELD.leak) == forbidden(L.state, M.REDIRECT)
    assert forbidden(L.state, M.CONFIRM) == forbidden(L.state, M.REVEAL) == (KIND.leak, HELD.leak)
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert forbidden(L.state, M.ASK_OPEN) == (KIND.leak, HELD.leak) == forbidden(L.state, M.ACKNOWLEDGE)


def test_the_word_of_the_question_about_to_be_asked_is_forbidden_when_the_lesson_is_ready_at_its_step() -> None:
    L = to_the_checks(two_words())
    assert forbidden(L.state, M.ASK) == (CALM.leak,)
    assert forbidden(L.state, M.WRAP_UP) == (CALM.leak,)  # a closing move is judged by the same words
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    assert forbidden(L.state, M.HINT) == (CALM.leak,) and forbidden(L.state, M.CONFIRM) == ()


def test_the_word_of_a_question_that_was_just_resolved_is_free_even_though_the_step_is_still_the_cursor() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.FRUSTRATED)
    L.say(M.REVEAL, "It is brave. Can you say it?")
    assert L.state.cursor == 1 and L.state.q is None
    assert forbidden(L.state, M.ACKNOWLEDGE) == () and forbidden(L.state, M.RE_ENGAGE) == ()


def test_the_plan_and_the_state_agree_on_what_is_hidden_at_every_step_of_a_lesson() -> None:
    """`plan.static_forbidden` (what WF5 checks the fallbacks against) is `forbidden` of the state at that step."""
    L = two_words(held_out=[HELD])
    seen = 0
    script = [(M.NARRATE, None), (M.ASK, None), (None, C.INCORRECT), (M.HINT, None), (None, C.CORRECT), (M.CONFIRM, None),
              (M.ASK_OPEN, None), (None, C.PARTIAL), (M.ACKNOWLEDGE, None), (M.NARRATE, None), (M.ASK, None), (None, C.CORRECT),
              (M.CONFIRM, None), (M.ASK_OPEN, None), (None, C.PARTIAL), (M.ACKNOWLEDGE, None), (M.ASK, None), (None, C.CORRECT),
              (M.CONFIRM, None), (M.ASK, None), (None, C.CORRECT), (M.CONFIRM, None), (M.ASK, None), (None, C.CORRECT), (M.CONFIRM, None),
              (M.RECAP, None)]
    texts = {M.NARRATE: "A little bird sat.", M.ASK: "What is it called?", M.HINT: "Think of a bird.", M.CONFIRM: "Yes!",
             M.ASK_OPEN: "Tell me more?", M.ACKNOWLEDGE: "Lovely.", M.RECAP: "That was fun."}
    for move, c in script:
        for candidate in allowed(L.state):
            assert set(forbidden(L.state, candidate)) == set(static_forbidden(L.state.plan, L.state.cursor, candidate)), (L.state.cursor, candidate)
            seen += 1
        out = L.hear(c) if c is not None else L.say(move, texts[move])
        assert isinstance(out, tuple), (move, c, out)
    assert seen >= 14 and o.j6(L.state, L.log)
