"""The purge of the checkpoint threads and the policies behind it, on PostgreSQL 16 (specs/009-platform T131, PLT-D39, FR-PLT-24; PLT-P2 S6;
specs/004-family FR-FAM-7, FAM-D10, FAM-D33, FAM-P1).

The rows are written by LangGraph's own saver (`PostgresSaver`, never mocked) in leases of the platform's pool, for three invented learners, so
that each table of the threads holds each learner's words. The purge is the manifest's own: `ThreadsPurgeTarget` over `PgThreadsPurger`, run
through the family context's `PgDatabase` as a login that is a member of `socratic_ai_tutor_purge` and no superuser, with a gate that says
which learners are `Deleted`.

What is checked: the target removes a deleted learner's rows from `checkpoints`, `checkpoint_blobs` and `checkpoint_writes` (her words are
then in none of them) and leaves every column of every row of the others as it was, and again on a second call; a purge on any other word
than `Deleted` deletes nothing; the purge is one transaction (a table that refuses the third statement leaves the first two as they were);
the purge role sees every learner's rows, deletes them, and can neither write, change nor empty a table nor read the library's version
table; the application role, whatever statement it runs and whichever scope it holds, deletes only its own learner's rows, and with no scope
deletes nothing; and `THREAD_TABLES`, the purger's list, is every table of the schema that names a learner, so that a release of the library
that adds one cannot leave a learner's rows out of a deletion.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import asyncpg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import errors

from socratic_ai_tutor.family.adapters.pg_family import PgDatabase
from socratic_ai_tutor.family.contracts import PurgeRefused
from socratic_ai_tutor.platform.adapters.pg_catalog import SweepFinding, sweep
from socratic_ai_tutor.platform.adapters.pg_scoped_connection import ThreadConnection, open_thread_leases
from socratic_ai_tutor.platform.application.thread_lease import PooledThreadLeases
from socratic_ai_tutor.platform.domain.rls import LEARNER_COLUMNS, THREAD_SCHEMAS
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.thread_purge import THREAD_TABLES, PgThreadsPurger, ThreadsPurgeTarget
from tests.integration.platform.checkpoint_pg import (
    SCHEMA,
    TABLES,
    CheckpointDeployment,
    config,
    counts,
    deployed,
    learners_of,
    save,
)
from tests.integration.platform.checkpoint_pg import (
    emptied as emptied_deployment,
)
from tests.pg import PgServer

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
]

PURGE_ROLE = "socratic_ai_tutor_purge"
A, B, C = (LearnerScope(LearnerId(name)) for name in ("learner-a", "learner-b", "learner-c"))
CANARIES = {"learner-a": "ZQ1041 pewter harbour", "learner-b": "ZQ1042 walnut compass", "learner-c": "ZQ1043 saffron ladder"}


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    return emptied_deployment(deployment)


@dataclass
class Gate:
    deleted: set[str] = field(default_factory=set)

    def is_deleted(self, learner_id: str) -> bool:
        return learner_id in self.deleted


@contextmanager
def leases_of(d: CheckpointDeployment) -> Iterator[PooledThreadLeases[ThreadConnection]]:
    leases = open_thread_leases(d.app_dsn, min_size=1, max_size=2, timeout=15)
    try:
        yield leases
    finally:
        leases.close()


@contextmanager
def purge_database(d: CheckpointDeployment) -> Iterator[PgDatabase]:
    """The family context's database, as the login that is a member of the purge role (no `SET ROLE` of its own: the purger names its role)."""
    db = PgDatabase(d.dsn(d.purge_login), pool_size=2, default_role=None)
    try:
        yield db
    finally:
        db.close()


def populate(leases: PooledThreadLeases[ThreadConnection], learner: LearnerScope, thread_id: str) -> None:
    """One checkpoint with a list (a row of `checkpoint_blobs`), a string and one pending write (a row of `checkpoint_writes`), all the learner's
    own words."""
    canary = CANARIES[learner.learner_id]
    with leases.lease(learner) as connection:
        stored = save(connection, thread_id, words=[canary, "second"], note=canary)
        PostgresSaver(connection).put_writes(stored, [("words", [canary])], "task-1")


def three_learners(d: CheckpointDeployment) -> None:
    with leases_of(d) as leases:
        populate(leases, A, "thread-a1")
        populate(leases, A, "thread-a2")
        populate(leases, B, "thread-b1")
        populate(leases, C, "thread-c1")
    with d.owner() as owner:
        assert counts(owner) == {"checkpoints": 4, "checkpoint_blobs": 4, "checkpoint_writes": 4}
        assert {t: learners_of(owner, t) for t in TABLES} == {t: ["learner-a", "learner-b", "learner-c"] for t in TABLES}


def rows_of(d: CheckpointDeployment, *learners: str) -> dict[str, list[dict[str, Any]]]:
    """Every column of every row of these learners, in the three tables, as the superuser sees them (a total order: the row's text)."""
    with d.owner() as owner:
        return {
            table: [
                dict(row)
                for row in owner.execute(
                    f"SELECT * FROM {SCHEMA}.{table} t WHERE learner_id = ANY(%s) ORDER BY t::text", (list(learners),)
                )
            ]
            for table in TABLES
        }


