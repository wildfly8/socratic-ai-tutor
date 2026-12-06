"""Cost accounting as the platform serves it: the ledger's hand-over by hour, the recorder that stores it, and the export that `008-outcomes`
reads (specs/009-platform FR-PLT-13, T090, PLT-D14, PLT-D25). The stores are in memory; `tests/integration/platform/test_costs_pg.py` runs the same
scenarios on PostgreSQL and holds the two to one answer. Synthetic figures only."""

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import pytest

from socratic_ai_tutor.platform.adapters import costs_admin
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.memory_costs import MemoryEntryStore, MemoryUsageStore
from socratic_ai_tutor.platform.application import costs as costs_module
from socratic_ai_tutor.platform.application.costs import CostExporter, EntryRefused, UsageRecorder, enter
from socratic_ai_tutor.platform.application.model_gateway import UsageLedger
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts import costs as costs_contract
from socratic_ai_tutor.platform.domain import costs as costs_domain
from socratic_ai_tutor.platform.domain.costs import CostLine, Totals, UsageDay, UsageDelta
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, Usage
from socratic_ai_tutor.platform.domain.routes import Price
from socratic_ai_tutor.platform.domain.telemetry import Level
from socratic_ai_tutor.shared.clock import ManualClock

OPUS = "claude-opus-5-5"
PRICES = {OPUS: Price(1.0, 2.0, 0.1, 1.25)}  # per million tokens: with the 1.1 of the US geography, 1,000 input tokens cost 1,100 micro-dollars
AT = datetime(2027, 1, 18, 3, 10, tzinfo=UTC)
HOUR = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


def run(coroutine):
    return asyncio.run(coroutine)


def reply(route: str = "tutoring.realize", model: str = OPUS, input_tokens: int = 1000, output_tokens: int = 500) -> ModelReply:
    return ModelReply("text", model, Usage(input_tokens, output_tokens), "end_turn", route, "hash", inference_geo="us")


def failure(route: str = "tutoring.realize") -> ModelFailure:
    return ModelFailure(FailureKind.TIMEOUT, route)


def delta(**changes: object) -> UsageDelta:
    fields: dict[str, object] = {"bucket": HOUR, "route": "tutoring.realize", "model": OPUS, "processor": "Anthropic",
                                 "totals": Totals(calls=1, input_tokens=1000, output_tokens=500, cost_micro_usd=2200)}
    return UsageDelta(**{**fields, **changes})  # type: ignore[arg-type]


# --- the ledger hands over what it counted, once -----------------------------------------------------------------------------------


def test_the_ledger_hands_over_what_it_counted_by_hour_route_model_and_processor_and_then_forgets_it() -> None:
    ledger = UsageLedger(PRICES)
    assert ledger.reply(reply(), "Anthropic", AT) == 2200  # 1,000 input at 1.1, 500 output at 2 x 1.1
    ledger.reply(reply(), "Anthropic", AT + timedelta(minutes=40))  # the same hour
    ledger.reply(reply(), "Anthropic", AT + timedelta(minutes=60))  # the next
    ledger.failure(failure(), "Anthropic", AT + timedelta(minutes=5))
    ledger.reply(reply("tutoring.hint"), "Anthropic", AT)
    ledger.reply(reply(), "Other", AT)
    taken = ledger.drain()
    assert [(d.bucket, d.route, d.model, d.processor) for d in taken] == [
        (HOUR, "tutoring.hint", OPUS, "Anthropic"),
        (HOUR, "tutoring.realize", "", "Anthropic"),  # a failed call names no model, and sorts first
        (HOUR, "tutoring.realize", OPUS, "Anthropic"),
        (HOUR, "tutoring.realize", OPUS, "Other"),
        (HOUR + timedelta(hours=1), "tutoring.realize", OPUS, "Anthropic"),
    ]
    assert taken[1].totals == Totals(calls=1, failures=1)
    assert taken[2].totals == Totals(calls=2, input_tokens=2000, output_tokens=1000, cost_micro_usd=4400)
    assert ledger.drain() == []  # forgotten
    assert ledger.total().calls == 6 and ledger.total().cost_micro_usd == 5 * 2200 and ledger.by_processor()["Other"].calls == 1  # the totals stay


