"""T002: the migration `0001_progress.sql` against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it
is not installed). It checks what the proofs assume of the database: the unique keys (A1), the closed value lists that agree with
the domain's enumerations, LRN-I3's P as a table constraint, the cascade a purge relies on, and row-level security (PLT-P2)."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from socratic_ai_tutor.progress.domain.evidence import Kind, Outcome
from socratic_ai_tutor.progress.domain.word import BOX_INTERVAL_DAYS, LastRecall, WordState

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "progress" / "adapters" / "migrations" / "0001_progress.sql"
UTC = timezone.utc
T0 = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")


def run(coroutine):
    return asyncio.run(coroutine)


async def migrated(pg_database):
    connection = await pg_database.connect()
    await connection.execute(MIGRATION.read_text(encoding="utf-8"))
    return connection


async def refused(connection, statement: str, *args) -> str:
    """The name of the SQLSTATE class of the error the statement raises (it must raise one)."""
    import asyncpg

    try:
        async with connection.transaction():
            await connection.execute(statement, *args)
    except asyncpg.PostgresError as problem:
        return type(problem).__name__
    raise AssertionError(f"the database accepted: {statement}")


EVIDENCE = ("INSERT INTO progress.evidence (learner_id, event_id, seq, session_id, item_id, item_version, kind, outcome, occurred_at, "
            "local_day) VALUES ($1, $2, $3, 'sess-1', 'item-brave', 1, $4, $5, $6, $7)")


@pytest.mark.invariant("LRN-I1", "integration")
def test_the_evidence_key_is_unique_per_learner_and_a_version_is_used_once(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1'), ('child-2')")
            await connection.execute(EVIDENCE, "child-1", "evt-1", 1, "introduction", "answered", T0, date(2027, 1, 18))
            assert await refused(connection, EVIDENCE, "child-1", "evt-1", 2, "recall", "independent", T0, date(2027, 1, 18)) == "UniqueViolationError"
            assert await refused(connection, EVIDENCE, "child-1", "evt-2", 1, "recall", "independent", T0, date(2027, 1, 18)) == "UniqueViolationError"
            await connection.execute(EVIDENCE, "child-2", "evt-1", 1, "introduction", "answered", T0, date(2027, 1, 18))  # another learner's own
            assert await connection.fetchval("SELECT count(*) FROM progress.evidence") == 2
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I1", "integration")
def test_every_kind_and_outcome_of_the_domain_is_accepted_and_nothing_else(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1')")
            seq = 0
            for kind in Kind:
                for outcome in Outcome:
                    seq += 1
                    statement = [EVIDENCE, "child-1", f"evt-{seq}", seq, kind.value, outcome.value, T0, date(2027, 1, 18)]
                    fits = {Kind.INTRODUCTION: {Outcome.ANSWERED, Outcome.REVEALED}}.get(kind, set(Outcome) - {Outcome.ANSWERED, Outcome.REVEALED})
                    if outcome in fits:
                        await connection.execute(*statement)
                    else:
                        assert await refused(connection, *statement) == "CheckViolationError"
            assert await refused(connection, EVIDENCE, "child-1", "evt-x", 99, "recall", "excellent", T0, date(2027, 1, 18)) == "CheckViolationError"
            assert await refused(connection, EVIDENCE, "child-1", "evt has space", 98, "recall", "failed", T0, date(2027, 1, 18)) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


WORD = ("INSERT INTO progress.word_state (learner_id, item_id, state, box, last_at, next_at, last_recall, last_key_at, last_key_event, "
        "last_version) VALUES ('child-1', $1, $2, $3, $4, $5, $6, $4, 'evt-1', 1)")


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_word_state_row_must_satisfy_the_schedule_of_lrn_i3(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1')")
            for box, days in enumerate(BOX_INTERVAL_DAYS, start=1):  # the intervals of the domain are the table's
                await connection.execute(WORD, f"item-{box}", "Practicing", box, T0, T0 + timedelta(days=days), None)
                assert await refused(connection, WORD, f"item-x{box}", "Practicing", box, T0, T0 + timedelta(days=days, seconds=1), None) == "CheckViolationError"
            assert await refused(connection, WORD, "item-b0", "Practicing", 0, T0, T0, None) == "CheckViolationError"
            assert await refused(connection, WORD, "item-b6", "Practicing", 6, T0, T0 + timedelta(days=7), None) == "CheckViolationError"
            for state in WordState:
                statement = [WORD, f"item-s-{state.value}", state.value, 1, T0, T0, None]
                if state is WordState.UNSEEN:
                    assert await refused(connection, *statement) == "CheckViolationError"  # an unseen word has no row
                else:
                    await connection.execute(*statement)
            for recall in LastRecall:
                await connection.execute(WORD, f"item-r-{recall.value}", "Practicing", 1, T0, T0, recall.value)
            assert await refused(connection, WORD, "item-r-none", "Practicing", 1, T0, T0, "Unverified") == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_processed_events_are_unique_per_event_and_a_drop_always_says_why(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            row = "INSERT INTO progress.processed_events (event_id, topic, handled, reason, learner_id) VALUES ($1, 'tutoring.evidence', $2, $3, $4)"
            await connection.execute(row, "evt-1", "applied", None, "child-1")
            await connection.execute(row, "evt-2", "dropped", "consent_revoked", None)
            assert await refused(connection, row, "evt-1", "duplicate", None, "child-1") == "UniqueViolationError"
            assert await refused(connection, row, "evt-3", "dropped", None, None) == "CheckViolationError"
            assert await refused(connection, row, "evt-4", "applied", "consent_revoked", "child-1") == "CheckViolationError"
            assert await refused(connection, row, "evt-5", "forgotten", None, None) == "CheckViolationError"
            # an upsert that never replaces an applied row, as the store's `record_processed` does
            upsert = (row + " ON CONFLICT (event_id) DO UPDATE SET handled = EXCLUDED.handled, reason = EXCLUDED.reason, learner_id = EXCLUDED.learner_id "
                      "WHERE progress.processed_events.handled <> 'applied'")
            await connection.execute(upsert, "evt-1", "dropped", "consent_revoked", None)
            await connection.execute(upsert, "evt-2", "applied", None, "child-1")
            rows = {r["event_id"]: r["handled"] for r in await connection.fetch("SELECT event_id, handled FROM progress.processed_events")}
            assert rows == {"evt-1": "applied", "evt-2": "applied"}
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_deleting_the_learner_row_purges_every_table_that_references_it(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1'), ('child-2')")
            for child in ("child-1", "child-2"):
                await connection.execute(EVIDENCE, child, "evt-1", 1, "introduction", "answered", T0, date(2027, 1, 18))
                await connection.execute("INSERT INTO progress.lessons VALUES ($1, 'life-1', 2, 'sess-1', $2, $3, true, 540)", child, T0, date(2027, 1, 18))
                await connection.execute(WORD.replace("'child-1'", "$7"), "item-brave", "Introduced", 1, T0, T0, None, child)
                await connection.execute("INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 2, '{}')", child)
            await connection.execute("DELETE FROM progress.learner WHERE learner_id = 'child-1'")
            for table in ("evidence", "lessons", "word_state", "reports"):
                assert await connection.fetchval(f"SELECT array_agg(DISTINCT learner_id) FROM progress.{table}") == ["child-2"], table
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_is_stored_once_per_learner_cut_off_and_period(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1')")
            insert = "INSERT INTO progress.reports (learner_id, cut_off, period_start, period_end, report) VALUES ('child-1', $1, $2, $3, '{}')"
            await connection.execute(insert, 3, None, None)
            await connection.execute(insert, 3, date(2027, 1, 18), date(2027, 1, 24))
            await connection.execute(insert, 4, None, None)
            assert await refused(connection, insert, 3, None, None) == "UniqueViolationError"  # nulls do not hide a repeat
            assert await refused(connection, insert, 3, date(2027, 1, 18), date(2027, 1, 24)) == "UniqueViolationError"
            assert await refused(connection, insert, 5, date(2027, 1, 18), None) == "CheckViolationError"
            assert await refused(connection, insert, 5, date(2027, 1, 25), date(2027, 1, 24)) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_row_level_security_shows_a_transaction_only_the_learner_it_names(pg_database) -> None:
    async def scenario() -> None:
        import asyncpg

        owner = await migrated(pg_database)
        try:
            role = "app_" + uuid.uuid4().hex[:10]  # roles belong to the server, not to a database
            await owner.execute(f"CREATE ROLE {role} LOGIN; GRANT USAGE ON SCHEMA progress TO {role}; "
                                f"GRANT ALL ON ALL TABLES IN SCHEMA progress TO {role}")
            await owner.execute("INSERT INTO progress.learner (learner_id) VALUES ('child-1'), ('child-2')")
            await owner.execute("INSERT INTO progress.processed_events VALUES ('evt-1', 't', 'applied', NULL, 'child-1'), "
                                "('evt-2', 't', 'applied', NULL, 'child-2'), ('evt-3', 't', 'dropped', 'consent_revoked', NULL)")
            app = await asyncpg.connect(host=pg_database.socket_dir, user=role, database=pg_database.name)
            try:
                async with app.transaction():
                    await app.execute("SELECT set_config('app.child_id', 'child-1', true)")
                    assert [r["learner_id"] for r in await app.fetch("SELECT learner_id FROM progress.learner")] == ["child-1"]
                    assert sorted(r["event_id"] for r in await app.fetch("SELECT event_id FROM progress.processed_events")) == ["evt-1", "evt-3"]
                    await app.execute("INSERT INTO progress.processed_events VALUES ('evt-4', 't', 'dropped', 'consent_revoked', NULL)")
                    with pytest.raises(asyncpg.PostgresError):
                        async with app.transaction():
                            await app.execute("INSERT INTO progress.processed_events VALUES ('evt-5', 't', 'applied', NULL, 'child-2')")
                assert await app.fetch("SELECT * FROM progress.learner") == []  # no scope, no rows
            finally:
                await app.close()
        finally:
            await owner.close()

    run(scenario())
