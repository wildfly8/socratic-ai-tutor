"""T049, T061, T062: what the service and the jobs do with a refusal or a rejection of the committer, and a plan whose Korean lines are empty
(specs/001-tutoring FR-TUT-1, FR-TUT-10, FAM-D3). Synthetic data only."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.application.inactivity import InactivityJob, JobReport
from socratic_ai_tutor.tutoring.application.ports import CommitResult
from socratic_ai_tutor.tutoring.application.service import StartRefused
from socratic_ai_tutor.tutoring.domain import EndReason, PauseReason
from tests.fixtures.tutoring.world import SCOPE, SESSION, TutoringWorld, lesson


def test_a_start_whose_commit_the_gate_or_the_aggregate_refuses_says_why_and_writes_nothing() -> None:
    world = TutoringWorld()
    world.committer.run = lambda *args: CommitResult(refusal=GateRefusal("no-minutes-left"))  # type: ignore[method-assign]
    assert asyncio.run(world.start()) == StartRefused("no-minutes-left")
    world = TutoringWorld()
    world.committer.run = lambda *args: CommitResult(rejection=Rejection("ill_formed_plan", "three problems"))  # type: ignore[method-assign]
    assert asyncio.run(world.start()) == StartRefused("ill_formed_plan")


def test_the_closer_of_the_family_context_raises_when_a_lesson_could_not_be_ended_and_not_when_it_is_over_or_unknown() -> None:
    world, _ = lesson()
    service = world.service
    service.end = lambda *args: CommitResult(refusal=GateRefusal("unknown-child"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="unknown-child"):
        service.end_session("child-synthetic-1", SESSION, "ConsentRevoked")
    service.end = lambda *args: CommitResult(rejection=Rejection("stale_epoch", "x"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="stale_epoch"):
        service.end_session("child-synthetic-1", SESSION, "ConsentRevoked")
    for code in ("terminal", "unknown_session"):
        service.end = lambda *args, code=code: CommitResult(rejection=Rejection(code, "x"))  # type: ignore[method-assign]
        service.end_session("child-synthetic-1", SESSION, "ConsentRevoked")  # as ended as was asked: nothing to retry


def test_a_command_that_keeps_finding_the_epoch_moved_gives_up_with_what_it_last_got() -> None:
    world, _ = lesson()
    stale = CommitResult(rejection=Rejection("stale_epoch", "x"))
    world.committer.execute = lambda *args: stale  # type: ignore[method-assign]
    assert world.service.pause(SCOPE, SESSION, PauseReason.DISCONNECTED, "d-1") is stale
    assert world.service.end(SCOPE, SESSION, EndReason.GUARDIAN_STOPPED) is stale


def test_the_job_names_the_codes_of_the_commands_that_were_refused_and_forgives_a_lesson_that_ended_meanwhile() -> None:
    world, _ = lesson()
    world.clock.advance(500)
    job = InactivityJob(world.index, world.service, world.clock)
    world.service.pause = lambda *args: CommitResult(rejection=Rejection("not_active", "x"))  # type: ignore[method-assign]
    assert job.run() == JobReport(failed=("not_active",))
    world.service.pause = lambda *args: CommitResult(rejection=Rejection("terminal", "x"))  # type: ignore[method-assign]
    assert job.run() == JobReport()
