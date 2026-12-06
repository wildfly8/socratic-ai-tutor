"""The outbox relay against a real PostgreSQL 16: `FOR UPDATE SKIP LOCKED`, the state of each handler, dead letters, crashes, two relays,
and a differential check against the store in memory (specs/009-platform T011, FR-PLT-10, PLT-D8). Synthetic rows only."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.adapters.pg_outbox import PgRelayStore, claim_sql
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.relay import Relay, RelayCounts
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow, RetryLater, outbox_ddl
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryRelayStore

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

SOURCE = OutboxSource("tutoring.outbox")
EVIDENCE, LIFECYCLE = "tutoring.evidence", "tutoring.lifecycle"
CANARY = "xylophone canary 93"


def run(coroutine):
    return asyncio.run(coroutine)


class Handler:
    def __init__(self, failures: int = 0, error: BaseException | None = None, pause: float = 0.0) -> None:
        self.rows: list[OutboxRow] = []
        self.failures, self.pause = failures, pause
        self.error = error or RuntimeError("away")

    async def handle(self, row: OutboxRow) -> None:
        self.rows.append(row)
        if self.pause:
            await asyncio.sleep(self.pause)
        if self.failures > 0:
            self.failures -= 1
            raise self.error


class Crash(BaseException):
    pass


async def prepared(pg_database: Any) -> Any:
    """A database with the platform's tables and a `tutoring` schema holding the standard outbox table."""
    connection = await pg_database.connect()
    platform = [f for f in discover()[0] if f.context == "platform"]
    await migrate(platform, PgMigrationStore(connection))
    await connection.execute("CREATE SCHEMA tutoring")
    await connection.execute(outbox_ddl("tutoring"))
    return connection


async def produce(connection: Any, topic: str, payload: str) -> int:
    async with connection.transaction():
        return int(await connection.fetchval("INSERT INTO tutoring.outbox (topic, payload) VALUES ($1, $2::jsonb) RETURNING row_id", topic, payload))


def relay_for(pg_database: Any, clock: ManualClock, **options: Any) -> Relay:
    return Relay(PgRelayStore(pg_database.connect), clock, **options)


