"""PLT-P2 against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed): one learner's data never
reaches another learner or another family, as seen by the role the application connects with (specs/009-platform PLT-P2 S2, A3, T021).

The database is the real one: every context's migrations applied by the platform's migrator (`family`, `progress`, `safety`, `evaluation`,
`platform`), and two households with siblings in it (`household-a`: `guardian-a` with `child-a1` and `child-a2`; `household-b`:
`guardian-b` with `child-b1`), every value of a child's data a unique canary (`ZQ0201 ...`, in English and Korean, with a phone number and
an address among them). The application connects as a login account that is a member of `socratic_ai_tutor_app` (what a deployment does, PLT-Q1):
not a superuser, not `BYPASSRLS`, not the owner of a table, so row-level security applies to it. Data is put in by the deployment's
superuser, which bypasses it, as a migration or an import would.

What is checked: the role is subject to row-level security and a superuser is not (`assert_rls_enforced`); every child-data table of every
schema shows a scope only that child's rows, and a statement with no scope sees none; a guardian's scope sees the household's profiles and
no child's gate or progress row (one child is reached by narrowing the scope, S5); a write for another child is refused and an update or
delete of another child's row changes nothing; a scope ends with its transaction; the owner of a table does not bypass forced security;
a sweep of every table of every schema finds each canary only in rows of its child, and finds a planted leak (the sweep is not vacuous);
the prompts the realizer sends to the model gateway's test double, and the telemetry that a lesson exports, hold no other child's canary
(and the telemetry none at all); the roles that cross children read and delete only, on a table of the test's own (so that no
context's grants are assumed). The last test applies the real SQL without the migrator, so that the isolation is checked on what the SQL does and not on what the lint saw.

`progress` and `outcomes` have no GRANT yet: the test grants the application role what a deployment's grants will (T040).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import asyncpg
import pytest

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedModel, reply_for
from socratic_ai_tutor.platform.adapters.pg_catalog import read_table_facts, sweep
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import ensure_roles, migrate
from socratic_ai_tutor.platform.application.scope import RlsNotEnforced, assert_rls_enforced, scoped_transaction
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.model import ModelReply, ModelRequest
from socratic_ai_tutor.platform.domain.migrations import MigrationFile, plan
from socratic_ai_tutor.platform.domain.rls import is_child_data
from socratic_ai_tutor.platform.domain.scoped import ScopedValue, require_scope
from socratic_ai_tutor.platform.domain.telemetry import Level, wire_form
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import ChildId, GuardianId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.pg import PgDatabase
from tests.property.platform.oracles import foreign, leaked, text_of
from tests.property.platform.strategies import Node

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "integration"),
]

A1, A2, B1 = "child-a1", "child-a2", "child-b1"
GA, GB = "guardian-a", "guardian-b"
CHILDREN = (A1, A2, B1)
HOUSEHOLDS = {"household-a": (GA, (A1, A2)), "household-b": (GB, (B1,))}
NICKNAME = {A1: "ZQ0201 Minji", A2: "ZQ0202 Jun", B1: "ZQ0203 Sora"}
INTERESTS = {A1: ["ZQ0211 dinosaurs", "ZQ0212 공룡"], A2: ["ZQ0221 trains", "ZQ0222 기차"], B1: ["ZQ0231 stars", "ZQ0232 별"]}
SAID = {A1: "ZQ0241 사과를 먹었어요", A2: "ZQ0242 I live at 12 Oak Street", B1: "ZQ0243 010-1234-5678"}
ITEM = {A1: "zqa1apple", A2: "zqa2apple", B1: "zqb1apple"}  # shaped like an id, for the columns that only take ids
CONTACT = {GA: "ZQ0251 parent-a@example.test", GB: "ZQ0252 parent-b@example.test"}
TELEMETRY_ID = {A1: "child-synthetic-1", A2: "child-synthetic-2", B1: "child-synthetic-3"}  # the shape of an id that telemetry accepts
CANARIES = {child: [NICKNAME[child], *INTERESTS[child], SAID[child], ITEM[child]] for child in CHILDREN}
OWNER_OF = {canary: child for child, strings in CANARIES.items() for canary in strings}
EVERY_CANARY = [*OWNER_OF, *CONTACT.values()]
NOW = datetime(2026, 11, 29, 17, 0, tzinfo=UTC)
TODAY = date(2026, 11, 29)

MISSING_GRANTS = """
SELECT DISTINCT n.nspname AS schema_name FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'public')
   AND NOT has_table_privilege('socratic_ai_tutor_app', c.oid, 'SELECT')
