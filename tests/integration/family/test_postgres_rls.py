"""Row-level security on the family schema against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not
installed; not run in mutation runs, which measure the domain and the application with the in-memory implementation).

PLT-P2 S2 and constitution principle I: a child's rows are seen and written only under that child's scope, a guardian's household
only under that guardian's, and the roles that work across children read and delete and nothing else. Every check here connects as a
login that is neither a superuser nor `BYPASSRLS` (both ignore row-level security whatever the tables say) and takes the role and
the scope of a transaction the way the application does: `SET LOCAL ROLE`, then `set_config('app.child_id', ..., true)`.

The checks are *probes*: each returns what it found wrong, and the schema passes when every probe finds nothing. The same probes run
on mutants of `0001_family.sql` (a forced policy dropped, a policy opened, a grant widened, ...), and each mutant must be caught
by at least one: a probe that nothing can fail is no evidence.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import asyncpg
import pytest
from asyncpg import exceptions as pg

from arkacademy.family.adapters import pg_family
from arkacademy.platform.adapters.pg_catalog import read_table_facts
from arkacademy.platform.domain.rls import errors_of, lint_tables
from tests.fixtures.family.pg import (
    APP,
    NOTIFIER,
    PURGE,
    REVIEWER,
    ROLES,
    acting,
    connect_as,
    login_role,
    migrated,
    migrated_with,
)

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="mutation runs use the in-memory implementation")

MIGRATION = Path(pg_family.MIGRATIONS[0])  # the family's only migration: its tables and their row-level security together

HOUSEHOLDS = {"house-1": ("guardian-1a", "guardian-1b"), "house-2": ("guardian-2a",)}
CHILDREN = {"child-1a": "house-1", "child-1b": "house-1", "child-2a": "house-2"}  # two siblings, and a child of another family
GUARDIAN_OF = {guardian: house for house, guardians in HOUSEHOLDS.items() for guardian in guardians}
CHILD_KEYED = ("child_gate", "gate_ledger", "gate_log", "consent_records", "entitlements", "reconsent_requests", "purge_jobs",
               "purge_done")  # the tables a child's scope sees by `child_id`
PROTECTED = ("households", "guardians", "children", *CHILD_KEYED)
TEN = ("guardians", "children", "child_gate", "gate_ledger", "gate_log", "consent_records", "entitlements", "reconsent_requests",
       "purge_jobs", "purge_done")  # `rls.py`'s known gaps before this migration
KEY = {"households": "household_id", "guardians": "guardian_id"}


def run(coroutine):  # noqa: ANN001, ANN201
    return asyncio.run(coroutine)


async def seed(owner: asyncpg.Connection) -> None:
    """Two households, one with a second guardian and siblings, one row of every table for every child (the owner's connection is
    a superuser's: this is how the data got there, not what a request may do)."""
    for house, guardians in HOUSEHOLDS.items():
        await owner.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, $2)", house, list(guardians))
        for position, guardian in enumerate(guardians):
            await owner.execute("INSERT INTO family.guardians (guardian_id, household_id, position, channel, contact) "
                                "VALUES ($1, $2, $3, 'sms', 'guardian@synthetic.example')", guardian, house, position)
    for position, (child, house) in enumerate(CHILDREN.items()):
        await owner.execute("INSERT INTO family.children (child_id, household_id, position, nickname, age_band) "
                            "VALUES ($1, $2, $3, 'kid', 5)", child, house, position)
        await owner.execute("INSERT INTO family.child_gate (child_id, consent, scopes, vpc_ref, epoch) "
                            "VALUES ($1, 'granted', '{core}', 'vpc-synthetic-1', 1)", child)
        await owner.execute("INSERT INTO family.gate_ledger (child_id, day, limit_s) VALUES ($1, '2027-01-18', 1200)", child)
        await owner.execute("INSERT INTO family.gate_log (child_id, seq, event_type, occurred_at, data) "
                            "VALUES ($1, 0, 'ConsentGranted', now(), '{}')", child)
        await owner.execute("INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure) "
                            "VALUES ($1, 1, 'granted', $2, now(), '{core}', '{}')", child, HOUSEHOLDS[house][0])
        await owner.execute("INSERT INTO family.entitlements (child_id, kind, since) VALUES ($1, 'pilot', now())", child)
        await owner.execute("INSERT INTO family.reconsent_requests (child_id, missing, asked_at) VALUES ($1, '{entry-1}', now())", child)
        await owner.execute("INSERT INTO family.purge_jobs (child_id, requested_at, due_at) "
                            "VALUES ($1, now(), now() + interval '7 days')", child)
        await owner.execute("INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ($1, 'tutoring', now())", child)


