"""The family schema against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed).

The migration applies twice, its constraints refuse what the model never reaches, the logs are append-only, and the row
locks behave as invariants.md assumption A2 says: a `FOR SHARE` lock blocks a `FOR UPDATE` until its transaction ends, and a
`FOR SHARE` taken after a committed update reads the updated row. The PostgreSQL adapter (T040) is not built; these are the
facts it will stand on.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

asyncpg = pytest.importorskip("asyncpg")
from asyncpg import exceptions as pg  # noqa: E402

from tests.fixtures.family.pg import migrated as platform_migrated  # noqa: E402

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "family" / "adapters" / "migrations" / "0001_family.sql"
TABLES = {"households", "guardians", "children", "child_gate", "gate_ledger", "gate_log", "consent_records", "outbox",
          "purge_jobs", "purge_done", "entitlements", "reconsent_requests"}
GATE = "INSERT INTO family.child_gate (child_id) VALUES ('child-synthetic-1')"
GRANTED = ("INSERT INTO family.child_gate (child_id, consent, scopes, vpc_ref, epoch) "
           "VALUES ('child-synthetic-1', 'granted', '{core}', 'vpc-synthetic-1', 1)")


async def migrated(database):
    """A superuser's connection to a database that the platform's migrator migrated (roles first, then the migration)."""
    return await platform_migrated(database)


def test_the_migration_applies_twice_and_creates_the_tables_of_the_schema(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute(MIGRATION.read_text(encoding="utf-8"))  # additive and idempotent
        names = {r["table_name"] for r in await connection.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'family'")}
        assert names == TABLES
        await connection.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO family.child_gate (child_id, consent) VALUES ('c', 'maybe')",
        "INSERT INTO family.child_gate (child_id, scopes) VALUES ('c', '{camera}')",
        "INSERT INTO family.child_gate (child_id, consent, scopes, vpc_ref) VALUES ('c', 'granted', '{audio}', 'v')",
        "INSERT INTO family.child_gate (child_id, consent, scopes) VALUES ('c', 'granted', '{core}')",
        "INSERT INTO family.child_gate (child_id, epoch) VALUES ('c', -1)",
        "INSERT INTO family.child_gate (child_id, lease_session) VALUES ('c', 'session-synthetic-1')",
        "INSERT INTO family.child_gate (child_id, lease_session, lease_day, lease_reserved_s) "
        "VALUES ('c', 's', '2027-01-18', 600)",
        "INSERT INTO family.child_gate (child_id) VALUES ('has space')",
    ],
)
def test_a_gate_the_model_never_reaches_cannot_be_written(pg_database, statement: str) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        with pytest.raises((pg.CheckViolationError, pg.StringDataRightTruncationError)):
            await connection.execute(statement)
        await connection.close()

    asyncio.run(scenario())


def test_a_gate_with_consent_core_and_one_lease_is_accepted_and_the_ledger_keeps_used_within_the_limit(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute(GRANTED)
        await connection.execute("UPDATE family.child_gate SET lease_session = 's', lease_day = '2027-01-18', "
                                 "lease_reserved_s = 600, lease_epoch = 1 WHERE child_id = 'child-synthetic-1'")
        await connection.execute("INSERT INTO family.gate_ledger VALUES ('child-synthetic-1', '2027-01-18', 1200, 600)")
        with pytest.raises(pg.CheckViolationError):
            await connection.execute("INSERT INTO family.gate_ledger VALUES ('child-synthetic-1', '2027-01-19', 1200, 1201)")
        with pytest.raises(pg.UniqueViolationError):
            await connection.execute("INSERT INTO family.gate_ledger VALUES ('child-synthetic-1', '2027-01-18', 1200, 0)")
        await connection.close()

    asyncio.run(scenario())


def test_a_child_profile_holds_a_nickname_an_age_band_and_interests_and_a_child_without_a_household_is_refused(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute("INSERT INTO family.households VALUES ('household-synthetic-1')")
        profile = ("INSERT INTO family.children (child_id, household_id, nickname, age_band, interests) "
                   "VALUES ('child-synthetic-1', 'household-synthetic-1', 'kiki', {band}, '{{animals}}')")
        await connection.execute(profile.format(band=5))
        with pytest.raises(pg.CheckViolationError):
            await connection.execute(profile.replace("child-synthetic-1", "child-synthetic-2").format(band=7))
        with pytest.raises(pg.ForeignKeyViolationError):
            await connection.execute("INSERT INTO family.children (child_id, household_id, nickname, age_band) "
                                     "VALUES ('child-synthetic-3', 'nobody', 'kiki', 5)")
        assert {c for c in [r["column_name"] for r in await connection.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='family' AND table_name='children'")]} == {
            "child_id", "household_id", "position", "nickname", "age_band", "interests"}
        await connection.close()

    asyncio.run(scenario())


def test_the_gate_log_and_the_consent_records_are_append_only(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute(GATE)
        await connection.execute("INSERT INTO family.gate_log VALUES ('child-synthetic-1', 0, 'ConsentGranted', 1, now(), '{}')")
        await connection.execute("INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure) "
                                 "VALUES ('child-synthetic-1', 1, 'granted', 'guardian-synthetic-1', now(), '{core}', '{}')")
        for statement in ("UPDATE family.gate_log SET data = '{\"x\": 1}'", "DELETE FROM family.gate_log",
                          "UPDATE family.consent_records SET kind = 'revoked'", "DELETE FROM family.consent_records"):
            with pytest.raises(pg.RaiseError, match="append-only"):
                await connection.execute(statement)
        with pytest.raises(pg.UniqueViolationError):
            await connection.execute("INSERT INTO family.gate_log VALUES ('child-synthetic-1', 0, 'ConsentRevoked', 1, now(), '{}')")
        await connection.close()

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a2_a_share_lock_blocks_an_update_lock_and_shares_are_compatible(pg_database) -> None:
    async def scenario() -> None:
        reader, other_reader, writer = (await migrated(pg_database), await pg_database.connect(), await pg_database.connect())
        await reader.execute(GRANTED)
        select = "SELECT consent, epoch FROM family.child_gate WHERE child_id = 'child-synthetic-1'"
        first = reader.transaction()
        await first.start()
        await reader.fetchrow(select + " FOR SHARE")
        second = other_reader.transaction()
        await second.start()
        await other_reader.fetchrow(select + " FOR SHARE NOWAIT")  # a second reader is not kept waiting
        await second.rollback()
        attempt = writer.transaction()
        await attempt.start()
        with pytest.raises(pg.LockNotAvailableError):
            await writer.fetchrow(select + " FOR UPDATE NOWAIT")  # a revocation waits for the readers
        await attempt.rollback()
        await first.commit()
        again = writer.transaction()
        await again.start()
        assert (await writer.fetchrow(select + " FOR UPDATE NOWAIT"))["consent"] == "granted"  # free once they have ended
        await again.rollback()
        for connection in (reader, other_reader, writer):
            await connection.close()

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a2_a_share_lock_taken_after_a_committed_update_reads_the_updated_row(pg_database) -> None:
    async def scenario() -> None:
        revoker, reader = await migrated(pg_database), await pg_database.connect()
        await revoker.execute(GRANTED)
        change = revoker.transaction()
        await change.start()
        await revoker.execute("UPDATE family.child_gate SET consent = 'revoked', scopes = '{}', vpc_ref = NULL, epoch = 2 "
                              "WHERE child_id = 'child-synthetic-1'")
        read = reader.transaction()
        await read.start()
        waiting = asyncio.ensure_future(reader.fetchrow(
            "SELECT consent, epoch, scopes FROM family.child_gate WHERE child_id = 'child-synthetic-1' FOR SHARE"))
        await asyncio.sleep(0.3)
        assert not waiting.done(), "the writer's token read did not wait for the revocation"
        await change.commit()
        row = await asyncio.wait_for(waiting, 5)
        await read.commit()
        assert (row["consent"], row["epoch"], row["scopes"]) == ("revoked", 2, [])  # the writer sees the revocation and aborts
        await revoker.close()
        await reader.close()

    asyncio.run(scenario())
