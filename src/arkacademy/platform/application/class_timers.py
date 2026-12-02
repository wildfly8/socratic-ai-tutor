"""Class timers and the scheduled jobs behind them (specs/009-platform FR-PLT-19, PLT-D31, T065; `011` FAC-D21, FAC-P2, FAC-P4).

`ClassTimers` is what `011` arms a deadline through. `class_jobs` is what the composition root registers on the scheduler of PLT-D26:

- `class.timer_sweep` (every 5 s): for each running class, claim its due timers and deliver them to the consumer (`TimerSink`, `011`'s
  `Tick`), then
  mark each fired. A delivery that fails puts its timer back, due again at the next sweep; a process that dies holding claims loses
  nothing: the
  lease lapses and the next sweep claims them again. Delivery is at least once and a consumer applies a timer once by its id.
- `class.orphan_sweep` (every 10 s): a class whose runner has not heartbeaten within its bound is ended with a hand-back to the teacher.
- `class.ledger_close` (every minute): the classes that ended have their leases released and their minutes charged (`004` FAM-I2); their
  timers are cancelled.
- `class.audit` (nightly): the audit of `005`/`004` SC-FAM-4; a finding is counted and logged, never quoted.

Every timer operation is made under the class's own `ClassScope` (`app.class_id`, PLT-P2 S8): the sweep reaches no class it is not told
is running, so
it needs no role that crosses classes. The scheduler's own `Every` slots make sure that only one process runs a sweep for a given
instant, and the
claim's lease makes sure that two sweeps never hold one timer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Protocol

from arkacademy.platform.contracts.jobs import Job
from arkacademy.shared.clock import Clock
from arkacademy.shared.scope import ClassScope

from ..domain.class_timers import Timer, TimerKind
from ..domain.schedule import Daily, Every
from ..domain.telemetry import Level
from .telemetry import Telemetry

__all__ = [
    "AUDIT_ZONE", "ClassAudit", "ClassLedger", "ClassOps", "ClassTimers", "RunningClass", "RunningClasses", "TimerSink", "TimerStore",
    "class_jobs",
]

AUDIT_ZONE = "Asia/Seoul"
AUDIT_AT = time(3, 30)  # in Korea's night; the classes are in Korea's evening (Pacific morning)
BATCH = 50


@dataclass(frozen=True)
class RunningClass:
    """A class that is running now and when its runner last said it was alive."""

    scope: ClassScope
    heartbeat_at: datetime


class TimerStore(Protocol):
    """Where timers live, for a class at a time (every method is made under that class's own scope)."""

    async def arm(self, scope: ClassScope, timer: Timer) -> bool:
        """Store the timer; False when a timer of that id is already there (arming is idempotent) and nothing changed."""

    async def claim_due(self, scope: ClassScope, now: datetime, lease_s: float, limit: int) -> Sequence[Timer]:
        """Claim up to `limit` timers that are due, earliest first, each for `lease_s` seconds; two callers never hold the same live
        claim."""

    async def mark_fired(self, scope: ClassScope, timer_id: str, now: datetime) -> bool:
        """Mark a claimed timer fired; False when it was not claimed (already fired, cancelled or released): a double fire is a no-op."""

    async def release(self, scope: ClassScope, timer_id: str) -> bool:
        """Put a claimed timer back as armed, due again at once."""

    async def cancel_class(self, scope: ClassScope) -> int:
        """Cancel every armed or claimed timer of the class (it ended); how many."""

    async def get(self, scope: ClassScope, timer_id: str) -> Timer | None: ...


class TimerSink(Protocol):
    """The consumer of a due timer (`011`'s `Tick(timer_id, now)`), applied once by the timer's id. Raises when it cannot take it: the
    timer is
    delivered again."""

    async def deliver(self, scope: ClassScope, timer: Timer) -> None: ...


class RunningClasses(Protocol):
    async def running(self) -> Sequence[RunningClass]: ...


class ClassOps(Protocol):
    async def hand_back_and_end(self, scope: ClassScope) -> None:
        """End the class with a hand-back to the teacher (its runner is gone). Idempotent."""


class ClassLedger(Protocol):
    async def close_ended(self, now: datetime) -> Sequence[ClassScope]:
        """Release the leases of the classes that ended and charge their minutes (`004` FAM-I2); the classes closed. Idempotent."""


class ClassAudit(Protocol):
    async def run(self, now: datetime) -> int:
        """The nightly audit; how many findings."""


class ClassTimers:
    """What `011` arms deadlines through: `arm(scope, timer_id, kind, at)`. The row is written by the store: in the class store's own
    transaction when
    the caller has one (`PgTimerStore.arm_in`), so that a deadline and the event that sets it commit together."""

    def __init__(self, store: TimerStore, telemetry: Telemetry | None = None) -> None:
        self._store, self._telemetry = store, telemetry

    async def arm(self, scope: ClassScope, timer_id: str, kind: TimerKind, at: datetime) -> bool:
        armed = await self._store.arm(scope, Timer(scope.class_id, timer_id, kind, at))
        if armed and self._telemetry is not None:
            t = self._telemetry
            t.count("class.timers_armed", t.attrs(class_id=scope.class_id, kind=kind))
        return armed

    async def cancel_class(self, scope: ClassScope) -> int:
        return await self._store.cancel_class(scope)


def class_jobs(
    clock: Clock,
    *,
    timers: TimerStore,
    sink: TimerSink,
    classes: RunningClasses,
    ops: ClassOps,
    ledger: ClassLedger,
    audit: ClassAudit,
    telemetry: Telemetry | None = None,
    lease_s: float = 30.0,
    heartbeat_bound_s: float = 30.0,
) -> tuple[Job, ...]:
    """The four jobs of a facilitated class, for the composition root to register (PLT-D26). The scheduler must be served with a poll
    interval of
    at most 5 s for the sweep to keep its slot."""
    if not lease_s > 0 or not heartbeat_bound_s > 0:
        raise ValueError("a lease and a heartbeat bound are positive numbers of seconds")

    async def timer_sweep() -> None:
        for running in await classes.running():
            claimed = await timers.claim_due(running.scope, clock.now(), lease_s, BATCH)
            for timer in claimed:
                try:
                    await sink.deliver(running.scope, timer)
                except Exception as error:  # noqa: BLE001  (the sink is another context's: whatever it raised, the timer is delivered again)
                    await timers.release(running.scope, timer.timer_id)
                    if telemetry is not None:
                        telemetry.log(Level.WARNING, "unhandled.error", telemetry.attrs(class_id=timer.class_id), error=error,
                        node="class.timer_sweep")
                    continue
                if await timers.mark_fired(running.scope, timer.timer_id, clock.now()) and telemetry is not None:
                    telemetry.count("class.timers_fired", telemetry.attrs(class_id=timer.class_id, kind=timer.kind))

    async def orphan_sweep() -> None:
        now = clock.now()
        for running in await classes.running():
            if now - running.heartbeat_at > timedelta(seconds=heartbeat_bound_s):
                await ops.hand_back_and_end(running.scope)
                if telemetry is not None:
                    telemetry.count("class.orphans_ended", telemetry.attrs(class_id=running.scope.class_id))

    async def ledger_close() -> None:
        for scope in await ledger.close_ended(clock.now()):
            await timers.cancel_class(scope)
            if telemetry is not None:
                telemetry.count("class.classes_closed", telemetry.attrs(class_id=scope.class_id))

    async def class_audit() -> None:
        findings = await audit.run(clock.now())
        if findings and telemetry is not None:
            telemetry.count("class.audit_findings", telemetry.attrs(count=findings), findings)

    return (
        Job("class.timer_sweep", Every(5), timer_sweep, timeout_s=4.0),
        Job("class.orphan_sweep", Every(10), orphan_sweep, timeout_s=8.0),
        Job("class.ledger_close", Every(60), ledger_close, timeout_s=50.0),
        Job("class.audit", Daily(AUDIT_AT, AUDIT_ZONE), class_audit, timeout_s=900.0),
    )
