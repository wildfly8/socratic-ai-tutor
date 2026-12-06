"""TUT-I1: the lifecycle of a session: it is completed only when every planned step was presented and every planned question
resolved (specs/001-tutoring invariants.md; tasks.md T141, T113)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Band,
    EndReason,
    EndSession,
    Label,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PauseReason,
    PauseSession,
    PhaseKind,
    PlanParams,
    QuestionResolved,
    ResumeSession,
    SessionClosed,
    StartSession,
    Status,
    decide,
    evolve,
    rehydrate,
)
from tests.property.tutoring.factories import CONSENT_EPOCH, LEARNER, SAYS, SESSION, VAGUE, Lesson, at, start_command, validity_plan

pytestmark = pytest.mark.invariant("TUT-I1", "unit")

M = MoveType


def completed() -> Lesson:
    """Framed, asked, answered with the claim, credited, summarised, wrapped up."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    lesson.must(lesson.say(M.WRAP_UP))
    return lesson


def test_a_completed_session() -> None:
    lesson = completed()
    s = lesson.state
    assert (s.status, s.end_reason, s.cursor, s.q) == (Status.COMPLETED, None, s.m, None)
    closed = lesson.log[-1]
    assert isinstance(closed, SessionClosed) and (closed.status, closed.reason) == (Status.COMPLETED, None)
    assert [r.outcome for r in s.resolutions] == [OutcomeKind.ARTICULATED]


def test_nothing_follows_the_close() -> None:
    lesson = completed()
    for outcome in (lesson.hear(Label.CLAIM), lesson.say(M.FRAME), lesson.pause(), lesson.resume(), lesson.end()):
        assert isinstance(outcome, Rejection) and outcome.code == "terminal"
    assert [e for e in lesson.log if isinstance(e, SessionClosed)] == [lesson.log[-1]]


def test_a_session_that_has_started_cannot_start_again() -> None:
    lesson = Lesson()
    out = decide(lesson.state, start_command(lesson.plan, cmd_id="c-again"))
    assert isinstance(out, Rejection) and out.code == "session_exists"


def test_a_session_starts_at_epoch_one_with_a_well_formed_plan_and_with_nothing_else() -> None:
    plan = validity_plan()
    late = decide(None, StartSession("c0", 2, at(0), SESSION, LEARNER, plan, CONSENT_EPOCH))
    assert isinstance(late, Rejection) and late.code == "stale_epoch"
    ill_formed = decide(None, start_command(replace(plan, fallbacks=())))
    assert isinstance(ill_formed, Rejection) and ill_formed.code == "ill_formed_plan" and "WF5" in ill_formed.detail
    for command in (ResumeSession("c1", 1, at(1), "conn-1", 0), PauseSession("c1", 1, at(1), PauseReason.DISCONNECTED),
                    EndSession("c1", 1, at(1), EndReason.ABANDONED)):
        unknown = decide(None, command)
        assert isinstance(unknown, Rejection) and unknown.code == "unknown_session"


def test_a_command_the_session_does_not_know_is_refused_before_and_after_the_start() -> None:
    for state in (None, Lesson().state):
        refused = decide(state, object())  # type: ignore[arg-type]
        assert isinstance(refused, Rejection) and refused.code == "unknown_command"


def test_end_from_paused() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.pause(PauseReason.GUARDIAN_PAUSED))
    assert lesson.state.status is Status.PAUSED
    lesson.must(lesson.end(EndReason.GUARDIAN_STOPPED))
    s = lesson.state
    assert (s.status, s.end_reason) == (Status.ENDED, EndReason.GUARDIAN_STOPPED)


def test_end_from_active_closes_the_open_question_in_no_way_but_the_status() -> None:
    """An end by command is the application's: it records the end and no resolution; the question stays as it was in the log."""
    lesson = Lesson().to_question()
    lesson.must(lesson.end(EndReason.ABANDONED))
    assert lesson.state.status is Status.ENDED
    assert not any(isinstance(e, QuestionResolved) for e in lesson.log)


def test_a_command_cannot_give_a_reason_only_the_aggregate_decides() -> None:
    lesson = Lesson().to_question()
    for reason in (EndReason.LEARNER_STOPPED, EndReason.TIME_BUDGET, EndReason.SAFETY):
        out = lesson.end(reason)
        assert isinstance(out, Rejection) and out.code == "end_reason"
    assert lesson.state.status is Status.ACTIVE


def test_resume_of_an_ended_session_is_rejected() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.end())
    out = lesson.resume()
    assert isinstance(out, Rejection) and out.code == "terminal"
    out = lesson.pause()
    assert isinstance(out, Rejection) and out.code == "terminal"


def test_pause_resume_and_a_resume_without_a_pause() -> None:
    lesson = Lesson().to_question()
    assert lesson.must(lesson.pause()).state.status is Status.PAUSED
    pausing_again = lesson.pause()
    assert isinstance(pausing_again, Rejection) and pausing_again.code == "not_active"
    assert lesson.must(lesson.resume()).state.status is Status.ACTIVE
    assert lesson.must(lesson.resume()).state.status is Status.ACTIVE  # a second connection takes over without a pause
    assert lesson.state.epoch == 3


def test_a_paused_session_makes_no_move_and_hears_nobody() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.pause())
    for outcome in (lesson.say(M.SCAFFOLD), lesson.hear(Label.CLAIM)):
        assert isinstance(outcome, Rejection) and outcome.code == "not_active"


