"""FAC-I2: Fair floor (specs/011-facilitation invariants.md). Property evidence for `ClassSession`.

pt-init: the initial state satisfies J. pt-step: from every state satisfying J, every command leads to a state satisfying J and the
step properties of the text hold. pt-trace: random classes of one to `cap` children; the policy's invitations are checked against the order the text defines and no child is passed over `cap` times.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis.stateful import run_state_machine_as_test

from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import Class, running
from tests.property.facilitation.machine import ClassMachine, check_step, j_step_cases

ID = "FAC-I2"


@pytest.mark.invariant("FAC-I2", "pt-init")
def test_the_initial_state_satisfies_j() -> None:
    assert o.J[ID](Class().s) and o.J[ID](running(3).s)


@pytest.mark.invariant("FAC-I2", "pt-step")
@given(j_step_cases(ID))
def test_every_command_preserves_j_and_the_step_properties(case: tuple) -> None:  # type: ignore[type-arg]
    check_step(ID, *case)


class Machine(ClassMachine):
    CHECKS = (ID,)


@pytest.mark.invariant("FAC-I2", "pt-trace")
def test_random_classes_keep_j_and_the_log_level_readings() -> None:
    run_state_machine_as_test(Machine, settings=settings(max_examples=60, stateful_step_count=40, deadline=None))
