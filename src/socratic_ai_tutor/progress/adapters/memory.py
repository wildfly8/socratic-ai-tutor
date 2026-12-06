"""The in-memory progress store: the repository of the development build and of the tests that need no database, next to the
PostgreSQL adapter (`pg_progress.py`), which the integration tests compare it with. It has the semantics the proofs assume of the
database (specs/002-learner-progress invariants.md A1 to A4): a transaction commits all of its writes or none (the evidence
records of one event, the session facts, the concept snapshots, the reports and the processed-event row together), a write
transaction holds the learner gate's share lock and then the learner's row lock for its whole length, and a read-only transaction
sees one snapshot and locks nothing.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.application.ports import (
    CORE_SCOPE,
    GateAccess,
    Handled,
    ProcessedRecord,
    ReadOnlyTransaction,
)
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.shared.ids import require_id


class _Transaction:
    def __init__(self, store: InMemoryProgressStore, learner_id: str, token: GateToken, read_only: bool) -> None:
        self._store, self._learner_id, self._read_only = store, learner_id, read_only
        self.token = token
        self._snapshot = store._progress.get(learner_id)  # an immutable value: what this transaction reads stays as it was
        self._staged: LearnerProgress | None = None
        self._purged = False
        self._records: dict[str, ProcessedRecord] = {}

    def _require_writable(self) -> None:
        if self._read_only:
            raise ReadOnlyTransaction("this transaction is read-only")

    async def load(self) -> LearnerProgress:
        if self._staged is not None:
            return self._staged
        if self._purged or self._snapshot is None:
            return LearnerProgress(self._learner_id)
        return self._snapshot

    async def save(self, progress: LearnerProgress) -> None:
        self._require_writable()
        if progress.learner_id != self._learner_id:
            raise ValueError("this transaction belongs to another learner")
        self.token.require(learner_id=self._learner_id, scope=CORE_SCOPE)  # A3: the repository asks the token again before it writes
        self._staged = progress

    async def record_processed(self, record: ProcessedRecord) -> None:
        self._require_writable()
        staged = self._records.get(record.event_id)
        if staged is None or staged.handled is not Handled.APPLIED:
            self._records[record.event_id] = record

    async def purge(self) -> None:
        self._require_writable()
        self._purged, self._staged = True, None
        self._records = {k: r for k, r in self._records.items() if r.learner_id != self._learner_id}

    def _commit(self) -> None:
        store = self._store
        if self._purged:
            store._progress.pop(self._learner_id, None)
            store._processed = {k: r for k, r in store._processed.items() if r.learner_id != self._learner_id}
        if self._staged is not None:
            store._progress[self._learner_id] = self._staged
        for event_id, record in self._records.items():
            stored = store._processed.get(event_id)
            if stored is None or stored.handled is not Handled.APPLIED:
                store._processed[event_id] = record


class InMemoryProgressStore:
    def __init__(self, gate: GateAccess) -> None:
        self._gate = gate
        self._progress: dict[str, LearnerProgress] = {}
        self._processed: dict[str, ProcessedRecord] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @asynccontextmanager
    async def begin(self, learner_id: str, *, read_only: bool = False) -> AsyncIterator[_Transaction]:
        require_id(learner_id, "a learner id")
        if read_only:
            yield _Transaction(self, learner_id, await self._gate.read(learner_id), True)
            return
        async with self._gate.share(learner_id) as token, self._locks.setdefault(learner_id, asyncio.Lock()):
            transaction = _Transaction(self, learner_id, token, False)
            yield transaction
            transaction._commit()

    async def learner_ids(self) -> list[str]:
        return sorted(self._progress)

    async def processed_records(self) -> list[ProcessedRecord]:
        return list(self._processed.values())
