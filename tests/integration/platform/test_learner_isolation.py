"""PLT-P2 against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed): one learner's data never
reaches another learner or another account, as seen by the role the application connects with (specs/009-platform PLT-P2 S2, A3, A9, A10, T021,
T101).

The database is the real one: every context's migrations applied by the platform's migrator (`family`, `progress`, `tutoring` with its
`tutoring_cp` schema, `safety`, `outcomes`, `evaluation`, `platform`), and the three groups of accounts of the invariant in it, the same as in
`tests/property/platform/world.py`: *two adult accounts that share a browser* (`learner-x1`, `learner-x2`, each the only learner of an account that
has no guardian: its household is the learner's own id, FAM-D36); *a household* (`household-h`: `guardian-h` with the siblings `learner-m1` and
`learner-m2`, and `household-k`: `guardian-k` with `learner-k1`); and *a guardian who is also an adult learner* (the person behind `guardian-h` has
an adult account of their own, `learner-g1`, a different learner from every minor they are linked to). A seventh learner, `learner-m1-adult`, is the
account that `learner-m1` opened on turning 18: the band is fixed on an account (A10), so the old account stays as it was, with its guardian, and
the new one is a new learner under a new scope. Every value of a learner's data is a unique canary (`ZQ02nn ...`, in English, accented Latin, Greek,
logic and mathematics, other scripts, an email address, a phone number and an address among them), and a column that only takes ids holds an
id-shaped one. The application connects as a login account that is a member of `socratic_ai_tutor_app` (what a deployment does, PLT-Q1): not a
superuser, not `BYPASSRLS`, not the owner of a table, so row-level security applies to it. Data is put in by the deployment's superuser, which
bypasses it, as a migration or an import would.

What is checked: the role is subject to row-level security and a superuser is not (`assert_rls_enforced`); every learner-data table of every schema
shows a scope only that learner's rows, and a statement with no scope none, with the migrator's lint and without it (the real SQL, statement by
statement); the three groups, read as a whole (every table, as text): the two adults who sign in in turn on one connection find nothing of each
other, a guardian's scope sees the household's profiles and guardians and no learner's gate or progress row (one minor is reached by narrowing the
scope, S5), a minor sees its own rows and not its sibling's, the guardian's own adult account is in no guardian's scope and a guardian's scope
cannot be narrowed to it, and a learner who has come of age is a new learner that shares nothing with the minor's account; a write for another
learner is refused and an update or delete of another learner's row changes nothing; a scope ends with its transaction; the owner of a table does
not bypass forced security; a sweep of every table of every schema finds each canary only in rows of its learner, and finds a planted leak and a
canary in a table that names no learner (the sweep is not vacuous); the prompts the realizer sends to the model gateway's test double, and the
telemetry that a lesson exports, hold no other learner's canary (and the telemetry none at all); the roles that cross learners read and delete only,
on a table of the test's own (so that no context's grants are assumed). The real SQL is also applied without the migrator, so that the isolation is
checked on what the SQL does and not on what the lint saw.

The checkpointer's tables (`tutoring_cp`, the library's own) are seeded here with plain rows so that the sweep and the scope checks cover them
too; the library itself, one connection that serves two learners in turn, and `bytea` columns are `test_checkpoint_lease_pg.py`'s (T126). `progress`
and `outcomes` have no GRANT yet: the test grants the application role what a deployment's grants will (T040).

Adding a learner-data table to a context fails the "every learner has a row" check below until `seed()` puts rows in it, on purpose: a table that
the test cannot fill is a table it does not check.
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
from socratic_ai_tutor.platform.domain.rls import is_learner_data
from socratic_ai_tutor.platform.domain.scoped import ScopedValue, require_scope
from socratic_ai_tutor.platform.domain.telemetry import Level, wire_form
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import GuardianId, LearnerId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.pg import PgDatabase
from tests.property.platform.oracles import foreign, foreign_to_guardian, leaked, text_of
from tests.property.platform.strategies import ESSAY_PASSAGES, GREEK, LOGIC_AND_MATH, OTHER_SCRIPTS, PERSONAL, Node, canary
from tests.property.platform.world import G1, GH, GK, GROWN, K1, M1, M2, X1, X2

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P2", "integration"),
]

M1A = GROWN[M1]  # the learner of the account that M1 opened on turning 18
HOUSEHOLD_H, HOUSEHOLD_K = "household-h", "household-k"
HOUSEHOLDS = {HOUSEHOLD_H: (GH, (M1, M2)), HOUSEHOLD_K: (GK, (K1,))}  # minors' accounts: a guardian and the minors linked to them
GUARDIAN_OF = {kid: guardian for guardian, kids in HOUSEHOLDS.values() for kid in kids}
NOW = datetime(2026, 11, 29, 17, 0, tzinfo=UTC)
TODAY = date(2026, 11, 29)

MISSING_GRANTS = """
SELECT DISTINCT n.nspname AS schema_name FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'public')
   AND NOT has_table_privilege('socratic_ai_tutor_app', c.oid, 'SELECT')