@pytest.mark.invariant("PLT-P1", "integration")
def test_rows_written_in_a_transaction_reach_every_handler_of_their_topic_once_and_the_row_is_marked_done(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            relay = relay_for(pg_database, ManualClock())
            evidence, portal, metrics = Handler(), Handler(), Handler()
            relay.register(SOURCE, EVIDENCE, "progress.evidence", evidence)
            relay.register(SOURCE, LIFECYCLE, "family.portal", portal)
            relay.register(SOURCE, LIFECYCLE, "outcomes.metrics", metrics)
            first = await produce(connection, EVIDENCE, '{"event_id": "evt-1", "text": "я ем яблоко", "n": 1}')
            second = await produce(connection, LIFECYCLE, '{"event_id": "evt-2"}')
            await produce(connection, "tutoring.safety", '{"event_id": "evt-3"}')  # no handler
            assert await relay.run_once() == RelayCounts(rows=2, delivered=3, retried=0, dead=0, finished=2)
            assert evidence.rows[0].payload == {"event_id": "evt-1", "text": "я ем яблоко", "n": 1}  # decoded JSON, non-ASCII text intact
            assert (evidence.rows[0].source, evidence.rows[0].row_id, evidence.rows[0].topic, evidence.rows[0].attempt) == ("tutoring.outbox", str(first), EVIDENCE, 1)
            assert evidence.rows[0].created_at is not None and evidence.rows[0].created_at.tzinfo is not None
            assert [r.row_id for r in portal.rows] == [str(second)] == [r.row_id for r in metrics.rows]
            done = await connection.fetch("SELECT row_id, done_at IS NOT NULL AS done FROM tutoring.outbox ORDER BY row_id")
            assert [(r["row_id"], r["done"]) for r in done] == [(first, True), (second, True), (second + 1, False)]
            states = await connection.fetch("SELECT handler, status, attempts, last_code FROM public.outbox_deliveries ORDER BY handler")
            assert [(r["handler"], r["status"], r["attempts"], r["last_code"]) for r in states] == [
                ("family.portal", "delivered", 1, None), ("outcomes.metrics", "delivered", 1, None), ("progress.evidence", "delivered", 1, None)]
            assert await relay.run_once() == RelayCounts() and len(evidence.rows) == 1
        finally:
            await connection.close()

    run(scenario())


def test_a_failed_handler_waits_in_the_database_and_is_tried_again_when_its_time_comes(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            relay = relay_for(pg_database, clock)
            steady, flaky = Handler(), Handler(failures=1)
            relay.register(SOURCE, LIFECYCLE, "family.portal", steady)
            relay.register(SOURCE, LIFECYCLE, "outcomes.metrics", flaky)
            row = await produce(connection, LIFECYCLE, '{"n": 1}')
            assert await relay.run_once() == RelayCounts(rows=1, delivered=1, retried=1, dead=0, finished=0)
            waiting = await connection.fetchrow("SELECT status, attempts, next_attempt_at, last_code FROM public.outbox_deliveries WHERE handler = 'outcomes.metrics'")
            assert (waiting["status"], waiting["attempts"], waiting["last_code"]) == ("pending", 1, "error:runtimeerror")
            assert waiting["next_attempt_at"] == clock.now() + timedelta(seconds=2)
            assert await connection.fetchval("SELECT done_at IS NULL FROM tutoring.outbox WHERE row_id = $1", row)
            clock.advance(1.0)
            assert await relay.run_once() == RelayCounts()
            clock.advance(1.0)
            assert await relay.run_once() == RelayCounts(rows=1, delivered=1, finished=1)
            assert [r.attempt for r in flaky.rows] == [1, 2] and len(steady.rows) == 1
            assert not await connection.fetchval("SELECT done_at IS NULL FROM tutoring.outbox WHERE row_id = $1", row)
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_a_delivery_that_is_given_up_on_is_a_dead_letter_with_a_code_and_no_payload(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            relay = relay_for(pg_database, clock, policy=RetryPolicy(max_attempts=2, base_delay_s=1.0))
            relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler(failures=9, error=ValueError(f"the learner said {CANARY}")))
            relay.register(SOURCE, EVIDENCE, "safety.audit", Handler(failures=1, error=GiveUp("unknown_schema")))
            row = await produce(connection, EVIDENCE, f'{{"text": "{CANARY}"}}')
            await relay.run_once()
            clock.advance(1.0)
            await relay.run_once()
            dead = await connection.fetch("SELECT source, row_id, handler, topic, attempts, code FROM public.outbox_dead_letters ORDER BY handler")
            assert [tuple(r.values()) for r in dead] == [
                ("tutoring.outbox", str(row), "progress.evidence", EVIDENCE, 2, "error:valueerror"),
                ("tutoring.outbox", str(row), "safety.audit", EVIDENCE, 1, "unknown_schema")]
            dump = str(await connection.fetch("SELECT * FROM public.outbox_dead_letters")) + str(await connection.fetch("SELECT * FROM public.outbox_deliveries"))
            assert CANARY not in dump  # codes and counts only: neither the exception's message nor the payload reached the relay's tables
            assert not await connection.fetchval("SELECT done_at IS NULL FROM tutoring.outbox WHERE row_id = $1", row)  # finished: nothing is left to try
        finally:
            await connection.close()

    run(scenario())


def test_a_handler_may_ask_for_a_longer_wait_and_a_row_that_is_not_json_is_a_dead_letter(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        await connection.execute("CREATE SCHEMA legacy")
        await connection.execute("CREATE TABLE legacy.events (event_id text PRIMARY KEY, topic text NOT NULL, payload text NOT NULL, published_at timestamptz)")
        try:
            clock = ManualClock()
            relay = relay_for(pg_database, clock)
            legacy = OutboxSource("legacy.events", id_column="event_id", done_column="published_at", created_column=None)
            handler = Handler(failures=1, error=RetryLater("lock_timeout", delay_s=60.0))
            relay.register(legacy, EVIDENCE, "progress.evidence", handler)
            await connection.execute("INSERT INTO legacy.events VALUES ('0192-aaaa', $1, '{\"n\": 1}'), ('0192-bbbb', $1, 'not json at all')", EVIDENCE)
            assert await relay.run_once() == RelayCounts(rows=2, delivered=0, retried=1, dead=1, finished=1)
            waiting = await connection.fetchrow("SELECT row_id, next_attempt_at FROM public.outbox_deliveries WHERE status = 'pending'")
            assert waiting["row_id"] == "0192-aaaa" and waiting["next_attempt_at"] == clock.now() + timedelta(seconds=60)
            assert await connection.fetchval("SELECT code FROM public.outbox_dead_letters") == "malformed_payload"
            assert handler.rows[0].created_at is None and handler.rows[0].row_id == "0192-aaaa"
            clock.advance(60.0)
            assert await relay.run_once() == RelayCounts(rows=1, delivered=1, finished=1)
            assert await connection.fetchval("SELECT count(*) FROM legacy.events WHERE published_at IS NULL") == 0
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_a_crash_inside_a_claim_rolls_everything_back_and_the_row_is_delivered_again(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            relay = relay_for(pg_database, ManualClock())
            first, second = Handler(), Handler(failures=1, error=Crash())
            relay.register(SOURCE, EVIDENCE, "progress.evidence", first)
            relay.register(SOURCE, EVIDENCE, "safety.audit", second)
            row = await produce(connection, EVIDENCE, '{"n": 1}')
            with pytest.raises(Crash):
                await relay.run_once()
            assert await connection.fetchval("SELECT count(*) FROM public.outbox_deliveries") == 0  # the first handler's delivery was rolled back
            assert await connection.fetchval("SELECT done_at IS NULL FROM tutoring.outbox WHERE row_id = $1", row)
            assert await relay.run_once() == RelayCounts(rows=1, delivered=2, finished=1)
            assert len(first.rows) == 2  # at least once
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_a_row_another_transaction_holds_is_skipped_not_waited_for(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        holder = await pg_database.connect()
        try:
            relay = relay_for(pg_database, ManualClock())
            handler = Handler()
            relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
            first = await produce(connection, EVIDENCE, '{"n": 1}')
            second = await produce(connection, EVIDENCE, '{"n": 2}')
            async with holder.transaction():
                await holder.fetchrow("SELECT * FROM tutoring.outbox WHERE row_id = $1 FOR UPDATE", first)
                assert await asyncio.wait_for(relay.run_once(), 5) == RelayCounts(rows=1, delivered=1, finished=1)
                assert [r.row_id for r in handler.rows] == [str(second)]
            assert await relay.run_once() == RelayCounts(rows=1, delivered=1, finished=1)
            assert [r.row_id for r in handler.rows] == [str(second), str(first)]
        finally:
            await holder.close()
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_two_relays_on_two_connections_deliver_every_row_exactly_once(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            handler = Handler(pause=0.005)
            relays = [relay_for(pg_database, ManualClock()) for _ in range(2)]
            for relay in relays:
                relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
            ids = [await produce(connection, EVIDENCE, f'{{"n": {n}}}') for n in range(16)]
            first, second = await asyncio.gather(*(relay.run_once() for relay in relays))
            assert first.rows + second.rows == 16 and first.rows > 0 and second.rows > 0
            assert sorted(int(r.row_id) for r in handler.rows) == ids  # each row once, none twice
            assert await connection.fetchval("SELECT count(*) FROM tutoring.outbox WHERE done_at IS NULL") == 0
        finally:
            await connection.close()

    run(scenario())


def test_the_family_outbox_of_the_real_migration_is_read_like_any_other(pg_database) -> None:
    files = [f for f in discover()[0] if f.context in ("platform", "family")]

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await migrate(files, PgMigrationStore(connection))
            relay = relay_for(pg_database, ManualClock())
            handler = Handler()
            relay.register(OutboxSource("family.outbox"), "family.consent", "tutoring.revocation", handler)
            await connection.execute("INSERT INTO family.outbox (topic, payload) VALUES ('family.consent', '{\"learner_id\": \"learner-1\", \"epoch\": 2}'::jsonb)")
            assert await relay.run_once() == RelayCounts(rows=1, delivered=1, finished=1)
            assert handler.rows[0].payload == {"learner_id": "learner-1", "epoch": 2}
            assert await connection.fetchval("SELECT done_at IS NOT NULL FROM family.outbox")
        finally:
            await connection.close()

    run(scenario())


def test_the_claim_query_takes_the_oldest_row_with_a_due_handler_of_a_registered_topic() -> None:
    sql = claim_sql(SOURCE)
    assert "FOR UPDATE OF o SKIP LOCKED" in sql and "ORDER BY o.row_id" in sql and "LIMIT 1" in sql and "o.done_at IS NULL" in sql
    legacy = claim_sql(OutboxSource("legacy.events", id_column="event_id", done_column="published_at", created_column=None))
    assert "NULL::timestamptz AS created_at" in legacy and "o.event_id::text" in legacy and "o.published_at IS NULL" in legacy


def test_the_store_and_the_store_in_memory_agree(pg_database) -> None:
    """The same script on both stores: the in-memory double that the unit tests rely on behaves like PostgreSQL."""

    def script(handlers: tuple[Handler, Handler]) -> list[tuple[int, int, int, int]]:
        return [(len(handlers[0].rows), len(handlers[1].rows), handlers[1].rows[-1].attempt, len({r.row_id for r in handlers[1].rows}))]

    async def play(relay: Relay, add: Any, clock: ManualClock) -> tuple[tuple[Handler, Handler], list[RelayCounts]]:
        steady, flaky = Handler(), Handler(failures=99)
        relay.register(SOURCE, LIFECYCLE, "family.portal", steady)
        relay.register(SOURCE, LIFECYCLE, "outcomes.metrics", flaky)
        await add()
        outcomes = []
        for step in (0.0, 1.0, 1.0, 2.0, 4.0, 8.0, 0.0):
            clock.advance(step)
            outcomes.append(await relay.run_once())
        return (steady, flaky), outcomes

    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            pg_clock, memory_clock = ManualClock(), ManualClock()
            memory = MemoryRelayStore()

            async def add_pg() -> None:
                for n in range(2):
                    await produce(connection, LIFECYCLE, f'{{"n": {n}}}')

            async def add_memory() -> None:
                for n in range(2):
                    memory.add("tutoring.outbox", LIFECYCLE, {"n": n})

            pg_handlers, pg_outcomes = await play(relay_for(pg_database, pg_clock, policy=RetryPolicy(max_attempts=3)), add_pg, pg_clock)
            memory_handlers, memory_outcomes = await play(Relay(memory, memory_clock, policy=RetryPolicy(max_attempts=3)), add_memory, memory_clock)
            assert pg_outcomes == memory_outcomes and script(pg_handlers) == script(memory_handlers)
            assert [r.attempt for r in pg_handlers[1].rows] == [r.attempt for r in memory_handlers[1].rows]
            pg_dead = await connection.fetch("SELECT row_id, handler, attempts, code FROM public.outbox_dead_letters ORDER BY row_id")
            assert [(r["row_id"], r["handler"], r["attempts"], r["code"]) for r in pg_dead] == [(d[1], d[2], d[4], d[5]) for d in memory.dead_letters]
            assert len(pg_dead) == 2 and {r["attempts"] for r in pg_dead} == {3}  # both rows ended as dead letters of the flaky handler
        finally:
            await connection.close()

    run(scenario())
