"""The in-memory outcomes store: the repository of the development build and of the tests that do not need PostgreSQL (specs/008-outcomes
plan.md). It has the semantics that the proofs assume of the database (invariants.md A1): a transaction commits all of its writes or
none, the logs are append-only and written only through the transaction, and the locks are the ones PostgreSQL would give: the
register lock and a learner's lock, shared (a lesson's start reads the held-out set under it) or exclusive (an administration, the
delay-window job, a consumer).

A transaction reads the committed logs and its own staged appends. The register is found by its stream, so `enrollment_of` is the
register's log folded, as the PostgreSQL adapter's read model of one learner is.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from socratic_ai_tutor.curriculum.contracts import ClaimRef
from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.outcomes.application.held_out import held_out_refs
from socratic_ai_tutor.outcomes.application.ports import PILOT_PROTOCOL_ID, check_scope, protocol_stream
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.ids import require_id


class _SharedLock:
    """A lock that many hold shared or one holds exclusively."""

    def __init__(self) -> None:
        self._readers = 0
        self._writer = False
        self._changed = asyncio.Condition()

    async def acquire(self, *, exclusive: bool) -> None:
        async with self._changed:
            await self._changed.wait_for(lambda: not self._writer and (not exclusive or self._readers == 0))
            if exclusive:
                self._writer = True
            else:
                self._readers += 1

    async def release(self, *, exclusive: bool) -> None:
        async with self._changed:
            if exclusive:
                self._writer = False
            else:
                self._readers -= 1
            self._changed.notify_all()


class _Transaction:
    def __init__(self, store: InMemoryOutcomesStore) -> None:
        self._store = store
        self._staged: dict[str, list[object]] = {}
        self._learners: dict[str, str | None] = {}  # the learner a staged stream belongs to
        self._ledgers: dict[str, ExposureLedger] = {}
        self._snapshots: dict[str, Snapshot] = {}
        self._held: list[tuple[_SharedLock, bool]] = []
        self._held_learners: dict[str, bool] = {}
        self._holds_register = False

    async def read(self, stream: str) -> Sequence[Any]:
        return [*self._store.logs.get(stream, ()), *self._staged.get(stream, ())]

    async def append(self, stream: str, events: Sequence[object], *, learner_id: str | None = None) -> None:
        if learner_id is not None:
            require_id(learner_id, "a learner id")
        check_scope(stream, learner_id)
        self._staged.setdefault(stream, []).extend(events)
        self._learners.setdefault(stream, learner_id)

    async def streams(self, prefix: str) -> Sequence[str]:
        return sorted(name for name in {*self._store.logs, *self._staged} if name.startswith(prefix))

    async def lock_register(self) -> None:
        if not self._holds_register:
            await self._store.register_lock.acquire(exclusive=True)
            self._held.append((self._store.register_lock, True))
            self._holds_register = True

    async def lock_learner(self, learner_id: str, *, exclusive: bool) -> None:
        require_id(learner_id, "a learner id")
        held = self._held_learners.get(learner_id)
        if held is not None and (held or not exclusive):
            return  # already held at least as strongly
        if held is not None:
            raise RuntimeError("a transaction does not upgrade a shared lock of a learner")
        lock = self._store.learner_locks.setdefault(learner_id, _SharedLock())
        await lock.acquire(exclusive=exclusive)
        self._held.append((lock, exclusive))
        self._held_learners[learner_id] = exclusive

    async def enrollment_of(self, learner_id: str) -> E.Enrollment | None:
        for stream in await self.streams("register:"):
            register = E.fold(await self.read(stream))
            found = None if register is None else register.of(learner_id)
            if found is not None:
                return found
        return None

    async def ledger(self, learner_id: str) -> ExposureLedger:
        return self._ledgers.get(learner_id) or self._store.ledgers.get(learner_id) or ExposureLedger()

    async def save_ledger(self, learner_id: str, ledger: ExposureLedger) -> None:
        self._ledgers[learner_id] = ledger

    async def snapshot(self, snapshot_hash: str) -> Snapshot | None:
        return self._snapshots.get(snapshot_hash) or self._store.snapshots.get(snapshot_hash)

    async def put_snapshot(self, snapshot: Snapshot) -> None:
        known = await self.snapshot(snapshot.hash)
        if known is None:
            self._snapshots[snapshot.hash] = snapshot
        elif (known.protocol_hash, known.tables) != (snapshot.protocol_hash, snapshot.tables):
            raise ValueError("a snapshot is never replaced")

    def _commit(self) -> None:
        for stream, events in self._staged.items():
            self._store.logs.setdefault(stream, []).extend(events)
            self._store.learner_of.setdefault(stream, self._learners.get(stream))
        self._store.ledgers.update(self._ledgers)
        self._store.snapshots.update(self._snapshots)

    async def _release(self) -> None:
        for lock, exclusive in reversed(self._held):
            await lock.release(exclusive=exclusive)
        self._held.clear()


class InMemoryOutcomesStore:
    def __init__(self) -> None:
        self.logs: dict[str, list[object]] = {}
        self.learner_of: dict[str, str | None] = {}
        self.ledgers: dict[str, ExposureLedger] = {}
        self.snapshots: dict[str, Snapshot] = {}
        self.register_lock = _SharedLock()
        self.learner_locks: dict[str, _SharedLock] = {}

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[_Transaction]:
        transaction = _Transaction(self)
        try:
            yield transaction
            transaction._commit()
        finally:
            await transaction._release()

    def peek(self, stream: str) -> list[Any]:
        """The committed log of a stream, for the synchronous port below and for tests."""
        return list(self.logs.get(stream, ()))


class InMemoryHeldOut:
    """`outcomes.contracts.HeldOutPort` over the in-memory store, synchronously, for the fakes of `001`'s lesson assembler: it reads the
    committed enrollment every time and caches nothing. `tx` is accepted and ignored: an in-memory read has no lock to take."""

    def __init__(self, store: InMemoryOutcomesStore, protocol_id: str = PILOT_PROTOCOL_ID) -> None:
        self._store, self._protocol_id = store, protocol_id

    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ClaimRef]:
        protocol = P.fold(self._store.peek(protocol_stream(self._protocol_id)))
        for stream in sorted(name for name in self._store.logs if name.startswith("register:")):
            register = E.fold(self._store.peek(stream))
            enrollment = None if register is None else register.of(learner_id)
            if enrollment is not None:
                return held_out_refs(protocol, enrollment)
        return frozenset()