def test_a_reply_of_a_model_without_a_price_is_handed_over_as_unpriced_and_costs_nothing() -> None:
    ledger = UsageLedger({})
    assert ledger.reply(reply(), "Anthropic", AT) is None
    [item] = ledger.drain()
    assert item.totals == Totals(calls=1, input_tokens=1000, output_tokens=500, unpriced_calls=1)


def test_what_a_store_refused_goes_back_and_is_handed_over_again_with_what_was_counted_since() -> None:
    ledger = UsageLedger(PRICES)
    ledger.reply(reply(), "Anthropic", AT)
    refused = ledger.drain()
    ledger.reply(reply(), "Anthropic", AT)
    ledger.reply(reply(), "Anthropic", AT + timedelta(hours=2))
    ledger.restore(refused)
    again = ledger.drain()
    assert [(d.bucket, d.totals.calls) for d in again] == [(HOUR, 2), (HOUR + timedelta(hours=2), 1)]
    ledger.restore([])
    assert ledger.drain() == []


def test_a_name_the_tables_cannot_hold_is_filed_as_unknown_and_the_call_is_still_counted() -> None:
    ledger = UsageLedger(PRICES)
    ledger.reply(reply(), "  Anthropic \n API ", AT)
    ledger.failure(failure("x"), "", AT)
    ledger.reply(reply(model="a" + "-b" * 40), "Anthropic", AT)
    names = sorted((d.route, d.model, d.processor) for d in ledger.drain())
    assert names == [("tutoring.realize", OPUS, "Anthropic API"), ("tutoring.realize", "unknown", "Anthropic"), ("x", "", "unknown")]
    with pytest.raises(ValueError, match="^a time has a zone$"):
        ledger.reply(reply(), "Anthropic", datetime(2027, 1, 18, 3, 10))


def test_calls_counted_in_several_threads_while_the_ledger_is_drained_lose_nothing() -> None:
    ledger = UsageLedger(PRICES)
    taken: list[UsageDelta] = []
    stop = threading.Event()
    workers, each = 6, 400
    previous = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # make the threads trade places as often as they can
    try:
        def work() -> None:
            for _ in range(each):
                ledger.reply(reply(), "Anthropic", AT)

        def drain() -> None:
            while not stop.is_set():
                taken.extend(ledger.drain())

        threads = [threading.Thread(target=work) for _ in range(workers)]
        drainer = threading.Thread(target=drain)
        drainer.start()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        stop.set()
        drainer.join()
    finally:
        sys.setswitchinterval(previous)
    taken.extend(ledger.drain())
    assert sum(d.totals.calls for d in taken) == workers * each == ledger.total().calls
    assert sum(d.totals.cost_micro_usd for d in taken) == workers * each * 2200


# --- the recorder keeps what the ledger counted --------------------------------------------------------------------------------------


class Refusing(MemoryUsageStore):
    def __init__(self, error: BaseException, times: int = 1) -> None:
        super().__init__()
        self.error, self.times, self.tries = error, times, 0

    async def add(self, deltas: Sequence[UsageDelta]) -> None:
        self.tries += 1
        if self.times > 0:
            self.times -= 1
            raise self.error
        await super().add(deltas)


def test_a_flush_writes_what_was_counted_once_and_says_how_many_rows() -> None:
    ledger, store = UsageLedger(PRICES), MemoryUsageStore()
    recorder = UsageRecorder(ledger, store)
    assert run(recorder.flush()) == 0 and store.rows == {}  # nothing counted: nothing written
    ledger.reply(reply(), "Anthropic", AT)
    ledger.reply(reply("tutoring.hint"), "Anthropic", AT)
    assert run(recorder.flush()) == 2 and len(store.rows) == 2
    assert run(recorder.flush()) == 0 and len(store.rows) == 2  # each count is written once
    ledger.reply(reply(), "Anthropic", AT)
    assert run(recorder.flush()) == 1
    assert store.rows[(HOUR, "tutoring.realize", OPUS, "Anthropic")] == Totals(calls=2, input_tokens=2000, output_tokens=1000, cost_micro_usd=4400)


