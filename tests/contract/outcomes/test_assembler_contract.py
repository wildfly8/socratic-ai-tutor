"""The contract that `001-tutoring`'s lesson assembler must honour for OUT-P1 (specs/008-outcomes invariants.md S1, S2): it reads the held-out set from
`HeldOutPort` in the lesson's start transaction, plans only claims outside it, freezes it into the session (the `held_out_refs` of `SessionStarted@v2`),
and its concealment never lets a held-out claim be stated. The claims are `003`'s, compared by inquiry id and claim id. The reference assembler of
`tests/integration/outcomes/fakes.py` passes these checks, and so must `001`'s real one: add its factory to `FACTORIES`."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.outcomes.application.window_job import WindowStatus
from tests.integration.outcomes.fakes import ReferenceAssembler
from tests.integration.outcomes.harness import World, person, run
from tests.integration.outcomes.pilot import A_CLAIMS, B_CLAIMS, C_CLAIMS
from tests.property.outcomes.strategies import ALL_CLAIMS, at


def reference(world: World) -> ReferenceAssembler:
    return ReferenceAssembler(world.store, world.held_out, world.tutoring, world.clock)


FACTORIES = [pytest.param(reference, id="reference-assembler")]


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_plan_leaves_out_the_held_out_set_and_the_lesson_freezes_it(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(2)  # learner 1 is taught A and held out of B; learner 2 the other way round
        assembler = factory(world)
        first, second = await assembler.start(person(1), ALL_CLAIMS), await assembler.start(person(2), ALL_CLAIMS)
        assert set(first.planned) == A_CLAIMS | C_CLAIMS and first.held_out == B_CLAIMS
        assert set(second.planned) == B_CLAIMS | C_CLAIMS and second.held_out == A_CLAIMS
        stranger = await assembler.start("learner-not-in-the-pilot", ALL_CLAIMS)  # nobody is held out of anything
        assert set(stranger.planned) == set(ALL_CLAIMS) and stranger.held_out == frozenset()

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_concealment_never_lets_a_held_out_claim_be_stated_and_lets_every_other_through(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        assembler = factory(world)
        lesson = await assembler.start(person(1), ALL_CLAIMS)
        for claim in ALL_CLAIMS:
            assert assembler.say(lesson, f"a sentence about {claim.label}", [claim]) is (claim not in B_CLAIMS)
        assert not set(lesson.said) & B_CLAIMS and set(lesson.said) == A_CLAIMS | C_CLAIMS
        spoiled = [ALL_CLAIMS[0], ALL_CLAIMS[4]]  # one of A, which may be said, and one of B, which may not
        assert assembler.say(lesson, "two claims at once", spoiled) is False  # one held-out claim spoils the utterance
        assert ALL_CLAIMS[0] not in lesson.said[len(A_CLAIMS | C_CLAIMS):]

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_assembler_reads_the_set_at_every_start_and_a_lesson_keeps_the_set_it_started_with(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        assembler = factory(world)
        before = await assembler.start(person(1), ALL_CLAIMS)
        world.tutoring.close(before.fact.session_id)
        world.go_to(at(days=21))
        world.clock.advance(1)
        assert (await world.window.run_for(person(1))).status is WindowStatus.OPENED
        world.clock.advance(1)
        during = await assembler.start(person(1), ALL_CLAIMS)
        assert set(during.planned) == C_CLAIMS and during.held_out == A_CLAIMS | B_CLAIMS  # the set as it stands now, not as it stood at the first lesson
        assert before.held_out == B_CLAIMS  # the earlier lesson keeps the set it was started with
        world.tutoring.close(during.fact.session_id)
        world.go_to(at(days=29))
        await world.enrollment.complete(person(1))
        world.clock.advance(1)
        after = await assembler.start(person(1), ALL_CLAIMS)
        assert set(after.planned) == set(ALL_CLAIMS) and after.held_out == frozenset()  # released when the delayed test is complete

    run(scenario())