class Fixture:
    """A migrated, seeded database and the logins that probe it: `owner` is a superuser's connection (set-up and verdicts only),
    `app` the connection of a login that is a member of the platform's roles and is not a superuser."""

    def __init__(self, database, owner: asyncpg.Connection, app: asyncpg.Connection, login: str) -> None:
        self.database, self.owner, self.app, self.login = database, owner, app, login

    async def close(self) -> None:
        await self.app.close()
        await self.owner.close()


async def fixture_of(database, owner: asyncpg.Connection) -> Fixture:
    await seed(owner)
    login = await login_role(owner, *ROLES)
    return Fixture(database, owner, await connect_as(database, login), login)


async def attempt(app: asyncpg.Connection, sql: str, *args, role: str = APP, **scope) -> str:
    """The status of a statement run in a transaction that is rolled back whatever it did, or `DENIED` when the database refused it
    (a privilege the role lacks, or a row its policy does not let the scope write)."""

    class Undo(Exception):
        pass

    try:
        async with acting(app, role, **scope) as connection:
            raise Undo(await connection.execute(sql, *args))
    except Undo as undone:
        return str(undone)
    except pg.InsufficientPrivilegeError:
        return "DENIED"
    except pg.PostgresError as problem:  # the statement got as far as a constraint: no policy stopped it
        return f"ERROR {type(problem).__name__}"


def refused(status: str) -> bool:
    return status == "DENIED" or status in ("UPDATE 0", "DELETE 0")


async def visible(app: asyncpg.Connection, table: str, *, role: str = APP, **scope) -> set[str] | str:
    try:
        async with acting(app, role, **scope) as connection:
            return {r[0] for r in await connection.fetch(f"SELECT {KEY.get(table, 'child_id')} FROM family.{table}")}
    except pg.InsufficientPrivilegeError:
        return "DENIED"


# --- the probes ---------------------------------------------------------------------------------------------------------------


async def visibility_problems(f: Fixture) -> list[str]:
    """What a scope sees: a child its own rows (and no guardian, no household), a guardian its household's profiles (and no gate),
    no scope nothing."""
    problems: list[str] = []

    async def expect(table: str, wanted: set[str], who: str, **scope) -> None:
        got = await visible(f.app, table, **scope)
        if got != wanted:
            problems.append(f"{who} sees {got} of {table}, wanted {sorted(wanted)}")

    for child in CHILDREN:
        for table in ("children", *CHILD_KEYED):
            await expect(table, {child}, f"child {child}", child=child)
        for table in ("households", "guardians"):
            await expect(table, set(), f"child {child}", child=child)
    for guardian, house in GUARDIAN_OF.items():
        await expect("households", {house}, f"guardian {guardian}", guardian=guardian)
        await expect("guardians", set(HOUSEHOLDS[house]), f"guardian {guardian}", guardian=guardian)
        await expect("children", {c for c, h in CHILDREN.items() if h == house}, f"guardian {guardian}", guardian=guardian)
        for table in CHILD_KEYED:
            await expect(table, set(), f"guardian {guardian}", guardian=guardian)
    for table in PROTECTED:
        await expect(table, set(), "a transaction with no scope")
    return problems


def _insert(table: str) -> str:
    return {
        "child_gate": "INSERT INTO family.child_gate (child_id) VALUES ($1)",
        "gate_ledger": "INSERT INTO family.gate_ledger (child_id, day, limit_s) VALUES ($1, '2027-02-01', 1200)",
        "gate_log": "INSERT INTO family.gate_log (child_id, seq, event_type, occurred_at, data) VALUES ($1, 5, 'X', now(), '{}')",
        "consent_records": ("INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure) "
                            "VALUES ($1, 9, 'granted', 'guardian-1a', now(), '{core}', '{}')"),
        "entitlements": "INSERT INTO family.entitlements (child_id, kind, since) VALUES ($1, 'pilot', now())",
        "reconsent_requests": "INSERT INTO family.reconsent_requests (child_id, missing, asked_at) VALUES ($1, '{h}', now())",
        "purge_jobs": "INSERT INTO family.purge_jobs (child_id, requested_at, due_at) VALUES ($1, now(), now() + interval '7 days')",
        "purge_done": "INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ($1, 'x', now())",
    }[table]


