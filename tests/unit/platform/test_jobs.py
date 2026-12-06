"""Scheduled jobs: what runs when, once per slot across processes, the failures and the retries, a run that died, and the loop that keeps
polling (specs/009-platform FR-PLT-15, T052, PLT-D26). The store is in memory; `tests/integration/platform/test_jobs_pg.py` runs the same
scenarios on PostgreSQL. No clock is waited for: a `ManualClock` is moved."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.memory_jobs import MemoryJobStore
from socratic_ai_tutor.platform.application import jobs as jobs_module
from socratic_ai_tutor.platform.application.jobs import Job, Run, RunOutcome, Scheduler
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, RetryLater
from socratic_ai_tutor.platform.domain.outbox import RetryPolicy
from socratic_ai_tutor.platform.domain.schedule import Daily, Every, Weekly
from socratic_ai_tutor.platform.domain.telemetry import Level
from socratic_ai_tutor.shared.clock import ManualClock

START = datetime(2027, 1, 18, 3, 10, tzinfo=UTC)
HOURLY = Every(3600)
POLICY = RetryPolicy(max_attempts=3, base_delay_s=60.0, factor=2.0, max_delay_s=3600.0)


def run(coroutine):
    return asyncio.run(coroutine)


class Work:
    """A job's body: counts its calls, and fails as many times as it is told to."""

    def __init__(self, failures: int = 0, error: BaseException | None = None, pause: float = 0.0) -> None:
        self.calls, self.failures, self.error, self.pause = 0, failures, error or RuntimeError("away: a learner's words"), pause

    async def __call__(self) -> None:
        self.calls += 1
        if self.pause:
            await asyncio.sleep(self.pause)
        if self.failures > 0:
            self.failures -= 1
            raise self.error


def job(work: Callable[[], Awaitable[None]], name: str = "progress.weekly_report", schedule: Any = HOURLY, **options: Any) -> Job:
    return Job(name, schedule, work, **options)


def scheduler(store: MemoryJobStore | None = None, clock: ManualClock | None = None, **options: Any) -> tuple[Scheduler, MemoryJobStore, ManualClock]:
    store, clock = store or MemoryJobStore(), clock or ManualClock(START)
    options.setdefault("policy", POLICY)
    return Scheduler(store, clock, **options), store, clock


# --- what a job is ----------------------------------------------------------------------------------------------------------------


def test_a_job_has_a_name_a_schedule_a_body_and_a_timeout() -> None:
    work = Work()
    made = job(work)
    assert (made.name, made.schedule, made.run, made.timeout_s) == ("progress.weekly_report", HOURLY, work, 600.0)
    assert job(work, timeout_s=5).timeout_s == 5 and job(work, schedule=Daily(time(3, 30), "Asia/Tokyo")).schedule == Daily(time(3, 30), "Asia/Tokyo")
    assert job(work, schedule=Weekly(6, time(18, 0), "Asia/Tokyo")).name == "progress.weekly_report"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "report"}, "a job is named by a code name such as progress.weekly_report, at most 64 characters"),
        ({"name": "Progress.Report"}, "a job is named by a code name such as progress.weekly_report, at most 64 characters"),
        ({"schedule": "hourly"}, "a schedule is Every, Daily or Weekly"),
        ({"schedule": 3600}, "a schedule is Every, Daily or Weekly"),
        ({"run": "not callable"}, "a job's body is an async function without arguments"),
        ({"timeout_s": 0}, "a timeout is a positive number of seconds"),
        ({"timeout_s": -1.0}, "a timeout is a positive number of seconds"),
        ({"timeout_s": True}, "a timeout is a positive number of seconds"),
        ({"timeout_s": "10"}, "a timeout is a positive number of seconds"),
    ],
)
def test_a_job_that_is_not_one_is_refused(changes: dict[str, object], message: str) -> None:
    fields: dict[str, Any] = {"name": "progress.weekly_report", "schedule": HOURLY, "run": Work(), "timeout_s": 600.0}
    with pytest.raises(ValueError, match=f"^{message}$"):
        Job(**{**fields, **changes})