"""


@dataclass(frozen=True)
class Person:
    """A learner and what stands for their data: canaries that are unique to them."""

    learner: str
    band: str  # "adult" or "minor"
    household: str  # an adult's account is a household of their own id (FAM-D36)
    nickname: str  # at most 40 characters
    said: str  # what the learner wrote or said: in a payload, a report, a log
    concept: str  # shaped like an id, for the columns that only take ids
    contact: str | None  # an adult's own contact; a minor has none (the guardian's is in `family.guardians`)
    zone: str
    jurisdiction: str

    @property
    def adult(self) -> bool:
        return self.band == "adult"

    @property
    def canaries(self) -> list[str]:
        return [self.nickname, self.said, self.concept, *([self.contact] if self.contact else [])]


def person(index: int, learner: str, band: str, household: str, nickname: str, said: str, contact: str | None, zone: str, jurisdiction: str) -> Person:
    base = 200 + 10 * index
    return Person(
        learner, band, household, canary(base + 1, nickname), canary(base + 2, said), f"zq{base + 4:04d}concept",
        canary(base + 3, contact) if contact else None, zone, jurisdiction,
    )


# the shapes below have none of the characters that a row's text form changes (a double quote, a backslash, a line break), so that the sweep
# finds the canary as it was written
PEOPLE = (
    person(1, X1, "adult", X1, "Quill", "I want to eat a brave apple", "ada.merrow@example.test", "America/Los_Angeles", "US-CA"),
    person(2, X2, "adult", X2, GREEK[0].split()[0], OTHER_SCRIPTS[0], "+1 415 555 0134", "America/New_York", "US-NY"),
    person(3, G1, "adult", G1, "Núñez", LOGIC_AND_MATH[1], "parent@example.test", "Europe/London", "GB"),
    person(4, M1, "minor", HOUSEHOLD_H, "Brave", ESSAY_PASSAGES[3], None, "America/Los_Angeles", "US-CA"),
    person(5, M2, "minor", HOUSEHOLD_H, "x", PERSONAL[4], None, "America/Los_Angeles", "US-CA"),
    person(6, K1, "minor", HOUSEHOLD_K, "Ωmega", OTHER_SCRIPTS[2], None, "Europe/Berlin", "DE"),
    person(7, M1A, "adult", M1A, "Brave", OTHER_SCRIPTS[1], "quill.merrow@example.test", "America/Los_Angeles", "US-CA"),
)
BY = {p.learner: p for p in PEOPLE}
LEARNERS = tuple(BY)
GUARDIAN_CONTACT = {GH: canary(281, "guardian.h@example.test"), GK: canary(282, "guardian.k@example.test")}
OWNER_OF = {canary_: p.learner for p in PEOPLE for canary_ in p.canaries}
EVERY_CANARY = [*OWNER_OF, *GUARDIAN_CONTACT.values()]
TELEMETRY_ID = {p.learner: f"learner-synthetic-{number}" for number, p in enumerate(PEOPLE, start=1)}  # the shape of an id that telemetry accepts


def learner(identity: str) -> LearnerScope:
    return LearnerScope(LearnerId(identity))


def guardian_scope(guardian: str) -> GuardianScope:
    for household_guardian, kids in HOUSEHOLDS.values():
        if household_guardian == guardian:
            return GuardianScope(GuardianId(guardian), frozenset(LearnerId(kid) for kid in kids))
    raise KeyError(guardian)


async def grant_what_a_deployment_will_grant(owner: asyncpg.Connection) -> None:
    """A schema whose migration grants the application role nothing (`progress`, `outcomes`: T040) gets what a deployment's grants will
    give it; the schemas that grant their own tables are left as their migrations made them."""
    for row in await owner.fetch(MISSING_GRANTS):
        schema = row["schema_name"]
        await owner.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO socratic_ai_tutor_app')
        await owner.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO socratic_ai_tutor_app')


def as_json(**fields: object) -> str:
    return json.dumps(fields, ensure_ascii=False)


async def seed_family(c: asyncpg.Connection) -> None:
    for household, (guardian, _kids) in HOUSEHOLDS.items():
        await c.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, $2::text[])", household, [guardian])
        await c.execute(
            "INSERT INTO family.guardians (guardian_id, household_id, position, channel, contact) VALUES ($1, $2, 0, 'email', $3)",
            guardian, household, GUARDIAN_CONTACT[guardian],
        )
    position = {household: 0 for household in HOUSEHOLDS}
    for p in PEOPLE:
        if p.adult:
            await c.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, '{}')", p.household)
        await c.execute(
            "INSERT INTO family.learners (learner_id, household_id, position, nickname, age_band, jurisdiction, time_zone, channel, contact) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
            p.learner, p.household, position.get(p.household, 0), p.nickname, p.band, p.jurisdiction, p.zone, "email" if p.adult else None, p.contact,
        )
        position[p.household] = position.get(p.household, 0) + 1
        await c.execute(
            "INSERT INTO family.learner_gate (learner_id, band, consent, scopes, vpc_ref, disclosure, epoch, limit_setting_s, basis) "
            "VALUES ($1, $2, 'granted', ARRAY['core'], 'vpc-1', ARRAY['claude-api'], 1, 1200, $3)",
            p.learner, p.band, "self" if p.adult else "guardian",
        )
        await c.execute("INSERT INTO family.gate_ledger (learner_id, day, limit_s, used_s) VALUES ($1, $2, 1200, 60)", p.learner, TODAY)
        await c.execute(
            "INSERT INTO family.gate_log (learner_id, seq, event_type, version, occurred_at, data) VALUES ($1, 0, 'LearnerCreated', 1, $2, $3::jsonb)",
            p.learner, NOW, as_json(note=p.said),
        )
        await c.execute(
            "INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure, vpc_ref, notice_version) "
            "VALUES ($1, 1, 'granted', $2, $3, $4, ARRAY['core'], ARRAY['claude-api'], 'vpc-1', 'notice-1')",
            p.learner, "self" if p.adult else "guardian", p.learner if p.adult else GUARDIAN_OF[p.learner], NOW,
        )
        await c.execute("INSERT INTO family.entitlements (learner_id, kind, since) VALUES ($1, 'pilot', $2)", p.learner, NOW)
        await c.execute("INSERT INTO family.reconsent_requests (learner_id, missing, asked_at) VALUES ($1, ARRAY['claude-api'], $2)", p.learner, NOW)
        await c.execute("INSERT INTO family.purge_jobs (learner_id, requested_at, due_at) VALUES ($1, $2, $3)", p.learner, NOW, NOW + timedelta(days=7))
        await c.execute("INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ($1, 'progress', $2)", p.learner, NOW)


async def seed_progress(c: asyncpg.Connection) -> None:
    for p in PEOPLE:
        session, event = f"sess-{p.learner}", f"ev-{p.learner}"
        await c.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 2)", p.learner)
        await c.execute(
            "INSERT INTO progress.evidence (learner_id, event_id, concept_id, seq, session_id, inquiry_id, inquiry_version, claim_id, outcome, "
            "occurred_at, local_day) VALUES ($1, $2, $3, 1, $4, $5, 1, $6, 'independent', $7, $8)",
            p.learner, event, p.concept, session, f"inq-{p.learner}", f"claim-{p.learner}", NOW, TODAY,
        )
        await c.execute(
            "INSERT INTO progress.session_facts (learner_id, event_id, seq, session_id, closed_at, local_day, completed, active_seconds) "
            "VALUES ($1, $2, 2, $3, $4, $5, true, 300)",
            p.learner, f"{event}-closed", session, NOW, TODAY,
        )
        await c.execute(
            "INSERT INTO progress.concept_state (learner_id, concept_id, state, box, last_at, next_at, indep_sessions, indep_days, last_articulation, "
            "last_event_id, last_inquiry_id, last_inquiry_version) "
            "VALUES ($1, $2, 'Practicing', 1, $3, $3, ARRAY[$4::text], ARRAY[$5::date], 'Independent', $6, $7, 1)",
            p.learner, p.concept, NOW, session, TODAY, event, f"inq-{p.learner}",
        )
        await c.execute(
            "INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 1, $2::jsonb)",
            p.learner, as_json(understood=[p.concept], note=p.said),
        )
        await c.execute(
            "INSERT INTO progress.processed_events (event_id, topic, handled, learner_id) VALUES ($1, 'tutoring.evidence', 'applied', $2)",
            event, p.learner,
        )


async def seed_the_rest(c: asyncpg.Connection) -> None:
    for number, p in enumerate(PEOPLE, start=1):
        await c.execute(
            "INSERT INTO outcomes.event_log (stream, seq, scope, learner_id, type, payload) VALUES ($1, 1, 'learner', $2, 'assessment.Administered', $3::jsonb)",
            f"assessment:{p.learner}", p.learner, as_json(said=p.said),
        )
        await c.execute(
            "INSERT INTO outcomes.enrollment_state (learner_id, seq, participant_key, arm, stratum, consent_epoch, assent_at, enrolled_at, status) "
            "VALUES ($1, $2, $3, 'A', 'typical', 1, $4, $4, 'Active')",
            p.learner, number, f"pk-{p.learner}", NOW,
        )
        await c.execute(
            "INSERT INTO outcomes.ledger_session (learner_id, session_id, claims) VALUES ($1, $2, $3::text[])", p.learner, f"sess-{p.learner}", [p.concept]
        )
        await c.execute("INSERT INTO outcomes.learner_lock (learner_id) VALUES ($1)", p.learner)
        await c.execute(
            "INSERT INTO tutoring.events (session_id, version, event_id, cmd_id, cmd_seq, learner_id, type_ref, at, payload) "
            "VALUES ($1, 1, $2, $3, 0, $4, 'SessionStarted@v1', $5, $6::jsonb)",
            f"tsess-{p.learner}", f"tev-{p.learner}", f"tcmd-{p.learner}", p.learner, NOW, as_json(said=p.said),
        )
        await c.execute(
            "INSERT INTO tutoring.session_index (session_id, learner_id, status, updated_at, plan_id) VALUES ($1, $2, 'Active', $3, $4)",
            f"tsess-{p.learner}", p.learner, NOW, f"plan-{p.learner}",
        )
        await c.execute(
            "INSERT INTO tutoring.checkpoints (session_id, learner_id, state) VALUES ($1, $2, $3::jsonb)", f"tsess-{p.learner}", p.learner, as_json(draft=p.said)
        )
        await c.execute(
            "INSERT INTO safety.incidents (incident_id, seq, type, data, source_event_id, learner_id) VALUES ($1, 0, 'IncidentOpened@v1', $2::jsonb, $3, $4)",
            f"inc-{p.learner}", as_json(excerpt=p.said), f"src-{p.learner}", p.learner,
        )
        thread = f"tsess-{p.learner}"  # the checkpointer's tables, with plain rows: the library's own writes are test_checkpoint_lease_pg.py's
        await c.execute(
            "INSERT INTO tutoring_cp.checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata, learner_id) "
            "VALUES ($1, '', $2, 'json', $3::jsonb, '{}'::jsonb, $4)",
            thread, f"cp-{p.learner}", as_json(channel_values={"draft": p.said}), p.learner,
        )
        await c.execute(
            "INSERT INTO tutoring_cp.checkpoint_blobs (thread_id, checkpoint_ns, channel, version, type, blob, learner_id) "
            "VALUES ($1, '', 'draft', '1', 'bytes', $2, $3)",
            thread, p.said.encode(), p.learner,
        )
        await c.execute(
            "INSERT INTO tutoring_cp.checkpoint_writes (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob, learner_id) "
            "VALUES ($1, '', $2, 'task-1', 0, 'draft', 'bytes', $3, $4)",
            thread, f"cp-{p.learner}", p.said.encode(), p.learner,
        )


async def seed(c: asyncpg.Connection) -> None:
    """The three groups: rows for every learner in every table that holds a learner's data, put in by the superuser."""
    await seed_family(c)
    await seed_progress(c)
    await seed_the_rest(c)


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
    application's login account, and the three groups of accounts."""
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


