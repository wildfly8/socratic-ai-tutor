"""TUT-I3: One open question and response attribution (specs/001-tutoring invariants.md; tasks.md T143).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I3 and nothing else (the fields it does not constrain are perturbed: `strategies.GROUPS`), any command, valid or not, leads to
a state that satisfies J and keeps the step properties; where every J holds the decision and the events are the reference's
(`machine.check_step`). pt-trace: random commands from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, j_states, plans

# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I3", "pt-init")
@given(plans())
def test_the_initial_state_satisfies_j(plan) -> None:
    js = init_state(plan)
    assert J["TUT-I3"](js.state, js.log)
    assert js.state == o.ref_fold(js.log)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I3", "pt-step")
@given(j_states("TUT-I3"), st.data())
def test_every_command_preserves_j(js, data: st.DataObject) -> None:
    """Every move, every classification and the other commands from the J-state, and one random command."""
    check_all("TUT-I3", js)
    check_step("TUT-I3", js, data.draw(commands(js)))


@pytest.mark.invariant("TUT-I3", "pt-step")
@given(j_states("TUT-I3"), st.data())
def test_a_burst_of_commands_preserves_j(js, data: st.DataObject) -> None:
    """The J-state after a step is a J-state again: commands in a row."""
    for number in range(4):
        js = check_step("TUT-I3", js, data.draw(commands(js, fresh=f"b{number}-")))


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestAttributionTrace = trace_case("TUT-I3", "AttributionTrace")
TestAttributionTrace = pytest.mark.invariant("TUT-I3", "pt-trace")(TestAttributionTrace)
