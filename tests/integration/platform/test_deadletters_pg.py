"""The dead letters of the outbox relay against a real PostgreSQL 16: what is dead now, putting a delivery back under the relay's own locks, and
the operator's command (specs/009-platform T044, FR-PLT-10, PLT-D20). Synthetic rows only."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters import outbox_admin as cli
from socratic_ai_tutor.platform.adapters.pg_deadletters import PgDeadLetters
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.adapters.pg_outbox import PgRelayStore
from socratic_ai_tutor.platform.application.deadletters import Requeued, Selection, dead_letters, requeue
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow, outbox_ddl
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryDeadLetters, MemoryRelayStore

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

SOURCE = OutboxSource("tutoring.outbox")
EVIDENCE = "tutoring.evidence"
CANARY = "xylophone canary 93"
POLICY = RetryPolicy(max_attempts=3, base_delay_s=1.0)


def run(coroutine):
    return asyncio.run(coroutine)


class Handler:
    def __init__(self, broken: bool = True) -> None:
        self.broken, self.attempts = broken, []

    async def handle(self, row: OutboxRow) -> None:
        self.attempts.append(row.attempt)
        if self.broken:
            raise GiveUp("cannot_apply")


async def prepared(pg_database: Any) -> Any:
    connection = await pg_database.connect()
    await migrate([f for f in discover()[0] if f.context == "platform"], PgMigrationStore(connection))
    await connection.execute("CREATE SCHEMA tutoring")
    await connection.execute(outbox_ddl("tutoring"))
    return connection


async def produce(connection: Any, payload: str = '{"n": 1}', topic: str = EVIDENCE) -> int:
    async with connection.transaction():
        return int(await connection.fetchval("INSERT INTO tutoring.outbox (topic, payload) VALUES ($1, $2::jsonb) RETURNING row_id", topic, payload))


def relay_for(pg_database: Any, clock: ManualClock, handlers: dict[str, Handler], source: OutboxSource = SOURCE) -> Relay:
    relay = Relay(PgRelayStore(pg_database.connect), clock, policy=POLICY)
    for name, handler in handlers.items():
        relay.register(source, EVIDENCE, name, handler)
    return relay


def test_a_delivery_that_died_is_listed_put_back_and_delivered_and_the_history_keeps_the_burial(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            broken, steady = Handler(), Handler(broken=False)
            relay = relay_for(pg_database, clock, {"progress.evidence": broken, "family.portal": steady})
            row = await produce(connection, f'{{"text": "{CANARY}"}}')
            await relay.run_once()
            store = PgDeadLetters(connection)
            listed = await dead_letters(store)
            assert [(d.source, d.row_id, d.handler, d.topic, d.attempts, d.code) for d in listed] == [
                ("tutoring.outbox", str(row), "progress.evidence", EVIDENCE, 1, "cannot_apply")]
            assert listed[0].dead_at.tzinfo is not None and abs((listed[0].dead_at - clock.now()).total_seconds()) < 1
            assert await dead_letters(store, "family.outbox") == [] and len(await dead_letters(store, "tutoring.outbox")) == 1
            assert await connection.fetchval("SELECT done_at IS NOT NULL FROM tutoring.outbox WHERE row_id = $1", row)  # done: given up on
            broken.broken = False
            assert await requeue(store, clock, Selection("tutoring.outbox", row_id=str(row))) == Requeued(1, 0)
            state = await connection.fetchrow("SELECT status, attempts, next_attempt_at, last_code FROM public.outbox_deliveries WHERE handler = 'progress.evidence'")
            assert (state["status"], state["attempts"], state["next_attempt_at"], state["last_code"]) == ("pending", 1, clock.now(), "cannot_apply")
            assert await connection.fetchval("SELECT done_at IS NULL FROM tutoring.outbox WHERE row_id = $1", row)  # open again
            await relay.run_once()
            assert broken.attempts == [1, 2] and steady.attempts == [1]  # a redelivery, and only of the one that died
            assert await dead_letters(store) == []
            assert await connection.fetchval("SELECT done_at IS NOT NULL FROM tutoring.outbox WHERE row_id = $1", row)
            assert await connection.fetchval("SELECT count(*) FROM public.outbox_dead_letters") == 1  # the history stays
            assert await requeue(store, clock, Selection("tutoring.outbox", everything=True)) == Requeued(0, 0)
        finally:
            await connection.close()

    run(scenario())


def test_one_that_dies_again_is_listed_once_with_its_latest_burial_and_a_requeue_can_name_a_handler_or_everything(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            first, second = Handler(), Handler()
            relay = relay_for(pg_database, clock, {"progress.evidence": first, "family.portal": second})
            row, other = await produce(connection), await produce(connection)
            await relay.run_once()
            store = PgDeadLetters(connection)
            assert len(await dead_letters(store)) == 4
            assert await requeue(store, clock, Selection("tutoring.outbox", row_id=str(row), handler="family.portal")) == Requeued(1, 0)
            await relay.run_once()  # still broken: buried again, a second row in the history
            after = await dead_letters(store)
            assert len(after) == 4 and await connection.fetchval("SELECT count(*) FROM public.outbox_dead_letters") == 5
            again = next(d for d in after if (d.row_id, d.handler) == (str(row), "family.portal"))
            assert again.id == await connection.fetchval("SELECT max(id) FROM public.outbox_dead_letters")
            assert await requeue(store, clock, Selection("tutoring.outbox", everything=True)) == Requeued(4, 0)
            assert {d.row_id for d in await dead_letters(store)} == set() and other != row
        finally:
            await connection.close()

    run(scenario())


def test_the_same_scenario_on_the_store_in_memory_and_in_postgresql_lists_and_puts_back_the_same_deliveries(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            pg_handlers = {"progress.evidence": Handler(), "family.portal": Handler(broken=False)}
            pg_relay = relay_for(pg_database, clock, pg_handlers)
            memory, memory_clock = MemoryRelayStore(), ManualClock()
            memory_handlers = {"progress.evidence": Handler(), "family.portal": Handler(broken=False)}
            memory_relay = Relay(memory, memory_clock, policy=POLICY)
            for name, handler in memory_handlers.items():
                memory_relay.register(SOURCE, EVIDENCE, name, handler)
            for _ in range(3):
                await produce(connection)
                memory.add("tutoring.outbox", EVIDENCE, {"n": 1})
            await pg_relay.run_once()
            await memory_relay.run_once()
            pg_store, memory_store = PgDeadLetters(connection), MemoryDeadLetters(memory)

            def shape(letters):
                return [(d.source, d.row_id, d.handler, d.topic, d.attempts, d.code) for d in letters]

            assert shape(await dead_letters(pg_store)) == shape(await dead_letters(memory_store)) and len(await dead_letters(pg_store)) == 3
            selection = Selection("tutoring.outbox", row_id="2")
            assert await requeue(pg_store, clock, selection) == await requeue(memory_store, memory_clock, selection) == Requeued(1, 0)
            for handlers in (pg_handlers, memory_handlers):
                handlers["progress.evidence"].broken = False
            await pg_relay.run_once()
            await memory_relay.run_once()
            assert pg_handlers["progress.evidence"].attempts == memory_handlers["progress.evidence"].attempts == [1, 1, 1, 2]
            assert shape(await dead_letters(pg_store)) == shape(await dead_letters(memory_store)) and len(await dead_letters(pg_store)) == 2
        finally:
            await connection.close()

    run(scenario())


def test_a_row_that_was_purged_is_not_put_back_and_its_delivery_stays_dead(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            clock = ManualClock()
            relay = relay_for(pg_database, clock, {"progress.evidence": Handler()})
            row = await produce(connection)
            await relay.run_once()
            await connection.execute("DELETE FROM tutoring.outbox WHERE row_id = $1", row)
            store = PgDeadLetters(connection)
            assert await requeue(store, clock, Selection("tutoring.outbox", everything=True)) == Requeued(0, 1)
            assert await connection.fetchval("SELECT status FROM public.outbox_deliveries") == "dead" and len(await dead_letters(store)) == 1
        finally:
            await connection.close()

    run(scenario())


def test_putting_back_waits_for_a_relay_that_holds_the_row_and_the_two_cannot_deadlock(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        relay_connection = await pg_database.connect()
        try:
            clock = ManualClock()
            relay = relay_for(pg_database, clock, {"progress.evidence": Handler()})
            row = await produce(connection)
            await relay.run_once()
            store = PgDeadLetters(connection)
            transaction = relay_connection.transaction()
            await transaction.start()  # the relay's claim of the row, as it takes it: the context's row first
            await relay_connection.fetchval("SELECT 1 FROM tutoring.outbox WHERE row_id = $1 FOR UPDATE", row)
            task = asyncio.create_task(requeue(store, clock, Selection("tutoring.outbox", row_id=str(row))))
            await asyncio.sleep(0.6)
            assert not task.done()  # it waits for the row
            await relay_connection.execute("UPDATE public.outbox_deliveries SET updated_at = updated_at")  # then the relay writes its state
            await transaction.commit()
            assert await asyncio.wait_for(task, 10) == Requeued(1, 0)
        finally:
            await relay_connection.close()
            await connection.close()

    run(scenario())


def test_a_table_that_names_its_columns_differently_is_put_back_through_its_own_columns(pg_database) -> None:
    async def scenario() -> None:
        connection = await prepared(pg_database)
        try:
            await connection.execute("CREATE SCHEMA legacy")
            await connection.execute(
                "CREATE TABLE legacy.events (event_id bigserial PRIMARY KEY, topic text NOT NULL, payload jsonb NOT NULL, published_at timestamptz)")
            await connection.execute("INSERT INTO legacy.events (topic, payload) VALUES ($1, '{}')", EVIDENCE)
            legacy = OutboxSource("legacy.events", id_column="event_id", done_column="published_at", created_column=None)
            clock = ManualClock()
            relay = relay_for(pg_database, clock, {"progress.evidence": Handler()}, legacy)
            await relay.run_once()
            assert await connection.fetchval("SELECT published_at IS NOT NULL FROM legacy.events")
            store = PgDeadLetters(connection, {"legacy.events": legacy})
            assert await requeue(store, clock, Selection("legacy.events", everything=True)) == Requeued(1, 0)
            assert await connection.fetchval("SELECT published_at IS NULL FROM legacy.events")
        finally:
            await connection.close()

    run(scenario())


# --- the command ---------------------------------------------------------------------------------------------------------------------


def test_the_command_lists_what_is_dead_in_pacific_time_without_a_payload_and_puts_it_back(pg_database, capsys) -> None:
    async def setup() -> int:
        connection = await prepared(pg_database)
        try:
            relay = relay_for(pg_database, ManualClock(datetime(2027, 1, 18, 3, 0, tzinfo=UTC)), {"progress.evidence": Handler()})
            row = await produce(connection, f'{{"text": "{CANARY}"}}')
            await relay.run_once()
            return row
        finally:
            await connection.close()

    row = run(setup())
    environ = {cli.ENV: pg_database.dsn}
    clock = ManualClock(datetime(2027, 1, 18, 4, 0, tzinfo=UTC))
    assert cli.main(["dead"], environ, clock) == 0
    out = capsys.readouterr().out
    assert out.strip().endswith("(2027-01-17 19:00 PST)") and f"row {row} handler progress.evidence topic {EVIDENCE} after 1 attempt(s): cannot_apply" in out
    assert CANARY not in out and pg_database.dsn not in out and "UTC" not in out
    assert cli.main(["dead", "--source", "family.outbox"], environ, clock) == 0 and capsys.readouterr().out == "no dead letters\n"
    assert cli.main(["requeue", "--source", "tutoring.outbox", "--row", str(row + 1)], environ, clock) == 1
    assert capsys.readouterr().out == "put back 0 delivery(ies)\n"
    assert cli.main(["requeue", "--source", "tutoring.outbox", "--row", str(row), "--handler", "family.portal"], environ, clock) == 1
    capsys.readouterr()
    assert cli.main(["requeue", "--source", "tutoring.outbox", "--row", str(row)], environ, clock) == 0
    assert capsys.readouterr().out == "put back 1 delivery(ies)\n"
    assert cli.main(["requeue", "--source", "tutoring.outbox", "--all"], environ, clock) == 1  # it is pending now, nothing is dead
    capsys.readouterr()
    assert cli.main(["dead"], environ, clock) == 0 and capsys.readouterr().out == "no dead letters\n"


def test_the_command_refuses_a_request_that_names_nothing_says_when_it_cannot_run_and_never_prints_the_address(pg_database, capsys) -> None:
    environ = {cli.ENV: pg_database.dsn}
    assert cli.main(["dead"], {}) == 2 and capsys.readouterr().out == "SOCRATIC_AI_TUTOR_DATABASE_URL is not set\n"
    assert cli.main(["requeue", "--source", "tutoring.outbox"], environ) == 2
    assert capsys.readouterr().out == "error: name a row, or say everything\n"
    assert cli.main(["requeue", "--source", "tutoring.outbox", "--row", "1", "--all"], environ) == 2
    assert capsys.readouterr().out == "error: everything is not a row or a handler\n"
    assert cli.main(["requeue", "--source", "Tutoring Outbox", "--all"], environ) == 2
    assert capsys.readouterr().out.startswith("error: an outbox table is")
    missing = pg_database.dsn.replace(pg_database.name, "no_such_database")
    assert cli.main(["dead"], {cli.ENV: missing}) == 2
    out = capsys.readouterr().out
    assert out.startswith("cannot connect to the database (") and "no_such_database" not in out
    # the database is there but the platform's tables are not: its refusal is a type's name, never a statement
    assert cli.main(["dead"], environ) == 2
    assert capsys.readouterr().out == "the database refused (UndefinedTableError)\n"
    with pytest.raises(SystemExit) as raised:
        cli.main(["requeue", "--row", "1"], environ)  # --source is required
    assert raised.value.code == 2
    capsys.readouterr()