@pytest.mark.parametrize("error", [ConnectionError("away"), asyncio.CancelledError()])
def test_a_flush_that_fails_puts_the_counts_back_and_the_next_one_writes_them(error: BaseException) -> None:
    ledger, store = UsageLedger(PRICES), Refusing(error)
    recorder = UsageRecorder(ledger, store)
    ledger.reply(reply(), "Anthropic", AT)
    with pytest.raises(type(error)):
        run(recorder.flush())
    ledger.reply(reply(), "Anthropic", AT)  # counted while the store was away
    assert run(recorder.flush()) == 1 and store.tries == 2
    assert store.rows[(HOUR, "tutoring.realize", OPUS, "Anthropic")].calls == 2  # nothing was lost, nothing counted twice


def drive(recorder: UsageRecorder, ledger: UsageLedger, monkeypatch: pytest.MonkeyPatch, passes: int, **options: object) -> list[float]:
    """Run the recorder's loop for `passes` waits, counting a reply in each wait (time itself is not waited for)."""
    waited: list[float] = []
    stop = asyncio.Event()

    async def wait_for(awaitable: object, timeout: float) -> None:
        awaitable.close()  # type: ignore[attr-defined]
        waited.append(timeout)
        ledger.reply(reply(), "Anthropic", AT + timedelta(hours=len(waited)))  # counted while it waited
        if len(waited) == passes:
            stop.set()

    async def go() -> None:
        monkeypatch.setattr(costs_module.asyncio, "wait_for", wait_for)
        await recorder.run_forever(stop, **options)  # type: ignore[arg-type]

    run(go())
    return waited


def test_the_recorder_flushes_every_minute_unless_told_another_interval_and_once_more_when_it_is_stopped() -> None:
    ledger, store = UsageLedger(PRICES), MemoryUsageStore()
    with pytest.MonkeyPatch.context() as patch:
        assert drive(UsageRecorder(ledger, store), ledger, patch, 3) == [60.0, 60.0, 60.0]
    assert len(store.rows) == 3 and sum(t.calls for t in store.rows.values()) == 3  # the reply counted in the last wait is stored by the last flush
    again, other = UsageLedger(PRICES), MemoryUsageStore()
    with pytest.MonkeyPatch.context() as patch:
        assert drive(UsageRecorder(again, other), again, patch, 2, interval_s=5.0) == [5.0, 5.0]
    stopped = asyncio.Event()
    stopped.set()  # told to stop before it began: it flushes what there is, once, and returns
    last, kept = UsageLedger(PRICES), MemoryUsageStore()
    last.reply(reply(), "Anthropic", AT)
    run(UsageRecorder(last, kept).run_forever(stopped))
    assert sum(t.calls for t in kept.rows.values()) == 1


def test_a_store_that_is_away_costs_nothing_but_time_and_the_loop_says_so_without_what_it_was_told() -> None:
    exporter = InMemoryExporter()
    t = Telemetry(exporter, ManualClock(AT), strict=True)
    ledger, store = UsageLedger(PRICES), Refusing(ConnectionError("away: a learner's words"), times=2)
    with pytest.MonkeyPatch.context() as patch:
        assert drive(UsageRecorder(ledger, store, telemetry=t), ledger, patch, 4) == [60.0] * 4
    assert sum(item.calls for item in store.rows.values()) == 4  # every count was kept, the two that were refused included
    errors = [r for r in exporter.records if getattr(r, "event", None) == "unhandled.error"]
    assert len(errors) == 2 and {r.error.node for r in errors if r.error} == {"usage.recorder"} and {r.level for r in errors} == {Level.ERROR}
    assert "learner" not in repr(exporter.records)


# --- the export ---------------------------------------------------------------------------------------------------------------------


def entry(**changes: object) -> CostLine:
    fields: dict[str, object] = {"local_day": date(2027, 1, 18), "route": "voice.speech", "processor": "Speech Platform",
                                 "category": "speech", "amount_micro_usd": 5_000_000}
    return CostLine(**{**fields, **changes})  # type: ignore[arg-type]


