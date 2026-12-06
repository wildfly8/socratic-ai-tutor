"""The `tutoring_cp` schema against a real PostgreSQL 16 (specs/009-platform PLT-D39, T123, T124; PLT-P2 S6; 001 T163).

The migration `tutoring/adapters/migrations/0003_tutoring_cp.sql` is applied by the platform's migrator. What is checked:

- *catalog equivalence* (PLT-D39 (6)): the library's own `PostgresSaver.setup()` is run once, here and nowhere else, as the superuser, on a scratch
  schema of the same database, and the platform's tables are compared with what it made: the same tables, the same columns (type, nullability,
  default, order), the same keys, constraints and indexes, the same migration rows, and the only differences are the platform's additions, which
  are named: the learner column on three tables, its form check, and its index. A release of the library whose tables differ from the migration
  fails this test, and the answer is a new additive migration, never an edit of 0003;
- the additions themselves: forced row-level security on the three tables and none on `checkpoint_migrations`, the policies `by_learner`,
  `across_learners` and `purge` with their exact rules, and the grants of the four service roles (the application writes its own learner's
  rows, the purge role reads and deletes, nobody else has any right, no role has `TRUNCATE`, and `checkpoint_migrations` has no grant at all);
- the lint of the migrator reads the real catalog and finds the schema clean, refuses a later migration that adds a table without a learner
  column to it, and the migration can be run twice.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import DictRow

from socratic_ai_tutor.platform.adapters.pg_catalog import read_table_facts
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, migrate
from socratic_ai_tutor.platform.domain.migrations import MigrationFile
from socratic_ai_tutor.platform.domain.rls import errors_of, lint_tables
from tests.integration.platform.checkpoint_pg import CONTEXTS, SCHEMA, TABLES, CheckpointDeployment, deployed
from tests.pg import PgServer

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "integration"),
]

ALL_TABLES = ("checkpoint_migrations", *TABLES)
SCRATCH = "cp_library_scratch"
ROLES = ("socratic_ai_tutor_app", "socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer")
FORM_CHECK = "CHECK ((learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'::text))"


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


def catalog(owner: psycopg.Connection[DictRow], schema: str) -> dict[str, dict[str, Any]]:
    """What the catalog holds for the four tables of `schema`, with the schema's own name taken out of the index definitions."""
    found: dict[str, dict[str, Any]] = {}
    for table in ALL_TABLES:
        qualified = f"{schema}.{table}"
        columns = owner.execute(
            "SELECT a.attname AS name, format_type(a.atttypid, a.atttypmod) AS type, a.attnotnull AS not_null, "
            "pg_get_expr(d.adbin, d.adrelid) AS default FROM pg_attribute a "
            "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
            "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
            (qualified,),
        ).fetchall()
        constraints = owner.execute(
            "SELECT conname AS name, contype AS kind, pg_get_constraintdef(oid) AS definition FROM pg_constraint "
            "WHERE conrelid = %s::regclass ORDER BY conname",
            (qualified,),
        ).fetchall()
        indexes = owner.execute(
            "SELECT indexname AS name, indexdef AS definition FROM pg_indexes WHERE schemaname = %s AND tablename = %s ORDER BY indexname",
            (schema, table),
        ).fetchall()
        found[table] = {
            "columns": [dict(c) for c in columns],
            "constraints": [dict(c) for c in constraints],
            "indexes": [{"name": i["name"], "definition": i["definition"].replace(f" ON {schema}.", " ON <schema>.")} for i in indexes],
        }
    return found


@pytest.fixture(scope="module")
def libraries_own(deployment: CheckpointDeployment) -> Iterator[dict[str, dict[str, Any]]]:
    """The catalog of the tables that `PostgresSaver.setup()` makes, on a scratch schema of the same database: the one call of `setup()` in the repo."""
    with deployment.owner() as owner:
        owner.execute(f"CREATE SCHEMA {SCRATCH}")
        try:
            with psycopg.connect(deployment.dsn(), autocommit=True, prepare_threshold=0, row_factory=psycopg.rows.dict_row,
                                 options=f"-c search_path={SCRATCH}") as connection:
                PostgresSaver(connection).setup()
            yield catalog(owner, SCRATCH)
        finally:
            owner.execute(f"DROP SCHEMA {SCRATCH} CASCADE")


