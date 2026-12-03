"""T002: the migration `0001_evaluation.sql` against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is
not installed). It checks what the proofs assume of the database (specs/007-evaluation invariants.md A1): the log is append-only,
the key is the optimistic concurrency, and the triggers refuse what the aggregates refuse: an edit of a frozen version (EVL-I1), a
second verdict or anything after it (EVL-I2), an item after a benchmark's conclusion (EVL-I6), a second review (EVL-I5)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "evaluation" / "adapters" / "migrations" / "0001_evaluation.sql"

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

INSERT = ("INSERT INTO evaluation.events (stream_kind, stream_id, version, event_type, payload, at) "
          "VALUES ($1, $2, $3, $4, $5::jsonb, now())")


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


async def event(connection, kind: str, stream: str, version: int, event_type: str, payload: dict | None = None) -> None:
    await connection.execute(INSERT, kind, stream, version, event_type, json.dumps(payload or {}))


def test_the_migration_is_idempotent_and_creates_the_tables(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(MIGRATION.read_text(encoding="utf-8"))  # a second run changes nothing
            tables = {r["tablename"] for r in await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'evaluation'")}
            assert tables == {"events", "verdicts"}
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I2", "integration")
def test_the_log_has_closed_kinds_short_ids_ordered_versions_and_object_payloads(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "artifact", "suite:mvp:1", 1, "ArtifactDrafted")
            check = "CheckViolationError"
            assert await refused(connection, INSERT, "scenario", "x", 1, "RunCreated", "{}") == check  # a closed list of kinds
            assert await refused(connection, INSERT, "run", "bad id", 1, "RunCreated", "{}") in (check, "CheckViolationError")
            assert await refused(connection, INSERT, "run", "run-1", 0, "RunCreated", "{}") == check
            assert await refused(connection, INSERT, "run", "run-1", 1, "lowercase", "{}") == check
            assert await refused(connection, INSERT, "run", "run-1", 1, "RunCreated", "[]") == check
            assert await refused(connection, INSERT, "artifact", "suite:mvp:1", 1, "ArtifactDrafted", "{}") == "UniqueViolationError"
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I1", "integration")
def test_the_log_is_append_only_for_everyone(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "artifact", "suite:mvp:1", 1, "ArtifactDrafted", {"content": {"a": 1}})
            assert await refused(connection, "UPDATE evaluation.events SET payload = '{}'::jsonb") == "InsufficientPrivilegeError"
            assert await refused(connection, "DELETE FROM evaluation.events") == "InsufficientPrivilegeError"
            assert await connection.fetchval("SELECT count(*) FROM evaluation.events") == 1
        finally:
            await connection.close()

    run(scenario())


def test_a_stream_starts_with_the_creation_event_of_its_kind(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            check = "CheckViolationError"
            for kind, wrong, right in (("artifact", "ArtifactEdited", "ArtifactDrafted"), ("run", "AttemptRecorded", "RunCreated"),
                                       ("review_batch", "ReviewSubmitted", "BatchCreated"), ("benchmark", "ItemRecorded", "BenchmarkDefined"),
                                       ("calibration", "CalibrationsExpired", "CalibrationRecorded")):
                assert await refused(connection, INSERT, kind, f"{kind}-1", 1, wrong, "{}") == check, kind
                await event(connection, kind, f"{kind}-1", 1, right)
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I1", "integration")
def test_a_frozen_version_takes_neither_an_edit_nor_a_second_freeze(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "artifact", "rubric:r:1", 1, "ArtifactDrafted")
            await event(connection, "artifact", "rubric:r:1", 2, "ArtifactEdited")  # a draft is edited freely
            await event(connection, "artifact", "rubric:r:1", 3, "ArtifactFrozen")
            assert await refused(connection, INSERT, "artifact", "rubric:r:1", 4, "ArtifactEdited", "{}") == "CheckViolationError"
            assert await refused(connection, INSERT, "artifact", "rubric:r:1", 4, "ArtifactFrozen", "{}") == "CheckViolationError"
            await event(connection, "artifact", "rubric:r:2", 1, "ArtifactDrafted")  # another version is its own stream
            await event(connection, "artifact", "rubric:r:2", 2, "ArtifactEdited")
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I2", "integration")
def test_nothing_follows_a_runs_verdict_and_a_run_has_one(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "run", "run-1", 1, "RunCreated")
            await event(connection, "run", "run-1", 2, "AttemptRecorded")
            await event(connection, "run", "run-1", 3, "VerdictIssued")
            for number, kind in enumerate(("AttemptRecorded", "ScoresAttached", "SafetySigned", "VerdictIssued"), start=4):
                assert await refused(connection, INSERT, "run", "run-1", number, kind, "{}") == "CheckViolationError", kind
            await event(connection, "run", "run-2", 1, "RunCreated")  # another run is its own stream
            await event(connection, "run", "run-2", 2, "AttemptRecorded")
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I6", "integration")
def test_a_concluded_benchmark_takes_no_item_and_no_second_conclusion_only_its_expiry(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "benchmark", "bench-1", 1, "BenchmarkDefined")
            await event(connection, "benchmark", "bench-1", 2, "ItemRecorded")
            await event(connection, "benchmark", "bench-1", 3, "BenchmarkConcluded")
            for number, kind in enumerate(("ItemRecorded", "BenchmarkConcluded", "BenchmarkDefined"), start=4):
                assert await refused(connection, INSERT, "benchmark", "bench-1", number, kind, "{}") == "CheckViolationError", kind
            await event(connection, "benchmark", "bench-1", 4, "BenchmarkExpired")  # expiry only narrows `validated`
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("EVL-I5", "integration")
def test_a_reviewer_reviews_an_item_once(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await event(connection, "review_batch", "batch-1", 1, "BatchCreated")
            await event(connection, "review_batch", "batch-1", 2, "ReviewSubmitted", {"reviewer": "rev-1", "item_id": "item-1"})
            await event(connection, "review_batch", "batch-1", 3, "ReviewSubmitted", {"reviewer": "rev-2", "item_id": "item-1"})
            await event(connection, "review_batch", "batch-1", 4, "ReviewSubmitted", {"reviewer": "rev-1", "item_id": "item-2"})
            assert await refused(connection, INSERT, "review_batch", "batch-1", 5, "ReviewSubmitted",
                                 json.dumps({"reviewer": "rev-1", "item_id": "item-1"})) == "CheckViolationError"
        finally:
            await connection.close()

    run(scenario())


VERDICT = ("INSERT INTO evaluation.verdicts (run_id, build_digest, result, payload, signature, issued_at) "
           "VALUES ($1, $2, $3, $4::jsonb, $5, now())")


def payload(run_id: str = "run-1", digest: str = "sha256:abc", result: str = "Pass") -> str:
    return json.dumps({"run_id": run_id, "build_digest": digest, "result": result})


@pytest.mark.invariant("EVL-P1", "integration")
def test_a_verdict_is_stored_once_per_run_as_a_signed_immutable_row(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            signature = "a" * 64
            await connection.execute(VERDICT, "run-1", "sha256:abc", "Pass", payload(), signature)
            assert await refused(connection, VERDICT, "run-1", "sha256:abc", "Fail", payload(result="Fail"), signature) == "UniqueViolationError"
            check = "CheckViolationError"
            assert await refused(connection, VERDICT, "run-2", "sha256:abc", "Maybe", payload("run-2", result="Maybe"), signature) == check
            assert await refused(connection, VERDICT, "run-2", "sha256:abc", "Pass", payload("run-2"), "not hex") == check
            assert await refused(connection, VERDICT, "run-2", "sha256:abc", "Pass", payload("run-2"), "A" * 64) == check
            assert await refused(connection, VERDICT, "run-2", "sha256:abc", "Fail", payload("run-2", result="Pass"), signature) == check  # the row says what the payload says
            assert await refused(connection, VERDICT, "run-2", "sha256:other", "Pass", payload("run-2"), signature) == check
            assert await refused(connection, VERDICT, "run-2", "sha256:abc", "Pass", payload("run-3"), signature) == check
            assert await refused(connection, "UPDATE evaluation.verdicts SET result = 'Pass'") == "InsufficientPrivilegeError"
            assert await refused(connection, "DELETE FROM evaluation.verdicts") == "InsufficientPrivilegeError"
        finally:
            await connection.close()

    run(scenario())