def test_a_job_is_registered_once_and_the_scheduler_lists_what_it_has() -> None:
    sched, _, _ = scheduler()
    sched.register(job(Work()))
    sched.register(job(Work(), name="outcomes.delay_window"))
    assert sched.names() == ("progress.weekly_report", "outcomes.delay_window")  # in the order they were registered
    with pytest.raises(ValueError, match="^a job is registered once$"):
        sched.register(job(Work()))
    assert sched.names() == ("progress.weekly_report", "outcomes.delay_window")


# --- once per slot ----------------------------------------------------------------------------------------------------------------


def test_a_job_runs_once_for_the_slot_it_is_due_in_and_again_for_the_next() -> None:
    sched, store, clock = scheduler()
    work = Work()
    sched.register(job(work))
    first = run(sched.run_due())
    assert first == (Run("progress.weekly_report", datetime(2027, 1, 18, 3, 0, tzinfo=UTC), 1, RunOutcome.OK, None),) and work.calls == 1
    assert run(sched.run_due()) == () and run(sched.run_due()) == () and work.calls == 1  # polled again, the slot is done
    clock.advance(50 * 60)  # 04:00
    second = run(sched.run_due())
    assert [r.slot for r in second] == [datetime(2027, 1, 18, 4, 0, tzinfo=UTC)] and work.calls == 2
    assert [(r.name, r.slot, r.outcome, r.attempts, r.finished_at) for r in run(store.recent(None, 10))] == [
        ("progress.weekly_report", datetime(2027, 1, 18, 4, 0, tzinfo=UTC), "ok", 1, clock.now()),
        ("progress.weekly_report", datetime(2027, 1, 18, 3, 0, tzinfo=UTC), "ok", 1, START),
    ]


def test_a_process_that_was_away_runs_the_latest_slot_once_and_not_every_one_it_missed() -> None:
    sched, store, clock = scheduler()
    work = Work()
    sched.register(job(work, schedule=Daily(time(3, 30), "Asia/Tokyo")))
    clock.advance(30 * 86400)  # a month with no run
    assert len(run(sched.run_due())) == 1 and work.calls == 1 and len(store.runs) == 1


def test_a_job_that_is_not_due_yet_does_not_run_and_each_job_follows_its_own_schedule() -> None:
    sched, _, clock = scheduler()
    hourly, nightly = Work(), Work()
    sched.register(job(hourly))
    sched.register(job(nightly, name="family.nightly_audit", schedule=Daily(time(3, 30), "Asia/Tokyo")))
    # 03:10 UTC on the 18th is 12:10 in Tokyo: the night's 03:30 has passed, so it is due for the slot of that morning
    assert [r.name for r in run(sched.run_due())] == ["progress.weekly_report", "family.nightly_audit"]
    clock.advance(3600)
    assert [r.name for r in run(sched.run_due())] == ["progress.weekly_report"]  # the night's slot is done, the next is tomorrow's
    assert (hourly.calls, nightly.calls) == (2, 1)


def test_two_schedulers_on_one_store_run_a_slot_once_between_them() -> None:
    store, clock = MemoryJobStore(), ManualClock(START)
    one, _, _ = scheduler(store, clock)
    two, _, _ = scheduler(store, clock)
    work_one, work_two = Work(pause=0.01), Work(pause=0.01)
    one.register(job(work_one))
    two.register(job(work_two))

    async def both() -> list[tuple[Run, ...]]:
        return list(await asyncio.gather(one.run_due(), two.run_due()))

    results = run(both())
    assert sorted(len(r) for r in results) == [0, 1] and work_one.calls + work_two.calls == 1


# --- failures ----------------------------------------------------------------------------------------------------------------------


