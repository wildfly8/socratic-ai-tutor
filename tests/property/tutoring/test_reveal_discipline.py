"""TUT-I5: Hint-versus-answer discipline (specs/001-tutoring invariants.md; tasks.md T024).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I5 and nothing else (the fields it does not constrain are perturbed: `strategies.WILD`), any command, valid or not, leads to
a state that satisfies J, is decided and answered as the spec says, and keeps the step properties. pt-trace: random commands
from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, grid_j_states, j_states, plans, reaction_paths

# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I5", "pt-init")
@given(plans())
def test_the_initial_state_satisfies_j(plan) -> None:
    js = init_state(plan)
    assert J["TUT-I5"](js.state, js.log)
    assert js.state == o.ref_fold(js.log)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I5", "pt-step")
@given(j_states("TUT-I5"), st.data())
def test_every_command_preserves_j(js, data: st.DataObject) -> None:
    """Every move, every classification and the other commands from the J-state, and one random command."""
    check_all("TUT-I5", js)
    check_step("TUT-I5", js, data.draw(commands(js)))


@pytest.mark.invariant("TUT-I5", "pt-step")
@given(j_states("TUT-I5"), st.data())
def test_a_burst_of_commands_preserves_j(js, data: st.DataObject) -> None:
    """The J-state after a step is a J-state again: commands in a row."""
    for number in range(4):
        js = check_step("TUT-I5", js, data.draw(commands(js, fresh=f"b{number}-")))


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestDisciplineTrace = trace_case("TUT-I5", "DisciplineTrace")
TestDisciplineTrace = pytest.mark.invariant("TUT-I5", "pt-trace")(TestDisciplineTrace)


# --- pt-step over the full grid hint × redirects × frus × classification --------------------------------------------------------

@pytest.mark.invariant("TUT-I5", "pt-step")
@given(grid_j_states(), st.data())
def test_every_point_of_the_grid_with_every_answer_preserves_j(js, data) -> None:
    check_all("TUT-I5", js)


def test_the_grid_has_every_point_a_history_can_reach() -> None:
    paths = reaction_paths(3, 2, 3)
    assert (3, 2, 2) in paths and (0, 0, 0) in paths and (3, 0, 0) in paths and (0, 2, 2) in paths
    assert all(frus < 3 for _, _, frus in paths) and all(0 <= h <= 3 and 0 <= r <= 2 for h, r, _ in paths)
    assert (1, 0, 3) not in paths and (0, 0, 1) not in paths  # a frustration with no reaction behind it, or past the threshold
