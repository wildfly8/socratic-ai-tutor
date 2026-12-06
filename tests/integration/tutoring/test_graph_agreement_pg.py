"""The graph agrees with the domain over the PostgreSQL checkpointer too (specs/001-tutoring T164): the scenarios of the contract test
(`tests/contract/tutoring/test_graph_domain_agreement.py`) with the real `PostgresSaver` behind the platform's scoped leases. Synthetic words only."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters.pg_scoped_connection import open_thread_leases
from socratic_ai_tutor.tutoring.adapters.checkpointer import make_checkpointer
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.contract.tutoring.test_graph_domain_agreement import check_agreement
from tests.integration.platform.checkpoint_pg import CheckpointDeployment, deployed
from tests.integration.platform.checkpoint_pg import emptied as emptied_deployment
from tests.pg import PgServer
from tests.property.tutoring.factories import validity_plan
from tests.unit.tutoring import test_app_nodes_flows as flows

pytestmark = [
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory variant; PostgreSQL runs in the normal suite"
    ),
    pytest.mark.invariant("TUT-P2", "contract"),
    pytest.mark.invariant("TUT-P3", "contract"),
]


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def pooled(deployment: CheckpointDeployment) -> Iterator[Any]:
    emptied_deployment(deployment)
    leases = open_thread_leases(deployment.app_dsn, min_size=1, max_size=4, timeout=15)
    try:
        yield leases
    finally:
        leases.close()


@pytest.mark.parametrize("scenario", sorted(flows.SCENARIOS))
def test_the_commands_the_graph_commits_over_postgresql_are_the_ones_a_loop_without_the_framework_commits(
    pooled: Any, scenario: str
) -> None:
    graph_world, audited = check_agreement(lambda: GraphWorld(validity_plan(), saver=make_checkpointer(pooled)), scenario)
    plain = flows.fresh()
    plain.run(ScriptedLearner(*flows.SCENARIOS[scenario](plain)))
    assert flows.log(graph_world) == flows.log(plain)
    assert audited.audited.get("entry", 0) >= 1 and audited.audited.get("decide_move", 0) >= 1