async def learner_tables(connection: asyncpg.Connection) -> list[tuple[str, str | None]]:
    """Every table that holds a learner's or a guardian's rows, by the catalog, and the column that names the learner (None: a guardian's)."""
    found = []
    for table in await read_table_facts(connection):
        if is_learner_data(table):
            found.append((table.name, "learner_id" if "learner_id" in table.columns else None))
    return found


async def everything_visible(connection: asyncpg.Connection, scope: LearnerScope | GuardianScope, tables: list[tuple[str, str | None]]) -> str:
    """Every row of every learner-data table, and of the households, that a statement with no WHERE sees under `scope`, as text: what a view,
    a report or a prompt that forgot its WHERE would be made of."""
    parts = []
    async with scoped_transaction(connection, scope):
        for name in [*(name for name, _column in tables), "family.households"]:
            parts += [row["row_text"] for row in await connection.fetch(f"SELECT t::text AS row_text FROM {name} t")]
    return "\n".join(parts)


async def assert_every_learner_table_shows_a_scope_only_its_own_learner(d: Deployment) -> None:
    tables = await learner_tables(d.owner)
    names = {name for name, _ in tables}
    assert {
        "progress.evidence", "progress.concept_state", "progress.reports", "family.learners", "family.learner_gate", "safety.incidents",
        "tutoring.events", "tutoring_cp.checkpoints", "outcomes.event_log",
    } <= names
    app = await d.app()
    for name, column in tables:
        if column is None:
            continue
        rows = await d.owner.fetchval(f"SELECT array_agg(DISTINCT {column}::text) FROM {name}")
        assert set(rows or []) == set(LEARNERS), f"{name}: the test has no rows for every learner (add them to seed())"  # not vacuous
        assert await app.fetchval(f"SELECT count(*) FROM {name}") == 0, f"{name}: a statement with no scope saw rows"
        for who in LEARNERS:
            assert await visible(app, learner(who), name, column) == {who}, f"{name}: a scope saw more than its own learner"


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


