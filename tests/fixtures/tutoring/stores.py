"""The two implementations of the tutoring storage ports, built the same way for every test that must hold on both (specs/001-tutoring
T130, contracts/ports.md): `MemoryStore`, the in-memory reference, and `PgSessionStore` on a real PostgreSQL 16 (the throwaway server of
`tests/pg.py`, a login that is no superuser). A test takes `kit` and does not know which one it has; the PostgreSQL variant is skipped where
the server is not installed. Synthetic data only."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import GateGrant, GateToken
from socratic_ai_tutor.safety.contracts import TOPIC, Escalation
from socratic_ai_tutor.tutoring.adapters.memory import MemoryIndex, MemoryStore

KINDS = ["memory", "pg"]


@dataclass
class Kit:
    kind: str
    store: Any  # a SessionStore
    index: Any  # a SessionIndex
    escalations: Any  # an EscalationRecording that writes the safety outbox row in the committing transaction
    outbox: Callable[[], list[tuple[str, dict[str, Any]]]]  # the topics and payloads committed so far, in order
    type_refs: Callable[[str], list[str]]  # the schema each row of a session holds its payload under, in version order
    close: Callable[[], None]
    pg: Any = None  # the PgKit, for what only PostgreSQL has


class PermissiveGate:
    """A learner gate that lets every write through and keeps no lease: what is under test is the storage, not the gate (the real gate is
    in `test_postgres_store.py`). Works with a transaction of either implementation."""

    def acquire_for_start(self, tx: Any, learner_id: str, session_id: str, reserve_s: int) -> GateGrant:
        token = GateToken(True, frozenset({"core"}), 1, frozenset(), learner_id, tx, "granted", "adult")
        return GateGrant(session_id, date(2027, 1, 18), reserve_s, 1, token, "adult")

    def check_for_commit(self, tx: Any, learner_id: str, session_id: str, consent_epoch_at_start: int) -> GateToken:
        return GateToken(True, frozenset({"core"}), consent_epoch_at_start, frozenset(), learner_id, tx, "granted", "adult")

    def release(self, tx: Any, learner_id: str, session_id: str, used_s: int) -> None:
        return None


class OutboxEscalations:
    """`EscalationRecording` that writes the `tutoring.safety` row in the transaction of the unsafe response and sets no block."""

    def __init__(self, add: Callable[[Any, str, dict[str, Any]], None]) -> None:
        self._add = add

    def record(self, tx: Any, escalation: Escalation) -> None:
        self._add(tx, TOPIC, escalation.to_payload())


def memory_kit() -> Kit:
    store = MemoryStore()
    return Kit("memory", store, MemoryIndex(store), OutboxEscalations(lambda tx, topic, payload: tx.add_outbox(topic, payload)),
               lambda: [(r.topic, r.payload) for r in store.outbox], store.type_refs, lambda: None)


async def _fetch(dsn: str, sql: str) -> list[Any]:
    import asyncpg

    connection = await asyncpg.connect(dsn)
    try:
        return list(await connection.fetch(sql))
    finally:
        await connection.close()


def pg_kit(database: Any) -> Kit:
    from socratic_ai_tutor.tutoring.adapters.pg_event_store import PgOutbox, PgSessionIndex, PgSessionStore
    from tests.fixtures.tutoring.pg import PgKit

    pg = PgKit(database)

    def outbox() -> list[tuple[str, dict[str, Any]]]:
        rows = asyncio.run(_fetch(database.dsn, "SELECT topic, payload FROM tutoring.outbox ORDER BY row_id"))
        return [(r["topic"], json.loads(r["payload"]) if isinstance(r["payload"], str) else dict(r["payload"])) for r in rows]

    def type_refs(session_id: str) -> list[str]:
        rows = asyncio.run(_fetch(database.dsn, f"SELECT type_ref FROM tutoring.events WHERE session_id = '{session_id}' ORDER BY version"))
        return [r["type_ref"] for r in rows]

    return Kit("pg", PgSessionStore(pg.db), PgSessionIndex(pg.db), OutboxEscalations(PgOutbox().add), outbox, type_refs, pg.close, pg)


def open_kit(request: pytest.FixtureRequest) -> Iterator[Kit]:
    """The body of a `kit` fixture parametrized by `KINDS`: a database of its own for every PostgreSQL test."""
    if request.param == "memory":
        yield memory_kit()
        return
    opened = pg_kit(request.getfixturevalue("pg_database"))  # skips when PostgreSQL 16 is not installed
    try:
        yield opened
    finally:
        opened.close()
