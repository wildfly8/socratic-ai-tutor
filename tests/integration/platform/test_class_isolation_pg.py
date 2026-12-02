"""PLT-P2, the group extension, against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed): a class
scope reaches its class's rows and no other's, an operator scope none, and nothing keyed by a child's record, as seen by the role the application
connects with (specs/009-platform PLT-P2 S6 to S8, PLT-D30, T061, T066, SC-PLT-9).

The database is the real one with the platform's migrations; the class store is stood in for by two tables of this test, made through the migrator
as a context's migration would be (its lint reads the catalog): `class_events` (a class table: symbolic state, tied to the class) and `class_roster`
(a class row keyed by a child: tied to the child, and visible to no class scope). Children's records are canaries in `child_notes`, a child-data
table. The sweep of every table for a canary finds none of a child's record in a class table, and finds one that is planted (it is not vacuous).
Synthetic data only.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import asyncpg
import pytest

from arkacademy.platform.adapters.pg_catalog import read_table_facts, sweep
from arkacademy.platform.adapters.pg_migrations import PgMigrationStore, discover
from arkacademy.platform.application.migrator import MigrationRefused, migrate
from arkacademy.platform.application.scope import scoped_transaction
from arkacademy.platform.domain.migrations import MigrationFile
from arkacademy.platform.domain.rls import errors_of, is_child_data, is_class_data, lint_tables
from arkacademy.shared.scope import ClassScope, LearnerScope, OperatorScope, ScopeError

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "integration"),
]

C1 = ClassScope("class-1", "op-1")  # type: ignore[arg-type]
C2 = ClassScope("class-2", "op-2")  # type: ignore[arg-type]
A1, A2, B1, C3 = "child-a1", "child-a2", "child-b1", "child-c1"
NICK = {A1: "ZQ0301 Minji", A2: "ZQ0302 Jun", B1: "ZQ0303 Sora"}
RECORD = {A1: "ZQ0311 interests: dinosaurs", A2: "ZQ0312 hesitates on 'brave'", B1: "ZQ0313 사과를 먹었어요", C3: "ZQ0314 trains"}

TABLES_SQL = """
CREATE TABLE public.class_events (class_id text NOT NULL, kind text NOT NULL, value text NOT NULL);
ALTER TABLE public.class_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.class_events FORCE ROW LEVEL SECURITY;
CREATE POLICY by_class ON public.class_events USING (class_id = current_setting('app.class_id', true))
    WITH CHECK (class_id = current_setting('app.class_id', true));
GRANT SELECT, INSERT, UPDATE ON public.class_events TO arkacademy_app;

CREATE TABLE public.class_roster (class_id text NOT NULL, child_id text NOT NULL, nickname text NOT NULL);
ALTER TABLE public.class_roster ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.class_roster FORCE ROW LEVEL SECURITY;
CREATE POLICY by_child ON public.class_roster USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
GRANT SELECT, INSERT, UPDATE ON public.class_roster TO arkacademy_app;

CREATE TABLE public.child_notes (child_id text NOT NULL, note text NOT NULL);
ALTER TABLE public.child_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.child_notes FORCE ROW LEVEL SECURITY;
CREATE POLICY by_child ON public.child_notes USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
GRANT SELECT, INSERT, UPDATE ON public.child_notes TO arkacademy_app;
"""


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def platform_files() -> list[MigrationFile]:
    files, problems = discover()
    assert problems == []
    return [f for f in files if f.context == "platform"]


def probe(sql: str) -> MigrationFile:
    return MigrationFile.make("platform", "0006_probe.sql", sql)


async def populated(pg_database: Any) -> tuple[Any, Any]:
    """The owner's connection (it bypasses nothing it should not: it is the migrator's) and the application's, after the class store's stand-in
    tables are made through the migrator and filled as a deployment's superuser would."""
    owner = await pg_database.connect()
    store = PgMigrationStore(owner)
    await migrate([*platform_files(), probe(TABLES_SQL)], store, exemptions={})
    for class_id, children in (("class-1", (A1, A2, B1)), ("class-2", (C3,))):
        for child in children:
            await owner.execute("INSERT INTO public.class_roster VALUES ($1, $2, $3)", class_id, child, NICK.get(child, "ZQ0304 Dae"))
            await owner.execute("INSERT INTO public.child_notes VALUES ($1, $2)", child, RECORD[child])
        await owner.execute("INSERT INTO public.class_events VALUES ($1, 'floor', $2)", class_id, f"{class_id} floor free")
        await owner.execute("INSERT INTO public.class_events VALUES ($1, 'phase', $2)", class_id, f"{class_id} phase 2")
    app = await pg_database.connect()
    await app.execute("SET ROLE arkacademy_app")
    return owner, app


# --- the lint, read from the catalog inside the migration -----------------------------------------------------------------------------------------


