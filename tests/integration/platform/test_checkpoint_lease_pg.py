"""The scoped connection with the real driver and the real library on PostgreSQL 16 (specs/009-platform PLT-D40 (3), T133, T129, T126;
PLT-P2 S6, A12).

LangGraph's own saver (`PostgresSaver`, langgraph-checkpoint-postgres 3.2.1, never mocked) runs on connections that the platform's pool
(`open_thread_leases`) opens as a login that is a member of `socratic_ai_tutor_app`, with `tutoring_cp` alone on its `search_path`, and that a
lease scopes to one learner for one operation. The database is the real one: the migrator's run of `platform` and `tutoring` (including
`0003_tutoring_cp.sql`), two or three invented learners, and every value that must not leak a unique canary.

What is checked: the startup check refuses a superuser, a `BYPASSRLS` login and a login that is not the application's, and a DSN cannot widen
the path; the library's own writes carry the lease's learner and its reads, lists and deletes see that learner's rows only; another learner's
thread id read, listed, deleted or written with an existing key changes and shows nothing; one connection that serves two learners in turn
(more than the prepared-statement threshold) carries nothing of the first into the second; a connection used outside a lease sees and writes
nothing, also right after a lease; a lease whose operation failed leaves no setting and no rows, and a connection that the server dropped is
replaced; leases held by several threads at once keep every learner apart; the application login can neither change the schema nor empty a
table nor call `setup()`; the library's `prune` works in a lease with `strategy="delete"` and its `keep_latest` does not (a documented limit of
the library at the pinned version); and the canary sweep (T125) reads the `bytea` columns in which the library keeps a learner's words
(`checkpoint_blobs`, `checkpoint_writes`), which the row's text form shows only as hexadecimal.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from socratic_ai_tutor.platform.adapters.pg_catalog import SweepFinding, sweep
from socratic_ai_tutor.platform.adapters.pg_scoped_connection import PoolSource, ThreadConnection, is_idle, open_thread_leases
from socratic_ai_tutor.platform.application.scope import RlsNotEnforced
from socratic_ai_tutor.platform.application.thread_lease import LeaseStartupFailed, PooledThreadLeases
from socratic_ai_tutor.platform.domain.thread_schema import connection_options
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.platform.checkpoint_pg import (
    METADATA,
    SCHEMA,
    TABLES,
    CheckpointDeployment,
    checkpoint_with,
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
    pytest.mark.invariant("PLT-P2", "integration"),
]

@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    return emptied_deployment(deployment)


A, B, C = (LearnerScope(LearnerId(name)) for name in ("learner-a", "learner-b", "learner-c"))
CANARY_A, CANARY_B = "ZQ0931 mulberry fountain", "ZQ0932 copper lighthouse"


@contextmanager
def leases_of(d: CheckpointDeployment, *, max_size: int = 2) -> Iterator[PooledThreadLeases[ThreadConnection]]:
    leases = open_thread_leases(d.app_dsn, min_size=1, max_size=max_size, timeout=15)
    try:
        yield leases
    finally:
        leases.close()


@contextmanager
def own_pool(d: CheckpointDeployment, *, max_size: int = 1) -> Iterator[tuple[PooledThreadLeases[ThreadConnection], ConnectionPool[ThreadConnection]]]:
    """Leases over a pool that the test holds, built from the same parts and with the same connection settings as `open_thread_leases`, so that
    the test can also borrow a connection of that pool with no lease (what a careless caller would do)."""
    pool: ConnectionPool[ThreadConnection] = ConnectionPool(
        d.app_dsn,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "options": connection_options(SCHEMA)},
        min_size=max_size,
        max_size=max_size,
        open=False,
        check=ConnectionPool.check_connection,
        timeout=15,
    )
    pool.open(wait=True, timeout=15)
    try:
        yield PooledThreadLeases(PoolSource(pool), schema=SCHEMA, is_idle=is_idle), pool
    finally:
        pool.close()


def backend_of(connection: psycopg.Connection[object]) -> int:
    row = connection.execute("SELECT pg_backend_pid() AS pid").fetchone()
    assert row is not None
    return row["pid"]  # type: ignore[index,no-any-return]


def setting_of(connection: psycopg.Connection[object]) -> str | None:
    row = connection.execute("SELECT current_setting('app.learner_id', true) AS value").fetchone()
    assert row is not None
    return row["value"]  # type: ignore[index,no-any-return]


def thread_ids(saver: PostgresSaver, thread_id: str) -> list[str]:
    return [t.config["configurable"]["checkpoint_id"] for t in saver.list(config(thread_id))]


# --- the startup check ------------------------------------------------------------------------------------------------------


def test_the_application_login_passes_the_startup_check_and_its_connection_opens_as_the_library_needs_it(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases, leases.lease(A) as connection:
        assert isinstance(connection, psycopg.Connection)  # the library tests this with isinstance
        assert connection.autocommit and connection.prepare_threshold == 0
        row = connection.execute(
            "SELECT current_user AS who, current_setting('search_path') AS path, current_setting('app.learner_id') AS learner, "
            "(SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user) AS powerful"
        ).fetchone()
        assert row == {"who": emptied.login, "path": SCHEMA, "learner": "learner-a", "powerful": False}


def test_a_dsn_that_sets_its_own_options_cannot_widen_the_path(emptied: CheckpointDeployment) -> None:
    dsn = emptied.app_dsn + "&options=-c%20search_path%3Dpublic"
    leases = open_thread_leases(dsn, min_size=1, max_size=1, timeout=15)
    try:
        with leases.lease(A) as connection:
            row = connection.execute("SHOW search_path").fetchone()
            assert row == {"search_path": SCHEMA}
    finally:
        leases.close()


def logins_connected(d: CheckpointDeployment, login: str) -> int:
    with d.owner() as owner:
        row = owner.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE usename = %s", (login,)).fetchone()
    assert row is not None
    return row["n"]  # type: ignore[no-any-return]


def wait_until_none_connected(d: CheckpointDeployment, login: str) -> None:
    deadline = time.monotonic() + 5
    while logins_connected(d, login) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert logins_connected(d, login) == 0, "the refused pool left a connection open"


@pytest.mark.parametrize(
    ("attributes", "member", "problems"),
    [
        ("SUPERUSER", True, {"superuser"}),
        ("BYPASSRLS", True, {"bypass-rls"}),
        ("", False, {"not-the-application-role"}),
    ],
)
def test_the_startup_check_refuses_a_login_that_could_bypass_row_level_security_or_is_not_the_applications(
    emptied: CheckpointDeployment, attributes: str, member: bool, problems: set[str]
) -> None:
    login = "ark_cp_x_" + attributes.lower().replace(" ", "") + str(int(member))
    with emptied.owner() as owner:
        owner.execute(f'CREATE ROLE "{login}" LOGIN {attributes}' + (" IN ROLE socratic_ai_tutor_app" if member else ""))
        try:
            with pytest.raises(LeaseStartupFailed) as refused:
                open_thread_leases(emptied.dsn(login), min_size=1, max_size=1, timeout=15)
            assert problems <= set(refused.value.problems) and isinstance(refused.value, RlsNotEnforced)
            wait_until_none_connected(emptied, login)  # the pool was closed, not left connecting
        finally:
            owner.execute(f'DROP ROLE IF EXISTS "{login}"')


def test_a_schema_that_is_not_registered_is_refused_before_any_connection_is_made(emptied: CheckpointDeployment) -> None:
    with pytest.raises(ValueError, match="^not a registered thread schema$"):
        open_thread_leases(emptied.app_dsn, schema="public", timeout=15)
    assert logins_connected(emptied, emptied.login) == 0


# --- the library's own operations, in leases --------------------------------------------------------------------------------


def test_the_libraries_own_operations_run_in_a_lease_and_store_the_learner_of_the_lease(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", words=[CANARY_A, "second"], note=CANARY_A)
            PostgresSaver(connection).put_writes(stored, [("words", [CANARY_A])], "task-1")
        with leases.lease(A) as connection:
            got = PostgresSaver(connection).get_tuple(config("thread-1"))
        assert got is not None and got.checkpoint["channel_values"] == {"words": [CANARY_A, "second"], "note": CANARY_A}
        assert got.pending_writes == [("task-1", "words", [CANARY_A])]
        with leases.lease(A) as connection:
            assert [t.checkpoint["id"] for t in PostgresSaver(connection).list(config("thread-1"))] == [stored["configurable"]["checkpoint_id"]]
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 1, "checkpoint_blobs": 1, "checkpoint_writes": 1}
        assert {t: learners_of(owner, t) for t in TABLES} == {t: ["learner-a"] for t in TABLES}  # the library never names it: the lease does


def test_a_threads_rows_are_deleted_by_the_library_in_a_lease_of_its_learner(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", words=[CANARY_A])
            PostgresSaver(connection).put_writes(stored, [("words", [CANARY_A])], "task-1")
        with leases.lease(A) as connection:
            PostgresSaver(connection).delete_thread("thread-1")
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 0, "checkpoint_blobs": 0, "checkpoint_writes": 0}


def test_another_learner_reads_lists_and_deletes_nothing_of_a_thread_it_does_not_own(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", words=[CANARY_A], note=CANARY_A)
            PostgresSaver(connection).put_writes(stored, [("words", [CANARY_A])], "task-1")
        with leases.lease(B) as connection:
            saver = PostgresSaver(connection)
            assert saver.get_tuple(config("thread-1")) is None
            assert saver.get_tuple(config("thread-1", checkpoint_id=stored["configurable"]["checkpoint_id"])) is None
            assert list(saver.list(config("thread-1"))) == [] and list(saver.list(None)) == []
        with leases.lease(B) as connection:
            PostgresSaver(connection).delete_thread("thread-1")  # deletes none of A's rows: they are not B's to see
        with leases.lease(B) as connection:
            PostgresSaver(connection).prune(["thread-1"], strategy="delete")
        with leases.lease(A) as connection:
            assert PostgresSaver(connection).get_tuple(config("thread-1")) is not None
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 1, "checkpoint_blobs": 1, "checkpoint_writes": 1}


def test_another_learners_write_under_a_thread_id_that_exists_is_a_row_of_its_own_and_never_a_change_to_the_first(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            save(connection, "thread-1", note=CANARY_A)
        with leases.lease(B) as connection:
            save(connection, "thread-1", note=CANARY_B)  # a fresh checkpoint id: its own row, stored as B
        with leases.lease(A) as connection:
            seen_by_a = [t.checkpoint["channel_values"] for t in PostgresSaver(connection).list(config("thread-1"))]
        with leases.lease(B) as connection:
            seen_by_b = [t.checkpoint["channel_values"] for t in PostgresSaver(connection).list(config("thread-1"))]
    assert seen_by_a == [{"note": CANARY_A}] and seen_by_b == [{"note": CANARY_B}]
    with emptied.owner() as owner:
        assert learners_of(owner, "checkpoints") == ["learner-a", "learner-b"]


def test_another_learners_write_with_the_key_of_an_existing_checkpoint_is_refused_and_leaves_that_row_as_it_was(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", note=CANARY_A)
        with emptied.owner() as owner:
            before = [dict(r) for r in owner.execute(f"SELECT * FROM {SCHEMA}.checkpoints")]
        forged = checkpoint_with(note=CANARY_B)
        forged["id"] = stored["configurable"]["checkpoint_id"]  # the key of A's row: the upsert would have to change a row that is not B's
        with pytest.raises(errors.InsufficientPrivilege), leases.lease(B) as connection:
            PostgresSaver(connection).put(config("thread-1"), forged, METADATA, {})
        with leases.lease(A) as connection:
            assert PostgresSaver(connection).get_tuple(config("thread-1")).checkpoint["channel_values"] == {"note": CANARY_A}  # type: ignore[union-attr]
    with emptied.owner() as owner:
        assert [dict(r) for r in owner.execute(f"SELECT * FROM {SCHEMA}.checkpoints")] == before


def test_another_learners_blob_under_the_key_of_an_existing_blob_is_skipped_and_never_overwrites_nor_shows_it(emptied: CheckpointDeployment) -> None:
    """The library's blob insert is `ON CONFLICT DO NOTHING`: a key that exists under another learner is skipped. Thread ids are session ids, unique
    to a learner, so this is not a case that a session meets; the test is that it can neither leak nor overwrite."""
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", words=[CANARY_A])
        version_of_a = stored["configurable"]["checkpoint_id"]  # `save` versions a channel by the checkpoint's own id
        with leases.lease(B) as connection:
            mine = checkpoint_with(words=[CANARY_B])
            PostgresSaver(connection).put(config("thread-1"), mine, METADATA, {"words": version_of_a})  # B's blob has A's key: skipped
        with leases.lease(A) as connection:
            got = PostgresSaver(connection).get_tuple(config("thread-1", checkpoint_id=version_of_a))
            assert got is not None and got.checkpoint["channel_values"] == {"words": [CANARY_A]}
    with emptied.owner() as owner:
        blobs = [bytes(r["blob"]) for r in owner.execute(f"SELECT blob FROM {SCHEMA}.checkpoint_blobs")]
        assert len(blobs) == 1 and CANARY_A.encode() in blobs[0] and CANARY_B.encode() not in blobs[0]
        assert learners_of(owner, "checkpoint_blobs") == ["learner-a"] and learners_of(owner, "checkpoints") == ["learner-a", "learner-b"]


def test_a_row_named_for_another_learner_is_refused_whatever_the_statement(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases, pytest.raises(errors.InsufficientPrivilege), leases.lease(A) as connection:
        connection.execute(
            f"INSERT INTO {SCHEMA}.checkpoints (thread_id, checkpoint_id, checkpoint, learner_id) VALUES ('thread-1', 'x', '{{}}', 'learner-b')"
        )
    with emptied.owner() as owner:
        assert counts(owner)["checkpoints"] == 0


# --- one connection, several learners, no scope outside a lease ------------------------------------------------------------


def test_one_connection_serving_two_learners_in_turn_carries_nothing_of_the_first_into_the_second(emptied: CheckpointDeployment) -> None:
    rounds = 12  # more than psycopg's default prepared-statement threshold (5): the statements are reused as prepared ones
    with own_pool(emptied, max_size=1) as (leases, _):
        backends = set()
        for n in range(rounds):
            for scope, canary in ((A, CANARY_A), (B, CANARY_B)):
                thread = f"thread-{scope.learner_id}"
                with leases.lease(scope) as connection:
                    backends.add(backend_of(connection))
                    assert setting_of(connection) == scope.learner_id
                    save(connection, thread, note=f"{canary} {n}")
                with leases.lease(scope) as connection:
                    seen = [t.checkpoint["channel_values"]["note"] for t in PostgresSaver(connection).list(config(thread))]
                    other = [t for t in PostgresSaver(connection).list(config(f"thread-{(B if scope is A else A).learner_id}"))]
                assert len(seen) == n + 1 and all(s.startswith(canary) for s in seen) and other == []
        assert len(backends) == 1, "the test is about one connection serving both learners"
    with emptied.owner() as owner:
        assert counts(owner)["checkpoints"] == 2 * rounds and learners_of(owner, "checkpoints") == ["learner-a", "learner-b"]


def test_a_connection_used_outside_a_lease_sees_and_writes_nothing_also_right_after_a_lease(emptied: CheckpointDeployment) -> None:
    with own_pool(emptied, max_size=1) as (leases, pool):
        with leases.lease(A) as connection:
            save(connection, "thread-1", note=CANARY_A, words=[CANARY_A])
            lease_backend = backend_of(connection)
        with pool.connection() as bare:  # no lease: the very connection that A's lease used
            assert backend_of(bare) == lease_backend
            assert setting_of(bare) in (None, "")  # the transaction-local setting ended with the transaction
            saver = PostgresSaver(bare)
            assert saver.get_tuple(config("thread-1")) is None and list(saver.list(None)) == []
            for table in TABLES:
                row = bare.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table}").fetchone()
                assert row == {"n": 0}
            with pytest.raises(errors.CheckViolation):  # the setting reads as empty after a lease: the form check of `learner_id` refuses it
                save(bare, "thread-2", note=CANARY_B)
            saver.delete_thread("thread-1")  # deletes nothing: no row is visible without a scope
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 1, "checkpoint_blobs": 1, "checkpoint_writes": 0}


def test_a_connection_that_never_had_a_scope_sees_and_writes_nothing(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases, leases.lease(A) as connection:
        save(connection, "thread-1", note=CANARY_A)
    with emptied.as_login(emptied.login) as bare:
        assert setting_of(bare) is None
        assert PostgresSaver(bare).get_tuple(config("thread-1")) is None
        with pytest.raises(errors.InsufficientPrivilege):  # no setting at all: the default is NULL, which no policy accepts
            save(bare, "thread-2", note=CANARY_B)


def test_a_lease_whose_operation_failed_leaves_no_row_and_no_setting_and_the_connection_serves_the_next_learner(emptied: CheckpointDeployment) -> None:
    class Boom(Exception):
        pass

    with own_pool(emptied, max_size=1) as (leases, pool):
        with pytest.raises(Boom), leases.lease(A) as connection:
            save(connection, "thread-1", note=CANARY_A)  # written inside the lease's transaction ...
            lease_backend = backend_of(connection)
            raise Boom  # ... and rolled back with it
        with pytest.raises(errors.UndefinedTable), leases.lease(A) as connection:
            connection.execute("SELECT * FROM no_such_table")  # an error inside the transaction: the transaction is aborted, then rolled back
        with leases.lease(B) as connection:
            assert backend_of(connection) == lease_backend and setting_of(connection) == "learner-b"  # the same connection, and only B's scope
            assert PostgresSaver(connection).get_tuple(config("thread-1")) is None
        with pool.connection() as bare:
            assert setting_of(bare) in (None, "")
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 0, "checkpoint_blobs": 0, "checkpoint_writes": 0}


def test_a_connection_that_the_server_dropped_during_a_lease_is_replaced_and_the_next_lease_works(emptied: CheckpointDeployment) -> None:
    with own_pool(emptied, max_size=1) as (leases, _), emptied.owner() as owner:
        with pytest.raises(psycopg.OperationalError), leases.lease(A) as connection:
            dropped = backend_of(connection)
            owner.execute("SELECT pg_terminate_backend(%s)", (dropped,))
            connection.execute("SELECT 1")
        with leases.lease(B) as connection:
            assert backend_of(connection) != dropped and setting_of(connection) == "learner-b"
            save(connection, "thread-1", note=CANARY_B)
        with leases.lease(B) as connection:
            assert PostgresSaver(connection).get_tuple(config("thread-1")) is not None


def test_two_leases_at_once_hold_two_connections_each_scoped_to_its_own_learner(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied, max_size=2) as leases, leases.lease(A) as first, leases.lease(B) as second:
        assert backend_of(first) != backend_of(second)
        assert (setting_of(first), setting_of(second)) == ("learner-a", "learner-b")
        save(first, "thread-a", note=CANARY_A)
        save(second, "thread-b", note=CANARY_B)
    with emptied.owner() as owner:
        rows = {r["thread_id"]: r["learner_id"] for r in owner.execute(f"SELECT thread_id, learner_id FROM {SCHEMA}.checkpoints")}
    assert rows == {"thread-a": "learner-a", "thread-b": "learner-b"}


def test_leases_held_by_several_threads_at_once_keep_every_learner_apart(emptied: CheckpointDeployment) -> None:
    scopes = (A, B, C)
    problems: list[str] = []
    with leases_of(emptied, max_size=4) as leases:

        def worker(scope: LearnerScope, n: int) -> None:
            thread = f"thread-{scope.learner_id}-{n}"
            try:
                for i in range(8):
                    with leases.lease(scope) as connection:
                        save(connection, thread, note=f"{scope.learner_id} {n} {i}", words=[f"{scope.learner_id} {n} {i}"])
                    with leases.lease(scope) as connection:
                        saver = PostgresSaver(connection)
                        mine = list(saver.list(config(thread)))
                        everything = list(saver.list(None))
                    if len(mine) != i + 1 or any(not t.checkpoint["channel_values"]["note"].startswith(scope.learner_id) for t in everything):
                        problems.append(f"{scope.learner_id} {n} {i}: saw {len(mine)} of its own, {len(everything)} in all")
            except Exception as error:  # noqa: BLE001  (the point is to see what a worker thread raised)
                problems.append(f"{scope.learner_id} {n}: {type(error).__name__}: {str(error)[:80]}")

        workers = [threading.Thread(target=worker, args=(scope, n)) for scope in scopes for n in range(2)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(timeout=90)
        assert not any(w.is_alive() for w in workers), "a worker did not finish"
    assert problems == []
    with emptied.owner() as owner:
        assert counts(owner)["checkpoints"] == len(scopes) * 2 * 8 and learners_of(owner, "checkpoints") == ["learner-a", "learner-b", "learner-c"]
        for row in owner.execute(f"SELECT thread_id, learner_id FROM {SCHEMA}.checkpoints"):
            assert row["thread_id"].startswith(f"thread-{row['learner_id']}-")


# --- what the application's login can and cannot do --------------------------------------------------------------------------


def test_the_application_login_can_neither_change_the_schema_nor_empty_a_table_nor_run_the_librarys_setup(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        for statement in (
            f"CREATE TABLE {SCHEMA}.checkpoint_extras (thread_id text)",
            f"ALTER TABLE {SCHEMA}.checkpoints DISABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {SCHEMA}.checkpoints NO FORCE ROW LEVEL SECURITY",
            f"DROP POLICY by_learner ON {SCHEMA}.checkpoints",
            f"TRUNCATE {SCHEMA}.checkpoints",  # TRUNCATE ignores row-level security: the role has no right to it
            f"SELECT * FROM {SCHEMA}.checkpoint_migrations",
            f"DROP TABLE {SCHEMA}.checkpoints",
        ):
            with pytest.raises((errors.InsufficientPrivilege, errors.UndefinedObject)), leases.lease(A) as connection:
                connection.execute(statement)  # type: ignore[arg-type]
        with pytest.raises(errors.InsufficientPrivilege), leases.lease(A) as connection:
            PostgresSaver(connection).setup()
    with emptied.owner() as owner:
        row = owner.execute(
            "SELECT count(*) FILTER (WHERE relrowsecurity AND relforcerowsecurity) AS locked, count(*) AS n FROM pg_class "
            "WHERE relnamespace = %s::regnamespace AND relname = ANY(%s)",
            (SCHEMA, list(TABLES)),
        ).fetchone()
        assert row == {"locked": 3, "n": 3}


def test_the_librarys_prune_with_the_delete_strategy_works_in_a_lease_and_keep_latest_does_not(emptied: CheckpointDeployment) -> None:
    """`prune(strategy="keep_latest")` starts its own transaction with `SET TRANSACTION ISOLATION LEVEL`, which PostgreSQL allows only as the
    first statement of a transaction: after the lease's scope statement it is refused (langgraph-checkpoint-postgres 3.2.1). A caller that
    ends a lesson uses `delete_thread` or `prune(strategy="delete")`; a release of the library that changes this is a decision for the
    graph's adapter (001), taken after this test fails."""
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            save(connection, "thread-1", note=CANARY_A)
            save(connection, "thread-1", note=CANARY_A + " again")
        with pytest.raises(errors.ActiveSqlTransaction), leases.lease(A) as connection:
            PostgresSaver(connection).prune(["thread-1"], strategy="keep_latest")
        with emptied.owner() as owner:
            assert counts(owner)["checkpoints"] == 2  # nothing was pruned, and nothing else changed
        with leases.lease(A) as connection:
            PostgresSaver(connection).prune(["thread-1"], strategy="delete")
        with emptied.owner() as owner:
            assert counts(owner) == {"checkpoints": 0, "checkpoint_blobs": 0, "checkpoint_writes": 0}


