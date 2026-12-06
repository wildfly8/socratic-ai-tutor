"""T064: the migration `0001_progress.sql` against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is
not installed). It checks what the proofs assume of the database: the unique keys (A1), the closed value lists that agree with the
domain's enumerations, LRN-I2's and LRN-I3's P as table constraints on the cache of the fold, the cascade a purge relies on, and
row-level security (PLT-P2). Synthetic data only."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest

from socratic_ai_tutor.platform.adapters.pg_catalog import read_table_facts
from socratic_ai_tutor.platform.domain.rls import errors_of, lint_tables
from socratic_ai_tutor.progress.domain.concept import BOX_INTERVAL_DAYS, Articulation, ConceptState
from socratic_ai_tutor.progress.domain.evidence import MAX_ACTIVE_SECONDS, Outcome

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "progress" / "adapters" / "migrations" / "0001_progress.sql"
T0 = datetime(2027, 1, 18, 8, 0, tzinfo=UTC)
DAY = date(2027, 1, 18)
TABLES = ("learner", "evidence", "session_facts", "concept_state", "reports", "processed_events")

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")


def run(coroutine):
    return asyncio.run(coroutine)


async def migrated(pg_database):
    connection = await pg_database.connect()
    await connection.execute(MIGRATION.read_text(encoding="utf-8"))
    return connection


async def refused(connection, statement: str, *args) -> str:
    """The name of the error class the statement raises (it must raise one)."""
    try:
        async with connection.transaction():
            await connection.execute(statement, *args)
    except asyncpg.PostgresError as problem:
        return type(problem).__name__
    raise AssertionError(f"the database accepted: {statement}")


EVIDENCE = ("INSERT INTO progress.evidence (learner_id, event_id, concept_id, seq, session_id, inquiry_id, inquiry_version, claim_id, "
            "outcome, occurred_at, local_day) VALUES ($1, $2, $3, $4, 'sess-1', 'inq-logic', 1, 'claim-1', $5, $6, $7)")
CONCEPT = ("INSERT INTO progress.concept_state (learner_id, concept_id, state, box, last_at, next_at, indep_sessions, indep_days, "
           "last_articulation, last_event_id, last_inquiry_id, last_inquiry_version) "
           "VALUES ('learner-1', $1, $2, $3, $4, $5, $6, $7, $8, 'evt-1', 'inq-logic', 1)")
SESSION_FACT = "INSERT INTO progress.session_facts VALUES ($1, $2, $3, 'sess-1', $4, $5, true, $6)"


def understood_row(name: str, **changes) -> list:
    """The arguments of a `CONCEPT` row that satisfies the rule of understanding, with some of them changed."""
    row = dict(concept=name, state="Understood", box=3, last_at=T0, next_at=T0 + timedelta(days=2), sessions=["sess-1", "sess-2"],
               days=[DAY, DAY + timedelta(days=1)], articulation="Independent")
    row.update(changes)
    return list(row.values())


@pytest.mark.invariant("LRN-I1", "integration")
def test_the_evidence_key_is_the_event_and_the_concept_per_learner_and_a_version_is_used_once(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1'), ('learner-2')")
            await connection.execute(EVIDENCE, "learner-1", "evt-1", "c-modus-ponens", 1, "independent", T0, DAY)
            await connection.execute(EVIDENCE, "learner-1", "evt-1", "c-fallacy", 2, "independent", T0, DAY)  # one event, two concepts: two records
            assert await refused(connection, EVIDENCE, "learner-1", "evt-1", "c-modus-ponens", 3, "supported", T0, DAY) == "UniqueViolationError"
            assert await refused(connection, EVIDENCE, "learner-1", "evt-2", "c-modus-ponens", 2, "supported", T0, DAY) == "UniqueViolationError"
            await connection.execute(EVIDENCE, "learner-2", "evt-1", "c-modus-ponens", 1, "independent", T0, DAY)  # another learner's own
            assert await connection.fetchval("SELECT count(*) FROM progress.evidence") == 3
            assert await refused(connection, EVIDENCE, "learner-9", "evt-1", "c-fallacy", 1, "independent", T0, DAY) == "ForeignKeyViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I1", "integration")
def test_every_outcome_of_the_domain_is_accepted_and_nothing_else(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            for seq, outcome in enumerate(Outcome, start=1):
                await connection.execute(EVIDENCE, "learner-1", f"evt-{seq}", "c-a", seq, outcome.value, T0, DAY)
            assert await connection.fetchval("SELECT count(*) FROM progress.evidence") == len(Outcome) == 4
            for withdrawn in ("answered", "revealed", "failed", "excellent", "Independent", ""):  # the earlier design's values and a wrong case
                assert await refused(connection, EVIDENCE, "learner-1", "evt-x", "c-a", 99, withdrawn, T0, DAY) == "CheckViolationError", withdrawn
            assert await refused(connection, EVIDENCE, "learner-1", "evt has space", "c-a", 98, "supported", T0, DAY) == "CheckViolationError"
            assert await refused(connection, EVIDENCE, "learner-1", "evt-x", "c a", 97, "supported", T0, DAY) == "CheckViolationError"
            assert await refused(connection, EVIDENCE, "learner-1", "evt-x", "c-a", 0, "supported", T0, DAY) == "CheckViolationError"
            bad_version = EVIDENCE.replace("'inq-logic', 1,", "'inq-logic', 0,")
            assert await refused(connection, bad_version, "learner-1", "evt-x", "c-a", 96, "supported", T0, DAY) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_concept_state_row_must_satisfy_the_schedule_of_lrn_i3(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            practicing = {"state": "Practicing", "sessions": ["sess-1"], "days": [DAY], "articulation": "Supported"}
            for box, days in enumerate(BOX_INTERVAL_DAYS, start=1):  # the intervals of the domain are the table's
                accepted = understood_row(f"c-{box}", box=box, next_at=T0 + timedelta(days=days), **practicing)
                await connection.execute(CONCEPT, *accepted)
                for drift in (timedelta(seconds=1), -timedelta(seconds=1)):
                    wrong = understood_row(f"c-x{box}", box=box, next_at=T0 + timedelta(days=days) + drift, **practicing)
                    assert await refused(connection, CONCEPT, *wrong) == "CheckViolationError"
            for box in (0, 6, -1):
                assert await refused(connection, CONCEPT, *understood_row("c-b", box=box, **practicing)) == "CheckViolationError"
            assert await refused(connection, CONCEPT, *understood_row("c-n", box=None, **practicing)) == "NotNullViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_schedule_is_counted_in_hours_so_the_zone_of_a_session_cannot_move_it(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            await connection.execute("SET TIME ZONE 'America/Los_Angeles'")
            spring = datetime(2027, 3, 13, 12, 0, tzinfo=UTC)  # the day before the clocks change in Los Angeles: a day later is 24 hours later
            practicing = {"state": "Practicing", "sessions": ["sess-1"], "days": [DAY], "articulation": "Supported"}
            await connection.execute(CONCEPT, *understood_row("c-a", box=2, last_at=spring, next_at=spring + timedelta(hours=24), **practicing))
            wrong = understood_row("c-b", box=2, last_at=spring, next_at=spring + timedelta(hours=23), **practicing)
            assert await refused(connection, CONCEPT, *wrong) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_a_concept_state_row_is_understood_exactly_when_the_rule_of_lrn_i2_says_so(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            day2 = DAY + timedelta(days=1)
            await connection.execute(CONCEPT, *understood_row("c-ok"))
            # Understood needs independent records in two sessions, on two days, and the last verified record Independent
            for name, changes in {
                "one-session": {"sessions": ["sess-1"]}, "one-day": {"days": [DAY]}, "no-sessions": {"sessions": [], "days": []},
                "last-supported": {"articulation": "Supported"}, "last-explained": {"articulation": "Explained"},
                "last-unknown": {"articulation": None},
            }.items():
                assert await refused(connection, CONCEPT, *understood_row(f"c-{name}", **changes)) == "CheckViolationError", name
            # and a concept that has all of it is not Practicing or Met: the cache cannot hold back what the evidence shows
            for state in ("Practicing", "Met"):
                assert await refused(connection, CONCEPT, *understood_row(f"c-held-{state}", state=state)) == "CheckViolationError", state
            # demoted: the same two sessions and days, but the last verified record is a supported or explained one
            for articulation in ("Supported", "Explained"):
                await connection.execute(CONCEPT, *understood_row(f"c-demoted-{articulation}", state="Practicing", articulation=articulation))
            await connection.execute(CONCEPT, *understood_row("c-two-sessions-one-day", state="Practicing", days=[DAY]))
            await connection.execute(CONCEPT, *understood_row("c-one-session-two-days", state="Practicing", sessions=["sess-1"], days=[DAY, day2]))
            # Met: no independent record; Practicing: at least one
            await connection.execute(CONCEPT, *understood_row("c-met-1", state="Met", sessions=[], days=[], articulation=None, box=1,
                                                              next_at=T0))  # only unverified evidence so far
            for articulation in ("Supported", "Explained"):
                await connection.execute(CONCEPT, *understood_row(f"c-met-{articulation}", state="Met", sessions=[], days=[], box=1, next_at=T0,
                                                                  articulation=articulation))
            assert await refused(connection, CONCEPT, *understood_row("c-met-indep", state="Met", articulation="Supported")) == "CheckViolationError"
            assert await refused(connection, CONCEPT, *understood_row("c-prac-none", state="Practicing", sessions=[], days=[],
                                                                      articulation="Supported")) == "CheckViolationError"
            assert await refused(connection, CONCEPT, *understood_row("c-prac-days", state="Practicing", days=[],
                                                                      articulation="Supported")) == "CheckViolationError"
            # a verified record is what states Practicing or Understood: without one only Met is possible
            assert await refused(connection, CONCEPT, *understood_row("c-prac-null", state="Practicing", articulation=None)) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I1", "integration")
def test_every_state_and_articulation_of_the_domain_is_accepted_and_nothing_else(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            for state in ConceptState:
                if state is ConceptState.UNSEEN:
                    assert await refused(connection, CONCEPT, *understood_row("c-unseen", state="Unseen")) == "CheckViolationError"  # no row
                elif state is ConceptState.MET:
                    await connection.execute(CONCEPT, *understood_row("c-met", state="Met", sessions=[], days=[], articulation=None, box=1, next_at=T0))
                elif state is ConceptState.PRACTICING:
                    await connection.execute(CONCEPT, *understood_row("c-practicing", state="Practicing", articulation="Supported"))
                else:
                    await connection.execute(CONCEPT, *understood_row("c-understood"))
            for articulation in Articulation:
                independent = articulation is Articulation.INDEPENDENT
                await connection.execute(CONCEPT, *understood_row(f"c-last-{articulation.value}", articulation=articulation.value,
                                                                  state="Understood" if independent else "Practicing"))
            for wrong in ("Unverified", "independent", "Failed"):
                assert await refused(connection, CONCEPT, *understood_row("c-wrong", state="Practicing", articulation=wrong)) == "CheckViolationError", wrong
            assert await refused(connection, CONCEPT, *understood_row("c-wrong-state", state="Introduced")) == "CheckViolationError"
            assert await refused(connection, CONCEPT, *understood_row("c-wrong-state", state="Mastered")) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_session_fact_is_unique_per_event_and_its_active_time_is_bounded(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1'), ('learner-2')")
            await connection.execute(SESSION_FACT, "learner-1", "close-1", 1, T0, DAY, 0)
            await connection.execute(SESSION_FACT, "learner-1", "close-2", 2, T0, DAY, MAX_ACTIVE_SECONDS)
            await connection.execute(SESSION_FACT, "learner-2", "close-1", 1, T0, DAY, 540)  # another learner's own
            assert await refused(connection, SESSION_FACT, "learner-1", "close-1", 3, T0, DAY, 10) == "UniqueViolationError"
            assert await refused(connection, SESSION_FACT, "learner-1", "close-3", 2, T0, DAY, 10) == "UniqueViolationError"
            for seconds in (-1, MAX_ACTIVE_SECONDS + 1):
                assert await refused(connection, SESSION_FACT, "learner-1", "close-4", 4, T0, DAY, seconds) == "CheckViolationError"
            assert await refused(connection, SESSION_FACT, "learner-1", "close 5", 5, T0, DAY, 10) == "CheckViolationError"
            assert await refused(connection, SESSION_FACT, "learner-1", "close-6", 0, T0, DAY, 10) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_processed_events_are_unique_per_event_and_a_drop_always_says_why(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            row = "INSERT INTO progress.processed_events (event_id, topic, handled, reason, learner_id) VALUES ($1, 'tutoring.evidence', $2, $3, $4)"
            await connection.execute(row, "evt-1", "applied", None, "learner-1")
            await connection.execute(row, "evt-2", "dropped", "consent_revoked", None)
            assert await refused(connection, row, "evt-1", "duplicate", None, "learner-1") == "UniqueViolationError"
            assert await refused(connection, row, "evt-3", "dropped", None, None) == "CheckViolationError"
            assert await refused(connection, row, "evt-4", "applied", "consent_revoked", "learner-1") == "CheckViolationError"
            assert await refused(connection, row, "evt-5", "forgotten", None, None) == "CheckViolationError"
            for handled in ("applied", "duplicate", "conflict", "ignored"):
                await connection.execute(row, f"evt-ok-{handled}", handled, None, "learner-1")
            # an upsert that never replaces an applied row, as the store's `record_processed` does
            upsert = (row + " ON CONFLICT (event_id) DO UPDATE SET handled = EXCLUDED.handled, reason = EXCLUDED.reason, learner_id = EXCLUDED.learner_id "
                      "WHERE progress.processed_events.handled <> 'applied'")
            await connection.execute(upsert, "evt-1", "dropped", "consent_revoked", None)
            await connection.execute(upsert, "evt-2", "applied", None, "learner-1")
            rows = {r["event_id"]: r["handled"] for r in await connection.fetch("SELECT event_id, handled FROM progress.processed_events")}
            assert rows["evt-1"] == "applied" and rows["evt-2"] == "applied"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_deleting_the_learner_row_purges_every_table_that_references_it(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1'), ('learner-2')")
            for learner in ("learner-1", "learner-2"):
                await connection.execute(EVIDENCE, learner, "evt-1", "c-a", 1, "independent", T0, DAY)
                await connection.execute(SESSION_FACT, learner, "close-1", 2, T0, DAY, 540)
                await connection.execute(CONCEPT.replace("'learner-1'", "$9"), "c-a", *understood_row("c-a")[1:], learner)
                await connection.execute("INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 2, '{}')", learner)
            await connection.execute("DELETE FROM progress.learner WHERE learner_id = 'learner-1'")
            for table in ("evidence", "session_facts", "concept_state", "reports"):
                assert await connection.fetchval(f"SELECT array_agg(DISTINCT learner_id) FROM progress.{table}") == ["learner-2"], table
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_is_stored_once_per_learner_cut_off_and_period_and_keeps_the_order_it_was_rendered_in(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            insert = "INSERT INTO progress.reports (learner_id, cut_off, period_start, period_end, report) VALUES ('learner-1', $1, $2, $3, '{}')"
            await connection.execute(insert, 3, date(2027, 1, 18), date(2027, 1, 24))
            await connection.execute(insert, 3, None, None)
            await connection.execute(insert, 4, None, None)
            assert await refused(connection, insert, 3, None, None) == "UniqueViolationError"  # nulls do not hide a repeat
            assert await refused(connection, insert, 3, date(2027, 1, 18), date(2027, 1, 24)) == "UniqueViolationError"
            assert await refused(connection, insert, 5, date(2027, 1, 18), None) == "CheckViolationError"
            assert await refused(connection, insert, 5, date(2027, 1, 25), date(2027, 1, 24)) == "CheckViolationError"
            assert await refused(connection, insert, -1, None, None) == "CheckViolationError"
            ordered = await connection.fetch("SELECT cut_off, period_start FROM progress.reports ORDER BY ordinal")
            assert [(r["cut_off"], r["period_start"]) for r in ordered] == [(3, date(2027, 1, 18)), (3, None), (4, None)]
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_stored_report_is_a_json_object_so_a_text_or_a_list_cannot_be_kept_as_one(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1')")
            insert = "INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ('learner-1', $1, $2::jsonb)"
            await connection.execute(insert, 1, "{}")
            for bad in ('"a text"', "[1, 2]", "42", "null"):
                assert await refused(connection, insert, 2, bad) == "CheckViolationError", bad
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_row_level_security_is_enabled_and_forced_on_every_table_that_holds_a_learners_data(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            rows = await connection.fetch(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'progress' AND c.relkind = 'r' ORDER BY c.relname")
            assert {r["relname"] for r in rows} == set(TABLES)
            assert all(r["relrowsecurity"] and r["relforcerowsecurity"] for r in rows)
            policies = await connection.fetch("SELECT tablename, qual, with_check FROM pg_policies WHERE schemaname = 'progress'")
            assert {p["tablename"] for p in policies} == set(TABLES)
            assert all("app.learner_id" in p["qual"] and "app.learner_id" in p["with_check"] for p in policies)
            findings = errors_of(lint_tables([t for t in await read_table_facts(connection) if t.schema == "progress"]))
            assert findings == (), "the platform's row-level security lint finds a table of the progress schema unprotected"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_row_level_security_shows_a_transaction_only_the_learner_it_names_in_every_table(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            role = "app_" + uuid.uuid4().hex[:10]  # roles belong to the server, not to a database
            await owner.execute(f"CREATE ROLE {role} LOGIN; GRANT USAGE ON SCHEMA progress TO {role}; "
                                f"GRANT ALL ON ALL TABLES IN SCHEMA progress TO {role}")
            await owner.execute("INSERT INTO progress.learner (learner_id) VALUES ('learner-1'), ('learner-2')")
            for learner in ("learner-1", "learner-2"):
                await owner.execute(EVIDENCE, learner, "evt-1", "c-a", 1, "independent", T0, DAY)
                await owner.execute(SESSION_FACT, learner, "close-1", 2, T0, DAY, 540)
                await owner.execute(CONCEPT.replace("'learner-1'", "$9"), "c-a", *understood_row("c-a")[1:], learner)
                await owner.execute("INSERT INTO progress.reports (learner_id, cut_off, report) VALUES ($1, 2, '{}')", learner)
            await owner.execute("INSERT INTO progress.processed_events VALUES ('evt-1', 't', 'applied', NULL, 'learner-1'), "
                                "('evt-2', 't', 'applied', NULL, 'learner-2'), ('evt-3', 't', 'dropped', 'consent_revoked', NULL)")
            app = await asyncpg.connect(host=pg_database.socket_dir, user=role, database=pg_database.name)
            try:
                async with app.transaction():
                    await app.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                    for table in ("learner", "evidence", "session_facts", "concept_state", "reports"):
                        assert [r["learner_id"] for r in await app.fetch(f"SELECT learner_id FROM progress.{table}")] == ["learner-1"], table
                    assert sorted(r["event_id"] for r in await app.fetch("SELECT event_id FROM progress.processed_events")) == ["evt-1", "evt-3"]
                    await app.execute("INSERT INTO progress.processed_events VALUES ('evt-4', 't', 'dropped', 'consent_revoked', NULL)")
                    with pytest.raises(asyncpg.PostgresError):
                        async with app.transaction():
                            await app.execute("INSERT INTO progress.processed_events VALUES ('evt-5', 't', 'applied', NULL, 'learner-2')")
                    with pytest.raises(asyncpg.PostgresError):  # a write for another learner is refused in every table
                        async with app.transaction():
                            await app.execute("INSERT INTO progress.session_facts VALUES ('learner-2', $1, $2, 'sess-1', $3, $4, true, $5)",
                                              "close-9", 9, T0, DAY, 1)
                    assert await app.execute("UPDATE progress.concept_state SET box = box WHERE learner_id = 'learner-2'") == "UPDATE 0"
                    assert await app.execute("DELETE FROM progress.evidence WHERE learner_id = 'learner-2'") == "DELETE 0"
                for table in TABLES[:-1]:
                    assert await app.fetch(f"SELECT * FROM progress.{table}") == [], table  # no scope, no rows
                # a drop for lack of consent names no learner (FAM-P1): it is the one row that every scope sees
                assert {r["learner_id"] for r in await app.fetch("SELECT * FROM progress.processed_events")} == {None}
            finally:
                await app.close()
        finally:
            await owner.close()

    run(scenario())