def exporter_with(rows: list[UsageDelta], entries: list[CostLine] | None = None, zone: str = "Asia/Tokyo") -> CostExporter:
    """An exporter over the stores. The zone default is this helper's, a zone at UTC+9 all year: the exporter has none (PLT-Q20)."""
    usage, kept = MemoryUsageStore(), MemoryEntryStore()
    run(usage.add(rows))
    for line in entries or []:
        run(kept.put(line, AT))
    return CostExporter(usage, kept, zone=zone)


def test_the_export_gives_the_models_cost_by_local_day_route_and_processor_and_the_entered_figures_beside_it() -> None:
    exporter = exporter_with(
        [
            delta(bucket=datetime(2027, 1, 17, 15, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=100)),  # midnight in Tokyo: the 18th
            delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), totals=Totals(calls=2, cost_micro_usd=250)),
            delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), route="tutoring.hint", totals=Totals(calls=1, cost_micro_usd=40)),
            delta(bucket=datetime(2027, 1, 17, 14, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=7)),  # 23:00 on the 17th
            delta(bucket=datetime(2027, 1, 18, 4, 0, tzinfo=UTC), model="", totals=Totals(calls=1, failures=1)),  # a failure: no cost, no line
        ],
        [entry(), entry(local_day=date(2027, 1, 17), amount_micro_usd=4_000_000), entry(local_day=date(2027, 1, 20))],
    )
    lines = run(exporter.lines(date(2027, 1, 17), date(2027, 1, 19)))
    assert lines == (
        CostLine(date(2027, 1, 17), "tutoring.realize", "Anthropic", "model", 7),
        CostLine(date(2027, 1, 17), "voice.speech", "Speech Platform", "speech", 4_000_000),
        CostLine(date(2027, 1, 18), "tutoring.hint", "Anthropic", "model", 40),
        CostLine(date(2027, 1, 18), "tutoring.realize", "Anthropic", "model", 350),
        CostLine(date(2027, 1, 18), "voice.speech", "Speech Platform", "speech", 5_000_000),
    )
    assert run(exporter.lines(date(2027, 1, 20), date(2027, 1, 20))) == (entry(local_day=date(2027, 1, 20)),)
    assert run(exporter.lines(date(2027, 2, 1), date(2027, 2, 2))) == ()


def test_the_export_is_in_the_zone_the_caller_names_and_never_runs_backwards() -> None:
    rows = [delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=9))]
    tokyo = exporter_with(rows, zone="Asia/Tokyo")
    assert [line.local_day for line in run(tokyo.lines(date(2027, 1, 1), date(2027, 1, 31)))] == [date(2027, 1, 18)]
    pacific = exporter_with(rows, zone="America/Los_Angeles")
    assert [line.local_day for line in run(pacific.lines(date(2027, 1, 1), date(2027, 1, 31)))] == [date(2027, 1, 17)]
    with pytest.raises(ValueError, match="^a zone is the name of a time zone, such as America/Los_Angeles$"):
        exporter_with([], zone="Mars/Olympus")
    with pytest.raises(ValueError, match="^the first day is not after the last$"):
        run(tokyo.lines(date(2027, 1, 19), date(2027, 1, 18)))
    with pytest.raises(ValueError, match="^the first day is not after the last$"):
        run(tokyo.unpriced_calls(date(2027, 1, 19), date(2027, 1, 18)))


