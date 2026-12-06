"""The scenarios written for the nodes, through the real graph (specs/001-tutoring contracts/turn-graph.md; T161, T164; TUT-P1, TUT-P2, TUT-P3).

`test_app_nodes_flows.py` plays whole sessions, the attempts and the plan's own text, a second connection and the death of the worker at every
point of every node against `PlainRunner`, the framework-free reference. This module runs **the very same scenarios and assertions** against
`GraphWorld`, whose runner is the LangGraph graph over the in-memory checkpointer: the module under test has its world swapped for the graph's, so a
rule of the nodes that holds for the plain runner and not for the graph (a checkpoint that is not written, a hook that fires at the wrong point, a
state that is not JSON, an edge that goes somewhere else) fails here. The matrix with the checkpoint intact, lost and rewound, and the one on
PostgreSQL, are `tests/property/tutoring/test_crash_matrix_memory.py` and `tests/integration/tutoring/test_crash_matrix.py`."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.unit.tutoring import test_app_nodes_flows as flows
from tests.unit.tutoring.test_app_nodes_flows import *  # noqa: F403  (the scenarios, collected here with the graph's world)

pytestmark = [
    pytest.mark.invariant("TUT-P1", "integration"),
    pytest.mark.invariant("TUT-P2", "integration"),
    pytest.mark.invariant("TUT-P3", "integration"),
]


@pytest.fixture(scope="module", autouse=True)
def through_the_graph() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(flows, "TutoringWorld", GraphWorld)
        yield


def test_a_plan_without_a_fallback_for_a_move_cannot_start_a_session_so_the_graph_always_has_one_to_fall_back_to() -> None:
    """TUT-P3 (turn totality) rests on WF5: the fallback of every move is in the plan, pre-approved, before the first turn."""
    from dataclasses import replace

    from tests.property.tutoring.factories import validity_plan

    plan = validity_plan()
    world = GraphWorld(replace(plan, fallbacks=plan.fallbacks[1:]))
    result = world.start()
    assert not result.ok and result.events == ()
    assert world.events() == ()


def test_a_draft_the_guard_blocks_is_a_failed_attempt_and_the_turn_still_ends_in_a_move_the_blocked_words_are_never_spoken() -> None:
    """TUT-P3 with TUT-P1: a block is a failure like a timeout (retried, then the plan's fallback), not the end of the turn without a move."""
    from socratic_ai_tutor.tutoring.domain import MoveCommitted, ResponseRecorded
    from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
    from tests.property.tutoring.factories import validity_plan

    blocked = "ZQ4417 blocked lantern?"
    world = GraphWorld(validity_plan())
    assert world.start().ok
    world.realizer.queue.extend([blocked, blocked, blocked])
    world.guard.blocked = {blocked}
    world.run(ScriptedLearner(world.says("u-1", "i am not sure about that")))
    kinds = [type(item.event) for item in world.events()]
    last_response = max(i for i, kind in enumerate(kinds) if kind is ResponseRecorded)
    assert MoveCommitted in kinds[last_response + 1 :], "the turn ended without a move"
    assert all(blocked not in item.event.text for item in world.events() if isinstance(item.event, MoveCommitted))
