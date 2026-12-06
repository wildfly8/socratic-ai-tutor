"""The contract that `outcomes.contracts` offers `001-tutoring` (specs/008-outcomes contracts/ports.md section 1; invariant OUT-P1 S1): `HeldOutPort`, the
only module of this context that another may import, and what any implementation of it must do: it answers with `003`'s claim references, the claims of
the inquiries a learner's lessons must not include or state. The in-memory implementation passes today, and the real one (over PostgreSQL, behind `001`'s
synchronous assembler port) is held to the same checks: add its factory to `FACTORIES`. Synthetic data only."""

from __future__ import annotations

import inspect
import typing
from dataclasses import dataclass

import pytest

from socratic_ai_tutor.curriculum import contracts as curriculum_contracts
from socratic_ai_tutor.outcomes import contracts
from socratic_ai_tutor.outcomes.adapters.memory import InMemoryHeldOut
from socratic_ai_tutor.outcomes.domain.enrollment import EnrollmentStatus
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from tests.integration.outcomes.harness import World, person, run
from tests.integration.outcomes.pilot import A_CLAIMS, B_CLAIMS, WINDOW_DAY, keys
from tests.property.outcomes.strategies import owner


@dataclass(frozen=True)
class StubTx:
    """`family.contracts.Tx` as far as the port sees it: an opaque handle that a caller with a transaction passes along."""

    tx_id: str = "tx-synthetic-1"
    is_open: bool = True


def in_memory(world: World) -> contracts.HeldOutPort:
    return InMemoryHeldOut(world.store)


FACTORIES = [pytest.param(in_memory, id="in-memory")]


def test_the_module_offers_the_port_under_both_names_and_the_curricula_claim_reference() -> None:
    assert contracts.HeldOut is contracts.HeldOutPort
    assert contracts.ClaimRef is curriculum_contracts.ClaimRef
    assert sorted(contracts.__all__) == ["ClaimRef", "HeldOut", "HeldOutPort"]
    assert not hasattr(contracts, "ItemRef")  # the item language of the first design is gone with the leak specifications that carried it


def test_the_port_is_a_synchronous_query_of_a_learner_with_an_optional_transaction_that_answers_with_claim_references() -> None:
    signature = inspect.signature(contracts.HeldOutPort.held_out)
    assert not inspect.iscoroutinefunction(contracts.HeldOutPort.held_out)  # 001's assembler port is synchronous
    assert list(signature.parameters) == ["self", "learner_id", "tx"] and signature.parameters["tx"].default is None
    hints = typing.get_type_hints(contracts.HeldOutPort.held_out)
    assert hints["learner_id"] is str and hints["return"] == frozenset[curriculum_contracts.ClaimRef]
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
        assert port.held_out(person(1)) == frozenset()  # nothing is drafted
        await world.protocol.draft(world.content)
        assert port.held_out(person(1)) == frozenset()  # a draft confines nobody
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        await world.enrollment.open_register()
        assert port.held_out("learner-stranger") == frozenset()  # a learner who is not in the pilot has no held-out claims

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
@pytest.mark.parametrize("factory", FACTORIES)
def test_the_port_gives_the_held_out_set_then_adds_the_taught_set_in_the_delay_window_and_releases_both_when_the_learner_is_done(factory) -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(3)  # learner 1 is taught A and held out of B, learner 2 the other way round
        port = factory(world)
        assert all(isinstance(ref, contracts.ClaimRef) for ref in port.held_out(person(1)))
        assert keys(port.held_out(person(1))) == B_CLAIMS and keys(port.held_out(person(2))) == A_CLAIMS
        assert port.held_out(person(1), StubTx()) == port.held_out(person(1))  # a transaction handle changes nothing for a store that has none
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for(person(1))).status.value == "opened"
        assert keys(port.held_out(person(1))) == A_CLAIMS | B_CLAIMS  # the window: U and T
        assert keys(port.held_out(person(2))) == A_CLAIMS  # another learner's window has not opened
        await world.enrollment.withdraw(person(3), "learner_stopped")
        assert port.held_out(person(3)) == frozenset()  # a learner who left has nothing withheld (OUT-D16)
        assert (await world.enrollment.complete(person(1))).status is EnrollmentStatus.COMPLETED
        assert port.held_out(person(1)) == frozenset()  # the delayed test is done: released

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
        first = port.held_out(person(1))
        assert keys(first) == B_CLAIMS
        world.go_to(WINDOW_DAY)
        await world.window.run_for(person(1))
        second = port.held_out(person(1))
        assert keys(second) == A_CLAIMS | B_CLAIMS and second != first and keys(first) == B_CLAIMS  # the first answer was not changed behind the caller's back
        assert isinstance(second, frozenset)

    run(scenario())
