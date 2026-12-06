"""`PgHeldOut`, the synchronous `HeldOutPort` over PostgreSQL that `001`'s assembler calls with its own start transaction (specs/008-outcomes
T094; OUT-P1 S1): the same answers as the in-memory port (the checks of `tests/contract/outcomes/test_held_out_port_contract.py`, over the real
database), the read taken in the caller's transaction with the learner's row locked `FOR SHARE` (the window job waits for a lesson that is
starting), and a read the scope does not show refused, never answered empty. Skipped where PostgreSQL 16 is not installed. Synthetic data."""

from __future__ import annotations

import asyncio
import os
import threading
import uuid
from typing import Any

import asyncpg
import pytest

from socratic_ai_tutor.family.adapters.pg_family import PgDatabase
from socratic_ai_tutor.outcomes import contracts
from socratic_ai_tutor.outcomes.adapters.pg_held_out import PgHeldOut
from socratic_ai_tutor.outcomes.domain.enrollment import EnrollmentStatus
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.outcomes.harness import World, person, run
from tests.integration.outcomes.pilot import A_CLAIMS, B_CLAIMS, WINDOW_DAY, keys
from tests.integration.outcomes.test_postgres_store import migrated_store

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")


def sync_database(pg_database: Any, login: str | None = None) -> PgDatabase:
    user = login or "postgres"
    return PgDatabase(f"postgresql://{user}@/{pg_database.name}?host={pg_database.socket_dir}", pool_size=4, default_role=None)


@pytest.fixture
def worlds(pg_database: Any):
    """A migrated database with a login role of the app's kind, and the synchronous handles that are closed at the end."""
    opened: list[PgDatabase] = []

    def make(login: str | None = None) -> PgDatabase:
        database = sync_database(pg_database, login)
        opened.append(database)
        return database

    yield make
    for database in opened:
        database.close()


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_port_answers_as_the_contract_says_over_postgres(pg_database: Any, worlds: Any) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        port = PgHeldOut(worlds())
        assert port.held_out(person(1)) == frozenset()  # nothing is drafted
        await world.lock()
        await world.enroll_cohort(3)  # learner 1 is taught A and held out of B, learner 2 the other way round
        assert port.held_out("learner-stranger") == frozenset()  # a learner who is not in the pilot has no held-out claims
        assert all(isinstance(ref, contracts.ClaimRef) for ref in port.held_out(person(1)))
        assert keys(port.held_out(person(1))) == B_CLAIMS and keys(port.held_out(person(2))) == A_CLAIMS
        first = port.held_out(person(1))
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for(person(1))).status.value == "opened"
        second = port.held_out(person(1))
        assert keys(second) == A_CLAIMS | B_CLAIMS and keys(first) == B_CLAIMS and second != first  # nothing is cached
        assert keys(port.held_out(person(2))) == A_CLAIMS  # another learner's window has not opened
        await world.enrollment.withdraw(person(3), "learner_stopped")
        assert port.held_out(person(3)) == frozenset()  # a learner who left has nothing withheld (OUT-D16)
        assert (await world.enrollment.complete(person(1))).status is EnrollmentStatus.COMPLETED
        assert port.held_out(person(1)) == frozenset()  # the delayed test is done: released

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_in_the_callers_transaction_the_learners_row_is_locked_shared_so_the_window_job_waits_for_the_lesson(pg_database: Any, worlds: Any) -> None:
    """S1, S3: a lesson's start reads the set in its own transaction and holds the learner's lock `FOR SHARE`; the job that opens the window
    takes it `FOR UPDATE` and is blocked until the lesson's transaction ends, so the lesson cannot start on a set that is about to grow."""
    async def prepare() -> World:
        world = World(store=await migrated_store(pg_database))
        await world.lock()
        await world.enroll_cohort(1)
        return world

    world = run(prepare())
    database = worlds()
    port = PgHeldOut(database)
    with database.begin(5.0, scope=LearnerScope(LearnerId(person(1)))) as tx:
        assert keys(port.held_out(person(1), tx)) == B_CLAIMS  # read in the lesson's transaction
        blocked: dict[str, Any] = {}

        def window_job() -> None:
            async def exclusive() -> None:
                connection = await pg_database.connect()
                try:
                    async with connection.transaction():
                        await connection.execute("SET LOCAL lock_timeout = '300ms'")
                        try:
                            await connection.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = $1 FOR UPDATE", person(1))
                            blocked["got"] = True
                        except asyncpg.LockNotAvailableError:
                            blocked["got"] = False
                finally:
                    await connection.close()

            asyncio.run(exclusive())

        thread = threading.Thread(target=window_job)
        thread.start()
        thread.join()
        assert blocked == {"got": False}, "the window job took the learner's lock while a lesson's start held it shared"
    del world


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_transaction_that_does_not_show_the_learner_is_refused_and_never_answered_with_an_empty_set(pg_database: Any, worlds: Any) -> None:
    role = "app_" + uuid.uuid4().hex[:10]

    async def prepare() -> None:
        store = await migrated_store(pg_database, role=role)
        world = World(store=store)
        await world.lock()
        await world.enroll_cohort(2)

    run(prepare())
    database = worlds(role)
    port = PgHeldOut(database)
    assert keys(port.held_out(person(1))) == B_CLAIMS  # a read of its own, in the learner's scope
    with database.begin(5.0, scope=LearnerScope(LearnerId(person(1)))) as tx:
        assert keys(port.held_out(person(1), tx)) == B_CLAIMS
        with pytest.raises(asyncpg.InsufficientPrivilegeError):  # scoped to learner 1, learner 2 is refused: the lesson fails closed
            port.held_out(person(2), tx)


def test_a_handle_that_is_not_a_database_transaction_is_refused(worlds: Any) -> None:
    class NotADatabaseTx:
        tx_id = "tx-1"
        is_open = True

    port = PgHeldOut(worlds())
    with pytest.raises(TypeError):
        port.held_out(person(1), NotADatabaseTx())
