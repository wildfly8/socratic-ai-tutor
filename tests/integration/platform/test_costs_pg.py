"""Cost accounting against a real PostgreSQL 16: the usage added by the hour and read by local day (held to the in-memory reference), the
entered figures, the recorder and the export as the application's role, the tables' own checks, and the operator's command
(specs/009-platform FR-PLT-13, T090, PLT-D14, PLT-D25). Synthetic figures only."""

from __future__ import annotations

import asyncio
import os
import random
from datetime import UTC, date, datetime, timedelta
from typing import Any

import asyncpg
import pytest

from socratic_ai_tutor.platform.adapters import costs_admin as cli
from socratic_ai_tutor.platform.adapters.memory_costs import MemoryEntryStore, MemoryUsageStore
from socratic_ai_tutor.platform.adapters.pg_costs import PgCostEntries, PgUsageStore
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.costs import CostExporter, UsageRecorder, enter
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.model_gateway import UsageLedger
from socratic_ai_tutor.platform.domain.costs import CostLine, Totals, UsageDelta
from socratic_ai_tutor.platform.domain.model import ModelReply, Usage
from socratic_ai_tutor.platform.domain.routes import Price
from socratic_ai_tutor.shared.clock import ManualClock

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

OPUS = "claude-opus-5-5"
HOUR = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)
ZONES = ("Asia/Tokyo", "America/Los_Angeles", "UTC")


def run(coroutine):
    return asyncio.run(coroutine)


async def migrated(pg_database: Any) -> Any:
    connection = await pg_database.connect()
    files, problems = discover()
    assert problems == []
    await migrate(files, PgMigrationStore(connection))
    return connection


def as_app(pg_database: Any):
    async def connect() -> Any:
        connection = await pg_database.connect()
        await connection.execute("SET ROLE socratic_ai_tutor_app")
        return connection

    return connect


def delta(**changes: object) -> UsageDelta:
    fields: dict[str, object] = {"bucket": HOUR, "route": "tutoring.realize", "model": OPUS, "processor": "Anthropic",
                                 "totals": Totals(calls=1, input_tokens=1000, output_tokens=500, cost_micro_usd=2200)}
    return UsageDelta(**{**fields, **changes})  # type: ignore[arg-type]


def random_deltas(seed: int, count: int = 60) -> list[UsageDelta]:
    chance = random.Random(seed)
    out: list[UsageDelta] = []
    for _ in range(count):
        out.append(delta(
            bucket=datetime(2027, 1, 16, 0, 0, tzinfo=UTC) + timedelta(hours=chance.randrange(0, 24 * 5)),
            route=chance.choice(["tutoring.realize", "tutoring.hint", "safety.input", "eval.judge"]),
            model=chance.choice([OPUS, "claude-haiku-5-5", ""]),
            processor=chance.choice(["Anthropic", "Other Co", "z-last"]),
            totals=Totals(*(chance.randrange(0, 5000) for _ in range(8))),
        ))
    return out


# --- usage ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_usage_added_in_batches_is_read_by_local_day_exactly_as_the_reference_reads_it(pg_database, seed: int) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            real, reference = PgUsageStore(pg_database.connect), MemoryUsageStore()
            rows = random_deltas(seed)
            for batch in (rows[:25], rows[25:], rows[10:40]):  # the last overlaps the others: counts are added, never replaced
                await real.add(batch)
                await reference.add(batch)
            stored = await connection.fetch("SELECT bucket, route, model, processor, calls, cost_micro_usd FROM public.model_usage")
            assert {(r["bucket"], r["route"], r["model"], r["processor"]): (r["calls"], r["cost_micro_usd"]) for r in stored} == {
                key: (totals.calls, totals.cost_micro_usd) for key, totals in reference.rows.items()}
            for zone in ZONES:
                for start, end in [(date(2027, 1, 16), date(2027, 1, 21)), (date(2027, 1, 18), date(2027, 1, 18)), (date(2027, 1, 17), date(2027, 1, 19)),
                                   (date(2027, 2, 1), date(2027, 2, 3))]:
                    assert await real.days(start, end, zone) == await reference.days(start, end, zone), (zone, start, end)
        finally:
            await connection.close()

    run(scenario())