"""


def learner(child: str) -> LearnerScope:
    return LearnerScope(ChildId(child))


def guardian_scope(guardian: str) -> GuardianScope:
    return GuardianScope(GuardianId(guardian), frozenset(ChildId(child) for child in HOUSEHOLDS_OF_GUARDIAN[guardian]))


HOUSEHOLDS_OF_GUARDIAN = {guardian: kids for guardian, kids in HOUSEHOLDS.values()}


async def grant_what_a_deployment_will_grant(owner: asyncpg.Connection) -> None:
    """A schema whose migration grants the application role nothing (`progress`, `outcomes`: T040) gets what a deployment's grants will
    give it; the schemas that grant their own tables are left as their migrations made them."""
    for row in await owner.fetch(MISSING_GRANTS):
        schema = row["schema_name"]
        await owner.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO socratic_ai_tutor_app')
        await owner.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO socratic_ai_tutor_app')


async def seed(c: asyncpg.Connection) -> None:
    """Two households and siblings: rows for every child in every table that holds a child's data, put in by the superuser."""
    for household, (guardian, kids) in HOUSEHOLDS.items():
        await c.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, $2::text[])", household, [guardian])
        await c.execute(
            "INSERT INTO family.guardians (guardian_id, household_id, position, channel, contact) VALUES ($1, $2, 0, 'email', $3)",
            guardian, household, CONTACT[guardian],
        )
        for position, child in enumerate(kids):
            await c.execute(
                "INSERT INTO family.children (child_id, household_id, position, nickname, age_band, interests) VALUES ($1, $2, $3, $4, 5, $5::text[])",
                child, household, position, NICKNAME[child], INTERESTS[child],
            )
            await c.execute("INSERT INTO family.child_gate (child_id) VALUES ($1)", child)
            await c.execute("INSERT INTO family.gate_ledger (child_id, day, limit_s, used_s) VALUES ($1, $2, 1200, 60)", child, TODAY)
            await c.execute(
                "INSERT INTO family.gate_log (child_id, seq, event_type, version, occurred_at, data) VALUES ($1, 0, 'ChildCreated', 1, $2, $3::jsonb)",
                child, NOW, json.dumps({"note": SAID[child]}, ensure_ascii=False),
            )
            await c.execute(
                "INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure, vpc_ref) "
                "VALUES ($1, 1, 'granted', $2, $3, ARRAY['core'], ARRAY['claude-api'], 'vpc-1')",
                child, guardian, NOW,
            )
            await c.execute("INSERT INTO family.entitlements (child_id, kind, since) VALUES ($1, 'pilot', $2)", child, NOW)
            await c.execute("INSERT INTO family.reconsent_requests (child_id, missing, asked_at) VALUES ($1, ARRAY['claude-api'], $2)", child, NOW)
            await c.execute("INSERT INTO family.purge_jobs (child_id, requested_at, due_at) VALUES ($1, $2, $3)", child, NOW, NOW + timedelta(days=7))
            await c.execute("INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ($1, 'progress', $2)", child, NOW)
            await c.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 1)", child)
            await c.execute(
                "INSERT INTO progress.evidence (learner_id, event_id, seq, session_id, item_id, item_version, kind, outcome, occurred_at, local_day) "
                "VALUES ($1, $2, 1, $3, $4, 1, 'introduction', 'answered', $5, $6)",
                child, f"ev-{child}-1", f"sess-{child}", ITEM[child], NOW, TODAY,
            )
            await c.execute(
                "INSERT INTO progress.lessons (learner_id, event_id, seq, session_id, closed_at, local_day, completed, active_seconds) "
                "VALUES ($1, $2, 2, $3, $4, $5, true, 300)",
                child, f"ev-{child}-2", f"sess-{child}", NOW, TODAY,
            )
            await c.execute(
                "INSERT INTO progress.word_state (learner_id, item_id, state, box, last_at, next_at, last_key_at, last_key_event, last_version) "
                "VALUES ($1, $2, 'Introduced', 1, $3, $3, $3, $4, 1)",
                child, ITEM[child], NOW, f"ev-{child}-1",
            )
            await c.execute(
                "INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 1, $2::jsonb)",
                child, json.dumps({"mastered": [ITEM[child]], "note": SAID[child]}, ensure_ascii=False),
            )
            await c.execute(
                "INSERT INTO progress.processed_events (event_id, topic, handled, learner_id) VALUES ($1, 'tutoring.evidence', 'applied', $2)",
                f"ev-{child}-1", child,
            )
            await c.execute(
                "INSERT INTO outcomes.event_log (stream, seq, scope, child_id, type, payload) VALUES ($1, 1, 'child', $2, 'assessment.Administered', $3::jsonb)",
                f"assessment:{child}", child, json.dumps({"said": SAID[child]}, ensure_ascii=False),
            )
            await c.execute(
                "INSERT INTO outcomes.enrollment_state (child_id, seq, participant_key, arm, stratum, consent_epoch, assent_at, enrolled_at, status) "
                "VALUES ($1, $2, $3, 'A', 'typical', 1, $4, $4, 'Active')",
                child, CHILDREN.index(child) + 1, f"pk-{child}", NOW,
            )
            await c.execute("INSERT INTO outcomes.ledger_session (child_id, session_id, words) VALUES ($1, $2, $3::text[])", child, f"sess-{child}", [ITEM[child]])
            await c.execute("INSERT INTO outcomes.child_lock (child_id) VALUES ($1)", child)
            await c.execute(
                "INSERT INTO tutoring.events (session_id, version, event_id, cmd_id, cmd_seq, learner_id, type_ref, at, payload) "
                "VALUES ($1, 1, $2, $3, 0, $4, 'SessionStarted@v1', $5, $6::jsonb)",
                f"tsess-{child}", f"tev-{child}", f"tcmd-{child}", child, NOW, json.dumps({"said": SAID[child]}, ensure_ascii=False),
            )
            await c.execute(
                "INSERT INTO tutoring.session_index (session_id, learner_id, status, updated_at, plan_id) VALUES ($1, $2, 'Active', $3, $4)",
                f"tsess-{child}", child, NOW, f"plan-{child}",
            )
            await c.execute(
                "INSERT INTO tutoring.checkpoints (session_id, learner_id, state) VALUES ($1, $2, $3::jsonb)",
                f"tsess-{child}", child, json.dumps({"draft": SAID[child]}, ensure_ascii=False),
            )
            await c.execute(
                "INSERT INTO safety.incidents (incident_id, seq, type, data, source_event_id, child_id) "
                "VALUES ($1, 0, 'IncidentOpened@v1', $2::jsonb, $3, $4)",
                f"inc-{child}", json.dumps({"excerpt": SAID[child]}, ensure_ascii=False), f"src-{child}", child,
            )


