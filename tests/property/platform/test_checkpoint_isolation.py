"""PLT-P2 S6 and A12 as a property, on PostgreSQL 16 with the real library (specs/009-platform T126, SC-PLT-13; invariants.md PLT-P2 S6, A12).

The model and the oracles are `checkpoint_model.py`: the three tables of `tutoring_cp` as a map from each row's key to its learner and payload, and a
driver that runs the library's own operations (`PostgresSaver`, never mocked) in leases of the platform's pool and compares what the superuser sees with
the model after every step. One connection serves every learner (the pool has one). The state machine draws any learner and any thread id from a small
set, so that learners share thread ids and the keys of each other's checkpoints, and runs: a write (a checkpoint with a list and a string, and a pending
write), a write whose caller fails half way, a write under the key of a checkpoint that another learner holds, pending writes under such a key, a delete
of a thread, a read of everything or of one thread, and, after every step, a connection that no lease holds (it must see and write nothing). The
oracles: no row of the model is changed or removed by another learner's operation, every new row is the lease's learner's, the tables hold the model's
rows and no other (a failed lease leaves nothing), no canary of one learner is in a row of another, a lease reads exactly its learner's checkpoints, and
no scope outlives a lease.

The scripted test runs the cases of the invariant's counterexamples in a fixed order, so that they run whatever Hypothesis draws. The negative controls
build the counterexamples (a scope set for the session and never cleared; a lease that takes its learner from somewhere other than the scope it was
given; a planted foreign word, a changed row and a missing row) and check that the oracles fail in them: they are not vacuous.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from socratic_ai_tutor.platform.adapters.pg_scoped_connection import PoolSource, is_idle
from socratic_ai_tutor.platform.application.thread_lease import PooledThreadLeases
from socratic_ai_tutor.platform.domain.thread_schema import connection_options
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.platform.checkpoint_pg import SCHEMA, TABLES, CheckpointDeployment, deployed
from tests.integration.platform.checkpoint_pg import emptied as emptied_deployment
from tests.pg import PgServer
from tests.property.platform.checkpoint_model import LEARNERS, THREADS, Checkpoints, Leases, scope_of, snapshot

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "property"),
]

LEARNER = st.sampled_from(LEARNERS)
THREAD = st.sampled_from(THREADS)
PICK = st.integers(min_value=0, max_value=9)


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    return emptied_deployment(deployment)


@contextmanager
def system_of(d: CheckpointDeployment, wrap: Callable[[Leases, ConnectionPool[Any]], Leases] | None = None) -> Iterator[Checkpoints]:
    """The real leases over a pool of one connection, a superuser's connection to look with, and empty tables."""
    owner = d.owner()
    owner.execute(f"TRUNCATE {', '.join(f'{SCHEMA}.{table}' for table in TABLES)}")
    pool: ConnectionPool[Any] = ConnectionPool(
        d.app_dsn,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "options": connection_options(SCHEMA)},
        min_size=1,
        max_size=1,
        open=False,
        check=ConnectionPool.check_connection,
        timeout=15,
    )
    pool.open(wait=True, timeout=15)
    leases: Leases = PooledThreadLeases(PoolSource(pool), schema=SCHEMA, is_idle=is_idle)
    try:
        yield Checkpoints(wrap(leases, pool) if wrap else leases, pool, owner)
    finally:
        pool.close()
        owner.close()


class CheckpointMachine(RuleBasedStateMachine):
    deployment: CheckpointDeployment  # set by the test: the machine is made once per example

    def __init__(self) -> None:
        super().__init__()
        self._stack = contextlib.ExitStack()
        self.system = self._stack.enter_context(system_of(self.deployment))

    @rule(learner=LEARNER, thread=THREAD)
    def write(self, learner: str, thread: str) -> None:
        self.system.write(learner, thread)

    @rule(learner=LEARNER, thread=THREAD)
    def write_then_fail(self, learner: str, thread: str) -> None:
        self.system.write_then_fail(learner, thread)

    @rule(learner=LEARNER, pick=PICK)
    def write_over_the_key_of_another(self, learner: str, pick: int) -> None:
        self.system.write_over_the_key_of_another(learner, pick)

    @rule(learner=LEARNER, pick=PICK)
    def write_over_the_writes_of_another(self, learner: str, pick: int) -> None:
        self.system.write_over_the_writes_of_another(learner, pick)

    @rule(learner=LEARNER, thread=THREAD)
    def delete(self, learner: str, thread: str) -> None:
        self.system.delete(learner, thread)

    @rule(learner=LEARNER)
    def read_everything(self, learner: str) -> None:
        self.system.read_everything(learner)

    @rule(learner=LEARNER, thread=THREAD)
    def read_thread(self, learner: str, thread: str) -> None:
        self.system.read_thread(learner, thread)

    @invariant()
    def no_scope_outlives_a_lease(self) -> None:
        self.system.outside_a_lease()

    def teardown(self) -> None:
        self._stack.close()


def run_machine(d: CheckpointDeployment, *, examples: int = 40, steps: int = 12) -> None:
    class Run(CheckpointMachine):
        deployment = d

    run_state_machine_as_test(
        Run, settings=settings(max_examples=examples, stateful_step_count=steps, deadline=None, suppress_health_check=list(HealthCheck))
    )


