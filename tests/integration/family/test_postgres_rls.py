"""Row-level security on the family schema against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not
installed; not run in mutation runs, which measure the domain and the application with the in-memory implementation).

PLT-P2 S2 and constitution principle I: a learner's rows are seen and written only under that learner's scope, a guardian's household
only under that guardian's, and the roles that work across learners read and delete and nothing else. Every check here connects as a
login that is neither a superuser nor `BYPASSRLS` (both ignore row-level security whatever the tables say) and takes the role and
the scope of a transaction the way the application does: `SET LOCAL ROLE`, then `set_config('app.learner_id', ..., true)`.

The checks are *probes*: each returns what it found wrong, and the schema passes when every probe finds nothing. The same probes run
on mutants of `0001_family.sql` (a forced policy dropped, a policy opened, a grant widened, ...), and each mutant must be caught
by at least one: a probe that nothing can fail is no evidence. The mutants below are the ones somebody thought of;
`test_postgres_rls_sweep.py` runs the probes on every mutant that the migration's own text offers (`rls_sweep.py`).
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest
from asyncpg import exceptions as pg

from socratic_ai_tutor.family.adapters import pg_family
from socratic_ai_tutor.platform.adapters.pg_catalog import read_table_facts
from socratic_ai_tutor.platform.domain.rls import errors_of, lint_tables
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

HOUSEHOLDS = {"house-1": ("guardian-1a", "guardian-1b"), "house-2": ("guardian-2a",), "adult-1": (), "adult-2": ()}
LEARNERS = {"learner-1a": "house-1", "learner-1b": "house-1", "learner-2a": "house-2",  # two siblings, and a learner of another family
            "adult-1": "adult-1", "adult-2": "adult-2"}  # two adults, each the household itself and with no guardian
ADULTS = frozenset({"adult-1", "adult-2"})
GUARDIAN_OF = {guardian: house for house, guardians in HOUSEHOLDS.items() for guardian in guardians}
LEARNER_KEYED = ("learner_gate", "gate_ledger", "gate_log", "consent_records", "entitlements", "reconsent_requests", "purge_jobs",
               "purge_done")  # the tables a learner's scope sees by `learner_id`
PROTECTED = ("households", "guardians", "learners", *LEARNER_KEYED)
TEN = ("guardians", "learners", "learner_gate", "gate_ledger", "gate_log", "consent_records", "entitlements", "reconsent_requests",
       "purge_jobs", "purge_done")  # `rls.py`'s known gaps before this migration
KEY = {"households": "household_id", "guardians": "guardian_id"}


def run(coroutine):
    return asyncio.run(coroutine)


async def seed(owner: asyncpg.Connection) -> None:
    """Two households of minors, one with a second guardian and siblings, two adults' own accounts, and one row of every table for
    every learner (the owner's connection is a superuser's: this is how the data got there, not what a request may do)."""
    for house, guardians in HOUSEHOLDS.items():
        await owner.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, $2)", house, list(guardians))
        for position, guardian in enumerate(guardians):
            await owner.execute("INSERT INTO family.guardians (guardian_id, household_id, position, channel, contact) "
                                "VALUES ($1, $2, $3, 'sms', 'guardian@synthetic.example')", guardian, house, position)
    for position, (learner, house) in enumerate(LEARNERS.items()):
        adult = learner in ADULTS
        await owner.execute("INSERT INTO family.learners (learner_id, household_id, position, nickname, age_band, jurisdiction, channel, contact) "
                            "VALUES ($1, $2, $3, 'kid', $4, 'US', $5, $6)", learner, house, position, "adult" if adult else "minor",
                            "email" if adult else None, "adult@synthetic.example" if adult else None)
        await owner.execute("INSERT INTO family.learner_gate (learner_id, band, consent, scopes, vpc_ref, epoch, limit_setting_s, basis) "
                            "VALUES ($1, $2, 'granted', '{core}', 'vpc-synthetic-1', 1, $3, $4)", learner,
                            "adult" if adult else "minor", 3600 if adult else 1200, "self" if adult else "guardian")
        await owner.execute("INSERT INTO family.gate_ledger (learner_id, day, limit_s) VALUES ($1, '2027-01-18', 1200)", learner)
        await owner.execute("INSERT INTO family.gate_log (learner_id, seq, event_type, occurred_at, data) "
                            "VALUES ($1, 0, 'ConsentGranted', now(), '{}')", learner)
        await owner.execute("INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure) "
                            "VALUES ($1, 1, 'granted', $2, $3, now(), '{core}', '{}')", learner, "self" if adult else "guardian",
                            learner if adult else HOUSEHOLDS[house][0])
        await owner.execute("INSERT INTO family.entitlements (learner_id, kind, since) VALUES ($1, 'pilot', now())", learner)
        await owner.execute("INSERT INTO family.reconsent_requests (learner_id, missing, asked_at) VALUES ($1, '{entry-1}', now())", learner)
        await owner.execute("INSERT INTO family.purge_jobs (learner_id, requested_at, due_at) "
                            "VALUES ($1, now(), now() + interval '7 days')", learner)
        await owner.execute("INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ($1, 'tutoring', now())", learner)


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
            return {r[0] for r in await connection.fetch(f"SELECT {KEY.get(table, 'learner_id')} FROM family.{table}")}
    except pg.InsufficientPrivilegeError:
        return "DENIED"
    except pg.PostgresError as problem:  # a policy that fails instead of showing nothing is a defect too
        return f"ERROR {type(problem).__name__}"


# --- the probes ---------------------------------------------------------------------------------------------------------------


async def visibility_problems(f: Fixture) -> list[str]:
    """What a scope sees: a minor its own rows (and no guardian, no household), an adult its own rows and the account that is theirs (and
    no guardian), a guardian its household's profiles (and no gate, and no adult's account), no scope nothing."""
    problems: list[str] = []

    async def expect(table: str, who: str, **scope) -> None:
        got, wanted = await visible(f.app, table, **scope), shown(table, **scope)
        if got != wanted:
            problems.append(f"{who} sees {got} of {table}, wanted {sorted(wanted)}")

    for learner in LEARNERS:
        for table in PROTECTED:
            await expect(table, f"learner {learner}", learner=learner)
    for guardian in GUARDIAN_OF:
        for table in PROTECTED:
            await expect(table, f"guardian {guardian}", guardian=guardian)
    for table in PROTECTED:
        await expect(table, "a transaction with no scope")
    return problems


def shown(table: str, *, learner: str | None = None, guardian: str | None = None) -> set[str]:
    """What the seed holds in `table` that a scope may see: the oracle of the probes below, written from the policies' account in the
    migration's header and not from their SQL."""
    wanted: set[str] = set()
    if learner is not None and table in ("learners", *LEARNER_KEYED):
        wanted |= {learner}
    if learner in ADULTS and table == "households":
        wanted |= {learner}  # an adult's account is the adult's own rows, the household included
    if guardian is not None:
        house = GUARDIAN_OF[guardian]
        wanted |= {"households": {house}, "guardians": set(HOUSEHOLDS[house]),
                   "learners": {c for c, h in LEARNERS.items() if h == house}}.get(table, set())
    return wanted