def test_the_migrator_lets_in_a_locked_class_table_and_a_child_keyed_class_row_under_the_childs_policy(pg_database: Any) -> None:
    async def scenario() -> None:
        owner, app = await populated(pg_database)
        try:
            tables = {t.name: t for t in await read_table_facts(owner)}
            assert is_class_data(tables["public.class_events"]) and tables["public.class_events"].class_violations() == ()
            assert is_child_data(tables["public.class_roster"]) and "class_id" in tables["public.class_roster"].columns
            assert tables["public.class_roster"].protected and errors_of(lint_tables(tables.values(), {})) == ()
        finally:
            await app.close()
            await owner.close()

    run(scenario())


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("CREATE TABLE public.t (class_id text NOT NULL, v text);", "rls-not-enabled"),
        ("CREATE TABLE public.t (class_id text NOT NULL, v text);\nALTER TABLE public.t ENABLE ROW LEVEL SECURITY;", "rls-not-forced"),
        ("CREATE TABLE public.t (class_id text NOT NULL, v text);\nALTER TABLE public.t ENABLE ROW LEVEL SECURITY;\n"
         "ALTER TABLE public.t FORCE ROW LEVEL SECURITY;", "no-policy"),
        ("CREATE TABLE public.t (class_id text NOT NULL, v text);\nALTER TABLE public.t ENABLE ROW LEVEL SECURITY;\n"
         "ALTER TABLE public.t FORCE ROW LEVEL SECURITY;\nCREATE POLICY open ON public.t USING (true);", "open-policy:open"),
        ("CREATE TABLE public.t (class_id text NOT NULL, child_id text NOT NULL);\nALTER TABLE public.t ENABLE ROW LEVEL SECURITY;\n"
         "ALTER TABLE public.t FORCE ROW LEVEL SECURITY;\n"
         "CREATE POLICY by_class ON public.t USING (class_id = current_setting('app.class_id', true));", "no-policy"),
    ],
    ids=["not-enabled", "not-forced", "no-policy", "open-policy", "child-rows-under-a-class-policy-only"],
)
def test_a_class_table_that_is_not_locked_is_refused_and_leaves_nothing_behind(pg_database: Any, sql: str, code: str) -> None:
    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate(platform_files(), store)
            with pytest.raises(MigrationRefused) as raised:
                await migrate([*platform_files(), probe(sql)], store, exemptions={})
            assert f"rls:{code}:public.t" in raised.value.codes
            assert await connection.fetchval("SELECT to_regclass('public.t')") is None  # rolled back
        finally:
            await connection.close()

    run(scenario())


# --- what the application's role sees under each scope ---------------------------------------------------------------------------------------------


def test_a_class_scope_reads_its_classs_rows_and_none_of_another_and_a_statement_with_no_scope_sees_none(pg_database: Any) -> None:
    async def scenario() -> None:
        owner, app = await populated(pg_database)
        try:
            assert await app.fetchval("SELECT count(*) FROM public.class_events") == 0
            for scope, other in ((C1, "class-2"), (C2, "class-1")):
                async with scoped_transaction(app, scope):
                    rows = await app.fetch("SELECT class_id, kind, value FROM public.class_events ORDER BY kind")
                    assert [(r["class_id"], r["kind"]) for r in rows] == [(scope.class_id, "floor"), (scope.class_id, "phase")]
                    assert not any(other in r["value"] for r in rows)
                    assert await app.execute(f"UPDATE public.class_events SET value = 'x' WHERE class_id = '{other}'") == "UPDATE 0"
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await app.execute(f"INSERT INTO public.class_events VALUES ('{other}', 'floor', 'planted')")
                assert await app.fetchval("SELECT count(*) FROM public.class_events") == 0  # the scope ended with its transaction
            async with scoped_transaction(app, C1):
                await app.execute("INSERT INTO public.class_events VALUES ('class-1', 'cue', 'a cue')")
            assert await owner.fetchval("SELECT count(*) FROM public.class_events WHERE class_id = 'class-1'") == 3
        finally:
            await app.close()
            await owner.close()

    run(scenario())


def test_a_class_scope_reaches_no_row_keyed_by_a_childs_record_and_an_operator_scope_reaches_no_table(pg_database: Any) -> None:
    async def scenario() -> None:
        owner, app = await populated(pg_database)
        try:
            async with scoped_transaction(app, C1):
                assert await app.fetchval("SELECT count(*) FROM public.class_roster") == 0  # keyed by a child: the class scope sees none
                assert await app.fetchval("SELECT count(*) FROM public.child_notes") == 0
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await app.execute("INSERT INTO public.class_roster VALUES ('class-1', 'child-a1', 'planted')")
            async with scoped_transaction(app, LearnerScope(A1)):  # type: ignore[arg-type]
                assert [r["child_id"] for r in await app.fetch("SELECT child_id FROM public.class_roster")] == [A1]
                assert await app.fetchval("SELECT count(*) FROM public.class_events") == 0  # a child's scope reaches no class's rows either
            with pytest.raises(ScopeError, match="^a class operator's scope reaches no child's record$"):
                async with scoped_transaction(app, OperatorScope("op-1")):  # type: ignore[arg-type, call-overload]
                    pass
            assert await owner.fetchval("SELECT count(*) FROM public.class_roster") == 4
        finally:
            await app.close()
            await owner.close()

    run(scenario())


# --- the canary sweep over the class store ---------------------------------------------------------------------------------------------------------


def test_the_sweep_finds_no_childs_record_in_a_class_table_and_finds_one_that_is_planted(pg_database: Any) -> None:
    async def scenario() -> None:
        owner, app = await populated(pg_database)
        try:
            canaries = {child: [text] for child, text in RECORD.items()}
            found = await sweep(owner, canaries)
            assert found and all(not f.foreign for f in found)  # each record appears in its child's rows, nowhere else
            assert {f.table for f in found} == {"public.child_notes"}
            assert not [f for f in found if f.table in ("public.class_events", "public.class_timers", "public.class_roster")]
            await owner.execute("INSERT INTO public.class_events VALUES ('class-1', 'cue', $1)", f"leaked: {RECORD[A1]}")
            planted = await sweep(owner, canaries)
            assert [(f.table, f.canary_owner, f.foreign) for f in planted if f.foreign] == [("public.class_events", A1, True)]
        finally:
            await app.close()
            await owner.close()

    run(scenario())
