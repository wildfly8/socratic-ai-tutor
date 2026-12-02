"""Class timers: the states and their transitions, the store (in memory), the sweep and the three other jobs of a facilitated class (specs/009-platform
FR-PLT-19, PLT-D31, T065; `011` FAC-D21, FAC-P2). A crash loses no timer; a double fire changes nothing. No clock is waited for. Synthetic ids only."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from arkacademy.platform.adapters.exporters import InMemoryExporter
from arkacademy.platform.adapters.memory_class_timers import MemoryTimerStore
from arkacademy.platform.adapters.memory_jobs import MemoryJobStore
from arkacademy.platform.application.class_timers import (
    AUDIT_AT,
    AUDIT_ZONE,
    ClassTimers,
    RunningClass,
    class_jobs,
)
from arkacademy.platform.application.jobs import Job, RunOutcome, Scheduler
from arkacademy.platform.application.telemetry import Telemetry
from arkacademy.platform.domain.class_timers import Timer, TimerKind, TimerState, arm, cancel, claim, fire, is_due, release
from arkacademy.platform.domain.schedule import Daily, Every
from arkacademy.platform.domain.telemetry import Level, LogRecord, MetricRecord, exported_form
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.scope import ClassScope, OperatorScope

NOW = datetime(2027, 1, 18, 18, 0, tzinfo=UTC)
C1 = ClassScope("class-1", "op-1")  # type: ignore[arg-type]
C2 = ClassScope("class-2", "op-2")  # type: ignore[arg-type]


def timer(timer_id: str = "t-1", *, due: datetime = NOW, class_id: str = "class-1", kind: TimerKind = TimerKind.PHASE, **fields: Any) -> Timer:
    return Timer(class_id, timer_id, kind, due, **fields)


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def refused(build: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build()


# --- the states -----------------------------------------------------------------------------------------------------------------------


def test_a_timer_is_a_class_a_timer_id_a_kind_and_a_time() -> None:
    t = timer()
    assert (t.class_id, t.timer_id, t.kind, t.due_at, t.state, t.claimed_until, t.fired_at, t.attempts) == (
        "class-1", "t-1", TimerKind.PHASE, NOW, TimerState.ARMED, None, None, 0)
    assert {k.value for k in TimerKind} == {"phase", "time_box", "silence", "acknowledgement", "watchdog"}
    assert {s.value for s in TimerState} == {"armed", "claimed", "fired", "cancelled"}
    refused(lambda: timer(class_id="bad id"), "^a class id is a short identifier$")
    refused(lambda: timer("bad id"), "^a timer id is a short identifier$")
    refused(lambda: Timer("class-1", "t-1", "phase", NOW), "^a timer has a kind and a state$")  # type: ignore[arg-type]
    refused(lambda: Timer("class-1", "t-1", TimerKind.PHASE, NOW, "armed"), "^a timer has a kind and a state$")  # type: ignore[arg-type]
    refused(lambda: timer(due=datetime(2027, 1, 18, 18, 0)), "^a timer's due time is a timezone-aware time$")
    refused(lambda: timer(due="soon"), "^a timer's due time is a timezone-aware time$")  # type: ignore[arg-type]
    refused(lambda: timer(state=TimerState.CLAIMED), "^a timer is claimed exactly when it has a lease$")
    refused(lambda: timer(claimed_until=NOW), "^a timer is claimed exactly when it has a lease$")
    refused(lambda: timer(state=TimerState.FIRED), "^a timer is fired exactly when it has a time of firing$")
    refused(lambda: timer(fired_at=NOW), "^a timer is fired exactly when it has a time of firing$")
    refused(lambda: timer(state=TimerState.CLAIMED, claimed_until=datetime(2027, 1, 1)), "^a lease's end is a timezone-aware time$")
    refused(lambda: timer(state=TimerState.FIRED, fired_at=datetime(2027, 1, 1)), "^a time of firing is a timezone-aware time$")
    refused(lambda: timer(attempts=-1), "^attempts are a non-negative count$")
    refused(lambda: timer(attempts=True), "^attempts are a non-negative count$")
    refused(lambda: timer(attempts=1.0), "^attempts are a non-negative count$")  # type: ignore[arg-type]


def test_arming_is_idempotent_and_the_first_timer_is_the_timer() -> None:
    first, again = timer(due=NOW), timer(due=NOW + timedelta(hours=1))
    assert arm(None, first) is first and arm(first, again) is first
    fired = replace(first, state=TimerState.FIRED, fired_at=NOW)
    assert arm(fired, first) is fired  # a fired timer stays fired


def test_a_timer_is_due_when_armed_and_past_its_time_or_when_its_claim_has_lapsed() -> None:
    assert is_due(timer(due=NOW), NOW) and is_due(timer(due=NOW), NOW + timedelta(seconds=1))
    assert not is_due(timer(due=NOW + timedelta(seconds=1)), NOW)
    live = timer(state=TimerState.CLAIMED, claimed_until=NOW + timedelta(seconds=1))
    assert not is_due(live, NOW) and is_due(live, NOW + timedelta(seconds=1)) and is_due(live, NOW + timedelta(seconds=2))
    assert not is_due(timer(due=NOW + timedelta(hours=1), state=TimerState.CLAIMED, claimed_until=NOW - timedelta(minutes=1)), NOW)
    assert not is_due(timer(state=TimerState.FIRED, fired_at=NOW), NOW + timedelta(days=1))
    assert not is_due(timer(state=TimerState.CANCELLED), NOW + timedelta(days=1))


def test_claiming_takes_a_lease_and_counts_the_attempt() -> None:
    claimed = claim(timer(), NOW, 30.0)
    assert claimed is not None and claimed.state is TimerState.CLAIMED and claimed.claimed_until == NOW + timedelta(seconds=30) and claimed.attempts == 1
    assert claim(claimed, NOW + timedelta(seconds=29), 30.0) is None  # another sweep's live claim
    again = claim(claimed, NOW + timedelta(seconds=30), 10.0)
    assert again is not None and again.attempts == 2 and again.claimed_until == NOW + timedelta(seconds=40)
    assert claim(timer(due=NOW + timedelta(seconds=1)), NOW, 30.0) is None
    for bad in (0, -1, float("nan")):
        refused(lambda lease=bad: claim(timer(), NOW, lease), "^a lease is a positive number of seconds$")


def test_firing_needs_a_claim_and_a_second_fire_is_a_no_op() -> None:
    claimed = claim(timer(), NOW, 30.0)
    assert claimed is not None
    fired = fire(claimed, NOW + timedelta(seconds=2))
    assert fired is not None and fired.state is TimerState.FIRED and fired.fired_at == NOW + timedelta(seconds=2) and fired.claimed_until is None
    assert fire(fired, NOW + timedelta(seconds=3)) is None
    assert fire(timer(), NOW) is None and fire(timer(state=TimerState.CANCELLED), NOW) is None


def test_a_failed_delivery_is_released_and_due_again_at_once_and_only_a_claimed_timer_is_released() -> None:
    claimed = claim(timer(), NOW, 30.0)
    assert claimed is not None
    back = release(claimed)
    assert back is not None and back.state is TimerState.ARMED and back.claimed_until is None and back.attempts == 1 and is_due(back, NOW)
    assert release(timer()) is None and release(timer(state=TimerState.FIRED, fired_at=NOW)) is None


def test_cancelling_ends_an_armed_or_claimed_timer_and_nothing_else() -> None:
    cancelled = cancel(timer())
    assert cancelled is not None and cancelled.state is TimerState.CANCELLED
    claimed = claim(timer(), NOW, 30.0)
    assert claimed is not None
    held = cancel(claimed)
    assert held is not None and held.state is TimerState.CANCELLED and held.claimed_until is None
    assert cancel(cancelled) is None and cancel(timer(state=TimerState.FIRED, fired_at=NOW)) is None


# --- the store ------------------------------------------------------------------------------------------------------------------------


def test_the_memory_store_arms_once_claims_due_timers_in_order_and_fires_once() -> None:
    store = MemoryTimerStore()
    assert run(store.arm(C1, timer("b", due=NOW))) is True
    assert run(store.arm(C1, timer("b", due=NOW + timedelta(hours=1)))) is False  # idempotent
    run(store.arm(C1, timer("a", due=NOW)))
    run(store.arm(C1, timer("c", due=NOW - timedelta(seconds=5))))
    run(store.arm(C1, timer("later", due=NOW + timedelta(seconds=1))))
    run(store.arm(C2, timer("a", due=NOW, class_id="class-2")))
    claimed = run(store.claim_due(C1, NOW, 30.0, 2))
    assert [t.timer_id for t in claimed] == ["c", "a"] and all(t.state is TimerState.CLAIMED for t in claimed)
    assert [t.timer_id for t in run(store.claim_due(C1, NOW, 30.0, 10))] == ["b"]  # the claims held are not taken again
    assert run(store.claim_due(C1, NOW, 30.0, 10)) == []
    assert [t.timer_id for t in run(store.claim_due(C1, NOW + timedelta(seconds=31), 30.0, 10))] == ["c", "a", "b", "later"]
    assert run(store.mark_fired(C1, "a", NOW)) is True and run(store.mark_fired(C1, "a", NOW)) is False
    assert run(store.mark_fired(C1, "nope", NOW)) is False
    assert (run(store.get(C1, "a")) or timer()).state is TimerState.FIRED and run(store.get(C1, "zz")) is None
    assert (run(store.get(C2, "a")) or timer()).state is TimerState.ARMED  # another class's timer is untouched


def test_the_memory_store_reads_one_class_at_a_time_and_refuses_another_scope() -> None:
    store = MemoryTimerStore()
    run(store.arm(C1, timer("a")))
    assert run(store.claim_due(C2, NOW, 30.0, 10)) == [] and run(store.get(C2, "a")) is None
    refused(lambda: run(store.arm(C2, timer("x"))), "^a timer is armed under its own class's scope$")
    for bad in (OperatorScope("op-1"), "class-1", None):  # type: ignore[arg-type]
        for call in (
            lambda s=bad: store.arm(s, timer("x")), lambda s=bad: store.claim_due(s, NOW, 30.0, 1), lambda s=bad: store.mark_fired(s, "a", NOW),
            lambda s=bad: store.release(s, "a"), lambda s=bad: store.cancel_class(s), lambda s=bad: store.get(s, "a"),
        ):
            with pytest.raises(Exception, match="^a class-level table is reached under a ClassScope$"):
                run(call())


def test_a_released_timer_is_due_again_and_a_cancelled_class_has_no_due_timer() -> None:
    store = MemoryTimerStore()
    run(store.arm(C1, timer("a")))
    run(store.arm(C1, timer("b")))
    run(store.arm(C2, timer("a", class_id="class-2")))
    assert [t.timer_id for t in run(store.claim_due(C1, NOW, 30.0, 10))] == ["a", "b"]
    assert run(store.release(C1, "a")) is True and run(store.release(C1, "a")) is False and run(store.release(C1, "nope")) is False
    assert [t.timer_id for t in run(store.claim_due(C1, NOW, 30.0, 10))] == ["a"]
    run(store.mark_fired(C1, "a", NOW))
    assert run(store.cancel_class(C1)) == 1  # b is claimed and cancelled; a is fired and stays
    assert run(store.cancel_class(C1)) == 0
    assert run(store.claim_due(C1, NOW + timedelta(hours=1), 30.0, 10)) == [] and (run(store.get(C1, "a")) or timer()).state is TimerState.FIRED
    assert (run(store.get(C2, "a")) or timer()).state is TimerState.ARMED


# --- the facade 011 arms through ---------------------------------------------------------------------------------------------------------------


def test_arming_through_the_facade_is_idempotent_and_counted_once() -> None:
    clock, exporter = ManualClock(NOW), InMemoryExporter()
    store = MemoryTimerStore()
    timers = ClassTimers(store, Telemetry(exporter, clock, strict=True))
    assert run(timers.arm(C1, "t-1", TimerKind.SILENCE, NOW)) is True and run(timers.arm(C1, "t-1", TimerKind.SILENCE, NOW)) is False
    armed = [r for r in exporter.records if isinstance(r, MetricRecord) and r.name == "class.timers_armed"]
    assert [exported_form(m)["attributes"] for m in armed] == [{"class_id": "class-1", "kind": "silence"}]
    assert (run(store.get(C1, "t-1")) or timer()).kind is TimerKind.SILENCE
    assert run(ClassTimers(store).arm(C1, "t-2", TimerKind.WATCHDOG, NOW)) is True  # no telemetry is fine
    assert run(timers.cancel_class(C1)) == 2


# --- the jobs ---------------------------------------------------------------------------------------------------------------------------------


class Sink:
    def __init__(self, failing: set[str] | None = None) -> None:
        self.delivered: list[tuple[str, str]] = []
        self.failing = failing or set()

    async def deliver(self, scope: ClassScope, t: Timer) -> None:
        if t.timer_id in self.failing:
            raise RuntimeError("the runner said: a child's words")
        self.delivered.append((scope.class_id, t.timer_id))


class Classes:
    def __init__(self, running: Sequence[RunningClass] = ()) -> None:
        self.listed = list(running)

    async def running(self) -> Sequence[RunningClass]:
        return self.listed


class Ops:
    def __init__(self) -> None:
        self.ended: list[str] = []

    async def hand_back_and_end(self, scope: ClassScope) -> None:
        self.ended.append(scope.class_id)


class Ledger:
    def __init__(self, closed: Sequence[ClassScope] = ()) -> None:
        self.closed, self.asked = list(closed), []

    async def close_ended(self, now: datetime) -> Sequence[ClassScope]:
        self.asked.append(now)
        return self.closed


class Audit:
    def __init__(self, findings: int = 0) -> None:
        self.findings, self.asked = findings, []

    async def run(self, now: datetime) -> int:
        self.asked.append(now)
        return self.findings


def jobs_of(**parts: Any) -> tuple[dict[str, Job], ManualClock, InMemoryExporter, dict[str, Any]]:
    clock, exporter = ManualClock(NOW), InMemoryExporter()
    given = {"timers": MemoryTimerStore(), "sink": Sink(), "classes": Classes([RunningClass(C1, NOW)]), "ops": Ops(), "ledger": Ledger(), "audit": Audit(), **parts}
    jobs = class_jobs(clock, telemetry=Telemetry(exporter, clock, strict=True), **given)
    return {job.name: job for job in jobs}, clock, exporter, given


def metric_names(exporter: InMemoryExporter) -> list[tuple[str, Any]]:
    return [(r.name, exported_form(r)["attributes"]) for r in exporter.records if isinstance(r, MetricRecord)]


def test_the_four_jobs_of_a_facilitated_class_are_named_and_scheduled() -> None:
    jobs, _, _, _ = jobs_of()
    assert list(jobs) == ["class.timer_sweep", "class.orphan_sweep", "class.ledger_close", "class.audit"]
    assert jobs["class.timer_sweep"].schedule == Every(5) and jobs["class.timer_sweep"].timeout_s == 4.0
    assert jobs["class.orphan_sweep"].schedule == Every(10) and jobs["class.orphan_sweep"].timeout_s == 8.0
    assert jobs["class.ledger_close"].schedule == Every(60) and jobs["class.ledger_close"].timeout_s == 50.0
    assert jobs["class.audit"].schedule == Daily(AUDIT_AT, AUDIT_ZONE) and jobs["class.audit"].timeout_s == 900.0
    assert (AUDIT_AT.hour, AUDIT_AT.minute, AUDIT_ZONE) == (3, 30, "Asia/Seoul")
    for bad in ({"lease_s": 0}, {"heartbeat_bound_s": 0}, {"lease_s": -1.0}):
        with pytest.raises(ValueError, match="^a lease and a heartbeat bound are positive numbers of seconds$"):
            jobs_of(**bad)


def test_the_sweep_delivers_each_due_timer_once_and_marks_it_fired() -> None:
    sink, store = Sink(), MemoryTimerStore()
    jobs, clock, exporter, _ = jobs_of(sink=sink, timers=store)
    for t in (timer("b", due=NOW), timer("a", due=NOW - timedelta(seconds=2)), timer("later", due=NOW + timedelta(seconds=9))):
        run(store.arm(C1, t))
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered == [("class-1", "a"), ("class-1", "b")]
    assert [(run(store.get(C1, i)) or timer()).state for i in ("a", "b", "later")] == [TimerState.FIRED, TimerState.FIRED, TimerState.ARMED]
    run(jobs["class.timer_sweep"].run())  # a double sweep fires nothing again
    assert len(sink.delivered) == 2
    clock.advance(10)
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered[-1] == ("class-1", "later")
    assert metric_names(exporter) == [("class.timers_fired", {"class_id": "class-1", "kind": "phase"})] * 3


def test_the_sweep_serves_every_running_class_and_only_those() -> None:
    sink, store = Sink(), MemoryTimerStore()
    jobs, _, _, _ = jobs_of(sink=sink, timers=store, classes=Classes([RunningClass(C1, NOW), RunningClass(C2, NOW)]))
    run(store.arm(C1, timer("a")))
    run(store.arm(C2, timer("b", class_id="class-2")))
    run(store.arm(ClassScope("class-3", "op-3"), timer("c", class_id="class-3")))  # type: ignore[arg-type]
    run(jobs["class.timer_sweep"].run())
    assert sorted(sink.delivered) == [("class-1", "a"), ("class-2", "b")]


def test_a_delivery_that_fails_puts_its_timer_back_and_the_others_go_on_and_nothing_is_quoted() -> None:
    sink, store = Sink({"a"}), MemoryTimerStore()
    jobs, clock, exporter, _ = jobs_of(sink=sink, timers=store)
    run(store.arm(C1, timer("a")))
    run(store.arm(C1, timer("b")))
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered == [("class-1", "b")]
    assert (run(store.get(C1, "a")) or timer()).state is TimerState.ARMED and (run(store.get(C1, "b")) or timer()).state is TimerState.FIRED
    assert "child's words" not in exporter.text() and '"unhandled.error"' in exporter.text()
    sink.failing.clear()
    clock.advance(5)
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered[-1] == ("class-1", "a")  # delivered at the next sweep


def test_a_crash_loses_no_timer_the_lease_lapses_and_the_next_sweep_delivers_it() -> None:
    sink, store = Sink(), MemoryTimerStore()
    jobs, clock, _, _ = jobs_of(sink=sink, timers=store)
    run(store.arm(C1, timer("a")))
    held = run(store.claim_due(C1, clock.now(), 30.0, 10))  # a process claims it and dies before it delivers or marks it
    assert [t.timer_id for t in held] == ["a"]
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered == []  # the claim is live: another sweep does not take it
    clock.advance(31)
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered == [("class-1", "a")] and (run(store.get(C1, "a")) or timer()).attempts == 2
    run(jobs["class.timer_sweep"].run())
    assert sink.delivered == [("class-1", "a")]  # and a double fire changes nothing


def test_the_scheduler_runs_the_sweep_once_per_slot_across_two_processes() -> None:
    sink, store, scheduled = Sink(), MemoryTimerStore(), MemoryJobStore()
    jobs, clock, _, given = jobs_of(sink=sink, timers=store)
    run(store.arm(C1, timer("a")))
    first, second = Scheduler(scheduled, clock), Scheduler(scheduled, clock)
    for scheduler in (first, second):
        scheduler.register(jobs["class.timer_sweep"])
    ran = run(first.run_due()) + run(second.run_due())
    assert len(ran) == 1 and ran[0].outcome is RunOutcome.OK and sink.delivered == [("class-1", "a")]
    clock.advance(5)
    run(store.arm(C1, timer("b", due=clock.now())))
    assert len(run(second.run_due())) == 1 and sink.delivered[-1] == ("class-1", "b")
    assert given["ops"].ended == []


def test_a_class_whose_runner_has_not_heartbeaten_within_its_bound_is_ended_with_a_hand_back() -> None:
    ops = Ops()
    running = Classes([RunningClass(C1, NOW - timedelta(seconds=30)), RunningClass(C2, NOW - timedelta(seconds=31))])
    jobs, _, exporter, _ = jobs_of(ops=ops, classes=running)
    run(jobs["class.orphan_sweep"].run())
    assert ops.ended == ["class-2"]  # 30 seconds is within the bound; 31 is not
    assert metric_names(exporter) == [("class.orphans_ended", {"class_id": "class-2"})]
    jobs2, _, _, given = jobs_of(ops=Ops(), classes=Classes([RunningClass(C1, NOW - timedelta(seconds=11))]), heartbeat_bound_s=10.0)
    run(jobs2["class.orphan_sweep"].run())
    assert given["ops"].ended == ["class-1"]


def test_the_ledger_close_cancels_the_timers_of_the_classes_it_closed() -> None:
    store, ledger = MemoryTimerStore(), Ledger([C1])
    jobs, clock, exporter, _ = jobs_of(timers=store, ledger=ledger)
    run(store.arm(C1, timer("a")))
    run(store.arm(C2, timer("a", class_id="class-2")))
    run(jobs["class.ledger_close"].run())
    assert ledger.asked == [clock.now()] and (run(store.get(C1, "a")) or timer()).state is TimerState.CANCELLED
    assert (run(store.get(C2, "a")) or timer()).state is TimerState.ARMED
    assert metric_names(exporter) == [("class.classes_closed", {"class_id": "class-1"})]
    run(jobs["class.ledger_close"].run())  # idempotent: nothing is left to cancel
    quiet, _, quiet_exporter, _ = jobs_of(ledger=Ledger())
    run(quiet["class.ledger_close"].run())
    assert metric_names(quiet_exporter) == []


def test_the_nightly_audit_counts_its_findings_and_never_quotes_them() -> None:
    audit = Audit(3)
    jobs, clock, exporter, _ = jobs_of(audit=audit)
    run(jobs["class.audit"].run())
    assert audit.asked == [clock.now()]
    records = [r for r in exporter.records if isinstance(r, MetricRecord)]
    assert [(r.name, r.value, exported_form(r)["attributes"]) for r in records] == [("class.audit_findings", 3, {"count": 3})]
    clean, _, clean_exporter, _ = jobs_of(audit=Audit(0))
    run(clean["class.audit"].run())
    assert metric_names(clean_exporter) == []


def test_the_jobs_run_without_telemetry() -> None:
    store, sink, ops, ledger = MemoryTimerStore(), Sink(), Ops(), Ledger([C1])
    clock = ManualClock(NOW)
    jobs = {j.name: j for j in class_jobs(clock, timers=store, sink=sink, classes=Classes([RunningClass(C1, NOW - timedelta(minutes=5))]), ops=ops,
                                          ledger=ledger, audit=Audit(2))}
    run(store.arm(C1, timer("a")))
    for job in jobs.values():
        run(job.run())
    assert sink.delivered == [("class-1", "a")] and ops.ended == ["class-1"]


def test_the_sweep_claims_a_batch_of_fifty_for_a_lease_of_thirty_seconds_by_default_and_a_short_lease_is_allowed() -> None:
    seen: list[tuple[float, int]] = []

    class Spy(MemoryTimerStore):
        async def claim_due(self, scope: ClassScope, now: datetime, lease_s: float, limit: int) -> list[Timer]:
            seen.append((lease_s, limit))
            return await super().claim_due(scope, now, lease_s, limit)

    jobs, _, _, _ = jobs_of(timers=Spy())
    run(jobs["class.timer_sweep"].run())
    assert seen == [(30.0, 50)]
    seen.clear()
    short, _, _, _ = jobs_of(timers=Spy(), lease_s=0.5, heartbeat_bound_s=0.5)
    run(short["class.timer_sweep"].run())
    assert seen == [(0.5, 50)]


def test_a_failed_delivery_is_logged_as_a_warning_with_the_class_the_node_and_the_errors_type_only() -> None:
    sink, store = Sink({"a"}), MemoryTimerStore()
    jobs, _, exporter, _ = jobs_of(sink=sink, timers=store)
    run(store.arm(C1, timer("a")))
    run(jobs["class.timer_sweep"].run())
    logs = [r for r in exporter.records if isinstance(r, LogRecord)]
    assert len(logs) == 1 and logs[0].level is Level.WARNING and logs[0].event == "unhandled.error"
    shown = exported_form(logs[0])["attributes"]
    assert shown["class_id"] == "class-1" and shown["error.type"] == "RuntimeError" and shown["error.node"] == "class.timer_sweep"  # type: ignore[index]
    assert "child's words" not in exporter.text()
    assert logs[0].error is not None and logs[0].error.type_name == "RuntimeError" and logs[0].error.node == "class.timer_sweep"