async def fresh_session_problems(f: Fixture) -> list[str]:
    """A session that has never served a scope has no `app.learner_id` and no `app.guardian_id` at all, and a policy that read a setting
    without `missing_ok` would fail where it should show nothing. The first transaction of a new connection, in each kind of scope,
    shows exactly what that scope shows."""
    problems: list[str] = []
    for scope in ({}, {"learner": "learner-1a"}, {"learner": "adult-1"}, {"guardian": "guardian-1a"}):
        connection = await connect_as(f.database, f.login)
        try:
            for table in PROTECTED:
                got = await visible(connection, table, **scope)
                if got != shown(table, **scope):
                    problems.append(f"the first transaction of a new connection in scope {scope or 'none'} sees {got} of {table}")
            for table in PROTECTED:  # the policies of the other commands read the settings too (a delete policy of a learner, say)
                key = KEY.get(table, "learner_id")
                for sql in (f"UPDATE family.{table} SET {key} = {key}", f"DELETE FROM family.{table}"):
                    status = await attempt(connection, sql, **scope)
                    if status.startswith("ERROR"):
                        problems.append(f"in scope {scope or 'none'} a new connection fails on {sql}: {status}")
            # ... and so do the policies of an insert (a household of strangers is refused to every scope, in a session with no setting)
            status = await attempt(connection, HOUSEHOLD_ROW.format(house="house-9", members="{guardian-9}"), **scope)
            if status != "DENIED":
                problems.append(f"in scope {scope or 'none'} a new connection is not refused a household of strangers: {status}")
        finally:
            await connection.close()
    return problems


async def reset_scope_problems(f: Fixture) -> list[str]:
    """A setting that a transaction set locally is back to the empty string, not to unset, when the transaction ends, and a member list
    can hold an empty id (nothing in the schema says it cannot). A household with one is no scope's: not a transaction with no
    scope, not a learner's, not another guardian's, on a connection that has served a guardian before."""
    problems: list[str] = []
    await f.owner.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ('house-empty', ARRAY[''])")
    await f.owner.execute("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
                          "VALUES ('guardian-empty', 'house-empty', 'sms', 'x@synthetic.example')")
    await f.owner.execute("INSERT INTO family.learners (learner_id, household_id, nickname, age_band, jurisdiction) "
                          "VALUES ('learner-empty', 'house-empty', 'kid', 'minor', 'US')")
    try:
        async with acting(f.app, APP, guardian="guardian-1a"):
            pass  # the connection has now served a guardian's scope
        for table, key in (("households", "house-empty"), ("guardians", "guardian-empty"), ("learners", "learner-empty")):
            for scope in ({}, {"learner": "learner-1a"}, {"guardian": "guardian-2a"}):
                got = await visible(f.app, table, **scope)
                if got == "DENIED" or key in got:
                    problems.append(f"scope {scope or 'none'} sees the household of an empty id in {table}: {got}")
        for sql in (HOUSEHOLD_ROW.format(house="house-empty-2", members='{""}'),  # ... nor can it be made, nor can a household be made it
                    "UPDATE family.households SET guardian_ids = ARRAY['']"):
            for scope in ({}, {"learner": "learner-1a"}, {"guardian": "guardian-2a"}):
                status = await attempt(f.app, sql, **scope)
                if not refused(status):
                    problems.append(f"scope {scope or 'none'} could run {sql} with a reset setting: {status}")
    finally:
        await f.owner.execute("DELETE FROM family.households WHERE household_id = 'house-empty'")  # its guardians and learners go with it
    return problems


async def membership_problems(f: Fixture) -> list[str]:
    """Membership is the household's own member list: a guardian that a member took out of it sees nothing of the household from the
    next transaction on, and the member that stayed still sees the household's rows."""
    problems: list[str] = []
    async with acting(f.app, APP, guardian="guardian-1a") as c:
        await c.execute("UPDATE family.households SET guardian_ids = array_remove(guardian_ids, 'guardian-1b') "
                        "WHERE household_id = 'house-1'")
    try:
        for table in ("households", "guardians", "learners"):
            got = await visible(f.app, table, guardian="guardian-1b")
            if got != set():
                problems.append(f"a guardian who was taken out of the household sees {got} of {table}")
        if await visible(f.app, "guardians", guardian="guardian-1a") != set(HOUSEHOLDS["house-1"]):
            problems.append("the guardian who stayed no longer sees the household's guardians")
    finally:
        await f.owner.execute("UPDATE family.households SET guardian_ids = $1 WHERE household_id = 'house-1'", list(HOUSEHOLDS["house-1"]))
    return problems


def _insert(table: str) -> str:
    return {
        "learner_gate": "INSERT INTO family.learner_gate (learner_id, band, limit_setting_s) VALUES ($1, 'minor', 1200)",
        "gate_ledger": "INSERT INTO family.gate_ledger (learner_id, day, limit_s) VALUES ($1, '2027-02-01', 1200)",
        "gate_log": "INSERT INTO family.gate_log (learner_id, seq, event_type, occurred_at, data) VALUES ($1, 5, 'X', now(), '{}')",
        "consent_records": ("INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure) "
                            "VALUES ($1, 9, 'granted', 'guardian', 'guardian-1a', now(), '{core}', '{}')"),
        "entitlements": "INSERT INTO family.entitlements (learner_id, kind, since) VALUES ($1, 'pilot', now())",
        "reconsent_requests": "INSERT INTO family.reconsent_requests (learner_id, missing, asked_at) VALUES ($1, '{h}', now())",
        "purge_jobs": "INSERT INTO family.purge_jobs (learner_id, requested_at, due_at) VALUES ($1, now(), now() + interval '7 days')",
        "purge_done": "INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ($1, 'x', now())",
    }[table]


