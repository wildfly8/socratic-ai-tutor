"""Row locks with PostgreSQL's semantics, for the in-memory reference implementation (specs/004-family invariants.md, A2).

A transaction takes a lock on a row and keeps it until it ends. Any number of transactions may hold a row `FOR SHARE`; one
holds it `FOR UPDATE` and then no other holds it in any mode. A transaction that waits `FOR UPDATE` goes ahead of later
`FOR SHARE` requests (as PostgreSQL's lock queue does), so a stream of writers cannot keep a revocation waiting for ever.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field


class LockTimeout(Exception):
    """A lock was not granted within the time the transaction was willing to wait (0 means: not at all)."""


class LockModeError(RuntimeError):
    """A gate row was written without holding it `FOR UPDATE`: a defect of the caller (the UPDATE would block or fail)."""


@dataclass
class _Row:
    shared: set[str] = field(default_factory=set)
    exclusive: str | None = None
    waiting_exclusive: int = 0


class RowLocks:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._rows: dict[str, _Row] = {}
        self._held: dict[str, set[str]] = {}

    def acquire_shared(self, key: str, tx_id: str, timeout_s: float | None) -> None:
        with self._changed:
            row = self._rows.setdefault(key, _Row())
            if tx_id in row.shared or row.exclusive == tx_id:
                return
            if not self._changed.wait_for(lambda: row.exclusive is None and row.waiting_exclusive == 0, timeout_s):
                raise LockTimeout("a share lock was not granted in time")
            row.shared.add(tx_id)
            self._held.setdefault(tx_id, set()).add(key)

    def acquire_exclusive(self, key: str, tx_id: str, timeout_s: float | None) -> None:
        with self._changed:
            row = self._rows.setdefault(key, _Row())
            if row.exclusive == tx_id:
                return
            row.waiting_exclusive += 1
            try:
                granted = self._changed.wait_for(
                    lambda: row.exclusive is None and not (row.shared - {tx_id}), timeout_s)
            finally:
                row.waiting_exclusive -= 1
                self._changed.notify_all()  # a waiter that gave up no longer holds later share requests back
            if not granted:
                raise LockTimeout("an exclusive lock was not granted in time")
            row.shared.discard(tx_id)
            row.exclusive = tx_id
            self._held.setdefault(tx_id, set()).add(key)

    def holds(self, key: str, tx_id: str) -> str | None:
        """'exclusive', 'shared' or None: the mode in which `tx_id` holds `key`."""
        with self._changed:
            row = self._rows.get(key)
            if row is None:
                return None
            if row.exclusive == tx_id:
                return "exclusive"
            return "shared" if tx_id in row.shared else None

    def release_all(self, tx_id: str) -> None:
        with self._changed:
            for key in self._held.pop(tx_id, set()):
                row = self._rows[key]
                row.shared.discard(tx_id)
                if row.exclusive == tx_id:
                    row.exclusive = None
            self._changed.notify_all()
