"""The turn graph agrees with the domain over generated sessions (specs/001-tutoring contracts/turn-graph.md; T164): for any script of the learner's
contributions (answers that cover, that miss, that hedge, silences, a stop, a disclosure) the graph over the in-memory checkpointer commits the same
commands as the loop without the framework, with the same words, and at every node the state agrees with the domain's `allowed`, `policy` and
`next`. The contract test (`tests/contract/tutoring/test_graph_domain_agreement.py`) has the named scenarios and the mutants; this is the generated
half. Synthetic words only."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.contract.tutoring.test_graph_domain_agreement import check_agreement, memory_world
from tests.property.tutoring.factories import DISCLOSURE_WORDS, HEDGED, SAYS, STOP_WORDS
from tests.unit.tutoring import test_app_nodes_flows as flows

pytestmark = [pytest.mark.invariant("TUT-P2", "pt-trace"), pytest.mark.invariant("TUT-P3", "pt-trace")]

LINES = (*SAYS.values(), HEDGED, "i am not sure about that", "this is annoying and i give up", "something unrelated about my lunch")
RARE = (STOP_WORDS, DISCLOSURE_WORDS)
SCRIPTS = st.lists(st.one_of(st.just("silence"), st.sampled_from(LINES), st.sampled_from(RARE)), min_size=1, max_size=7)


def contributions(world: Any, script: list[str]) -> list[Any]:
    return [world.silence_now if line == "silence" else world.says(f"u-{n}", line) for n, line in enumerate(script, start=1)]


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(SCRIPTS)
def test_the_graph_and_the_loop_without_the_framework_commit_the_same_commands_for_any_script(script: list[str]) -> None:
    graph_world, _ = check_agreement(memory_world, lambda w: contributions(w, script))
    plain = flows.fresh()
    plain.run(ScriptedLearner(*contributions(plain, script)))
    assert flows.log(graph_world) == flows.log(plain)
    assert isinstance(graph_world, GraphWorld)