# --- the canary sweep reads bytea columns (T125) ---------------------------------------------------------------------------------


KOREAN_A = "ZQ0933 눈송이 숲"


def swept(d: CheckpointDeployment, canaries: dict[str, list[str]]) -> list[SweepFinding]:
    async def run() -> list[SweepFinding]:
        connection = await d.database.connect()
        try:
            return await sweep(connection, canaries)
        finally:
            await connection.close()

    return asyncio.run(run())


def where(findings: list[SweepFinding]) -> set[tuple[str, str | None, str, str | None]]:
    return {(f.table, f.column, f.canary_owner, f.row_learner) for f in findings}


def test_the_sweep_finds_a_learners_words_in_the_bytea_columns_where_the_library_keeps_them(emptied: CheckpointDeployment) -> None:
    with leases_of(emptied) as leases:
        with leases.lease(A) as connection:
            stored = save(connection, "thread-1", words=[CANARY_A, KOREAN_A])
            PostgresSaver(connection).put_writes(stored, [("words", [CANARY_A, KOREAN_A])], "task-1")
        with leases.lease(B) as connection:
            save(connection, "thread-2", words=[CANARY_B])
    with emptied.owner() as owner:
        for table in ("checkpoint_blobs", "checkpoint_writes"):  # the row's text form shows a bytea as hexadecimal: text alone cannot see the words
            row = owner.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table} t WHERE t::text LIKE %s", (f"%{CANARY_A}%",)).fetchone()
            assert row == {"n": 0}
    findings = swept(emptied, {"learner-a": [CANARY_A, KOREAN_A], "learner-b": [CANARY_B]})
    assert [f for f in findings if f.foreign] == []
    assert where(findings) == {
        ("tutoring_cp.checkpoint_blobs", "learner_id", "learner-a", "learner-a"),
        ("tutoring_cp.checkpoint_writes", "learner_id", "learner-a", "learner-a"),
        ("tutoring_cp.checkpoint_blobs", "learner_id", "learner-b", "learner-b"),
    }
    assert swept(emptied, {"learner-a": ["ZQ0999 a canary that nobody wrote"]}) == []


