"""The store of class timers in PostgreSQL (specs/009-platform FR-PLT-19, T065, PLT-D31): the table `public.class_timers`
(`migrations/0005_platform_class_timers.sql`), a class table under forced row-level security on `app.class_id` (PLT-P2 S8).

Every method opens a `scoped_transaction` for the class's `ClassScope`, so a statement sees that class's timers and no other's. A claim
is one
statement with `FOR UPDATE SKIP LOCKED`: two sweeps that claim at the same instant take different timers, and a timer whose lease has not
lapsed
is taken by no one. `arm_in` writes a timer in a transaction the caller already holds (the class store's, which has set `app.class_id`),
so that
a deadline and the event that sets it commit together (`011` FAC-P2 S-P2.3).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from arkacademy.shared.scope import ClassScope

from ..application.class_timers import TimerStore
from ..application.scope import scoped_transaction
from ..domain.class_timers import Timer, TimerKind, TimerState
from ..domain.scoped import class_of
from .pg_connect import borrowed

__all__ = ["PgTimerStore"]

_ARM = """
INSERT INTO public.class_timers (class_id, timer_id, kind, due_at) VALUES ($1, $2, $3, $4)
ON CONFLICT (class_id, timer_id) DO NOTHING
"""
_CLAIM = """
WITH due AS (
    SELECT class_id, timer_id FROM public.class_timers
     WHERE class_id = $1 AND due_at <= $2 AND (state = 'armed' OR (state = 'claimed' AND claimed_until <= $2))
     ORDER BY due_at, timer_id
     LIMIT $4
       FOR UPDATE SKIP LOCKED
)
UPDATE public.class_timers t
   SET state = 'claimed', claimed_until = $2 + make_interval(secs => $3::double precision), attempts = t.attempts + 1
  FROM due WHERE t.class_id = due.class_id AND t.timer_id = due.timer_id
RETURNING t.class_id, t.timer_id, t.kind, t.due_at, t.state, t.claimed_until, t.fired_at, t.attempts
"""
_FIRE = """
UPDATE public.class_timers SET state = 'fired', claimed_until = NULL, fired_at = $3
 WHERE class_id = $1 AND timer_id = $2 AND state = 'claimed'
"""
_RELEASE = """
UPDATE public.class_timers SET state = 'armed', claimed_until = NULL
 WHERE class_id = $1 AND timer_id = $2 AND state = 'claimed'
"""
_CANCEL = """
UPDATE public.class_timers SET state = 'cancelled', claimed_until = NULL WHERE class_id = $1 AND state IN ('armed', 'claimed')
"""
_GET = """
SELECT class_id, timer_id, kind, due_at, state, claimed_until, fired_at, attempts FROM public.class_timers WHERE class_id = $1 AND
timer_id = $2
"""

Connect = Callable[[], Awaitable[Any]]
Release = Callable[[Any], Awaitable[None]]


def _timer(row: Any) -> Timer:
    return Timer(row["class_id"], row["timer_id"], TimerKind(row["kind"]), row["due_at"], TimerState(row["state"]), row["claimed_until"],
                 row["fired_at"], row["attempts"])


def _count(done: str) -> int:
    return int(done.rpartition(" ")[2])  # "UPDATE 1"


class PgTimerStore(TimerStore):
    def __init__(self, connect: Connect, release: Release | None = None) -> None:
        self._connect, self._release = connect, release

    @staticmethod
    async def arm_in(connection: Any, timer: Timer) -> bool:
        """Arm a timer in the caller's own transaction, which has set `app.class_id` for the timer's class; False when it was already
        armed."""
        return _count(await connection.execute(_ARM, timer.class_id, timer.timer_id, timer.kind.value, timer.due_at)) == 1

    async def arm(self, scope: ClassScope, timer: Timer) -> bool:
        if timer.class_id != class_of(scope):
            raise ValueError("a timer is armed under its own class's scope")
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            return await self.arm_in(connection, timer)

    async def claim_due(self, scope: ClassScope, now: datetime, lease_s: float, limit: int) -> list[Timer]:
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            rows = await connection.fetch(_CLAIM, class_of(scope), now, lease_s, limit)
        return sorted((_timer(r) for r in rows), key=lambda t: (t.due_at, t.timer_id))

    async def mark_fired(self, scope: ClassScope, timer_id: str, now: datetime) -> bool:
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            return _count(await connection.execute(_FIRE, class_of(scope), timer_id, now)) == 1

    async def release(self, scope: ClassScope, timer_id: str) -> bool:
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            return _count(await connection.execute(_RELEASE, class_of(scope), timer_id)) == 1

    async def cancel_class(self, scope: ClassScope) -> int:
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            return _count(await connection.execute(_CANCEL, class_of(scope)))

    async def get(self, scope: ClassScope, timer_id: str) -> Timer | None:
        async with borrowed(self._connect, self._release) as connection, scoped_transaction(connection, scope):
            row = await connection.fetchrow(_GET, class_of(scope), timer_id)
        return None if row is None else _timer(row)