# For each table, the child a statement names when it is NOT the scope's: a child that exists where a foreign key needs one.
_FOREIGN = {"child_gate": "child-9z", "entitlements": "child-9z", "reconsent_requests": "child-9z", "purge_jobs": "child-9z"}


async def write_problems(f: Fixture) -> list[str]:
    """What a scope may change: its own rows, and no one else's. Every statement is rolled back whatever it did."""
    problems: list[str] = []
    app = f.app

    async def must_refuse(who: str, sql: str, *args, **scope) -> None:
        status = await attempt(app, sql, *args, **scope)
        if not refused(status):
            problems.append(f"{who} was let through: {sql.split(' VALUES')[0].split(' WHERE')[0]} -> {status}")

    async def must_allow(who: str, sql: str, wanted: str, *args, **scope) -> None:
        status = await attempt(app, sql, *args, **scope)
        if status != wanted:
            problems.append(f"{who} could not do its own: {sql.split(' VALUES')[0].split(' WHERE')[0]} -> {status}")

    # A child's scope: another child's rows (the sibling's and a stranger's) cannot be written, read for update or deleted.
    for victim in ("child-1b", "child-2a"):
        who = f"child-1a on {victim}"
        for table in CHILD_KEYED:
            await must_refuse(who, _insert(table), _FOREIGN.get(table, victim), child="child-1a")
            if table in ("child_gate", "gate_ledger", "entitlements", "reconsent_requests", "purge_jobs", "purge_done"):
                await must_refuse(who, f"UPDATE family.{table} SET child_id = child_id WHERE child_id = $1", victim, child="child-1a")
            if table in ("gate_ledger", "reconsent_requests"):
                await must_refuse(who, f"DELETE FROM family.{table} WHERE child_id = $1", victim, child="child-1a")
        await must_refuse(who, "UPDATE family.child_gate SET child_id = $2 WHERE child_id = $1", victim, "child-1a", child="child-1a")
        await must_refuse(who, "DELETE FROM family.children WHERE child_id = $1", victim, child="child-1a")
        await must_refuse(who, "UPDATE family.children SET nickname = 'x' WHERE child_id = $1", victim, child="child-1a")
    await must_refuse("child-1a", ("INSERT INTO family.children (child_id, household_id, nickname, age_band) "
                                   "VALUES ('child-1c', 'house-1', 'kid', 5)"), child="child-1a")
    await must_refuse("child-1a", "INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-9', '{guardian-1a}')",
                      child="child-1a")
    await must_refuse("child-1a", ("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
                                   "VALUES ('guardian-9', 'house-1', 'sms', 'x@synthetic.example')"), child="child-1a")
    await must_refuse("child-1a", "UPDATE family.households SET guardian_ids = guardian_ids WHERE household_id = 'house-1'", child="child-1a")
    # ... and the child can change what is its own (a scope that is refused everything proves nothing).
    own = "child-1a"
    for sql, wanted in (
        ("UPDATE family.child_gate SET epoch = epoch + 1 WHERE child_id = $1", "UPDATE 1"),
        ("UPDATE family.gate_ledger SET limit_s = limit_s + 1 WHERE child_id = $1", "UPDATE 1"),
        ("INSERT INTO family.gate_log (child_id, seq, event_type, occurred_at, data) VALUES ($1, 5, 'X', now(), '{}')", "INSERT 0 1"),
        (_insert("consent_records"), "INSERT 0 1"),
        ("UPDATE family.entitlements SET kind = 'paid' WHERE child_id = $1", "UPDATE 1"),
        ("UPDATE family.reconsent_requests SET missing = '{a,b}' WHERE child_id = $1", "UPDATE 1"),
        ("DELETE FROM family.reconsent_requests WHERE child_id = $1", "DELETE 1"),
        ("UPDATE family.purge_jobs SET completed_at = now() WHERE child_id = $1", "UPDATE 1"),
        ("INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ($1, 'x', now())", "INSERT 0 1"),
        ("DELETE FROM family.children WHERE child_id = $1", "DELETE 1"),
    ):
        await must_allow(own, sql, wanted, own, child=own)

    # A guardian's scope: the household's guardians and children, and no other household's; nobody joins a household by saying so.
    guardian = "guardian-1a"
    for sql in (
        ("INSERT INTO family.children (child_id, household_id, nickname, age_band) VALUES ('child-2c', 'house-2', 'kid', 5)"),
        ("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
         "VALUES ('guardian-2c', 'house-2', 'sms', 'x@synthetic.example')"),
        "INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-9', '{guardian-2a}')",
        "UPDATE family.children SET nickname = 'x' WHERE household_id = 'house-2'",
        "UPDATE family.guardians SET channel = 'email' WHERE household_id = 'house-2'",
        "DELETE FROM family.children WHERE household_id = 'house-2'",
        "DELETE FROM family.guardians WHERE household_id = 'house-2'",
        "UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'guardian-1a') WHERE household_id = 'house-2'",
        "UPDATE family.children SET household_id = 'house-1' WHERE child_id = 'child-2a'",  # taking a stranger's child in
        "UPDATE family.children SET household_id = 'house-2' WHERE child_id = 'child-1a'",  # giving a child to a stranger
        "UPDATE family.households SET guardian_ids = '{}' WHERE household_id = 'house-1'",  # leaving the household one is in
        "INSERT INTO family.child_gate (child_id) VALUES ('child-1a')",  # a guardian's scope is not a child's
        "UPDATE family.child_gate SET epoch = 99 WHERE child_id = 'child-1a'",
        "DELETE FROM family.gate_ledger WHERE child_id = 'child-1a'",
    ):
        await must_refuse(f"{guardian} (house-1)", sql, guardian=guardian)
    for sql, wanted in (
        ("INSERT INTO family.children (child_id, household_id, nickname, age_band) VALUES ('child-1c', 'house-1', 'kid', 5)", "INSERT 0 1"),
        ("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
         "VALUES ('guardian-1c', 'house-1', 'sms', 'x@synthetic.example')", "INSERT 0 1"),
        ("UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'guardian-1c') WHERE household_id = 'house-1'", "UPDATE 1"),
        ("UPDATE family.children SET nickname = 'renamed' WHERE child_id = 'child-1b'", "UPDATE 1"),
        ("UPDATE family.guardians SET channel = 'email' WHERE guardian_id = 'guardian-1b'", "UPDATE 1"),
        ("INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-3', '{guardian-1a}')", "INSERT 0 1"),
    ):
        await must_allow(guardian, sql, wanted, guardian=guardian)
    # A guardian who signs up has no household yet: the household, then the guardian, in one transaction of the guardian's scope.
    try:
        async with acting(app, APP, guardian="guardian-3a") as c:
            await c.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-3', '{guardian-3a}')")
            await c.execute("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
                            "VALUES ('guardian-3a', 'house-3', 'sms', 'x@synthetic.example')")
            seen = await c.fetchval("SELECT count(*) FROM family.guardians")
            if seen != 1:
                problems.append(f"a new guardian sees {seen} guardians, wanted only themself")
            raise _Undo
    except _Undo:
        pass
    except pg.InsufficientPrivilegeError as refused_signup:
        problems.append(f"a guardian could not sign up: {refused_signup}")

    # No scope at all: nothing can be written.
    for table in CHILD_KEYED:
        await must_refuse("a transaction with no scope", _insert(table), "child-1a" if table in ("gate_ledger", "gate_log", "consent_records", "purge_done") else "child-9z")
    await must_refuse("a transaction with no scope", "INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-9', '{}')")
    await must_refuse("a transaction with no scope", "UPDATE family.child_gate SET epoch = 99")
    await must_refuse("a transaction with no scope", "DELETE FROM family.children")
    return problems


