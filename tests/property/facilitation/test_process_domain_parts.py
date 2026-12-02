"""FAC-P1, FAC-P2 and FAC-P4: the domain halves (specs/011-facilitation invariants.md). `ClassSession` is where each process
invariant is enforced as a guard: P1 the verdict and the pending safe response, P2 the armed deadline, the non-empty envelope and the
productive `Tick`, P4 `ResumeClass`, the fencing and the log as the only truth. The runner, the store, the gateway and the console
(the rest of each invariant) are a later pass.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis.stateful import run_state_machine_as_test

from arkacademy.facilitation.domain import resume
from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import Class, running
from tests.property.facilitation.machine import ClassMachine, check_step, j_step_cases


def _init(invariant: str) -> None:
    assert o.JP[invariant](Class().s) and o.JP[invariant](running(3).s)


@pytest.mark.invariant("FAC-P1", "pt-init")
def test_p1_nothing_has_been_spoken_in_the_initial_state() -> None:
    _init("FAC-P1")
    assert not any(type(e).__name__ == "MoveCommitted" for e in Class().log)


@pytest.mark.invariant("FAC-P2", "pt-init")
def test_p2_the_initial_state_has_nothing_to_arm_before_the_start_and_arms_the_start() -> None:
    _init("FAC-P2")
    assert all(r.deadline is not None for r in running(2).s.rooms.values())
    assert all(r.deadline is None for r in Class().s.rooms.values())


@pytest.mark.invariant("FAC-P4", "pt-init")
def test_p4_a_class_that_has_not_started_has_nothing_to_recover() -> None:
    _init("FAC-P4")
    assert resume(Class().s).rooms["main"].floor.kind.value == "Free"


@pytest.mark.invariant("FAC-P1", "pt-step")
@given(j_step_cases("FAC-P1"))
def test_p1_any_command_commits_only_texts_a_valid_verdict_is_bound_to(case: tuple) -> None:  # type: ignore[type-arg]
    check_step("FAC-P1", *case)


@pytest.mark.invariant("FAC-P2", "pt-step")
@given(j_step_cases("FAC-P2"))
def test_p2_any_command_leaves_every_live_room_armed_and_a_due_timer_productive(case: tuple) -> None:  # type: ignore[type-arg]
    check_step("FAC-P2", *case)


@pytest.mark.invariant("FAC-P4", "pt-step")
@given(j_step_cases("FAC-P4"))
def test_p4_a_resume_fences_resets_floors_and_keeps_what_the_log_says(case: tuple) -> None:  # type: ignore[type-arg]
    check_step("FAC-P4", *case)


def _machine(invariant: str) -> type[ClassMachine]:
    class Machine(ClassMachine):
        CHECKS = (invariant,)

    return Machine


@pytest.mark.invariant("FAC-P1", "pt-trace")
def test_p1_random_classes_commit_only_guarded_texts() -> None:
    run_state_machine_as_test(_machine("FAC-P1"), settings=settings(max_examples=50, stateful_step_count=40, deadline=None))


@pytest.mark.invariant("FAC-P2", "pt-trace")
def test_p2_random_classes_never_leave_a_live_room_without_a_timer() -> None:
    run_state_machine_as_test(_machine("FAC-P2"), settings=settings(max_examples=50, stateful_step_count=40, deadline=None))


@pytest.mark.invariant("FAC-P4", "pt-trace")
def test_p4_random_classes_resume_from_the_log_alone() -> None:
    run_state_machine_as_test(_machine("FAC-P4"), settings=settings(max_examples=50, stateful_step_count=40, deadline=None))
