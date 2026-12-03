"""The in-memory reference of the tutoring storage ports (specs/001-tutoring plan.md; the PostgreSQL implementation is
`pg_event_store.py` and must satisfy the same tests).

`MemoryStore` has the guarantees the proofs assume of the repository (A1, A2): rows are append-only and written only through
`SessionCommitter`; a session's versions run 1..n without a gap and are checked at the version the writer read; `(session_id,
cmd_id)` is unique; nothing follows `SessionClosed`; every payload is JSON text that went through the published codec, so what a
reader gets back is what a database would give it. A transaction buffers its writes and applies them together at commit, so the child
gate's co-transaction (the gate registers its own changes with `on_commit`) and the event, the index row and the outbox rows commit
together or not at all. Reads are in the child's scope: a session of another child is invisible, as under row-level security.

`MemoryCheckpoints` is the execution cursor's store and `MemoryIndex` the session index the jobs scan. Synthetic data only: nothing
here is persisted or leaves the process.
"""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.purge import payload_names
from socratic_ai_tutor.tutoring.application.ports import IndexRow, StoreConflict
from socratic_ai_tutor.tutoring.application.stored import NewEvent, StoredEvent
from socratic_ai_tutor.tutoring.contracts import Undecodable, decode_event, encode_event
from socratic_ai_tutor.tutoring.domain import SessionClosed


@dataclass(frozen=True)
class OutboxRecord:
    row_id: int
    topic: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class _Row:
    session_id: str
    learner_id: str
    version: int
    event_id: str
    cmd_id: str
    type_ref: str
    at: datetime
    payload: str  # JSON text


def _stored(row: _Row) -> StoredEvent:
    event = decode_event(row.type_ref, row.cmd_id, row.at, json.loads(row.payload))
    assert not isinstance(event, Undecodable), "the store holds only what the codec wrote"
    return StoredEvent(row.session_id, row.version, row.event_id, event)


class MemoryTx:
    """One transaction. It is the child gate's `Tx` (`tx_id`, `is_open`) and the event store's `StoreTx`."""

    def __init__(self, store: MemoryStore, tx_id: str, scope: LearnerScope) -> None:
        self._store, self._tx_id, self._scope = store, tx_id, scope
        self._open = True
        self._rows: dict[str, list[_Row]] = {}
        self._index: dict[str, IndexRow] = {}
        self._outbox: list[tuple[str, dict[str, Any]]] = []
        self._commit_hooks: list[Callable[[], None]] = []
        self._rollback_hooks: list[Callable[[], None]] = []

    @property
    def tx_id(self) -> str:
        return self._tx_id

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def tx(self) -> MemoryTx:
        return self

    @property
    def scope(self) -> LearnerScope:
        return self._scope

    def on_commit(self, hook: Callable[[], None]) -> None:
        """Runs `hook` once this transaction has committed (a neighbour's change that must commit with it)."""
        self._require_open()
        self._commit_hooks.append(hook)

    def on_rollback(self, hook: Callable[[], None]) -> None:
        self._require_open()
        self._rollback_hooks.append(hook)

    def _require_open(self) -> None:
        if not self._open:
            raise RuntimeError("the transaction has ended")

    def load(self, session_id: str) -> tuple[StoredEvent, ...]:
        self._require_open()
        committed = self._store._committed(self._scope, session_id)
        return tuple(_stored(row) for row in [*committed, *self._rows.get(session_id, [])])

    def append(self, session_id: str, learner_id: str, expected_version: int, events: Sequence[NewEvent]) -> tuple[StoredEvent, ...]:
        self._require_open()
        if learner_id != self._scope.child_id:
            raise PermissionError("a row is written for the scope's child only")
        existing = [*self._store._committed(self._scope, session_id), *self._rows.get(session_id, [])]
        if len(existing) != expected_version:
            raise StoreConflict("the stream moved")
        taken = {row.cmd_id for row in existing}
        if any(item.event.cmd_id in taken for item in events):  # several events of one command share its id, once
            raise StoreConflict("the command id is already stored")
        if existing and existing[-1].type_ref == SessionClosed.type_ref:
            raise StoreConflict("nothing follows SessionClosed")
        rows = self._rows.setdefault(session_id, [])
        added = []
        for number, item in enumerate(events, start=expected_version + 1):
            encoded = encode_event(item.event)
            row = _Row(session_id, learner_id, number, item.event_id, encoded.cmd_id, encoded.type_ref, encoded.at,
                       json.dumps(encoded.payload, sort_keys=True))
            rows.append(row)
            added.append(_stored(row))
        return tuple(added)

    def set_index(self, session_id: str, learner_id: str, status: str, at: datetime, plan_id: str) -> None:
        self._require_open()
        self._index[session_id] = IndexRow(session_id, learner_id, status, at, plan_id)

    def add_outbox(self, topic: str, payload: Mapping[str, Any]) -> None:
        self._require_open()
        self._outbox.append((topic, json.loads(json.dumps(dict(payload)))))  # JSON the way a jsonb column holds it

    def commit(self) -> None:
        self._require_open()
        try:
            self._store._apply(self)
        except StoreConflict:
            self.rollback()
            raise
        self._open = False
        for hook in self._commit_hooks:
            hook()

    def rollback(self) -> None:
        if not self._open:
            return
        self._open = False
        for hook in self._rollback_hooks:
            hook()

    def __enter__(self) -> MemoryTx:
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if not self._open:
            return
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


