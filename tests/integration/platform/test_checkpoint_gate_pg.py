"""FAM-P1 S1 for the checkpoint rows, on PostgreSQL 16 with the family context's real learner gate (specs/009-platform T133, T126; PLT-P2 S6;
specs/004-family FAM-P1 S1; specs/001-tutoring T163).

LangGraph's saver runs on a psycopg connection of the platform's pool (a lease), and the learner gate is `004`'s own, on asyncpg, in a transaction of
its own: two connections. FAM-P1 S1 asks that every learner-data write runs in a transaction that obtained the gate token itself. The shape that
`006-voice`'s audio store has (`AudioGate`: `transaction()` is a gate transaction that holds the learner's gate row `FOR SHARE` for the block, and
the write is made inside the block) gives it for these writes if, and only if, the lease's transaction commits INSIDE the gate block: a
revocation, which takes the row exclusively, then waits for the block and so commits after the write, or commits first and the writer, which
waits for the share lock, reads the revoked row and writes nothing (FAM-P1 consecution, O2). `CheckpointWriter` below is that shape, as `001`'s
checkpointer adapter takes it (T163); the tests run it against the real gate and the real library, with threads, and show:

* the write is committed while the gate block is still open, and a revocation that started meanwhile waits for the block, so it commits after the
  write (the order is observed, not assumed);
* a revocation that commits first makes the writer wait and then refuse: no row of the learner is committed after the revocation;
* the shape matters: a token read in one gate transaction with the lease taken after it ended is the counterexample of FAM-P1 (a row committed after
  the revocation), which is why the adapter nests the lease in the block (the negative control);
* a deleted learner is refused as a revoked one is.

The epoch of a session's start (S1's second clause) is the adapter's check on the same token (`GateToken.consent_epoch`), not the platform's.
Every id is invented.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from socratic_ai_tutor.family.contracts import AudioGate, GateToken
from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.platform.adapters.pg_scoped_connection import ThreadConnection, open_thread_leases
from socratic_ai_tutor.platform.application.thread_lease import PooledThreadLeases
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.fixtures.family.pg import dsn_of
from tests.fixtures.family.world import LEARNER, World
from tests.fixtures.tutoring.pg import PgKit
from tests.integration.platform.checkpoint_pg import save

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "integration"),
]

SCOPE = LearnerScope(LearnerId(LEARNER))
CANARY = "ZQ1051 quince lantern"
PATIENCE_S = 20.0


class NotPermitted(Exception):
    """The gate token does not permit the write (the fixed word of the adapter's refusal)."""


@dataclass
class CheckpointWriter:
    """The shape of the checkpointer adapter's write (`001` T163), over `AudioGate` and the platform's leases: the gate's own transaction holds the
    learner's gate row shared, the token is checked, and the library's statements run on the lease's connection inside that block."""

    gate: AudioGate
    leases: PooledThreadLeases[ThreadConnection]
    committed: list[float] = field(default_factory=list)  # when each lease ended (its transaction committed), on the monotonic clock

    def permits(self, token: GateToken) -> bool:
        return bool(token.consent_granted and "core" in token.scopes)

    def save(self, thread_id: str, *, hold: Callable[[], None] | None = None) -> None:
        with self.gate.transaction() as token:
            if not self.permits(token):
                raise NotPermitted("consent")
            with self.leases.lease(SCOPE) as connection:
                save(connection, thread_id, note=CANARY)
            self.committed.append(time.monotonic())
            if hold is not None:
                hold()  # the gate block is still open: the lease's transaction is committed and the share lock is held

    def save_after_the_gate(self, thread_id: str, *, between: Callable[[], None]) -> None:
        """The counterexample: the token is read in a gate transaction that ends, and the lease is taken afterwards (FAM-P1's CTI)."""
        with self.gate.transaction() as token:
            permitted = self.permits(token)
        if not permitted:
            raise NotPermitted("consent")
        between()
        with self.leases.lease(SCOPE) as connection:
            save(connection, thread_id, note=CANARY)
        self.committed.append(time.monotonic())


@dataclass
class Rig:
    kit: PgKit
    world: World
    writer: CheckpointWriter
    login: str

    def rows(self) -> int:
        with psycopg.connect(self.kit.database.dsn, autocommit=True, row_factory=dict_row) as owner:
            row = owner.execute("SELECT count(*) AS n FROM tutoring_cp.checkpoints WHERE learner_id = %s", (LEARNER,)).fetchone()
            assert row is not None
            return int(row["n"])

    def revoke(self, command: Any = None) -> float:
        """What a guardian's change does: a transaction of the gate that waits for every holder of the row, and the time at which it committed."""
        with self.world.begin(30, LEARNER) as tx:
            self.world.gates.apply(tx, LEARNER, command or RevokeConsent())
        return time.monotonic()


@pytest.fixture()
def rig(pg_database: Any) -> Iterator[Rig]:
    kit = PgKit(pg_database)  # the platform's, the family's and the tutoring migrations (with 0003_tutoring_cp.sql), as the application's login
    login = "ark_gate_" + os.urandom(4).hex()

    async def make_login() -> None:
        owner = await pg_database.connect()
        try:
            await owner.execute(f'CREATE ROLE "{login}" LOGIN IN ROLE socratic_ai_tutor_app')  # inherits the role: what the lease's startup check wants
        finally:
            await owner.close()

    asyncio.run(make_login())
    world = World(storage=kit.storage)
    world.granted_learner(LEARNER, scopes=frozenset({"core"}))
    leases = open_thread_leases(dsn_of(pg_database, login), min_size=1, max_size=2, timeout=15)
    try:
        yield Rig(kit, world, CheckpointWriter(world.gates.audio_gate(LEARNER), leases), login)
    finally:
        leases.close()
        kit.close()


@contextmanager
def in_thread(target: Callable[[], Any]) -> Iterator[dict[str, Any]]:
    """Runs `target` on a thread and gives its outcome (`result`, or `error`) once it has finished; the thread is joined on the way out."""
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["result"] = target()
        except BaseException as error:  # noqa: BLE001  (the test inspects whatever the thread raised)
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    outcome["thread"] = thread
    try:
        yield outcome
    finally:
        thread.join(PATIENCE_S)


def waits(outcome: dict[str, Any], seconds: float = 0.6) -> bool:
    """True when the thread is still blocked after `seconds`."""
    outcome["thread"].join(seconds)
    return bool(outcome["thread"].is_alive())


def test_a_write_is_committed_inside_the_gate_block_and_a_revocation_that_started_meanwhile_waits_and_commits_after_it(rig: Rig) -> None:
    written, release = threading.Event(), threading.Event()

    def hold() -> None:
        written.set()
        assert release.wait(PATIENCE_S)

    with in_thread(lambda: rig.writer.save("thread-1", hold=hold)) as writer:
        assert written.wait(PATIENCE_S), "the write did not finish"
        assert rig.rows() == 1  # committed by the lease while the gate block is still open
        with in_thread(rig.revoke) as revocation:
            assert waits(revocation), "the revocation did not wait for the writer's gate transaction"
            assert rig.world.gate(LEARNER).consent.value == "granted"  # nothing of it is committed yet
            release.set()
            writer["thread"].join(PATIENCE_S)
        assert "error" not in writer and "error" not in revocation
        revoked_at = revocation["result"]
    assert rig.writer.committed[0] < revoked_at  # the write committed before the revocation did: the order is a fact, not a hope
    assert rig.world.gate(LEARNER).consent.value == "revoked" and rig.rows() == 1
    with pytest.raises(NotPermitted):
        rig.writer.save("thread-2")  # a write that begins after the revocation reads it and writes nothing
    assert rig.rows() == 1


def test_a_revocation_that_commits_first_makes_the_writer_wait_then_refuse_and_nothing_is_written(rig: Rig) -> None:
    go = threading.Event()

    def write_once_the_guardian_holds_the_row() -> None:
        assert go.wait(PATIENCE_S)
        rig.writer.save("thread-1")

    with in_thread(write_once_the_guardian_holds_the_row) as writer:
        with rig.world.begin(30, LEARNER) as tx:  # the guardian's transaction holds the gate row exclusively and has not committed
            rig.world.gates.apply(tx, LEARNER, RevokeConsent())
            go.set()
            assert waits(writer), "the writer did not wait for the exclusive lock"
            assert rig.rows() == 0
        # the guardian's transaction committed: the writer's share lock was granted, it read the revoked row and refused
        writer["thread"].join(PATIENCE_S)
    assert isinstance(writer.get("error"), NotPermitted) and rig.rows() == 0
    assert rig.writer.committed == []  # no lease was ever taken


def test_a_deleted_learner_is_refused_as_a_revoked_one_is_and_no_row_is_committed_after_the_deletion(rig: Rig) -> None:
    rig.writer.save("thread-1")
    assert rig.rows() == 1
    rig.revoke(RequestDeletion())
    with pytest.raises(NotPermitted):
        rig.writer.save("thread-2")
    assert rig.rows() == 1  # the row written before the deletion is the purge's to remove (T131), none is committed after it


def test_the_shape_matters_a_token_read_in_one_transaction_and_a_lease_taken_after_it_is_the_counterexample_of_the_invariant(rig: Rig) -> None:
    """The negative control: the same writer with the lease outside the gate block commits a row after the revocation did, which is what FAM-P1's
    counterexample is. It is why the adapter takes the lease inside the block."""
    revoked: list[float] = []
    rig.writer.save_after_the_gate("thread-1", between=lambda: revoked.append(rig.revoke()))
    assert rig.rows() == 1 and rig.writer.committed[0] > revoked[0]  # committed after the revocation: the invariant fails for this shape
    assert rig.world.gate(LEARNER).consent.value == "revoked"