def test_the_export_has_no_default_zone_and_the_operators_command_asks_for_one(capsys: pytest.CaptureFixture[str]) -> None:
    """PLT-Q20: the owner has not named the operator's zone, so no zone is assumed anywhere: not in the exporter, not in the contract, not in
    the command that prints the lines."""
    with pytest.raises(TypeError, match="zone"):
        CostExporter(MemoryUsageStore(), MemoryEntryStore())  # type: ignore[call-arg]
    for module in (costs_domain, costs_contract, costs_module):
        assert not hasattr(module, "DEFAULT_ZONE") and "DEFAULT_ZONE" not in getattr(module, "__all__", ())
    parser = costs_admin._parser()
    with pytest.raises(SystemExit) as refused:
        parser.parse_args(["lines", "--from", "2027-01-18", "--to", "2027-01-24"])
    assert refused.value.code == 2
    assert parser.parse_args(["lines", "--from", "2027-01-18", "--to", "2027-01-24", "--zone", "America/Los_Angeles"]).zone == "America/Los_Angeles"
    with pytest.raises(SystemExit):  # the last day is asked for as well
        parser.parse_args(["lines", "--from", "2027-01-18", "--zone", "UTC"])
    capsys.readouterr()
    with pytest.raises(SystemExit) as unasked:  # the command stops before it reads the address or asks the database anything
        costs_admin.main(["lines", "--from", "2027-01-18", "--to", "2027-01-24"], {costs_admin.ENV: "postgresql://unused.invalid/none"})
    assert unasked.value.code == 2 and "--zone" in capsys.readouterr().err


def test_a_reply_of_a_model_without_a_price_is_counted_apart_so_that_the_total_cannot_look_smaller_than_it_is() -> None:
    exporter = exporter_with([
        delta(totals=Totals(calls=3, cost_micro_usd=300, unpriced_calls=0)),
        delta(bucket=HOUR + timedelta(hours=1), totals=Totals(calls=2, unpriced_calls=2)),
        delta(bucket=HOUR + timedelta(days=3), totals=Totals(calls=1, unpriced_calls=1)),  # outside the days asked for
    ])
    assert run(exporter.unpriced_calls(date(2027, 1, 18), date(2027, 1, 19))) == 2
    assert run(exporter.unpriced_calls(date(2027, 1, 18), date(2027, 1, 21))) == 3
    assert run(exporter.unpriced_calls(date(2027, 3, 1), date(2027, 3, 2))) == 0
    assert [line.amount_micro_usd for line in run(exporter.lines(date(2027, 1, 18), date(2027, 1, 19)))] == [300]  # an unpriced call has no line


def test_an_entered_figure_is_the_figure_of_its_day_route_processor_and_category_and_a_second_one_replaces_it() -> None:
    entries, clock = MemoryEntryStore(), ManualClock(AT)
    run(enter(entries, clock, entry()))
    run(enter(entries, clock, entry(amount_micro_usd=6_000_000)))  # the invoice was corrected
    run(enter(entries, clock, entry(category="notification", route="family.notice", processor="Business messaging provider")))
    got = run(entries.between(date(2027, 1, 18), date(2027, 1, 18)))
    assert sorted((line.category, line.amount_micro_usd) for line in got) == [("notification", 5_000_000), ("speech", 6_000_000)]
    assert entries.entered_at[(date(2027, 1, 18), "voice.speech", "Speech Platform", "speech")] == AT
    with pytest.raises(EntryRefused, match="^the model's cost is measured by the gateway, not entered$"):
        run(enter(entries, clock, entry(category="model")))
    assert isinstance(EntryRefused("x"), ValueError)
    assert run(entries.between(date(2027, 2, 1), date(2027, 2, 1))) == []
    with pytest.raises(ValueError, match="^the first day is not after the last$"):
        run(entries.between(date(2027, 1, 19), date(2027, 1, 18)))


def test_the_memory_store_adds_what_it_is_given_and_answers_as_the_aggregation_does() -> None:
    store = MemoryUsageStore()
    run(store.add([delta(), delta(route="tutoring.hint")]))
    run(store.add([delta(totals=Totals(calls=1, cost_micro_usd=5))]))
    assert store.rows[(HOUR, "tutoring.realize", OPUS, "Anthropic")] == Totals(calls=2, input_tokens=1000, output_tokens=500, cost_micro_usd=2205)
    days = run(store.days(date(2027, 1, 18), date(2027, 1, 18), "Asia/Tokyo"))
    assert days == [
        UsageDay(date(2027, 1, 18), "tutoring.hint", "Anthropic", Totals(calls=1, input_tokens=1000, output_tokens=500, cost_micro_usd=2200)),
        UsageDay(date(2027, 1, 18), "tutoring.realize", "Anthropic", Totals(calls=2, input_tokens=1000, output_tokens=500, cost_micro_usd=2205)),
    ]
