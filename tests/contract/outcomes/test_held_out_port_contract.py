"""The contract that `outcomes.contracts` offers `001-tutoring` (specs/008-outcomes contracts/ports.md section 1; invariant OUT-P1 S1): `HeldOutPort`, the
only module of this context that another may import, and what any implementation of it must do. The in-memory implementation passes today, and the
real one (over PostgreSQL, behind `001`'s synchronous assembler port) is held to the same checks: add its factory to `FACTORIES`. Synthetic data only."""

from __future__ import annotations

import inspect
import typing
from dataclasses import dataclass

import pytest

from arkacademy.curriculum import contracts as curriculum_contracts
from arkacademy.outcomes import contracts
from arkacademy.outcomes.adapters.memory import InMemoryHeldOut
from arkacademy.outcomes.domain.enrollment import EnrollmentStatus
from arkacademy.outcomes.domain.owner import OwnerAction
from tests.integration.outcomes.harness import World, child, run
from tests.integration.outcomes.pilot import A_IDS, B_IDS, WINDOW_DAY, ids
from tests.property.outcomes.strategies import owner


@dataclass(frozen=True)
class StubTx:
    """`family.contracts.Tx` as far as the port sees it: an opaque handle that a caller with a transaction passes along."""

    tx_id: str = "tx-synthetic-1"
    is_open: bool = True


def in_memory(world: World) -> contracts.HeldOutPort:
    return InMemoryHeldOut(world.store)


FACTORIES = [pytest.param(in_memory, id="in-memory")]


def test_the_module_offers_the_port_under_both_names_and_the_curricula_item_reference() -> None:
    assert contracts.HeldOut is contracts.HeldOutPort
    assert contracts.ItemRef is curriculum_contracts.ItemRef
    assert sorted(contracts.__all__) == ["HeldOut", "HeldOutPort", "ItemRef"]


def test_the_port_is_a_synchronous_query_of_a_learner_with_an_optional_transaction_that_answers_with_item_references() -> None:
    signature = inspect.signature(contracts.HeldOutPort.held_out)
    assert not inspect.iscoroutinefunction(contracts.HeldOutPort.held_out)  # 001's assembler port is synchronous
    assert list(signature.parameters) == ["self", "learner_id", "tx"] and signature.parameters["tx"].default is None
    hints = typing.get_type_hints(contracts.HeldOutPort.held_out)
    assert hints["learner_id"] is str and hints["return"] == frozenset[curriculum_contracts.ItemRef]
    assert signature.parameters["learner_id"].default is inspect.Parameter.empty  # the learner is required


@pytest.mark.parametrize("factory", FACTORIES)
def test_an_implementation_has_the_ports_shape(factory) -> None:
    port = factory(World())
    expected = inspect.signature(contracts.HeldOutPort.held_out)
    given = inspect.signature(port.held_out)
    assert list(given.parameters) == list(expected.parameters)[1:]  # the same names, in the same order, without `self`
    assert given.parameters["tx"].default is None and not inspect.iscoroutinefunction(port.held_out)


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_port_is_empty_for_everyone_while_the_protocol_is_not_locked_and_for_a_learner_who_is_not_enrolled(factory) -> None:
    async def scenario() -> None:
        world = World()
        port = factory(world)
        assert port.held_out(child(1)) == frozenset()  # nothing is drafted
        await world.protocol.draft(world.content)
        assert port.held_out(child(1)) == frozenset()  # a draft confines nobody
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        await world.enrollment.open_register()
        assert port.held_out("child-stranger") == frozenset()  # a learner who is not in the pilot has no held-out words

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_port_gives_the_held_out_set_then_adds_the_taught_set_in_the_delay_window_and_releases_both_when_the_child_is_done(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(3)  # child 1 is taught A and held out of B, child 2 the other way round
        port = factory(world)
        assert all(isinstance(ref, contracts.ItemRef) for ref in port.held_out(child(1)))
        assert ids(port.held_out(child(1))) == B_IDS and ids(port.held_out(child(2))) == A_IDS
        assert port.held_out(child(1), StubTx()) == port.held_out(child(1))  # a transaction handle changes nothing for a store that has none
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for(child(1))).status.value == "opened"
        assert ids(port.held_out(child(1))) == A_IDS | B_IDS  # the window: U and T
        assert ids(port.held_out(child(2))) == A_IDS  # another child's window has not opened
        await world.enrollment.withdraw(child(3), "guardian")
        assert port.held_out(child(3)) == frozenset()  # a child who left has nothing withheld (OUT-D16)
        assert (await world.enrollment.complete(child(1))).status is EnrollmentStatus.COMPLETED
        assert port.held_out(child(1)) == frozenset()  # the delayed test is done: released

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_port_caches_nothing_so_a_set_read_before_the_window_is_not_the_set_read_after_it(factory) -> None:
    """The counterexample to induction of OUT-P1: an implementation that remembers the set of the first read lacks T when the window opens."""
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        port = factory(world)
        first = port.held_out(child(1))
        assert ids(first) == B_IDS
        world.go_to(WINDOW_DAY)
        await world.window.run_for(child(1))
        second = port.held_out(child(1))
        assert ids(second) == A_IDS | B_IDS and second != first and ids(first) == B_IDS  # the first answer was not changed behind the caller's back
        assert isinstance(second, frozenset)

    run(scenario())


