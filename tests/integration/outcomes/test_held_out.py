"""OUT-P1 through the application layer: the held-out service and the delay-window job with `001`'s reference assembler, a full simulated pilot
for four learners, and the races between a lesson's start and the window (specs/008-outcomes invariants.md, Integration). In-memory store
here; `test_postgres_pilot.py` runs the same schedule against PostgreSQL."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.outcomes.application.window_job import WindowStatus
from tests.integration.outcomes.fakes import Lesson
from tests.integration.outcomes.harness import World, person, run
from tests.integration.outcomes.pilot import A_CLAIMS, B_CLAIMS, C_CLAIMS, WINDOW_DAY, keys, simulated_pilot, teach
from tests.property.outcomes.strategies import ALL_CLAIMS

# --- the held-out set at each boundary, through the service ------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_service_gives_the_held_out_set_at_each_boundary_and_nothing_to_a_stranger() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(2)  # learner 1 is taught A, learner 2 is taught B
        assert keys(await world.held_out.held_out(person(1))) == B_CLAIMS and keys(await world.held_out.held_out(person(2))) == A_CLAIMS
        assert keys(world.sync_held_out.held_out(person(1))) == B_CLAIMS  # the synchronous port that `001`'s assembler calls
        assert await world.held_out.held_out("learner-stranger") == frozenset() == world.sync_held_out.held_out("learner-stranger")
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for(person(1))).status is WindowStatus.OPENED
        assert keys(await world.held_out.held_out(person(1))) == A_CLAIMS | B_CLAIMS  # the taught and the held-out claims, in the delay window
        assert keys(await world.held_out.held_out(person(2))) == A_CLAIMS  # the other learner's window is not open yet
        assert keys(world.sync_held_out.held_out(person(1))) == A_CLAIMS | B_CLAIMS

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_nothing_is_cached_between_one_lesson_and_the_next() -> None:
    """The counterexample to induction: a held-out set cached at the first lesson lacks the taught claims when the window opens."""
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        before = await teach(world, person(1))
        assert not (set(before.planned) & B_CLAIMS) and not (set(before.said) & B_CLAIMS)
        world.tutoring.close(before.fact.session_id)
        world.go_to(WINDOW_DAY)
        await world.window.run_for(person(1))
        during = await teach(world, person(1))
        assert set(during.planned) == C_CLAIMS and set(during.said) == C_CLAIMS  # the window: the claims of set C only
        assert during.held_out == A_CLAIMS | B_CLAIMS

    run(scenario())


# --- the delay-window job -------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_window_opens_only_after_the_open_lessons_that_could_say_a_taught_claim_are_ended() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        paused_with_taught = await teach(world, person(1))  # still open: a paused lesson from the last day of teaching
        closed = await teach(world, person(1))
        world.tutoring.close(closed.fact.session_id)
        only_c = await world.assembler.start(person(1), list(ALL_CLAIMS[6:]))  # a lesson of set C is not safe either: it conceals only the held-out claims
        world.go_to(WINDOW_DAY)
        result = await world.window.run_for(person(1))
        assert result.status is WindowStatus.OPENED
        assert set(result.ended) == {paused_with_taught.fact.session_id, only_c.fact.session_id}
        assert world.tutoring.open_lessons(person(1)) == []
        assert world.tutoring.ended_by_protocol == list(result.ended)  # each was ended once, in the order the job took them
        assert (await world.register()).of(person(1)).window_opened_at == world.clock.now()

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_job_over_every_learner_does_nothing_before_a_register_exists_and_skips_the_learners_who_left() -> None:
    async def scenario() -> None:
        world = World()
        assert await world.window.run_all() == ()
        await world.lock()
        await world.enroll_cohort(2)
        await world.enrollment.withdraw(person(2), "learner_stopped")
        world.go_to(WINDOW_DAY)
        results = await world.window.run_all()
        assert [(r.learner_id, r.status) for r in results] == [(person(1), WindowStatus.OPENED)]
        assert (await world.register()).of(person(2)).window_opened_at is None  # a learner who left has no window

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_lesson_that_cannot_be_ended_keeps_the_window_shut_and_a_second_run_repairs_it() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        stuck = await teach(world, person(1))
        world.go_to(WINDOW_DAY)
        world.tutoring.fail_ending.add(stuck.fact.session_id)
        blocked = await world.window.run_for(person(1))
        assert blocked.status is WindowStatus.BLOCKED and blocked.blocked_by == (stuck.fact.session_id,) and blocked.ended == ()
        assert (await world.register()).of(person(1)).window_opened_at is None
        assert keys(await world.held_out.held_out(person(1))) == B_CLAIMS  # still only the held-out claims: the window is not open
        world.tutoring.fail_ending.clear()
        repaired = await world.window.run_for(person(1))
        assert repaired.status is WindowStatus.OPENED and repaired.ended == (stuck.fact.session_id,)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_job_is_idempotent_waits_for_its_day_and_skips_learners_who_are_not_active() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(3)
        await world.enrollment.withdraw(person(3), "learner_stopped")
        assert (await world.window.run_for(person(1))).status is WindowStatus.SKIPPED  # before the window's day
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for("learner-stranger")).status is WindowStatus.SKIPPED
        assert (await world.window.run_for(person(3))).status is WindowStatus.SKIPPED
        assert (await world.window.run_for(person(1))).status is WindowStatus.OPENED
        first = (await world.register()).of(person(1)).window_opened_at
        world.clock.advance(3600)
        assert (await world.window.run_for(person(1))).status is WindowStatus.ALREADY_OPEN
        assert (await world.register()).of(person(1)).window_opened_at == first
        results = await world.window.run_all()
        assert [(r.learner_id, r.status) for r in results] == [(person(1), WindowStatus.ALREADY_OPEN), (person(2), WindowStatus.OPENED)]

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_crash_between_ending_the_lessons_and_opening_the_window_is_repaired_by_running_again() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        lessons = [await teach(world, person(1)) for _ in range(3)]
        world.go_to(WINDOW_DAY)
        original = world.tutoring.end_session
        calls = {"n": 0}

        async def crashing(session_id: str):
            result = await original(session_id)
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("the worker was killed")
            return result

        world.tutoring.end_session = crashing
        with pytest.raises(RuntimeError):
            await world.window.run_for(person(1))
        assert (await world.register()).of(person(1)).window_opened_at is None  # nothing opened: the transaction rolled back
        assert len(world.tutoring.open_lessons(person(1))) == 1  # two were ended, one is still open
        world.tutoring.end_session = original
        again = await world.window.run_for(person(1))
        assert again.status is WindowStatus.OPENED and len(again.ended) == 1
        assert world.tutoring.open_lessons(person(1)) == [] and len(lessons) == 3

    run(scenario())


# --- races between a lesson's start and the window ------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("lesson_first", [True, False])
def test_a_lesson_starting_as_the_window_opens_is_either_ended_by_the_job_or_concealed(lesson_first: bool) -> None:
    """Whichever of the two commits first, no open lesson carries a taught claim into the window (S1, S3): the start holds the learner's lock
    shared from its read of the held-out set to its commit, the job holds it exclusively from before it lists the open lessons."""
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        world.go_to(WINDOW_DAY)
        original = world.held_out.held_out_in

        async def slow_read(tx, learner_id):
            found = await original(tx, learner_id)
            await asyncio.sleep(0.05)  # the lesson's start transaction stays open a while after its read
            return found

        world.held_out.held_out_in = slow_read
        started: list[Lesson] = []

        async def start() -> None:
            await asyncio.sleep(0 if lesson_first else 0.02)
            started.append(await world.assembler.start(person(1), ALL_CLAIMS))

        async def job() -> None:
            await asyncio.sleep(0.02 if lesson_first else 0)
            await world.window.run_for(person(1))

        await asyncio.gather(start(), job())
        enrollment = (await world.register()).of(person(1))
        assert enrollment.window_opened_at is not None
        lesson = started[0]
        for open_lesson in world.tutoring.open_lessons(person(1)):
            assert open_lesson.held_out >= A_CLAIMS  # every lesson still open conceals all the taught claims
        assert not (set(lesson.planned) & A_CLAIMS) or lesson.fact.closed_at is not None  # a lesson with a taught claim in its plan was ended
        if lesson_first:
            assert lesson.fact.closed_at is not None  # it started with the taught claims allowed; the job found it and ended it
        else:
            assert set(lesson.planned) == C_CLAIMS and lesson.held_out == A_CLAIMS | B_CLAIMS

    run(scenario())


# --- a simulated pilot for four learners -----------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_simulated_pilot_schedule_for_four_learners_never_lets_a_held_out_claim_into_a_plan_or_an_utterance() -> None:
    run(simulated_pilot(World()))