# For each table, the learner a statement names when it is NOT the scope's: a learner that exists where a foreign key needs one.
_FOREIGN = {"learner_gate": "learner-9z", "entitlements": "learner-9z", "reconsent_requests": "learner-9z", "purge_jobs": "learner-9z"}

MINOR_PROFILE = ("INSERT INTO family.learners (learner_id, household_id, nickname, age_band, jurisdiction) "
                 "VALUES ('{learner}', '{house}', 'kid', 'minor', 'US')")
ADULT_PROFILE = ("INSERT INTO family.learners (learner_id, household_id, nickname, age_band, jurisdiction, channel, contact) "
                 "VALUES ('{learner}', '{house}', 'kid', 'adult', 'US', 'email', 'x@synthetic.example')")
GUARDIAN_ROW = ("INSERT INTO family.guardians (guardian_id, household_id, channel, contact) "
                "VALUES ('{guardian}', '{house}', 'sms', 'x@synthetic.example')")
HOUSEHOLD_ROW = "INSERT INTO family.households (household_id, guardian_ids) VALUES ('{house}', '{members}')"
GATE_ROW = "INSERT INTO family.learner_gate (learner_id, band, limit_setting_s, consent, scopes, vpc_ref, basis) " \
           "VALUES ('{learner}', '{band}', 1200, 'granted', '{{core}}', 'v', '{basis}')"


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

    # A learner's scope, a minor's or an adult's: another learner's rows (the sibling's, a stranger's, an adult's) cannot be written, read
    # for update or deleted.
    for scoped, victims in (("learner-1a", ("learner-1b", "learner-2a", "adult-2")), ("adult-1", ("adult-2", "learner-1a", "learner-2a"))):
        for victim in victims:
            who = f"{scoped} on {victim}"
            for table in LEARNER_KEYED:
                await must_refuse(who, _insert(table), _FOREIGN.get(table, victim), learner=scoped)
                if table in ("learner_gate", "gate_ledger", "entitlements", "reconsent_requests", "purge_jobs", "purge_done"):
                    await must_refuse(who, f"UPDATE family.{table} SET learner_id = learner_id WHERE learner_id = $1", victim, learner=scoped)
                if table in ("gate_ledger", "reconsent_requests"):
                    await must_refuse(who, f"DELETE FROM family.{table} WHERE learner_id = $1", victim, learner=scoped)
            await must_refuse(who, "UPDATE family.learner_gate SET learner_id = $2 WHERE learner_id = $1", victim, scoped, learner=scoped)
            await must_refuse(who, "DELETE FROM family.learners WHERE learner_id = $1", victim, learner=scoped)
            await must_refuse(who, "UPDATE family.learners SET nickname = 'x' WHERE learner_id = $1", victim, learner=scoped)
    await must_refuse("learner-1a", MINOR_PROFILE.format(learner="learner-1c", house="house-1"), learner="learner-1a")
    # A minor's own profile is the guardians' to change: a minor's scope cannot rename itself, give itself another household (the
    # notifier would then reach the guardians of strangers), make itself a profile it does not have, or become an adult.
    for sql in ("UPDATE family.learners SET nickname = 'x' WHERE learner_id = 'learner-1a'",
                "UPDATE family.learners SET household_id = 'house-2' WHERE learner_id = 'learner-1a'",
                "UPDATE family.learners SET nickname = 'x'"):
        await must_refuse("learner-1a", sql, learner="learner-1a")
    await must_refuse("learner-9z", MINOR_PROFILE.format(learner="learner-9z", house="house-1"), learner="learner-9z")
    await must_refuse("learner-9z", ADULT_PROFILE.format(learner="learner-9z", house="house-1"), learner="learner-9z")  # an adult's, in a household
    await must_refuse("learner-9z", MINOR_PROFILE.format(learner="learner-9z", house="learner-9z"), learner="learner-9z")  # a minor's, alone
    await must_refuse("learner-1a", HOUSEHOLD_ROW.format(house="house-9", members="{guardian-1a}"), learner="learner-1a")
    await must_refuse("learner-1a", GUARDIAN_ROW.format(guardian="guardian-9", house="house-1"), learner="learner-1a")
    await must_refuse("learner-1a", "UPDATE family.households SET guardian_ids = guardian_ids WHERE household_id = 'house-1'", learner="learner-1a")
    await must_refuse("learner-1a", "DELETE FROM family.households", learner="learner-1a")
    # ... and the learner can change what is its own (a scope that is refused everything proves nothing).
    own = "learner-1a"
    for sql, wanted in (
        ("UPDATE family.learner_gate SET epoch = epoch + 1 WHERE learner_id = $1", "UPDATE 1"),
        ("UPDATE family.gate_ledger SET limit_s = limit_s + 1 WHERE learner_id = $1", "UPDATE 1"),
        ("INSERT INTO family.gate_log (learner_id, seq, event_type, occurred_at, data) VALUES ($1, 5, 'X', now(), '{}')", "INSERT 0 1"),
        (_insert("consent_records"), "INSERT 0 1"),
        ("UPDATE family.entitlements SET kind = 'paid' WHERE learner_id = $1", "UPDATE 1"),
        ("UPDATE family.reconsent_requests SET missing = '{a,b}' WHERE learner_id = $1", "UPDATE 1"),
        ("DELETE FROM family.reconsent_requests WHERE learner_id = $1", "DELETE 1"),
        ("UPDATE family.purge_jobs SET completed_at = now() WHERE learner_id = $1", "UPDATE 1"),
        ("INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ($1, 'x', now())", "INSERT 0 1"),
        ("DELETE FROM family.learners WHERE learner_id = $1", "DELETE 1"),  # the purge, in the learner's scope
    ):
        await must_allow(own, sql, wanted, own, learner=own)

    # An adult's scope: its own account (the household that is the adult itself, and the profile in it) and no other. No guardian is
    # put into it and no minor is made in it; the adult's own gate and records are the learner's rows like a minor's, above.
    adult = "adult-1"
    for sql in (
        "UPDATE family.households SET guardian_ids = guardian_ids WHERE household_id IN ('adult-2', 'house-1', 'house-2')",
        "UPDATE family.households SET guardian_ids = '{guardian-1a}' WHERE household_id = 'adult-1'",  # a guardian in the adult's account
        "UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'adult-1') WHERE household_id = 'house-1'",
        HOUSEHOLD_ROW.format(house="adult-1x", members="{}"),  # a household that is not the adult's
        HOUSEHOLD_ROW.format(house="adult-1x", members="{guardian-1a}"),
        HOUSEHOLD_ROW.format(house="adult-1", members="{guardian-1a}"),
        "DELETE FROM family.households WHERE household_id <> 'adult-1'",
        "UPDATE family.learners SET nickname = 'x' WHERE learner_id <> 'adult-1'",
        "DELETE FROM family.learners WHERE learner_id <> 'adult-1'",
        MINOR_PROFILE.format(learner="learner-9m", house="adult-1"),  # a minor in the adult's account
        MINOR_PROFILE.format(learner="adult-1x", house="adult-1"),
        ADULT_PROFILE.format(learner="adult-1x", house="adult-1"),  # another adult's profile
        ADULT_PROFILE.format(learner="adult-1x", house="house-1"),
        GUARDIAN_ROW.format(guardian="guardian-9", house="adult-1"),  # a guardian of the adult
        "UPDATE family.guardians SET channel = 'email'",
        "DELETE FROM family.guardians",
    ):
        await must_refuse(f"{adult} (an adult)", sql, learner=adult)
    for sql, wanted in (
        ("UPDATE family.households SET guardian_ids = guardian_ids WHERE household_id = 'adult-1'", "UPDATE 1"),
        ("UPDATE family.learners SET nickname = 'renamed', time_zone = 'Asia/Tokyo' WHERE learner_id = 'adult-1'", "UPDATE 1"),
        ("UPDATE family.learners SET channel = 'sms', contact = '+10000000001' WHERE learner_id = 'adult-1'", "UPDATE 1"),
        ("DELETE FROM family.learners WHERE learner_id = 'adult-1'", "DELETE 1"),  # the purge, in the learner's scope
        ("DELETE FROM family.households WHERE household_id = 'adult-1'", "DELETE 1"),  # ... and the account that is theirs
    ):
        await must_allow(f"{adult} (an adult)", sql, wanted, learner=adult)
    # An adult who opens an account has no household yet: the household, the profile and the gate, in one transaction of their scope.
    try:
        async with acting(app, APP, learner="adult-9") as c:
            await c.execute(HOUSEHOLD_ROW.format(house="adult-9", members="{}"))
            await c.execute(ADULT_PROFILE.format(learner="adult-9", house="adult-9"))
            await c.execute(GATE_ROW.format(learner="adult-9", band="adult", basis="self"))
            seen = [await c.fetchval(f"SELECT count(*) FROM family.{table}") for table in ("households", "learners", "learner_gate")]
            if seen != [1, 1, 1]:
                problems.append(f"a new adult sees {seen} households, profiles and gates, wanted only their own")
            raise _Undo
    except _Undo:
        pass
    except pg.InsufficientPrivilegeError as refused_signup:
        problems.append(f"an adult could not open an account: {refused_signup}")

    # A guardian's scope: the household's guardians and learners, and no other household's; nobody joins a household by saying so; and
    # no adult's account is a household of theirs.
    guardian = "guardian-1a"
    for sql in (
        MINOR_PROFILE.format(learner="learner-2c", house="house-2"),
        GUARDIAN_ROW.format(guardian="guardian-2c", house="house-2"),
        HOUSEHOLD_ROW.format(house="house-9", members="{guardian-2a}"),
        "UPDATE family.learners SET nickname = 'x' WHERE household_id = 'house-2'",
        "UPDATE family.guardians SET channel = 'email' WHERE household_id = 'house-2'",
        "DELETE FROM family.learners WHERE household_id = 'house-2'",
        "DELETE FROM family.guardians WHERE household_id = 'house-2'",
        "UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'guardian-1a') WHERE household_id = 'house-2'",
        "UPDATE family.learners SET household_id = 'house-1' WHERE learner_id = 'learner-2a'",  # taking a stranger's learner in
        "UPDATE family.learners SET household_id = 'house-2' WHERE learner_id = 'learner-1a'",  # giving a learner to a stranger
        "UPDATE family.households SET guardian_ids = '{}' WHERE household_id = 'house-1'",  # leaving the household one is in
        "DELETE FROM family.households WHERE household_id = 'house-1'",  # a guardian never deletes a household
        "INSERT INTO family.learner_gate (learner_id, band, limit_setting_s) VALUES ('learner-1a', 'minor', 1200)",  # not a learner's scope
        "UPDATE family.learner_gate SET epoch = 99 WHERE learner_id = 'learner-1a'",
        "DELETE FROM family.gate_ledger WHERE learner_id = 'learner-1a'",
        "UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'guardian-1a') WHERE household_id = 'adult-1'",  # an adult's
        "UPDATE family.learners SET nickname = 'x' WHERE household_id = 'adult-1'",
        "DELETE FROM family.learners WHERE household_id = 'adult-1'",
        "DELETE FROM family.households WHERE household_id = 'adult-1'",
        GUARDIAN_ROW.format(guardian="guardian-9", house="adult-1"),
    ):
        await must_refuse(f"{guardian} (house-1)", sql, guardian=guardian)
    for sql, wanted in (
        (MINOR_PROFILE.format(learner="learner-1c", house="house-1"), "INSERT 0 1"),
        (GUARDIAN_ROW.format(guardian="guardian-1c", house="house-1"), "INSERT 0 1"),
        ("UPDATE family.households SET guardian_ids = array_append(guardian_ids, 'guardian-1c') WHERE household_id = 'house-1'", "UPDATE 1"),
        ("UPDATE family.learners SET nickname = 'renamed' WHERE learner_id = 'learner-1b'", "UPDATE 1"),
        ("UPDATE family.guardians SET channel = 'email' WHERE guardian_id = 'guardian-1b'", "UPDATE 1"),
        (HOUSEHOLD_ROW.format(house="house-3", members="{guardian-1a}"), "INSERT 0 1"),
    ):
        await must_allow(guardian, sql, wanted, guardian=guardian)
    # A guardian who signs up has no household yet: the household, then the guardian, in one transaction of the guardian's scope.
    try:
        async with acting(app, APP, guardian="guardian-3a") as c:
            await c.execute(HOUSEHOLD_ROW.format(house="house-3", members="{guardian-3a}"))
            await c.execute(GUARDIAN_ROW.format(guardian="guardian-3a", house="house-3"))
            seen = await c.fetchval("SELECT count(*) FROM family.guardians")
            if seen != 1:
                problems.append(f"a new guardian sees {seen} guardians, wanted only themself")
            raise _Undo
    except _Undo:
        pass
    except pg.InsufficientPrivilegeError as refused_signup:
        problems.append(f"a guardian could not sign up: {refused_signup}")

    # No scope at all: nothing can be written.
    for table in LEARNER_KEYED:
        await must_refuse("a transaction with no scope", _insert(table), "learner-1a" if table in ("gate_ledger", "gate_log", "consent_records", "purge_done") else "learner-9z")
    await must_refuse("a transaction with no scope", HOUSEHOLD_ROW.format(house="house-9", members="{}"))
    await must_refuse("a transaction with no scope", HOUSEHOLD_ROW.format(house="adult-9", members="{}"))
    await must_refuse("a transaction with no scope", ADULT_PROFILE.format(learner="adult-9", house="adult-9"))
    await must_refuse("a transaction with no scope", "UPDATE family.learner_gate SET epoch = 99")
    await must_refuse("a transaction with no scope", "DELETE FROM family.learners")
    await must_refuse("a transaction with no scope", "DELETE FROM family.households")
    return problems