def test_a_job_that_fails_is_tried_again_after_the_policys_wait_and_a_failure_is_a_type_never_a_message() -> None:
    sched, store, clock = scheduler()
    work = Work(failures=2)
    sched.register(job(work))
    [first] = run(sched.run_due())
    assert (first.outcome, first.attempt, first.code) == (RunOutcome.RETRY, 1, "error:runtimeerror")
    assert run(sched.run_due()) == ()  # not before the wait is over
    clock.advance(59)
    assert run(sched.run_due()) == ()
    clock.advance(1)
    [second] = run(sched.run_due())
    assert (second.outcome, second.attempt, second.code) == (RunOutcome.RETRY, 2, "error:runtimeerror")
    clock.advance(119)
    assert run(sched.run_due()) == ()  # the second wait is twice the first
    clock.advance(1)
    [third] = run(sched.run_due())
    assert (third.outcome, third.attempt, third.code) == (RunOutcome.OK, 3, None) and work.calls == 3
    [record] = run(store.recent(None, 5))
    assert (record.outcome, record.attempts, record.code, record.next_attempt_at) == ("ok", 3, None, None)
    assert "learner" not in repr(store.runs)


def test_a_job_that_fails_as_often_as_the_policy_allows_is_given_up_for_that_slot_and_runs_for_the_next() -> None:
    sched, store, clock = scheduler()
    work = Work(failures=99)
    sched.register(job(work))
    outcomes = []
    for _ in range(3):
        outcomes.extend(r.outcome for r in run(sched.run_due()))
        clock.advance(61 * 2)
    assert outcomes == [RunOutcome.RETRY, RunOutcome.RETRY, RunOutcome.FAILED] and work.calls == 3
    assert run(sched.run_due()) == () and work.calls == 3  # nothing more for this slot, however long it waits...
    clock.advance(30 * 60)
    assert run(sched.run_due()) == () and work.calls == 3  # ...even while it is the same hour
    [dead] = [r for r in store.runs.values() if r.outcome == "failed"]
    assert (dead.attempts, dead.code) == (3, "error:runtimeerror")
    clock.advance(3600)  # the next hour's slot is a new run, with its own attempts
    [again] = run(sched.run_due())
    assert (again.attempt, again.outcome) == (1, RunOutcome.RETRY)


def test_a_job_can_say_when_to_come_back_or_that_it_will_not_succeed() -> None:
    sched, store, clock = scheduler()
    sched.register(job(Work(error=RetryLater("upstream_busy", delay_s=600), failures=1)))
    [later] = run(sched.run_due())
    assert (later.outcome, later.code) == (RunOutcome.RETRY, "upstream_busy")
    [record] = run(store.recent(None, 1))
    assert record.next_attempt_at == START + timedelta(seconds=600)  # the longer of its request and the policy's
    clock.advance(599)
    assert run(sched.run_due()) == ()
    clock.advance(1)
    assert [r.outcome for r in run(sched.run_due())] == [RunOutcome.OK]
    other, _, _ = scheduler()
    other.register(job(Work(error=GiveUp("config_missing"), failures=1)))
    [gave_up] = run(other.run_due())
    assert (gave_up.outcome, gave_up.code, gave_up.attempt) == (RunOutcome.FAILED, "config_missing", 1)


def test_a_job_that_takes_longer_than_its_timeout_is_a_failure_of_that_attempt() -> None:
    sched, _, _ = scheduler()
    sched.register(job(Work(pause=5.0), timeout_s=0.01))
    [timed_out] = run(sched.run_due())
    assert (timed_out.outcome, timed_out.code) == (RunOutcome.RETRY, "timeout")


def test_a_job_that_is_cancelled_while_it_runs_is_put_back_for_the_next_poll_and_the_cancellation_goes_on() -> None:
    sched, store, clock = scheduler()
    work = Work(pause=30.0)
    sched.register(job(work))

    async def scenario() -> None:
        task = asyncio.create_task(sched.run_due())
        await asyncio.sleep(0.05)
        assert work.calls == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(scenario())
    [record] = run(store.recent(None, 1))
    assert (record.outcome, record.code, record.attempts) == ("retry", "cancelled", 1) and record.next_attempt_at == clock.now()
    work.pause = 0
    assert [r.outcome for r in run(sched.run_due())] == [RunOutcome.OK]  # a process that is stopping hands the slot over at once