@dataclass
class Deployment:
    owner: asyncpg.Connection  # the deployment's superuser: it migrates and seeds, and reads everything
    database: PgDatabase
    login: str  # a login account that is a member of socratic_ai_tutor_app: what the application connects as
    opened: list[asyncpg.Connection] = field(default_factory=list)

    async def connect_as(self, role: str) -> asyncpg.Connection:
        connection = await asyncpg.connect(host=self.database.socket_dir, user=role, database=self.database.name)
        self.opened.append(connection)
        return connection

    async def app(self) -> asyncpg.Connection:
        return await self.connect_as(self.login)


@asynccontextmanager
async def deployment(database: PgDatabase, *, through_migrator: bool = True) -> AsyncIterator[Deployment]:
    """The real schema (applied by the migrator, or, with `through_migrator=False`, statement by statement with no lint), the
    application's login account, and two households with siblings."""
    owner = await database.connect()
    login = "ark_login_" + uuid.uuid4().hex[:10]
    deployed = Deployment(owner, database, login)
    try:
        files, problems = discover()
        assert problems == []
        if through_migrator:
            await migrate(files, PgMigrationStore(owner))
        else:
            await ensure_roles(PgMigrationStore(owner))
            for migration in plan(files, []).pending:
                await owner.execute(migration.sql)
        await grant_what_a_deployment_will_grant(owner)
        await owner.execute(f'CREATE ROLE "{login}" LOGIN IN ROLE socratic_ai_tutor_app')
        await seed(owner)
        yield deployed
    finally:
        for connection in deployed.opened:
            await connection.close()
        await owner.execute(f'DROP ROLE IF EXISTS "{login}"')
        await owner.close()


