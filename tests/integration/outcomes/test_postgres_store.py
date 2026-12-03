"""The outcomes services against a real PostgreSQL 16: the adapter `PgOutcomesStore` under the real services, with the child gate and the neighbours
faked (specs/008-outcomes plan.md; invariants OUT-I1, OUT-I3, OUT-I4, OUT-I5, OUT-P1). This is what the proofs assume of the infrastructure
(constitution III.4): append-only logs, unique numbers, row locks, content-addressed snapshots, row-level security, rollback of a killed transaction.
Skipped where PostgreSQL 16 is not installed (`tests/pg.py`); the mutation runs use the in-memory store."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest

from socratic_ai_tutor.outcomes.adapters.pg_outcomes import PgOutcomesStore
from socratic_ai_tutor.outcomes.adapters.pinned_analysis import PinnedAnalysis
from socratic_ai_tutor.outcomes.application.held_out import HeldOutService
from socratic_ai_tutor.outcomes.application.ports import decision_stream, register_stream
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import IncidentRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import Lesson
from tests.integration.outcomes.harness import PRE_DAY, World, child, delayed_ready, ready, run, sit
from tests.integration.outcomes.pilot import ids, simulated_pilot
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, owner

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "outcomes" / "adapters" / "migrations" / "0001_outcomes.sql"
ARMS = "ABBABAAB"


async def migrated_store(pg_database, *, role: str | None = None) -> PgOutcomesStore:
    """A store over a freshly migrated database; as the superuser (which bypasses row-level security) unless a role is asked for."""
    owner_connection = await pg_database.connect()
    try:
        await owner_connection.execute(MIGRATION.read_text(encoding="utf-8"))
        if role:
            await owner_connection.execute(f"CREATE ROLE {role} LOGIN; GRANT USAGE ON SCHEMA outcomes TO {role}; "
                                           f"GRANT ALL ON ALL TABLES IN SCHEMA outcomes TO {role}")
    finally:
        await owner_connection.close()
    return PgOutcomesStore(connection_factory(pg_database, role))


def connection_factory(pg_database, role: str | None) -> Callable[[], Awaitable[asyncpg.Connection]]:
    async def connect() -> asyncpg.Connection:
        if role:
            return await asyncpg.connect(host=pg_database.socket_dir, user=role, database=pg_database.name)
        return await pg_database.connect()

    return connect


async def query(pg_database, sql: str, *args):
    connection = await pg_database.connect()
    try:
        return await connection.fetch(sql, *args)
    finally:
        await connection.close()


@pytest.mark.invariant("OUT-I1", "integration")
def test_the_locked_hash_and_the_whole_content_survive_a_round_trip_through_postgres_and_the_log_cannot_be_rewritten(pg_database) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        locked = await world.lock()
        again = await world.protocol.current()  # read back from PostgreSQL: the log decoded and folded
        assert again == locked and again.content == world.content and again.locked_hash == oracles.oracle_hash(world.content)
        stored = await query(pg_database, "SELECT payload->>'content_hash' AS h FROM outcomes.event_log WHERE type = 'protocol.ProtocolLocked'")
        assert [r["h"] for r in stored] == [again.locked_hash]
        connection = await pg_database.connect()
        try:
            with pytest.raises(asyncpg.IntegrityConstraintViolationError, match="append-only"):
                await connection.execute("UPDATE outcomes.event_log SET payload = '{}'::jsonb WHERE type = 'protocol.ProtocolLocked'")
        finally:
            await connection.close()
        assert await world.protocol.edit(world.content) == Rejection("protocol_locked", "a locked protocol is never edited")
        assert (await world.protocol.current()) == locked

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_concurrent_enroll_transactions_against_postgres_never_share_a_number(pg_database) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        await world.lock()
        results = await asyncio.gather(*[world.enroll(n) for n in range(1, 9)])  # eight transactions, eight connections
        assert sorted(e.seq for e in results) == list(range(1, 9))
        register = await world.register()
        assert "".join(e.arm for e in register.enrollments) == ARMS and oracles.j3(register, world.content.randomization)
        rows = await query(pg_database, "SELECT seq, arm, status FROM outcomes.enrollment_state ORDER BY seq")  # the read model agrees with the log
        assert [(r["seq"], r["arm"]) for r in rows] == [(e.seq, e.arm) for e in register.enrollments] and {r["status"] for r in rows} == {"Active"}

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_two_transactions_that_both_decide_the_same_number_without_the_lock_cannot_both_commit(pg_database) -> None:
    """Defence in depth: the register lock is what serializes enrollments, and the database refuses a second enrollment of the same number
    even if a bug skipped it."""
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        world = World(store=store)
        await world.lock()
        protocol = await world.protocol.current()
        stream = register_stream("register-2027")

        def enroll(n: int) -> E.Enroll:
            return E.Enroll(child(n), f"participant-{n}", E.ConsentFacts(True, frozenset({"core", "research"}), 1), at(), 60, True, "typical",
                            owner(OwnerAction.ENROLL), at())

        first_cm, second_cm = store.begin(), store.begin()
        first, second = await first_cm.__aenter__(), await second_cm.__aenter__()
        try:
            decided = []
            for tx, n in ((first, 1), (second, 2)):
                register = E.fold(await tx.read(stream))  # both read the register as it is: the next number is 1 for both
                decided.append(E.decide(register, enroll(n), protocol))
            assert decided[0][0].seq == decided[1][0].seq == 1
            await first.append(stream, decided[0])
            blocked = asyncio.create_task(second.append(stream, decided[1]))  # waits for the first to commit or roll back
            await asyncio.sleep(0.2)
            assert not blocked.done()
            await first_cm.__aexit__(None, None, None)  # the first commits
            with pytest.raises(asyncpg.UniqueViolationError):
                await blocked
        finally:
            await second_cm.__aexit__(RuntimeError, RuntimeError("rolled back"), None)
        assert [e.child_id for e in (await world.register()).enrollments] == [child(1)]

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_administration_racing_a_lesson_start_for_the_same_learner_against_postgres(pg_database) -> None:
    """The administration holds the child's row lock FOR UPDATE from before it reads the index to its commit; a lesson's start reads the held-out
    set under FOR SHARE, so it waits, and no lesson starts between the administration's read and its commit."""
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        session = await delayed_ready(world)
        order: list[str] = []
        original = world.tutoring.sessions

        async def slow_sessions(tx, child_id, since):
            found = await original(tx, child_id, since)
            order.append("administration read the index")
            await asyncio.sleep(0.3)
            return found

        world.tutoring.sessions = slow_sessions

        async def lesson_start() -> None:
            await asyncio.sleep(0.1)
            order.append("lesson start begins")
            lesson = await world.assembler.start(child(1), [session.items[0].word.item_id, "w-12"])
            order.append("lesson start read the held-out set")
            assert session.items[0].word.item_id not in lesson.planned

        async def administration() -> None:
            outcome = await world.assessment.prompt(child(1), session.session_id)
            order.append("administration committed")
            assert isinstance(outcome, A.Prompted)

        await asyncio.gather(administration(), lesson_start())
        assert order == ["administration read the index", "lesson start begins", "administration committed", "lesson start read the held-out set"]

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_delayed_test_on_postgres_postpones_for_a_lesson_the_ledger_has_not_heard_of_and_completes_the_enrollment(pg_database) -> None:
    async def scenario() -> None:
        world = World(store=await migrated_store(pg_database))
        session = await delayed_ready(world)
        word, now = session.items[0].word.item_id, world.clock.now()
        from datetime import timedelta

        from socratic_ai_tutor.outcomes.domain.exposure import SessionFact

        world.tutoring.lessons["lesson-x"] = Lesson(child(1), SessionFact("lesson-x", frozenset({word}), frozenset(), now - timedelta(days=9),
                                                                         now - timedelta(days=6)), (word,))
        assert (await world.assessment.prompt(child(1), session.session_id)).code == "delayed_item_too_soon"
        del world.tutoring.lessons["lesson-x"]
        for _ in session.items:
            world.clock.advance(10)
            assert isinstance(await world.assessment.prompt(child(1), session.session_id), A.Prompted)
            await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        ended = await world.assessment.end(child(1), session.session_id)
        assert ended.status is A.Status.ENDED and oracles.j2(ended)
        rows = await query(pg_database, "SELECT status, window_opened_at IS NOT NULL AS opened FROM outcomes.enrollment_state WHERE child_id = $1", child(1))
        assert [(r["status"], r["opened"]) for r in rows] == [("Completed", True)]  # the session ended and the enrollment completed together

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_exposure_ledger_is_kept_per_child_with_set_semantics_in_postgres(pg_database) -> None:
    async def scenario() -> None:
        from socratic_ai_tutor.outcomes.application.exposure import Handled, LifecycleDelivery

        world = World(store=await migrated_store(pg_database))
        await ready(world)
        row = LifecycleDelivery("tutoring.lifecycle", "evt-1", child(1), "lesson-7", "SessionStarted@v1", at(days=3), {
            "plan": {"objectives": [{"item_ref": {"item_id": "w-00", "version": 1}, "kind": "new"}], "steps": []}, "held_out_refs": [{"item_id": "w-03", "version": 1}]})
        closing = LifecycleDelivery("tutoring.lifecycle", "evt-2", child(1), "lesson-7", "SessionClosed@v1", at(days=3, hours=1), {"status": "Completed"})
        assert (await world.consumer.handle(closing)).handled is Handled.APPLIED  # the close first
        assert (await world.consumer.handle(row)).handled is Handled.APPLIED
        assert (await world.consumer.handle(row)).handled is Handled.DUPLICATE
        async with world.store.begin() as tx:
            ledger = await tx.ledger(child(1))
        assert [(s.session_id, set(s.words), set(s.concealed), s.closed_at) for s in ledger.sessions] == [("lesson-7", {"w-00"}, {"w-03"}, at(days=3, hours=1))]
        assert await query(pg_database, "SELECT 1 FROM outcomes.ledger_session WHERE child_id = $1", child(2)) == []

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_a_whole_pilot_on_postgres_reaches_a_decision_that_recomputes_and_nothing_stored_changes(pg_database) -> None:
    async def scenario() -> None:
        from tests.integration.outcomes.pilot import run_pilot

        world = World(store=await migrated_store(pg_database), analysis=PinnedAnalysis())
        await run_pilot(world)
        snapshot = await world.decisions.freeze()
        assert isinstance(snapshot, Snapshot) and snapshot.verify()
        issued = await world.decisions.issue(snapshot.hash, owner(OwnerAction.ISSUE_DECISION, "owner-msg-9"))
        assert isinstance(issued, D.Decision) and issued.outcome.result is D.Result.GO and issued.snapshot_hash == snapshot.hash
        assert await world.decisions.verify() is True
        # the snapshot as PostgreSQL stores it is the one that was frozen, named by the hash of its own content
        async with world.store.begin() as tx:
            stored = await tx.snapshot(snapshot.hash)
        assert stored == snapshot and stored.verify()
        content = (await query(pg_database, "SELECT content FROM outcomes.snapshot WHERE snapshot_hash = $1", snapshot.hash))[0]["content"]
        assert hashlib.sha256(content.encode("utf-8")).hexdigest() == snapshot.hash
        # later data is another snapshot; the first and the decision stand, and the database refuses to change either
        world.facts.incident_rows[child(1)] = [IncidentRow(True)]
        later = await world.decisions.freeze()
        assert later.hash != snapshot.hash and await world.decisions.verify() is True
        assert len(await query(pg_database, "SELECT 1 FROM outcomes.snapshot")) == 2
        assert await world.decisions.issue(later.hash, owner(OwnerAction.ISSUE_DECISION, "owner-msg-9")) == Rejection(
            "decision_exists", "a decision is never changed")
        connection = await pg_database.connect()
        try:
            with pytest.raises(asyncpg.IntegrityConstraintViolationError):
                await connection.execute("UPDATE outcomes.snapshot SET content = '{}'")
            with pytest.raises(asyncpg.IntegrityConstraintViolationError):
                await connection.execute("DELETE FROM outcomes.event_log WHERE stream LIKE 'decisions:%'")
        finally:
            await connection.close()
        protocol = await world.protocol.current()
        assert len(D.fold(await _log(world, decision_stream(protocol.locked_hash))).decisions) == 1

    run(scenario())