# --- every table, every learner ------------------------------------------------------------------------------------------------


def test_every_learner_table_of_every_schema_shows_a_scope_only_its_own_learner_and_no_scope_nothing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            await assert_every_learner_table_shows_a_scope_only_its_own_learner(d)

    run(scenario())


def test_without_the_migrators_lint_the_real_sql_still_isolates_every_learner_table(pg_database) -> None:
    """The real SQL applied statement by statement, no lint, no migrator: what it does is what is checked, not what the lint saw."""

    async def scenario() -> None:
        async with deployment(pg_database, through_migrator=False) as d:
            await assert_every_learner_table_shows_a_scope_only_its_own_learner(d)

    run(scenario())


# --- the three groups -----------------------------------------------------------------------------------------------------------


def test_two_adult_accounts_that_sign_in_in_turn_on_one_connection_find_nothing_of_each_other(pg_database) -> None:
    """The shared laptop: one browser, one connection of the server's pool, two adults, each the only learner of an account with no guardian."""

    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app, tables = await d.app(), await learner_tables(d.owner)
            for first, second in ((X1, X2), (X2, X1), (X1, G1), (X2, M1A)):
                for who in (first, second):  # each signs in on the browser the other used
                    text = await everything_visible(app, learner(who), tables)
                    assert all(canary_ in text for canary_ in BY[who].canaries), f"{who}: the test would pass without reading its own rows"
                    assert foreign(OWNER_OF, who, text) == [], f"{who} saw another learner's data"
                    assert all(marker[:6].upper() not in text.upper() for marker in GUARDIAN_CONTACT.values()), f"{who} saw a guardian's contact"
                    assert await app.fetchval("SELECT current_setting('app.learner_id', true)") in (None, ""), "a scope outlived its transaction"
            for who in (X1, X2):  # an adult's account is its own: a household of the learner's id, no guardian, and the learner's own contact
                assert await visible(app, learner(who), "family.households", "household_id") == {who}
                assert await visible(app, learner(who), "family.guardians", "guardian_id") == set()
                assert await visible(app, learner(who), "family.learners", "learner_id") == {who}

    run(scenario())


