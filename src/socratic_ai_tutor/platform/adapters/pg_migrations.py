"""The PostgreSQL side of the migrator: the history table, the run's advisory lock, one transaction per migration, and the discovery
of every context's migration files (specs/009-platform T006, FR-PLT-9).

The history is `public.schema_migrations` (constitution: the platform's data is `public`). It is created by the migrator before it
reads it. The migrator connects as the schema owner, never as the application's role.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from socratic_ai_tutor.platform.adapters.pg_catalog import read_role_facts, read_table_facts
from socratic_ai_tutor.platform.domain.migrations import Applied, MigrationFile, Problem
from socratic_ai_tutor.platform.domain.rls import TableFacts
from socratic_ai_tutor.platform.domain.roles import RoleFacts, create_role_sql

__all__ = ["LOCK_KEY", "PgMigrationStore", "discover", "package_root"]

LOCK_KEY = 0x41524B4D4947  # "ARKMIG": one migrator at a time per database

_HISTORY = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    context    text        NOT NULL CHECK (context ~ '^[a-z][a-z0-9_]{0,30}$'),
    version    integer     NOT NULL CHECK (version >= 1),
    name       text        NOT NULL,
    checksum   text        NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (context, version)
)
"""


class _Tx:
    def __init__(self, connection: Any) -> None:
        self._connection = connection

    async def execute(self, sql: str) -> None:
        await self._connection.execute(sql)

    async def record(self, migration: MigrationFile) -> None:
        await self._connection.execute(
            "INSERT INTO public.schema_migrations (context, version, name, checksum) VALUES ($1, $2, $3, $4)",
            migration.context, migration.version, migration.name, migration.checksum,
        )

    async def tables(self) -> Sequence[TableFacts]:
        return await read_table_facts(self._connection)


class PgMigrationStore:
    """`MigrationStore` over one asyncpg connection (the schema owner's)."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[None]:
        await self._connection.execute(_HISTORY)
        await self._connection.execute("SELECT pg_advisory_lock($1)", LOCK_KEY)
        try:
            yield
        finally:
            await self._connection.execute("SELECT pg_advisory_unlock($1)", LOCK_KEY)

    async def role_facts(self, names: Sequence[str]) -> list[RoleFacts]:
        return await read_role_facts(self._connection, names)

    async def create_role(self, name: str) -> None:
        await self._connection.execute(create_role_sql(name))

    async def applied(self) -> list[Applied]:
        rows = await self._connection.fetch("SELECT context, version, name, checksum FROM public.schema_migrations")
        return [Applied(r["context"], r["version"], r["name"], r["checksum"]) for r in rows]

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[_Tx]:
        async with self._connection.transaction():
            yield _Tx(self._connection)


def package_root() -> Path:
    """`src/socratic_ai_tutor`, where every context's package lives."""
    return Path(__file__).resolve().parents[2]


def discover(root: Path | None = None) -> tuple[list[MigrationFile], list[Problem]]:
    """Every `<root>/<context>/adapters/migrations/NNNN_name.sql`, and a problem for each file whose name is not a migration's."""
    base = root if root is not None else package_root()
    files: list[MigrationFile] = []
    problems: list[Problem] = []
    for directory in sorted(base.glob("*/adapters/migrations")):
        context = directory.parent.parent.name
        for path in sorted(directory.glob("*.sql")):
            try:
                files.append(MigrationFile.make(context, path.name, path.read_text(encoding="utf-8")))
            except ValueError:
                problems.append(Problem("bad-name", context))
    return files, problems