def run(coroutine):
    return asyncio.run(coroutine)


async def visible(connection: asyncpg.Connection, scope: LearnerScope | GuardianScope, table: str, column: str) -> set[str]:
    """The values of `column` in the rows of `table` that a statement with no WHERE sees under `scope`."""
    async with scoped_transaction(connection, scope):
        rows = await connection.fetch(f"SELECT DISTINCT {column}::text AS value FROM {table}")
    return {row["value"] for row in rows}


async def child_tables(connection: asyncpg.Connection) -> list[tuple[str, str | None]]:
    """Every table that holds a child's or a guardian's rows, by the catalog, and the column that names the child (None: a guardian's)."""
    found = []
    for table in await read_table_facts(connection):
        if is_child_data(table):
            found.append((table.name, next((c for c in ("child_id", "learner_id") if c in table.columns), None)))
    return found


async def assert_every_child_table_shows_a_scope_only_its_own_child(d: Deployment) -> None:
    tables = await child_tables(d.owner)
    names = {name for name, _ in tables}
    assert {"progress.evidence", "progress.word_state", "family.children", "family.child_gate", "safety.incidents"} <= names
    app = await d.app()
    for name, column in tables:
        if column is None:
            continue
        rows = await d.owner.fetchval(f"SELECT array_agg(DISTINCT {column}::text) FROM {name}")
        assert set(rows or []) == set(CHILDREN), f"{name}: the test has no rows for every child (add them to seed())"  # not vacuous
        assert await app.fetchval(f"SELECT count(*) FROM {name}") == 0, f"{name}: a statement with no scope saw rows"
        for child in CHILDREN:
            assert await visible(app, learner(child), name, column) == {child}, f"{name}: a scope saw more than its own child"


# --- the role ----------------------------------------------------------------------------------------------------------------