def by_name(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {i["name"]: i for i in items}


def test_the_platforms_tables_are_the_librarys_own_with_the_platforms_additions_and_nothing_else(
    deployment: CheckpointDeployment, libraries_own: dict[str, dict[str, Any]]
) -> None:
    with deployment.owner() as owner:
        platforms = catalog(owner, SCHEMA)
    assert set(platforms) == set(libraries_own) == set(ALL_TABLES)
    for table in ALL_TABLES:
        ours, theirs = platforms[table], libraries_own[table]
        added = ("learner_id",) if table in TABLES else ()
        # the columns: the library's, in its order, then the platform's learner column, last
        assert [c for c in ours["columns"] if c["name"] not in added] == theirs["columns"], f"{table}: columns"
        assert [c["name"] for c in ours["columns"]][len(theirs["columns"]):] == list(added), f"{table}: the platform's column comes last"
        # the keys and constraints: the library's, and the learner column's form check
        extra_constraints = [f"{table}_learner_id_check"] if added else []
        assert [c for c in ours["constraints"] if c["name"] not in extra_constraints] == theirs["constraints"], f"{table}: constraints"
        assert [c["definition"] for c in ours["constraints"] if c["name"] in extra_constraints] == [FORM_CHECK] * len(extra_constraints)
        # the indexes: the library's, and one on the learner column
        extra_indexes = [f"{table}_by_learner"] if added else []
        assert [i for i in ours["indexes"] if i["name"] not in extra_indexes] == theirs["indexes"], f"{table}: indexes"
        assert [i["definition"] for i in ours["indexes"] if i["name"] in extra_indexes] == [
            f"CREATE INDEX {table}_by_learner ON <schema>.{table} USING btree (learner_id)"
        ] * len(extra_indexes)


def test_the_learner_column_is_added_with_the_default_that_the_libraries_own_inserts_rely_on(deployment: CheckpointDeployment) -> None:
    with deployment.owner() as owner:
        platforms = catalog(owner, SCHEMA)
    for table in TABLES:
        learner = by_name(platforms[table]["columns"])["learner_id"]
        assert learner == {
            "name": "learner_id", "type": "text", "not_null": True, "default": "current_setting('app.learner_id'::text, true)"
        }


def test_the_migration_rows_are_the_ones_the_library_would_have_written_so_that_a_setup_would_find_nothing_to_do(deployment: CheckpointDeployment) -> None:
    with deployment.owner() as owner:
        rows = [r["v"] for r in owner.execute(f"SELECT v FROM {SCHEMA}.checkpoint_migrations ORDER BY v")]
    assert rows == list(range(len(PostgresSaver.MIGRATIONS))) == list(range(10))  # a new library migration breaks this: add a migration of `tutoring`


def test_row_level_security_is_forced_on_the_three_tables_and_absent_from_the_one_that_holds_version_numbers(deployment: CheckpointDeployment) -> None:
    with deployment.owner() as owner:
        rows = owner.execute(
            "SELECT relname, relrowsecurity AS enabled, relforcerowsecurity AS forced FROM pg_class WHERE relnamespace = %s::regnamespace "
            "AND relkind = 'r' ORDER BY relname",
            (SCHEMA,),
        ).fetchall()
    assert {r["relname"]: (r["enabled"], r["forced"]) for r in rows} == {
        "checkpoint_blobs": (True, True), "checkpoint_migrations": (False, False), "checkpoint_writes": (True, True), "checkpoints": (True, True)
    }


def test_the_policies_are_the_three_of_the_other_learner_tables_with_their_exact_rules(deployment: CheckpointDeployment) -> None:
    with deployment.owner() as owner:
        rows = owner.execute(
            "SELECT tablename, policyname, cmd, roles, qual, with_check FROM pg_policies WHERE schemaname = %s ORDER BY tablename, policyname", (SCHEMA,)
        ).fetchall()
    scoped = "(learner_id = current_setting('app.learner_id'::text, true))"
    expected = []
    for table in sorted(TABLES):
        expected += [
            (table, "across_learners", "SELECT", ["socratic_ai_tutor_purge"], "true", None),
            (table, "by_learner", "ALL", ["socratic_ai_tutor_app"], scoped, scoped),
            (table, "purge", "DELETE", ["socratic_ai_tutor_purge"], "true", None),
        ]
    assert [(r["tablename"], r["policyname"], r["cmd"], r["roles"], r["qual"], r["with_check"]) for r in rows] == expected


def test_the_roles_hold_exactly_the_grants_of_the_design(deployment: CheckpointDeployment) -> None:
    with deployment.owner() as owner:
        found: dict[tuple[str, str], set[str]] = {}
        for role in ROLES:
            for table in ALL_TABLES:
                granted = {
                    privilege
                    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
                    if (row := owner.execute("SELECT has_table_privilege(%s, %s, %s) AS yes", (role, f"{SCHEMA}.{table}", privilege)).fetchone())
                    and row["yes"]
                }
                found[(role, table)] = granted
        usage = {
            role: (
                owner.execute("SELECT has_schema_privilege(%s, %s, 'USAGE') AS u, has_schema_privilege(%s, %s, 'CREATE') AS c", (role, SCHEMA, role, SCHEMA))
                .fetchone()
            )
            for role in ROLES
        }
        public = owner.execute(
            "SELECT count(*) AS n FROM information_schema.role_table_grants WHERE table_schema = %s AND grantee = 'PUBLIC'", (SCHEMA,)
        ).fetchone()
    expected = {(role, table): set() for role in ROLES for table in ALL_TABLES}
    for table in TABLES:
        expected[("socratic_ai_tutor_app", table)] = {"SELECT", "INSERT", "UPDATE", "DELETE"}
        expected[("socratic_ai_tutor_purge", table)] = {"SELECT", "DELETE"}
    assert found == expected  # no role has TRUNCATE (it ignores row-level security), and none has any right on checkpoint_migrations
    assert usage == {
        "socratic_ai_tutor_app": {"u": True, "c": False}, "socratic_ai_tutor_purge": {"u": True, "c": False},
        "socratic_ai_tutor_notifier": {"u": False, "c": False}, "socratic_ai_tutor_reviewer": {"u": False, "c": False},
    }
    assert public == {"n": 0}


def test_the_migrators_lint_reads_the_real_catalog_and_finds_the_schema_clean(deployment: CheckpointDeployment) -> None:
    async def read() -> list[Any]:
        connection = await deployment.database.connect()
        try:
            return [t for t in await read_table_facts(connection) if t.schema == SCHEMA]
        finally:
            await connection.close()

    facts = asyncio.run(read())
    assert {t.name for t in facts} == {f"{SCHEMA}.{t}" for t in ALL_TABLES}
    assert errors_of(lint_tables(facts)) == ()


def test_a_later_migration_that_adds_a_table_without_a_learner_column_to_the_schema_is_refused_by_the_migrator_on_postgresql(
    deployment: CheckpointDeployment,
) -> None:
    extra = "CREATE TABLE tutoring_cp.checkpoint_extras (thread_id text NOT NULL, note text);"

    async def attempt() -> tuple[str, ...]:
        owner = await deployment.database.connect()
        try:
            files, _ = discover()
            files = [f for f in files if f.context in CONTEXTS]
            later = MigrationFile.make("tutoring", f"{max(f.version for f in files if f.context == 'tutoring') + 1:04d}_extra.sql", extra)
            with pytest.raises(MigrationRefused) as refused:
                await migrate([*files, later], PgMigrationStore(owner))
            exists = await owner.fetchval("SELECT to_regclass('tutoring_cp.checkpoint_extras') IS NOT NULL")
            return (*refused.value.codes, f"exists={exists}")
        finally:
            await owner.close()

    codes = asyncio.run(attempt())
    assert codes == ("rls:no-learner-column:tutoring_cp.checkpoint_extras", "exists=False")  # refused, and rolled back with the migration


def test_the_migration_can_be_run_a_second_time_without_changing_anything(deployment: CheckpointDeployment) -> None:
    migration = next(f for f in discover()[0] if f.key == ("tutoring", 3))
    assert migration.name == "tutoring_cp"
    with deployment.owner() as owner:
        owner.execute(
            f"INSERT INTO {SCHEMA}.checkpoints (thread_id, checkpoint_id, checkpoint, learner_id) VALUES ('thread-rerun', 'c1', '{{}}', 'learner-a')"
        )
        before = catalog(owner, SCHEMA)
        policies = owner.execute("SELECT policyname, tablename FROM pg_policies WHERE schemaname = %s ORDER BY 2, 1", (SCHEMA,)).fetchall()
        owner.execute(migration.sql)  # type: ignore[arg-type]
        assert catalog(owner, SCHEMA) == before
        assert owner.execute("SELECT policyname, tablename FROM pg_policies WHERE schemaname = %s ORDER BY 2, 1", (SCHEMA,)).fetchall() == policies
        assert owner.execute(f"SELECT learner_id FROM {SCHEMA}.checkpoints WHERE thread_id = 'thread-rerun'").fetchall() == [{"learner_id": "learner-a"}]
        assert [r["v"] for r in owner.execute(f"SELECT v FROM {SCHEMA}.checkpoint_migrations ORDER BY v")] == list(range(10))
        owner.execute(f"DELETE FROM {SCHEMA}.checkpoints WHERE thread_id = 'thread-rerun'")


def test_the_form_check_of_the_learner_column_refuses_what_is_not_an_id(deployment: CheckpointDeployment) -> None:
    refused = ("", " ", "learner a", "learner/a", "x" * 101, "learner\n", "ünïcode")
    with deployment.owner() as owner:
        for value in refused:
            with pytest.raises(psycopg.errors.CheckViolation):
                owner.execute(
                    f"INSERT INTO {SCHEMA}.checkpoints (thread_id, checkpoint_id, checkpoint, learner_id) VALUES ('t', 'c', '{{}}', %s)", (value,)
                )
        accepted = ("learner-a", "learner_a.1", "a:b", "x" * 100)
        for value in accepted:
            owner.execute(
                f"INSERT INTO {SCHEMA}.checkpoints (thread_id, checkpoint_id, checkpoint, learner_id) VALUES ('t', 'c', '{{}}', %s)", (value,)
            )
            owner.execute(f"DELETE FROM {SCHEMA}.checkpoints WHERE learner_id = %s", (value,))
        assert re.fullmatch(r"\d+", str(owner.execute(f"SELECT count(*) AS n FROM {SCHEMA}.checkpoints").fetchone()["n"]))  # type: ignore[index]