def test_a_household_scope_sees_the_household_and_no_learners_gate_or_progress_and_one_minor_is_reached_by_narrowing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            tables = await learner_tables(d.owner)
            for household, (guardian, kids) in HOUSEHOLDS.items():
                scope = guardian_scope(guardian)
                assert await visible(app, scope, "family.learners", "learner_id") == set(kids)  # siblings: both, to their own guardian
                assert await visible(app, scope, "family.guardians", "guardian_id") == {guardian}
                assert await visible(app, scope, "family.households", "household_id") == {household}
                for name, column in tables:
                    if column is not None and name != "family.learners":
                        assert await visible(app, scope, name, column) == set(), f"{name}: a guardian's scope saw a learner's rows"
                text = await everything_visible(app, scope, tables)
                assert all(BY[kid].nickname in text for kid in kids) and GUARDIAN_CONTACT[guardian] in text  # not vacuous
                assert foreign_to_guardian(OWNER_OF, kids, text) == []  # no adult, no guardian's own adult account, no other household's minor
                assert all(BY[kid].said not in text and BY[kid].concept not in text for kid in kids)  # profiles only: no gate, no progress, no words
                assert all(contact[:6].upper() not in text.upper() for other, contact in GUARDIAN_CONTACT.items() if other != guardian)
                for kid in kids:  # a report or a portal view is one minor's: the scope is narrowed to it first
                    narrowed = scope.learner(kid)
                    assert await visible(app, narrowed, "progress.evidence", "learner_id") == {kid}
                    assert await visible(app, narrowed, "family.guardians", "guardian_id") == set()  # the narrowed scope is the minor's own
                for other in set(LEARNERS) - set(kids):
                    with pytest.raises(ScopeError):
                        scope.learner(other)

    run(scenario())


