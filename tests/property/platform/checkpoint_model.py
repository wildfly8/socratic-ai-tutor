"""The reference model of the turn graph's checkpoint tables, and the oracles of PLT-P2 S6 and A12, written from the invariant's text (specs/009-platform
T126; PLT-P2 S6: "the checkpointer is used only inside a lease, in which every statement of the library runs on a connection that carries the lease's
learner's scope, so that a statement outside a lease sees and writes nothing"; A12; the counterexample of PLT-P2's CTI).

The model is the three tables of `tutoring_cp` as a map from each row's primary key to `(learner, payload)`. Only two things ever change it: a lease for
learner L inserts rows that are L's (a key that exists under another learner is refused or skipped and changes nothing of that learner's), and a lease
for L deletes rows that are L's. The driver runs an operation of the real library (`PostgresSaver`, never mocked) in a lease of the platform's pool, on
PostgreSQL, and then compares what the superuser sees in the tables with the model, exactly:

* *frame*: no row that the model holds was changed or removed by anyone but its learner's own delete (a write of another learner on the same thread id
  or the same key changed nothing of the first's);
* *ownership*: every row that the operation added is the lease's learner's (the library never names the learner: the scope's default does);
* *exactness*: the tables hold the model's rows and no other (a lease that failed half way left nothing, in no table);
* *words*: no canary of one learner is in a row of another (the sweep's question, asked of every row after every step);
* *visibility*: a lease for L lists, gets and reads exactly L's checkpoints, never a row of another learner, whatever the thread id;
* *no scope outside a lease*: a connection of the pool that no lease holds sees none of the three tables' rows, and writes none, also right after a lease for
  any learner (the counterexample of the invariant: a scope set for the session that is never cleared).

One connection serves every learner here (the pool has one), so that the model is exercised on the case that A12 is about. Every learner value is a unique
canary; every id is invented.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import errors
from psycopg.rows import DictRow
from psycopg_pool import ConnectionPool

from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.platform.checkpoint_pg import METADATA, SCHEMA, TABLES, checkpoint_with, config, save

LEARNERS = ("learner-a", "learner-b", "learner-c")
THREADS = ("thread-1", "thread-2")
KEYS = {
    "checkpoints": ("thread_id", "checkpoint_ns", "checkpoint_id"),
    "checkpoint_blobs": ("thread_id", "checkpoint_ns", "channel", "version"),
    "checkpoint_writes": ("thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "idx"),
}
WORDS = ("mulberry fountain", "copper lighthouse", "pewter harbour", "saffron ladder", "walnut compass", "quince lantern")
Snapshot = dict[str, dict[tuple[Any, ...], tuple[str, str]]]  # table -> primary key -> (learner, payload)


class Leases(Protocol):
    def lease(self, scope: LearnerScope) -> AbstractContextManager[psycopg.Connection[DictRow]]: ...


class Interrupted(Exception):
    """A failure of the caller in the middle of a lease (a crash of the worker, an error of a node)."""


def scope_of(learner: str) -> LearnerScope:
    return LearnerScope(LearnerId(learner))


def snapshot(owner: psycopg.Connection[DictRow]) -> Snapshot:
    """What the three tables hold, as the superuser sees it (it bypasses row-level security): every row's key, learner and payload."""
    found: Snapshot = {}
    for table in TABLES:
        rows: dict[tuple[Any, ...], tuple[str, str]] = {}
        for row in owner.execute(f"SELECT * FROM {SCHEMA}.{table}"):
            key = tuple(row[column] for column in KEYS[table])
            payload = {
                column: (bytes(value).hex() if isinstance(value, bytes | memoryview) else value)
                for column, value in row.items()
                if column not in KEYS[table] and column != "learner_id"
            }
            blob = row.get("blob")
            words = bytes(blob).decode("latin-1") if isinstance(blob, bytes | memoryview) else ""  # a byte per character: a canary is found as its bytes
            rows[key] = (row["learner_id"], json.dumps({**payload, "words": words}, sort_keys=True, default=str))
        found[table] = rows
    return found


def canary_in(canary: str, text: str) -> bool:
    return canary in text or canary.encode("utf-8").decode("latin-1") in text


