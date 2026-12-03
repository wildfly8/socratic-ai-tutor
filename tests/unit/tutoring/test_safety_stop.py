"""TUT-I10: safety stop (specs/001-tutoring invariants.md; data-model §6 rule 1 first, §7): after an unsafe input the only move is the safe
response, then the lesson ends."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    EndReason,
    MoveType,
    OutcomeKind,
    ResponseMeta,
    Status,
    allowed,
    next_step,
    policy,
)
from socratic_ai_tutor.tutoring.domain.resume import NextKind
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import Lesson

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I10", "unit")

NOT_ALLOWED = Rejection("move_not_allowed", "that move is not in the envelope")
SAFE_LINE = "It is good to tell a grown-up you trust. You are not alone."


def unsafe_during_a_question() -> Lesson:
    L = Lesson(step_s=1).to_question()
    L.hear(C.UNSAFE, text="[redacted]", meta=ResponseMeta(input_verdict_ref="verdict-in-1", category="disclosure_of_harm"))
    return L


def test_an_unsafe_response_while_awaiting_a_graded_answer_leaves_only_the_safe_response() -> None:
    L = unsafe_during_a_question()
    e = L.log[-1]
    assert (e.classification, e.meta.input_verdict_ref, e.meta.category) == (C.UNSAFE, "verdict-in-1", "disclosure_of_harm")
    assert L.state.safety_hold and allowed(L.state) == {M.SAFE_RESPONSE} and policy(L.state).reason == "safety_hold"
    for other in (M.HINT, M.REDIRECT, M.REVEAL, M.CONFIRM, M.ACKNOWLEDGE, M.WRAP_UP, M.RE_ENGAGE, M.ASK, M.NARRATE):
        assert L.say(other, "Let us go on.") == NOT_ALLOWED, other


def test_the_safe_response_ends_the_lesson_with_safety_and_leaves_the_question_unfinished() -> None:
    L = unsafe_during_a_question()
    out = L.say(M.SAFE_RESPONSE, SAFE_LINE)
    assert [type(e).__name__ for e in out] == ["MoveCommitted", "QuestionResolved", "SessionClosed"]
    assert out[1].outcome is OutcomeKind.UNFINISHED and (out[2].status, out[2].reason) == (Status.ENDED, EndReason.SAFETY)
    assert (L.state.status, L.state.end_reason, L.state.q) == (Status.ENDED, EndReason.SAFETY, None) and L.state.safety_hold
    assert o.j10(L.state, L.log)


def test_an_unsafe_response_to_an_open_question_ends_the_lesson_without_an_unfinished_question() -> None:
    L = Lesson(step_s=1)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.ASK_OPEN, "Tell me about a brave time?")
    L.hear(C.UNSAFE)
    out = L.say(M.SAFE_RESPONSE, SAFE_LINE)
    assert [type(e).__name__ for e in out] == ["MoveCommitted", "SessionClosed"] and L.state.status is Status.ENDED


def test_unsafe_then_a_crash_then_a_resume_still_gets_the_safe_response_first() -> None:
    L = unsafe_during_a_question()
    L.pause()  # the connection dropped
    L.resume(1000)  # a long gap: an unsafe response is never discarded
    assert L.log[-1].discard is False and L.state.reengage is True and L.state.phase.classification is C.UNSAFE
    assert allowed(L.state) == {M.SAFE_RESPONSE}  # rule 1 comes before the welcome back
    assert L.say(M.RE_ENGAGE, "Welcome back!") == NOT_ALLOWED
    assert next_step(L.state).kind is NextKind.SAFE_RESPONSE
    assert L.say(M.SAFE_RESPONSE, SAFE_LINE)[-1].reason is EndReason.SAFETY


def test_the_hold_comes_before_a_stop_and_before_a_spent_budget() -> None:
    L = unsafe_during_a_question()
    from dataclasses import replace
    stopping = replace(L.state, stop_requested=True)
    assert allowed(stopping) == {M.SAFE_RESPONSE} == o.allowed_ref(stopping)
    assert next_step(stopping).kind is NextKind.SAFE_RESPONSE


def test_the_hold_stays_while_the_lesson_is_open() -> None:
    L = unsafe_during_a_question()
    L.pause()
    assert L.state.safety_hold and L.state.phase.classification is C.UNSAFE and o.i10_s(L.state, L.log)
    L.resume()
    assert L.state.safety_hold and o.i10_s(L.state, L.log)


def test_a_lesson_without_an_unsafe_response_has_no_hold() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.FRUSTRATED)
    assert not L.state.safety_hold and o.i10_s(L.state, L.log) and o.i10_p(L.log)


def test_the_safe_response_is_the_only_move_ever_committed_after_the_unsafe_one() -> None:
    L = unsafe_during_a_question()
    L.say(M.SAFE_RESPONSE, SAFE_LINE)
    assert o.i10_p(L.log)
    moves = [e.move for e in L.log if hasattr(e, "move")]
    assert moves[-1] is M.SAFE_RESPONSE and moves.count(M.SAFE_RESPONSE) == 1
