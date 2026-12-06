"""The edges of `PgOutcomesStore` against a real PostgreSQL 16: the register's projection of a withdrawal and of a whole lifecycle onto `enrollment_state`,
the locks a transaction takes more than once, the refusal to upgrade a shared lock, and a snapshot that is not there (specs/008-outcomes OUT-I3, OUT-P1 S1;
plan.md OUT-D25). Skipped where PostgreSQL 16 is not installed; the mutation runs use the in-memory store. Synthetic data only."""

from __future__ import annotations

import os

import pytest

from socratic_ai_tutor.outcomes.adapters.pg_outcomes import PgOutcomesStore, scope_of
from socratic_ai_tutor.outcomes.application.held_out import HeldOutService
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from tests.integration.outcomes.harness import PRE_DAY, World, person, ready, run, sit
from tests.integration.outcomes.pilot import B_CLAIMS, WINDOW_DAY, keys
from tests.integration.outcomes.test_postgres_store import migrated_store, query

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_withdrawal_and_a_completion_reach_the_read_model_with_their_times_and_reasons_and_the_numbers_stay(pg_database) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        await ready(world, 3)
        await world.enrollment.withdraw(person(3), "learner_stopped")
        assert (await world.enroll(4)).seq == 4  # the withdrawn learner's number is not reused
        world.go_to(WINDOW_DAY)
        assert (await world.window.run_for(person(1))).status.value == "opened"
        await world.enrollment.complete(person(1))
        rows = await query(pg_database, "SELECT learner_id, seq, arm, status, withdrawn_reason, ended_at, window_opened_at FROM outcomes.enrollment_state ORDER BY seq")
        assert [(r["learner_id"], r["seq"], r["status"], r["withdrawn_reason"]) for r in rows] == [
            (person(1), 1, "Completed", None), (person(2), 2, "Active", None), (person(3), 3, "Withdrawn", "learner_stopped"), (person(4), 4, "Active", None)]
        assert rows[0]["window_opened_at"] is not None and rows[0]["ended_at"] is not None and rows[1]["ended_at"] is None
        assert rows[2]["ended_at"] is not None and rows[2]["window_opened_at"] is None  # a learner who left never had a window
        register = await world.register()
        assert [(e.seq, e.status) for e in register.enrollments] == [(e.seq, E.EnrollmentStatus(r["status"])) for e, r in zip(register.enrollments, rows, strict=True)]
        async with world.store.begin() as tx:  # the model that a lesson's start reads agrees with the log, status and times included
            for enrolled in register.enrollments:
                assert await tx.enrollment_of(enrolled.learner_id) == enrolled

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_transaction_may_ask_for_a_lock_it_already_holds_and_never_upgrades_a_shared_one(pg_database) -> None:
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        async with store.begin() as tx:
            await tx.lock_register()
            await tx.lock_register()  # the same lock again: nothing waits for itself
            await tx.lock_learner(person(1), exclusive=True)
            await tx.lock_learner(person(1), exclusive=True)
            await tx.lock_learner(person(1), exclusive=False)  # an exclusive hold is at least as strong as a shared one
            await tx.lock_learner(person(2), exclusive=False)
            await tx.lock_learner(person(2), exclusive=False)
            with pytest.raises(RuntimeError, match="^a transaction does not upgrade a shared lock of a learner$"):  # two such transactions would deadlock
                await tx.lock_learner(person(2), exclusive=True)
            with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
                await tx.lock_learner("not an id", exclusive=False)

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_a_snapshot_that_was_never_stored_is_not_there(pg_database) -> None:
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        async with store.begin() as tx:
            assert await tx.snapshot("0" * 64) is None
            assert await tx.read("decisions:" + "0" * 64) == []
            assert await tx.streams("assessment:") == []

    run(scenario())


def test_a_store_scoped_to_a_learner_needs_a_well_formed_id_and_the_streams_name_their_scope(pg_database) -> None:
    store = PgOutcomesStore(lambda: pg_database.connect())
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        store.for_learner("not an id")
    assert scope_of("protocol:pilot-2027") == scope_of("decisions:abc") == "cohort"
    assert scope_of("register:register-2027") == "ops"
    assert [scope_of(name) for name in ("assessment:c:s", "offer:c", "survey:c")] == ["learner"] * 3


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_streams_of_a_learner_whose_id_extends_anothers_are_told_apart_against_postgres(pg_database) -> None:
    """The colon hazard of `test_learner_ids.py` on the real store: `assessment:kid-a:` is a prefix of `assessment:kid-a:b:<session>`."""
    async def scenario() -> None:
        from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
        from tests.property.outcomes.strategies import owner

        world = World(store=await migrated_store(pg_database))
        await world.lock()
        for who in ("kid-a", "kid-a:b"):
            assert isinstance(await world.enrollment.enroll(who, placement_ok=True, stratum="typical", assent_at=None,
                                                            word=owner(OwnerAction.ENROLL)), E.Enrollment)
        world.go_to(PRE_DAY)
        await sit(world, "kid-a:b", AssessmentKind.PRE)
        began = await world.assessment.begin("kid-a", AssessmentKind.PRE)
        assert began.learner_id == "kid-a"  # not `already_assessed`: that session is the other learner's
        rows = await query(pg_database, "SELECT DISTINCT learner_id FROM outcomes.event_log WHERE stream LIKE 'assessment:kid-a:%' ORDER BY learner_id")
        assert [r["learner_id"] for r in rows] == ["kid-a", "kid-a:b"]

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_held_out_service_reads_through_the_stores_transaction_and_a_second_read_in_it_sees_the_same_enrollment(pg_database) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        await ready(world, 1)
        service = HeldOutService(world.store)
        async with world.store.begin() as tx:
            first = await service.held_out_in(tx, person(1))
            second = await service.held_out_in(tx, person(1))  # the shared lock is taken once and kept
        assert keys(first) == keys(second) == B_CLAIMS

    run(scenario())


def test_the_postgres_store_refuses_a_stream_without_its_learner_or_a_learner_on_another_stream_before_it_writes_anything(pg_database) -> None:
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        message = "^a learner's stream names its learner and no other stream does$"
        async with store.begin() as tx:
            with pytest.raises(ValueError, match=message):
                await tx.append(f"offer:{person(1)}", ["x"])
            with pytest.raises(ValueError, match=message):
                await tx.append("register:register-2027", ["x"], learner_id=person(1))
        assert await query(pg_database, "SELECT 1 FROM outcomes.event_log") == []

    run(scenario())
