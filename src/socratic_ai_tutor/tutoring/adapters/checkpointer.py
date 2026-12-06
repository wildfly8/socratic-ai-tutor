"""The turn graph's checkpointer (specs/001-tutoring TUT-D39, T163; contracts/turn-graph.md "Configuration"; specs/009-platform PLT-D40
(3), PLT-P2 S6).

LangGraph's `BaseCheckpointSaver`, built over the platform's *scoped leases* (`platform.contracts.ThreadLeases`): every operation of the
library (`get_tuple`, `list`, `put`, `put_writes`, `delete_thread`) takes ONE lease in the scope of the learner of the run, hands the
leased connection to LangGraph's own `PostgresSaver` for that one operation, and gives it back. The platform's lease is a transaction
whose first statement sets `app.learner_id` for that transaction alone, so the library's own SQL, which never names a learner, stores the
lease's learner in `tutoring_cp` (a column default) and reads, lists and deletes that learner's rows and nobody else's (row-level
security, forced). This module is one of the two that import `psycopg` and one of the five that import `langgraph` (`.importlinter`).

* **The learner is read at every call**, from `config["configurable"]["learner_id"]` (`application.turn_state.LEARNER_KEY`,
  `thread_config`), so that one saver, compiled into one graph per process, serves every learner. A config that names none, or an id
  that is not an id, is refused (`MissingLearner`, `ValueError`) before a lease is taken: there is no default learner and no way to read
  across learners through this adapter. The library copies the scalar keys of `configurable` into every checkpoint's metadata, so
  `configurable` carries ids and counts only, never a word of a learner.
* **One lease per operation, never nested, never held after it.** `list` reads every row inside its lease and hands them out after it (a
  history is a few checkpoints, and a consumer that calls the saver in its loop would otherwise take a second lease while holding the
  first, which on a pool of one waits for ever). The pool of the composition root (`open_thread_leases(..., max_size=N)`) must hold two
  connections or more: the graph's parallel pair (`guard_in`, `understand`) writes from two threads, each in a lease of its own.
* **What comes back names the learner too.** The library returns the configs of what it stored and read with the thread, namespace and
  checkpoint ids only; a caller that takes `snapshot.parent_config` to time-travel would have none. The adapter returns every config
  with the learner of the call.
* **Deleting a thread needs the learner** (`delete_thread(thread_id, learner_id=...)`): the base class takes the thread id alone, a
  scoped lease cannot, and a thread id is a key and never a credential (it is the session id, unique to a learner). The retention job
  has the learner in its index row. Without one the call is refused (`MissingLearner`), and a learner that is not the thread's deletes
  nothing (the rows are not its to see).
* **The tables are the platform's** (`migrations/0003_tutoring_cp.sql`, applied by the migrator): this module never creates, alters or
  empties them, and never calls the library's `setup()` or `from_conn_string` (the application role has no DDL, and a scan test refuses
  the call). The versions it gives a channel are the library's own (`BasePostgresSaver.get_next_version`).
* **A checkpoint is an accelerator, never the truth** (TUT-D2): everything stored here may be lost, rewound or deleted, and the graph
  resumes from the event store. The adapter therefore keeps no cache and no copy of its own.

`in_memory_checkpointer()` is the same adapter over memory (`MemoryLeases`: one `InMemorySaver` per learner behind a lease that admits
one operation at a time), what the unit tests, the mutation runs, the golden harness and the property tests use: it refuses a missing
learner, keeps learners apart, materializes a list and stamps configs exactly as the PostgreSQL one does, so that a node or a driver
that forgets the learner fails there too.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.base import BasePostgresSaver
from langgraph.checkpoint.serde.base import SerializerProtocol

from socratic_ai_tutor.platform.contracts import ThreadLeases
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope, ScopeError

from ..application.turn_state import LEARNER_KEY

__all__ = ["LeasedCheckpointer", "MemoryLeases", "MissingLearner", "in_memory_checkpointer", "make_checkpointer"]

Delegate = Callable[[Any, SerializerProtocol], BaseCheckpointSaver[str]]
"""What runs the library's operation on a leased connection: `PostgresSaver` by default (a seam for the unit tests and the
in-memory variant)."""

LEASE_WAIT_S = 30.0
"""How long the in-memory lease waits for the lease that another thread holds before it says that a lease was taken inside another."""


class MissingLearner(ValueError):
    """The config names no learner (`configurable["learner_id"]`), or `delete_thread` was not told whose thread it deletes."""


def _scope_of(config: RunnableConfig | None) -> LearnerScope:
    learner = ((config or {}).get("configurable") or {}).get(LEARNER_KEY)
    if not isinstance(learner, str) or not learner:
        raise MissingLearner("the config names no learner: a thread is read and written in a learner's scope (configurable['learner_id'])")
    return LearnerScope(LearnerId(learner))  # a value that is not an id is a ValueError, before any lease


def _stamped(config: RunnableConfig | None, learner: str) -> RunnableConfig | None:
    """`config` with the learner of the call, which the library's own configs do not carry."""
    if config is None:
        return None
    return {**config, "configurable": {**(config.get("configurable") or {}), LEARNER_KEY: learner}}


def _postgres_saver(connection: Any, serde: SerializerProtocol) -> BaseCheckpointSaver[str]:
    return PostgresSaver(connection, serde=serde)