def swept(d: CheckpointDeployment, canaries: dict[str, list[str]]) -> list[SweepFinding]:
    async def run() -> list[SweepFinding]:
        connection = await d.database.connect()
        try:
            return await sweep(connection, canaries)
        finally:
            await connection.close()

    return asyncio.run(run())


# --- the target ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_target_removes_a_deleted_learners_rows_from_the_three_tables_and_only_hers(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    survivors = rows_of(emptied, "learner-b", "learner-c")
    assert all(len(rows) == 2 for rows in survivors.values())
    with purge_database(emptied) as db:
        target = ThreadsPurgeTarget(Gate({"learner-a"}), PgThreadsPurger(db))
        target.purge("learner-a")
        assert rows_of(emptied, "learner-a") == {t: [] for t in TABLES}  # every table of hers
        assert rows_of(emptied, "learner-b", "learner-c") == survivors  # every column of every row of the others, as it was
        with emptied.owner() as owner:
            assert {t: learners_of(owner, t) for t in TABLES} == {t: ["learner-b", "learner-c"] for t in TABLES}
        target.purge("learner-a")  # the second call finds nothing and changes nothing
        assert rows_of(emptied, "learner-b", "learner-c") == survivors
    findings = swept(emptied, {name: [canary] for name, canary in CANARIES.items()})
    assert {(f.canary_owner, f.row_learner) for f in findings} == {("learner-b", "learner-b"), ("learner-c", "learner-c")}  # none of hers is left


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purger_reports_how_many_rows_it_deleted_and_nothing_for_a_learner_with_none(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    with purge_database(emptied) as db:
        purger = PgThreadsPurger(db)
        assert purger.purge_learner("learner-a") == 6  # two threads: a checkpoint, a blob and a write each
        assert purger.purge_learner("learner-a") == 0
        assert purger.purge_learner("learner-without-threads") == 0
        assert purger.purge_learner("learner-b") == 3


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_purge_on_any_other_word_than_deleted_deletes_nothing(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    before = rows_of(emptied, "learner-a", "learner-b", "learner-c")
    with purge_database(emptied) as db:
        target = ThreadsPurgeTarget(Gate({"learner-b"}), PgThreadsPurger(db))  # the gate says that someone else was deleted
        with pytest.raises(PurgeRefused, match="^not_deleted$"):
            target.purge("learner-a")
        with pytest.raises(PurgeRefused, match="^invalid$"):
            target.purge("learner a")
    assert rows_of(emptied, "learner-a", "learner-b", "learner-c") == before


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purge_is_one_transaction_a_table_that_refuses_the_third_statement_leaves_the_first_two_as_they_were(
    emptied: CheckpointDeployment,
) -> None:
    three_learners(emptied)
    before = rows_of(emptied, "learner-a", "learner-b", "learner-c")
    with emptied.owner() as owner, purge_database(emptied) as db:
        owner.execute(f"REVOKE DELETE ON {SCHEMA}.checkpoints FROM {PURGE_ROLE}")  # `checkpoints` is the last table of the purger's list
        try:
            assert THREAD_TABLES[-1] == "checkpoints"
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                PgThreadsPurger(db).purge_learner("learner-a")
            assert rows_of(emptied, "learner-a", "learner-b", "learner-c") == before  # the two deletes that ran were rolled back with it
        finally:
            owner.execute(f"GRANT DELETE ON {SCHEMA}.checkpoints TO {PURGE_ROLE}")
        assert PgThreadsPurger(db).purge_learner("learner-a") == 6  # and with the right back, the purge goes through


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_role_without_the_right_to_delete_the_threads_deletes_nothing_and_the_error_reaches_the_job(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    before = rows_of(emptied, "learner-a", "learner-b", "learner-c")
    notifier = "socratic_ai_tutor_notifier"  # a role of the platform that has no right on this schema
    with emptied.owner() as owner, purge_database(emptied) as db:
        owner.execute(f'GRANT {notifier} TO "{emptied.purge_login}"')  # so that the login may take it, and the refusal is the table's
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                PgThreadsPurger(db, role=notifier).purge_learner("learner-a")
        finally:
            owner.execute(f'REVOKE {notifier} FROM "{emptied.purge_login}"')
    assert rows_of(emptied, "learner-a", "learner-b", "learner-c") == before


# --- the policies behind it -----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_purge_role_sees_every_learners_rows_and_deletes_them_but_can_change_nothing_else(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    with emptied.as_login(emptied.purge_login) as connection:
        for table in TABLES:
            seen = connection.execute(f"SELECT DISTINCT learner_id FROM {SCHEMA}.{table} ORDER BY 1").fetchall()
            assert [r["learner_id"] for r in seen] == ["learner-a", "learner-b", "learner-c"]  # the policy `across_learners`: no scope, every learner
        for statement in (
            f"INSERT INTO {SCHEMA}.checkpoint_blobs (thread_id, channel, version, type, blob, learner_id) VALUES ('t', 'c', '1', 'bytes', NULL, 'learner-x')",
            f"UPDATE {SCHEMA}.checkpoints SET learner_id = 'learner-x'",
            f"UPDATE {SCHEMA}.checkpoint_writes SET blob = ''::bytea",
            f"TRUNCATE {SCHEMA}.checkpoint_blobs",
            f"SELECT * FROM {SCHEMA}.checkpoint_migrations",
            f"DELETE FROM {SCHEMA}.checkpoint_migrations",
            f"DROP TABLE {SCHEMA}.checkpoints",
            f"ALTER TABLE {SCHEMA}.checkpoints DISABLE ROW LEVEL SECURITY",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(statement)  # type: ignore[arg-type]
        deleted = {t: connection.execute(f"DELETE FROM {SCHEMA}.{t} WHERE learner_id = 'learner-a'").rowcount for t in TABLES}
        assert deleted == {"checkpoints": 2, "checkpoint_blobs": 2, "checkpoint_writes": 2}
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 2, "checkpoint_blobs": 2, "checkpoint_writes": 2}
        assert {t: learners_of(owner, t) for t in TABLES} == {t: ["learner-b", "learner-c"] for t in TABLES}


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_application_role_deletes_only_its_own_learners_rows_whatever_the_statement(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    with leases_of(emptied) as leases:
        with leases.lease(B) as connection:
            for table in TABLES:
                assert connection.execute(f"DELETE FROM {SCHEMA}.{table} WHERE learner_id = 'learner-a'").rowcount == 0  # named, and not hers
                assert connection.execute(f"DELETE FROM {SCHEMA}.{table} WHERE learner_id <> 'learner-b'").rowcount == 0
                assert connection.execute(f"DELETE FROM {SCHEMA}.{table} WHERE learner_id IS NULL OR true = false").rowcount == 0
                visible = connection.execute(f"SELECT DISTINCT learner_id FROM {SCHEMA}.{table}").fetchall()
                assert [r["learner_id"] for r in visible] == ["learner-b"]
        with emptied.owner() as owner:
            assert counts(owner) == {"checkpoints": 4, "checkpoint_blobs": 4, "checkpoint_writes": 4}
        with leases.lease(B) as connection:
            for table in TABLES:  # the widest statement there is: hers alone goes
                assert connection.execute(f"DELETE FROM {SCHEMA}.{table}").rowcount == 1
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 3, "checkpoint_blobs": 3, "checkpoint_writes": 3}
        assert {t: learners_of(owner, t) for t in TABLES} == {t: ["learner-a", "learner-c"] for t in TABLES}


@pytest.mark.invariant("PLT-P2", "integration")
def test_the_application_role_with_no_scope_deletes_nothing_and_cannot_empty_a_table(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    with emptied.as_login(emptied.login) as connection:  # the application's login, not in a lease: no scope
        for table in TABLES:
            assert connection.execute(f"DELETE FROM {SCHEMA}.{table}").rowcount == 0
            assert connection.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table}").fetchone() == {"n": 0}  # nor does it see a row
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(f"TRUNCATE {SCHEMA}.{table}")  # type: ignore[arg-type]
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 4, "checkpoint_blobs": 4, "checkpoint_writes": 4}


@pytest.mark.invariant("PLT-P2", "integration")
def test_a_learners_thread_is_deleted_by_the_library_in_her_lease_and_by_nobody_elses(emptied: CheckpointDeployment) -> None:
    three_learners(emptied)
    with leases_of(emptied) as leases:
        with leases.lease(B) as connection:
            PostgresSaver(connection).delete_thread("thread-a1")  # a thread id of A's, in B's lease: nothing of A's is B's to delete
        with leases.lease(A) as connection:
            assert PostgresSaver(connection).get_tuple(config("thread-a1")) is not None
            PostgresSaver(connection).delete_thread("thread-a1")
            assert PostgresSaver(connection).get_tuple(config("thread-a1")) is None
            assert PostgresSaver(connection).get_tuple(config("thread-a2")) is not None  # her other thread stays
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 3, "checkpoint_blobs": 3, "checkpoint_writes": 3}


# --- the purger's list of tables --------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purgers_tables_are_every_table_of_the_schema_that_names_a_learner(emptied: CheckpointDeployment) -> None:
    with emptied.owner() as owner:
        named = {
            r["table_name"]
            for r in owner.execute(
                "SELECT table_name FROM information_schema.columns WHERE table_schema = %s AND column_name = ANY(%s)",
                (SCHEMA, sorted(LEARNER_COLUMNS)),
            )
        }
        every = {r["table_name"] for r in owner.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (SCHEMA,))}
    assert named == set(THREAD_TABLES) == set(TABLES)
    assert every - named == set(THREAD_SCHEMAS[SCHEMA]) == {"checkpoint_migrations"}  # the one table with no learner: version numbers only
