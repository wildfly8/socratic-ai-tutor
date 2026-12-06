"""The in-memory reference implementation of the family context's storage ports (specs/004-family plan.md).

One `MemoryDatabase` holds the committed tables; a `MemoryTx` buffers its writes and applies them together at commit
(READ COMMITTED: a reader sees only committed rows and its own writes), and holds the row locks of `adapters/locks.py`
until it ends. The PostgreSQL implementation comes later and must satisfy the same tests.

Synthetic data only: nothing here is persisted and nothing leaves the process.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from socratic_ai_tutor.family.application.identity import APP_ROLE, ROLES
from socratic_ai_tutor.family.application.ports import (
    ConsentRecord,
    OutboxRow,
    PurgeJob,
    ReconsentRequest,
)
from socratic_ai_tutor.family.contracts import Entitlement, RegistryRow, Tx
from socratic_ai_tutor.family.domain.household import Household, LearnerProfile
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

from .locks import LockModeError, RowLocks

_DELETED = object()


class MemoryTx:
    def __init__(self, db: MemoryDatabase, tx_id: str, lock_timeout_s: float | None,
                 scope: LearnerScope | GuardianScope | None = None, role: str = APP_ROLE) -> None:
        self._db = db
        self._tx_id = tx_id
        self._lock_timeout_s = lock_timeout_s
        self.scope = scope  # whom the transaction acts for, and as which role: recorded, not enforced (the database enforces it)
        self.role = role
        self._open = True
        self._puts: dict[tuple[str, str], object] = {}
        self._appends: list[tuple[str, object]] = []
        self._callbacks: list[Callable[[int], None]] = []
        self.commit_seq: int | None = None

    @property
    def tx_id(self) -> str:
        return self._tx_id

    @property
    def is_open(self) -> bool:
        return self._open

    def _require_open(self) -> None:
        if not self._open:
            raise RuntimeError("the transaction has ended")

    # --- locks ----------------------------------------------------------------------------------------------------

    def lock_shared(self, key: str) -> None:
        self._require_open()
        self._db.locks.acquire_shared(key, self._tx_id, self._lock_timeout_s)

    def lock_exclusive(self, key: str) -> None:
        self._require_open()
        self._db.locks.acquire_exclusive(key, self._tx_id, self._lock_timeout_s)

    def holds(self, key: str) -> str | None:
        return self._db.locks.holds(key, self._tx_id)

    # --- rows -----------------------------------------------------------------------------------------------------

    def get(self, table: str, key: str) -> Any:
        self._require_open()
        if (table, key) in self._puts:
            value = self._puts[(table, key)]
            return None if value is _DELETED else value
        return self._db.tables[table].get(key)

    def put(self, table: str, key: str, value: object) -> None:
        self._require_open()
        self._puts[(table, key)] = value

    def delete(self, table: str, key: str) -> None:
        self._require_open()
        self._puts[(table, key)] = _DELETED

    def items(self, table: str) -> list[tuple[str, Any]]:
        """Committed rows with this transaction's own writes applied, in key order."""
        self._require_open()
        rows = dict(self._db.tables[table])
        for (name, key), value in self._puts.items():
            if name == table:
                if value is _DELETED:
                    rows.pop(key, None)
                else:
                    rows[key] = value
        return sorted(rows.items())

    def append(self, log: str, record: object) -> None:
        self._require_open()
        self._appends.append((log, record))

    def records(self, log: str) -> list[Any]:
        """A log's committed records and this transaction's own appends to it, in order."""
        self._require_open()
        with self._db.commit_lock:
            committed = list(self._db.logs[log])
        return [*committed, *(record for name, record in self._appends if name == log)]

    # --- the end ----------------------------------------------------------------------------------------------------

    def after_commit(self, callback: Callable[[int], None]) -> None:
        self._require_open()
        self._callbacks.append(callback)

    def commit(self) -> None:
        self._require_open()
        try:
            with self._db.commit_lock:
                self._db.commit_seq += 1
                seq = self._db.commit_seq
                for (table, key), value in self._puts.items():
                    if value is _DELETED:
                        self._db.tables[table].pop(key, None)
                    else:
                        self._db.tables[table][key] = value
                for log, record in self._appends:
                    self._db.append_committed(log, record)
                self._open = False
                self.commit_seq = seq
                for callback in self._callbacks:
                    callback(seq)
        finally:
            self._open = False
            self._db.locks.release_all(self._tx_id)

    def rollback(self) -> None:
        if not self._open:
            return
        self._open = False
        self._db.locks.release_all(self._tx_id)

    def __enter__(self) -> MemoryTx:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if not self._open:  # ended inside the block, by `commit()` or `rollback()`
            return
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