@dataclass
class Model:
    rows: Snapshot = field(default_factory=lambda: {table: {} for table in TABLES})
    canaries: dict[str, str] = field(default_factory=dict)  # canary -> the learner whose words it is

    def checkpoints_of(self, learner: str, thread: str | None = None) -> list[tuple[str, str]]:
        return sorted(
            (key[0], key[2])
            for key, (owner, _) in self.rows["checkpoints"].items()
            if owner == learner and (thread is None or key[0] == thread)
        )

    def foreign_checkpoints(self, learner: str) -> list[tuple[Any, ...]]:
        return sorted(key for key, (owner, _) in self.rows["checkpoints"].items() if owner != learner)

    def forget(self, learner: str, thread: str) -> None:
        """The effect of `delete_thread(thread)` in a lease of `learner`: that learner's rows of the thread, in the three tables, and no one else's."""
        for table in TABLES:
            for key in [k for k, (owner, _) in self.rows[table].items() if owner == learner and k[0] == thread]:
                del self.rows[table][key]


@dataclass
class Checkpoints:
    """The real system (the platform's leases over one pooled connection, the library's saver, PostgreSQL) with the model beside it."""

    leases: Leases
    pool: ConnectionPool[Any]
    owner: psycopg.Connection[DictRow]
    model: Model = field(default_factory=Model)
    served: set[str] = field(default_factory=set)
    backends: set[int] = field(default_factory=set)
    counter: Iterator[int] = field(default_factory=lambda: itertools.count(1))

    # -- bookkeeping ------------------------------------------------------------------------------------------------------

    def canary(self, learner: str) -> str:
        number = next(self.counter)
        text = f"ZQ12{number:04d} {WORDS[number % len(WORDS)]}"
        self.model.canaries[text] = learner
        return text

    @contextmanager
    def leased(self, learner: str) -> Iterator[psycopg.Connection[DictRow]]:
        with self.leases.lease(scope_of(learner)) as connection:
            self.served.add(learner)
            row = connection.execute("SELECT pg_backend_pid() AS pid").fetchone()
            assert row is not None
            self.backends.add(row["pid"])
            yield connection

    def absorb(self, learner: str) -> None:
        """After an operation of `learner` that may have inserted rows: the new rows must be hers, the old ones as they were, and nothing else."""
        after = snapshot(self.owner)
        for table in TABLES:
            for key, value in after[table].items():
                if key not in self.model.rows[table]:
                    assert value[0] == learner, f"{table}: a row of {value[0]} appeared in a lease of {learner}"
                    self.model.rows[table][key] = value
        self.check(after)

    def check(self, after: Snapshot | None = None) -> None:
        """Exactness, frame and words: the tables hold the model's rows, unchanged, and no canary is in a row of another learner."""
        after = snapshot(self.owner) if after is None else after
        for table in TABLES:
            held, expected = after[table], self.model.rows[table]
            assert set(held) == set(expected), f"{table}: the rows are not the model's (extra {sorted(set(held) - set(expected))}, missing {sorted(set(expected) - set(held))})"
            changed = [key for key in expected if held[key] != expected[key]]
            assert changed == [], f"{table}: rows of the model were changed: {changed}"
            for learner, text in held.values():
                foreign = [c for c, who in self.model.canaries.items() if who != learner and canary_in(c, text)]
                assert foreign == [], f"{table}: a row of {learner} holds the words of another learner ({foreign})"

    # -- the operations -----------------------------------------------------------------------------------------------------

    def write(self, learner: str, thread: str) -> None:
        canary = self.canary(learner)
        with self.leased(learner) as connection:
            stored = save(connection, thread, words=[canary, "second"], note=canary)
            PostgresSaver(connection).put_writes(stored, [("words", [canary])], "task-1")
        self.absorb(learner)

    def write_then_fail(self, learner: str, thread: str) -> None:
        """A lease whose caller fails after the library's first statements: the transaction ends with the failure and nothing of it is left."""
        canary = self.canary(learner)
        try:
            with self.leased(learner) as connection:
                stored = save(connection, thread, words=[canary], note=canary)
                PostgresSaver(connection).put_writes(stored, [("words", [canary])], "task-1")
                raise Interrupted
        except Interrupted:
            pass
        self.check()  # the model did not change and the tables hold exactly its rows

    def write_over_the_key_of_another(self, learner: str, pick: int) -> None:
        """A checkpoint of `learner` under the thread id, the namespace and the checkpoint id of a row that another learner holds: refused (the existing row is
        not the scope's to change) or skipped, and in neither case a change of that row or a read of it."""
        victims = self.model.foreign_checkpoints(learner)
        if not victims:
            return
        thread, namespace, checkpoint_id = victims[pick % len(victims)]
        canary = self.canary(learner)
        checkpoint = checkpoint_with(words=[canary], note=canary)
        checkpoint["id"] = checkpoint_id
        try:
            with self.leased(learner) as connection:
                PostgresSaver(connection).put(config(thread, namespace), checkpoint, METADATA, dict(checkpoint["channel_versions"]))
        except errors.InsufficientPrivilege:
            self.check()  # refused: the lease's transaction took the blob rows of the same call with it
            return
        self.absorb(learner)

    def write_over_the_writes_of_another(self, learner: str, pick: int) -> None:
        """Pending writes of `learner` under the key of a checkpoint that another learner holds, with the task id that learner used: skipped, not merged."""
        victims = self.model.foreign_checkpoints(learner)
        if not victims:
            return
        thread, namespace, checkpoint_id = victims[pick % len(victims)]
        canary = self.canary(learner)
        with self.leased(learner) as connection:
            PostgresSaver(connection).put_writes(config(thread, namespace, checkpoint_id), [("words", [canary])], "task-1")
        self.absorb(learner)

    def delete(self, learner: str, thread: str) -> None:
        with self.leased(learner) as connection:
            PostgresSaver(connection).delete_thread(thread)
        self.model.forget(learner, thread)
        self.check()

    def read_everything(self, learner: str) -> None:
        with self.leased(learner) as connection:
            listed = PostgresSaver(connection).list(None)
            seen = [(t.config["configurable"]["thread_id"], t.checkpoint["id"], repr(t.checkpoint["channel_values"]), repr(t.pending_writes)) for t in listed]
        assert sorted((thread, checkpoint) for thread, checkpoint, _, _ in seen) == self.model.checkpoints_of(learner)
        for _, _, values, writes in seen:
            assert not [c for c, who in self.model.canaries.items() if who != learner and c in values + writes], "another learner's words were read"

    def read_thread(self, learner: str, thread: str) -> None:
        """The latest checkpoint of the thread as the library's `get_tuple` returns it: the learner's own, or none when the learner has none."""
        with self.leased(learner) as connection:
            saver = PostgresSaver(connection)
            got = saver.get_tuple(config(thread))
            listed = [t.checkpoint["id"] for t in saver.list(config(thread))]
        own = [checkpoint for _, checkpoint in self.model.checkpoints_of(learner, thread)]
        assert sorted(listed) == own
        if not own:
            assert got is None, "a lease read a thread that it has no row of"
        else:
            assert got is not None and got.checkpoint["id"] == max(own)
            seen = repr(got.checkpoint["channel_values"]) + repr(got.pending_writes)
            assert not [c for c, who in self.model.canaries.items() if who != learner and c in seen], "another learner's words were read"

    def outside_a_lease(self) -> None:
        """A connection that no lease holds, right after leases of other learners: it sees no row and writes none (A12)."""
        with self.pool.connection() as connection:
            setting = connection.execute("SELECT current_setting('app.learner_id', true) AS value").fetchone()
            assert setting is not None and setting["value"] in (None, ""), "a scope outlived its lease"
            for table in TABLES:
                row = connection.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table}").fetchone()
                assert row is not None and row["n"] == 0, f"a connection outside a lease saw rows of {table}"
            for statement in (
                f"INSERT INTO {SCHEMA}.checkpoint_blobs (thread_id, channel, version, type, blob) VALUES ('thread-x', 'c', '1', 'bytes', NULL)",
                f"INSERT INTO {SCHEMA}.checkpoint_blobs (thread_id, channel, version, type, blob, learner_id) VALUES ('thread-x', 'c', '1', 'bytes', NULL, 'learner-a')",
            ):
                try:
                    connection.execute(statement)  # type: ignore[call-overload]
                except (errors.CheckViolation, errors.InsufficientPrivilege):
                    continue
                raise AssertionError("a connection outside a lease wrote a row")
            deleted = connection.execute(f"DELETE FROM {SCHEMA}.checkpoints").rowcount
            assert deleted == 0, "a connection outside a lease deleted rows"
        self.check()
