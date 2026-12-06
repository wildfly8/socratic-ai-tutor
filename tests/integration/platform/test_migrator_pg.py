"""The migrator against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed): every
context's real migrations, the history, the lint read from the catalog inside the transaction, the lock, and the command line
(specs/009-platform T006, FR-PLT-9, PLT-D9, PLT-D12)."""

from __future__ import annotations

import asyncio
import os

import pytest

from socratic_ai_tutor.platform.adapters import migrate as cli
from socratic_ai_tutor.platform.adapters.pg_catalog import read_role_facts, read_table_facts
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, migrate
from socratic_ai_tutor.platform.domain.migrations import MigrationFile, plan
from socratic_ai_tutor.platform.domain.roles import ROLES, role_problems

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")


def run(coroutine):
    return asyncio.run(coroutine)


def real_files() -> list[MigrationFile]:
    files, problems = discover()
    assert problems == []
    return files


def test_the_migrations_of_every_context_are_found_and_form_a_plan_without_problems() -> None:
    files = real_files()
    contexts = {f.context for f in files}
    assert "platform" in contexts and "progress" in contexts and len(files) >= 4
    result = plan(files, [])
    assert result.problems == () and result.pending[0].context == "platform" and len(result.pending) == len(files)


@pytest.mark.invariant("PLT-P2", "integration")
def test_every_contexts_migrations_apply_to_an_empty_database_and_the_lint_finds_no_unprotected_learner_table(pg_database) -> None:
    files = real_files()

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            report = await migrate(files, PgMigrationStore(connection))
            assert len(report.applied) == len(files)
            history = await connection.fetch("SELECT context, version, checksum FROM public.schema_migrations ORDER BY context, version")
            assert {(r["context"], r["version"], r["checksum"]) for r in history} == {(f.context, f.version, f.checksum) for f in files}
            again = await migrate(files, PgMigrationStore(connection))
            assert again.applied == ()
            tables = {t.name: t for t in await read_table_facts(connection)}
            assert tables["progress.evidence"].protected and tables["progress.concept_state"].protected  # dynamic SQL counts
            assert not tables["public.outbox_deliveries"].protected and "learner_id" not in tables["public.outbox_deliveries"].columns
        finally:
            await connection.close()

    run(scenario())


def test_a_migration_that_changed_after_it_was_applied_is_refused(pg_database) -> None:
    files = [f for f in real_files() if f.context == "platform"]

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await migrate(files, PgMigrationStore(connection))
            edited = MigrationFile.make("platform", "0001_platform.sql", files[0].sql + "\n-- an edit after the fact\n")
            with pytest.raises(MigrationRefused) as raised:
                await migrate([edited, *files[1:]], PgMigrationStore(connection))
            assert raised.value.codes == ("changed:platform:1",)
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P2", "integration")
def test_a_learner_table_without_a_policy_is_refused_and_leaves_nothing_behind(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")
    open_table = MigrationFile.make("platform", "0002_probe.sql", "CREATE TABLE public.probe (learner_id text NOT NULL, note text);")
    unforced = MigrationFile.make(
        "platform", "0002_probe.sql", "CREATE TABLE public.probe (learner_id text NOT NULL, note text);\nALTER TABLE public.probe ENABLE ROW LEVEL SECURITY;")
    locked = MigrationFile.make(
        "platform", "0002_probe.sql",
        "CREATE TABLE public.probe (learner_id text NOT NULL, note text);\nALTER TABLE public.probe ENABLE ROW LEVEL SECURITY;\n"
        "ALTER TABLE public.probe FORCE ROW LEVEL SECURITY;\nCREATE POLICY by_learner ON public.probe USING (learner_id = current_setting('app.learner_id', true));")

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first], store)
            for bad, code in ((open_table, "rls-not-enabled"), (unforced, "rls-not-forced")):
                with pytest.raises(MigrationRefused) as raised:
                    await migrate([first, bad], store, exemptions={})
                assert raised.value.codes == (f"rls:{code}:public.probe",)
                assert await connection.fetchval("SELECT to_regclass('public.probe')") is None  # rolled back
                assert await connection.fetchval("SELECT count(*) FROM public.schema_migrations WHERE context = 'platform'") == 1
            report = await migrate([first, locked], store)
            assert [a.version for a in report.applied] == [2] and await connection.fetchval("SELECT to_regclass('public.probe')") is not None
        finally:
            await connection.close()

    run(scenario())