class _Undo(Exception):
    pass


async def lock_problems(f: Fixture) -> list[str]:
    """The gate's co-transactions under a scope: `FOR SHARE` and `FOR UPDATE` lock the learner's own row and take no lock on a
    neighbour's (the policy applies to a row lock as it does to a read, and a lock needs the UPDATE privilege)."""
    problems: list[str] = []
    async with acting(f.app, APP, learner="learner-1a") as c:
        for victim in ("learner-1b", "learner-2a"):
            for mode in ("SHARE", "UPDATE", "UPDATE NOWAIT", "NO KEY UPDATE", "KEY SHARE"):
                rows = await c.fetch(f"SELECT learner_id FROM family.learner_gate WHERE learner_id = '{victim}' FOR {mode}")
                if rows:
                    problems.append(f"learner-1a locked {victim}'s gate FOR {mode}")
        for victim in ("learner-1b", "learner-2a"):  # nothing is held on them: another transaction takes the row at once
            try:
                async with f.owner.transaction():
                    await f.owner.fetchval(f"SELECT learner_id FROM family.learner_gate WHERE learner_id = '{victim}' FOR UPDATE NOWAIT")
            except pg.LockNotAvailableError:
                problems.append(f"{victim}'s gate is held by the scope of another learner")
        own = await c.fetch("SELECT learner_id FROM family.learner_gate WHERE learner_id = 'learner-1a' FOR SHARE")
        if [r[0] for r in own] != ["learner-1a"]:
            problems.append("a learner's own gate cannot be read FOR SHARE under its scope")
        try:
            async with f.owner.transaction():
                await f.owner.fetchval("SELECT learner_id FROM family.learner_gate WHERE learner_id = 'learner-1a' FOR UPDATE NOWAIT")
            problems.append("a share lock on the learner's own gate does not hold off a writer")
        except pg.LockNotAvailableError:
            pass
    async with acting(f.app, APP, learner="learner-1a") as c:
        mine = await c.fetch("SELECT learner_id FROM family.learner_gate WHERE learner_id = 'learner-1a' FOR UPDATE NOWAIT")
        if [r[0] for r in mine] != ["learner-1a"]:
            problems.append("a learner's own gate cannot be taken FOR UPDATE under its scope")
    async with acting(f.app, APP, guardian="guardian-1a") as c:  # a guardian's scope holds no gate at all
        if await c.fetch("SELECT learner_id FROM family.learner_gate FOR SHARE"):
            problems.append("a guardian's scope read a gate FOR SHARE")
    async with acting(f.app, APP) as c:
        if await c.fetch("SELECT learner_id FROM family.learner_gate FOR UPDATE"):
            problems.append("a transaction with no scope locked a gate")
    return problems


