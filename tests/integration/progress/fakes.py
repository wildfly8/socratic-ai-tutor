"""In-memory stand-ins for the progress consumer's neighbours: `004`'s learner gate and the database transaction around it.
Synthetic data only.

`FakeGate` is the learner gate as the progress port `GateAccess` sees it: a transaction holds its share lock, a change of consent
holds the exclusive one (FAM-P1). Its tokens are `family.contracts.GateToken`s, bound to a transaction that is open while the block
that read them lasts, as the real gate's are; the real gate itself is exercised by `test_family_gate.py` and the PostgreSQL tests.
`AuditedUnitOfWork` wraps the real in-memory store and keeps ghost records outside it: for every record a committed
transaction added, what the gate said inside that very transaction, and it can crash a transaction at a chosen statement
or between the records of one event (LRN-P1, A5: the consumer killed between statements).
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.application.ports import CORE_SCOPE, ProcessedRecord
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.property.progress.strategies import LEARNER

GRANTED, REVOKED, DELETED, NONE = "granted", "revoked", "deleted", "none"  # `GateToken.consent_status` as `004` words it


class Crash(Exception):
    """The consumer's process died here (a test double for a killed worker)."""


class FakeTx:
    """The transaction a token of the fake gate is bound to (`family.contracts.Tx`): open until the block that read it ends."""

    def __init__(self, number: int, *, open: bool = True) -> None:
        self.tx_id, self.is_open = f"fake-tx-{number}", open


def granted_token(learner_id: str = LEARNER, scopes: frozenset[str] = frozenset({CORE_SCOPE}), epoch: int = 1) -> GateToken:
    """What the gate says of a learner whose consent is active, as one transaction reads it (unbound: compare with `==`)."""
    return GateToken(True, scopes, epoch, frozenset(), learner_id, None, GRANTED)


class FakeGate:
    def __init__(self, status: str = GRANTED, scopes: frozenset[str] = frozenset({CORE_SCOPE})) -> None:
        self._default = (status, scopes)
        self._rows: dict[str, tuple[str, frozenset[str]]] = {}
        self._epochs: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._transactions = 0
        self.share_locks_taken = 0
        self.changes = 0

    def _lock(self, learner_id: str) -> asyncio.Lock:
        return self._locks.setdefault(learner_id, asyncio.Lock())

    def token_of(self, learner_id: str, tx: FakeTx | None = None) -> GateToken:
        status, scopes = self._rows.get(learner_id, self._default)
        granted = status == GRANTED
        epoch = self._epochs.get(learner_id, 1 if granted else 0)
        return GateToken(granted, scopes if granted else frozenset(), epoch, frozenset(), learner_id, tx, status)  # type: ignore[arg-type]

    def _begin(self, *, open: bool = True) -> FakeTx:
        self._transactions += 1
        return FakeTx(self._transactions, open=open)

    @asynccontextmanager
    async def share(self, learner_id: str) -> AsyncIterator[GateToken]:
        async with self._lock(learner_id):
            self.share_locks_taken += 1
            tx = self._begin()
            try:
                yield self.token_of(learner_id, tx)
            finally:
                tx.is_open = False

    async def read(self, learner_id: str) -> GateToken:
        """The gate in a transaction that ends at once, without a lock: for reads."""
        return self.token_of(learner_id, self._begin(open=False))

    async def change(self, learner_id: str, *, status: str | None = None, scopes: frozenset[str] | None = None) -> None:
        """`RevokeConsent`, `RequestDeletion`, a scope change: they take the exclusive lock, so they wait for every transaction."""
        async with self._lock(learner_id):
            current, current_scopes = self._rows.get(learner_id, self._default)
            if current == DELETED:
                return  # absorbing (FAM-I1)
            self._rows[learner_id] = (status or current, current_scopes if scopes is None else scopes)
            self._epochs[learner_id] = self._epochs.get(learner_id, 1 if current == GRANTED else 0) + 1
            self.changes += 1


@dataclass
class FaultPlan:
    """Crash at the `n`-th time a statement is reached: points `load`, `save`, `record` (each new evidence record or session fact
    that a `save` writes, in the order applied: a crash at the second record of an event is a crash between its records),
    `record_processed`, `purge`, `commit` (everything done, nothing committed) and `after_commit` (committed, the relay not told)."""

    at: dict[str, int] = field(default_factory=dict)
    seen: Counter = field(default_factory=Counter)

    def hit(self, point: str) -> None:
        self.seen[point] += 1
        if self.at.get(point) == self.seen[point]:
            raise Crash(point)


class _AuditedTransaction:
    def __init__(self, outer: AuditedUnitOfWork, inner) -> None:
        self._outer, self._inner = outer, inner
        self.token = inner.token
        self.pending: dict[tuple[str, ...], GateToken] = {}
        self._loaded: LearnerProgress | None = None

    def _new_records(self, progress: LearnerProgress) -> list[tuple[str, ...]]:
        """The keys of the records `progress` has that the transaction loaded without, in the order they were applied."""
        known_evidence = self._loaded.evidence if self._loaded else {}
        known_sessions = self._loaded.sessions if self._loaded else {}
        added = [(a.seq, ("evidence", *key)) for key, a in progress.evidence.items() if key not in known_evidence]
        added += [(a.seq, ("session", event_id)) for event_id, a in progress.sessions.items() if event_id not in known_sessions]
        return [key for _, key in sorted(added)]

    async def load(self) -> LearnerProgress:
        self._outer.faults.hit("load")
        if self._outer.on_load is not None:
            self._outer.on_load()
        if self._outer.delay:
            await asyncio.sleep(self._outer.delay)
        self._loaded = await self._inner.load()
        return self._loaded

    async def save(self, progress: LearnerProgress) -> None:
        self._outer.faults.hit("save")
        if self._outer.stale_hold and self.token.tx is not None:
            self.token.tx.is_open = False  # the hold of the gate ran out before the store wrote (`FamilyGate.share`, `max_hold_s`; A3)
        for key in self._new_records(progress):
            self._outer.faults.hit("record")
            self.pending[key] = self.token
        await self._inner.save(progress)

    async def record_processed(self, record: ProcessedRecord) -> None:
        self._outer.faults.hit("record_processed")
        await self._inner.record_processed(record)

    async def purge(self) -> None:
        self._outer.faults.hit("purge")
        await self._inner.purge()


class AuditedUnitOfWork:
    def __init__(self, inner, faults: FaultPlan | None = None, delay: float = 0.0) -> None:
        self.inner = inner
        self.faults = faults or FaultPlan()
        self.delay = delay  # seconds a transaction takes to load: it holds its locks meanwhile
        self.on_load = None  # called when a transaction starts to load, that is, once it holds the gate's share lock
        self.stale_hold = False  # the token's transaction has ended by the time a transaction saves: the repository must refuse (A3)
        self.stamps: dict[tuple[str, ...], GateToken] = {}  # ghost: a record's key -> the gate as read in the transaction that applied it
        self.commits = 0

    @asynccontextmanager
    async def begin(self, learner_id: str, *, read_only: bool = False) -> AsyncIterator[_AuditedTransaction]:
        async with self.inner.begin(learner_id, read_only=read_only) as inner:
            transaction = _AuditedTransaction(self, inner)
            yield transaction
            self.faults.hit("commit")
        self.stamps.update(transaction.pending)
        self.commits += 1
        self.faults.hit("after_commit")

    def __getattr__(self, name: str):  # the store's own reads (learner_ids, processed_records) for the audits
        return getattr(self.inner, name)
