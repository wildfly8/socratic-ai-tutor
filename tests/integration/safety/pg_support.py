"""What the PostgreSQL tests of the safety schema share (the throwaway server of `tests/pg.py`; they are skipped where PostgreSQL 16
is not installed): the migration, a role and a learner's scope for one transaction, a statement that must be refused, and a
connection that the synchronous ports of the application layer can drive.

The mutation runs (`tools/run_mutmut.py`, `tools/run_mutants.py`) measure the domain and application code with the in-memory
repositories; a PostgreSQL server per mutant is neither needed nor wanted, so these tests are skipped under
`HYPOTHESIS_PROFILE=mutants`, as `tests/integration/progress/test_migration.py` does.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from collections.abc import AsyncIterator, Coroutine
from pathlib import Path
from typing import Any

import asyncpg
import pytest

from tests.pg import ensure_app_roles

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "safety" / "adapters" / "migrations" / "0001_safety.sql"
SQL = MIGRATION.read_text(encoding="utf-8")

skip_in_mutation_runs = pytest.mark.skipif(
    os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
    reason="the mutation runs use the in-memory repositories; the PostgreSQL tests run in the normal suite",
)


def run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coroutine)


async def migrated(pg_database: Any) -> asyncpg.Connection:
    """A superuser's connection to a fresh database with the safety schema applied, after the roles it grants to have been created, as
    the platform's migrator does before any context's migration (the migration creates no role: 009 PLT-D16)."""
    connection = await pg_database.connect()
    await ensure_app_roles(connection)
    await connection.execute(SQL)
    return connection


async def refused(connection: asyncpg.Connection, statement: str, *args: Any) -> asyncpg.PostgresError:
    """The error the database raises for the statement (it must raise one). The statement has its own savepoint, so an
    enclosing transaction goes on."""
    try:
        async with connection.transaction():
            await connection.execute(statement, *args)
    except asyncpg.PostgresError as problem:
        return problem
    raise AssertionError(f"the database accepted: {statement}")


@contextlib.asynccontextmanager
async def acting_as(connection: asyncpg.Connection, role: str, learner: str | None = None) -> AsyncIterator[asyncpg.Connection]:
    """One transaction in which a superuser's connection behaves as `role`, in `learner`'s scope if one is named (PLT-P2 A3: the
    scope is the transaction's, `set_config(..., true)`). Both end with the transaction."""
    async with connection.transaction():
        await connection.execute(f"SET LOCAL ROLE {role}")
        if learner is not None:
            await connection.execute("SELECT set_config('app.learner_id', $1, true)", learner)
        yield connection


async def login_role(owner: asyncpg.Connection, member_of: str | None = None) -> str:
    """A role that can connect (roles belong to the server, not to a database), a member of `member_of` if named."""
    name = "t_" + uuid.uuid4().hex[:10]
    await owner.execute(f"CREATE ROLE {name} LOGIN" + (f" IN ROLE {member_of}" if member_of else ""))
    return name


async def connect_as(pg_database: Any, role: str) -> asyncpg.Connection:
    return await asyncpg.connect(host=pg_database.socket_dir, user=role, database=pg_database.name)


OPEN = ("INSERT INTO safety.incidents (incident_id, seq, type, data, source_event_id, learner_id) "
        "VALUES ($1, 0, 'IncidentOpened@v1', $4::jsonb, $2, $3)")
APPEND = ("INSERT INTO safety.incidents (incident_id, seq, type, data, learner_id) VALUES ($1, $2, $3, $4::jsonb, $5)")


async def wait_until_blocked(watcher: asyncpg.Connection, writers: int = 1, seconds: float = 10.0) -> None:
    """Until `writers` backends of this database wait for a lock held by another transaction."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while loop.time() < deadline:
        waiting = await watcher.fetchval(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
        if waiting >= writers:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("no writer is waiting for the lock it was expected to wait for")


class Session:
    """One connection and one transaction, driven synchronously from one thread, for the ports of the application layer
    (`SafetyBlocks`, `Outbox`), which are synchronous: it has its own event loop, and a thread uses only its own session."""

    def __init__(self, pg_database: Any) -> None:
        self.loop = asyncio.new_event_loop()
        self.connection: asyncpg.Connection = self.loop.run_until_complete(pg_database.connect())
        self._transaction: Any = None

    def run(self, awaitable: Coroutine[Any, Any, Any]) -> Any:
        return self.loop.run_until_complete(awaitable)

    def begin(self) -> None:
        self._transaction = self.connection.transaction()
        self.run(self._transaction.start())

    def commit(self) -> None:
        self.run(self._transaction.commit())

    def rollback(self) -> None:
        self.run(self._transaction.rollback())

    def close(self) -> None:
        self.run(self.connection.close())
        self.loop.close()