def test_a_minor_sees_its_own_rows_and_not_its_siblings_or_its_guardians(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app, tables = await d.app(), await learner_tables(d.owner)
            for kid in (M1, M2, K1):
                text = await everything_visible(app, learner(kid), tables)
                assert all(canary_ in text for canary_ in BY[kid].canaries), f"{kid}: the test would pass without reading its own rows"
                assert foreign(OWNER_OF, kid, text) == []
                assert all(contact[:6].upper() not in text.upper() for contact in GUARDIAN_CONTACT.values())  # the guardian's contact is the guardian's
                assert await visible(app, learner(kid), "family.households", "household_id") == set()  # a minor's scope never sees a household
                assert await visible(app, learner(kid), "family.guardians", "guardian_id") == set()
            assert await visible(app, learner(M1), "family.learners", "learner_id") == {M1}  # a minor reads its own profile, not its sibling's

    run(scenario())


def test_a_guardian_who_is_also_an_adult_learner_has_two_accounts_and_neither_scope_reaches_the_other(pg_database) -> None:
    """The person behind `guardian-h` has an adult account of their own, `learner-g1`: a household of its own id with no guardian in it. The
    guardian's scope lists minors only and cannot be narrowed to it; the adult's own scope sees the adult's rows and not the household's."""

    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app, tables = await d.app(), await learner_tables(d.owner)
            as_guardian = guardian_scope(GH)
            assert await visible(app, as_guardian, "family.learners", "learner_id") == {M1, M2}  # the adult's own profile is not among them
            assert await visible(app, as_guardian, "family.households", "household_id") == {HOUSEHOLD_H}  # nor the adult's household
            with pytest.raises(ScopeError):
                as_guardian.learner(G1)
            guardian_text = await everything_visible(app, as_guardian, tables)
            assert foreign_to_guardian(OWNER_OF, (M1, M2), guardian_text) == []  # nothing of the adult account, not even its nickname
            assert GUARDIAN_CONTACT[GH] in guardian_text  # not vacuous: the guardian's own contact is what the guardian sees
            adult_text = await everything_visible(app, learner(G1), tables)
            assert all(canary_ in adult_text for canary_ in BY[G1].canaries)
            assert foreign(OWNER_OF, G1, adult_text) == [] and GUARDIAN_CONTACT[GH][:6].upper() not in adult_text.upper()  # not the household's, not the contact
            assert await visible(app, learner(G1), "family.households", "household_id") == {G1}
            assert await visible(app, learner(G1), "family.guardians", "guardian_id") == set()

    run(scenario())


def test_a_learner_who_comes_of_age_is_a_new_learner_under_a_new_scope_and_the_minors_account_is_as_it_was(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app, tables = await d.app(), await learner_tables(d.owner)
            assert await d.owner.fetchval("SELECT age_band FROM family.learners WHERE learner_id = $1", M1) == "minor"
            assert await d.owner.fetchval("SELECT age_band FROM family.learners WHERE learner_id = $1", M1A) == "adult"
            with pytest.raises(asyncpg.exceptions.PostgresError):  # the band is fixed on an account (A10): the minor's account does not become an adult's
                await d.owner.execute("UPDATE family.learners SET age_band = 'adult' WHERE learner_id = $1", M1)
            old, new = await everything_visible(app, learner(M1), tables), await everything_visible(app, learner(M1A), tables)
            assert foreign(OWNER_OF, M1, old) == [] and foreign(OWNER_OF, M1A, new) == []  # nothing of the one in the other, in either direction
            assert all(canary_ in old for canary_ in BY[M1].canaries) and all(canary_ in new for canary_ in BY[M1A].canaries)
            as_guardian = guardian_scope(GH)  # the first account's guardian scope is what it was
            assert await visible(app, as_guardian, "family.learners", "learner_id") == {M1, M2}
            assert foreign_to_guardian(OWNER_OF, (M1, M2), await everything_visible(app, as_guardian, tables)) == []  # none of the new learner's
            with pytest.raises(ScopeError):
                as_guardian.learner(M1A)

    run(scenario())


# --- writes and scopes -------------------------------------------------------------------------------------------------------------


def test_a_write_for_another_learner_is_refused_and_an_update_or_delete_of_another_learners_row_changes_nothing(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            async with scoped_transaction(app, learner(X1)):
                assert await app.execute("UPDATE progress.learner SET version = version + 1 WHERE learner_id = $1", X2) == "UPDATE 0"
                assert await app.execute("DELETE FROM progress.learner WHERE learner_id = $1", M2) == "DELETE 0"
                assert await app.execute("UPDATE progress.learner SET version = version + 1") == "UPDATE 1"  # no WHERE: its own row only
            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):  # row-level security refuses the new row
                async with scoped_transaction(app, learner(X1)):
                    await app.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 0)", "learner-new")
            async with scoped_transaction(app, learner("learner-new")):  # the same row, for its own learner
                assert await app.execute("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 0)", "learner-new") == "INSERT 0 1"
            versions = {r["learner_id"]: r["version"] for r in await d.owner.fetch("SELECT learner_id, version FROM progress.learner")}
            assert versions == {**{who: 2 for who in LEARNERS}, X1: 3, "learner-new": 0}

    run(scenario())


def test_a_guardian_scope_writes_no_learners_row_and_a_minors_scope_changes_nobody_elses_profile(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            rows = (  # whole rows of a learner that does not exist yet: only row-level security can refuse them
                ("INSERT INTO progress.learner (learner_id, version) VALUES ($1, 0)", ("learner-new",)),
                ("INSERT INTO family.learner_gate (learner_id, band, limit_setting_s) VALUES ($1, 'minor', 0)", ("learner-new",)),
                ("INSERT INTO tutoring.session_index (session_id, learner_id, status, updated_at, plan_id) VALUES ('s-new', $1, 'Active', now(), 'p')", ("learner-new",)),
            )
            for statement, arguments in rows:
                with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):  # no row of a learner is writable under a guardian's scope
                    async with scoped_transaction(app, guardian_scope(GH)):
                        await app.execute(statement, *arguments)
                async with scoped_transaction(app, learner("learner-new")):  # the same row, under the learner's own scope
                    assert await app.execute(statement, *arguments) == "INSERT 0 1"
            async with scoped_transaction(app, learner(M1)):
                assert await app.execute("UPDATE family.learners SET nickname = 'changed' WHERE learner_id = $1", M2) == "UPDATE 0"  # a sibling's
                assert await app.execute("UPDATE family.learners SET nickname = 'changed' WHERE learner_id = $1", X1) == "UPDATE 0"  # an adult's
            assert await d.owner.fetchval("SELECT count(*) FROM family.learners WHERE nickname = 'changed'") == 0

    run(scenario())


def test_a_scope_ends_with_its_transaction_and_the_next_request_on_the_connection_starts_with_none(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            async with scoped_transaction(app, learner(X1)):
                assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 1
            assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 0
            assert await app.fetchval("SELECT current_setting('app.learner_id', true)") in (None, "")
            with pytest.raises(RuntimeError):
                async with scoped_transaction(app, learner(X2)):
                    assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 1
                    raise RuntimeError("the request failed")
            assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 0
            async with scoped_transaction(app, guardian_scope(GH)):  # a guardian's scope after a learner's: nothing of the learner's is left
                assert await app.fetchval("SELECT current_setting('app.learner_id', true)") in (None, "")
                assert await app.fetchval("SELECT count(*) FROM progress.evidence") == 0
            async with scoped_transaction(app, learner(M1)):
                assert await app.fetchval("SELECT array_agg(learner_id::text) FROM progress.evidence") == [M1]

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
                assert await visible(owner_connection, learner(X1), "progress.evidence", "learner_id") == {X1}
                await d.owner.execute("ALTER TABLE progress.evidence NO FORCE ROW LEVEL SECURITY")  # what 'forced' is for
                assert await owner_connection.fetchval("SELECT count(*) FROM progress.evidence") == len(LEARNERS)
            finally:
                await d.owner.execute(f'REASSIGN OWNED BY "{owner_role}" TO postgres')
                await d.owner.execute(f'DROP OWNED BY "{owner_role}"')
                await d.owner.execute(f'DROP ROLE "{owner_role}"')

    run(scenario())


# --- canaries --------------------------------------------------------------------------------------------------------------------


def test_a_sweep_of_every_table_of_every_schema_finds_each_canary_only_in_rows_of_its_learner_and_finds_a_planted_leak(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            canaries = {p.learner: p.canaries for p in PEOPLE}
            findings = await sweep(d.owner, canaries)
            assert [f for f in findings if f.foreign] == []
            for who, strings in canaries.items():
                for canary_ in strings:  # each is where it should be: the sweep is not vacuous
                    assert await sweep(d.owner, {who: [canary_]}), canary_
            assert {f.table for f in findings} >= {
                "family.learners", "family.gate_log", "progress.reports", "progress.concept_state", "safety.incidents", "tutoring.checkpoints",
                "tutoring_cp.checkpoints", "outcomes.event_log",
            }
            await d.owner.execute(  # a leak: one adult's words in a report row of a minor
                "INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 2, $2::jsonb)", M2, as_json(note=BY[X1].said)
            )
            leaks = [f for f in await sweep(d.owner, canaries) if f.foreign]
            assert [(f.table, f.canary_owner, f.row_learner) for f in leaks] == [("progress.reports", X1, M2)]
            await d.owner.execute("UPDATE family.guardians SET contact = $1 WHERE guardian_id = $2", BY[X2].nickname, GK)  # a table that names no learner
            leaks = [f for f in await sweep(d.owner, canaries) if f.foreign]
            assert ("family.guardians", X2, None) in [(f.table, f.canary_owner, f.row_learner) for f in leaks]

    run(scenario())


def test_the_prompts_of_the_models_test_double_and_the_telemetry_of_the_sessions_hold_no_other_learners_canary(pg_database) -> None:
    async def scenario() -> None:
        async with deployment(pg_database) as d:
            app = await d.app()
            model = ScriptedModel(default=lambda request: reply_for(request, "Tutor: " + request.user))  # an untrusted model repeats what it is given
            exporter = InMemoryExporter()
            telemetry = Telemetry(exporter, ManualClock(), strict=True)
            for who in LEARNERS:
                scope = learner(who)
                with telemetry.span("graph.node", telemetry.attrs(node=Node.UNDERSTAND, learner_id=TELEMETRY_ID[who]), node="understand"):
                    async with scoped_transaction(app, scope):  # the context's queries forget their WHERE: row-level security supplies it
                        names = [r["nickname"] for r in await app.fetch("SELECT nickname FROM family.learners")]
                        said = [r["report"] for r in await app.fetch("SELECT report FROM progress.reports")]
                    values = [ScopedValue(scope, value) for value in (*names, *said)]
                    require_scope(scope, *values)  # the realizer's context: only values read under the session's own scope
                    user = "Context:\n" + "\n".join(str(item.value) for item in values) + "\nSay hello."
                    reply = await model.complete(ModelRequest("tutoring.realize", "You are a gentle tutor. Example: the cat sat.", user))
                assert isinstance(reply, ModelReply)
                try:
                    raise ValueError(f"cannot render the session for {names[0]}")
                except ValueError as error:
                    telemetry.log(Level.ERROR, "unhandled.error", error=error, node="guard_out")
            assert len(model.calls) == len(LEARNERS) and len(exporter.records) >= 2 * len(LEARNERS)
            for who, request in zip(LEARNERS, model.calls, strict=True):
                prompt = "\n".join([*(block.text for block in request.system_blocks), request.user])
                assert foreign(OWNER_OF, who, prompt) == [], who
                assert BY[who].nickname in prompt and BY[who].concept in prompt  # the learner's own data is in it: the sweep is not vacuous
            backend = "\n".join(text_of(wire_form(record)) for record in exporter.records)
            assert leaked(backend, EVERY_CANARY) == []  # no learner's words, and no guardian's contact, reach the backend
            wrong = await text_of_a_household_read(app)
            assert foreign(OWNER_OF, M1, wrong) == [BY[M2].nickname]  # the sweep sees a sibling's name in a prompt made from a household read

    run(scenario())


async def text_of_a_household_read(app: asyncpg.Connection) -> str:
    """What a context would put in a minor's prompt if it read with the guardian's household scope: the sibling's name is in it."""
    async with scoped_transaction(app, guardian_scope(GH)):
        return " ".join(row["nickname"] for row in await app.fetch("SELECT nickname FROM family.learners"))


# --- the roles that cross learners ---------------------------------------------------------------------------------------------


PROBE = """
CREATE SCHEMA probe;
CREATE TABLE probe.notes (learner_id text NOT NULL, note text NOT NULL);
ALTER TABLE probe.notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE probe.notes FORCE ROW LEVEL SECURITY;
CREATE POLICY by_learner ON probe.notes TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true)) WITH CHECK (learner_id = current_setting('app.learner_id', true));
CREATE POLICY across_learners_read ON probe.notes FOR SELECT TO socratic_ai_tutor_notifier USING (true);
CREATE POLICY across_learners_delete ON probe.notes FOR DELETE TO socratic_ai_tutor_purge USING (true);
GRANT USAGE ON SCHEMA probe TO socratic_ai_tutor_app, socratic_ai_tutor_notifier, socratic_ai_tutor_purge, socratic_ai_tutor_reviewer;
GRANT SELECT, INSERT, UPDATE ON probe.notes TO socratic_ai_tutor_app, socratic_ai_tutor_notifier;
GRANT SELECT, UPDATE, DELETE ON probe.notes TO socratic_ai_tutor_purge;
GRANT SELECT ON probe.notes TO socratic_ai_tutor_reviewer;
"""
"""A table of this test's own, locked the way the lint lets a cross-learner role into one: the application by scope, the notifier to read, the purge to
delete, the reviewer by no policy at all. The roles are granted more than their policies allow, so that what is checked is the policies and
not the privileges: no context's own grants are assumed here (`family`'s are its own to test, and may narrow)."""


def test_the_roles_that_cross_learners_read_or_delete_only_where_a_policy_says_so_and_never_write(pg_database) -> None:
    async def scenario() -> None:
        owner = await pg_database.connect()
        try:
            platform = [f for f in discover()[0] if f.context == "platform"]
            after = len(platform) + 1  # the probe follows the platform's own migrations, whatever their number
            report = await migrate([*platform, MigrationFile.make("platform", f"{after:04d}_probe.sql", PROBE)], PgMigrationStore(owner))
            assert [(a.context, a.version) for a in report.applied] == [("platform", n) for n in range(1, after + 1)] and report.notices == ()  # the lint lets it in
            for who in (X1, X2, M1):
                await owner.execute("INSERT INTO probe.notes (learner_id, note) VALUES ($1, $2)", who, f"note of {who}")

            async def count_as(role: str, scope: str | None = None) -> int:
                async with owner.transaction():  # a superuser acting as the role: row-level security applies to the role it became
                    await owner.execute(f"SET LOCAL ROLE {role}")
                    if scope is not None:
                        await owner.execute("SELECT set_config('app.learner_id', $1, true)", scope)
                    return int(await owner.fetchval("SELECT count(*) FROM probe.notes"))

            assert await count_as("socratic_ai_tutor_app") == 0 and await count_as("socratic_ai_tutor_app", X1) == 1  # by scope, and none without one
            assert await count_as("socratic_ai_tutor_notifier") == 3  # it reaches every learner's row
            assert await count_as("socratic_ai_tutor_purge") == 0 and await count_as("socratic_ai_tutor_reviewer") == 0  # a cross-learner role has no standing by itself

            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):  # the notifier may insert as far as its privileges go; no policy lets it
                async with owner.transaction():
                    await owner.execute("SET LOCAL ROLE socratic_ai_tutor_notifier")
                    await owner.execute("INSERT INTO probe.notes (learner_id, note) VALUES ('learner-x', 'x')")
            for role in ("socratic_ai_tutor_notifier", "socratic_ai_tutor_purge"):
                async with owner.transaction():
                    await owner.execute(f"SET LOCAL ROLE {role}")
                    assert await owner.execute("UPDATE probe.notes SET note = 'changed'") == "UPDATE 0"  # no policy, no row to change
            assert await owner.fetchval("SELECT count(*) FROM probe.notes WHERE note = 'changed' OR learner_id = 'learner-x'") == 0

            async with owner.transaction():
                await owner.execute("SET LOCAL ROLE socratic_ai_tutor_purge")
                assert await owner.execute("DELETE FROM probe.notes") == "DELETE 3"  # the purge deletes across learners
            assert await owner.fetchval("SELECT count(*) FROM probe.notes") == 0
        finally:
            await owner.close()

    run(scenario())