def test_a_run_whose_process_died_is_taken_over_when_its_lease_is_over() -> None:
    store, clock = MemoryJobStore(), ManualClock(START)
    sched, _, _ = scheduler(store, clock)
    work = Work()
    sched.register(job(work, timeout_s=100))
    slot = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)
    assert run(store.begin("progress.weekly_report", slot, clock.now(), 160.0)) == 1  # another process began it and was never heard of again
    assert run(sched.run_due()) == () and work.calls == 0
    clock.advance(159)
    assert run(sched.run_due()) == ()  # the lease is the job's timeout and a minute
    clock.advance(2)
    [taken] = run(sched.run_due())
    assert (taken.attempt, taken.outcome) == (2, RunOutcome.OK) and work.calls == 1


def test_a_run_that_finishes_after_its_lease_does_not_overwrite_the_one_that_took_over() -> None:
    store = MemoryJobStore()
    slot, now = datetime(2027, 1, 18, 3, 0, tzinfo=UTC), START
    assert run(store.begin("a.b", slot, now, 10.0)) == 1
    assert run(store.begin("a.b", slot, now + timedelta(seconds=11), 10.0)) == 2  # taken over
    run(store.end("a.b", slot, 1, now + timedelta(seconds=12), "ok", None, None))  # the first one limps in
    assert store.runs[("a.b", slot)].outcome == "running" and store.runs[("a.b", slot)].attempts == 2
    run(store.end("a.b", slot, 2, now + timedelta(seconds=13), "ok", None, None))
    assert store.runs[("a.b", slot)].outcome == "ok"


# --- the operator's view and putting a run back ----------------------------------------------------------------------------------


def test_a_failed_run_is_put_back_for_one_more_try_and_nothing_else_is() -> None:
    sched, store, clock = scheduler()
    work = Work(failures=3)
    sched.register(job(work))
    for _ in range(3):
        run(sched.run_due())
        clock.advance(200)
    assert [r.outcome for r in store.runs.values()] == ["failed"]
    assert run(store.requeue("progress.weekly_report", clock.now())) == 1
    [record] = run(store.recent("progress.weekly_report", 5))
    assert (record.outcome, record.next_attempt_at, record.attempts) == ("retry", clock.now(), 3)
    [back] = run(sched.run_due())
    assert (back.outcome, back.attempt) == (RunOutcome.OK, 4) and work.calls == 4
    assert run(store.requeue("progress.weekly_report", clock.now())) == 0  # it is done: there is nothing to put back
    assert run(store.requeue("no.such_job", clock.now())) == 0


def test_the_store_lists_the_latest_runs_of_one_job_or_of_all_newest_first_and_at_most_the_limit() -> None:
    sched, store, clock = scheduler()
    sched.register(job(Work()))
    sched.register(job(Work(), name="outcomes.delay_window"))
    for _ in range(3):
        run(sched.run_due())
        clock.advance(3600)
    everything = run(store.recent(None, 100))
    assert len(everything) == 6 and [r.slot for r in everything] == sorted((r.slot for r in everything), reverse=True)
    assert len(run(store.recent(None, 4))) == 4
    only = run(store.recent("outcomes.delay_window", 100))
    assert len(only) == 3 and {r.name for r in only} == {"outcomes.delay_window"}
    assert run(store.recent("no.such_job", 5)) == []


# --- the loop ---------------------------------------------------------------------------------------------------------------------


class Broken(MemoryJobStore):
    """A store that is away for its first `away` calls to `begin`."""

    def __init__(self, away: int) -> None:
        super().__init__()
        self.away, self.tries = away, 0

    async def begin(self, name: str, slot: datetime, now: datetime, lease_s: float) -> int | None:
        self.tries += 1
        if self.tries <= self.away:
            raise ConnectionError("the store is away")
        return await super().begin(name, slot, now, lease_s)


