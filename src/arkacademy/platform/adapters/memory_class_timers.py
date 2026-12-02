"""The store of class timers in memory: what a context's tests and a development run use in place of PostgreSQL, and the reference that
`tests/integration/platform/test_class_timers_pg.py` holds the SQL to (specs/009-platform FR-PLT-19, T065, PLT-D31).

Every call is made under a `ClassScope` and sees that class's timers only, as the table does under forced row-level security on
`app.class_id`.
"""

from __future__ import annotations

from datetime import datetime

from arkacademy.shared.scope import ClassScope

from ..application.class_timers import TimerStore
from ..domain import class_timers as rules
from ..domain.class_timers import Timer
from ..domain.scoped import class_of

__all__ = ["MemoryTimerStore"]


class MemoryTimerStore(TimerStore):
    def __init__(self) -> None:
        self.timers: dict[tuple[str, str], Timer] = {}

    async def arm(self, scope: ClassScope, timer: Timer) -> bool:
        key = (class_of(scope), timer.timer_id)
        if timer.class_id != key[0]:
            raise ValueError("a timer is armed under its own class's scope")
        existing = self.timers.get(key)
        self.timers[key] = rules.arm(existing, timer)
        return existing is None

    async def claim_due(self, scope: ClassScope, now: datetime, lease_s: float, limit: int) -> list[Timer]:
        class_id = class_of(scope)
        due = sorted(
            (t for (c, _), t in self.timers.items() if c == class_id and rules.is_due(t, now)), key=lambda t: (t.due_at, t.timer_id)
        )[:limit]
        claimed = []
        for timer in due:
            taken = rules.claim(timer, now, lease_s)
            assert taken is not None
            self.timers[(class_id, timer.timer_id)] = taken
            claimed.append(taken)
        return claimed

    async def mark_fired(self, scope: ClassScope, timer_id: str, now: datetime) -> bool:
        key = (class_of(scope), timer_id)
        found = self.timers.get(key)
        fired = rules.fire(found, now) if found is not None else None
        if fired is None:
            return False
        self.timers[key] = fired
        return True

    async def release(self, scope: ClassScope, timer_id: str) -> bool:
        key = (class_of(scope), timer_id)
        found = self.timers.get(key)
        released = rules.release(found) if found is not None else None
        if released is None:
            return False
        self.timers[key] = released
        return True

    async def cancel_class(self, scope: ClassScope) -> int:
        class_id = class_of(scope)
        count = 0
        for key, timer in list(self.timers.items()):
            cancelled = rules.cancel(timer) if key[0] == class_id else None
            if cancelled is not None:
                self.timers[key] = cancelled
                count += 1
        return count

    async def get(self, scope: ClassScope, timer_id: str) -> Timer | None:
        return self.timers.get((class_of(scope), timer_id))
