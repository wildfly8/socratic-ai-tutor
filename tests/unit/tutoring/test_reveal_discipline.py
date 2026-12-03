"""TUT-I5: hint versus answer (specs/001-tutoring invariants.md; data-model §6 rules 8a to 8d and their order): reveal only when the ladder
is spent or the child is frustrated, never withheld after that, confirm exactly the correct answers."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    Grade,
    LessonSession,
    MoveType,
    OutcomeKind,
    PlanParams,
    Question,
    StepKind,
    allowed,
    policy,
)
from socratic_ai_tutor.tutoring.domain.values import responded
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, Lesson, brave_plan

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I5", "unit")

NOT_ALLOWED = Rejection("move_not_allowed", "that move is not in the envelope")

CLASSES = (C.PARTIAL, C.INCORRECT, C.DONT_KNOW, C.SILENCE, C.OFF_TOPIC, C.FRUSTRATED)


def asked(**params) -> Lesson:
    return Lesson(brave_plan(params=PlanParams(**params)), step_s=1).to_question()


def at_state(lesson: Lesson, *, hint: int, redirects: int, frus: int, c: Classification) -> LessonSession:
    """The open question at a point of the grid and a pending response of class `c` (a state of J: S4.1 and S5.2 are the log's)."""
    q = Question("c2", 1, BRAVE.o, StepKind.ELICIT, hint, redirects, frus)
    return replace(lesson.state, q=q, phase=responded(c),
                   last_response=replace(lesson.state.last_response or _response(c), classification=c))


def _response(c: Classification):
    from socratic_ai_tutor.tutoring.domain import Response
    return Response("c2", "c2", c, Grade.CONFIDENT if c is C.CORRECT else None, RedactedText("a word"))


def test_explicit_frustration_at_level_zero_gets_the_reveal() -> None:
    L = asked()
    L.hear(C.FRUSTRATED, text="This is too hard!")
    assert allowed(L.state) == {M.REVEAL} and policy(L.state).reason == "frustrated"
    out = L.say(M.REVEAL, "It is brave. Can you say it?")
    assert (out[1].outcome, out[1].hint, out[1].frus) == (OutcomeKind.REVEALED, 0, 3)  # recorded: no ladder, the answer's weight


def test_two_i_dont_knows_and_a_silence_reach_the_threshold() -> None:
    L = asked(redirects=0)
    for text in ("Think of a bird.", "It means trying when scared."):
        L.hear(C.DONT_KNOW)
        assert allowed(L.state) == {M.HINT}
        L.say(M.HINT, text)
    L.hear(C.SILENCE, text=None)  # 1 + 1 + 1 = 3
    assert allowed(L.state) == {M.REVEAL}
    out = L.say(M.REVEAL, "It is brave. Can you say it?")
    assert (out[1].hint, out[1].frus) == (2, 3)


def test_a_correct_answer_at_any_level_gets_the_confirmation_and_nothing_else() -> None:
    L = asked()
    for text in ("Think of a bird.", "It means trying when scared.", "It starts with the sound b."):
        L.hear(C.INCORRECT)
        L.say(M.HINT, text)
    L.hear(C.CORRECT, Grade.DOUBTFUL)  # even a doubtful one is confirmed to the child
    assert allowed(L.state) == {M.CONFIRM} and policy(L.state).reason == "correct_answer"
    for wrong in (M.HINT, M.REDIRECT, M.REVEAL, M.ACKNOWLEDGE, M.ASK):
        assert L.say(wrong, "Hmm, let us see.") == NOT_ALLOWED, wrong  # a correct answer is never met by anything else
    out = L.say(M.CONFIRM, "Yes, brave!")
    assert (out[1].outcome, out[1].hint, out[1].grade) == (OutcomeKind.CORRECT, 3, Grade.DOUBTFUL)


def test_a_wrong_answer_is_never_confirmed() -> None:
    for c in (*CLASSES, C.STOP_REQUEST):
        L = asked(frustration_threshold=9)
        L.hear(c, text=None if c is C.SILENCE else "word")
        assert M.CONFIRM not in allowed(L.state), c


def test_a_partial_answer_gets_a_hint_not_a_confirmation() -> None:
    L = asked()
    L.hear(C.PARTIAL, text="용감한")  # the Korean word for brave: the meaning, not the word
    assert allowed(L.state) == {M.HINT} and policy(L.state).move is M.HINT and policy(L.state).reason == "next_hint"


def test_silence_at_level_h_with_redirects_left_may_be_redirected_or_revealed() -> None:
    L = asked(hint_levels=1, frustration_threshold=9)
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird.")
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REDIRECT, M.REVEAL}
    assert (policy(L.state).move, policy(L.state).reason) == (M.REDIRECT, "first_redirect")


