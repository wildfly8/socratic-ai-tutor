"""The facilitation schema on a real PostgreSQL 16 (specs/011-facilitation T001, T042; assumptions A1 and A2 of invariants.md, PLT-P2 S8): what
the schema itself guarantees to a login that is no superuser: row-level security forced by `app.class_id`, an append-only log, a command
applied once, gapless versions. Skipped where PostgreSQL 16 is not installed. The PostgreSQL store (`PgClassStore`) is a later pass; the
in-memory reference keeps the same guarantees. Synthetic data only."""

from __future__ import annotations

import asyncio
from typing import Any

import asyncpg
import pytest

from arkacademy.platform.adapters.pg_migrations import PgMigrationStore, discover
from arkacademy.platform.application.migrator import migrate
from arkacademy.platform.domain.migrations import CONTEXT_ORDER
from tests.fixtures.family.pg import APP, PURGE, connect_as, login_role

EVENT_SQL = ("INSERT INTO facilitation.events (class_id, version, event_id, cmd_id, cmd_seq, type_ref, at, payload) "
             "VALUES ($1, $2, $3, $4, 0, 'ClosingEntered@v1', now(), '{}'::jsonb)")


def files() -> list[Any]:
    found, problems = discover()
    assert problems == []
    return [f for f in found if f.context in ("platform", "facilitation")]


@pytest.fixture
def login(pg_database: Any):
    async def prepare() -> str:
        owner = await pg_database.connect()
        try:
            await migrate(files(), PgMigrationStore(owner), order=(*CONTEXT_ORDER, "facilitation"))  # 009's CONTEXT_ORDER lacks it: reported
            return await login_role(owner, APP, PURGE)
        finally:
            await owner.close()

    return asyncio.run(prepare())


async def acting(database: Any, login: str, role: str, class_id: str | None, *statements: tuple[str, tuple[Any, ...]]) -> list[Any]:
    connection = await connect_as(database, login)
    try:
        async with connection.transaction():
            await connection.execute(f"SET LOCAL ROLE {role}")
            if class_id is not None:
                await connection.execute("SELECT set_config('app.class_id', $1, true)", class_id)
            return [await connection.fetch(sql, *args) for sql, args in statements]
    finally:
        await connection.close()


def test_every_table_of_the_schema_but_the_outbox_has_forced_row_level_security_by_class(pg_database: Any, login: str) -> None:
    async def tables() -> dict[str, tuple[bool, bool]]:
        c = await pg_database.connect()
        try:
            rows = await c.fetch("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                 "WHERE n.nspname = 'facilitation' AND relkind = 'r'")
            policies = await c.fetch("SELECT tablename, qual, with_check FROM pg_policies WHERE schemaname = 'facilitation'")
        finally:
            await c.close()
        assert {p["tablename"] for p in policies} == {"events", "class_index", "checkpoints"}
        assert all("app.class_id" in p["qual"] and "app.class_id" in p["with_check"] for p in policies)
        return {r["relname"]: (r["relrowsecurity"], r["relforcerowsecurity"]) for r in rows}

    assert asyncio.run(tables()) == {"events": (True, True), "class_index": (True, True), "checkpoints": (True, True), "outbox": (False, False)}


@pytest.mark.invariant("FAC-I1", "integration")
def test_a_class_sees_and_writes_only_its_own_rows(pg_database: Any, login: str) -> None:
    asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-a", 1, "a:0", "cmd-1"))))
    asyncio.run(acting(pg_database, login, APP, "class-b", (EVENT_SQL, ("class-b", 1, "b:0", "cmd-1"))))
    seen = asyncio.run(acting(pg_database, login, APP, "class-a", ("SELECT class_id FROM facilitation.events", ())))[0]
    assert [r["class_id"] for r in seen] == ["class-a"]
    assert asyncio.run(acting(pg_database, login, APP, None, ("SELECT class_id FROM facilitation.events", ())))[0] == []
    with pytest.raises(asyncpg.PostgresError):
        asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-b", 2, "b:1", "cmd-2"))))


@pytest.mark.invariant("FAC-P4", "integration")
def test_the_database_refuses_a_command_applied_twice_a_lost_race_and_any_update_of_the_log(pg_database: Any, login: str) -> None:
    asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-a", 1, "a:0", "cmd-1"))))
    with pytest.raises(asyncpg.UniqueViolationError):
        asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-a", 2, "a:1", "cmd-1"))))
    asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-a", 2, "a:1", "cmd-2"))))
    with pytest.raises(asyncpg.UniqueViolationError):  # the writer that lost the race took a version another one has
        asyncio.run(acting(pg_database, login, APP, "class-a", (EVENT_SQL, ("class-a", 2, "a:2", "cmd-3"))))
    with pytest.raises(asyncpg.PostgresError):
        asyncio.run(acting(pg_database, login, APP, "class-a", ("UPDATE facilitation.events SET payload = '{}'::jsonb", ())))
    with pytest.raises(asyncpg.PostgresError):
        asyncio.run(acting(pg_database, login, APP, "class-a", ("DELETE FROM facilitation.events", ())))
