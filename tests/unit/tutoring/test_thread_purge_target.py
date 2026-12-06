"""T131 (specs/009-platform; specs/004-family FR-FAM-7, FAM-D10, FAM-D33, FAM-P1; specs/001-tutoring T167): the manifest entry of the turn graph's
checkpoint threads, `tutoring_cp`. The target refuses unless the learner's gate says `Deleted` and the id is an id, and then calls its purgers; the
PostgreSQL purger runs one transaction as the purge role with one DELETE per table of the threads, each on the learner column alone. The tables
themselves, the policies and the grants are shown on a real PostgreSQL by tests/integration/platform/test_checkpoint_purge_pg.py. Synthetic ids only."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS, PurgeRefused
from socratic_ai_tutor.tutoring.adapters.purge import PURGE_ROLE, TutoringPurgeTarget
from socratic_ai_tutor.tutoring.adapters.thread_purge import DELETES, SCHEMA, THREAD_TABLES, PgThreadsPurger, ThreadsPurgeTarget

LEARNER = "learner-synthetic-1"


@dataclass
class Gate:
    deleted: set[str] = field(default_factory=set)

    def is_deleted(self, learner_id: str) -> bool:
        return learner_id in self.deleted


@dataclass
class Purger:
    purged: list[str] = field(default_factory=list)

    def purge_learner(self, learner_id: str) -> int:
        self.purged.append(learner_id)
        return 1


@dataclass
class Transaction:
    statements: list[tuple[str, tuple[Any, ...]]]
    rows: list[int]  # rows each statement returns, in order
    fail_at: int | None = None

    def fetch(self, sql: str, *args: Any) -> list[Any]:
        if self.fail_at == len(self.statements):
            raise RuntimeError("synthetic failure")
        self.statements.append((sql, args))
        return [object()] * self.rows[len(self.statements) - 1]


@dataclass
class Database:
    rows: list[int] = field(default_factory=lambda: [2, 3, 5])
    fail_at: int | None = None
    transactions: list[dict[str, Any]] = field(default_factory=list)

    @contextmanager
    def begin(self, lock_timeout_s: float | None = None, *, scope: Any = None, role: str | None = None) -> Any:
        record: dict[str, Any] = {"role": role, "scope": scope, "statements": [], "committed": False}
        self.transactions.append(record)
        yield Transaction(record["statements"], self.rows, self.fail_at)
        record["committed"] = True  # a block that raises never gets here: the real unit of work rolls back


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_target_is_the_manifest_entry_of_the_checkpoint_threads_and_not_the_tutoring_one() -> None:
    target = ThreadsPurgeTarget(Gate(), Purger())
    assert target.schema == "tutoring_cp" == SCHEMA and "tutoring_cp" in LEARNER_DATA_SCHEMAS
    assert TutoringPurgeTarget(Gate(), Purger()).schema == "tutoring" != target.schema


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_deleted_learners_threads_are_purged_once_per_call_and_the_call_can_be_repeated() -> None:
    purger = Purger()
    target = ThreadsPurgeTarget(Gate({LEARNER}), purger)
    target.purge(LEARNER)
    target.purge(LEARNER)
    assert purger.purged == [LEARNER, LEARNER]


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize("learner", [LEARNER, "no one", "", "a/b", "x" * 101])
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_the_id_is_an_id(learner: str) -> None:
    purger = Purger()
    with pytest.raises(PurgeRefused) as refused:
        ThreadsPurgeTarget(Gate({"someone-else"}), purger).purge(learner)
    assert str(refused.value) in {"not_deleted", "invalid"} and purger.purged == []


def test_the_refusal_names_why_in_a_fixed_word() -> None:
    target = ThreadsPurgeTarget(Gate(), Purger())
    with pytest.raises(PurgeRefused, match="^invalid$"):
        target.purge("a b")
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        target.purge(LEARNER)


def test_every_purger_is_called_and_a_target_without_one_is_refused() -> None:
    first, second = Purger(), Purger()
    ThreadsPurgeTarget(Gate({LEARNER}), first, second).purge(LEARNER)
    assert first.purged == second.purged == [LEARNER]
    with pytest.raises(ValueError, match="at least one store"):
        ThreadsPurgeTarget(Gate())


# --- the PostgreSQL purger: one transaction, as the purge role, one DELETE per table, on the learner column alone ------------------------


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_purger_deletes_from_the_three_tables_of_the_threads_in_one_transaction_as_the_purge_role() -> None:
    db = Database()
    assert PgThreadsPurger(db).purge_learner(LEARNER) == 10
    assert len(db.transactions) == 1
    [transaction] = db.transactions
    assert transaction["role"] == PURGE_ROLE == "socratic_ai_tutor_purge" and transaction["scope"] is None  # no scope: the policies name no learner
    assert transaction["committed"]
    assert transaction["statements"] == [(sql, (LEARNER,)) for sql in DELETES]  # the learner's id is the only argument: nothing is spliced into the text


def test_the_statements_are_one_delete_per_table_of_the_threads_on_the_learner_column_alone() -> None:
    assert THREAD_TABLES == ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
    assert DELETES == (
        "DELETE FROM tutoring_cp.checkpoint_writes WHERE learner_id = $1 RETURNING 1",
        "DELETE FROM tutoring_cp.checkpoint_blobs WHERE learner_id = $1 RETURNING 1",
        "DELETE FROM tutoring_cp.checkpoints WHERE learner_id = $1 RETURNING 1",
    )
    assert "checkpoint_migrations" not in "".join(DELETES)


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_failure_half_way_leaves_the_transaction_uncommitted_and_the_error_reaches_the_job() -> None:
    db = Database(fail_at=1)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        PgThreadsPurger(db).purge_learner(LEARNER)
    [transaction] = db.transactions
    assert not transaction["committed"] and len(transaction["statements"]) == 1  # the second DELETE never ran, and the first is not committed


def test_the_role_can_be_named_and_a_purger_that_finds_nothing_says_zero() -> None:
    db = Database(rows=[0, 0, 0])
    assert PgThreadsPurger(db, role="some_other_role").purge_learner(LEARNER) == 0
    assert db.transactions[0]["role"] == "some_other_role"
