"""The crash-point matrix of the turn graph on PostgreSQL 16 (specs/001-tutoring TUT-P1, TUT-P2, TUT-P3; contracts/turn-graph.md; T151, T152, T153):
the real tutor nodes over the in-memory event store, the LangGraph graph over the **real `PostgresSaver` behind the platform's scoped leases**, a worker
that dies at each of the three points of each node and is started again, the thread's checkpoints left intact, deleted, or rewound (the newest rows
removed with the owner's connection, as a restored backup leaves them), and a second connection that takes the session over while the first still
sends. The same scenarios and assertions as `tests/unit/tutoring/test_graph_flows.py` (the in-memory saver) and `tests/property/tutoring/
test_crash_matrix_memory.py`: a rule of the nodes that holds there and not here is a defect of the adapter. Synthetic words only."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters.pg_scoped_connection import open_thread_leases
from socratic_ai_tutor.tutoring.adapters.checkpointer import make_checkpointer
from socratic_ai_tutor.tutoring.domain import MoveCommitted
from socratic_ai_tutor.tutoring.testing.doubles import CRASH_POINTS, CrashInjector, ScriptedLearner
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.integration.platform.checkpoint_pg import CheckpointDeployment, deployed
from tests.integration.platform.checkpoint_pg import emptied as emptied_deployment
from tests.pg import PgServer
from tests.property.tutoring.factories import SAYS
from tests.unit.tutoring import test_app_nodes_flows as flows

pytestmark = [
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory variant; PostgreSQL runs in the normal suite"
    ),
    pytest.mark.invariant("TUT-P1", "integration"),
    pytest.mark.invariant("TUT-P2", "integration"),
    pytest.mark.invariant("TUT-P3", "integration"),
]

DAMAGES = ("intact", "lost", "rewound")
SCENARIO_NAMES = ("covering", "silence")


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture(scope="module")
def pooled(deployment: CheckpointDeployment) -> Iterator[Any]:
    leases = open_thread_leases(deployment.app_dsn, min_size=1, max_size=4, timeout=15)
    try:
        yield leases
    finally:
        leases.close()


@pytest.fixture(autouse=True)
def on_postgres(monkeypatch: pytest.MonkeyPatch, deployment: CheckpointDeployment, pooled: Any) -> Iterator[None]:
    """Every world of `test_app_nodes_flows` is a graph world whose checkpointer is the PostgreSQL one, over an emptied deployment."""
    emptied_deployment(deployment)

    def rewind(session_id: str, count: int) -> None:
        with deployment.owner() as owner:
            rows = owner.execute(
                "SELECT checkpoint_id FROM tutoring_cp.checkpoints WHERE thread_id = %s ORDER BY checkpoint_id DESC LIMIT %s",
                (session_id, count),
            ).fetchall()
            for row in rows:
                for table in ("checkpoint_writes", "checkpoints"):
                    owner.execute(
                        f"DELETE FROM tutoring_cp.{table} WHERE thread_id = %s AND checkpoint_id = %s", (session_id, row["checkpoint_id"])
                    )

    def world(plan: Any, **options: Any) -> GraphWorld:
        built = GraphWorld(plan, saver=make_checkpointer(pooled), **options)
        built.runner.rewind = lambda count=1: rewind(built.session_id, count)  # type: ignore[method-assign]
        return built

    monkeypatch.setattr(flows, "TutoringWorld", world)
    yield


@pytest.fixture(scope="module")
def baselines(deployment: CheckpointDeployment, pooled: Any) -> dict[str, Any]:
    """The clean run of each scenario on PostgreSQL (what every crashed run must equal)."""
    with pytest.MonkeyPatch.context() as patch:
        emptied_deployment(deployment)
        patch.setattr(flows, "TutoringWorld", lambda plan, **options: GraphWorld(plan, saver=make_checkpointer(pooled), **options))
        return {name: flows.converse(name)[0] for name in SCENARIO_NAMES}


@pytest.mark.parametrize("scenario", SCENARIO_NAMES)
@pytest.mark.parametrize("damage", DAMAGES)
@pytest.mark.parametrize("point", CRASH_POINTS)
@pytest.mark.parametrize("node", flows.CRASH_NODES)
def test_a_worker_that_dies_anywhere_leaves_the_session_as_if_it_had_not(
    baselines: dict[str, Any], node: str, point: str, damage: str, scenario: str
) -> None:
    clean = baselines[scenario]
    world, _, deaths = flows.converse(scenario, CrashInjector(node, point), damage)
    assert deaths == (1 if node in set(clean.runner.trace) else 0)
    assert flows.log(world) == flows.log(clean)
    assert world.state().status is clean.state().status
    committed = {i.event_id for i in world.events() if isinstance(i.event, MoveCommitted)}
    assert set(world.speech.event_ids) <= committed
    if damage in flows.SAYS_EVERYTHING:
        assert set(world.speech.event_ids) == committed
    assert len(world.realizer.calls) <= len(clean.realizer.calls) + deaths
    assert {u for u in world.acks.acked} == {u for u in clean.acks.acked}


def test_a_worker_that_dies_in_every_model_call_asks_the_model_no_more_than_twice_for_a_move() -> None:
    flows.test_a_worker_that_dies_in_every_model_call_asks_the_model_no_more_than_twice_for_a_move()


def test_a_second_connection_takes_the_session_over_while_the_first_still_sends_and_neither_is_lost() -> None:
    """The learner reconnects from another window while a first connection is waiting: `resume` runs for the second, the first is fenced by the
    new epoch and writes nothing, and the second's answer is recorded once, over the same thread."""
    world = flows.fresh()
    world.run(ScriptedLearner())
    first_epoch = world.state().epoch
    world.reconnect()
    assert world.state().epoch == first_epoch + 1
    before = len(world.events())
    world.run(ScriptedLearner(world.says("u-late", SAYS["c-validity"])), epoch=first_epoch, connection="conn-1")
    assert len(world.events()) == before, "the connection the session has left wrote to it"
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])), connection="conn-2")
    assert len([i for i in world.events() if type(i.event).__name__ == "ResponseRecorded"]) == 1