def test_a_policy_with_no_force_and_a_forced_table_with_no_policy_are_told_apart(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")
    forced_only = MigrationFile.make(
        "platform", "0002_probe.sql",
        "CREATE TABLE public.probe (learner_id text, note text);\nALTER TABLE public.probe ENABLE ROW LEVEL SECURITY;\n"
        "ALTER TABLE public.probe FORCE ROW LEVEL SECURITY;")

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first], store)
            with pytest.raises(MigrationRefused) as raised:
                await migrate([first, forced_only], store, exemptions={})
            assert raised.value.codes == ("rls:no-policy:public.probe",)
        finally:
            await connection.close()

    run(scenario())


def test_a_destructive_migration_is_refused_until_a_dated_amendment_approves_it(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")
    create = MigrationFile.make("platform", "0002_scratch.sql", "CREATE TABLE public.scratch (n integer);")
    drop = MigrationFile.make("platform", "0003_drop.sql", "DROP TABLE public.scratch;")
    approved = MigrationFile.make("platform", "0003_drop.sql", "-- destructive-approved: PLT-2026-11-29\nDROP TABLE public.scratch;")

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first, create], store)
            with pytest.raises(MigrationRefused) as raised:
                await migrate([first, create, drop], store)
            assert raised.value.codes == ("destructive:drop-table:platform:3",)
            assert await connection.fetchval("SELECT to_regclass('public.scratch')") is not None
            await migrate([first, create, approved], store)
            assert await connection.fetchval("SELECT to_regclass('public.scratch')") is None
        finally:
            await connection.close()

    run(scenario())


def test_two_migrators_never_run_at_once(pg_database) -> None:
    files = [f for f in real_files() if f.context == "platform"]

    async def scenario() -> None:
        holder, waiter = await pg_database.connect(), await pg_database.connect()
        try:
            async with PgMigrationStore(holder).exclusive():
                task = asyncio.create_task(migrate(files, PgMigrationStore(waiter)))
                await asyncio.sleep(0.6)
                assert not task.done()  # it waits for the lock the first one holds
            report = await asyncio.wait_for(task, 10)
            assert len(report.applied) == len(files)
        finally:
            await holder.close()
            await waiter.close()

    run(scenario())


def test_the_command_line_applies_the_migrations_and_never_prints_the_address(pg_database, capsys) -> None:
    secret_dsn = pg_database.dsn
    assert cli.main([], {}) == 2
    assert capsys.readouterr().out == "SOCRATIC_AI_TUTOR_DATABASE_URL is not set\n"
    assert cli.main([], {cli.ENV: secret_dsn}) == 0
    out = capsys.readouterr().out
    assert out.startswith("applied ") and "migration(s)" in out and secret_dsn not in out
    assert cli.main([], {cli.ENV: secret_dsn}) == 0 and capsys.readouterr().out.startswith("applied 0 migration(s)")


def test_the_command_line_says_when_it_cannot_connect(pg_database, capsys) -> None:
    missing = pg_database.dsn.replace(pg_database.name, "no_such_database")
    assert cli.main([], {cli.ENV: missing}) == 2
    out = capsys.readouterr().out
    assert out.startswith("cannot connect to the database (") and "no_such_database" not in out


# --- roles -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_roles_exist_before_any_context_migration_and_have_none_of_the_powers_over_isolation(pg_database) -> None:
    files = real_files()

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            first = await migrate(files, store)
            assert set(first.roles_created) <= set(ROLES)
            facts = await read_role_facts(connection, sorted(ROLES))
            assert sorted(f.name for f in facts) == sorted(ROLES) and role_problems(facts) == ()
            login = await connection.fetch("SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname = ANY($1::text[])", sorted(ROLES))
            assert {r["rolname"]: r["rolcanlogin"] for r in login} == dict.fromkeys(ROLES, False)
            assert (await migrate(files, store)).roles_created == ()  # idempotent
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P2", "integration")
def test_a_role_that_bypasses_row_level_security_stops_the_migrator_before_anything_is_applied(pg_database) -> None:
    files = [f for f in real_files() if f.context == "platform"]

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await migrate(files, PgMigrationStore(connection))  # the roles exist
            await connection.execute("ALTER ROLE socratic_ai_tutor_app BYPASSRLS")
            try:
                fresh = await pg_database.connect()
                try:
                    with pytest.raises(MigrationRefused) as raised:
                        await migrate([*files, MigrationFile.make("platform", "0002_more.sql", "CREATE TABLE public.more (n integer);")], PgMigrationStore(fresh))
                    assert raised.value.codes == ("roles:bypassrls:socratic_ai_tutor_app",)
                    assert await fresh.fetchval("SELECT to_regclass('public.more')") is None
                finally:
                    await fresh.close()
            finally:
                await connection.execute("ALTER ROLE socratic_ai_tutor_app NOBYPASSRLS")
        finally:
            await connection.close()

    run(scenario())


