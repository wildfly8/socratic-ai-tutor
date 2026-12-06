"""T002: the migration `0001_outcomes.sql` against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed). It
checks what the proofs assume of the database: the log is append-only (OUT-I1), a sequence number is used once and an assignment never changes
(OUT-I3), a snapshot is stored under the hash of its own content and never changed (OUT-I5), the exposure ledger's constraints (OUT-I4), the deletion
function, and row-level security, forced, for a transaction scoped to one learner (PLT-P2). The column and the setting that name a learner still
say `learner_id` and `app.learner_id` (the coordinator's rename), and the scope value of a learner's stream is `learner`."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "outcomes" / "adapters" / "migrations" / "0001_outcomes.sql"
T0 = datetime(2027, 1, 11, 1, 0, tzinfo=UTC)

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
    import asyncpg

    try:
        async with connection.transaction():
            await connection.execute(statement, *args)
    except asyncpg.PostgresError as problem:
        return type(problem).__name__
    raise AssertionError(f"the database accepted: {statement}")


SCOPES = {"protocol": "cohort", "decisions": "cohort", "register": "ops"}
LOG = "INSERT INTO outcomes.event_log (stream, seq, scope, learner_id, type, payload) VALUES ($1, $2, $3, $4, $5, $6::jsonb)"
ENROLL = ("INSERT INTO outcomes.enrollment_state (learner_id, seq, participant_key, arm, stratum, consent_epoch, assent_at, enrolled_at, status) "
          "VALUES ($1, $2, $3, $4, 'typical', 1, $5, $5, 'Active')")


def log_args(stream: str, seq: int, type_: str = "protocol.Something", payload: dict | None = None, learner: str | None = None) -> tuple:
    scope = SCOPES.get(stream.split(":")[0], "learner")
    return stream, seq, scope, learner if scope == "learner" else None, type_, json.dumps(payload or {})


@pytest.mark.invariant("OUT-I1", "integration")
def test_the_log_is_append_only_so_a_locked_protocols_events_cannot_be_rewritten(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(LOG, *log_args("protocol:pilot", 1, "protocol.ProtocolDrafted", {"x": 1}))
            await connection.execute(LOG, *log_args("protocol:pilot", 2, "protocol.ProtocolLocked", {"content_hash": "h"}))
            for statement in ("UPDATE outcomes.event_log SET payload = '{}'::jsonb", "DELETE FROM outcomes.event_log", "TRUNCATE outcomes.event_log"):
                assert await refused(connection, statement) == "IntegrityConstraintViolationError", statement
            assert await refused(connection, LOG, *log_args("protocol:pilot", 2, "protocol.ProtocolClosed")) == "UniqueViolationError"  # a position once
            assert await connection.fetchval("SELECT count(*) FROM outcomes.event_log") == 2
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I1", "integration")
def test_a_stream_belongs_to_one_scope_and_a_learner_stream_names_its_learner(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(LOG, *log_args("protocol:p", 1))
            await connection.execute(LOG, *log_args("register:r", 1, "enrollment.RegisterOpened"))
            await connection.execute(LOG, *log_args("assessment:learner-1:s-1", 1, "assessment.Begun", learner="learner-1"))
            assert await refused(connection, LOG, "protocol:p2", 1, "ops", None, "protocol.Something", "{}") == "CheckViolationError"  # the wrong scope
            assert await refused(connection, LOG, "assessment:c:s", 1, "learner", None, "assessment.Begun", "{}") == "CheckViolationError"  # no learner named
            assert await refused(connection, LOG, "protocol:p3", 1, "cohort", "learner-1", "protocol.Something", "{}") == "CheckViolationError"  # a cohort row names none
            assert await refused(connection, LOG, "protocol:p4", 1, "cohort", None, "not a type", "{}") == "CheckViolationError"
            assert await refused(connection, LOG, "protocol:p5", 0, "cohort", None, "protocol.Something", "{}") == "CheckViolationError"
            assert await refused(connection, LOG, "bad stream", 1, "learner", "learner-1", "protocol.Something", "{}") == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_sequence_number_is_used_once_a_participant_key_names_one_learner_and_the_arm_is_a_or_b(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(ENROLL, "learner-1", 1, "part-1", "A", T0)
            await connection.execute(ENROLL, "learner-2", 2, "part-2", "B", T0)
            adult = ("INSERT INTO outcomes.enrollment_state (learner_id, seq, participant_key, arm, stratum, consent_epoch, assent_at, enrolled_at, status) "
                     "VALUES ($1, $2, $3, $4, 'typical', 1, NULL, $5, 'Active')")
            await connection.execute(adult, "learner-7", 7, "part-7", "A", T0)  # an adult learner gives their own consent and has no assent
            assert await connection.fetchval("SELECT assent_at FROM outcomes.enrollment_state WHERE learner_id = 'learner-7'") is None
            assert await refused(connection, ENROLL, "learner-3", 2, "part-3", "A", T0) == "UniqueViolationError"  # a number twice
            assert await refused(connection, ENROLL, "learner-3", 3, "part-1", "A", T0) == "UniqueViolationError"  # a key twice
            assert await refused(connection, ENROLL, "learner-1", 3, "part-3", "A", T0) == "UniqueViolationError"  # a learner twice
            assert await refused(connection, ENROLL, "learner-3", 3, "part-3", "C", T0) == "CheckViolationError"  # an arm that is neither
            assert await refused(connection, ENROLL, "learner-3", 0, "part-3", "A", T0) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_an_assignment_never_changes_and_an_enrollment_is_never_deleted(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(ENROLL, "learner-1", 1, "part-1", "A", T0)
            for column, value in (("seq", "9"), ("arm", "'B'"), ("participant_key", "'part-9'"), ("learner_id", "'learner-9'"), ("enrolled_at", "now()")):
                assert await refused(connection, f"UPDATE outcomes.enrollment_state SET {column} = {value}") == "IntegrityConstraintViolationError", column
            assert await refused(connection, "DELETE FROM outcomes.enrollment_state") == "IntegrityConstraintViolationError"  # the number is not freed
            await connection.execute("UPDATE outcomes.enrollment_state SET window_opened_at = $1", T0)  # a window opens once
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET window_opened_at = now()") == "IntegrityConstraintViolationError"
            await connection.execute("UPDATE outcomes.enrollment_state SET status = 'Completed', ended_at = $1", T0)
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET status = 'Active', ended_at = NULL") == "IntegrityConstraintViolationError"
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET withdrawn_reason = 'x'") == "IntegrityConstraintViolationError"  # a final state
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_the_status_of_an_enrollment_agrees_with_its_milestones(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(ENROLL, "learner-1", 1, "part-1", "A", T0)
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET status = 'Completed', ended_at = now()") == "CheckViolationError"  # no window
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET status = 'Withdrawn', ended_at = now()") == "CheckViolationError"  # no reason
            assert await refused(connection, "UPDATE outcomes.enrollment_state SET status = 'Gone'") == "CheckViolationError"
            await connection.execute("UPDATE outcomes.enrollment_state SET status = 'Withdrawn', ended_at = $1, withdrawn_reason = 'learner_stopped'", T0)
        finally:
            await connection.close()

    run(scenario())


def snapshot_row(content: str, *, name: str | None = None):
    return (name or hashlib.sha256(content.encode("utf-8")).hexdigest(), "a" * 64, T0, content)


SNAPSHOT = "INSERT INTO outcomes.snapshot (snapshot_hash, protocol_hash, taken_at, content) VALUES ($1, $2, $3, $4)"


@pytest.mark.invariant("OUT-I5", "integration")
def test_a_snapshot_is_stored_under_the_hash_of_its_own_content_and_never_changed(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            content = json.dumps({"protocol_hash": "a" * 64, "tables": {}}, sort_keys=True, separators=(",", ":"))
            await connection.execute(SNAPSHOT, *snapshot_row(content))
            assert await refused(connection, SNAPSHOT, *snapshot_row(content, name="b" * 64)) == "CheckViolationError"  # a name that is not the content's
            assert await refused(connection, SNAPSHOT, *snapshot_row(content)) == "UniqueViolationError"  # the same snapshot is not stored twice
            assert await refused(connection, SNAPSHOT, *snapshot_row("{}", name="not a hash")) == "CheckViolationError"
            for statement in ("UPDATE outcomes.snapshot SET content = '{}'", "DELETE FROM outcomes.snapshot", "TRUNCATE outcomes.snapshot"):
                assert await refused(connection, statement) == "IntegrityConstraintViolationError", statement
            await connection.execute(SNAPSHOT + " ON CONFLICT (snapshot_hash) DO NOTHING", *snapshot_row(content))  # storing it again changes nothing
            assert await connection.fetchval("SELECT count(*) FROM outcomes.snapshot WHERE snapshot_hash = $1", snapshot_row(content)[0]) == 1
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_a_decision_is_a_log_row_that_is_never_changed(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(LOG, *log_args("decisions:" + "a" * 64, 1, "decision.DecisionIssued", {"decision": {"outcome": "go"}}))
            assert await refused(connection, "UPDATE outcomes.event_log SET payload = '{\"decision\": {\"outcome\": \"no_go\"}}'::jsonb") == \
                "IntegrityConstraintViolationError"
            assert await refused(connection, "DELETE FROM outcomes.event_log WHERE stream LIKE 'decisions:%'") == "IntegrityConstraintViolationError"
            assert await refused(connection, LOG, *log_args("decisions:" + "a" * 64, 1, "decision.DecisionIssued")) == "UniqueViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_ledger_is_one_row_per_lesson_and_a_lesson_does_not_close_before_it_starts(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            row = "INSERT INTO outcomes.ledger_session (learner_id, session_id, claims, concealed, started_at, closed_at) VALUES ($1, $2, $3, $4, $5, $6)"
            await connection.execute(row, "learner-1", "lesson-1", ["inq-a1/c1"], ["inq-b1/c1"], T0, None)  # claims are `<inquiry id>/<claim id>`
            await connection.execute(row, "learner-2", "lesson-1", ["inq-a1/c1"], [], T0, T0)  # another learner's own
            stored = await connection.fetchrow("SELECT claims, concealed FROM outcomes.ledger_session WHERE learner_id = 'learner-1'")
            assert (stored["claims"], stored["concealed"]) == (["inq-a1/c1"], ["inq-b1/c1"])
            assert await refused(connection, row, "learner-1", "lesson-1", [], [], None, None) == "UniqueViolationError"
            assert await refused(connection, row, "learner-1", "lesson-2", [], [], T0, datetime(2027, 1, 10, tzinfo=UTC)) == "CheckViolationError"
            await connection.execute(row, "learner-1", "lesson-3", [], [], None, T0)  # a close seen before its start
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_locks_are_rows_that_a_transaction_holds_until_it_ends(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            await owner.execute("INSERT INTO outcomes.learner_lock (learner_id) VALUES ('learner-1')")
            first, second = await pg_database.connect(), await pg_database.connect()
            try:
                async with first.transaction():
                    await first.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = 'learner-1' FOR SHARE")
                    async with second.transaction():  # a second lesson start shares the lock
                        assert await second.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = 'learner-1' FOR SHARE") == "learner-1"
                        with pytest.raises(Exception, match="could not obtain lock"):  # the delay-window job's exclusive lock waits for both
                            await second.execute("SET LOCAL lock_timeout = '100ms'")
                            await second.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = 'learner-1' FOR UPDATE NOWAIT")
                assert await first.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = 'learner-1' FOR UPDATE") == "learner-1"
            finally:
                await first.close()
                await second.close()
        finally:
            await owner.close()

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_deletion_purges_the_learners_rows_and_leaves_the_enrollment_under_a_tombstone(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(LOG, *log_args("register:r", 1, "enrollment.RegisterOpened"))
            await connection.execute(LOG, *log_args("register:r", 2, "enrollment.Enrolled", {"learner_id": "learner-1", "participant_key": "part-1", "seq": 1}))
            await connection.execute(LOG, *log_args("register:r", 3, "enrollment.Withdrawn", {"learner_id": "learner-1", "reason": "learner_stopped"}))
            await connection.execute(LOG, *log_args("register:r", 4, "enrollment.Enrolled", {"learner_id": "learner-2", "participant_key": "part-2", "seq": 2}))
            await connection.execute(LOG, *log_args("assessment:learner-1:s-1", 1, "assessment.Begun", learner="learner-1"))
            await connection.execute(LOG, *log_args("assessment:learner-2:s-9", 1, "assessment.Begun", learner="learner-2"))
            await connection.execute(ENROLL, "learner-1", 1, "part-1", "A", T0)
            await connection.execute(ENROLL, "learner-2", 2, "part-2", "B", T0)
            await connection.execute("INSERT INTO outcomes.ledger_session (learner_id, session_id, started_at) VALUES ('learner-1', 'l-1', $1)", T0)
            await connection.execute("INSERT INTO outcomes.learner_lock (learner_id) VALUES ('learner-1')")
            tombstone = await connection.fetchval("SELECT outcomes.purge_learner('learner-1')")
            assert tombstone.startswith("deleted-") and "learner-1" not in tombstone
            assert await connection.fetchval("SELECT count(*) FROM outcomes.event_log WHERE stream LIKE 'assessment:learner-1:%'") == 0
            assert await connection.fetchval("SELECT count(*) FROM outcomes.event_log WHERE stream LIKE 'assessment:learner-2:%'") == 1  # nobody else's
            assert await connection.fetchval("SELECT count(*) FROM outcomes.ledger_session WHERE learner_id = 'learner-1'") == 0
            assert await connection.fetchval("SELECT count(*) FROM outcomes.learner_lock") == 0
            assert [r["payload"] for r in await connection.fetch("SELECT payload->>'learner_id' AS payload FROM outcomes.event_log WHERE scope = 'ops' "
                                                                  "AND type IN ('enrollment.Enrolled', 'enrollment.Withdrawn') ORDER BY seq")] == [
                tombstone, tombstone, "learner-2"]
            kept = await connection.fetchrow("SELECT learner_id, seq, arm, participant_key FROM outcomes.enrollment_state WHERE seq = 1")
            assert (kept["learner_id"], kept["seq"], kept["arm"], kept["participant_key"]) == (tombstone, 1, "A", "part-1")  # number and arm are kept
            assert await refused(connection, "UPDATE outcomes.event_log SET payload = '{}'::jsonb WHERE stream = 'register:r'") == "IntegrityConstraintViolationError"
            assert await refused(connection, "DELETE FROM outcomes.event_log") == "IntegrityConstraintViolationError"  # the purge window closed
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_row_level_security_shows_a_transaction_only_the_learner_it_is_scoped_to_and_the_cohort_rows(pg_database) -> None:
    async def scenario() -> None:
        import asyncpg

        owner = await migrated(pg_database)
        try:
            role = "app_" + uuid.uuid4().hex[:10]  # roles belong to the server, not to a database
            await owner.execute(f"CREATE ROLE {role} LOGIN; GRANT USAGE ON SCHEMA outcomes TO {role}; GRANT ALL ON ALL TABLES IN SCHEMA outcomes TO {role}")
            await owner.execute(LOG, *log_args("protocol:p", 1))
            await owner.execute(LOG, *log_args("register:r", 1, "enrollment.RegisterOpened"))
            await owner.execute(LOG, *log_args("assessment:learner-1:s-1", 1, "assessment.Begun", learner="learner-1"))
            await owner.execute(LOG, *log_args("assessment:learner-2:s-2", 1, "assessment.Begun", learner="learner-2"))
            await owner.execute(ENROLL, "learner-1", 1, "part-1", "A", T0)
            await owner.execute(ENROLL, "learner-2", 2, "part-2", "B", T0)
            await owner.execute("INSERT INTO outcomes.ledger_session (learner_id, session_id) VALUES ('learner-1', 'l-1'), ('learner-2', 'l-2')")
            app = await asyncpg.connect(host=pg_database.socket_dir, user=role, database=pg_database.name)
            try:
                async with app.transaction():
                    await app.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                    assert sorted(r["stream"] for r in await app.fetch("SELECT stream FROM outcomes.event_log")) == ["assessment:learner-1:s-1", "protocol:p"]
                    assert [r["learner_id"] for r in await app.fetch("SELECT learner_id FROM outcomes.enrollment_state")] == ["learner-1"]
                    assert [r["session_id"] for r in await app.fetch("SELECT session_id FROM outcomes.ledger_session")] == ["l-1"]
                    with pytest.raises(asyncpg.PostgresError):
                        async with app.transaction():
                            await app.execute(LOG, *log_args("assessment:learner-2:s-2", 2, "assessment.Ended", learner="learner-2"))
                    with pytest.raises(asyncpg.PostgresError):
                        async with app.transaction():
                            await app.execute(LOG, *log_args("register:r", 2, "enrollment.Enrolled", {"learner_id": "learner-1"}))
                async with app.transaction():
                    await app.execute("SELECT set_config('app.role', 'ops', true)")
                    assert len(await app.fetch("SELECT stream FROM outcomes.event_log")) == 4 and len(await app.fetch("SELECT * FROM outcomes.enrollment_state")) == 2
                assert [r["stream"] for r in await app.fetch("SELECT stream FROM outcomes.event_log")] == ["protocol:p"]  # no scope: the cohort's rows only
                assert await app.fetch("SELECT * FROM outcomes.enrollment_state") == []
            finally:
                await app.close()
        finally:
            await owner.close()

    run(scenario())