# What each role may do with each family table: the contract of the migration, written out so that a grant that grows fails a test.
# TRUNCATE ignores row-level security and the append-only triggers are row triggers, so it is a privilege like any other here.
DML = ("SELECT", "INSERT", "UPDATE", "DELETE")
PRIVILEGES = (*DML, "TRUNCATE", "REFERENCES", "TRIGGER")
GRANTED = {
    APP: {"households": {"SELECT", "INSERT", "DELETE"}, "guardians": set(DML), "learners": set(DML),
          "learner_gate": {"SELECT", "INSERT", "UPDATE"}, "gate_ledger": set(DML), "gate_log": {"SELECT", "INSERT"},
          "consent_records": {"SELECT", "INSERT"}, "entitlements": {"SELECT", "INSERT", "UPDATE"},
          "reconsent_requests": set(DML), "purge_jobs": {"SELECT", "INSERT", "UPDATE"},
          "purge_done": {"SELECT", "INSERT", "UPDATE"}, "outbox": {"SELECT", "INSERT"}},
    NOTIFIER: {"households": {"SELECT"}, "guardians": {"SELECT"}, "learners": {"SELECT"}},  # and two columns of the gate, below
    PURGE: {"purge_jobs": {"SELECT"}, "purge_done": {"SELECT"}},
    REVIEWER: {},
}
# The column-level grants, the only ones of the schema: (table, column) -> {(role, privilege)}. A household's member list is the one
# column of it that changes; an outbox row is written once and only `done_at` changes; the notifier reads a gate's learner and its consent
# status and no other column of it (not the lease, the blocks, the verification reference or the limit).
COLUMN_GRANTS = {("households", "guardian_ids"): {(APP, "UPDATE")}, ("outbox", "done_at"): {(APP, "UPDATE")},
                 ("learner_gate", "learner_id"): {(NOTIFIER, "SELECT")}, ("learner_gate", "consent"): {(NOTIFIER, "SELECT")}}
SEQUENCE_GRANTS = {APP: {"USAGE"}}  # on `family.outbox_row_id_seq`; nobody else has any
HELD = """SELECT c.relname AS name, p AS privilege FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           CROSS JOIN unnest($2::text[]) AS p WHERE n.nspname = 'family' AND c.relkind = 'r' AND has_table_privilege($1, c.oid, p)"""
COLUMN_ACLS = """SELECT c.relname AS tbl, a.attname AS col, CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END AS grantee,
                        x.privilege_type AS priv
                   FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                        CROSS JOIN LATERAL aclexplode(a.attacl) x
                  WHERE n.nspname = 'family' AND a.attacl IS NOT NULL"""