def test_a_context_migration_that_creates_a_role_is_refused_but_grants_on_its_tables_are_not(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")
    creates = MigrationFile.make("platform", "0002_role.sql", "CREATE ROLE socratic_ai_tutor_sneaky NOLOGIN;")
    grants = MigrationFile.make("platform", "0002_grants.sql", "CREATE TABLE public.shared_note (n integer);\nGRANT SELECT ON public.shared_note TO socratic_ai_tutor_app;")

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first], store)
            with pytest.raises(MigrationRefused) as raised:
                await migrate([first, creates], store)
            assert raised.value.codes == ("roles:create-role:platform:2",)
            assert await connection.fetchval("SELECT count(*) FROM pg_roles WHERE rolname = 'socratic_ai_tutor_sneaky'") == 0
            await migrate([first, grants], store)
            assert await connection.fetchval("SELECT has_table_privilege('socratic_ai_tutor_app', 'public.shared_note', 'SELECT')")
        finally:
            await connection.close()

    run(scenario())


# --- the shape of a policy -------------------------------------------------------------------------------------------------

_PROBE = "CREATE TABLE public.probe (learner_id text NOT NULL, note text);\nALTER TABLE public.probe ENABLE ROW LEVEL SECURITY;\nALTER TABLE public.probe FORCE ROW LEVEL SECURITY;\n"
_SCOPED = "CREATE POLICY by_learner ON public.probe USING (learner_id = current_setting('app.learner_id', true)) WITH CHECK (learner_id = current_setting('app.learner_id', true));\n"


@pytest.mark.invariant("PLT-P2", "integration")
def test_a_policy_that_opens_every_row_is_not_protection_and_the_cross_learner_roles_may_read_and_delete(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")

    def probe(extra: str) -> MigrationFile:
        return MigrationFile.make("platform", "0002_probe.sql", _PROBE + extra)

    async def refused(connection, store, extra: str) -> tuple[str, ...]:
        with pytest.raises(MigrationRefused) as raised:
            await migrate([first, probe(extra)], store, exemptions={})
        assert await connection.fetchval("SELECT to_regclass('public.probe')") is None  # rolled back
        return raised.value.codes

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first], store)
            assert await refused(connection, store, "CREATE POLICY open ON public.probe USING (true);") == (
                "rls:open-policy:open:public.probe", "rls:no-policy:public.probe")
            assert await refused(connection, store, _SCOPED + "CREATE POLICY open_read ON public.probe FOR SELECT USING (true);") == (
                "rls:open-policy:open_read:public.probe",)
            assert await refused(connection, store, _SCOPED + "CREATE POLICY app_read ON public.probe FOR SELECT TO socratic_ai_tutor_app USING (true);") == (
                "rls:open-policy:app_read:public.probe",)
            assert await refused(connection, store, _SCOPED + "CREATE POLICY purge_all ON public.probe FOR ALL TO socratic_ai_tutor_purge USING (true);") == (
                "rls:open-policy:purge_all:public.probe",)
            across = ("CREATE POLICY across ON public.probe FOR SELECT TO socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer, socratic_ai_tutor_purge USING (true);\n"
                      "CREATE POLICY purge ON public.probe FOR DELETE TO socratic_ai_tutor_purge USING (true);\n")
            report = await migrate([first, probe(_SCOPED + across)], store, exemptions={})
            assert [a.version for a in report.applied] == [2]
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P2", "integration")
def test_a_policy_that_a_setting_other_than_the_scope_opens_is_let_in_with_a_notice_read_from_the_catalog(pg_database) -> None:
    first = next(f for f in real_files() if f.context == "platform")
    by_role = MigrationFile.make(
        "platform", "0002_probe.sql",
        _PROBE + "CREATE POLICY visible ON public.probe USING (learner_id = current_setting('app.learner_id', true) OR current_setting('app.role', true) = 'ops') "
        "WITH CHECK (learner_id = current_setting('app.learner_id', true));\n",
    )

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            store = PgMigrationStore(connection)
            await migrate([first], store)
            report = await migrate([first, by_role], store, exemptions={})
            assert [(n.code, n.subject) for n in report.notices] == [("setting-bypass:visible", "public.probe")]
            assert [a.version for a in report.applied] == [2]
            facts = {t.name: t for t in await read_table_facts(connection)}
            assert facts["public.probe"].policies[0].other_settings == ("app.role",) and facts["public.probe"].protected
        finally:
            await connection.close()

    run(scenario())