def test_a_learners_words_in_a_blob_of_another_learner_are_a_foreign_finding(emptied: CheckpointDeployment) -> None:
    with emptied.owner() as owner:
        for table, columns, values in (
            ("checkpoint_blobs", "channel, version, type, blob", "'words', '1', 'bytes'"),
            ("checkpoint_writes", "checkpoint_id, task_id, idx, channel, type, blob", "'c1', 't1', 0, 'words', 'bytes'"),
        ):
            owner.execute(  # a planted leak: A's words in a row of B
                f"INSERT INTO {SCHEMA}.{table} (thread_id, checkpoint_ns, {columns}, learner_id) VALUES ('thread-x', '', {values}, %s, 'learner-b')",
                (b"\x00\xa8" + CANARY_A.encode() + b"\xc0",),
            )
    leaks = [f for f in swept(emptied, {"learner-a": [CANARY_A], "learner-b": [CANARY_B]}) if f.foreign]
    assert where(leaks) == {
        ("tutoring_cp.checkpoint_blobs", "learner_id", "learner-a", "learner-b"),
        ("tutoring_cp.checkpoint_writes", "learner_id", "learner-a", "learner-b"),
    }


def test_a_learners_words_in_a_bytea_column_of_a_table_that_names_no_learner_are_a_finding(emptied: CheckpointDeployment) -> None:
    with emptied.owner() as owner:
        owner.execute("CREATE TABLE public.sweep_probe_blobs (id integer, payload bytea, other_payload bytea)")
        try:
            owner.execute("INSERT INTO public.sweep_probe_blobs VALUES (1, %s, %s)", (b"no words", b"\x01" + KOREAN_A.encode() + b"\x02"))
            findings = swept(emptied, {"learner-a": [CANARY_A, KOREAN_A]})
        finally:
            owner.execute("DROP TABLE public.sweep_probe_blobs")
    assert [(f.table, f.column, f.canary_owner, f.row_learner, f.foreign) for f in findings] == [
        ("public.sweep_probe_blobs", None, "learner-a", None, True)
    ]