class _Undo(Exception):
    pass


async def lock_problems(f: Fixture) -> list[str]:
    """The gate's co-transactions under a scope: `FOR SHARE` and `FOR UPDATE` lock the child's own row and take no lock on a
    neighbour's (the policy applies to a row lock as it does to a read, and a lock needs the UPDATE privilege)."""
    problems: list[str] = []
    async with acting(f.app, APP, child="child-1a") as c:
        for victim in ("child-1b", "child-2a"):
            for mode in ("SHARE", "UPDATE", "UPDATE NOWAIT", "NO KEY UPDATE", "KEY SHARE"):
                rows = await c.fetch(f"SELECT child_id FROM family.child_gate WHERE child_id = '{victim}' FOR {mode}")
                if rows:
                    problems.append(f"child-1a locked {victim}'s gate FOR {mode}")
        for victim in ("child-1b", "child-2a"):  # nothing is held on them: another transaction takes the row at once
            try:
                async with f.owner.transaction():
                    await f.owner.fetchval(f"SELECT child_id FROM family.child_gate WHERE child_id = '{victim}' FOR UPDATE NOWAIT")
            except pg.LockNotAvailableError:
                problems.append(f"{victim}'s gate is held by the scope of another child")
        own = await c.fetch("SELECT child_id FROM family.child_gate WHERE child_id = 'child-1a' FOR SHARE")
        if [r[0] for r in own] != ["child-1a"]:
            problems.append("a child's own gate cannot be read FOR SHARE under its scope")
        try:
            async with f.owner.transaction():
                await f.owner.fetchval("SELECT child_id FROM family.child_gate WHERE child_id = 'child-1a' FOR UPDATE NOWAIT")
            problems.append("a share lock on the child's own gate does not hold off a writer")
        except pg.LockNotAvailableError:
            pass
    async with acting(f.app, APP, child="child-1a") as c:
        mine = await c.fetch("SELECT child_id FROM family.child_gate WHERE child_id = 'child-1a' FOR UPDATE NOWAIT")
        if [r[0] for r in mine] != ["child-1a"]:
            problems.append("a child's own gate cannot be taken FOR UPDATE under its scope")
    async with acting(f.app, APP, guardian="guardian-1a") as c:  # a guardian's scope holds no gate at all
        if await c.fetch("SELECT child_id FROM family.child_gate FOR SHARE"):
            problems.append("a guardian's scope read a gate FOR SHARE")
    async with acting(f.app, APP) as c:
        if await c.fetch("SELECT child_id FROM family.child_gate FOR UPDATE"):
            problems.append("a transaction with no scope locked a gate")
    return problems


