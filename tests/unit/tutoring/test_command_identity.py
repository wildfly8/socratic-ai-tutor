"""TUT-I2: command identity, fencing and time (specs/001-tutoring invariants.md; data-model §5): each command id once, epochs fence
stale connections, time never runs back, and the active time is counted as §5 rule 5 says."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    MoveType,
    PauseReason,
    PauseSession,
    RecordResponse,
    ResumeSession,
    Status,
    decide,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import NEUTRAL, Lesson, at, start_command, verdict

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I2", "unit")

STALE = Rejection("stale_epoch", "the command's epoch is not the epoch in force")
BACK = Rejection("clock_regression", "the command is older than the last accepted command")


def narrate_story(L: Lesson, **kw):
    return L.say(M.NARRATE, "A little bird sat on a tall branch.", **kw)


# --- each command id once -----------------------------------------------------------------------------------------------------


def test_a_redelivered_command_has_no_second_effect() -> None:
    L = Lesson().to_question()
    L.hear(C.INCORRECT)  # c3, to the prompt c2
    before, log = L.state, list(L.log)
    again = RecordResponse("c3", 1, at(99), "c2", RedactedText("something else"), C.PARTIAL)
    assert decide(L.state, again) == () and L.run(again) == ()
    assert L.state == before and L.log == log


def test_every_kind_of_command_is_idempotent() -> None:
    L = Lesson()
    narrate_story(L)  # c1
    L.pause()  # c2
    L.resume()  # c3
    L.end(EndReason.ABANDONED)  # c4
    for command in (CommitMove("c1", 1, at(1), M.NARRATE, NEUTRAL, verdict(NEUTRAL)), PauseSession("c2", 1, at(1), PauseReason.NO_RESPONSE),
                    ResumeSession("c3", 9, at(1), "conn-1", 5), EndSession("c4", 1, at(1), EndReason.GUARDIAN_STOPPED),
                    start_command(cmd_id="c0")):
        assert decide(L.state, command) == (), type(command).__name__


def test_a_duplicate_is_recognised_before_anything_else_is_asked() -> None:
    """The id, not the lesson's state or the command's epoch or time, decides it (§5 rule 1): the first writer wins."""
    L = Lesson()
    narrate_story(L)
    L.end(EndReason.ABANDONED)  # the lesson is over
    stale_and_early = CommitMove("c1", 9, at(0), M.RECAP, "nothing", None)
    assert decide(L.state, stale_and_early) == ()


def test_a_new_id_is_a_new_command() -> None:
    L = Lesson()
    assert isinstance(narrate_story(L, cmd_id="x1"), tuple)
    assert "x1" in L.state.applied and L.state.applied == {"c0", "x1"}


def test_each_command_adds_one_to_seq_and_its_events_to_the_version() -> None:
    L = Lesson().to_question()
    assert (L.state.seq, L.state.version) == (3, 3)  # start, narrate, ask
    L.hear(C.CORRECT)
    assert (L.state.seq, L.state.version) == (4, 4)
    confirm = L.say(M.CONFIRM, "Yes, brave!")  # a move and the resolution it brings: two events, one command
    assert len(confirm) == 2 and (L.state.seq, L.state.version) == (5, 6)
    assert L.state.applied == {"c0", "c1", "c2", "c3", "c4"} and o.i2_s2_1(L.state, L.log) and o.i2_s2_2(L.state)
    L.say(M.ASK_OPEN, "Tell me about a time you were brave?")
    L.hear(C.STOP_REQUEST)
    closing = L.say(M.WRAP_UP, "Goodbye!")  # a move and the close: two events
    assert len(closing) == 2 and (L.state.seq, L.state.version) == (8, 10)


def test_a_rejected_command_changes_nothing() -> None:
    L = Lesson()
    before = L.state
    assert isinstance(L.say(M.HINT, "no question is open"), Rejection) and L.state == before and L.log == [L.log[0]]


# --- fencing ------------------------------------------------------------------------------------------------------------------


def test_a_command_must_carry_the_epoch_in_force() -> None:
    L = Lesson()
    assert L.say(M.NARRATE, "A little bird sat on a tall branch.", epoch=2) == STALE  # an epoch from the future
    assert narrate_story(L, epoch=1) is not None
    L.resume()  # a second connection takes over: epoch 2
    assert L.state.epoch == 2
    assert L.say(M.RE_ENGAGE, "Welcome back!", epoch=1) == STALE  # the old connection is fenced
    assert L.say(M.RE_ENGAGE, "Welcome back!", epoch=3) == STALE
    assert isinstance(L.say(M.RE_ENGAGE, "Welcome back!", epoch=2), tuple)


def test_a_late_response_from_the_fenced_connection_is_refused() -> None:
    L = Lesson().to_question()
    L.resume()
    assert L.hear(C.PARTIAL, epoch=1) == STALE and L.state.epoch == 2


def test_a_resume_takes_exactly_the_next_epoch() -> None:
    L = Lesson()
    assert L.resume(epoch=1) == STALE and L.resume(epoch=3) == STALE and L.resume(epoch=5) == STALE
    assert isinstance(L.resume(epoch=2), tuple) and L.state.epoch == 2
    assert L.resume(epoch=2) == STALE and isinstance(L.resume(epoch=3), tuple) and L.state.epoch == 3


def test_pause_and_end_are_fenced_too() -> None:
    L = Lesson()
    L.resume()  # epoch 2
    assert decide(L.state, PauseSession("p", 1, at(50), PauseReason.DISCONNECTED)) == STALE
    assert decide(L.state, EndSession("e", 1, at(50), EndReason.ABANDONED)) == STALE
    assert isinstance(decide(L.state, PauseSession("p", 2, at(50), PauseReason.DISCONNECTED)), tuple)


def test_an_epoch_never_decreases_and_each_resume_adds_one() -> None:
    L = Lesson()
    seen = [L.state.epoch]
    for _ in range(3):
        L.resume()
        seen.append(L.state.epoch)
    assert seen == [1, 2, 3, 4] and o.i2_p(L.state, L.log)


# --- time ---------------------------------------------------------------------------------------------------------------------


def test_a_command_older_than_the_last_is_refused_and_one_at_the_same_time_is_not() -> None:
    L = Lesson(step_s=0)
    narrate_story(L, advance=10)
    assert L.say(M.ASK, "A question?", advance=-1) == BACK
    assert L.resume(advance=-1) == BACK
    assert isinstance(L.say(M.ASK, "What do we call someone who tries when scared?", advance=0), tuple)
    assert L.state.last_now == at(10)


def test_the_guard_of_the_command_comes_after_the_clock() -> None:
    L = Lesson(step_s=0)
    narrate_story(L, advance=10)
    assert L.say(M.HINT, "no question is open", advance=-1) == BACK  # not `move_not_allowed`
    assert L.say(M.HINT, "no question is open", epoch=5, advance=-1) == STALE  # not the clock


def test_the_last_now_is_the_time_of_the_last_accepted_command_and_never_decreases() -> None:
    L = Lesson(step_s=0)
    seen = []
    for advance in (0, 3, 0, 5):
        L.resume(advance=advance)  # a resume is always accepted: only the clock is looked at
        seen.append(L.state.last_now)
    assert seen == [at(0), at(3), at(3), at(8)]


def test_active_time_is_the_time_between_commands_that_are_not_resumes_and_not_paused() -> None:
    L = Lesson(step_s=0)
    narrate_story(L, advance=10)
    assert (L.state.last_now, L.state.active) == (at(10), timedelta(seconds=10))
    L.pause(advance=5)  # the pause itself ends an active stretch: counted
    assert (L.state.status, L.state.last_now, L.state.active) == (Status.PAUSED, at(15), timedelta(seconds=15))
    L.resume(advance=1000)  # the time across a resume gap is not the lesson's
    assert (L.state.status, L.state.last_now, L.state.active) == (Status.ACTIVE, at(1015), timedelta(seconds=15))
    L.say(M.RE_ENGAGE, "Welcome back!", advance=7)  # counted from the resume
    assert (L.state.last_now, L.state.active) == (at(1022), timedelta(seconds=22))
    assert o.i9_s9_3(L.state, L.log) and o.accounted_active(L.log) == timedelta(seconds=22)


def test_a_resume_without_a_pause_does_not_count_the_time_since_the_last_command() -> None:
    L = Lesson(step_s=0)
    narrate_story(L, advance=10)
    L.resume(advance=600)
    assert L.state.active == timedelta(seconds=10) and L.state.last_now == at(610)


def test_the_paused_time_is_not_counted_for_a_response_either_after_the_resume() -> None:
    L = Lesson(step_s=0).to_question()
    L.pause(advance=3)
    assert isinstance(L.pause(advance=100), Rejection) and L.state.active == timedelta(seconds=3)
    L.resume(advance=500)
    L.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries?", advance=4)
    assert L.state.active == timedelta(seconds=7)


def test_the_close_reports_the_active_seconds_as_of_its_own_command() -> None:
    L = Lesson(step_s=0)
    narrate_story(L, advance=12)
    out = L.end(EndReason.GUARDIAN_STOPPED, advance=30)  # active before the end, plus the time to it
    assert out[0].active_s == 42 and L.state.active == timedelta(seconds=42)


def test_the_state_is_what_the_log_says_after_every_command() -> None:
    L = Lesson(step_s=1)
    narrate_story(L)
    L.pause()
    L.resume()
    L.say(M.RE_ENGAGE, "Welcome back!")
    assert o.ref_fold(L.log) == L.state and o.j2(L.state, L.log)
