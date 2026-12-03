"""T062, T063: the job that pauses a lesson nobody is in and abandons one that stays paused, and the retention of the turn graph's
checkpoints (specs/001-tutoring FR-TUT-10, FR-TUT-11, TUT-D14, TUT-D17). Synthetic words only."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.tutoring.application.inactivity import InactivityConfig, InactivityJob, JobReport, delete_closed_checkpoints
from socratic_ai_tutor.tutoring.domain import EndReason, PauseReason, Status, rehydrate
from tests.fixtures.tutoring.world import SCOPE, SESSION, TutoringWorld, events, lesson, names, say


def state(world: TutoringWorld):  # type: ignore[no-untyped-def]
    return rehydrate(s.event for s in events(world))


def job(world: TutoringWorld, **config: int) -> InactivityJob:
    return InactivityJob(world.index, world.service, world.clock, InactivityConfig(**config) if config else None)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_lesson_with_no_event_for_two_minutes_is_paused_and_one_that_is_not_idle_is_left_alone() -> None:
    world, _ = lesson()
    world.clock.advance(119)
    assert job(world).run() == JobReport()  # not yet
    world.clock.advance(2)
    assert job(world).run() == JobReport(paused=1) and names(world)[-1] == "Paused" and state(world).status is Status.PAUSED
    assert job(world).run() == JobReport()  # the lesson is paused: nothing more to do, and a second run is a no-op


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_pause_is_one_command_however_often_the_job_runs_for_one_silence() -> None:
    world, _ = lesson()
    world.clock.advance(200)
    first = job(world)
    assert first.run().paused == 1
    other = job(world)  # a second worker with the same view of the index
    assert other.run() == JobReport()
    assert names(world).count("Paused") == 1


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_lesson_paused_for_seven_days_is_abandoned_and_gives_back_its_lease() -> None:
    world, _ = lesson()
    world.service.pause(SCOPE, SESSION, PauseReason.DISCONNECTED, "disconnected-1")
    world.clock.advance(7 * 24 * 3600 - 1)
    assert job(world).run() == JobReport()
    world.clock.advance(2)
    assert job(world).run() == JobReport(ended=1)
    closed = state(world)
    assert closed.status is Status.ENDED and closed.end_reason is EndReason.ABANDONED  # type: ignore[union-attr]
    assert world.gate.gate("child-synthetic-1").lease is None  # the close released it (FAM-D3)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_command_the_gate_refuses_is_reported_by_its_code_and_does_not_stop_the_job() -> None:
    world, _ = lesson()
    world.clock.advance(500)
    world.gate.revoke_consent("child-synthetic-1")
    report = job(world).run()
    assert report == JobReport(failed=("consent-not-granted",)) and state(world).status is Status.ACTIVE


def test_the_periods_of_the_job_are_positive() -> None:
    for bad in ({"pause_after_idle_s": 0}, {"abandon_after_s": -1}, {"keep_checkpoint_s": 0}):
        with pytest.raises(ValueError):
            InactivityConfig(**bad)


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_checkpoint_of_a_closed_lesson_is_deleted_a_day_later_and_never_before() -> None:
    world, runner = lesson()
    say(runner, 1, "I want to stop")
    assert world.checkpoints.load(SCOPE, SESSION) is not None
    world.clock.advance(24 * 3600 - 1)
    assert delete_closed_checkpoints(world.index, world.checkpoints, world.clock) == 0
    world.clock.advance(2)
    assert delete_closed_checkpoints(world.index, world.checkpoints, world.clock) == 1
    assert world.checkpoints.load(SCOPE, SESSION) is None
    assert delete_closed_checkpoints(world.index, world.checkpoints, world.clock) == 0  # once


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_checkpoint_of_a_lesson_that_is_not_over_is_kept() -> None:
    world, _ = lesson()
    world.clock.advance(10 * 24 * 3600)
    assert delete_closed_checkpoints(world.index, world.checkpoints, world.clock) == 0
    assert world.checkpoints.load(SCOPE, SESSION) is not None
    config = InactivityConfig(keep_checkpoint_s=3600)
    assert timedelta(seconds=config.keep_checkpoint_s) == timedelta(hours=1)