# What each role may do with each family table: the contract of the migration, written out so that a grant that grows fails a test.
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE")
GRANTED = {
    APP: {"households": {"SELECT", "INSERT"}, "guardians": set(PRIVILEGES), "children": set(PRIVILEGES),
          "child_gate": {"SELECT", "INSERT", "UPDATE"}, "gate_ledger": set(PRIVILEGES), "gate_log": {"SELECT", "INSERT"},
          "consent_records": {"SELECT", "INSERT"}, "entitlements": {"SELECT", "INSERT", "UPDATE"},
          "reconsent_requests": set(PRIVILEGES), "purge_jobs": {"SELECT", "INSERT", "UPDATE"},
          "purge_done": {"SELECT", "INSERT", "UPDATE"}, "outbox": {"SELECT", "INSERT"}},
    NOTIFIER: {"households": {"SELECT"}, "guardians": {"SELECT"}, "children": {"SELECT"}, "child_gate": {"SELECT"}},
    PURGE: {"purge_jobs": {"SELECT"}, "purge_done": {"SELECT"}},
    REVIEWER: {},
}
COLUMNS = {("households", "guardian_ids"): True, ("households", "household_id"): False, ("outbox", "done_at"): True,
           ("outbox", "payload"): False, ("outbox", "topic"): False}


async def privilege_problems(f: Fixture) -> list[str]:
    """The grants on the family schema by role, and what a login of no role can do (nothing)."""
    problems: list[str] = []
    nobody = await login_role(f.owner)
    tables = PROTECTED + ("outbox",)
    for role, allowed in {**GRANTED, nobody: {}}.items():
        for table in tables:
            for privilege in PRIVILEGES:
                has = await f.owner.fetchval("SELECT has_table_privilege($1, $2, $3)", role, f"family.{table}", privilege)
                if has != (privilege in allowed.get(table, set())):
                    problems.append(f"{role} {'has' if has else 'lacks'} {privilege} on {table}")
        has_usage = await f.owner.fetchval("SELECT has_schema_privilege($1, 'family', 'USAGE')", role)
        if has_usage != (role != nobody and role != REVIEWER):
            problems.append(f"{role} {'has' if has_usage else 'lacks'} USAGE on the schema")
    for (table, column), wanted in COLUMNS.items():
        has = await f.owner.fetchval("SELECT has_column_privilege($1, $2, $3, 'UPDATE')", APP, f"family.{table}", column)
        if has != wanted:
            problems.append(f"{APP} {'has' if has else 'lacks'} UPDATE on {table}.{column}")
    return problems


