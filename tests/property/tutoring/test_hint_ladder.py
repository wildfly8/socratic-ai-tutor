"""TUT-I4: Scaffold ladder (specs/001-tutoring invariants.md; tasks.md T144).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I4 and nothing else (the fields it does not constrain are perturbed: `strategies.GROUPS`), any command, valid or not, leads to
a state that satisfies J and keeps the step properties; where every J holds the decision and the events are the reference's
(`machine.check_step`). pt-trace: random commands from Init with the log kept as a ghost record, J checked after every step.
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


# --- pt-step over the grid of the open question's counters ---------------------------------------------------------------------


@pytest.mark.invariant("TUT-I4", "pt-step")
@given(grid_j_states())
def test_every_point_of_the_grid_preserves_j(js) -> None:
    """Every `(ladder, redirects, follow, frus)` the open question can reach, with and without a contribution pending, and every
    command (the battery holds each label in both bands, with words that cover, partly cover, err and say nothing)."""
    check_all("TUT-I4", js)


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestHintLadderTrace = trace_case("TUT-I4", "HintLadderTrace")
TestHintLadderTrace = pytest.mark.invariant("TUT-I4", "pt-trace")(TestHintLadderTrace)
