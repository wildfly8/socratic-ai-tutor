"""The processor registry in a real PostgreSQL 16: immutable rows, hashes checked at load, and the startup check over what was
loaded (specs/009-platform T015, PLT-D13; 004 FAM-D11, FAM-P2)."""

from __future__ import annotations

import asyncio
import os

import pytest

from socratic_ai_tutor.family.contracts import ProcessorEntry, RegistryRow, entry_hash
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.adapters.pg_registry import load_registry, registry_insert_sql
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.model_gateway import Routes, RouteSpec
from socratic_ai_tutor.platform.application.processors import ProcessorDeclaration, RegistryCorrupt, StartupCheckFailed, ensure_startup

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory registry; PostgreSQL runs in the normal suite")

CLAUDE = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies", ("redacted transcript", "tutor draft"))
SPEECH = ProcessorEntry("speech-platform", "Speech Vendor", "eu-central", ("stt.speech-platform.example",), "recognition", ("learner speech audio",))


def run(coroutine):
    return asyncio.run(coroutine)


async def prepared(pg_database):
    connection = await pg_database.connect()
    await migrate([f for f in discover()[0] if f.context == "platform"], PgMigrationStore(connection))
    return connection


@pytest.mark.invariant("PLT-P1", "integration")
def test_the_registry_loads_what_a_reviewed_migration_inserted_and_serves_it_to_the_startup_check(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            await connection.execute(registry_insert_sql(RegistryRow(CLAUDE, frozenset({"core"}))))
            await connection.execute(registry_insert_sql(RegistryRow(SPEECH, frozenset({"core", "audio"}), active=False)))
            registry = await load_registry(connection)
            assert {r.entry for r in registry.rows()} == {CLAUDE, SPEECH}
            assert registry.get(entry_hash(CLAUDE)).scopes == {"core"} and not registry.get(entry_hash(SPEECH)).active  # type: ignore[union-attr]
            assert registry.required_for(frozenset({"core", "audio"})) == {entry_hash(CLAUDE)}  # a retired entry is not required
            ensure_startup(registry, Routes([RouteSpec.of(CLAUDE, "tutoring.realize", "claude-opus-5-5")]).declarations())
            moved = ProcessorEntry("claude-api", "Anthropic, PBC", "global", CLAUDE.endpoints, CLAUDE.purpose, CLAUDE.data_categories)
            with pytest.raises(StartupCheckFailed):  # the vendor moved its processing: a new entry, which nobody has been shown
                ensure_startup(registry, [ProcessorDeclaration(moved, moved.endpoints, "global")])
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_an_entry_never_changes_and_is_never_deleted_only_its_active_flag_moves(pg_database) -> None:
    async def scenario() -> None:
        import asyncpg

        connection = await prepared(pg_database)
        try:
            await connection.execute(registry_insert_sql(RegistryRow(CLAUDE, frozenset({"core"}))))
            digest = entry_hash(CLAUDE)
            for statement in ("UPDATE public.processor_registry SET region = 'global'", "UPDATE public.processor_registry SET endpoints = ARRAY['other.example']",
                              "UPDATE public.processor_registry SET scopes = ARRAY['core', 'audio']", "UPDATE public.processor_registry SET purpose = 'something else'",
                              "UPDATE public.processor_registry SET retention = 'kept forever'",
                              "UPDATE public.processor_registry SET entry_hash = repeat('a', 64)", "DELETE FROM public.processor_registry"):
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await connection.execute(statement)
            await connection.execute("UPDATE public.processor_registry SET active = false")
            assert not (await load_registry(connection)).get(digest).active  # type: ignore[union-attr]
            with pytest.raises(asyncpg.UniqueViolationError):
                await connection.execute(registry_insert_sql(RegistryRow(CLAUDE, frozenset({"audio"}))))
            for bad in ("INSERT INTO public.processor_registry VALUES ('x', 'a', 'b', 'c', '{}', 'd', '{e}', '{core}', true, now())",
                        "INSERT INTO public.processor_registry VALUES (repeat('b', 64), 'a', 'b', 'c', '{h}', 'd', '{e}', '{camera}', true, now())",
                        "INSERT INTO public.processor_registry VALUES (repeat('b', 64), ' ', 'b', 'c', '{h}', 'd', '{e}', '{core}', true, now())"):
                with pytest.raises(asyncpg.CheckViolationError):
                    await connection.execute(bad)
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_an_entry_that_states_a_retention_keeps_it_and_one_that_states_none_keeps_its_old_identity(pg_database) -> None:
    kept = ProcessorEntry(
        "claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies", ("redacted transcript", "tutor draft"), "deleted after 30 days")

    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            await connection.execute(registry_insert_sql(RegistryRow(CLAUDE, frozenset({"core"}))))
            await connection.execute(registry_insert_sql(RegistryRow(kept, frozenset({"core"}))))
            loaded = await load_registry(connection)
            assert loaded.get(entry_hash(CLAUDE)).entry.retention == "" and loaded.get(entry_hash(kept)).entry.retention == "deleted after 30 days"  # type: ignore[union-attr]
            assert entry_hash(CLAUDE) != entry_hash(kept)
            await connection.execute("ALTER TABLE public.processor_registry DISABLE TRIGGER processor_registry_guard")
            await connection.execute("UPDATE public.processor_registry SET retention = 'kept forever' WHERE retention <> ''")  # behind the trigger's back
            with pytest.raises(RegistryCorrupt, match="^a registry row's hash is not the hash of its content$"):
                await load_registry(connection)
        finally:
            await connection.close()

    run(scenario())


def test_a_row_that_was_changed_behind_the_triggers_back_is_refused_at_load(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            await connection.execute(registry_insert_sql(RegistryRow(CLAUDE, frozenset({"core"}))))
            await connection.execute("ALTER TABLE public.processor_registry DISABLE TRIGGER processor_registry_guard")
            await connection.execute("UPDATE public.processor_registry SET region = 'global'")  # the owner tampers with it
            with pytest.raises(RegistryCorrupt, match="^a registry row's hash is not the hash of its content$"):
                await load_registry(connection)
        finally:
            await connection.close()

    run(scenario())


def test_an_empty_registry_loads_and_every_declaration_is_then_unknown(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            registry = await load_registry(connection)
            assert registry.rows() == ()
            with pytest.raises(StartupCheckFailed, match="^processor check failed: unknown-entry:claude-api$"):
                ensure_startup(registry, Routes([RouteSpec.of(CLAUDE, "tutoring.realize", "claude-opus-5-5")]).declarations())
        finally:
            await connection.close()

    run(scenario())
