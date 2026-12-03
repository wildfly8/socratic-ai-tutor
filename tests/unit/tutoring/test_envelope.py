"""The envelope and the policy (data-model §6; FR-TUT-3): each rule of the table, in order, and the reason the policy gives."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.tutoring.domain import (
    Classification,
    LessonSession,
    MoveType,
    PauseReason,
    PlanParams,
    Status,
    StepKind,
    allowed,
    policy,
)
from socratic_ai_tutor.tutoring.domain.envelope import choose, envelope, pending_objective
from socratic_ai_tutor.tutoring.domain.values import AWAIT_GRADED, AWAIT_OPEN, READY, responded
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, Lesson, brave_plan, two_words_plan

C, M = Classification, MoveType


def ready(**options) -> LessonSession:
    return Lesson(brave_plan(**options), step_s=1).state


def test_a_lesson_that_is_not_active_allows_nothing() -> None:
    s = ready()
    for status in (Status.PAUSED, Status.COMPLETED, Status.ENDED):
        assert envelope(replace(s, status=status)) == (frozenset(), "none")
    assert policy(replace(s, status=Status.PAUSED)) is None


def test_rule_1_a_safety_hold_allows_only_the_safe_response() -> None:
    s = replace(ready(), safety_hold=True, stop_requested=True, reengage=True, phase=responded(C.UNSAFE))
    assert envelope(s) == (frozenset({M.SAFE_RESPONSE}), "1") and policy(s).reason == "safety_hold"


def test_rule_2_a_stop_or_a_spent_budget_allows_only_the_wrap_up() -> None:
    s = replace(ready(), stop_requested=True, reengage=True)
    assert envelope(s) == (frozenset({M.WRAP_UP}), "2") and policy(s).reason == "stop_or_budget"
    spent = replace(ready(params=PlanParams(budget_s=100, wrap_up_reserve_s=10)), active=timedelta(seconds=90), reengage=True)
    assert envelope(spent) == (frozenset({M.WRAP_UP}), "2")
    short = replace(spent, active=timedelta(seconds=89))
    assert envelope(short) == (frozenset({M.RE_ENGAGE}), "3")


def test_rule_3_a_pending_welcome_back_comes_before_waiting_and_before_the_next_step() -> None:
    for phase in (READY, AWAIT_OPEN, AWAIT_GRADED, responded(C.PARTIAL)):
        s = replace(ready(), reengage=True, phase=phase)
        assert envelope(s) == (frozenset({M.RE_ENGAGE}), "3") and policy(s).reason == "re_engage", phase


def test_rule_4_a_lesson_that_waits_for_the_child_allows_nothing() -> None:
    for phase in (AWAIT_OPEN, AWAIT_GRADED):
        s = replace(ready(), phase=phase)
        assert envelope(s) == (frozenset(), "4") and policy(s) is None


def test_rule_5_at_the_end_of_the_plan_the_wrap_up() -> None:
    s = replace(ready(), cursor=5)
    assert envelope(s) == (frozenset({M.WRAP_UP}), "5") and policy(s).reason == "lesson_done"


def test_a_cursor_past_the_end_matches_no_rule_and_allows_nothing() -> None:
    s = replace(ready(), cursor=6)
    assert envelope(s) == (frozenset(), "none") and policy(s) is None


@pytest.mark.parametrize("cursor,expected", [(0, M.NARRATE), (1, M.ASK), (2, M.ASK_OPEN), (3, M.ASK), (4, M.RECAP)])
def test_rule_6_the_next_step_is_presented_by_its_move(cursor: int, expected: MoveType) -> None:
    s = replace(ready(), cursor=cursor)
    assert envelope(s) == (frozenset({expected}), "6") and policy(s).reason == "next_step" and o.allowed_ref(s) == {expected}


def test_rule_7_a_response_with_no_open_question_is_acknowledged() -> None:
    for c in Classification:
        if c in (C.UNSAFE, C.STOP_REQUEST):
            continue
        s = replace(ready(), cursor=2, phase=responded(c))
        assert envelope(s) == (frozenset({M.ACKNOWLEDGE}), "7") and policy(s).reason == "acknowledge", c


def test_rule_8_names_for_the_policy() -> None:
    L = Lesson(step_s=1).to_question()
    s = L.state
    cases = [(C.CORRECT, "8a", {M.CONFIRM}, "correct_answer"), (C.FRUSTRATED, "8b", {M.REVEAL}, "frustrated"),
             (C.SILENCE, "8c", {M.REDIRECT, M.HINT}, "first_redirect"), (C.PARTIAL, "8d", {M.HINT}, "next_hint")]
    for c, rule, moves, reason in cases:
        t = replace(s, phase=responded(c))
        assert envelope(t) == (frozenset(moves), rule) and policy(t).reason == reason, c


def test_the_policy_after_the_first_redirect_climbs_and_at_the_top_reveals() -> None:
    s = replace(Lesson(step_s=1).to_question().state, phase=responded(C.SILENCE))
    again = replace(s, q=replace(s.q, redirects=1, frus=1))
    assert (policy(again).move, policy(again).reason) == (M.HINT, "next_hint")
    top = replace(s, q=replace(s.q, hint=3, redirects=1, frus=1))
    assert envelope(top)[0] == {M.REDIRECT, M.REVEAL} and (policy(top).move, policy(top).reason) == (M.REVEAL, "ladder_spent")


def reason(out) -> str:
    """The reason the first event of a committed move records."""
    return out[0].policy_reason


def test_a_move_records_the_reason_of_the_rule_that_offered_it() -> None:
    L = Lesson(step_s=1)
    assert reason(L.say(M.NARRATE, "A little bird sat on a tall branch.")) == "next_step"  # rule 6
    assert reason(L.say(M.ASK, "What do we call someone who tries when scared?")) == "next_step"
    L.hear(C.INCORRECT)
    assert reason(L.say(M.HINT, "Think of a bird flying for the first time.")) == "next_hint"  # rule 8d
    L.hear(C.SILENCE, text=None)
    assert reason(L.say(M.REDIRECT, "Let us try once more.")) == "first_redirect"  # rule 8c, no redirect yet
    L.hear(C.CORRECT)
    assert reason(L.say(M.CONFIRM, "Yes, brave! Well done.")) == "correct_answer"  # rule 8a
    assert reason(L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")) == "next_step"
    L.hear(C.PARTIAL, text="I was at the park")
    assert reason(L.say(M.ACKNOWLEDGE, "That sounds lovely.")) == "acknowledge"  # rule 7
    L.say(M.ASK, "What was the word for the bird that tried?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert reason(L.say(M.RECAP, "Today we met brave.")) == "next_step"
    assert reason(L.say(M.WRAP_UP, "Goodbye, see you soon.")) == "lesson_done"  # rule 5


def test_a_move_records_the_reason_of_the_rule_that_comes_first() -> None:
    stopped = Lesson(step_s=1).to_question()
    stopped.hear(C.STOP_REQUEST)
    assert reason(stopped.say(M.WRAP_UP, "Goodbye, see you soon.")) == "stop_or_budget"  # rule 2
    unsafe = Lesson(step_s=1).to_question()
    unsafe.hear(C.UNSAFE)
    assert reason(unsafe.say(M.SAFE_RESPONSE, "Let us stop here and find a grown-up.")) == "safety_hold"  # rule 1
    back = Lesson(step_s=1).to_question()
    back.pause()
    back.resume()
    assert reason(back.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries when scared?")) == "re_engage"  # rule 3


def test_a_reveal_records_whether_frustration_or_the_end_of_the_ladder_asked_for_it() -> None:
    frustrated = Lesson(step_s=1).to_question()
    frustrated.hear(C.FRUSTRATED)
    assert reason(frustrated.say(M.REVEAL, "It is brave. Can you say it?")) == "frustrated"  # rule 8b
    spent = Lesson(brave_plan(params=PlanParams(hint_levels=1, redirects=0, frustration_threshold=9)), step_s=1).to_question()
    spent.hear(C.INCORRECT)
    assert reason(spent.say(M.HINT, "Think of a bird flying for the first time.")) == "next_hint"
    spent.hear(C.INCORRECT)
    assert reason(spent.say(M.REVEAL, "It is brave. Can you say it?")) == "ladder_spent"  # rule 8d, the rung beyond the ladder


def test_a_move_the_policy_did_not_pick_is_recorded_as_an_override() -> None:
    L = Lesson(brave_plan(params=PlanParams(frustration_threshold=9)), step_s=1).to_question()  # silences do not reach a reveal
    L.hear(C.SILENCE, text=None)
    assert allowed(L.state) == {M.REDIRECT, M.HINT} and policy(L.state).move is M.REDIRECT
    assert reason(L.say(M.HINT, "Think of a bird flying for the first time.")) == "override"  # the hint is not the first redirect
    L.hear(C.SILENCE, text=None)
    assert reason(L.say(M.REDIRECT, "Let us try once more.")) == "first_redirect"  # no redirect yet: the policy's own choice
    L.hear(C.SILENCE, text=None)  # the ladder's rung is the policy's choice now, and the second redirect is the other element
    assert allowed(L.state) == {M.REDIRECT, M.HINT} and policy(L.state).move is M.HINT
    assert reason(L.say(M.REDIRECT, "Let us try once more.")) == "override"


def test_choose_takes_an_envelope_already_computed_and_the_policy_picks_nothing_from_an_empty_one() -> None:
    s = ready()
    assert choose(s, frozenset({M.NARRATE}), "6").move is M.NARRATE
    waiting = replace(s, phase=AWAIT_OPEN)
    assert allowed(waiting) == frozenset() and policy(waiting) is None


def test_the_pending_objective_is_the_open_question_or_the_one_about_to_be_asked() -> None:
    L = Lesson(two_words_plan(), step_s=1)
    s = L.state
    assert pending_objective(s) is None  # the lesson is ready at a story
    at_elicit = replace(s, cursor=1)
    assert pending_objective(at_elicit) == BRAVE.o  # ready at a graded step: about to ask it
    assert pending_objective(replace(at_elicit, phase=AWAIT_OPEN)) is None  # a reveal's echo: the question is resolved
    assert pending_objective(replace(at_elicit, phase=responded(C.PARTIAL))) is None
    L.to_checks()
    assert pending_objective(L.state).item_id == "w-calm"
    assert pending_objective(replace(s, cursor=10)) is None  # past the plan


def test_a_graded_step_is_a_check_or_an_elicit() -> None:
    s = ready()
    assert [st.kind for st in s.plan.steps if st.o is not None and st.kind is not StepKind.NARRATE] == [StepKind.ELICIT, StepKind.CHECK]
    assert PauseReason.NO_RESPONSE.value == "NoResponse"