class MemoryStore:
    """`SessionStore` in memory; `outbox` is the transactional outbox's committed rows in order."""

    def __init__(self) -> None:
        self._rows: dict[str, list[_Row]] = {}
        self._owner: dict[str, str] = {}
        self._index: dict[str, IndexRow] = {}
        self.outbox: list[OutboxRecord] = []
        self._lock = threading.RLock()
        self._tx_counter = 0
        self.commits = 0

    def begin(self, scope: LearnerScope) -> MemoryTx:
        with self._lock:
            self._tx_counter += 1
            return MemoryTx(self, f"mem-tx-{self._tx_counter}", scope)

    def read(self, scope: LearnerScope, session_id: str) -> tuple[StoredEvent, ...]:
        with self._lock:
            return tuple(_stored(row) for row in self._committed(scope, session_id))

    def completed_plans(self, scope: LearnerScope) -> frozenset[str]:
        with self._lock:
            return frozenset(row.plan_id for row in self._index.values() if row.learner_id == scope.child_id and row.status == "Completed")

    def _committed(self, scope: LearnerScope, session_id: str) -> list[_Row]:
        with self._lock:
            if self._owner.get(session_id, scope.child_id) != scope.child_id:
                return []  # another child's session: invisible, as under forced row-level security
            return list(self._rows.get(session_id, []))

    def _apply(self, tx: MemoryTx) -> None:
        with self._lock:
            for session_id, added in tx._rows.items():
                if not added:
                    continue
                present = self._rows.get(session_id, [])
                if len(present) != added[0].version - 1 or {r.cmd_id for r in present} & {r.cmd_id for r in added}:
                    raise StoreConflict("the stream moved before the commit")
                if self._owner.get(session_id, added[0].learner_id) != added[0].learner_id:
                    raise StoreConflict("a session belongs to one child")
            for session_id, added in tx._rows.items():
                self._rows.setdefault(session_id, []).extend(added)
                if added:
                    self._owner[session_id] = added[0].learner_id
            self._index.update(tx._index)
            for topic, payload in tx._outbox:
                self.outbox.append(OutboxRecord(len(self.outbox) + 1, topic, payload))
            self.commits += 1

    # --- what the tests and the jobs read, outside any scope ---------------------------------------------------------------------

    def events_of(self, session_id: str) -> tuple[StoredEvent, ...]:
        with self._lock:
            return tuple(_stored(row) for row in self._rows.get(session_id, []))

    def raw_rows(self, session_id: str) -> list[tuple[int, str, str, str]]:
        """(version, event id, command id, JSON text) of the committed rows: what a database would hold."""
        with self._lock:
            return [(r.version, r.event_id, r.cmd_id, r.payload) for r in self._rows.get(session_id, [])]

    def index_rows(self) -> tuple[IndexRow, ...]:
        with self._lock:
            return tuple(sorted(self._index.values(), key=lambda row: (row.updated_at, row.session_id)))

    def sessions(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._rows))

    def purge_child(self, child_id: str) -> int:
        """The deletion manifest (T097): every row of the child's sessions, index rows and outbox rows; the other children's stay."""
        with self._lock:
            gone = [sid for sid, owner in self._owner.items() if owner == child_id]
            count = sum(len(self._rows.pop(sid, [])) for sid in gone)
            for sid in gone:
                self._owner.pop(sid, None)
            index = [sid for sid, row in self._index.items() if row.learner_id == child_id]
            for sid in index:
                del self._index[sid]
            outbox = [r for r in self.outbox if not payload_names(r.payload, child_id)]
            count += len(index) + len(self.outbox) - len(outbox)
            self.outbox[:] = outbox
            return count


class MemoryIndex:
    """`SessionIndex` over a `MemoryStore`: the sessions in a status whose last event is older than a time."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def with_status(self, status: str, updated_before: datetime) -> tuple[IndexRow, ...]:
        return tuple(row for row in self._store.index_rows() if row.status == status and row.updated_at < updated_before)


class MemoryCheckpoints:
    """`CheckpointStore` in memory: a JSON object per (child, session), replaced as a whole; a copy in and a copy out."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()
        self.writes = 0

    def load(self, scope: LearnerScope, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            text = self._rows.get((scope.child_id, session_id))
        return None if text is None else dict(json.loads(text))

    def save(self, scope: LearnerScope, session_id: str, state: Mapping[str, Any]) -> None:
        with self._lock:
            self._rows[(scope.child_id, session_id)] = json.dumps(copy.deepcopy(dict(state)), sort_keys=True)
            self.writes += 1

    def delete(self, scope: LearnerScope, session_id: str) -> bool:
        with self._lock:
            return self._rows.pop((scope.child_id, session_id), None) is not None

    def sessions(self) -> tuple[tuple[str, str], ...]:
        with self._lock:
            return tuple(sorted(self._rows))

    def purge_child(self, child_id: str) -> int:
        with self._lock:
            gone = [key for key in self._rows if key[0] == child_id]
            for key in gone:
                del self._rows[key]
            return len(gone)