def waits_of(monkeypatch: pytest.MonkeyPatch, sched: Scheduler, passes: int, **options: Any) -> list[float]:
    """The times `serve` waits for between polls, in the polls it makes before it is told to stop (time itself is not waited for)."""
    waited: list[float] = []
    stop = asyncio.Event()

    async def wait_for(awaitable: Any, timeout: float) -> None:
        awaitable.close()
        waited.append(timeout)
        if len(waited) == passes:
            stop.set()

    async def go() -> None:
        monkeypatch.setattr(jobs_module.asyncio, "wait_for", wait_for)
        await sched.serve(stop, **options)

    run(go())
    return waited


def test_the_loop_polls_every_fifteen_seconds_unless_told_another_interval_and_runs_what_is_due() -> None:
    sched, store, _ = scheduler()
    work = Work()
    sched.register(job(work))
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, sched, 3) == [15.0, 15.0, 15.0]
    assert work.calls == 1 and len(store.runs) == 1  # three polls of one slot
    other, _, _ = scheduler()
    other.register(job(Work()))
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, other, 2, poll_interval_s=2.5) == [2.5, 2.5]


def test_a_loop_whose_store_is_away_waits_twice_as_long_each_time_to_a_ceiling_and_starts_again_when_it_is_back() -> None:
    exporter = InMemoryExporter()
    t = Telemetry(exporter, ManualClock(START), strict=True)
    store = Broken(away=3)
    sched, _, _ = scheduler(store, telemetry=t)
    sched.register(job(Work()))
    with pytest.MonkeyPatch.context() as patch:
        waited = waits_of(patch, sched, 5, poll_interval_s=1.0)
    assert waited == [2.0, 4.0, 8.0, 1.0, 1.0]
    errors = [r for r in exporter.records if getattr(r, "event", None) == "unhandled.error"]
    assert len(errors) == 3 and {r.error.node for r in errors if r.error} == {"job.scheduler"} and {r.level for r in errors} == {Level.ERROR}
    assert "away" not in repr(exporter.records)  # the type of the failure, not what it said
    ceiling = Broken(away=99)
    capped, _, _ = scheduler(ceiling)
    capped.register(job(Work()))
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, capped, 4, poll_interval_s=20.0) == [30.0, 30.0, 30.0, 30.0]
    assert jobs_module.MAX_BACKOFF_S == 30.0


# --- what is told about a run --------------------------------------------------------------------------------------------------


def test_a_run_is_told_as_a_span_and_a_count_with_the_jobs_name_and_never_what_it_failed_with() -> None:
    exporter = InMemoryExporter()
    t = Telemetry(exporter, ManualClock(START), strict=True)
    sched, _, clock = scheduler(telemetry=t)
    sched.register(job(Work(failures=1, error=ValueError("the learner said: xylophone canary 93"))))
    run(sched.run_due())
    clock.advance(61)
    run(sched.run_due())
    spans = [r for r in exporter.records if getattr(r, "name", "") == "job.run"]
    shown = [(s.attributes.as_dict(), s.ok) for s in spans]
    assert shown == [
        ({"component": "progress.weekly_report", "outcome": "retry", "attempt": 1}, False),
        ({"component": "progress.weekly_report", "outcome": "ok", "attempt": 2}, True),
    ]
    assert spans[0].error is not None and spans[0].error.type_name == "ValueError" and spans[0].error.node == "job.run"
    counts = [(r.attributes.as_dict(), r.value) for r in exporter.records if getattr(r, "name", "") == "job.runs"]
    assert counts == [({"component": "progress.weekly_report", "outcome": "retry"}, 1), ({"component": "progress.weekly_report", "outcome": "ok"}, 1)]
    assert "xylophone" not in repr(exporter.records) and "canary" not in repr(exporter.records)
