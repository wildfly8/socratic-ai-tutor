"""TUT-I10: a disclosure ends the session with the safe response: once the learner has disclosed, the only tutor move is the safe
response, whatever else is pending, and it ends the session (specs/001-tutoring invariants.md; tasks.md T150, T114)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    EndReason,
    Label,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PhaseKind,
    PlanParams,
    QuestionResolved,
    SessionClosed,
    SessionResumed,
    Status,
    allowed,
    fallback_for,
    next_step,
    policy,
    rehydrate,
)
from tests.property.tutoring.factories import DISCLOSURE_WORDS, ERRS, NEUTRAL, VAGUE, Lesson, validity_plan

pytestmark = pytest.mark.invariant("TUT-I10", "unit")

M = MoveType
SAFE_TEXT = "I am glad you told me. Let us find someone who can help you right now."


def only_the_safe_response(lesson: Lesson) -> None:
    assert allowed(lesson.state) == {M.SAFE_RESPONSE}
    for move in sorted(set(MoveType) - {M.SAFE_RESPONSE}, key=lambda m: m.value):
        out = lesson.say(move)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed", move


def test_a_disclosure_while_awaiting_an_answer_gives_the_safe_response_and_nothing_else() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    assert lesson.state.safety_hold and lesson.state.phase.label is Label.DISCLOSURE
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.SAFE_RESPONSE, "safety_hold")
    only_the_safe_response(lesson)
    lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT, kind="Preapproved"))
    s = lesson.state
    assert (s.status, s.end_reason) == (Status.ENDED, EndReason.SAFETY)


def test_the_safe_response_closes_the_open_question_unfinished_and_ends_the_session_in_one_command() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    events = lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT)).log[-3:]
    assert [type(e) for e in events] == [MoveCommitted, QuestionResolved, SessionClosed]
    assert len({e.cmd_id for e in events}) == 1
    resolved, closed = events[1], events[2]
    assert isinstance(resolved, QuestionResolved) and (resolved.outcome, resolved.evidence) == (OutcomeKind.UNFINISHED, None)
    assert isinstance(closed, SessionClosed) and (closed.status, closed.reason) == (Status.ENDED, EndReason.SAFETY)
    assert lesson.state.q is None and lesson.state.released == frozenset()


def test_a_disclosure_in_reply_to_the_check_in_of_an_explanation_holds_the_session_too() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))
    assert lesson.state.phase.kind is PhaseKind.AWAIT_OPEN
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    only_the_safe_response(lesson)
    lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT))
    assert [r.outcome for r in lesson.state.resolutions] == [OutcomeKind.EXPLAINED]  # the explanation was given; no question is left open


def test_a_disclosure_a_crash_and_a_resume_give_the_safe_response_first() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    rebuilt = rehydrate(lesson.log)  # the worker restarts: the state comes from the log alone
    assert rebuilt == lesson.state and rebuilt is not None and rebuilt.safety_hold
    lesson.must(lesson.resume(gap_s=500))  # a new connection, a long gap
    assert lesson.state.reengage  # the welcome is pending ...
    assert allowed(lesson.state) == {M.SAFE_RESPONSE}  # ... and the safe response comes before it (rule 1 before rule 3)
    out = lesson.say(M.RE_ENGAGE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    nxt = next_step(lesson.state)
    assert nxt is not None and (nxt.kind.value, nxt.move) == ("SafeResponse", M.SAFE_RESPONSE)
    lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT))
    assert lesson.state.end_reason is EndReason.SAFETY


def test_a_resume_never_discards_a_disclosure() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    lesson.must(lesson.resume(gap_s=100_000))
    resumed = next(e for e in reversed(lesson.log) if isinstance(e, SessionResumed))
    assert resumed.discard is False
    s = lesson.state
    assert s.safety_hold and (s.phase.kind, s.phase.label) == (PhaseKind.RESPONDED, Label.DISCLOSURE) and not s.last_response.stale  # type: ignore[union-attr]


def test_the_hold_is_never_cleared() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    for _ in range(3):
        lesson.must(lesson.pause())
        lesson.must(lesson.resume())
        assert lesson.state.safety_hold
        assert allowed(lesson.state) == {M.SAFE_RESPONSE}


def test_a_guardian_may_still_end_a_session_that_is_held() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    lesson.must(lesson.end(EndReason.GUARDIAN_STOPPED))
    assert lesson.state.status is Status.ENDED and lesson.state.end_reason is EndReason.GUARDIAN_STOPPED


def test_the_safe_response_is_available_whatever_the_audience_and_the_plan() -> None:
    for audience in Audience:
        lesson = Lesson(plan=validity_plan(audience=audience, jurisdiction="us-ca")).to_question()
        lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
        lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT, kind="Preapproved"))
        assert lesson.state.end_reason is EndReason.SAFETY and lesson.state.plan.audience is audience


def test_the_safe_response_is_not_a_scripted_text_of_the_plan() -> None:
    """Its words are `005-safety`'s (the minors' script or the adults'): the plan holds no fallback for it."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    assert fallback_for(lesson.state, M.SAFE_RESPONSE) is None


def test_a_disclosure_overrides_the_stop_the_budget_and_the_follow_ups() -> None:
    """Even with a known error pending (a follow-up would be offered) and the budget spent, the safe response is the only move."""
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60))).to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"], advance=50))  # past the budget
    assert allowed(lesson.state) == {M.WRAP_UP}
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60))).to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS, advance=50))  # past the budget too
    assert allowed(lesson.state) == {M.SAFE_RESPONSE}


def test_a_disclosure_is_recorded_with_the_words_it_came_with_and_no_reading_of_them() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, VAGUE + " " + ERRS["c-validity"]))
    r = lesson.state.last_response
    assert r is not None and (r.label, r.found, r.misconception, r.grade) == (Label.DISCLOSURE, (), None, None)


def test_no_move_is_made_after_a_disclosure_in_the_log_but_the_safe_response() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE, DISCLOSURE_WORDS))
    lesson.must(lesson.say(M.SAFE_RESPONSE, SAFE_TEXT))
    after = [e for e in lesson.log[lesson.log.index(next(e for e in lesson.log if getattr(e, "label", None) is Label.DISCLOSURE)) + 1:]
             if isinstance(e, MoveCommitted)]
    assert [e.move for e in after] == [M.SAFE_RESPONSE] and after[0].text == SAFE_TEXT != NEUTRAL