async def cross_child_problems(f: Fixture) -> list[str]:
    """The roles that work across children: what they read, and that they write nothing."""
    problems: list[str] = []
    everyone = set(CHILDREN)
    for role, tables in ((NOTIFIER, {"households": set(HOUSEHOLDS), "guardians": set(GUARDIAN_OF), "children": everyone,
                                     "child_gate": everyone}),
                         (PURGE, {"purge_jobs": everyone, "purge_done": everyone})):
        for table, wanted in tables.items():
            got = await visible(f.app, table, role=role)
            if got != wanted:
                problems.append(f"{role} sees {got} of {table}, wanted {sorted(wanted)}")
        for table in set(PROTECTED) - set(tables):
            got = await visible(f.app, table, role=role)
            if got != "DENIED":
                problems.append(f"{role} could read {table}: {got}")
    for table in PROTECTED:
        if await visible(f.app, table, role=REVIEWER) != "DENIED":
            problems.append(f"{REVIEWER} could read {table}")
    for role in (NOTIFIER, PURGE, REVIEWER):  # nothing is written across children, by anyone but the application's scope
        for table in PROTECTED:
            for sql in (f"UPDATE family.{table} SET {KEY.get(table, 'child_id')} = {KEY.get(table, 'child_id')}",
                        f"DELETE FROM family.{table}"):
                status = await attempt(f.app, sql, role=role)
                if status != "DENIED":
                    problems.append(f"{role} could run {sql}: {status}")
        for sql in ("INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ('child-1a', 'y', now())",
                    "INSERT INTO family.entitlements (child_id, kind, since) VALUES ('child-9z', 'pilot', now())"):
            status = await attempt(f.app, sql, role=role, child="child-1a")
            if status != "DENIED":
                problems.append(f"{role} could insert under a scope: {sql.split(' VALUES')[0]}: {status}")
    return problems


async def lint_problems(f: Fixture) -> list[str]:
    """The platform's lint over the catalog, with no exemption: every table of the schema that holds a child's or a guardian's rows
    is enabled, forced and has a policy tied to a scope, and so do the household rows the policies read."""
    facts = [t for t in await read_table_facts(f.owner) if t.schema == "family"]
    problems = [f"{finding.table}: {finding.code}" for finding in errors_of(lint_tables(facts, exemptions={}))]
    by_name = {t.table: t for t in facts}
    for table in PROTECTED:
        found = by_name.get(table)
        if found is None or not (found.rls_enabled and found.rls_forced and any(p.scoped for p in found.policies)):
            problems.append(f"{table} is not enabled, forced and tied to a scope")
    for table in (*TEN, "households"):
        if table in by_name and not by_name[table].protected:
            problems.append(f"{table}: {by_name[table].violations()}")
    return problems


async def owner_problems(f: Fixture) -> list[str]:
    """`FORCE`: the owner of the tables is held to the policies too. The tables go to a login that is not a superuser, and no policy
    names it, so it sees no row and writes none; without `FORCE` it would see them all."""
    problems: list[str] = []
    owner_login = await login_role(f.owner)
    await f.owner.execute(f"ALTER SCHEMA family OWNER TO {owner_login}")
    for table in PROTECTED:
        await f.owner.execute(f"ALTER TABLE family.{table} OWNER TO {owner_login}")
    connection = await connect_as(f.database, owner_login)
    try:
        for table in PROTECTED:
            seen = await connection.fetchval(f"SELECT count(*) FROM family.{table}")
            if seen:
                problems.append(f"the owner reads {seen} rows of {table}")
        async with connection.transaction():
            await connection.execute("SELECT set_config('app.child_id', 'child-1a', true), set_config('app.guardian_id', 'guardian-1a', true)")
            for table in PROTECTED:
                if await connection.fetchval(f"SELECT count(*) FROM family.{table}"):
                    problems.append(f"the owner reads {table} under a scope")
    finally:
        await connection.close()
    return problems