async def privilege_problems(f: Fixture) -> list[str]:
    """The grants on the family schema by role (every table, every privilege, the schema, the sequence and the columns), and what a
    login of no role can do (nothing: whatever PUBLIC holds, it holds too)."""
    problems: list[str] = []
    nobody = await login_role(f.owner)
    for role, allowed in {**GRANTED, nobody: {}}.items():
        got = {(r["name"], r["privilege"]) for r in await f.owner.fetch(HELD, role, list(PRIVILEGES))}
        wanted = {(table, privilege) for table, privileges in allowed.items() for privilege in privileges}
        problems += [f"{role} has {privilege} on {table}" for table, privilege in sorted(got - wanted)]
        problems += [f"{role} lacks {privilege} on {table}" for table, privilege in sorted(wanted - got)]
        for privilege, wanted_schema in (("USAGE", role not in (nobody, REVIEWER)), ("CREATE", False)):
            has = await f.owner.fetchval("SELECT has_schema_privilege($1, 'family', $2)", role, privilege)
            if has != wanted_schema:
                problems.append(f"{role} {'has' if has else 'lacks'} {privilege} on the schema")
        for privilege in ("USAGE", "SELECT", "UPDATE"):
            has = await f.owner.fetchval("SELECT has_sequence_privilege($1, 'family.outbox_row_id_seq', $2)", role, privilege)
            if has != (privilege in SEQUENCE_GRANTS.get(role, set())):
                problems.append(f"{role} {'has' if has else 'lacks'} {privilege} on the outbox's sequence")
    held_columns = {(r["tbl"], r["col"], r["grantee"], r["priv"]) for r in await f.owner.fetch(COLUMN_ACLS)}
    wanted_columns = {(table, column, role, privilege) for (table, column), grants in COLUMN_GRANTS.items() for role, privilege in grants}
    problems += [f"{role} has {privilege} on {table}.{column}" for table, column, role, privilege in sorted(held_columns - wanted_columns)]
    problems += [f"{role} lacks {privilege} on {table}.{column}" for table, column, role, privilege in sorted(wanted_columns - held_columns)]
    return problems


