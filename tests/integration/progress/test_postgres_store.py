"""LRN-I1, LRN-I3, LRN-I4 and LRN-P1 against a real PostgreSQL 16: the adapter `PgProgressStore` under the real consumer, with
`004`'s real child gate (the family storage on the same database, read through `ChildGate.token`, specs/002-learner-progress T036).
This is what the proofs assume of the infrastructure (constitution III.4): unique keys, row locks, repeatable read, row-level
security, rollback of a killed transaction, and the gate's share lock that a revocation waits for. Skipped where PostgreSQL 16 is not
installed (`tests/pg.py`); the mutation runs use the in-memory store."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from datetime import date

import asyncpg
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.family.contracts import GateRefused
from socratic_ai_tutor.progress.adapters.pg_progress import PgProgressStore, report_from_json, report_to_json
from socratic_ai_tutor.progress.application.audit import audit_reports
from socratic_ai_tutor.progress.application.consumer import DeletionResult
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import ReportPeriodView
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.progress.fakes import DELETED, GRANTED, REVOKED, Crash, FaultPlan
from tests.integration.progress.harness import FakeLabels, World, closed_row, evidence_row
from tests.integration.progress.pg_world import PgWorld
from tests.pg import PgDatabase
from tests.property.progress import oracles
from tests.property.progress.strategies import BASE, LEARNER, at, evidence_lists, intro, lesson, lesson_lists, periods, recall

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

OTHER = "child-synthetic-2"
I = Outcome.INDEPENDENT


def run(coroutine):
    return asyncio.run(coroutine)


async def fresh_database(pg_database) -> str:
    """The name of a new empty database on the same server."""
    name = "t_" + uuid.uuid4().hex[:12]
    admin = await pg_database.connect()
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()
    return name


def _locked(world: PgWorld) -> bool:
    """Whether the gate row is held by someone: a change that may not wait is refused (the change itself is not made)."""
    from socratic_ai_tutor.family.adapters.locks import LockTimeout

    tx = world.family.begin(0, LEARNER)
    try:
        world.family.gate_rows.read_exclusive(tx, LEARNER)
    except LockTimeout:
        return True
    finally:
        tx.rollback()
    return False


@pytest.fixture(autouse=True)
def close_the_family_storages():
    yield
    for world in PgWorld.open_worlds:
        world.close()
    PgWorld.open_worlds.clear()


async def deliver(world, *records, learner: str = LEARNER):
    return [await world.consumer.handle(closed_row(r, learner=learner) if hasattr(r, "closed_at") else evidence_row(r, learner=learner))
            for r in records]


@pytest.mark.invariant("LRN-I1", "integration")
@pytest.mark.invariant("LRN-I2", "integration")
def test_evidence_applied_through_postgres_is_stored_with_its_snapshot_and_rehydrates_to_the_same_state(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        records = [recall("evt-3", I, 25, session="sess-2"), intro("evt-1", 0), recall("evt-2", I, 1), intro("evt-4", 3, item="item-calm"),
                   lesson("life-1", seconds=600)]
        results = await deliver(world, *records)
        assert [r.handled for r in results] == [Handled.APPLIED] * 5
        state = await world.progress()
        assert oracles.j1(state) and state.version == 5 and sorted(state.evidence) == ["evt-1", "evt-2", "evt-3", "evt-4"]
        assert await world.sql("SELECT version FROM progress.learner") != [] and (await world.sql("SELECT version FROM progress.learner"))[0]["version"] == 5
        stored = {r["item_id"]: r for r in await world.sql("SELECT * FROM progress.word_state ORDER BY item_id")}
        assert sorted(stored) == ["item-brave", "item-calm"]
        for item, row in stored.items():  # the cache in the table is F(E): rehydration recomputes the same snapshot
            word = state.word(item)
            assert (row["state"], row["box"], row["last_at"], row["next_at"], sorted(row["indep_sessions"]), row["indep_days"],
                    row["last_recall"], (row["last_key_at"], row["last_key_event"]), row["last_version"]) == (
                word.state.value, word.box, word.last_at, word.next_at, sorted(word.indep_sessions), sorted(word.indep_days),
                word.last_recall.value if word.last_recall else None, word.last_key, word.last_version)
        again = await world.progress()
        assert again == state  # a second read, in a new connection, rebuilds the same state from the rows

    run(scenario())


@pytest.mark.invariant("LRN-I1", "integration")
def test_a_duplicate_delivery_adds_no_row_and_the_unique_key_would_refuse_one(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        record = recall("evt-2", I, 1)
        results = await deliver(world, intro("evt-1", 0), record, record, recall("evt-2", Outcome.FAILED, 1))
        assert [r.handled for r in results] == [Handled.APPLIED, Handled.APPLIED, Handled.DUPLICATE, Handled.CONFLICT]
        assert [r["event_id"] for r in await world.sql("SELECT event_id FROM progress.evidence ORDER BY seq")] == ["evt-1", "evt-2"]
        assert [(r["event_id"], r["handled"]) for r in await world.sql("SELECT * FROM progress.processed_events ORDER BY event_id")] == [
            ("evt-1", "applied"), ("evt-2", "applied")]
        with pytest.raises(asyncpg.UniqueViolationError):  # A1 holds in the database even if the code did not check
            await world.sql("INSERT INTO progress.evidence SELECT * FROM progress.evidence WHERE event_id = 'evt-2'")

    run(scenario())


@pytest.mark.invariant("LRN-I1", "integration")
@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(evidence_lists(max_size=7), lesson_lists(max_size=2), st.data())
def test_postgres_and_the_in_memory_store_reach_the_same_state_from_any_deliveries(pg_database, records, lessons, data) -> None:
    """Differential: the same deliveries, in any order and some repeated, through the real consumer over each store."""
    arrivals = data.draw(st.permutations([*records, *lessons]))
    repeated = [data.draw(st.sampled_from(arrivals)) for _ in range(data.draw(st.integers(0, 3)))] if arrivals else []

    async def scenario() -> None:
        # a database of its own for each example: the migration runs once
        world = await PgWorld(PgDatabase(pg_database.socket_dir, await fresh_database(pg_database))).setup()
        try:
            memory = World()
            await deliver(world, *arrivals, *repeated)
            for record in [*arrivals, *repeated]:
                await memory.consumer.handle(closed_row(record) if hasattr(record, "closed_at") else evidence_row(record))
            assert await world.progress() == await memory.progress()
        finally:
            world.close()  # the family storage's pool and thread: one world per example would run the server out of connections

    run(scenario())


# --- LRN-I3: the due-review query ------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_due_reviews_are_exactly_the_rows_of_word_state_with_a_next_review_time_not_after_now(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        await deliver(world, intro("evt-1", 0, item="item-dog"), intro("evt-2", 1, item="item-calm"), intro("evt-3", 2, item="item-brave"),
                      recall("evt-4", I, 3, item="item-moon"), recall("evt-5", I, 30, item="item-moon", session="sess-2"))
        for hours in (0, 1.5, 2, 26.9, 27, 100):
            clock = ManualClock(BASE)
            clock.advance(hours * 3600)
            now = at(hours)
            in_sql = [r["item_id"] for r in await world.sql(
                "SELECT item_id FROM progress.word_state WHERE next_at <= $1 ORDER BY next_at, item_id", now)]
            got = await ProgressQueries(world.uow, clock).due_reviews(LEARNER, 100)
            assert [r.item_id for r in got] == in_sql, hours

    run(scenario())


# --- LRN-P1 ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_consumer_killed_at_any_statement_leaves_no_row_and_the_redelivery_applies_once(pg_database) -> None:
    async def scenario() -> None:
        for point in ("load", "save", "record_processed", "commit"):
            faults = FaultPlan({point: 1})
            world = await PgWorld(PgDatabase(pg_database.socket_dir, await fresh_database(pg_database)), faults=faults).setup()
            try:
                with pytest.raises(Crash):
                    await world.consumer.handle(evidence_row(intro("evt-1")))
                for table in ("evidence", "word_state", "processed_events"):
                    assert await world.sql(f"SELECT 1 FROM progress.{table}") == [], (point, table)
                assert await world.sql("SELECT 1 FROM progress.learner") == []  # even the learner's row is rolled back
                assert await asyncio.to_thread(lambda: not _locked(world)), "a killed consumer kept the gate row locked"
                assert (await deliver(world, intro("evt-1")))[0].handled is Handled.APPLIED
                assert [r["event_id"] for r in await world.sql("SELECT event_id FROM progress.evidence")] == ["evt-1"], point
            finally:
                world.close()

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_connection_that_dies_inside_the_transaction_commits_nothing(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        with pytest.raises(Exception):
            async with world.store.begin(LEARNER) as tx:
                await tx.save((await tx.load()).apply_evidence(intro("evt-1"))[0])
                tx._connection.terminate()  # the worker is killed after it staged its writes
        assert await world.sql("SELECT 1 FROM progress.evidence") == []
        assert (await deliver(world, intro("evt-1")))[0].handled is Handled.APPLIED

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_revocation_waits_for_the_consumers_share_lock_and_nothing_is_applied_after_it(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database, delay=0.25).setup()  # the consumer's transaction stays open for a quarter of a second
        holding = asyncio.Event()
        world.uow.on_load = holding.set  # set once the consumer has read the gate FOR SHARE

        async def consume():
            return await world.consumer.handle(evidence_row(intro("evt-1", 0)))

        async def revoke() -> float:
            await holding.wait()
            started = time.monotonic()
            await world.change_gate(LEARNER, REVOKED)  # the family gate's `FOR UPDATE`: it waits for the share lock
            return time.monotonic() - started

        result, waited = await asyncio.gather(consume(), revoke())
        assert result.handled is Handled.APPLIED and waited >= 0.15, waited  # the revocation committed after the consumer did
        world.uow.delay = 0
        late = await world.consumer.handle(evidence_row(recall("evt-2", I, 1)))
        assert (late.handled, late.reason) == (Handled.DROPPED, "consent_revoked")
        assert [r["event_id"] for r in await world.sql("SELECT event_id FROM progress.evidence")] == ["evt-1"]
        assert all(t.consent_status == GRANTED and t.consent_granted for t in world.uow.stamps.values())

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_nothing_about_a_child_is_written_once_consent_has_ended(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        await world.change_gate(LEARNER, REVOKED)
        (result,) = await deliver(world, intro("evt-1"))
        assert (result.handled, result.reason) == (Handled.DROPPED, "consent_revoked")
        assert await world.sql("SELECT 1 FROM progress.learner") == [] and await world.sql("SELECT 1 FROM progress.evidence") == []
        rows = await world.sql("SELECT * FROM progress.processed_events")
        assert [(r["event_id"], r["handled"], r["reason"], r["learner_id"]) for r in rows] == [("evt-1", "dropped", "consent_revoked", None)]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_redelivery_after_a_purge_brings_nothing_back(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup(LEARNER, OTHER)
        await deliver(world, intro("evt-1", 0), recall("evt-2", I, 1), lesson("life-1"))
        await deliver(world, intro("evt-9", 0), learner=OTHER)
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.NOT_DELETED  # the gate still says Granted
        await world.change_gate(LEARNER, DELETED)
        assert await world.consumer.handle_deletion(LEARNER) is DeletionResult.PURGED
        for table in ("evidence", "lessons", "word_state", "reports", "learner"):
            assert [r["learner_id"] for r in await world.sql(f"SELECT learner_id FROM progress.{table}")] in ([], [OTHER]), table
        results = await deliver(world, intro("evt-1", 0), recall("evt-2", I, 1), lesson("life-1"))  # the relay redelivers
        assert [r.reason for r in results] == ["consent_deleted"] * 3
        rows = await world.sql("SELECT event_id, learner_id FROM progress.processed_events ORDER BY event_id")
        assert [(r["event_id"], r["learner_id"]) for r in rows] == [("evt-1", None), ("evt-2", None), ("evt-9", OTHER), ("life-1", None)]
        assert [r["learner_id"] for r in await world.sql("SELECT learner_id FROM progress.evidence")] == [OTHER]

    run(scenario())


# --- LRN-I4 ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I4", "integration")
def test_reports_rendered_while_evidence_is_applied_are_each_one_snapshot_and_the_audit_finds_no_difference(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        service = ReportService(world.uow, FakeLabels({}))
        records = [intro("evt-00", 0)] + [recall(f"evt-{n:02d}", I if n % 3 else Outcome.UNVERIFIED, n * 7, session=f"sess-{n % 3 + 1}")
                                          for n in range(1, 9)] + [lesson(f"life-{n}", hours=n * 5, seconds=100 * n) for n in range(3)]

        async def apply_all() -> None:
            for record in records:
                await deliver(world, record)

        async def render_often() -> None:
            for _ in range(len(records)):
                await service.render(LEARNER, None)
                await asyncio.sleep(0.01)

        await asyncio.gather(apply_all(), render_often())
        state = await world.progress()
        assert len(state.reports) >= 2 and oracles.j4(state)
        assert (await audit_reports(world.store)).mismatched == () and (await audit_reports(world.store)).checked == len(state.reports)
        stored = await world.sql("SELECT cut_off, report::text AS report FROM progress.reports ORDER BY cut_off")
        assert [report_from_json(r["report"]) for r in stored] == list(state.reports)

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_read_only_transaction_is_one_snapshot_whatever_commits_meanwhile(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        await deliver(world, intro("evt-1", 0))
        async with world.store.begin(LEARNER, read_only=True) as reader:
            first = await reader.load()
            await deliver(world, recall("evt-2", I, 1))  # commits while the reader's transaction is open
            assert await reader._read() == first and first.version == 1  # repeatable read: the same snapshot again
        assert (await world.progress()).version == 2

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_report_of_a_period_survives_the_round_trip_through_the_table(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        await deliver(world, intro("evt-1", 0), lesson("life-1", seconds=600))
        service = ReportService(world.uow, FakeLabels({}))
        week = ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))
        view = await service.render(LEARNER, week)
        await service.render(LEARNER, None)
        stored = (await world.progress()).reports
        assert len(stored) == 2 and stored[0].period is None and stored[1].period.start == week.start
        assert (await service.render(LEARNER, week)) == view and len((await world.progress()).reports) == 2

    run(scenario())


@given(periods(), evidence_lists(max_size=6), lesson_lists(max_size=3))
def test_a_report_is_the_same_after_json(period, records, lessons) -> None:
    from tests.property.progress.strategies import progress_of

    _, report = progress_of(*records, *lessons).render_report(period)
    assert report_from_json(report_to_json(report)) == report


# --- PLT-P2: row-level security through the adapter -------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "integration")
def test_through_the_adapter_a_transaction_sees_only_the_learner_it_names(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database, app_role=True).setup(LEARNER, OTHER)
        await deliver(world, intro("evt-1", 0), lesson("life-1"))
        await deliver(world, intro("evt-9", 0, item="item-dog"), learner=OTHER)
        async with world.store.begin(LEARNER, read_only=True) as tx:
            assert {r["learner_id"] for r in await tx._connection.fetch("SELECT learner_id FROM progress.evidence")} == {LEARNER}
            assert {r["learner_id"] for r in await tx._connection.fetch("SELECT learner_id FROM progress.word_state")} == {LEARNER}
            assert (await tx.load()).version == 2
        async with world.store.begin(OTHER, read_only=True) as tx:
            assert [r["event_id"] for r in await tx._connection.fetch("SELECT event_id FROM progress.evidence")] == ["evt-9"]
        # the application role cannot write for a learner other than the one the transaction names
        with pytest.raises(asyncpg.PostgresError):
            async with world.store.begin(LEARNER) as tx:
                await tx._connection.execute("INSERT INTO progress.learner (learner_id) VALUES ($1)", OTHER)

    run(scenario())


# --- T036: the gate is the family storage's, the application role is only the progress schema's, the audits bypass row security ---


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_application_role_needs_no_privilege_on_the_family_schema_because_the_family_storage_reads_the_gate(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database, app_role=True).setup()
        (applied,) = await deliver(world, intro("evt-1", 0))
        assert applied.handled is Handled.APPLIED
        connection = await world.connect()
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):  # FOR SHARE would need UPDATE on the gate: this role has nothing there
                await connection.fetch("SELECT consent FROM family.child_gate WHERE child_id = $1 FOR SHARE", LEARNER)
        finally:
            await connection.close()
        await world.change_gate(LEARNER, REVOKED)
        (late,) = await deliver(world, recall("evt-2", I, 1))
        assert (late.handled, late.reason) == (Handled.DROPPED, "consent_revoked")

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_nightly_audits_read_every_learner_through_a_role_that_bypasses_row_level_security(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database, app_role=True, audit_role=True).setup(LEARNER, OTHER)
        await deliver(world, intro("evt-1", 0), lesson("life-1"))
        await deliver(world, intro("evt-9", 0, item="item-dog"), learner=OTHER)
        service = ReportService(world.uow, FakeLabels({}))
        await service.render(LEARNER, None)
        await service.render(OTHER, None)
        assert await world.store.learner_ids() == [LEARNER, OTHER]  # the audit role is not bound to one learner
        assert sorted(r.event_id for r in await world.store.processed_records()) == ["evt-1", "evt-9", "life-1"]
        audit = await audit_reports(world.store)
        assert audit.ok and audit.checked == 2
        application_only = PgProgressStore(world.connect, world.gate)  # no audit connection: row-level security binds it
        assert await application_only.learner_ids() == [] and await application_only.processed_records() == []

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_write_after_the_hold_of_the_gate_lapsed_is_refused_by_the_repository_and_leaves_nothing(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database, max_hold_s=0.3).setup()
        with pytest.raises(GateRefused) as refused:
            async with world.store.begin(LEARNER) as tx:
                await asyncio.sleep(0.8)  # the transaction outlives the longest hold: the share lock is gone
                progress, _ = (await tx.load()).apply_evidence(intro("evt-1"))
                await tx.save(progress)
        assert refused.value.refusal.code == "token-expired"
        assert await world.sql("SELECT 1 FROM progress.evidence") == [] and await world.sql("SELECT 1 FROM progress.learner") == []

    run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_repository_refuses_a_write_under_a_gate_that_says_consent_has_ended_and_writes_nothing(pg_database) -> None:
    async def scenario() -> None:
        world = await PgWorld(pg_database).setup()
        await world.change_gate(LEARNER, REVOKED)
        async with world.store.begin(LEARNER) as tx:
            progress, _ = (await tx.load()).apply_evidence(intro("evt-1"))
            with pytest.raises(GateRefused) as refused:
                await tx.save(progress)
        assert refused.value.refusal.code == "consent-not-granted"
        for table in ("learner", "evidence", "word_state"):
            assert await world.sql(f"SELECT 1 FROM progress.{table}") == [], table

    run(scenario())
