"""The PostgreSQL stores under the use cases (specs/007-evaluation T002, EVL-I1, EVL-I2): the proofs assume an append-only log with
optimistic concurrency, and this is where that is shown against a real server. Skipped where PostgreSQL 16 is not installed; the
mutation runs use the in-memory store."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from datetime import timedelta

import asyncpg
import pytest

from socratic_ai_tutor.evaluation.adapters.pg_evaluation import PgEventStore, PgVerdictStore
from socratic_ai_tutor.evaluation.application.ports import StreamId, VerdictConflict, VersionConflict
from socratic_ai_tutor.evaluation.application.runs import (
    attach_scores,
    create_run,
    draft_artifact,
    edit_artifact,
    freeze_artifact,
    issue_verdict,
    load_artifact,
    load_run,
    record_attempt,
    sign_safety,
)
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.release import HmacSha256Scheme, SignedVerdict
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.evaluation.test_migration import MIGRATION
from tests.unit.evaluation.builders import DIGEST, NOW, educator_scores, judge_content, live_suite, make_verdict, result, rubric_content

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

SUITE = ArtifactRef(ArtifactKind.SUITE, "mvp", 1)
RUBRIC = ArtifactRef(ArtifactKind.RUBRIC, "rubric", 1)
JUDGE = ArtifactRef(ArtifactKind.JUDGE_CONFIG, "judge-1", 1)


def run(coroutine):
    return asyncio.run(coroutine)


class World:
    """A migrated database and the stores over it; every store operation opens its own connection, as the service does."""

    def __init__(self, pg_database) -> None:
        self.database = pg_database
        self.events = PgEventStore(self.connect)
        self.verdicts = PgVerdictStore(self.connect)

    async def connect(self) -> asyncpg.Connection:
        return await self.database.connect()

    async def migrate(self) -> World:
        connection = await self.connect()
        try:
            await connection.execute(MIGRATION.read_text(encoding="utf-8"))
        finally:
            await connection.close()
        return self

    async def sql(self, statement: str, *args):
        connection = await self.connect()
        try:
            return await connection.fetch(statement, *args)
        finally:
            await connection.close()


async def seed(store: PgEventStore, judge: bool = False) -> None:
    for ref, content in ((SUITE, live_suite(runs=20)), (RUBRIC, rubric_content()), (JUDGE, judge_content(1))):
        if ref is JUDGE and not judge:
            continue
        assert not isinstance(await draft_artifact(store, ref, content, NOW), Rejection)


@pytest.mark.invariant("EVL-I1", "integration")
def test_the_pinned_hashes_equal_the_stored_contents_after_a_round_trip(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        await seed(world.events, judge=True)
        created = await create_run(world.events, "run-1", DIGEST, SUITE, RUBRIC, [JUDGE], NOW)
        assert not isinstance(created, Rejection), created
        fresh = PgEventStore(world.connect)  # a new process: nothing cached
        reloaded = await load_run(fresh, "run-1")
        assert reloaded == created
        for ref, pin in ((SUITE, reloaded.pins.suite), (RUBRIC, reloaded.pins.rubric), (JUDGE, reloaded.pins.judges[0])):
            artifact = await load_artifact(fresh, ref)
            assert artifact.status is ArtifactStatus.FROZEN
            assert pin.hash == artifact.frozen_hash == sha256_hex(artifact.content)
            (row,) = await world.sql(
                "SELECT payload::text AS p FROM evaluation.events WHERE stream_kind = 'artifact' AND stream_id = $1 AND event_type = 'ArtifactDrafted'",
                ref.stream_id)
            stored = json.loads(row["p"])["content"]  # the content as PostgreSQL's jsonb keeps it
            assert sha256_hex(json.dumps(stored, sort_keys=True, separators=(",", ":"), ensure_ascii=False)) == pin.hash

    run(scenario())


@pytest.mark.invariant("EVL-I1", "integration")
def test_an_edit_after_the_freeze_is_refused_by_the_use_case_and_by_the_database(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        await seed(world.events)
        await freeze_artifact(world.events, RUBRIC, NOW)
        assert await edit_artifact(world.events, RUBRIC, {"changed": 1}, NOW) == Rejection("frozen", "a frozen version is never edited; fork a new draft")
        events, version = await world.events.load(StreamId("artifact", RUBRIC.stream_id))
        with pytest.raises(asyncpg.CheckViolationError):  # a writer that bypasses the aggregate meets the trigger
            await world.events.append(StreamId("artifact", RUBRIC.stream_id), version, [Event("ArtifactEdited", {"content": {"x": 1}})], NOW)
        assert (await world.events.load(StreamId("artifact", RUBRIC.stream_id)))[0] == events

    run(scenario())


def test_the_store_loads_what_was_appended_in_order_and_refuses_a_stale_version(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        stream = StreamId("run", "run-1")
        assert await world.events.load(stream) == ((), 0)
        first, second = Event("RunCreated", {"n": 1}), Event("AttemptRecorded", {"n": 2, "text": "naïve café – ünïcode"})
        await world.events.append(stream, 0, [first], NOW)
        await world.events.append(stream, 1, [second, Event("AttemptRecorded", {"n": 3})], NOW)
        events, version = await world.events.load(stream)
        assert version == 3 and events[:2] == (first, second) and events[2].data == {"n": 3}
        with pytest.raises(VersionConflict):
            await world.events.append(stream, 1, [Event("AttemptRecorded", {})], NOW)  # decided on version 1, the stream is at 3
        with pytest.raises(VersionConflict):
            await world.events.append(stream, 7, [Event("AttemptRecorded", {})], NOW)  # a gap is never written
        assert (await world.events.load(stream))[1] == 3
        with pytest.raises(ValueError, match="^a stream has a known kind$"):
            await world.events.append(StreamId("nonsense", "x"), 0, [first], NOW)
        await world.events.append(StreamId("artifact", "suite:mvp:1"), 0, [Event("ArtifactDrafted", {})], NOW)
        assert await world.events.stream_ids("run") == ("run-1",) and await world.events.stream_ids("artifact") == ("suite:mvp:1",)
        assert await world.events.stream_ids("benchmark") == ()

    run(scenario())


def test_two_writers_that_decided_on_the_same_version_cannot_both_append(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        stream = StreamId("run", "run-1")
        await world.events.append(stream, 0, [Event("RunCreated", {})], NOW)
        outcomes = await asyncio.gather(*[world.events.append(stream, 1, [Event("AttemptRecorded", {"writer": n})], NOW) for n in range(6)],
                                        return_exceptions=True)
        assert [type(o) for o in outcomes].count(type(None)) == 1
        assert all(isinstance(o, VersionConflict) for o in outcomes if o is not None)
        assert (await world.events.load(stream))[1] == 2

    run(scenario())


class Barrier(PgEventStore):
    """A store whose appends wait until two writers have both read, so that the race is not left to the scheduler."""

    def __init__(self, connect) -> None:
        super().__init__(connect)
        self.racing, self.arrived, self.gate = False, 0, asyncio.Event()

    async def append(self, stream, expected_version, events, at):
        if self.racing and stream.kind == "run":
            self.arrived += 1
            if self.arrived >= 2:
                self.gate.set()
            await self.gate.wait()
        await super().append(stream, expected_version, events, at)


@pytest.mark.invariant("EVL-I2", "integration")
def test_a_run_is_created_attempted_and_decided_and_a_concurrent_second_verdict_loses(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        store = Barrier(world.connect)
        await seed(store)
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [], NOW)
        for cell in sorted(created.cells):
            ref = f"sess-{cell.index}" if cell.tier == "T2" else ""
            assert not isinstance(await record_attempt(store, "run-1", cell, result(transcript=ref), NOW), Rejection)
        await attach_scores(store, "run-1", educator_scores(await load_run(store, "run-1")), NOW)
        await sign_safety(store, "run-1", "reviewer-1", NOW)
        store.racing = True
        first, second = await asyncio.gather(issue_verdict(store, "run-1", NOW), issue_verdict(store, "run-1", NOW + timedelta(hours=1)))
        store.racing = False
        winner, loser = sorted([first, second], key=lambda o: isinstance(o, Rejection))
        assert winner.verdict == "Pass" and loser == Rejection("verdict_issued", "a verdict is final; nothing is recorded after it")
        rows = await world.sql("SELECT count(*) AS n FROM evaluation.events WHERE stream_id = 'run-1' AND event_type = 'VerdictIssued'")
        assert rows[0]["n"] == 1
        reloaded = await load_run(PgEventStore(world.connect), "run-1")
        assert reloaded.verdict == "Pass" and reloaded.verdict_at == winner.verdict_at
        assert await record_attempt(store, "run-1", sorted(created.cells)[0], result(False), NOW) == Rejection(
            "verdict_issued", "a verdict is final; nothing is recorded after it")

    run(scenario())


@pytest.mark.invariant("EVL-P1", "integration")
def test_a_verdict_is_published_once_per_run_and_read_by_the_exact_digest(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        scheme = HmacSha256Scheme(secrets.token_bytes(32))  # a throwaway key
        other = "sha256:" + "e" * 64
        mine = SignedVerdict.sign(make_verdict(DIGEST, "Pass", "run-1", NOW), scheme)
        later = SignedVerdict.sign(make_verdict(DIGEST, "Fail", "run-2", NOW + timedelta(hours=1)), scheme)
        elsewhere = SignedVerdict.sign(make_verdict(other, "Pass", "run-3", NOW), scheme)
        for signed in (mine, later, elsewhere):
            await world.verdicts.publish(signed)
        await world.verdicts.publish(mine)  # the same verdict again: nothing happens
        assert await world.verdicts.for_digest(DIGEST) == (mine, later)
        assert await world.verdicts.for_digest(other) == (elsewhere,)
        assert await world.verdicts.for_digest("sha256:" + "0" * 64) == ()
        assert all(sv.verifies(scheme) for sv in await world.verdicts.for_digest(DIGEST))
        flipped = SignedVerdict(make_verdict(DIGEST, "Fail", "run-1", NOW), mine.signature)
        with pytest.raises(VerdictConflict, match="^a run has one verdict$"):
            await world.verdicts.publish(flipped)
        with pytest.raises(VerdictConflict):
            await world.verdicts.publish(SignedVerdict(mine.verdict, "b" * 64))
        assert await world.verdicts.for_digest(DIGEST) == (mine, later)

    run(scenario())