class MemoryDatabase:
    def __init__(self) -> None:
        self.locks = RowLocks()
        self.commit_lock = threading.RLock()
        self.commit_seq = 0
        self.tables: dict[str, dict[str, Any]] = {name: {} for name in (
            "gates", "households", "consents", "purges", "entitlements", "reconsents")}
        self.logs: dict[str, list[Any]] = {"outbox": [], "consents": []}
        self.outbox_done: set[int] = set()
        self.identities: list[tuple[LearnerScope | GuardianScope | None, str]] = []  # (scope, role) of every transaction begun
        self._next_tx = 0
        self._tx_lock = threading.Lock()

    def begin(self, lock_timeout_s: float | None = None, *, scope: LearnerScope | GuardianScope | None = None,
              role: str | None = None) -> MemoryTx:
        taken = APP_ROLE if role is None else role
        if taken not in ROLES:
            raise ValueError("a transaction runs as one of the context's roles")
        with self._tx_lock:
            self._next_tx += 1
            self.identities.append((scope, taken))
            return MemoryTx(self, f"tx-{self._next_tx}", lock_timeout_s, scope, taken)

    def append_committed(self, log: str, record: object) -> None:
        self.logs[log].append(record)


def _memory(tx: Tx) -> MemoryTx:
    if not isinstance(tx, MemoryTx):
        raise TypeError("these repositories work inside a transaction of the in-memory database")
    return tx


# --- repositories --------------------------------------------------------------------------------------------------------


