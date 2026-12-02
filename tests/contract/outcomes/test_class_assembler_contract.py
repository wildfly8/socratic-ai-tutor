"""The contract that `011-facilitation`'s class assembly must honour for OUT-P1 S5 (specs/008-outcomes invariants.md, contracts/ports.md): it reads
`held_out_for_class(roster)` in the class's start transaction, plans only a plan whose words are outside the union, freezes the union into the class as
`heldOut`, conceals it from every utterance, and offers a late joiner the running activity only if their held-out words are not among its words.
`011`'s real assembler does not use `008` yet; the reference class assembler of `tests/integration/outcomes/class_fakes.py` passes, and so must the real
one: add its factory to `FACTORIES`."""

from __future__ import annotations

import pytest

from tests.integration.outcomes.class_fakes import ClassPilot, ReferenceClassAssembler
from tests.integration.outcomes.harness import World, child, run

ALL = [f"w-{n:02d}" for n in range(8)]  # A: 0-2, B: 3-5, C: 6-7
A_IDS, B_IDS, C_IDS = frozenset(ALL[:3]), frozenset(ALL[3:6]), frozenset(ALL[6:])
PLANS = {"plan-a": A_IDS, "plan-b": B_IDS, "plan-c": C_IDS}


def reference(world: World) -> ReferenceClassAssembler:
    return ClassPilot(world).assembler


FACTORIES = [pytest.param(reference, id="reference-class-assembler")]


async def prepared(factory):  # type: ignore[no-untyped-def]
    world = World()
    await world.lock()
    await world.enroll_cohort(2)  # child 1 is taught A and held out of B; child 2 the other way round
    pilot = ClassPilot(world)
    await pilot.lock()
    return world, pilot.assembler if factory is reference else factory(world)


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_plan_is_outside_the_union_and_the_class_freezes_it(factory) -> None:
    async def scenario() -> None:
        _, assembler = await prepared(factory)
        one = await assembler.start("k1", [child(1)], None, PLANS)
        assert one.plan_id == "plan-a" and one.held_out == B_IDS
        both = await assembler.start("k2", [child(1), child(2)], None, PLANS)
        assert both.plan_id == "plan-c" and both.held_out == A_IDS | B_IDS  # the union, whichever child comes first
        arm = await assembler.start("k3", [], "B", PLANS)
        assert arm.plan_id == "plan-b" and arm.held_out == A_IDS  # the other arm is the teacher's
        assert await assembler.start("k4", [child(1), child(2)], "A", {"plan-a": A_IDS, "plan-b": B_IDS}) is None  # no plan is safe: no class

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_concealment_never_lets_a_held_out_word_be_said_and_a_late_joiner_is_checked(factory) -> None:
    async def scenario() -> None:
        _, assembler = await prepared(factory)
        lesson = await assembler.start("k1", [child(1)], None, PLANS)
        for word in ALL:
            assert assembler.say(lesson, [word]) is (word not in B_IDS)
        assert await assembler.join(lesson, child(2)) is False  # child 2 is held out of A, the activity's words
        assert await assembler.join(lesson, "child-stranger") is True
        assert lesson.stayed_with_teacher == [child(2)] and lesson.held_out == B_IDS

    run(scenario())
