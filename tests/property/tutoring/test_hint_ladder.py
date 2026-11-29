"""TUT-I4: Hint ladder (specs/001-tutoring invariants.md; tasks.md T023).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I4 and nothing else (the fields it does not constrain are perturbed: `strategies.WILD`), any command, valid or not, leads to
a state that satisfies J, is decided and answered as the spec says, and keeps the step properties. pt-trace: random commands
from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, grid_j_states, j_states, plans

# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I4", "pt-init")
@given(plans())
def test_the_initial_state_satisfies_j(plan) -> None:
    js = init_state(plan)
    assert J["TUT-I4"](js.state, js.log)
    assert js.state == o.ref_fold(js.log)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I4", "pt-step")
@given(j_states("TUT-I4"), st.data())
def test_every_command_preserves_j(js, data: st.DataObject) -> None:
    """Every move, every classification and the other commands from the J-state, and one random command."""
    check_all("TUT-I4", js)
    check_step("TUT-I4", js, data.draw(commands(js)))


@pytest.mark.invariant("TUT-I4", "pt-step")
@given(j_states("TUT-I4"), st.data())
def test_a_burst_of_commands_preserves_j(js, data: st.DataObject) -> None:
    """The J-state after a step is a J-state again: commands in a row."""
    for number in range(4):
        js = check_step("TUT-I4", js, data.draw(commands(js, fresh=f"b{number}-")))


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestLadderTrace = trace_case("TUT-I4", "LadderTrace")
TestLadderTrace = pytest.mark.invariant("TUT-I4", "pt-trace")(TestLadderTrace)


@pytest.mark.invariant("TUT-I4", "pt-step")
@given(grid_j_states(), st.data())
def test_every_point_of_the_ladder_grid_with_every_answer_preserves_j(js, data) -> None:
    check_all("TUT-I4", js)