# --- the property -----------------------------------------------------------------------------------------------------------------


def test_any_operations_of_any_learners_on_any_threads_through_one_connection_keep_the_model_and_no_scope_outlives_a_lease(
    emptied: CheckpointDeployment,
) -> None:
    run_machine(emptied)


def test_the_cases_of_the_counterexamples_in_a_fixed_order(emptied: CheckpointDeployment) -> None:
    """The same thread id under two learners, a key that another learner holds, a caller that fails half way, deletes, reads and the connection that no
    lease holds, in an order that always runs: the property above draws from these."""
    with system_of(emptied) as system:
        system.write("learner-a", "thread-1")
        system.write("learner-b", "thread-1")  # the same thread id: a key and not a credential, and rows of its own
        system.outside_a_lease()
        system.read_thread("learner-b", "thread-1")
        system.read_thread("learner-c", "thread-1")  # a learner with no row of the thread reads nothing of it
        system.read_everything("learner-a")
        system.write_over_the_key_of_another("learner-b", 0)  # refused or skipped, and nothing of learner-a's is changed
        system.write_over_the_writes_of_another("learner-c", 1)
        system.write_then_fail("learner-a", "thread-2")  # nothing is left of a lease that failed half way
        system.write("learner-c", "thread-2")
        system.outside_a_lease()
        system.delete("learner-b", "thread-1")  # learner-b's rows go and learner-a's, under the same thread id, stay
        system.read_thread("learner-a", "thread-1")
        system.read_thread("learner-b", "thread-1")
        system.outside_a_lease()
        assert system.served == set(LEARNERS) and len(system.backends) == 1  # one connection served three learners in turn
        assert system.model.rows["checkpoints"] and system.model.rows["checkpoint_blobs"] and system.model.rows["checkpoint_writes"]


# --- the negative controls: the counterexamples of the invariant, and planted defects, are found ------------------------------------


class SessionScopedLeases:
    """The counterexample of PLT-P2's CTI: the scope is set for the session when the connection is taken and never cleared."""

    def __init__(self, pool: ConnectionPool[Any]) -> None:
        self._pool = pool

    @contextmanager
    def lease(self, scope: LearnerScope) -> Iterator[Any]:
        with self._pool.connection() as connection:
            connection.execute("SELECT set_config('app.learner_id', %s, false)", (scope.learner_id,))
            yield connection


class ConfusedLeases:
    """A lease that takes its learner from somewhere other than the scope it was given (here: always the first learner)."""

    def __init__(self, inner: Leases) -> None:
        self._inner = inner

    def lease(self, scope: LearnerScope) -> Any:
        return self._inner.lease(scope_of(LEARNERS[0]))


def test_the_oracles_find_a_scope_that_outlives_its_lease(emptied: CheckpointDeployment) -> None:
    with system_of(emptied, wrap=lambda _leases, pool: SessionScopedLeases(pool)) as system:
        system.write("learner-a", "thread-1")  # inside the lease everything looks right
        with pytest.raises(AssertionError, match="outlived its lease|saw rows"):
            system.outside_a_lease()  # the next user of the connection has learner-a's scope


def test_the_oracles_find_a_lease_that_takes_its_learner_from_somewhere_else(emptied: CheckpointDeployment) -> None:
    with (
        system_of(emptied, wrap=lambda leases, _pool: ConfusedLeases(leases)) as system,
        pytest.raises(AssertionError, match="a row of learner-a appeared in a lease of learner-b"),
    ):
        system.write("learner-b", "thread-1")


def test_the_oracles_find_another_learners_words_a_changed_row_and_a_missing_row(emptied: CheckpointDeployment) -> None:
    with system_of(emptied) as system:
        system.write("learner-a", "thread-1")
        system.write("learner-b", "thread-2")
        system.check()
        words = next(canary for canary, who in system.model.canaries.items() if who == "learner-a")
        rows = {table: dict(held) for table, held in system.model.rows.items()}
        key = next(k for k, (who, _) in rows["checkpoint_blobs"].items() if who == "learner-b")
        rows["checkpoint_blobs"][key] = ("learner-b", "planted " + words)  # learner-a's words in a row of learner-b, as the tables would show it
        system.model.rows["checkpoint_blobs"][key] = rows["checkpoint_blobs"][key]
        with pytest.raises(AssertionError, match="holds the words of another learner"):
            system.check(rows)
        system.model.rows["checkpoint_blobs"][key] = next(
            v for k, v in snapshot(system.owner)["checkpoint_blobs"].items() if k == key
        )  # back to what the table holds
        system.check()
        system.owner.execute(f"UPDATE {SCHEMA}.checkpoint_writes SET task_path = 'changed' WHERE learner_id = 'learner-a'")
        with pytest.raises(AssertionError, match="were changed"):
            system.check()
        system.owner.execute(f"UPDATE {SCHEMA}.checkpoint_writes SET task_path = '' WHERE learner_id = 'learner-a'")
        system.check()
        system.owner.execute(f"DELETE FROM {SCHEMA}.checkpoint_blobs WHERE learner_id = 'learner-b'")
        with pytest.raises(AssertionError, match="missing"):
            system.check()