class MemoryGateRows:
    def __init__(self, db: MemoryDatabase) -> None:
        self._db = db

    @staticmethod
    def _key(learner_id: str) -> str:
        return f"gate:{learner_id}"

    def create(self, tx: Tx, gate: LearnerGate) -> bool:
        t = _memory(tx)
        t.lock_exclusive(self._key(gate.learner_id))
        if t.get("gates", gate.learner_id) is not None:
            return False
        t.put("gates", gate.learner_id, gate)
        return True

    def read_shared(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        t = _memory(tx)
        t.lock_shared(self._key(learner_id))
        return t.get("gates", learner_id)

    def read_exclusive(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        t = _memory(tx)
        t.lock_exclusive(self._key(learner_id))
        return t.get("gates", learner_id)

    def write(self, tx: Tx, gate: LearnerGate) -> None:
        t = _memory(tx)
        if t.holds(self._key(gate.learner_id)) != "exclusive":
            raise LockModeError("a gate row is written under FOR UPDATE")
        t.put("gates", gate.learner_id, gate)

    def learner_ids(self, tx: Tx) -> tuple[str, ...]:
        return tuple(key for key, _ in _memory(tx).items("gates"))

    def peek(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        return _memory(tx).get("gates", learner_id)

    def consent_of(self, tx: Tx, learner_id: str) -> Consent | None:
        gate = _memory(tx).get("gates", learner_id)
        return None if gate is None else gate.consent


class MemoryOutbox:
    def __init__(self, db: MemoryDatabase) -> None:
        self._db = db

    def add(self, tx: Tx, topic: str, payload: object) -> None:
        _memory(tx).append("outbox", (topic, payload))

    def pending(self) -> tuple[OutboxRow, ...]:
        with self._db.commit_lock:
            return tuple(OutboxRow(number, topic, payload)
                         for number, (topic, payload) in enumerate(self._db.logs["outbox"], start=1)
                         if number not in self._db.outbox_done)

    def done(self, row_id: int) -> None:
        with self._db.commit_lock:
            self._db.outbox_done.add(row_id)


class MemoryHouseholds:
    def __init__(self, db: MemoryDatabase) -> None:
        self._db = db

    def get(self, tx: Tx, household_id: str) -> Household | None:
        return _memory(tx).get("households", household_id)

    def put(self, tx: Tx, household: Household) -> None:
        _memory(tx).put("households", household.household_id, household)

    def of_guardian(self, tx: Tx, guardian_id: str) -> Household | None:
        return next((h for _, h in _memory(tx).items("households") if h.guardian(guardian_id) is not None), None)

    def of_learner(self, tx: Tx, learner_id: str) -> Household | None:
        return next((h for _, h in _memory(tx).items("households") if h.learner(learner_id) is not None), None)

    def has_learner(self, tx: Tx, learner_id: str) -> bool:
        return self.of_learner(tx, learner_id) is not None

    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfile | None:
        household = self.of_learner(tx, learner_id)
        return None if household is None else household.learner(learner_id)

    def remove_learner(self, tx: Tx, learner_id: str) -> bool:
        """Deletes the profile; an adult's account, which holds the adult alone, goes with it (a minor's household keeps its guardians)."""
        household = self.of_learner(tx, learner_id)
        if household is None:
            return False
        remaining = household.remove_learner(learner_id)
        assert isinstance(remaining, Household)  # the learner was found in this household
        if remaining.guardians or remaining.learners:
            self.put(tx, remaining)
        else:
            _memory(tx).delete("households", household.household_id)
        return True


class MemoryConsentRecords:
    def __init__(self, db: MemoryDatabase) -> None:
        self._db = db

    def append(self, tx: Tx, record: ConsentRecord) -> None:
        _memory(tx).append("consents", record)

    def of_learner(self, tx: Tx, learner_id: str) -> tuple[ConsentRecord, ...]:
        return tuple(r for r in _memory(tx).records("consents") if r.learner_id == learner_id)


class _KeyedRows:
    table = ""

    def __init__(self, db: MemoryDatabase) -> None:
        self._db = db

    def _put(self, tx: Tx, key: str, value: object) -> None:
        _memory(tx).put(self.table, key, value)

    def _get(self, tx: Tx, key: str) -> Any:
        return _memory(tx).get(self.table, key)

    def _all(self, tx: Tx) -> tuple[Any, ...]:
        return tuple(value for _, value in _memory(tx).items(self.table))


class MemoryPurgeJobs(_KeyedRows):
    table = "purges"

    def put(self, tx: Tx, job: PurgeJob) -> None:
        self._put(tx, job.learner_id, job)

    def get(self, tx: Tx, learner_id: str) -> PurgeJob | None:
        return self._get(tx, learner_id)

    def all(self, tx: Tx) -> tuple[PurgeJob, ...]:
        return self._all(tx)


class MemoryEntitlements(_KeyedRows):
    table = "entitlements"

    def put(self, tx: Tx, entitlement: Entitlement) -> None:
        self._put(tx, entitlement.learner_id, entitlement)

    def get(self, tx: Tx, learner_id: str) -> Entitlement | None:
        return self._get(tx, learner_id)


class MemoryReconsentRequests(_KeyedRows):
    table = "reconsents"

    def put(self, tx: Tx, request: ReconsentRequest) -> None:
        self._put(tx, request.learner_id, request)

    def delete(self, tx: Tx, learner_id: str) -> None:
        _memory(tx).delete(self.table, learner_id)

    def get(self, tx: Tx, learner_id: str) -> ReconsentRequest | None:
        return self._get(tx, learner_id)


class MemoryProcessorRegistry:
    """`009-platform` builds the registry; this one holds rows in memory with the semantics this context owns: an entry is
    identified by the hash of its content, so registering the same content again changes nothing and a changed region,
    endpoint, purpose or data category is a new entry (FAM-P2 S1). A retired entry stays, so old disclosures still name it."""

    def __init__(self, rows: tuple[RegistryRow, ...] = ()) -> None:
        self._rows: dict[str, RegistryRow] = {}
        for row in rows:
            self.register(row)

    def register(self, row: RegistryRow) -> str:
        known = self._rows.setdefault(row.entry.hash, row)
        if known.scopes != row.scopes:
            raise ValueError("an entry is registered once, for the scopes it was registered for")
        return row.entry.hash

    def retire(self, entry_hash: str) -> None:
        row = self._rows[entry_hash]
        self._rows[entry_hash] = RegistryRow(row.entry, row.scopes, active=False)

    def rows(self) -> tuple[RegistryRow, ...]:
        return tuple(self._rows[key] for key in sorted(self._rows))

    def required_for(self, scopes: frozenset[str]) -> frozenset[str]:
        return frozenset(key for key, row in self._rows.items() if row.active and row.scopes & scopes)


class MemoryStorage:
    """Every repository over one in-memory database (`pg_family.PgStorage` is the PostgreSQL counterpart)."""

    def __init__(self) -> None:
        self.db = MemoryDatabase()
        self.gate_rows = MemoryGateRows(self.db)
        self.outbox = MemoryOutbox(self.db)
        self.households = MemoryHouseholds(self.db)
        self.consents = MemoryConsentRecords(self.db)
        self.purges = MemoryPurgeJobs(self.db)
        self.entitlements = MemoryEntitlements(self.db)
        self.reconsents = MemoryReconsentRequests(self.db)

    def close(self) -> None:
        return None
