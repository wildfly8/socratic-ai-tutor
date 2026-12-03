"""T014 `IT-TUT-RH` on the PostgreSQL repository (specs/001-tutoring T014, T046): random traces of valid and invalid commands go through the
real `SessionCommitter` over `PgSessionStore`, and after every command the rehydrated state satisfies every aggregate invariant's J and
its resume context is the reference fold's, as for the in-memory store of `test_rehydration.py`. Skipped where PostgreSQL 16 is not
installed. Synthetic data only."""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.pg_event_store import PgOutbox, PgSessionStore
from socratic_ai_tutor.tutoring.application.committer import SessionCommitter
from socratic_ai_tutor.tutoring.domain import StartSession, rehydrate, resume
from tests.fixtures.tutoring.pg import PgKit
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import LEARNER, PLAN_REF, SESSION, at, start_command
from tests.property.tutoring.machine import J
from tests.property.tutoring.strategies import JState, commands, plans


@pytest.fixture
def kit(pg_database: Any):
    pg = PgKit(pg_database)  # migrated once for the examples of the test
    yield pg
    pg.close()


class PermissiveGate:
    """A child gate that lets every write through: what is under test is the repository, not the gate (`test_postgres_store.py` has the real one)."""

    def check_for_commit(self, tx: Any, child_id: str, session_id: str, consent_epoch_at_start: int) -> GateToken:
        return GateToken(True, frozenset({"core"}), consent_epoch_at_start, frozenset(), child_id, tx, "granted")

    def release(self, tx: Any, child_id: str, session_id: str, used_s: int) -> None:
        return None


class Escalations:
    def record(self, tx: Any, escalation: Any) -> None:
        PgOutbox().add(tx, "tutoring.safety", escalation.to_payload())


@pytest.mark.invariant("TUT-I1", "integration")
@pytest.mark.invariant("TUT-I2", "integration")
@pytest.mark.invariant("TUT-I3", "integration")
@pytest.mark.invariant("TUT-I4", "integration")
@pytest.mark.invariant("TUT-I5", "integration")
@pytest.mark.invariant("TUT-I6", "integration")
@pytest.mark.invariant("TUT-I7", "integration")
@pytest.mark.invariant("TUT-I8", "integration")
@pytest.mark.invariant("TUT-I9", "integration")
@pytest.mark.invariant("TUT-I10", "integration")
@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(plans(), st.data())
def test_random_traces_committed_through_the_postgres_repository_rehydrate_to_a_state_that_satisfies_every_j(kit, plan, data) -> None:
    store = PgSessionStore(kit.db)
    scope = LearnerScope(LEARNER)  # type: ignore[arg-type]
    committer = SessionCommitter(store, PermissiveGate(), Escalations(), SequentialIds(f"evt{next(COUNTER)}"))  # type: ignore[arg-type]
    session = f"{SESSION}-{next(COUNTER)}"  # a stream of its own for every example
    start = start_command(plan)
    assert committer.execute(scope, session, StartSession(start.cmd_id, 1, at(0), session, LEARNER, PLAN_REF, plan, 1)).rejection is None
    for number in range(20):
        log = tuple(item.event for item in store.read(scope, session))
        command = data.draw(commands(JState(rehydrate(log), log), fresh=f"t{number}-"))
        committer.execute(scope, session, command)
        after = tuple(item.event for item in store.read(scope, session))
        state = rehydrate(after)
        for invariant_id, j in J.items():
            assert j(state, after), invariant_id
        assert resume(state) == resume(o.ref_fold(after))
        assert [item.version for item in store.read(scope, session)] == list(range(1, len(after) + 1))  # 1..n, gapless


COUNTER = itertools.count(1)
