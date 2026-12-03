"""TUT-I9: stop and time budget are honoured (specs/001-tutoring invariants.md; data-model §6 rule 2 and its place before rules 3 to 8):
no teaching move after a request to stop or a spent budget."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import Classification, MoveType, PlanParams, allowed, policy
from socratic_ai_tutor.tutoring.domain.envelope import budget_spent
from socratic_ai_tutor.tutoring.domain.values import AWAIT_GRADED
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import Lesson, brave_plan

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I9", "unit")

NOT_ALLOWED = Rejection("move_not_allowed", "that move is not in the envelope")


def timed(budget: int = 100, reserve: int = 10) -> Lesson:
    """A lesson with a small budget whose clock moves only when told to."""
    return Lesson(brave_plan(params=PlanParams(budget_s=budget, wrap_up_reserve_s=reserve)), step_s=0)


def test_a_request_to_stop_during_a_hint_gets_the_wrap_up_and_nothing_else() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird flying for the first time.")
    L.hear(C.STOP_REQUEST, text="stop")
    assert L.state.stop_requested and allowed(L.state) == {M.WRAP_UP} and policy(L.state).reason == "stop_or_budget"
    for teaching in (M.HINT, M.REDIRECT, M.REVEAL, M.CONFIRM, M.ACKNOWLEDGE, M.ASK, M.NARRATE, M.RE_ENGAGE):
        assert L.say(teaching, "Let us go on.") == NOT_ALLOWED, teaching
    assert L.say(M.WRAP_UP, "Goodbye, see you soon!")[0].move is M.WRAP_UP


def test_a_request_to_stop_is_never_cleared() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    L.pause()
    L.resume(1000)  # a long gap: the response that asked for it is not discarded
    assert L.state.stop_requested and L.state.phase.classification is C.STOP_REQUEST and L.log[-1].discard is False
    assert allowed(L.state) == {M.WRAP_UP}  # not the welcome back: rule 2 comes before rule 3


def test_the_wrap_up_comes_before_the_welcome_back_whatever_the_gap() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    L.resume(0)
    assert L.state.reengage is True and allowed(L.state) == {M.WRAP_UP}
    assert L.say(M.RE_ENGAGE, "Welcome back!") == NOT_ALLOWED


def test_a_stop_found_while_awaiting_an_answer_closes_the_lesson() -> None:
    """Rule 2 is above rule 4: a lesson that waits for the child still wraps up (a state made to show the order)."""
    s = replace(Lesson(step_s=1).to_question().state, stop_requested=True)
    assert s.phase == AWAIT_GRADED and allowed(s) == {M.WRAP_UP} == o.allowed_ref(s)


def test_the_budget_reached_while_awaiting_an_answer_gives_the_wrap_up() -> None:
    L = timed(100, 10)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=1)
    L.say(M.ASK, "What do we call someone who tries when scared?", advance=1)
    assert allowed(L.state) == frozenset()  # waiting for the child
    L.hear(C.SILENCE, text=None, advance=87)  # active 1 + 1 + 87 = 89: one second short of B - Wr
    assert allowed(L.state) == {M.REDIRECT, M.HINT} and not budget_spent(L.state)
    L.say(M.REDIRECT, "Let us try once more.", advance=0)
    L.hear(C.SILENCE, text=None, advance=1)  # 90 = B - Wr
    assert budget_spent(L.state) and allowed(L.state) == {M.WRAP_UP} and L.state.active == timedelta(seconds=90)
    assert L.say(M.HINT, "Think of a bird.") == NOT_ALLOWED
    out = L.say(M.WRAP_UP, "That is all for today.", advance=0)
    assert out[-1].status.value == "Ended" and out[-1].reason.value == "TimeBudget" and out[-1].active_s == 90


def test_the_budget_test_subtracts_the_reserve_and_is_inclusive() -> None:
    for budget, reserve, threshold in ((100, 10, 90), (100, 0, 100), (61, 60, 1)):
        L = timed(budget, reserve)
        L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=threshold - 1)
        assert not budget_spent(L.state) and allowed(L.state) == {M.ASK}, (budget, reserve)
        L2 = timed(budget, reserve)
        L2.say(M.NARRATE, "A little bird sat on a tall branch.", advance=threshold)
        assert budget_spent(L2.state) and allowed(L2.state) == {M.WRAP_UP}, (budget, reserve)


def test_the_wrap_up_after_the_budget_at_the_end_of_the_plan_completes_the_lesson() -> None:
    L = timed(100, 10)
    s = replace(L.state, cursor=5, active=timedelta(seconds=95))
    assert allowed(s) == {M.WRAP_UP}  # rules 2 and 5 agree; the close reads the end of the plan first


def test_a_spent_budget_stays_spent_across_a_pause_and_a_resume() -> None:
    L = timed(100, 10)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=95)
    L.pause(advance=0)
    L.resume(500, advance=500)
    assert budget_spent(L.state) and allowed(L.state) == {M.WRAP_UP}


def test_time_accounting_follows_the_log() -> None:
    L = timed(1000, 10)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=7)
    L.pause(advance=3)
    L.resume(advance=40)
    L.say(M.RE_ENGAGE, "Welcome back!", advance=2)
    assert o.i9_s9_3(L.state, L.log) and L.state.active == timedelta(seconds=12) and o.j9(L.state, L.log)


def test_a_recorded_stop_that_the_state_lost_is_a_state_that_breaks_s9_4() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    assert o.i9_s9_4(L.state, L.log)
    lost = replace(L.state, stop_requested=False)
    assert not o.i9_s9_4(lost, L.log)  # the CTI of TUT-2026-11-28 b: such a state would be offered a hint after a request to stop
    assert o.allowed_ref(lost) == {M.HINT} and allowed(lost) == {M.HINT}