# --- the class extension (OUT-2026-12-02, OUT-P1 S5, OUT-D31) --------------------------------------------------------------------------


def test_the_class_query_is_synchronous_takes_a_roster_an_optional_arm_and_an_optional_transaction() -> None:
    signature = inspect.signature(contracts.HeldOutPort.held_out_for_class)
    assert not inspect.iscoroutinefunction(contracts.HeldOutPort.held_out_for_class)
    assert list(signature.parameters) == ["self", "roster", "arm", "tx"]
    assert signature.parameters["arm"].default is None and signature.parameters["tx"].default is None
    assert signature.parameters["roster"].default is inspect.Parameter.empty
    assert typing.get_type_hints(contracts.HeldOutPort.held_out_for_class)["return"] == frozenset[curriculum_contracts.ItemRef]


@pytest.mark.parametrize("factory", FACTORIES)
def test_an_implementation_has_the_class_querys_shape(factory) -> None:
    port = factory(World())
    expected = inspect.signature(contracts.HeldOutPort.held_out_for_class)
    given = inspect.signature(port.held_out_for_class)
    assert list(given.parameters) == list(expected.parameters)[1:] and not inspect.iscoroutinefunction(port.held_out_for_class)


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_class_set_is_the_union_over_the_roster_empty_for_nobody_and_never_cached(factory) -> None:
    async def scenario() -> None:
        from tests.integration.outcomes.class_fakes import ClassPilot

        world = World()
        port = factory(world)
        assert port.held_out_for_class([child(1)]) == frozenset() and port.held_out_for_class([], "A") == frozenset()  # nothing is drafted
        await world.lock()
        await world.enroll_cohort(3)  # child 1 is taught A and held out of B, child 2 the other way round
        assert port.held_out_for_class([]) == frozenset() and port.held_out_for_class(["child-stranger"]) == frozenset()
        assert port.held_out_for_class([], "A") == frozenset()  # the class pilot's protocol is not locked: no other arm yet
        assert ids(port.held_out_for_class([child(1)])) == B_IDS and ids(port.held_out_for_class([child(2), child(1)], None, StubTx())) == A_IDS | B_IDS
        await ClassPilot(world).lock()
        assert ids(port.held_out_for_class([], "A")) == B_IDS and ids(port.held_out_for_class([child(2)], "A")) == A_IDS | B_IDS
        first = port.held_out_for_class([child(1)])
        world.go_to(WINDOW_DAY)
        await world.window.run_for(child(1))
        assert ids(port.held_out_for_class([child(1)])) == A_IDS | B_IDS and ids(first) == B_IDS  # the roster's sets as they stand now
        await world.enrollment.withdraw(child(2), "guardian")
        assert port.held_out_for_class([child(2)]) == frozenset()

    run(scenario())