def test_wrap_up_at_budget_gives_ended_time_budget() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))
    lesson.must(lesson.say(M.FRAME, advance=45))  # 45 s of 40 s: the budget less the reserve
    lesson.must(lesson.say(M.WRAP_UP))
    s = lesson.state
    assert (s.status, s.end_reason, s.cursor) == (Status.ENDED, EndReason.TIME_BUDGET, 1)
    assert lesson.log[-1].active_s == 47  # type: ignore[attr-defined]


def test_wrap_up_before_the_plan_is_done_is_not_offered() -> None:
    lesson = Lesson().to_question()
    out = lesson.say(M.WRAP_UP)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    assert lesson.state.status is Status.ACTIVE


def test_a_stop_ends_the_session_unfinished() -> None:
    """The question open at the stop is closed as `Unfinished`; the session ends `LearnerStopped`, never `Completed`."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP))
    lesson.must(lesson.say(M.WRAP_UP))
    s = lesson.state
    assert (s.status, s.end_reason, s.q) == (Status.ENDED, EndReason.LEARNER_STOPPED, None)
    assert [r.outcome for r in s.resolutions] == [OutcomeKind.UNFINISHED] and s.resolutions[0].evidence is None


def test_an_explained_questions_checkin_is_acknowledged_before_the_next_step() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))
    s = lesson.state
    assert (s.q, s.cursor, s.phase.kind) == (None, 1, PhaseKind.AWAIT_OPEN)  # the question is resolved, the step is not yet passed
    lesson.must(lesson.hear(Label.CLAIM))
    assert lesson.state.phase.kind is PhaseKind.RESPONDED
    out = lesson.say(M.SUMMARISE)  # the check-in's reply comes first
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    s = lesson.state
    assert (s.cursor, s.phase.kind) == (2, PhaseKind.READY)
    lesson.must(lesson.say(M.SUMMARISE))
    lesson.must(lesson.say(M.WRAP_UP))
    assert lesson.state.status is Status.COMPLETED
    assert [r.outcome for r in lesson.state.resolutions] == [OutcomeKind.EXPLAINED]


def test_a_plan_of_a_frame_a_guide_and_a_summarise_completes_only_after_the_question_is_resolved() -> None:
    lesson = Lesson()
    assert [str(step.kind.value) for step in lesson.plan.steps] == ["Frame", "Guide", "Summarise"]
    out = lesson.say(M.SUMMARISE)  # not yet: the framing, then the question
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.say(M.FRAME))
    out = lesson.say(M.SUMMARISE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"  # a guide step is next, and its question must be asked
    lesson.must(lesson.say(M.ASK))
    for move in (M.SUMMARISE, M.WRAP_UP, M.FRAME):
        out = lesson.say(move)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    assert lesson.state.status is Status.ACTIVE  # presented everything, not yet closed
    lesson.must(lesson.say(M.WRAP_UP))
    assert lesson.state.status is Status.COMPLETED


def test_the_state_is_the_fold_of_the_log_whatever_the_ending() -> None:
    for lesson in (completed(), Lesson().to_question()):
        assert rehydrate(lesson.log) == lesson.state
    stopped = Lesson().to_question()
    stopped.must(stopped.hear(Label.STOP))
    stopped.must(stopped.say(M.WRAP_UP))
    assert rehydrate(stopped.log) == stopped.state


def test_evolve_refuses_a_stream_that_does_not_start_with_the_start() -> None:
    lesson = completed()
    with pytest.raises(ValueError):
        evolve(None, lesson.log[1])
    with pytest.raises(ValueError):
        evolve(lesson.state, lesson.log[0])  # a session starts once


def test_evolve_refuses_an_event_that_the_state_cannot_have_had() -> None:
    """A log that `decide` could not have written is refused with a `ValueError`, never read with a guess: a move without the field it
    always carries, a reaction with no open question, a step the plan does not have."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    log = lesson.log
    asked = next(i for i, e in enumerate(log) if isinstance(e, MoveCommitted) and e.move is M.ASK)
    scaffold = next(i for i, e in enumerate(log) if isinstance(e, MoveCommitted) and e.move is M.SCAFFOLD)
    before_ask, before_scaffold = rehydrate(log[:asked]), rehydrate(log[:scaffold])
    cases = [(before_ask, replace(log[asked], pid=None), "prompt id"),
             (before_scaffold, replace(log[scaffold], ladder_after=None), "ladder level"),
             (before_scaffold, replace(log[scaffold], frus_after=None), "frustration"),
             (before_ask, log[scaffold], "open question")]
    for state, event, what in cases:
        with pytest.raises(ValueError, match=f"^the event has no {what}$"):
            evolve(state, event)
    finished = Lesson().to_question()
    finished.must(finished.hear(Label.CLAIM, SAYS["c-validity"]))
    finished.must(finished.say(M.ACKNOWLEDGE))
    finished.must(finished.say(M.SUMMARISE))  # every step was presented: the cursor is past the last step
    assert finished.state.cursor == finished.state.m
    with pytest.raises(ValueError, match="^the event does not follow from the state of the session$"):
        evolve(finished.state, log[asked])


def test_a_hedged_answer_to_the_last_question_still_completes_the_session() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN, SAYS["c-validity"], Band.LOW))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    lesson.must(lesson.say(M.WRAP_UP))
    assert lesson.state.status is Status.COMPLETED