def test_the_application_role_is_subject_to_row_level_security_and_a_superuser_is_not(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            await assert_rls_enforced(app)
            assert await app.fetchval("SELECT current_user") == d.login
            facts = await app.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            assert (facts["rolsuper"], facts["rolbypassrls"]) == (False, False)
            with pytest.raises(RlsNotEnforced):
                await assert_rls_enforced(d.owner)

    run(scenario())


# --- two households, siblings -------------------------------------------------------------------------------------------------


def test_every_child_table_of_every_schema_shows_a_scope_only_its_own_child_and_no_scope_nothing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            await assert_every_child_table_shows_a_scope_only_its_own_child(d)

    run(scenario())


def test_without_the_migrators_lint_the_real_sql_still_isolates_every_child_table(pg_database) -> None:
    """The real SQL applied statement by statement, no lint, no migrator: what it does is what is checked, not what the lint saw."""

    async def scenario() -> None:
        async with deployment(pg_database, through_migrator=False) as d:
            await assert_every_child_table_shows_a_scope_only_its_own_child(d)

    run(scenario())


def test_a_guardians_scope_sees_the_household_and_no_childs_gate_or_progress_and_one_child_is_reached_by_narrowing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            tables = await child_tables(d.owner)
            for guardian, (household, kids) in {g: (h, ks) for h, (g, ks) in HOUSEHOLDS.items()}.items():
                scope = guardian_scope(guardian)
                assert await visible(app, scope, "family.children", "child_id") == set(kids)  # siblings: both, to their own guardian
                assert await visible(app, scope, "family.guardians", "guardian_id") == {guardian}
                assert await visible(app, scope, "family.households", "household_id") == {household}
                for name, column in tables:
                    if column is not None and name != "family.children":
                        assert await visible(app, scope, name, column) == set(), f"{name}: a guardian's scope saw a child's rows"
                for child in kids:  # a report or a portal view is one child's: the scope is narrowed to it first
                    assert await visible(app, scope.learner(child), "progress.evidence", "learner_id") == {child}
                for other in set(CHILDREN) - set(kids):
                    with pytest.raises(ScopeError):
                        scope.learner(other)
            assert await visible(app, learner(A1), "family.children", "child_id") == {A1}  # a child reads its own profile, not its sibling's
            assert await app.fetchval("SELECT count(*) FROM family.guardians") == 0

    run(scenario())


def test_a_write_for_another_child_is_refused_and_an_update_or_delete_of_another_childs_row_changes_nothing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            async with scoped_transaction(app, learner(A1)):
                assert await app.execute("UPDATE progress.learner SET version = version + 1 WHERE learner_id = $1", B1) == "UPDATE 0"
                assert await app.execute("DELETE FROM progress.learner WHERE learner_id = $1", A2) == "DELETE 0"
                assert await app.execute("UPDATE progress.learner SET version = version + 1") == "UPDATE 1"  # no WHERE: its own row only
            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):  # row-level security refuses the new row
                async with scoped_transaction(app, learner(A1)):
                    await app.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 0)", "child-new")
            async with scoped_transaction(app, learner("child-new")):  # the same row, for its own child
                assert await app.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 0)", "child-new") == "INSERT 0 1"
            versions = {r["learner_id"]: r["version"] for r in await d.owner.fetch("SELECT learner_id, version FROM progress.learner")}
            assert versions == {A1: 2, A2: 1, B1: 1, "child-new": 0}

    run(scenario())