def test_an_off_topic_answer_at_level_h_with_redirects_spent_is_revealed() -> None:
    L = asked(hint_levels=1, redirects=0, frustration_threshold=9)
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird.")
    L.hear(C.OFF_TOPIC)
    assert allowed(L.state) == {M.REVEAL} and (policy(L.state).move, policy(L.state).reason) == (M.REVEAL, "ladder_spent")


def test_the_policy_redirects_first_and_then_climbs_the_ladder() -> None:
    L = asked(frustration_threshold=9)
    L.hear(C.SILENCE, text=None)
    assert (policy(L.state).move, policy(L.state).reason) == (M.REDIRECT, "first_redirect")
    L.say(M.REDIRECT, "Let us try once more.")
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REDIRECT, M.HINT} and (policy(L.state).move, policy(L.state).reason) == (M.HINT, "next_hint")


def test_the_frustration_weight_of_the_answer_counts_before_the_reaction() -> None:
    L = asked(frustration_threshold=3)
    L.hear(C.DONT_KNOW)
    L.say(M.HINT, "Think of a bird.")  # frus 1
    L.hear(C.DONT_KNOW)
    L.say(M.HINT, "It means trying when scared.")  # frus 2
    L.hear(C.DONT_KNOW)  # 2 + 1 = 3 reaches the threshold: not another hint
    assert allowed(L.state) == {M.REVEAL}
    assert o.i5_s5_2(replace(L.state, q=replace(L.state.q, frus=2)), L.log)


def test_a_frustrated_answer_below_the_threshold_gets_a_hint() -> None:
    L = asked(frustration_threshold=4)
    L.hear(C.FRUSTRATED)  # 0 + 3 < 4
    assert allowed(L.state) == {M.HINT} and L.say(M.HINT, "Think of a bird.")[0].frus_after == 3
    L.hear(C.DONT_KNOW)  # 3 + 1 = 4
    assert allowed(L.state) == {M.REVEAL}


def test_a_reveal_is_refused_while_the_ladder_has_rungs_and_the_child_is_calm() -> None:
    L = asked()
    L.hear(C.INCORRECT)
    assert L.say(M.REVEAL, "It is brave.") == NOT_ALLOWED  # the answer is not withheld, and not given early
    assert L.state.q is not None and L.state.q.hint == 0


@pytest.mark.parametrize("hint,redirects,frus,c,expected", [
    (0, 0, 0, C.CORRECT, {M.CONFIRM}),
    (3, 2, 2, C.CORRECT, {M.CONFIRM}),
    (0, 0, 0, C.FRUSTRATED, {M.REVEAL}),
    (1, 1, 2, C.DONT_KNOW, {M.REVEAL}),
    (1, 1, 2, C.SILENCE, {M.REVEAL}),
    (1, 1, 2, C.PARTIAL, {M.HINT}),
    (1, 1, 2, C.OFF_TOPIC, {M.REDIRECT, M.HINT}),
    (2, 2, 0, C.OFF_TOPIC, {M.HINT}),
    (2, 1, 0, C.SILENCE, {M.REDIRECT, M.HINT}),
    (3, 0, 0, C.INCORRECT, {M.REVEAL}),
    (3, 0, 0, C.SILENCE, {M.REDIRECT, M.REVEAL}),
    (3, 2, 0, C.SILENCE, {M.REVEAL}),
    (3, 2, 0, C.OFF_TOPIC, {M.REVEAL}),
    (3, 1, 1, C.PARTIAL, {M.REVEAL}),
    (0, 0, 0, C.INCORRECT, {M.HINT}),
    (0, 0, 0, C.DONT_KNOW, {M.HINT}),
])
def test_the_rules_of_the_envelope_at_points_of_the_grid(hint, redirects, frus, c, expected) -> None:
    """Rules 8a to 8d for H = 3, R = 2, F = 3, read off the table of data-model §6."""
    state = at_state(asked(), hint=hint, redirects=redirects, frus=frus, c=c)
    assert allowed(state) == expected == o.allowed_ref(state)


def test_the_policy_names_why_it_chose() -> None:
    L = asked()
    assert policy(replace(L.state, phase=responded(C.CORRECT))).reason == "correct_answer"
    assert policy(L.state) is None  # waiting for the child
