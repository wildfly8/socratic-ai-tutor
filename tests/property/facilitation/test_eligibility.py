"""FAC-I1: eligibility (specs/011-facilitation invariants.md). Property evidence for `ClassSession`.

pt-init: the initial state satisfies J. pt-step: from every state satisfying J, every command leads to a state satisfying J and every
event that addresses or credits a child had that child eligible in the state before it. pt-trace: random classes with joins, consent
changes, children leaving and returning; every addressing event is checked against the facets rebuilt from the log.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis.stateful import run_state_machine_as_test

from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import Class, running
from tests.property.facilitation.machine import ClassMachine, check_step, j_step_cases

ID = "FAC-I1"


@pytest.mark.invariant("FAC-I1", "pt-init")
def test_the_initial_state_satisfies_j() -> None:
    c = Class()
    assert o.j1(c.s) and c.s.participants == {} and all(r.floor.kind.value == "Free" for r in c.s.rooms.values())
    assert o.j1(running(3).s)


@pytest.mark.invariant("FAC-I1", "pt-step")
@given(j_step_cases(ID))
def test_every_command_preserves_j_and_addresses_only_eligible_children(case: tuple) -> None:  # type: ignore[type-arg]
    check_step(ID, *case)


class EligibilityMachine(ClassMachine):
    CHECKS = (ID,)


@pytest.mark.invariant("FAC-I1", "pt-trace")
def test_random_classes_address_and_credit_only_eligible_children() -> None:
    run_state_machine_as_test(EligibilityMachine, settings=settings(max_examples=60, stateful_step_count=40, deadline=None))