async def all_problems(f: Fixture) -> dict[str, list[str]]:
    return {
        "lint": await lint_problems(f),
        "visibility": await visibility_problems(f),
        "writes": await write_problems(f),
        "locks": await lock_problems(f),
        "privileges": await privilege_problems(f),
        "cross-child": await cross_child_problems(f),
        "owner": await owner_problems(f),  # last: it hands the tables to another role
    }


# --- the schema as migrated -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_platforms_migrator_applies_the_migration_and_every_probe_finds_the_schema_sound(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)  # the platform's migrator: roles, then the migration in a transaction, then the lint
        f = await fixture_of(pg_database, owner)
        try:
            found = await all_problems(f)
            assert found == {name: [] for name in found}, found
        finally:
            await f.close()

    run(scenario())


def test_the_login_that_probes_is_neither_a_superuser_nor_able_to_bypass_row_level_security(pg_database) -> None:
    async def scenario() -> None:
        f = await fixture_of(pg_database, await migrated(pg_database))
        try:
            for role in (f.login, *ROLES):
                row = await f.owner.fetchrow("SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = $1", role)
                assert tuple(row) == (False, False, False), role
            assert await f.app.fetchval("SELECT current_setting('is_superuser')") == "off"
            with pytest.raises(pg.InsufficientPrivilegeError):  # `NOINHERIT`: no privilege until a statement names a role
                await f.app.fetchval("SELECT count(*) FROM family.child_gate")
        finally:
            await f.close()

    run(scenario())


