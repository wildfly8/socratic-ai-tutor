"""The outbox relay's logic against a store in memory: delivery to every handler of a topic, retries with backoff, dead letters, crashes,
two relays at once, and what is counted (specs/009-platform T011, FR-PLT-10, PLT-D8). Synthetic rows only."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.application.relay import HandlerState, Relay, RelayCounts
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow, RetryLater
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryRelayStore

SOURCE = OutboxSource("tutoring.outbox")
EVIDENCE, LIFECYCLE = "tutoring.evidence", "tutoring.lifecycle"
CANARY = "xylophone canary 93"


def run(coroutine):
    return asyncio.run(coroutine)


class Handler:
    """Records what it was given; fails the first `failures` times with `error`."""

    def __init__(self, failures: int = 0, error: BaseException | None = None, pause: float = 0.0) -> None:
        self.rows: list[OutboxRow] = []
        self.failures = failures
        self.error = error or RuntimeError("the store is away")
        self.pause = pause

    async def handle(self, row: OutboxRow) -> None:
        self.rows.append(row)
        if self.pause:
            await asyncio.sleep(self.pause)
        if self.failures > 0:
            self.failures -= 1
            raise self.error


def make(**options: Any) -> tuple[Relay, MemoryRelayStore, ManualClock]:
    store, clock = MemoryRelayStore(), ManualClock()
    return Relay(store, clock, **options), store, clock


# --- delivery --------------------------------------------------------------------------------------------------------------


def test_every_row_goes_once_to_every_handler_of_its_topic_in_order_and_is_then_finished() -> None:
    relay, store, _ = make()
    evidence, portal, metrics = Handler(), Handler(), Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", evidence)
    relay.register(SOURCE, LIFECYCLE, "family.portal", portal)
    relay.register(SOURCE, LIFECYCLE, "outcomes.metrics", metrics)
    ids = [store.add("tutoring.outbox", topic, {"n": n}) for n, topic in enumerate([EVIDENCE, LIFECYCLE, EVIDENCE, LIFECYCLE])]
    counts = run(relay.run_once())
    assert counts == RelayCounts(rows=4, delivered=6, retried=0, dead=0, finished=4)
    assert [r.row_id for r in evidence.rows] == [ids[0], ids[2]] and [r.row_id for r in portal.rows] == [ids[1], ids[3]] == [r.row_id for r in metrics.rows]
    assert {r.topic for r in portal.rows} == {LIFECYCLE} and store.done("tutoring.outbox") == ids
    assert all(r.attempt == 1 and r.source == "tutoring.outbox" and isinstance(r.payload, dict) for r in evidence.rows + portal.rows)
    assert run(relay.run_once()) == RelayCounts() and len(evidence.rows) == 2  # nothing is delivered twice


def test_rows_of_a_topic_nobody_handles_are_left_alone() -> None:
    relay, store, _ = make()
    handler = Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
    store.add("tutoring.outbox", "tutoring.safety", {"n": 1})
    mine = store.add("tutoring.outbox", EVIDENCE, {"n": 2})
    assert run(relay.run_once()).rows == 1 and store.done("tutoring.outbox") == [mine] and store.tables["tutoring.outbox"][0].done is False


def test_two_outbox_tables_are_read_by_one_relay() -> None:
    relay, store, _ = make()
    first, second = Handler(), Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", first)
    relay.register(OutboxSource("family.outbox"), "family.consent", "tutoring.revocation", second)
    store.add("family.outbox", "family.consent", {"epoch": 1})
    store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    assert run(relay.run_once()).rows == 2 and [r.source for r in second.rows] == ["family.outbox"] and [r.source for r in first.rows] == ["tutoring.outbox"]


def test_a_pass_takes_at_most_the_limit_and_the_counts_add_up_across_passes() -> None:
    relay, store, _ = make()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler())
    for n in range(5):
        store.add("tutoring.outbox", EVIDENCE, {"n": n})
    assert run(relay.run_once(limit=2)).rows == 2 and run(relay.run_once(limit=2)).rows == 2 and run(relay.run_once(limit=2)).rows == 1
    assert relay.counts == RelayCounts(rows=5, delivered=5, finished=5)


# --- failures and retries --------------------------------------------------------------------------------------------------


def test_a_failed_handler_is_retried_after_the_backoff_and_the_handlers_that_delivered_are_not_run_again() -> None:
    relay, store, clock = make()
    steady, flaky = Handler(), Handler(failures=2)
    relay.register(SOURCE, LIFECYCLE, "family.portal", steady)
    relay.register(SOURCE, LIFECYCLE, "outcomes.metrics", flaky)
    row = store.add("tutoring.outbox", LIFECYCLE, {"n": 1})
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=1, retried=1, dead=0, finished=0)
    state = store.states[("tutoring.outbox", row, "outcomes.metrics")]
    assert state.status == "pending" and state.attempts == 1 and state.next_attempt_at == clock.now() + timedelta(seconds=2)
    assert store.codes[("tutoring.outbox", row, "outcomes.metrics")] == "error:runtimeerror" and store.done("tutoring.outbox") == []
    clock.advance(1.9)
    assert run(relay.run_once()) == RelayCounts()  # not due yet: the row is not even claimed
    clock.advance(0.1)
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=0, retried=1, dead=0, finished=0)
    state = store.states[("tutoring.outbox", row, "outcomes.metrics")]
    assert state.attempts == 2 and state.next_attempt_at == clock.now() + timedelta(seconds=4)  # the wait doubles
    clock.advance(4.0)
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=1, retried=0, dead=0, finished=1)
    assert [r.attempt for r in flaky.rows] == [1, 2, 3] and len(steady.rows) == 1  # the steady handler ran once, ever
    assert store.done("tutoring.outbox") == [row] and store.states[("tutoring.outbox", row, "outcomes.metrics")].status == "delivered"


def test_after_the_attempts_are_spent_the_delivery_is_a_dead_letter_and_the_row_is_finished() -> None:
    relay, store, clock = make(policy=RetryPolicy(max_attempts=3, base_delay_s=1.0))
    always = Handler(failures=99, error=ValueError(f"the learner said {CANARY}"))
    ok = Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", always)
    relay.register(SOURCE, EVIDENCE, "safety.audit", ok)
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    for step in (1.0, 2.0, 0.0):
        run(relay.run_once())
        clock.advance(step)
    assert len(always.rows) == 3 and [r.attempt for r in always.rows] == [1, 2, 3] and len(ok.rows) == 1
    assert store.dead_letters == [("tutoring.outbox", row, "progress.evidence", EVIDENCE, 3, "error:valueerror")]
    assert store.states[("tutoring.outbox", row, "progress.evidence")] == HandlerState("dead", 3) and store.done("tutoring.outbox") == [row]
    clock.advance(10000)
    assert run(relay.run_once()) == RelayCounts() and len(always.rows) == 3  # given up on: not tried again
    assert CANARY not in repr(store.codes) and CANARY not in repr(store.dead_letters)


def test_a_handler_that_gives_up_is_a_dead_letter_at_once() -> None:
    relay, store, _ = make()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler(failures=1, error=GiveUp("unknown_schema")))
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=0, retried=0, dead=1, finished=1)
    assert store.dead_letters == [("tutoring.outbox", row, "progress.evidence", EVIDENCE, 1, "unknown_schema")]


def test_a_handler_may_ask_for_a_longer_wait_than_the_backoff() -> None:
    relay, store, clock = make()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler(failures=1, error=RetryLater("lock_timeout", delay_s=60.0)))
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    run(relay.run_once())
    assert store.states[("tutoring.outbox", row, "progress.evidence")].next_attempt_at == clock.now() + timedelta(seconds=60)
    assert store.codes[("tutoring.outbox", row, "progress.evidence")] == "lock_timeout"


def test_a_handler_that_hangs_is_cut_off_by_its_timeout_and_tried_again_later() -> None:
    relay, store, clock = make(handler_timeout_s=0.05)
    slow = Handler(pause=5.0)
    relay.register(SOURCE, EVIDENCE, "progress.evidence", slow)
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    assert run(relay.run_once()) == RelayCounts(rows=1, retried=1)
    assert store.codes[("tutoring.outbox", row, "progress.evidence")] == "timeout" and store.states[("tutoring.outbox", row, "progress.evidence")].attempts == 1
    slow.pause = 0.0
    clock.advance(2.0)
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=1, finished=1)


@pytest.mark.parametrize("payload", [5, "text", [1], None])
def test_a_payload_that_is_not_an_object_is_given_up_on_for_every_handler_without_calling_them(payload: object) -> None:
    relay, store, _ = make()
    one, two = Handler(), Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", one)
    relay.register(SOURCE, EVIDENCE, "safety.audit", two)
    row = store.add("tutoring.outbox", EVIDENCE, payload)
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=0, retried=0, dead=2, finished=1)
    assert one.rows == [] == two.rows and {d[5] for d in store.dead_letters} == {"malformed_payload"} and store.done("tutoring.outbox") == [row]


# --- crashes, cancellation and two relays ------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_crash_inside_a_claim_changes_nothing_and_the_row_is_delivered_again() -> None:
    relay, store, _ = make()
    first, second = Handler(), Handler(failures=1, error=asyncio.CancelledError())
    relay.register(SOURCE, EVIDENCE, "progress.evidence", first)
    relay.register(SOURCE, EVIDENCE, "safety.audit", second)
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    with pytest.raises(asyncio.CancelledError):
        run(relay.run_once())  # the first handler delivered, the second was cancelled: the claim rolls back
    assert store.states == {} and store.done("tutoring.outbox") == [] and len(first.rows) == 1
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=2, finished=1)  # at least once: the first handler sees the row again
    assert len(first.rows) == 2 and [r.attempt for r in first.rows] == [1, 1] and store.done("tutoring.outbox") == [row]


def test_two_relays_never_take_the_same_row() -> None:
    store, clock = MemoryRelayStore(), ManualClock()
    handler = Handler(pause=0.001)
    relays = [Relay(store, clock), Relay(store, clock)]
    for relay in relays:
        relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
    ids = [store.add("tutoring.outbox", EVIDENCE, {"n": n}) for n in range(12)]

    async def both() -> list[RelayCounts]:
        return await asyncio.gather(*(relay.run_once() for relay in relays))

    first, second = run(both())
    assert first.rows + second.rows == 12 and first.rows > 0 and second.rows > 0
    assert sorted(r.row_id for r in handler.rows) == sorted(ids) and len(handler.rows) == 12  # each row was delivered exactly once
    assert store.done("tutoring.outbox") == ids


# --- registration ----------------------------------------------------------------------------------------------------------


def test_a_handler_is_registered_under_code_names_once_per_topic() -> None:
    relay, _, _ = make()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler())
    for topic, name in (("evidence", "progress.evidence"), (EVIDENCE, "progress"), ("Tutoring.Evidence", "a.b"), (EVIDENCE, "two words")):
        with pytest.raises(ValueError, match="^a topic and a handler's name are code names such as tutoring.evidence$"):
            relay.register(SOURCE, topic, name, Handler())
    with pytest.raises(ValueError, match="^a topic has one handler of each name$"):
        relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler())
    relay.register(SOURCE, LIFECYCLE, "progress.evidence", Handler())  # the same name on another topic is another handler
    with pytest.raises(ValueError, match="^a table is read with one set of columns$"):
        relay.register(OutboxSource("tutoring.outbox", id_column="event_id"), EVIDENCE, "safety.audit", Handler())
    with pytest.raises(ValueError, match="^a handler's timeout is positive$"):
        Relay(MemoryRelayStore(), ManualClock(), handler_timeout_s=0)


def test_a_row_of_an_unregistered_topic_that_a_store_hands_over_is_left_alone() -> None:
    relay, store, _ = make()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler())
    store.add("tutoring.outbox", "tutoring.safety", {"n": 1})
    original = store.claim

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def careless(source, topics, now):
        async with original(source, ["tutoring.safety"], now) as claim:  # ignores the topics it was asked for
            yield claim

    store.claim = careless  # type: ignore[method-assign]
    assert run(relay.run_once(limit=1)) == RelayCounts(rows=1) and store.done("tutoring.outbox") == []


# --- what is counted and said ----------------------------------------------------------------------------------------------


def test_the_relay_counts_by_source_topic_and_handler_and_logs_a_dead_letter_without_the_payload() -> None:
    exporter = InMemoryExporter()
    relay, store, _ = make(policy=RetryPolicy(max_attempts=2, base_delay_s=1.0), telemetry=Telemetry(exporter, ManualClock(), strict=True))
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler(failures=9, error=ValueError(CANARY)))
    relay.register(SOURCE, EVIDENCE, "safety.audit", Handler())
    store.add("tutoring.outbox", EVIDENCE, {"text": CANARY, "learner_id": "learner-1"})
    run(relay.run_once())
    base = {"source": "tutoring.outbox", "topic": EVIDENCE}
    assert [(f["name"], f["attributes"]) for f in exporter.forms()] == [
        ("outbox.claimed", base),
        ("outbox.retried", {**base, "handler": "progress.evidence"}),
        ("outbox.delivered", {**base, "handler": "safety.audit"}),
    ]
    assert CANARY not in exporter.text() and "learner-1" not in exporter.text()


def test_a_dead_letter_is_logged_with_the_attempts_and_without_the_message() -> None:
    exporter = InMemoryExporter()
    relay, store, _ = make(policy=RetryPolicy(max_attempts=1), telemetry=Telemetry(exporter, ManualClock(), strict=True))
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Handler(failures=1, error=KeyError(CANARY)))
    store.add("tutoring.outbox", EVIDENCE, {"text": CANARY})
    run(relay.run_once())
    log = [f for f in exporter.forms() if f["kind"] == "log"]
    assert log == [{"kind": "log", "name": "outbox.dead_letter", "level": "warning",
                    "attributes": {"attempts": 1, "handler": "progress.evidence", "source": "tutoring.outbox", "topic": EVIDENCE}}]
    assert [f["name"] for f in exporter.forms() if f["kind"] == "metric"] == ["outbox.claimed", "outbox.dead"]
    assert CANARY not in exporter.text()


# --- the loop --------------------------------------------------------------------------------------------------------------


def test_the_loop_delivers_waits_for_new_rows_and_stops_when_told() -> None:
    relay, store, _ = make()
    handler = Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
    store.add("tutoring.outbox", EVIDENCE, {"n": 1})

    async def scenario() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(relay.run_forever(stop, poll_interval_s=0.01))
        await asyncio.sleep(0.05)
        assert len(handler.rows) == 1
        store.add("tutoring.outbox", EVIDENCE, {"n": 2})
        await asyncio.sleep(0.05)
        assert len(handler.rows) == 2
        stop.set()
        await asyncio.wait_for(task, 1.0)

    run(scenario())


def test_the_loop_outlives_a_store_that_is_away_and_says_so_without_the_message() -> None:
    exporter = InMemoryExporter()
    relay, store, _ = make(telemetry=Telemetry(exporter, ManualClock(), strict=True))
    handler = Handler()
    relay.register(SOURCE, EVIDENCE, "progress.evidence", handler)
    store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    real_claim, failures = store.claim, [3]

    def flaky(source, topics, now):
        if failures[0] > 0:
            failures[0] -= 1
            raise ConnectionError(f"could not reach the database for {CANARY}")
        return real_claim(source, topics, now)

    store.claim = flaky  # type: ignore[method-assign]

    async def scenario() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(relay.run_forever(stop, poll_interval_s=0.005))
        await asyncio.sleep(0.3)
        stop.set()
        await asyncio.wait_for(task, 1.0)

    run(scenario())
    assert len(handler.rows) == 1 and failures[0] == 0
    errors = [f for f in exporter.forms() if f["name"] == "unhandled.error"]
    assert len(errors) == 3 and all(e["attributes"]["error.type"] == "ConnectionError" for e in errors) and CANARY not in exporter.text()  # type: ignore[index]
