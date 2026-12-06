"""TUT-I2: command identity, fencing and time: a command id is applied once, an epoch fences a connection, the clock never goes
back (specs/001-tutoring invariants.md; tasks.md T142, T113)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    EndReason,
    EndSession,
    Label,
    MoveType,
    PauseReason,
    PauseSession,
    PlanParams,
    ResumeSession,
    SessionResumed,
    Status,
    decide,
    rehydrate,
)
from tests.property.tutoring.factories import SAYS, Lesson, at, validity_plan

pytestmark = pytest.mark.invariant("TUT-I2", "unit")

M = MoveType


def test_a_duplicate_record_response_returns_no_events_and_changes_nothing() -> None:
    lesson = Lesson().to_question()
    first = lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"], cmd_id="x-1")).log[-1]
    before = lesson.state
    again = lesson.hear(Label.CLAIM, "something else entirely", cmd_id="x-1")
    assert again == ()
    assert lesson.state == before and lesson.log[-1] is first


def test_a_duplicate_of_every_kind_of_command_is_taken_once() -> None:
    """A redelivered response, move, pause, resume or end has no second effect, whatever it now says (the first writer wins)."""
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN, cmd_id="d-1"))
    lesson.must(lesson.say(M.SCAFFOLD, cmd_id="d-2"))
    lesson.must(lesson.pause(advance=1))
    lesson.must(lesson.resume())
    seq, version, state = lesson.state.seq, lesson.state.version, lesson.state
    for cmd_id in ("d-1", "d-2", lesson.log[-2].cmd_id, lesson.log[-1].cmd_id):
        assert lesson.say(M.WRAP_UP, cmd_id=cmd_id) == ()
        assert lesson.hear(Label.CLAIM, cmd_id=cmd_id) == ()
        assert decide(state, EndSession(cmd_id, state.epoch, state.last_now, EndReason.ABANDONED)) == ()
        assert decide(state, PauseSession(cmd_id, state.epoch, state.last_now, PauseReason.NO_RESPONSE)) == ()
        assert decide(state, ResumeSession(cmd_id, state.epoch + 1, state.last_now, "conn-z", 0)) == ()
    assert (lesson.state.seq, lesson.state.version) == (seq, version) and lesson.state == state


def test_the_sequence_counts_the_accepted_commands_once_each() -> None:
    lesson = Lesson()
    assert (lesson.state.seq, lesson.state.version) == (1, 1)
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    assert lesson.hear(Label.CLAIM, SAYS["c-validity"], cmd_id="dup") != ()
    assert lesson.hear(Label.CLAIM, cmd_id="dup") == ()
    assert isinstance(lesson.say(M.WRAP_UP), Rejection)  # a refusal is not counted
    assert lesson.state.seq == 4
    lesson.must(lesson.say(M.ACKNOWLEDGE))  # one command, two events (the move, the resolution)
    assert (lesson.state.seq, lesson.state.version) == (5, 6)
    assert len(lesson.state.applied) == lesson.state.seq and "dup" in lesson.state.applied


def test_a_stale_epoch_after_a_device_switch_is_rejected() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.resume())  # the second connection: epoch 2
    assert lesson.state.epoch == 2
    out = lesson.say(M.RE_ENGAGE, epoch=1)  # the first connection, still running
    assert isinstance(out, Rejection) and out.code == "stale_epoch"
    out = lesson.hear(Label.CLAIM, epoch=1)
    assert isinstance(out, Rejection) and out.code == "stale_epoch"
    assert lesson.must(lesson.say(M.RE_ENGAGE)).state.epoch == 2


def test_a_future_epoch_is_rejected_and_a_resume_must_raise_it_by_exactly_one() -> None:
    lesson = Lesson().to_question()
    out = lesson.say(M.SCAFFOLD, epoch=2)
    assert isinstance(out, Rejection) and out.code == "stale_epoch"
    for epoch in (1, 3, 5):
        out = lesson.resume(epoch=epoch)
        assert isinstance(out, Rejection) and out.code == "stale_epoch"
    assert lesson.state.epoch == 1
    assert lesson.must(lesson.resume(epoch=2)).state.epoch == 2


def test_a_resume_keeps_every_fence_of_the_earlier_epochs_closed() -> None:
    lesson = Lesson().to_question()
    for expected in (2, 3, 4):
        assert lesson.must(lesson.resume()).state.epoch == expected
    for epoch in (1, 2, 3):
        command = PauseSession(f"late-{epoch}", epoch, lesson.state.last_now, PauseReason.NO_RESPONSE)
        refused = decide(lesson.state, command)
        assert isinstance(refused, Rejection) and refused.code == "stale_epoch"
    assert lesson.must(lesson.pause()).state.status is Status.PAUSED  # the epoch in force works


def test_a_clock_regression_is_rejected() -> None:
    lesson = Lesson().to_question()
    out = lesson.say(M.SCAFFOLD, advance=-0.5)
    assert isinstance(out, Rejection) and out.code == "clock_regression"
    out = lesson.hear(Label.CLAIM, advance=-1)
    assert isinstance(out, Rejection) and out.code == "clock_regression"
    assert lesson.state.last_now == at(4)


def test_the_same_instant_is_not_a_regression() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN, advance=0))
    assert lesson.state.last_now == at(4)


def test_a_rejected_command_changes_nothing_and_does_not_use_its_id() -> None:
    lesson = Lesson().to_question()
    before = lesson.state
    out = lesson.say(M.WRAP_UP, cmd_id="refused-1")
    assert isinstance(out, Rejection) and lesson.state == before and "refused-1" not in lesson.state.applied
    lesson.must(lesson.hear(Label.UNCERTAIN))
    lesson.must(lesson.say(M.SCAFFOLD, cmd_id="refused-1"))  # the id was never applied: it can be used by an accepted command
    assert "refused-1" in lesson.state.applied


def test_active_time_is_the_time_between_accepted_commands() -> None:
    lesson = Lesson().to_question()  # at 0, 2, 4
    assert lesson.state.active == timedelta(seconds=4)
    lesson.must(lesson.hear(Label.UNCERTAIN, advance=10))
    assert lesson.state.active == timedelta(seconds=14)
    refused = lesson.say(M.WRAP_UP, advance=30)  # a refusal adds nothing, and the driver's clock stays where it was
    assert isinstance(refused, Rejection) and lesson.state.active == timedelta(seconds=14)


def test_time_paused_and_the_gap_of_a_resume_are_not_active_time() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN))
    active = lesson.state.active
    lesson.must(lesson.pause(advance=3))  # the pause command itself arrives while active: its 3 s count
    lesson.must(lesson.resume(advance=600))  # the resume adds nothing: the learner was away
    assert lesson.state.active == active + timedelta(seconds=3)
    lesson.must(lesson.say(M.RE_ENGAGE, advance=2))
    assert lesson.state.active == active + timedelta(seconds=5)


def test_a_command_in_the_future_of_the_clock_moves_it() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN, advance=90_000))
    assert lesson.state.last_now == at(90_004)
    assert lesson.state.active == timedelta(seconds=90_004)


def test_the_epoch_of_a_resume_event_is_the_epoch_in_force_after_it() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.resume(gap_s=7))
    resumed = lesson.log[-1]
    assert isinstance(resumed, SessionResumed) and (resumed.epoch, resumed.gap_s) == (2, 7)
    assert rehydrate(lesson.log).epoch == 2  # type: ignore[union-attr]


def test_an_end_by_command_is_fenced_and_timed_like_any_other() -> None:
    lesson = Lesson().to_question()
    late = decide(lesson.state, EndSession("e1", 2, lesson.state.last_now, EndReason.ABANDONED))
    assert isinstance(late, Rejection) and late.code == "stale_epoch"
    early = decide(lesson.state, ResumeSession("r1", 2, lesson.state.last_now - timedelta(seconds=1), "conn-x", 0))
    assert isinstance(early, Rejection) and early.code == "clock_regression"


def test_the_budget_is_measured_in_active_time() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))
    lesson.must(lesson.say(M.FRAME, advance=20))
    lesson.must(lesson.pause(advance=1))
    lesson.must(lesson.resume(advance=50_000))  # a long absence does not spend the budget
    lesson.must(lesson.say(M.RE_ENGAGE, advance=1))
    assert lesson.state.active == timedelta(seconds=22)
    assert replace(lesson.state).active < timedelta(seconds=40)