async def _log(world: World, stream: str):
    async with world.store.begin() as tx:
        return await tx.read(stream)


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_simulated_pilot_schedule_for_four_learners_against_postgres_never_lets_a_forbidden_word_in(pg_database) -> None:
    async def scenario() -> None:
        await simulated_pilot(World(store=await migrated_store(pg_database)))

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_lesson_starting_as_the_window_opens_is_ended_by_the_job_or_concealed_against_postgres(pg_database) -> None:
    async def scenario() -> None:
        for lesson_first in (True, False):
            store = await migrated_store(pg_database) if lesson_first else await migrated_store_again()
            world = World(store=store)
            await world.lock()
            await world.enroll_cohort(1)
            from tests.integration.outcomes.pilot import A_IDS, ALL, B_IDS, C_IDS, WINDOW_DAY

            world.go_to(WINDOW_DAY)
            original = world.held_out.held_out_in

            async def slow_read(tx, learner_id, original=original):
                found = await original(tx, learner_id)
                await asyncio.sleep(0.3)  # the lesson's start transaction stays open after its read
                return found

            world.held_out.held_out_in = slow_read
            started: list[Lesson] = []

            async def start(first=lesson_first, world=world, started=started) -> None:
                await asyncio.sleep(0 if first else 0.1)
                started.append(await world.assembler.start(child(1), ALL))

            async def job(first=lesson_first, world=world) -> None:
                await asyncio.sleep(0.1 if first else 0)
                await world.window.run_for(child(1))

            await asyncio.gather(start(), job())
            lesson = started[0]
            assert (await world.register()).of(child(1)).window_opened_at is not None
            assert all(open_lesson.held_out >= A_IDS for open_lesson in world.tutoring.open_lessons(child(1)))
            if lesson_first:
                assert lesson.fact.closed_at is not None  # it started with the taught words allowed; the job found it under the lock and ended it
            else:
                assert set(lesson.planned) == C_IDS and lesson.held_out == A_IDS | B_IDS  # started after the window opened: it conceals all of T and U

    async def migrated_store_again() -> PgOutcomesStore:
        # a second database for the second ordering
        from tests.pg import PgDatabase

        other = "t_" + uuid.uuid4().hex[:12]
        admin = await pg_database.connect()
        try:
            await admin.execute(f'CREATE DATABASE "{other}"')
        finally:
            await admin.close()
        return await migrated_store(PgDatabase(pg_database.socket_dir, other))

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_lesson_start_scoped_to_its_child_reads_the_held_out_set_under_row_level_security_and_sees_no_other_child(pg_database) -> None:
    async def scenario() -> None:
        role = "app_" + uuid.uuid4().hex[:10]
        admin_store = await migrated_store(pg_database, role=role)
        world = World(store=admin_store)
        await world.lock()
        await world.enroll_cohort(2)  # child 1 is taught A and held out of B, child 2 the other way round
        scoped = PgOutcomesStore(connection_factory(pg_database, role)).for_child(child(1))
        service = HeldOutService(scoped)
        assert ids(await service.held_out(child(1))) == {"w-03", "w-04", "w-05"}
        with pytest.raises(asyncpg.InsufficientPrivilegeError):  # scoped to child 1, it is refused for child 2, not answered with an empty set (fails closed)
            await service.held_out(child(2))
        assert await HeldOutService(PgOutcomesStore(connection_factory(pg_database, role)).for_child("child-stranger")).held_out("child-stranger") == frozenset()
        # the scoped transaction sees the protocol (no child data) and its own streams only
        async with scoped.begin() as tx:
            assert P.fold(await tx.read("protocol:pilot-2027")) is not None
            assert list(await tx.read(register_stream("register-2027"))) == []  # the register names children: operations only
            assert await tx.enrollment_of(child(2)) is None and (await tx.enrollment_of(child(1))).arm == "A"
        # and what it writes is its own: another child's stream is refused by the policy
        with pytest.raises(asyncpg.PostgresError):
            async with scoped.begin() as tx:
                await tx.append("assessment:child-2:s-9", [A.Withdrawn("child_stopped", at())], child_id=child(2))

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_deletion_through_the_adapter_purges_the_child_and_keeps_the_pilot_whole(pg_database) -> None:
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        world = World(store=store)
        await ready(world)
        world.go_to(PRE_DAY)
        await sit(world, child(1), AssessmentKind.PRE)
        await sit(world, child(2), AssessmentKind.PRE)
        before = await world.register()
        tombstone = await store.purge_child(child(1))
        assert tombstone.startswith("deleted-") and child(1) not in tombstone
        assert await query(pg_database, "SELECT 1 FROM outcomes.event_log WHERE stream LIKE $1", f"assessment:{child(1)}:%") == []
        assert len(await query(pg_database, "SELECT 1 FROM outcomes.event_log WHERE stream LIKE $1", f"assessment:{child(2)}:%")) > 0
        after = await world.register()
        assert [(e.seq, e.arm, e.participant_key) for e in after.enrollments] == [(e.seq, e.arm, e.participant_key) for e in before.enrollments]
        assert after.of(child(1)) is None and after.of(tombstone) is not None  # the number and the arm are kept, under a tombstone
        assert await world.held_out.held_out(child(1)) == frozenset()
        assert json.dumps([e.child_id for e in after.enrollments]).count("child-synthetic-1") == 0
        snapshot = await world.decisions.freeze()
        assert {r.participant_key for r in snapshot.tables.enrollments} == {e.participant_key for e in before.enrollments}  # the snapshot is unaffected

    run(scenario())
