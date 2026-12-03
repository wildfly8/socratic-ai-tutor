"""The contract that `001-tutoring`'s lesson assembler must honour for OUT-P1 (specs/008-outcomes invariants.md S1, S2): it reads the held-out set from
`HeldOutPort` in the lesson's start transaction, plans only words outside it, freezes it into the session as `heldOut`, and its concealment never
lets a held-out word be said. `001`'s real assembler does not exist yet; the reference assembler of `tests/integration/outcomes/fakes.py` passes
these checks, and so must the real one: add its factory to `FACTORIES`."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.outcomes.application.window_job import WindowStatus
from tests.integration.outcomes.fakes import ReferenceAssembler
from tests.integration.outcomes.harness import World, child, run
from tests.property.outcomes.strategies import at

ALL = [f"w-{n:02d}" for n in range(8)]  # A: 0-2, B: 3-5, C: 6-7
A_IDS, B_IDS, C_IDS = set(ALL[:3]), set(ALL[3:6]), set(ALL[6:])


def reference(world: World) -> ReferenceAssembler:
    return ReferenceAssembler(world.store, world.held_out, world.tutoring, world.clock)


FACTORIES = [pytest.param(reference, id="reference-assembler")]


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_plan_leaves_out_the_held_out_set_and_the_lesson_freezes_it(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(2)  # child 1 is taught A and held out of B; child 2 the other way round
        assembler = factory(world)
        first, second = await assembler.start(child(1), ALL), await assembler.start(child(2), ALL)
        assert set(first.planned) == A_IDS | C_IDS and first.held_out == B_IDS
        assert set(second.planned) == B_IDS | C_IDS and second.held_out == A_IDS
        stranger = await assembler.start("child-not-in-the-pilot", ALL)  # nobody is held out of anything
        assert set(stranger.planned) == set(ALL) and stranger.held_out == frozenset()

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_concealment_never_lets_a_held_out_word_be_said_and_lets_every_other_through(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        assembler = factory(world)
        lesson = await assembler.start(child(1), ALL)
        for word in ALL:
            assert assembler.say(lesson, f"a sentence with {word}", [word]) is (word not in B_IDS)
        assert not set(lesson.said) & B_IDS and set(lesson.said) == A_IDS | C_IDS
        assert assembler.say(lesson, "two words at once", ["w-00", "w-04"]) is False  # one held-out word spoils the utterance
        assert "w-00" not in lesson.said[len(A_IDS | C_IDS):]

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_assembler_reads_the_set_at_every_start_and_a_lesson_keeps_the_set_it_started_with(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        assembler = factory(world)
        before = await assembler.start(child(1), ALL)
        world.tutoring.close(before.fact.session_id)
        world.go_to(at(days=21))
        world.clock.advance(1)
        assert (await world.window.run_for(child(1))).status is WindowStatus.OPENED
        world.clock.advance(1)
        during = await assembler.start(child(1), ALL)
        assert set(during.planned) == C_IDS and during.held_out == A_IDS | B_IDS  # the set as it stands now, not as it stood at the first lesson
        assert before.held_out == B_IDS  # the earlier lesson keeps the set it was started with
        world.tutoring.close(during.fact.session_id)
        world.go_to(at(days=29))
        await world.enrollment.complete(child(1))
        world.clock.advance(1)
        after = await assembler.start(child(1), ALL)
        assert set(after.planned) == set(ALL) and after.held_out == frozenset()  # released when the delayed test is complete

    run(scenario())
