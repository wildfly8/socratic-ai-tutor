"""What the family tests that run on a real PostgreSQL share (the throwaway server of `tests/pg.py`): the real migrations applied
the way the platform's migrator applies them (as the schema owner, roles first), login roles that are not superusers, and one
transaction in a role and a scope. Synthetic data only.

A superuser and a role with `BYPASSRLS` ignore row-level security whatever the tables say, so everything that checks isolation
connects as a login that is neither: `login_role` makes one that is a member of the platform's roles and has no privilege of its
own (`NOINHERIT`), so that a statement has the privileges of the role it names with `SET ROLE` and of no other.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg

from socratic_ai_tutor.family.adapters.pg_family import PgStorage
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import ensure_roles, migrate
from socratic_ai_tutor.platform.domain.migrations import MigrationFile

APP = "socratic_ai_tutor_app"
PURGE = "socratic_ai_tutor_purge"
NOTIFIER = "socratic_ai_tutor_notifier"
REVIEWER = "socratic_ai_tutor_reviewer"
ROLES = (APP, PURGE, NOTIFIER, REVIEWER)


def family_files() -> list[MigrationFile]:
    """The platform's and the family's real migration files, in the order the migrator applies them."""
    files, problems = discover()
    assert problems == []
    return [f for f in files if f.context in ("platform", "family")]


async def migrated(database: Any) -> asyncpg.Connection:
    """A superuser's connection to a fresh database in which the platform's migrator applied the platform's and the family's
    migrations: it creates the roles, applies each migration in a transaction of its own and lints the tables."""
    connection = await database.connect()
    await migrate(family_files(), PgMigrationStore(connection))
    return connection


async def migrated_with(database: Any, family_sql: dict[int, str], *, before: str = "") -> asyncpg.Connection:
    """The same, but with the text of some family migrations replaced (`family_sql`: version -> SQL) and applied as plain scripts,
    which is how the mutants of the schema are made: the migrator would refuse most of them, and what is under test is the
    tests' own verdict on the schema they leave. `before` is a script run after the roles exist and before any migration: the state
    of a database that the migration did not make (default privileges that open every new table to PUBLIC, say)."""
    connection = await database.connect()
    store = PgMigrationStore(connection)
    await ensure_roles(store)
    if before:
        await connection.execute(before)
    for file in family_files():
        sql = family_sql.get(file.version, file.sql) if file.context == "family" else file.sql
        await connection.execute(sql)
    return connection


async def login_role(owner: asyncpg.Connection, *member_of: str, inherit: bool = False) -> str:
    """A role that can connect (roles belong to the server, not to a database), a member of `member_of`. It has no privilege of
    its own unless `inherit`: a statement runs with the privileges of the role it names with `SET ROLE`."""
    name = "t_" + uuid.uuid4().hex[:10]
    options = "LOGIN " + ("INHERIT" if inherit else "NOINHERIT") + (f" IN ROLE {', '.join(member_of)}" if member_of else "")
    await owner.execute(f"CREATE ROLE {name} {options}")
    return name


def dsn_of(database: Any, role: str) -> str:
    return f"postgresql://{role}@/{database.name}?host={database.socket_dir}"


async def connect_as(database: Any, role: str) -> asyncpg.Connection:
    return await asyncpg.connect(host=database.socket_dir, user=role, database=database.name)


def pg_storage(database: Any, *, member_of: tuple[str, ...] = (APP, PURGE, NOTIFIER), pool_size: int = 16) -> PgStorage:
    """The family storage as the application uses it, on a fresh database: migrated by the platform's migrator, and reached through
    a login that is a member of `member_of` (by default the roles the services take: the application's, the purge's, the
    notifier's) and is no superuser. `reset` empties the tables with the owner's login."""

    async def prepare() -> str:
        owner = await migrated(database)
        try:
            return await login_role(owner, *member_of)
        finally:
            await owner.close()

    login = asyncio.run(prepare())
    return PgStorage(dsn_of(database, login), owner_dsn=database.dsn, pool_size=pool_size)


@contextlib.asynccontextmanager
async def acting(connection: asyncpg.Connection, role: str, *, learner: str | None = None,
                 guardian: str | None = None) -> AsyncIterator[asyncpg.Connection]:
    """One transaction in which `connection` behaves as `role`, in the scope of `learner` and `guardian` if they are named
    (PLT-P2 A3: the scope is the transaction's, `set_config(..., true)`). The role and the scope end with the transaction."""
    async with connection.transaction():
        await connection.execute(f"SET LOCAL ROLE {role}")
        if learner is not None:
            await connection.execute("SELECT set_config('app.learner_id', $1, true)", learner)
        if guardian is not None:
            await connection.execute("SELECT set_config('app.guardian_id', $1, true)", guardian)
        yield connection
