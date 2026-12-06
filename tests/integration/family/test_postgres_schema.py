"""The family schema against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed).

The migration applies twice, its constraints refuse what the model never reaches (the band, the basis of the consent in force, the
adult's own household, the party of a consent record), the band and the jurisdiction never change, the logs are append-only, and the
row locks behave as invariants.md assumption A2 says: a `FOR SHARE` lock blocks a `FOR UPDATE` until its transaction ends, and a
`FOR SHARE` taken after a committed update reads the updated row.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

asyncpg = pytest.importorskip("asyncpg")
from asyncpg import exceptions as pg  # noqa: E402

from tests.fixtures.family.pg import migrated as platform_migrated  # noqa: E402

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "family" / "adapters" / "migrations" / "0001_family.sql"
TABLES = {"households", "guardians", "learners", "learner_gate", "gate_ledger", "gate_log", "consent_records", "outbox",
          "purge_jobs", "purge_done", "entitlements", "reconsent_requests"}
GATE = "INSERT INTO family.learner_gate (learner_id, band, limit_setting_s) VALUES ('learner-synthetic-1', 'minor', 1200)"
GRANTED = ("INSERT INTO family.learner_gate (learner_id, band, consent, scopes, vpc_ref, epoch, limit_setting_s, basis) "
           "VALUES ('learner-synthetic-1', 'minor', 'granted', '{core}', 'vpc-synthetic-1', 1, 1200, 'guardian')")
RAISES = (pg.CheckViolationError, pg.StringDataRightTruncationError, pg.NotNullViolationError)


def gate(**columns: str) -> str:
    """An INSERT into the gate of a minor with a limit, with the columns of the test set to the SQL given (constants only)."""
    values = {"learner_id": "'c'", "band": "'minor'", "limit_setting_s": "1200", **columns}
    return f"INSERT INTO family.learner_gate ({', '.join(values)}) VALUES ({', '.join(values.values())})"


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
        gate(consent="'maybe'"),
        gate(scopes="'{camera}'"),
        gate(consent="'granted'", scopes="'{audio}'", vpc_ref="'v'", basis="'guardian'"),  # granted without `core`
        gate(consent="'granted'", scopes="'{core}'", basis="'guardian'"),  # granted without a verification
        gate(epoch="-1"),
        gate(limit_setting_s="-1"),
        gate(lease_session="'session-synthetic-1'"),
        gate(lease_session="'s'", lease_day="'2027-01-18'", lease_reserved_s="600"),  # a lease without its epoch
        gate(learner_id="'has space'"),
        gate(band="'under-13'"),  # a learner under 13 has no row anywhere (FAM-D34)
        gate(band="'teen'"),
        "INSERT INTO family.learner_gate (learner_id, limit_setting_s) VALUES ('c', 1200)",  # no band
        gate(consent="'granted'", scopes="'{core}'", vpc_ref="'v'"),  # granted with no basis
        gate(consent="'granted'", scopes="'{core}'", vpc_ref="'v'", basis="'self'"),  # a minor's consent is the guardian's
        gate(band="'adult'", consent="'granted'", scopes="'{core}'", vpc_ref="'v'", basis="'guardian'"),  # an adult's consent is their own
        gate(basis="'guardian'"),  # a basis with no consent in force
        gate(consent="'revoked'", basis="'self'"),
        gate(basis="'someone'"),
    ],
)
def test_a_gate_the_model_never_reaches_cannot_be_written(pg_database, statement: str) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        with pytest.raises(RAISES):
            await connection.execute(statement)
        await connection.close()

    asyncio.run(scenario())


def test_a_gate_with_consent_core_and_one_lease_is_accepted_and_the_ledger_keeps_used_within_the_limit(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute(GRANTED)
        await connection.execute("UPDATE family.learner_gate SET lease_session = 's', lease_day = '2027-01-18', "
                                 "lease_reserved_s = 600, lease_epoch = 1 WHERE learner_id = 'learner-synthetic-1'")
        await connection.execute("INSERT INTO family.gate_ledger VALUES ('learner-synthetic-1', '2027-01-18', 1200, 600)")
        with pytest.raises(pg.CheckViolationError):
            await connection.execute("INSERT INTO family.gate_ledger VALUES ('learner-synthetic-1', '2027-01-19', 1200, 1201)")
        with pytest.raises(pg.UniqueViolationError):
            await connection.execute("INSERT INTO family.gate_ledger VALUES ('learner-synthetic-1', '2027-01-18', 1200, 0)")
        await connection.close()

    asyncio.run(scenario())


PROFILE = ("INSERT INTO family.learners (learner_id, household_id, nickname, age_band, jurisdiction, time_zone{more_columns}) "
           "VALUES ('{learner}', '{household}', 'kiki', '{band}', '{jurisdiction}', '{zone}'{more_values})")


def profile(learner: str = "learner-synthetic-1", household: str = "household-synthetic-1", band: str = "minor", jurisdiction: str = "US",
            zone: str = "America/Los_Angeles", contact: bool = False) -> str:
    more_columns, more_values = (", channel, contact", ", 'email', 'adult@synthetic.example'") if contact else ("", "")
    return PROFILE.format(learner=learner, household=household, band=band, jurisdiction=jurisdiction, zone=zone,
                          more_columns=more_columns, more_values=more_values)


def test_a_learner_profile_holds_a_nickname_a_band_a_jurisdiction_and_a_time_zone_and_nothing_else(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute("INSERT INTO family.households VALUES ('household-synthetic-1')")
        await connection.execute(profile())
        for refused in (profile(learner="learner-synthetic-2", band="under-13"), profile(learner="learner-synthetic-2", band="teen"),
                        profile(learner="learner-synthetic-2", jurisdiction="us"), profile(learner="learner-synthetic-2", jurisdiction="USA"),
                        profile(learner="learner-synthetic-2", jurisdiction="US-"), profile(learner="learner-synthetic-2", zone="has space"),
                        profile(learner="learner-synthetic-2", zone="a/b/c/d"),
                        profile(learner="learner-synthetic-2", contact=True)):  # a minor holds no contact of their own
            with pytest.raises(pg.CheckViolationError):
                await connection.execute(refused)
        with pytest.raises(pg.ForeignKeyViolationError):  # a learner without a household is refused
            await connection.execute(profile(learner="learner-synthetic-3", household="nobody"))
        assert {r["column_name"] for r in await connection.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='family' AND table_name='learners'")} == {
            "learner_id", "household_id", "position", "nickname", "age_band", "jurisdiction", "time_zone", "channel", "contact"}
        await connection.close()

    asyncio.run(scenario())


def test_an_adult_is_the_household_itself_and_holds_a_contact_of_their_own(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute("INSERT INTO family.households VALUES ('learner-synthetic-7'), ('household-synthetic-1')")
        await connection.execute(profile(learner="learner-synthetic-7", household="learner-synthetic-7", band="adult", contact=True))
        for refused in (profile(learner="learner-synthetic-8", household="household-synthetic-1", band="adult", contact=True),  # not its own
                        profile(learner="learner-synthetic-8", household="learner-synthetic-8", band="adult")):  # no contact
            with pytest.raises(pg.CheckViolationError):
                await connection.execute(refused)
        await connection.close()

    asyncio.run(scenario())


def test_the_band_and_the_jurisdiction_of_an_account_and_the_band_of_a_gate_never_change(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute("INSERT INTO family.households VALUES ('household-synthetic-1')")
        await connection.execute(profile())
        await connection.execute(GATE)
        for statement in ("UPDATE family.learners SET age_band = 'adult'", "UPDATE family.learners SET jurisdiction = 'DE'",
                          "UPDATE family.learner_gate SET band = 'adult'"):
            with pytest.raises(pg.RaiseError, match="fixed|never changes"):
                await connection.execute(statement)
        await connection.execute("UPDATE family.learners SET nickname = 'kiki2', time_zone = 'Asia/Tokyo'")  # these may change
        await connection.close()

    asyncio.run(scenario())


def test_the_gate_log_and_the_consent_records_are_append_only(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        await connection.execute(GATE)
        await connection.execute("INSERT INTO family.gate_log VALUES ('learner-synthetic-1', 0, 'ConsentGranted', 1, now(), '{}')")
        await connection.execute("INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure) "
                                 "VALUES ('learner-synthetic-1', 1, 'granted', 'guardian', 'guardian-synthetic-1', now(), '{core}', '{}')")
        for statement in ("UPDATE family.gate_log SET data = '{\"x\": 1}'", "DELETE FROM family.gate_log",
                          "UPDATE family.consent_records SET kind = 'revoked'", "DELETE FROM family.consent_records"):
            with pytest.raises(pg.RaiseError, match="append-only"):
                await connection.execute(statement)
        with pytest.raises(pg.UniqueViolationError):
            await connection.execute("INSERT INTO family.gate_log VALUES ('learner-synthetic-1', 0, 'ConsentRevoked', 1, now(), '{}')")
        await connection.close()

    asyncio.run(scenario())


def test_a_consent_record_names_who_acted_and_a_learner_acts_only_as_themselves(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        record = ("INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure) "
                  "VALUES ('learner-synthetic-1', {epoch}, 'granted', '{kind}', '{party}', now(), '{{core}}', '{{}}')")
        await connection.execute(record.format(epoch=1, kind="guardian", party="guardian-synthetic-1"))
        await connection.execute(record.format(epoch=2, kind="self", party="learner-synthetic-1"))
        for refused in (record.format(epoch=3, kind="self", party="someone-else"), record.format(epoch=3, kind="robot", party="x")):
            with pytest.raises(pg.CheckViolationError):
                await connection.execute(refused)
        await connection.close()

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a2_a_share_lock_blocks_an_update_lock_and_shares_are_compatible(pg_database) -> None:
    async def scenario() -> None:
        reader, other_reader, writer = (await migrated(pg_database), await pg_database.connect(), await pg_database.connect())
        await reader.execute(GRANTED)
        select = "SELECT consent, epoch FROM family.learner_gate WHERE learner_id = 'learner-synthetic-1'"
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
        await revoker.execute("UPDATE family.learner_gate SET consent = 'revoked', scopes = '{}', vpc_ref = NULL, epoch = 2, basis = NULL "
                              "WHERE learner_id = 'learner-synthetic-1'")
        read = reader.transaction()
        await read.start()
        waiting = asyncio.ensure_future(reader.fetchrow(
            "SELECT consent, epoch, scopes FROM family.learner_gate WHERE learner_id = 'learner-synthetic-1' FOR SHARE"))
        await asyncio.sleep(0.3)
        assert not waiting.done(), "the writer's token read did not wait for the revocation"
        await change.commit()
        row = await asyncio.wait_for(waiting, 5)
        await read.commit()
        assert (row["consent"], row["epoch"], row["scopes"]) == ("revoked", 2, [])  # the writer sees the revocation and aborts
        await revoker.close()
        await reader.close()

    asyncio.run(scenario())