def test_a_scope_ends_with_its_transaction_and_the_next_request_on_the_connection_starts_with_none(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            async with scoped_transaction(app, learner(A1)):
                assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 1
            assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 0
            assert await app.fetchval("SELECT current_setting('app.child_id', true)") in (None, "")
            with pytest.raises(RuntimeError):
                async with scoped_transaction(app, learner(A2)):
                    assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 1
                    raise RuntimeError("the request failed")
            assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 0
            async with scoped_transaction(app, learner(B1)):
                assert await app.fetchval("SELECT array_agg(learner_id::text) FROM progress.evidence") == [B1]

    run(scenario())


def test_the_owner_of_a_table_does_not_bypass_forced_row_level_security(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            owner_role = "ark_owner_" + uuid.uuid4().hex[:10]
            await d.owner.execute(f'CREATE ROLE "{owner_role}" LOGIN')
            try:
                await d.owner.execute(f'GRANT USAGE ON SCHEMA progress TO "{owner_role}"')
                await d.owner.execute(f'ALTER TABLE progress.evidence OWNER TO "{owner_role}"')
                owner_connection = await d.connect_as(owner_role)
                await assert_rls_enforced(owner_connection)
                assert await owner_connection.fetchval("SELECT count(*) FROM progress.evidence") == 0
                assert await visible(owner_connection, learner(A1), "progress.evidence", "learner_id") == {A1}
                await d.owner.execute("ALTER TABLE progress.evidence NO FORCE ROW LEVEL SECURITY")  # what 'forced' is for
                assert await owner_connection.fetchval("SELECT count(*) FROM progress.evidence") == 3
            finally:
                await d.owner.execute(f'REASSIGN OWNED BY "{owner_role}" TO postgres')
                await d.owner.execute(f'DROP OWNED BY "{owner_role}"')
                await d.owner.execute(f'DROP ROLE "{owner_role}"')

    run(scenario())


# --- canaries --------------------------------------------------------------------------------------------------------------------


def test_a_sweep_of_every_table_of_every_schema_finds_each_canary_only_in_rows_of_its_child_and_finds_a_planted_leak(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            findings = await sweep(d.owner, CANARIES)
            assert [f for f in findings if f.foreign] == []
            for child, strings in CANARIES.items():
                for canary in strings:  # each is where it should be: the sweep is not vacuous
                    assert await sweep(d.owner, {child: [canary]}), canary
            assert {f.table for f in findings} >= {"family.children", "progress.reports", "progress.word_state", "safety.incidents"}
            await d.owner.execute(  # a leak: child A1's words in a report row of child B1
                "INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 2, $2::jsonb)", B1, json.dumps({"note": SAID[A1]}, ensure_ascii=False)
            )
            leaks = [f for f in await sweep(d.owner, CANARIES) if f.foreign]
            assert [(f.table, f.canary_owner, f.row_child) for f in leaks] == [("progress.reports", A1, B1)]

    run(scenario())


def test_the_prompts_of_the_models_test_double_and_the_telemetry_of_the_lessons_hold_no_other_childs_canary(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            model = ScriptedModel(default=lambda request: reply_for(request, "Tutor: " + request.user))  # an untrusted model repeats what it is given
            exporter = InMemoryExporter()
            telemetry = Telemetry(exporter, ManualClock(), strict=True)
            for child in CHILDREN:
                scope = learner(child)
                with telemetry.span("graph.node", telemetry.attrs(node=Node.UNDERSTAND, learner_id=TELEMETRY_ID[child]), node="understand"):
                    async with scoped_transaction(app, scope):  # the context's queries forget their WHERE: row-level security supplies it
                        names = [r["nickname"] for r in await app.fetch("SELECT nickname FROM family.children")]
                        interests = [i for r in await app.fetch("SELECT interests FROM family.children") for i in r["interests"]]
                        said = [r["report"] for r in await app.fetch("SELECT report FROM progress.reports")]
                    values = [ScopedValue(scope, value) for value in (*names, *interests, *said)]
                    require_scope(scope, *values)  # the realizer's context: only values read under the session's own scope
                    user = "Context:\n" + "\n".join(str(item.value) for item in values) + "\nSay hello."
                    reply = await model.complete(ModelRequest("tutoring.realize", "You are a gentle tutor. Example: the cat sat.", user))
                assert isinstance(reply, ModelReply)
                try:
                    raise ValueError(f"cannot render the lesson for {names[0]}")
                except ValueError as error:
                    telemetry.log(Level.ERROR, "unhandled.error", error=error, node="guard_out")
            assert len(model.calls) == 3 and len(exporter.records) >= 6
            for child, request in zip(CHILDREN, model.calls, strict=True):
                prompt = "\n".join([*(block.text for block in request.system_blocks), request.user])
                assert foreign(OWNER_OF, child, prompt) == [], child
                assert NICKNAME[child] in prompt and SAID[child] in prompt  # the child's own data is in it: the sweep is not vacuous
            backend = "\n".join(text_of(wire_form(record)) for record in exporter.records)
            assert leaked(backend, EVERY_CANARY) == []  # no child's words, and no guardian's contact, reach the backend
            wrong = await text_of_a_household_read(app)
            assert foreign(OWNER_OF, A1, wrong) == [NICKNAME[A2]]  # the sweep sees a sibling's name in a prompt made from a household read

    run(scenario())


async def text_of_a_household_read(app: asyncpg.Connection) -> str:
    """What a context would put in child A1's prompt if it read with the guardian's household scope: the sibling's name is in it."""
    async with scoped_transaction(app, guardian_scope(GA)):
        return " ".join(row["nickname"] for row in await app.fetch("SELECT nickname FROM family.children"))


# --- the roles that cross children ---------------------------------------------------------------------------------------------


PROBE = """
CREATE SCHEMA probe;
CREATE TABLE probe.notes (child_id text NOT NULL, note text NOT NULL);
ALTER TABLE probe.notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE probe.notes FORCE ROW LEVEL SECURITY;
CREATE POLICY by_child ON probe.notes TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true)) WITH CHECK (child_id = current_setting('app.child_id', true));
CREATE POLICY across_children_read ON probe.notes FOR SELECT TO socratic_ai_tutor_notifier USING (true);
CREATE POLICY across_children_delete ON probe.notes FOR DELETE TO socratic_ai_tutor_purge USING (true);
GRANT USAGE ON SCHEMA probe TO socratic_ai_tutor_app, socratic_ai_tutor_notifier, socratic_ai_tutor_purge, socratic_ai_tutor_reviewer;
GRANT SELECT, INSERT, UPDATE ON probe.notes TO socratic_ai_tutor_app, socratic_ai_tutor_notifier;
GRANT SELECT, UPDATE, DELETE ON probe.notes TO socratic_ai_tutor_purge;
GRANT SELECT ON probe.notes TO socratic_ai_tutor_reviewer;
"""
"""A table of this test's own, locked the way the lint lets a cross-child role into one: the application by scope, the notifier to read, the purge to
delete, the reviewer by no policy at all. The roles are granted more than their policies allow, so that what is checked is the policies and
not the privileges: no context's own grants are assumed here (`family`'s are its own to test, and may narrow)."""


def test_the_roles_that_cross_children_read_or_delete_only_where_a_policy_says_so_and_never_write(pg_database) -> None:
    async def scenario() -> None:
        owner = await pg_database.connect()
        try:
            platform = [f for f in discover()[0] if f.context == "platform"]
            after = len(platform) + 1  # the probe follows the platform's own migrations, whatever their number
            report = await migrate([*platform, MigrationFile.make("platform", f"{after:04d}_probe.sql", PROBE)], PgMigrationStore(owner))
            assert [(a.context, a.version) for a in report.applied] == [("platform", n) for n in range(1, after + 1)] and report.notices == ()  # the lint lets it in
            for child in CHILDREN:
                await owner.execute("INSERT INTO probe.notes (child_id, note) VALUES ($1, $2)", child, f"note of {child}")

            async def count_as(role: str, scope: str | None = None) -> int:
                async with owner.transaction():  # a superuser acting as the role: row-level security applies to the role it became
                    await owner.execute(f"SET LOCAL ROLE {role}")
                    if scope is not None:
                        await owner.execute("SELECT set_config('app.child_id', $1, true)", scope)
                    return int(await owner.fetchval("SELECT count(*) FROM probe.notes"))

            assert await count_as("socratic_ai_tutor_app") == 0 and await count_as("socratic_ai_tutor_app", A1) == 1  # by scope, and none without one
            assert await count_as("socratic_ai_tutor_notifier") == 3  # it reaches every child's row
            assert await count_as("socratic_ai_tutor_purge") == 0 and await count_as("socratic_ai_tutor_reviewer") == 0  # a cross-child role has no standing by itself

            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):  # the notifier may insert as far as its privileges go; no policy lets it
                async with owner.transaction():
                    await owner.execute("SET LOCAL ROLE socratic_ai_tutor_notifier")
                    await owner.execute("INSERT INTO probe.notes (child_id, note) VALUES ('child-x', 'x')")
            for role in ("socratic_ai_tutor_notifier", "socratic_ai_tutor_purge"):
                async with owner.transaction():
                    await owner.execute(f"SET LOCAL ROLE {role}")
                    assert await owner.execute("UPDATE probe.notes SET note = 'changed'") == "UPDATE 0"  # no policy, no row to change
            assert await owner.fetchval("SELECT count(*) FROM probe.notes WHERE note = 'changed' OR child_id = 'child-x'") == 0

            async with owner.transaction():
                await owner.execute("SET LOCAL ROLE socratic_ai_tutor_purge")
                assert await owner.execute("DELETE FROM probe.notes") == "DELETE 3"  # the purge deletes across children
            assert await owner.fetchval("SELECT count(*) FROM probe.notes") == 0
        finally:
            await owner.close()

    run(scenario())
