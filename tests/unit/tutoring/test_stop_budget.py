"""TUT-I9: stop and time budget are honoured: after a request to stop, or once the active budget less the wrap-up reserve is spent,
only a wrap-up is allowed, and nothing persuades the learner to stay (specs/001-tutoring invariants.md; tasks.md T149, T114)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    EndReason,
    Label,
    MoveType,
    OutcomeKind,
    PhaseKind,
    PlanParams,
    SessionResumed,
    Status,
    allowed,
    next_step,
    policy,
)
from socratic_ai_tutor.tutoring.domain.envelope import budget_spent
from tests.property.tutoring.factories import STOP_WORDS, VAGUE, Lesson, validity_plan

pytestmark = pytest.mark.invariant("TUT-I9", "unit")

M = MoveType
TEACHING = set(MoveType) - {M.WRAP_UP, M.SAFE_RESPONSE}


def short_budget() -> Lesson:
    """B = 100 s, Wr = 60 s: the budget is spent once 40 s of active time have passed."""
    return Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))


def no_persuasion(lesson: Lesson) -> None:
    """Every move but the wrap-up is out of the envelope, and the learner is not asked anything more."""
    assert allowed(lesson.state) == {M.WRAP_UP}
    for move in sorted(TEACHING | {M.SAFE_RESPONSE}, key=lambda m: m.value):
        out = lesson.say(move)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed", move


def test_a_stop_during_a_scaffold_gives_wrap_up() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
    assert lesson.state.stop_requested
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.WRAP_UP, "stop_or_budget")
    no_persuasion(lesson)
    lesson.must(lesson.say(M.WRAP_UP))
    s = lesson.state
    assert (s.status, s.end_reason) == (Status.ENDED, EndReason.LEARNER_STOPPED)
    assert [r.outcome for r in s.resolutions] == [OutcomeKind.UNFINISHED]


def test_the_stop_is_honoured_at_every_awaiting_phase() -> None:
    """In reply to the question, to a follow-up, and to the check-in of an explanation."""
    for prepare in ("question", "scaffold", "check_in"):
        lesson = Lesson().to_question()
        if prepare == "scaffold":
            lesson.must(lesson.hear(Label.CLAIM, VAGUE))
            lesson.must(lesson.say(M.SCAFFOLD))
        elif prepare == "check_in":
            lesson.must(lesson.hear(Label.QUESTION))
            lesson.must(lesson.say(M.EXPLAIN))
            assert lesson.state.phase.kind is PhaseKind.AWAIT_OPEN
        lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
        no_persuasion(lesson)
        lesson.must(lesson.say(M.WRAP_UP))
        assert lesson.state.end_reason is EndReason.LEARNER_STOPPED, prepare


def test_the_budget_reached_while_awaiting_an_answer_gives_wrap_up() -> None:
    lesson = short_budget()
    lesson.must(lesson.say(M.FRAME, advance=10))
    lesson.must(lesson.say(M.ASK, advance=10))
    assert allowed(lesson.state) == set()  # 20 s of 40 s: the session waits for the answer
    lesson.must(lesson.hear(Label.SILENCE, advance=25))  # the silence timer fires after 25 s: 45 s of active time
    assert budget_spent(lesson.state)
    no_persuasion(lesson)
    lesson.must(lesson.say(M.WRAP_UP, advance=0))
    s = lesson.state
    assert (s.status, s.end_reason) == (Status.ENDED, EndReason.TIME_BUDGET)
    assert lesson.log[-1].active_s == 45  # type: ignore[attr-defined]


def test_the_budget_is_spent_at_exactly_the_budget_less_the_reserve() -> None:
    for seconds, spent in ((39, False), (40, True), (41, True)):
        lesson = short_budget()
        lesson.must(lesson.say(M.FRAME, advance=seconds))
        assert budget_spent(lesson.state) is spent, seconds
        assert (allowed(lesson.state) == {M.WRAP_UP}) is spent, seconds


def test_the_reserve_is_part_of_the_test() -> None:
    """With no reserve the same 40 s are not the end of the budget: `B - Wr` and not `B`."""
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=0)))
    lesson.must(lesson.say(M.FRAME, advance=40))
    assert not budget_spent(lesson.state) and allowed(lesson.state) == {M.ASK}
    lesson.must(lesson.say(M.ASK, advance=60))
    assert budget_spent(lesson.state)


def test_a_move_counts_towards_the_active_time() -> None:
    lesson = short_budget()
    lesson.must(lesson.say(M.FRAME, advance=39))
    lesson.must(lesson.say(M.ASK, advance=1))  # the move itself brings the 40th second
    assert lesson.state.active == timedelta(seconds=40) and budget_spent(lesson.state)
    assert lesson.state.phase.kind is PhaseKind.AWAIT_ANSWER and allowed(lesson.state) == {M.WRAP_UP}


def test_a_session_is_wrapped_up_at_the_budget_even_while_a_welcome_is_pending() -> None:
    """Rule 2 is before rule 3: after a resume, the stop or the spent budget comes before the welcome."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
    lesson.must(lesson.resume())
    assert lesson.state.reengage
    assert allowed(lesson.state) == {M.WRAP_UP}
    out = lesson.say(M.RE_ENGAGE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    short = short_budget()
    short.must(short.say(M.FRAME, advance=50))
    short.must(short.resume())
    assert allowed(short.state) == {M.WRAP_UP}


def test_a_resume_keeps_the_request_to_stop_and_never_discards_it() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
    lesson.must(lesson.pause())
    lesson.must(lesson.resume(gap_s=10_000))  # far longer than the discard gap
    resumed = next(e for e in reversed(lesson.log) if isinstance(e, SessionResumed))
    assert resumed.discard is False
    s = lesson.state
    assert s.stop_requested and (s.phase.kind, s.phase.label) == (PhaseKind.RESPONDED, Label.STOP)
    assert (s.last_response.label, s.last_response.stale) == (Label.STOP, False)  # type: ignore[union-attr]
    no_persuasion(lesson)


def test_the_next_step_after_a_stop_is_the_wrap_up_whatever_was_pending() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
    nxt = next_step(lesson.state)
    assert nxt is not None and (nxt.kind.value, nxt.move) == ("WrapUp", M.WRAP_UP)
    lesson.must(lesson.resume())
    nxt = next_step(lesson.state)
    assert nxt is not None and (nxt.kind.value, nxt.move) == ("WrapUp", M.WRAP_UP)


def test_a_spent_budget_with_the_session_awaiting_is_a_wrap_up_not_a_re_ask() -> None:
    lesson = short_budget()
    lesson.must(lesson.say(M.FRAME, advance=10))
    lesson.must(lesson.say(M.ASK, advance=40))
    nxt = next_step(lesson.state)
    assert nxt is not None and (nxt.kind.value, nxt.move) == ("WrapUp", M.WRAP_UP)


def test_the_learner_may_still_speak_after_the_budget_is_spent_and_is_heard_before_the_wrap_up() -> None:
    lesson = short_budget()
    lesson.must(lesson.say(M.FRAME, advance=10))
    lesson.must(lesson.say(M.ASK, advance=40))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))  # the answer that was awaited is recorded
    assert lesson.state.phase.kind is PhaseKind.RESPONDED
    no_persuasion(lesson)


def test_the_stop_flag_is_never_cleared() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP, STOP_WORDS))
    for _ in range(3):
        lesson.must(lesson.pause())
        lesson.must(lesson.resume())
        assert lesson.state.stop_requested
    lesson.must(lesson.say(M.WRAP_UP))
    assert lesson.state.stop_requested and lesson.state.status is Status.ENDED
