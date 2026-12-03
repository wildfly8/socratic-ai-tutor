"""Scheduled jobs: what the contexts register, and the scheduler that runs each once per slot across processes
(specs/009-platform FR-PLT-15, T052; PLT-D26).

A context hands the composition root `Job`s: a stable name, a `Schedule` (an interval, a time of day, or a weekday and a time, in a
named zone) and an async body that takes no argument. The body is **idempotent**: it does what is due *now* (render the week's reports
that are not rendered, expire the offers that are due), so that a run that is repeated, taken over or caught up late does no harm.
`Scheduler.serve` polls the store; for each job it works out the *slot* it is due in (`domain.schedule.latest_slot`) and asks the store
to begin that slot's run. The store is where processes agree: one begins a (job, slot) and the others are told no. So any number of
processes may serve the same jobs, and the work is done by whichever notices first.

A failed attempt is tried again after the policy's wait (three attempts: a minute, five minutes, then given up for that slot); a body
may ask for a longer wait (`RetryLater`) or say that it will not succeed (`GiveUp`); an attempt that runs longer than the job's timeout
counts as failed; an attempt that was cancelled (the process is stopping) is put back at once for the next poll. A process that dies in
the middle of a run leaves it `running`, and another process takes it over when the run's lease (the job's timeout and a minute) is
over; a run that is taken over and then finishes late does not overwrite the run that took over (the store compares the attempt).
Nothing of what a body raised is kept but its type's name.

Per-process work, such as `UsageRecorder.flush`, is not a job: every process has its own and must run it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Protocol

from socratic_ai_tutor.shared.clock import Clock

from ..domain.outbox import Retry, RetryPolicy, decide, failure_code
from ..domain.schedule import Daily, Every, Schedule, Weekly, check_name, latest_slot
from ..domain.telemetry import Level
from .telemetry import Telemetry

__all__ = ["JOB_RETRY", "Job", "JobStore", "Run", "RunOutcome", "RunRecord", "Scheduler"]

MAX_BACKOFF_S = 30.0  # the longest the loop waits for a store that is away
LEASE_MARGIN_S = 60.0  # what a run's lease is longer than its job's timeout
JOB_RETRY = RetryPolicy(max_attempts=3, base_delay_s=60.0, factor=5.0, max_delay_s=3600.0)


class RunOutcome(Enum):
    OK = "ok"
    RETRY = "retry"  # failed, and will be tried again
    FAILED = "failed"  # failed for good, for that slot


@dataclass(frozen=True)
class Job:
    name: str
    schedule: Schedule
    run: Callable[[], Awaitable[None]]
    timeout_s: float = 600.0

    def __post_init__(self) -> None:
        check_name(self.name)
        if not isinstance(self.schedule, Every | Daily | Weekly):
            raise ValueError("a schedule is Every, Daily or Weekly")
        if not callable(self.run):
            raise ValueError("a job's body is an async function without arguments")
        if isinstance(self.timeout_s, bool) or not isinstance(self.timeout_s, int | float) or not self.timeout_s > 0:
            raise ValueError("a timeout is a positive number of seconds")


@dataclass(frozen=True)
class Run:
    """What one attempt came to (the code is a type's name or a code the body gave, never a message)."""

    name: str
    slot: datetime
    attempt: int
    outcome: RunOutcome
    code: str | None


@dataclass(frozen=True)
class RunRecord:
    """A row of the table of runs, as an operator reads it."""

    name: str
    slot: datetime
    attempts: int
    started_at: datetime
    finished_at: datetime | None
    outcome: str  # running, ok, retry, failed
    code: str | None
    next_attempt_at: datetime | None


class JobStore(Protocol):
    async def begin(self, name: str, slot: datetime, now: datetime, lease_s: float) -> int | None:
        """Take the run of (`name`, `slot`) and return its attempt number from 1, or None when another process has it: it is running within
        its lease, it is done, it was given up on, or it waits for its next attempt. A run that is `retry` and due, or `running` past its
        lease, is taken over as its next attempt."""

    async def end(
        self, name: str, slot: datetime, attempt: int, now: datetime, outcome: str, code: str | None, next_attempt_at: datetime | None
    ) -> None:
        """Record how the attempt ended; nothing if the run is no longer this attempt's (another process took it over)."""

    async def requeue(self, name: str, now: datetime) -> int:
        """Put the latest slot's run of `name` back for one more attempt, due now, if it was given up on; the number put back (0 or 1)."""

    async def recent(self, name: str | None, limit: int) -> Sequence[RunRecord]:
        """The latest runs of `name`, or of every job, newest slot first."""


@dataclass(frozen=True)
class _Verdict:
    outcome: RunOutcome
    code: str | None
    next_attempt_at: datetime | None


class Scheduler:
    def __init__(self, store: JobStore, clock: Clock, *, policy: RetryPolicy = JOB_RETRY, telemetry: Telemetry | None = None) -> None:
        self._store, self._clock, self._policy, self._telemetry = store, clock, policy, telemetry
        self._jobs: dict[str, Job] = {}

    def register(self, job: Job) -> None:
        if job.name in self._jobs:
            raise ValueError("a job is registered once")
        self._jobs[job.name] = job

    def names(self) -> tuple[str, ...]:
        return tuple(self._jobs)

    async def run_due(self) -> tuple[Run, ...]:
        """One poll: every job that is due in a slot nobody has begun is run, one after another, in the order they were registered. A store
        that is away raises (`serve` waits and asks again); a job that fails does not."""
        ran: list[Run] = []
        for job in self._jobs.values():
            now = self._clock.now()
            result = await self._attempt(job, latest_slot(job.schedule, now), now)
            if result is not None:
                ran.append(result)
        return tuple(ran)

    async def serve(self, stop: asyncio.Event, *, poll_interval_s: float = 15.0) -> None:
        """Poll until `stop` is set. A store that is away is waited for, longer each time (at most 30 seconds); nothing but `stop` ends the
        loop."""
        failures = 0
        while not stop.is_set():
            try:
                await self.run_due()
                failures = 0
            except Exception as error:  # noqa: BLE001  (the loop must outlive a store that is away; the error is summarised, not read)
                failures += 1
                if self._telemetry is not None:
                    self._telemetry.log(Level.ERROR, "unhandled.error", error=error, node="job.scheduler")
            wait = min(poll_interval_s * 2 ** min(failures, 8), MAX_BACKOFF_S) if failures else poll_interval_s
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=wait)

    # -- one attempt -------------------------------------------------------------------------------------------------------

    async def _attempt(self, job: Job, slot: datetime, now: datetime) -> Run | None:
        attempt = await self._store.begin(job.name, slot, now, job.timeout_s + LEASE_MARGIN_S)
        if attempt is None:
            return None
        t = self._telemetry
        scope = t.span("job.run", t.attrs(component=job.name, attempt=attempt), node="job.run") if t is not None else None
        if scope is not None:
            scope.__enter__()
        failure: BaseException | None = None
        try:
            async with asyncio.timeout(job.timeout_s):
                await job.run()
        except BaseException as caught:  # noqa: BLE001  (every way out of a body is recorded; cancellation is raised again below)
            failure = caught
        finished = self._clock.now()
        verdict = self._judge(failure, attempt, finished)
        if scope is not None and t is not None:
            scope.add(t.attrs(outcome=verdict.outcome))
            scope.__exit__(type(failure) if failure else None, failure, failure.__traceback__ if failure else None)
            t.count("job.runs", t.attrs(component=job.name, outcome=verdict.outcome))
        await asyncio.shield(
            self._store.end(job.name, slot, attempt, finished, verdict.outcome.value, verdict.code, verdict.next_attempt_at))
        if failure is not None and not isinstance(failure, Exception):
            raise failure  # a cancellation or an interrupt: recorded, and the process is going down
        return Run(job.name, slot, attempt, verdict.outcome, verdict.code)

    def _judge(self, failure: BaseException | None, attempt: int, now: datetime) -> _Verdict:
        # imported here: `contracts` re-exports `Job` from this module, so importing the package while this module loads is a cycle
        from socratic_ai_tutor.platform.contracts.outbox import GiveUp, RetryLater
        if failure is None:
            return _Verdict(RunOutcome.OK, None, None)
        if not isinstance(failure, Exception):  # cancelled or interrupted: the process is stopping, so another may take the slot at once
            return _Verdict(RunOutcome.RETRY, "cancelled", now)
        if isinstance(failure, GiveUp):
            return _Verdict(RunOutcome.FAILED, failure.code, None)
        if isinstance(failure, RetryLater):
            code, again = failure.code, decide(self._policy, attempt, requested_delay_s=failure.delay_s)
        elif isinstance(failure, TimeoutError):
            code, again = "timeout", decide(self._policy, attempt)
        else:
            code, again = failure_code(failure), decide(self._policy, attempt)
        if isinstance(again, Retry):
            return _Verdict(RunOutcome.RETRY, code, now + timedelta(seconds=again.delay_s))
        return _Verdict(RunOutcome.FAILED, code, None)