async def cross_learner_problems(f: Fixture) -> list[str]:
    """The roles that work across learners: what they read, and that they write nothing."""
    problems: list[str] = []
    everyone = set(LEARNERS)
    for role, tables in ((NOTIFIER, {"households": set(HOUSEHOLDS), "guardians": set(GUARDIAN_OF), "learners": everyone,
                                     "learner_gate": everyone}),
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
    for column in [r["column_name"] for r in await f.owner.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'family' AND table_name = 'learner_gate'")]:
        status = await attempt(f.app, f"SELECT {column} FROM family.learner_gate", role=NOTIFIER)  # the learner and its consent, nothing else of it
        if (status != "DENIED") != (column in ("learner_id", "consent")):
            problems.append(f"{NOTIFIER} {'could read' if status != 'DENIED' else 'could not read'} the gate's {column}")
    if await attempt(f.app, "SELECT * FROM family.learner_gate", role=NOTIFIER) != "DENIED":
        problems.append(f"{NOTIFIER} could read a whole gate row")
    for role in (NOTIFIER, PURGE, REVIEWER):  # nothing is written across learners, by anyone but the application's scope
        for table in PROTECTED:
            for sql in (f"UPDATE family.{table} SET {KEY.get(table, 'learner_id')} = {KEY.get(table, 'learner_id')}",
                        f"DELETE FROM family.{table}"):
                status = await attempt(f.app, sql, role=role)
                if status != "DENIED":
                    problems.append(f"{role} could run {sql}: {status}")
        for sql in ("INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ('learner-1a', 'y', now())",
                    "INSERT INTO family.entitlements (learner_id, kind, since) VALUES ('learner-9z', 'pilot', now())"):
            status = await attempt(f.app, sql, role=role, learner="learner-1a")
            if status != "DENIED":
                problems.append(f"{role} could insert under a scope: {sql.split(' VALUES')[0]}: {status}")
    return problems


async def lint_problems(f: Fixture) -> list[str]:
    """The platform's lint over the catalog, with no exemption: every table of the schema that holds a learner's or a guardian's rows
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


# What the owner is held to the policies under: a minor's scope with its guardian's (the rows of a household), and an adult's (the
# account that is the adult's own, which a policy for the adult reaches and the guardian's never does), each with what it might insert.
OWNER_SCOPES = (
    ({"app.learner_id": "learner-1a", "app.guardian_id": "guardian-1a"}, "learner-1a",
     (HOUSEHOLD_ROW.format(house="house-9", members="{guardian-1a}"), GUARDIAN_ROW.format(guardian="guardian-9", house="house-1"),
      MINOR_PROFILE.format(learner="learner-1c", house="house-1"))),
    ({"app.learner_id": "adult-1"}, "adult-1",
     (HOUSEHOLD_ROW.format(house="adult-1", members="{}"), ADULT_PROFILE.format(learner="adult-1", house="adult-1"))),
)
# A constant on the right-hand side reads no column, so the statement needs no SELECT policy and only the policy for UPDATE is asked.
OWNER_REWRITES = ("UPDATE family.households SET guardian_ids = ARRAY['guardian-1a']", "UPDATE family.households SET guardian_ids = ARRAY[]::text[]",
                  "UPDATE family.learners SET nickname = 'x'", "UPDATE family.guardians SET channel = 'email'")


async def owner_problems(f: Fixture) -> list[str]:
    """`FORCE`: the owner of the tables is held to the policies too. The tables go to a login that is not a superuser, and no policy
    names it, so it sees no row and writes none; without `FORCE` it would see them all, and a policy without a `TO` clause (which is
    one for PUBLIC) would give it the rows of a scope: a minor's with its guardian's, and an adult's."""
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

        async def owner_attempt(sql: str, scope: dict[str, str]) -> str:  # in the scope, rolled back whatever it did
            try:
                async with connection.transaction():
                    for name, value in scope.items():
                        await connection.execute("SELECT set_config($1, $2, true)", name, value)
                    raise _Undo(await connection.execute(sql))
            except _Undo as undone:
                return str(undone)
            except pg.InsufficientPrivilegeError:
                return "DENIED"
            except pg.PostgresError as problem:
                return f"ERROR {type(problem).__name__}"

        for scope, learner, inserts in OWNER_SCOPES:
            async with connection.transaction():
                for name, value in scope.items():
                    await connection.execute("SELECT set_config($1, $2, true)", name, value)
                for table in PROTECTED:
                    if await connection.fetchval(f"SELECT count(*) FROM family.{table}"):
                        problems.append(f"the owner reads {table} under the scope of {learner}")
            for table in PROTECTED:  # a policy for PUBLIC, or for a command that the SELECT probe does not use, would give the owner these
                key = KEY.get(table, "learner_id")
                for sql in (f"UPDATE family.{table} SET {key} = {key}", f"DELETE FROM family.{table}"):
                    status = await owner_attempt(sql, scope)
                    if status not in ("UPDATE 0", "DELETE 0"):
                        problems.append(f"the owner could run {sql} under the scope of {learner}: {status}")
            for sql in OWNER_REWRITES:
                status = await owner_attempt(sql, scope)
                if status != "UPDATE 0":
                    problems.append(f"the owner could run {sql} under the scope of {learner}: {status}")
            for table in LEARNER_KEYED:
                status = await owner_attempt(_insert(table).replace("$1", f"'{learner}'"), scope)
                if status != "DENIED":
                    problems.append(f"the owner could insert into {table} under the scope of {learner}: {status}")
            for sql in inserts:
                status = await owner_attempt(sql, scope)
                if status != "DENIED":
                    problems.append(f"the owner could run {sql.split(' VALUES')[0]} under the scope of {learner}: {status}")
    finally:
        await connection.close()
    return problems


async def guarded(probe: Callable[[Fixture], Awaitable[list[str]]], f: Fixture) -> list[str]:
    """A probe on a schema it cannot run on (a table it needs is closed to the login, say) says so and does not stop the others: a
    probe that raises is a problem found, not a test that errors."""
    try:
        return await probe(f)
    except pg.PostgresError as stopped:
        return [f"{probe.__name__} stopped on {type(stopped).__name__}"]


async def all_problems(f: Fixture) -> dict[str, list[str]]:
    return {
        "lint": await guarded(lint_problems, f),
        "visibility": await guarded(visibility_problems, f),
        "fresh-session": await guarded(fresh_session_problems, f),
        "reset-scope": await guarded(reset_scope_problems, f),
        "membership": await guarded(membership_problems, f),
        "writes": await guarded(write_problems, f),
        "locks": await guarded(lock_problems, f),
        "privileges": await guarded(privilege_problems, f),
        "cross-learner": await guarded(cross_learner_problems, f),
        "owner": await guarded(owner_problems, f),  # last: it hands the tables to another role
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
                await f.app.fetchval("SELECT count(*) FROM family.learner_gate")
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
    from socratic_ai_tutor.platform.domain.rls import KNOWN_GAPS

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
    from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore
    from socratic_ai_tutor.platform.application.migrator import migrate
    from tests.fixtures.family.pg import family_files

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            report = await migrate(family_files(), PgMigrationStore(connection), exemptions={})
            applied = [(a.context, a.version) for a in report.applied]
            # the platform's own migrations (however many it has by now) come first, in order, then the family's one
            assert applied[-1] == ("family", 1) and applied[0] == ("platform", 1)
            assert [version for context, version in applied[:-1]] == sorted(version for context, version in applied[:-1])
            assert {context for context, _ in applied[:-1]} == {"platform"}
            assert report.notices == ()  # nothing is exempt, so nothing is stale
        finally:
            await connection.close()

    run(scenario())


# --- mutants of the schema: each must be caught ----------------------------------------------------------------------------------

FORCE_GATE = "ALTER TABLE family.learner_gate FORCE ROW LEVEL SECURITY;\n"
ENABLE_JOBS = "ALTER TABLE family.purge_jobs ENABLE ROW LEVEL SECURITY;\n"
LOG_POLICY = """DROP POLICY IF EXISTS by_learner ON family.gate_log;
CREATE POLICY by_learner ON family.gate_log TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
"""
GATE_POLICY = """CREATE POLICY by_learner ON family.learner_gate TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
"""
GUARDIAN_POLICY = """CREATE POLICY by_household ON family.guardians TO socratic_ai_tutor_app
    USING (household_id IN (SELECT h.household_id FROM family.households h
                             WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))
    WITH CHECK (household_id IN (SELECT h.household_id FROM family.households h
                                  WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)));
"""
HOUSEHOLD_READ_POLICY = """CREATE POLICY by_guardian ON family.households FOR SELECT TO socratic_ai_tutor_app
    USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids));
"""
HOUSEHOLD_UPDATE_POLICY = """CREATE POLICY by_guardian_update ON family.households FOR UPDATE TO socratic_ai_tutor_app
    USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))
    WITH CHECK (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids));
"""
ADULT_HOUSEHOLD_POLICY = """CREATE POLICY by_adult ON family.households TO socratic_ai_tutor_app
    USING (household_id = current_setting('app.learner_id', true) AND cardinality(guardian_ids) = 0)
    WITH CHECK (household_id = current_setting('app.learner_id', true) AND cardinality(guardian_ids) = 0);
"""
ADULT_PROFILE_POLICY = """CREATE POLICY by_adult ON family.learners TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true) AND age_band = 'adult' AND household_id = learner_id)
    WITH CHECK (learner_id = current_setting('app.learner_id', true) AND age_band = 'adult' AND household_id = learner_id);
"""
ENTITLEMENT_POLICY = """CREATE POLICY by_learner ON family.entitlements TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
"""
NOTIFIER_GRANT = "GRANT SELECT ON family.households, family.guardians, family.learners TO socratic_ai_tutor_notifier;\n"
NOTIFIER_GATE_GRANT = "GRANT SELECT (learner_id, consent) ON family.learner_gate TO socratic_ai_tutor_notifier;\n"
PURGE_GRANT = "GRANT SELECT ON family.purge_jobs, family.purge_done TO socratic_ai_tutor_purge;\n"
LOG_GRANT = "GRANT SELECT, INSERT ON family.gate_log TO socratic_ai_tutor_app;\n"
CONSENT_GRANT = "GRANT SELECT, INSERT ON family.consent_records TO socratic_ai_tutor_app;\n"
SEQUENCE_GRANT = "GRANT USAGE ON SEQUENCE family.outbox_row_id_seq TO socratic_ai_tutor_app;\n"
LEARNER_PROFILE_POLICY = """CREATE POLICY by_learner ON family.learners FOR SELECT TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true));
"""

MUTANTS = {
    "the gate is not forced": (FORCE_GATE, ""),
    "row-level security is not enabled on the purge jobs": (ENABLE_JOBS, ""),
    "the incident log of the gate has no policy": (LOG_POLICY, ""),
    "the gate policy is open to every learner": (GATE_POLICY, GATE_POLICY.replace(
        "USING (learner_id = current_setting('app.learner_id', true))\n    WITH CHECK (learner_id = current_setting('app.learner_id', true))",
        "USING (true)\n    WITH CHECK (true)")),
    "the gate policy reads the learner from the row, not the scope": (GATE_POLICY, GATE_POLICY.replace(
        "USING (learner_id = current_setting('app.learner_id', true))\n    WITH CHECK (learner_id = current_setting('app.learner_id', true))",
        "USING (learner_id = learner_id)\n    WITH CHECK (learner_id = learner_id)")),
    "every guardian sees every household's guardians": (GUARDIAN_POLICY, GUARDIAN_POLICY.replace(
        "USING (household_id IN (SELECT h.household_id FROM family.households h\n                             WHERE "
        "NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))", "USING (true)")),
    "a guardian can put themself into any household": (HOUSEHOLD_UPDATE_POLICY, HOUSEHOLD_UPDATE_POLICY.replace(
        "USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))", "USING (true)")),
    "every learner sees and changes every adult's account": (ADULT_HOUSEHOLD_POLICY, ADULT_HOUSEHOLD_POLICY.replace(
        "household_id = current_setting('app.learner_id', true) AND cardinality(guardian_ids) = 0", "cardinality(guardian_ids) = 0")),
    "a guardian can be put into an adult's account": (ADULT_HOUSEHOLD_POLICY, ADULT_HOUSEHOLD_POLICY.replace(
        " AND cardinality(guardian_ids) = 0", "")),
    "a learner may write a minor's profile as an adult's": (ADULT_PROFILE_POLICY, ADULT_PROFILE_POLICY.replace(" AND age_band = 'adult'", "")),
    "an adult may write another adult's profile": (ADULT_PROFILE_POLICY, ADULT_PROFILE_POLICY.replace(
        "learner_id = current_setting('app.learner_id', true) AND age_band", "age_band")),
    "a learner's scope may not change its own entitlement": (ENTITLEMENT_POLICY, """CREATE POLICY by_learner ON family.entitlements FOR SELECT TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true));
"""),
    "a learner cannot read its own profile": (LEARNER_PROFILE_POLICY, ""),
    "the notifier may write what it reads": (NOTIFIER_GRANT, NOTIFIER_GRANT.replace("GRANT SELECT ON", "GRANT SELECT, INSERT, UPDATE, DELETE ON")),
    "the notifier reads a whole gate, not the learner and its consent status": (
        NOTIFIER_GATE_GRANT, "GRANT SELECT ON family.learner_gate TO socratic_ai_tutor_notifier;\n"),
    "the notifier reads the safety blocks of a gate as well": (
        NOTIFIER_GATE_GRANT, "GRANT SELECT (learner_id, consent, blocks) ON family.learner_gate TO socratic_ai_tutor_notifier;\n"),
    "the notifier may change the consent of a gate": (
        NOTIFIER_GATE_GRANT, NOTIFIER_GATE_GRANT + "GRANT UPDATE (consent) ON family.learner_gate TO socratic_ai_tutor_notifier;\n"),
    "the notifier cannot reach a gate's consent status": (NOTIFIER_GATE_GRANT, ""),
    "the purge may read the gates": (PURGE_GRANT, PURGE_GRANT + "CREATE POLICY purge_reads ON family.learner_gate FOR SELECT TO socratic_ai_tutor_purge "
                                     "USING (true);\nGRANT SELECT ON family.learner_gate TO socratic_ai_tutor_purge;\n"),
    "the gate log may be changed by the application": (LOG_GRANT, "GRANT SELECT, INSERT, UPDATE, DELETE ON family.gate_log TO socratic_ai_tutor_app;\n"),
    # TRUNCATE is not subject to row-level security and the append-only triggers are row triggers: a grant of it would wipe the log
    "the gate log may be truncated by the application": (LOG_GRANT, "GRANT SELECT, INSERT, TRUNCATE ON family.gate_log TO socratic_ai_tutor_app;\n"),
    "the application may take a trigger on the consent records": (CONSENT_GRANT, "GRANT SELECT, INSERT, TRIGGER ON family.consent_records TO socratic_ai_tutor_app;\n"),
    "the outbox's sequence is not the application's": (SEQUENCE_GRANT, ""),
    "a scope that was never set makes the gate policy fail instead of showing nothing": (GATE_POLICY, GATE_POLICY.replace(
        "current_setting('app.learner_id', true)", "current_setting('app.learner_id')")),
    # The same guard in the policies of `guardians` and `learners` is redundant for the application's role: their sub-select reads
    # `households` under that table's own policy, which has it. Those two mutants are equivalent, so there are none for them.
    "a household's member list is read without the guard against a setting that was reset": (HOUSEHOLD_READ_POLICY, HOUSEHOLD_READ_POLICY.replace(
        "NULLIF(current_setting('app.guardian_id', true), '')", "current_setting('app.guardian_id', true)")),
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


# --- a database whose defaults are open ------------------------------------------------------------------------------------------

HOSTILE_DEFAULTS = "CREATE SCHEMA IF NOT EXISTS family; ALTER DEFAULT PRIVILEGES IN SCHEMA family GRANT ALL ON TABLES TO PUBLIC;"
REVOKE_PUBLIC = "REVOKE ALL ON ALL TABLES IN SCHEMA family FROM PUBLIC;\n"


async def probed(database, sql: str, *, before: str) -> dict[str, list[str]]:
    owner = await migrated_with(database, {1: sql}, before=before)
    f = await fixture_of(database, owner)
    try:
        return await all_problems(f)
    finally:
        await f.close()


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_tables_are_closed_to_public_even_where_the_databases_default_privileges_open_every_new_table(pg_database) -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.count(REVOKE_PUBLIC) == 1

    async def scenario() -> None:
        found = await probed(pg_database, sql, before=HOSTILE_DEFAULTS)
        assert found == {name: [] for name in found}, found

    run(scenario())


@pytest.mark.invariant("PLT-P2", "integration")
def test_without_its_revoke_the_migration_leaves_the_tables_to_public_where_the_defaults_are_open_and_the_probes_see_it(pg_database) -> None:
    sql = MIGRATION.read_text(encoding="utf-8")

    async def scenario() -> None:
        found = await probed(pg_database, sql.replace(REVOKE_PUBLIC, ""), before=HOSTILE_DEFAULTS)
        assert found["privileges"], found

    run(scenario())