class LeasedCheckpointer(BasePostgresSaver):
    """A checkpoint saver whose every operation runs in a lease of the run's learner (see the module's docstring)."""

    def __init__(self, leases: ThreadLeases[Any], *, serde: SerializerProtocol | None = None, delegate: Delegate | None = None) -> None:
        super().__init__(serde=serde)
        self._leases = leases
        self._delegate: Delegate = delegate or _postgres_saver

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        scope = _scope_of(config)
        with self._leases.lease(scope) as connection:
            found = self._delegate(connection, self.serde).get_tuple(config)
        return None if found is None else self._stamp(found, scope.learner_id)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        scope = _scope_of(config)  # raised by the call, not by the first step of an iterator nobody has started
        with self._leases.lease(scope) as connection:
            found = [item for item in self._delegate(connection, self.serde).list(config, filter=filter, before=before, limit=limit)]
        return iter([self._stamp(item, scope.learner_id) for item in found])

    def put(
        self, config: RunnableConfig, checkpoint: Checkpoint, metadata: CheckpointMetadata, new_versions: ChannelVersions
    ) -> RunnableConfig:
        scope = _scope_of(config)
        with self._leases.lease(scope) as connection:
            stored = self._delegate(connection, self.serde).put(config, checkpoint, metadata, new_versions)
        return _stamped(stored, scope.learner_id) or stored

    def put_writes(self, config: RunnableConfig, writes: Sequence[tuple[str, Any]], task_id: str, task_path: str = "") -> None:
        with self._leases.lease(_scope_of(config)) as connection:
            self._delegate(connection, self.serde).put_writes(config, writes, task_id, task_path)

    def delete_thread(self, thread_id: str, learner_id: str | None = None) -> None:
        """The thread's checkpoints, blobs and writes, in its learner's scope; a learner that is not the thread's deletes nothing of it."""
        if not isinstance(learner_id, str) or not learner_id:
            raise MissingLearner("a thread is deleted in its learner's scope: name the learner (delete_thread(thread_id, learner_id=...))")
        with self._leases.lease(LearnerScope(LearnerId(learner_id))) as connection:
            self._delegate(connection, self.serde).delete_thread(thread_id)

    def get_delta_channel_history(self, *, config: RunnableConfig, channels: Sequence[str]) -> Mapping[str, DeltaChannelHistory]:
        with self._leases.lease(_scope_of(config)) as connection:
            return self._delegate(connection, self.serde).get_delta_channel_history(config=config, channels=channels)

    @staticmethod
    def _stamp(item: CheckpointTuple, learner: str) -> CheckpointTuple:
        return item._replace(config=_stamped(item.config, learner) or item.config, parent_config=_stamped(item.parent_config, learner))


def make_checkpointer(leases: ThreadLeases[psycopg.Connection[Any]]) -> LeasedCheckpointer:
    """The checkpointer of a deployment: the composition root's leases (`open_thread_leases(app_login_dsn, max_size=N)` of
    `platform.adapters.pg_scoped_connection`, N of two or more) behind LangGraph's own `PostgresSaver`. It takes no lease
    itself; compile it into the graph once per process."""
    return LeasedCheckpointer(leases)


# --- the same adapter over memory ----------------------------------------------------------------------------------------------


class MemoryLeases:
    """Leases with no database: the 'connection' of a lease is the learner's own `InMemorySaver`, which is what row-level security
    makes of the tables (a learner's rows are its own). One operation at a time, as a pool of one would give: a lease taken
    inside another fails after `wait_s` instead of waiting for ever, which is the bug it stands for."""

    def __init__(self, *, wait_s: float = LEASE_WAIT_S) -> None:
        self._tables: dict[str, InMemorySaver] = {}
        self._gate = threading.Lock()
        self._wait_s = wait_s

    @contextmanager
    def lease(self, scope: LearnerScope) -> Iterator[InMemorySaver]:
        if not isinstance(scope, LearnerScope):
            raise ScopeError("a guardian never leases a thread schema")
        if not self._gate.acquire(timeout=self._wait_s):
            raise TimeoutError("a lease was taken while another was held: a pool of one would wait for ever")
        try:
            yield self._tables.setdefault(scope.learner_id, InMemorySaver())
        finally:
            self._gate.release()

    def table(self, learner_id: str) -> InMemorySaver:
        """The learner's rows, for a test that must see or change what the saver stored (a rewind, a loss)."""
        return self._tables.setdefault(learner_id, InMemorySaver())

    def rewind(self, learner_id: str, thread_id: str, count: int = 1) -> None:
        """The thread goes back `count` checkpoints, as a restored backup would leave it: its newest checkpoints and their pending writes
        are gone and an older one is the latest. For the crash-point matrix and the golden harness; the production adapter never does this
        (the checkpoint is an accelerator that may be behind the store, S-P2.4, and the graph's `entry` is what makes that harmless)."""
        with self._gate:
            table = self._tables.get(learner_id)
            stored = table.storage.get(thread_id, {}).get("", {}) if table is not None else {}
            for checkpoint_id in sorted(stored, reverse=True)[: max(count, 0)]:
                del stored[checkpoint_id]
                if table is not None:
                    table.writes.pop((thread_id, "", checkpoint_id), None)

    def check_startup(self) -> None:
        return None

    def close(self) -> None:
        self._tables.clear()


def _memory_saver(connection: InMemorySaver, serde: SerializerProtocol) -> BaseCheckpointSaver[str]:
    connection.serde = serde  # the table reads and writes with the serializer of the saver that leased it (the graph's allowlist)
    return connection


def in_memory_checkpointer(leases: MemoryLeases | None = None) -> LeasedCheckpointer:
    """The adapter over memory (`MemoryLeases`): it refuses a missing learner, keeps learners apart and returns configs with the
    learner, as the PostgreSQL one does."""
    return LeasedCheckpointer(leases or MemoryLeases(), delegate=_memory_saver)