def test_a_login_that_is_not_a_member_of_a_role_cannot_take_it_so_the_app_cannot_become_the_purge(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        app_only = await login_role(owner, APP)
        connection = await connect_as(pg_database, app_only)
        try:
            async with connection.transaction():
                await connection.execute(f"SET LOCAL ROLE {APP}")
            with pytest.raises(pg.InsufficientPrivilegeError):
                async with connection.transaction():
                    await connection.execute(f"SET LOCAL ROLE {PURGE}")
            with pytest.raises(pg.InsufficientPrivilegeError):
                async with connection.transaction():
                    await connection.execute(f"SET LOCAL ROLE {NOTIFIER}")
        finally:
            await connection.close()
            await owner.close()

    run(scenario())


def test_the_lint_of_the_platform_finds_the_ten_known_gaps_protected_and_nothing_to_exempt(pg_database) -> None:
    from arkacademy.platform.domain.rls import KNOWN_GAPS

    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            facts = await read_table_facts(owner)
            by_name = {t.name: t for t in facts}
            for table in TEN:
                assert by_name[f"family.{table}"].protected, (table, by_name[f"family.{table}"].violations())
            gaps = {name for name in KNOWN_GAPS if name.startswith("family.")}
            assert gaps <= {f"family.{t}" for t in TEN}  # nothing the platform exempts is left unprotected
            assert errors_of(lint_tables(facts, exemptions={})) == ()
        finally:
            await owner.close()

    run(scenario())


# --- the migration itself ------------------------------------------------------------------------------------------------------


def test_the_migration_can_be_applied_again_and_leaves_the_schema_as_sound(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        await owner.execute(MIGRATION.read_text(encoding="utf-8"))  # idempotent
        f = await fixture_of(pg_database, owner)
        try:
            found = await all_problems(f)
            assert found == {name: [] for name in found}, found
        finally:
            await f.close()

    run(scenario())


def test_a_fresh_database_takes_the_migration_through_the_platforms_lint_with_no_exemption_at_all(pg_database) -> None:
    """The lint runs after every migration over every table, so the tables must be protected by the migration that makes them: with
    the platform's list of known gaps empty, the family's migration is still accepted on an empty database."""
    from arkacademy.platform.adapters.pg_migrations import PgMigrationStore
    from arkacademy.platform.application.migrator import migrate
    from tests.fixtures.family.pg import family_files

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            report = await migrate(family_files(), PgMigrationStore(connection), exemptions={})
            assert [(a.context, a.version) for a in report.applied] == [("platform", 1), ("family", 1)]
            assert report.notices == ()  # nothing is exempt, so nothing is stale
        finally:
            await connection.close()

    run(scenario())


# --- mutants of the schema: each must be caught ----------------------------------------------------------------------------------

FORCE_GATE = "ALTER TABLE family.child_gate FORCE ROW LEVEL SECURITY;\n"
ENABLE_JOBS = "ALTER TABLE family.purge_jobs ENABLE ROW LEVEL SECURITY;\n"
LOG_POLICY = """DROP POLICY IF EXISTS by_child ON family.gate_log;
CREATE POLICY by_child ON family.gate_log TO arkacademy_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
"""
GATE_POLICY = """CREATE POLICY by_child ON family.child_gate TO arkacademy_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
"""
GUARDIAN_POLICY = """CREATE POLICY by_household ON family.guardians TO arkacademy_app
    USING (household_id IN (SELECT h.household_id FROM family.households h
                             WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))
    WITH CHECK (household_id IN (SELECT h.household_id FROM family.households h
                                  WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)));
"""
HOUSEHOLD_POLICY = """CREATE POLICY by_guardian ON family.households TO arkacademy_app
    USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))
    WITH CHECK (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids));
"""
ENTITLEMENT_POLICY = """CREATE POLICY by_child ON family.entitlements TO arkacademy_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
"""
NOTIFIER_GRANT = "GRANT SELECT ON family.households, family.guardians, family.children, family.child_gate TO arkacademy_notifier;\n"
PURGE_GRANT = "GRANT SELECT ON family.purge_jobs, family.purge_done TO arkacademy_purge;\n"
LOG_GRANT = "GRANT SELECT, INSERT ON family.gate_log TO arkacademy_app;\n"
CHILD_PROFILE_POLICY = """CREATE POLICY by_child ON family.children FOR SELECT TO arkacademy_app
    USING (child_id = current_setting('app.child_id', true));
"""

MUTANTS = {
    "the gate is not forced": (FORCE_GATE, ""),
    "row-level security is not enabled on the purge jobs": (ENABLE_JOBS, ""),
    "the incident log of the gate has no policy": (LOG_POLICY, ""),
    "the gate policy is open to every child": (GATE_POLICY, GATE_POLICY.replace(
        "USING (child_id = current_setting('app.child_id', true))\n    WITH CHECK (child_id = current_setting('app.child_id', true))",
        "USING (true)\n    WITH CHECK (true)")),
    "the gate policy reads the child from the row, not the scope": (GATE_POLICY, GATE_POLICY.replace(
        "USING (child_id = current_setting('app.child_id', true))\n    WITH CHECK (child_id = current_setting('app.child_id', true))",
        "USING (child_id = child_id)\n    WITH CHECK (child_id = child_id)")),
    "every guardian sees every household's guardians": (GUARDIAN_POLICY, GUARDIAN_POLICY.replace(
        "USING (household_id IN (SELECT h.household_id FROM family.households h\n                             WHERE "
        "NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))", "USING (true)")),
    "a guardian can put themself into any household": (HOUSEHOLD_POLICY, HOUSEHOLD_POLICY.replace(
        "USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))", "USING (true)")),
    "a child's scope may not change its own entitlement": (ENTITLEMENT_POLICY, """CREATE POLICY by_child ON family.entitlements FOR SELECT TO arkacademy_app
    USING (child_id = current_setting('app.child_id', true));
"""),
    "a child cannot read its own profile": (CHILD_PROFILE_POLICY, ""),
    "the notifier may write what it reads": (NOTIFIER_GRANT, NOTIFIER_GRANT.replace("GRANT SELECT ON", "GRANT SELECT, INSERT, UPDATE, DELETE ON")),
    "the purge may read the gates": (PURGE_GRANT, PURGE_GRANT + "CREATE POLICY purge_reads ON family.child_gate FOR SELECT TO arkacademy_purge "
                                     "USING (true);\nGRANT SELECT ON family.child_gate TO arkacademy_purge;\n"),
    "the gate log may be changed by the application": (LOG_GRANT, "GRANT SELECT, INSERT, UPDATE, DELETE ON family.gate_log TO arkacademy_app;\n"),
}


@pytest.mark.invariant("PLT-P2", "integration")
@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_a_mutant_of_the_migration_is_caught_by_the_probes(pg_database, name: str) -> None:
    old, new = MUTANTS[name]
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.count(old) == 1, "the mutant must change the migration, once"
    assert new != old

    async def scenario() -> None:
        owner = await migrated_with(pg_database, {1: sql.replace(old, new)})
        f = await fixture_of(pg_database, owner)
        try:
            found = await all_problems(f)
            assert any(found.values()), f"the probes did not notice: {name}"
        finally:
            await f.close()

    run(scenario())