def test_a_batch_is_written_whole_or_not_at_all_and_nothing_is_refused_for_an_empty_one(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            store = PgUsageStore(pg_database.connect)
            await store.add([])
            assert await connection.fetchval("SELECT count(*) FROM public.model_usage") == 0
            await store.add([delta()])
            bad = UsageDelta.__new__(UsageDelta)  # a delta the table's own checks must stop, whatever made it
            for name, value in (("bucket", HOUR), ("route", "Not A Route"), ("model", OPUS), ("processor", "Anthropic"), ("totals", Totals(calls=1))):
                object.__setattr__(bad, name, value)
            with pytest.raises(asyncpg.CheckViolationError):
                await store.add([delta(route="tutoring.hint"), bad])
            assert await connection.fetchval("SELECT count(*) FROM public.model_usage") == 1  # the good one of the failed batch is not there
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.parametrize(
    "values",
    [
        "'2027-01-18 03:30:00+00', 'a.b', '', 'p', 1, 0, 0, 0, 0, 0, 0, 0",  # not on the hour
        "'2027-01-18 03:00:00+00', 'A.b', '', 'p', 1, 0, 0, 0, 0, 0, 0, 0",  # a route that is no code name
        "'2027-01-18 03:00:00+00', 'a.b', 'Model X', 'p', 1, 0, 0, 0, 0, 0, 0, 0",
        "'2027-01-18 03:00:00+00', 'a.b', '', '  ', 1, 0, 0, 0, 0, 0, 0, 0",
        "'2027-01-18 03:00:00+00', 'a.b', '', 'two' || chr(10) || 'lines', 1, 0, 0, 0, 0, 0, 0, 0",
        "'2027-01-18 03:00:00+00', 'a.b', '', repeat('p', 81), 1, 0, 0, 0, 0, 0, 0, 0",
        "'2027-01-18 03:00:00+00', 'a.b', '', 'p', -1, 0, 0, 0, 0, 0, 0, 0",
        "'2027-01-18 03:00:00+00', 'a.b', '', 'p', 1, 0, 0, 0, 0, 0, -5, 0",
    ],
)
def test_the_usage_table_refuses_what_is_not_a_count_of_an_hour_of_a_named_route(pg_database, values: str) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(
                    "INSERT INTO public.model_usage (bucket, route, model, processor, calls, failures, input_tokens, output_tokens, cache_read_tokens, "
                    f"cache_write_tokens, cost_micro_usd, unpriced_calls) VALUES ({values})")
        finally:
            await connection.close()

    run(scenario())


# --- entered figures ---------------------------------------------------------------------------------------------------------------


def entry(**changes: object) -> CostLine:
    fields: dict[str, object] = {"local_day": date(2027, 1, 18), "route": "voice.speech", "processor": "Speech Platform",
                                 "category": "speech", "amount_micro_usd": 5_250_000}
    return CostLine(**{**fields, **changes})  # type: ignore[arg-type]


def test_entered_figures_are_kept_replaced_and_read_between_days_as_the_reference_does(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            real, reference, clock = PgCostEntries(pg_database.connect), MemoryEntryStore(), ManualClock()
            lines = [entry(), entry(local_day=date(2027, 1, 19)), entry(category="notification", route="family.notice", processor="Messenger"),
                     entry(amount_micro_usd=6_000_000), entry(local_day=date(2027, 1, 17), category="infrastructure", route="platform.hosting", processor="Cloud")]
            for line in lines:
                await enter(real, clock, line)
                await enter(reference, clock, line)
                clock.advance(60)
            for start, end in [(date(2027, 1, 17), date(2027, 1, 19)), (date(2027, 1, 18), date(2027, 1, 18)), (date(2027, 3, 1), date(2027, 3, 2))]:
                assert await real.between(start, end) == await reference.between(start, end)
            assert await connection.fetchval("SELECT amount_micro_usd FROM public.cost_entries WHERE category = 'speech' AND local_day = '2027-01-18'") == 6_000_000
            assert await connection.fetchval("SELECT entered_at FROM public.cost_entries WHERE category = 'speech' AND local_day = '2027-01-18'") == (
                ManualClock().now() + timedelta(seconds=180))  # the replacement's time, not the first entry's
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(
                    "INSERT INTO public.cost_entries VALUES ('2027-01-18', 'a.b', 'p', 'model', 1, now())")  # the table says it too
        finally:
            await connection.close()

    run(scenario())


# --- the recorder and the export as the application's role ----------------------------------------------------------------------------


def reply(input_tokens: int = 1000) -> ModelReply:
    return ModelReply("text", OPUS, Usage(input_tokens, 500), "end_turn", "tutoring.realize", "hash", inference_geo="us")


def test_the_recorder_and_the_export_work_as_the_application_role_and_the_role_cannot_enter_figures_or_delete_usage(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            connect = as_app(pg_database)
            ledger = UsageLedger({OPUS: Price(1.0, 2.0, 0.1, 1.25)})
            recorder = UsageRecorder(ledger, PgUsageStore(connect))
            at = datetime(2027, 1, 18, 3, 10, tzinfo=UTC)
            ledger.reply(reply(), "Anthropic", at)
            ledger.reply(reply(2000), "Anthropic", at + timedelta(minutes=5))
            assert await recorder.flush() == 1 and await recorder.flush() == 0
            ledger.reply(reply(), "Anthropic", at)
            assert await recorder.flush() == 1  # added to the hour's row
            assert await owner.fetchval("SELECT cost_micro_usd FROM public.model_usage") == 2200 + 3300 + 2200

            await enter(PgCostEntries(pg_database.connect), ManualClock(), entry())  # an operator's, as the owner
            exporter = CostExporter(PgUsageStore(connect), PgCostEntries(connect), zone="Asia/Tokyo")
            lines = await exporter.lines(date(2027, 1, 18), date(2027, 1, 18))
            assert lines == (CostLine(date(2027, 1, 18), "tutoring.realize", "Anthropic", "model", 7700), entry())
            assert await exporter.unpriced_calls(date(2027, 1, 18), date(2027, 1, 18)) == 0

            app = await connect()
            try:
                for statement in ("DELETE FROM public.model_usage", "TRUNCATE public.model_usage",
                                  "INSERT INTO public.cost_entries VALUES ('2027-01-18', 'a.b', 'p', 'speech', 1, now())",
                                  "UPDATE public.cost_entries SET amount_micro_usd = 0", "DELETE FROM public.cost_entries"):
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await app.execute(statement)
            finally:
                await app.close()
        finally:
            await owner.close()

    run(scenario())


def test_a_flush_to_a_database_that_is_away_keeps_the_counts_for_the_next_one(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            calls = {"n": 0}

            async def connect() -> Any:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise ConnectionRefusedError("away")
                return await pg_database.connect()

            ledger = UsageLedger({OPUS: Price(1.0, 2.0, 0.1, 1.25)})
            recorder = UsageRecorder(ledger, PgUsageStore(connect))
            ledger.reply(reply(), "Anthropic", datetime(2027, 1, 18, 3, 10, tzinfo=UTC))
            with pytest.raises(ConnectionRefusedError):
                await recorder.flush()
            assert await owner.fetchval("SELECT count(*) FROM public.model_usage") == 0
            assert await recorder.flush() == 1 and await owner.fetchval("SELECT calls FROM public.model_usage") == 1
        finally:
            await owner.close()

    run(scenario())


# --- the command ---------------------------------------------------------------------------------------------------------------------


def test_the_operators_command_enters_a_figure_in_dollars_and_lists_the_lines_of_the_days(pg_database, capsys: pytest.CaptureFixture[str]) -> None:
    async def prepare() -> None:
        connection = await migrated(pg_database)
        try:
            await PgUsageStore(pg_database.connect).add([
                delta(bucket=datetime(2027, 1, 17, 15, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=1_234_567)),
                delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), model="", totals=Totals(calls=1, unpriced_calls=1)),
            ])
        finally:
            await connection.close()

    run(prepare())
    environ = {cli.ENV: pg_database.dsn}
    clock = ManualClock()
    entering = ["enter", "--day", "2027-01-18", "--route", "voice.speech", "--processor", "Speech Platform", "--category", "speech", "--usd", "5.25"]
    assert cli.main(entering, environ, clock) == 0
    out = capsys.readouterr().out
    assert out == "entered 2027-01-18 voice.speech Speech Platform speech $5.250000\n" and pg_database.dsn not in out
    assert cli.main(["lines", "--from", "2027-01-18", "--to", "2027-01-19", "--zone", "Asia/Tokyo"], environ, clock) == 0
    shown = capsys.readouterr().out
    assert shown == (
        "2027-01-18 tutoring.realize Anthropic model $1.234567\n"
        "2027-01-18 voice.speech Speech Platform speech $5.250000\n"
        "total model $1.234567, speech $5.250000\n"
        "no line yet for: infrastructure\n"
        "the audio platform's charges are entered under infrastructure (enter --category infrastructure)\n"
        "1 call(s) of a model with no price are in no line\n"
    )
    assert cli.main(["lines", "--from", "2027-01-17", "--to", "2027-01-19", "--zone", "America/Los_Angeles"], environ, clock) == 0
    pacific = capsys.readouterr().out
    assert "2027-01-17 tutoring.realize Anthropic model $1.234567\n" in pacific and "1 call(s) of a model with no price" in pacific  # the same hours, Pacific days
    assert cli.main(["lines", "--from", "2027-03-01", "--to", "2027-03-02", "--zone", "UTC"], environ, clock) == 0
    assert capsys.readouterr().out == "no cost lines\n"
    assert cli.main([*entering[:-1], "6"], environ, clock) == 0 and "$6.000000" in capsys.readouterr().out  # a corrected invoice


@pytest.mark.parametrize(
    "arguments",
    [
        ["enter", "--day", "2027-01-18", "--route", "a.b", "--processor", "p", "--category", "model", "--usd", "1"],  # the gateway measures it
        ["enter", "--day", "2027-01-18", "--route", "A.b", "--processor", "p", "--category", "speech", "--usd", "1"],
        ["enter", "--day", "2027-01-18", "--route", "a.b", "--processor", "p", "--category", "speech", "--usd", "1.1234567"],
        ["enter", "--day", "2027-01-18", "--route", "a.b", "--processor", "p", "--category", "speech", "--usd", "-1"],
        ["enter", "--day", "2027-13-18", "--route", "a.b", "--processor", "p", "--category", "speech", "--usd", "1"],
        ["lines", "--from", "2027-01-19", "--to", "2027-01-18", "--zone", "UTC"],
        ["lines", "--from", "2027-01-18", "--to", "2027-01-19", "--zone", "Mars/Olympus"],
        ["lines", "--from", "yesterday", "--to", "2027-01-19", "--zone", "UTC"],
    ],
)
def test_the_command_refuses_a_request_that_is_not_one_with_a_message_and_no_change(pg_database, arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    async def prepare() -> None:
        connection = await migrated(pg_database)
        await connection.close()

    run(prepare())
    assert cli.main(arguments, {cli.ENV: pg_database.dsn}, ManualClock()) == 2
    out = capsys.readouterr().out
    assert out.startswith("error: ") and pg_database.dsn not in out
    async def entries() -> int:
        connection = await asyncpg.connect(pg_database.dsn)
        try:
            return int(await connection.fetchval("SELECT count(*) FROM public.cost_entries"))
        finally:
            await connection.close()

    assert run(entries()) == 0


def test_the_command_says_when_it_cannot_run(pg_database, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["lines", "--from", "2027-01-18", "--to", "2027-01-19", "--zone", "UTC"], {}) == 2
    assert capsys.readouterr().out == "SOCRATIC_AI_TUTOR_DATABASE_URL is not set\n"
    missing = pg_database.dsn.replace(pg_database.name, "no_such_database")
    assert cli.main(["lines", "--from", "2027-01-18", "--to", "2027-01-19", "--zone", "UTC"], {cli.ENV: missing}) == 2
    refused = capsys.readouterr().out
    assert refused.startswith("cannot connect to the database (") and missing not in refused and pg_database.dsn not in refused
    assert cli.main(["lines", "--from", "2027-01-18", "--to", "2027-01-19", "--zone", "UTC"], {cli.ENV: pg_database.dsn}) == 2  # no tables
    assert capsys.readouterr().out.startswith("the database refused (")
