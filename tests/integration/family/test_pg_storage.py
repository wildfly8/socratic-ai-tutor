"""The PostgreSQL storage of the family context against a throwaway PostgreSQL 16 (`tests/pg.py`; skipped where it is not
installed; not run in mutation runs, which use the in-memory implementation).

What the in-memory reference promises, the server keeps: the same gate for the same commands (a differential property test),
the row locks `FOR SHARE` and `FOR UPDATE` and the lock-mode rule, the repositories' round trips, and the co-transactions of
FAM-D3, where the gate and the tutoring service's `SessionStarted` (a table of a stand-in here) commit or vanish together.
"""

from __future__ import annotations

import asyncio
import os
import threading
from datetime import UTC, datetime

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.family.adapters.locks import LockModeError, LockTimeout
from socratic_ai_tutor.family.application.ports import ConsentRecord, PurgeJob, ReconsentRequest
from socratic_ai_tutor.family.contracts import Entitlement, GateGrant, GateRefusal
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, Jurisdiction, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import Consent, GrantConsent, LearnerGate, RevokeConsent
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from tests.fixtures.family.pg import pg_storage
from tests.fixtures.family.world import LEARNER, World
from tests.property.family.strategies import apply, commands_for

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="mutation runs use the in-memory implementation")


@pytest.fixture()
def storage(pg_database):
    pg = pg_storage(pg_database)  # the application's login: no superuser, forced row-level security
    yield pg
    pg.close()


@pytest.fixture()
def world(storage) -> World:
    return World(storage=storage)


def decide(world: World, command):
    """The command as the model has it, party included, applied in the learner's scope (no party is filled in for it)."""
    with world.begin() as tx:
        return world.gates.apply(tx, LEARNER, command)


# --- the same gate for the same commands ----------------------------------------------------------------------------------


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture], database=None)
@given(st.data())
def test_the_postgresql_gate_equals_the_in_memory_gate_after_any_run_of_commands(storage, data) -> None:
    storage.reset()
    band = data.draw(st.sampled_from(list(AgeBand)))  # a minor's gate and an adult's: the table's checks name both
    memory, pg = World(), World(storage=storage)
    memory.new_learner(LEARNER, band)
    pg.new_learner(LEARNER, band)
    gate = LearnerGate.new(LEARNER, band)
    for _ in range(data.draw(st.integers(1, 10))):
        command = data.draw(commands_for(gate))
        expected, _, _ = apply(gate, command)
        in_memory, on_server = decide(memory, command), decide(pg, command)
        assert (in_memory == on_server) or (in_memory.__class__ is on_server.__class__)  # a rejection or the new gate
        gate = expected
        assert memory.gate() == pg.gate() == expected, "the server's gate differs from the model's"
    assert [(r.topic, r.payload) for r in memory.outbox.pending()] == [(r.topic, r.payload) for r in pg.outbox.pending()]


def test_a_gate_with_a_lease_a_ledger_and_a_log_is_stored_and_read_back_whole(world: World) -> None:
    world.granted_learner()
    with world.begin() as tx:
        grant = world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720)
        world.gates.set_safety_block(tx, LEARNER, "event-synthetic-1")
    assert isinstance(grant, GateGrant)
    gate = world.gate()
    assert gate.lease is not None and gate.lease.reserved_s == 720 and gate.lease.consent_epoch == 1
    assert gate.blocks == frozenset({"event-synthetic-1"}) and len(gate.ledger) == 1
    assert [type(e).__name__ for e in gate.log] == ["ConsentGranted", "LeaseAcquired", "SafetyBlockSet"]
    assert world.gate_rows.__class__.__name__ == "PgGateRows"


# --- the row locks ------------------------------------------------------------------------------------------------------------


def test_a_share_lock_blocks_an_update_lock_and_shares_are_compatible_on_the_server(world: World) -> None:
    world.granted_learner()
    reader, other_reader, writer = world.begin(0), world.begin(0), world.begin(0)
    assert world.gate_rows.read_shared(reader, LEARNER) is not None
    assert world.gate_rows.read_shared(other_reader, LEARNER) is not None
    with pytest.raises(LockTimeout):
        world.gate_rows.read_exclusive(writer, LEARNER)
    writer.rollback()
    other_reader.rollback()
    reader.commit()
    again = world.begin(0)
    assert world.gate_rows.read_exclusive(again, LEARNER) is not None
    still = world.begin(0)
    with pytest.raises(LockTimeout):
        world.gate_rows.read_shared(still, LEARNER)
    still.rollback()
    again.rollback()


def test_a_gate_row_is_written_only_by_the_transaction_that_holds_it_for_update(world: World) -> None:
    world.granted_learner()
    with world.begin(0) as tx:
        world.gate_rows.read_shared(tx, LEARNER)
        with pytest.raises(LockModeError, match="^a gate row is written under FOR UPDATE$"):
            world.gate_rows.write(tx, LearnerGate(LEARNER, AgeBand.MINOR, Consent.REVOKED, epoch=2))
    with world.begin(0) as tx:
        world.gate_rows.read_exclusive(tx, LEARNER)
        world.gate_rows.write(tx, LearnerGate(LEARNER, AgeBand.MINOR, Consent.REVOKED, frozenset(), None, frozenset(), 2,
                                            log=world.gate().log))
    assert world.gate().consent is Consent.REVOKED


def test_a_gate_is_created_once_and_an_unknown_learner_reads_as_none(world: World) -> None:
    with world.begin(0) as tx:
        assert world.gate_rows.create(tx, LearnerGate.new(LEARNER, AgeBand.MINOR)) is True
        assert world.gate_rows.create(tx, LearnerGate(LEARNER, AgeBand.MINOR, Consent.REVOKED)) is False
    with world.begin(0) as tx:
        assert world.gate_rows.create(tx, LearnerGate.new(LEARNER, AgeBand.MINOR)) is False
        assert world.gate_rows.read_shared(tx, "learner-synthetic-9") is None
        assert world.gate_rows.read_exclusive(tx, "learner-synthetic-9") is None
        assert world.gate_rows.peek(tx, "learner-synthetic-9") is None
        assert world.gate_rows.learner_ids(tx) == (LEARNER,)


def test_a_rolled_back_transaction_leaves_no_row_no_event_and_no_outbox_row(world: World) -> None:
    world.new_learner()
    with pytest.raises(RuntimeError, match="^boom$"), world.begin(0) as tx:
        world.gates.apply(tx, LEARNER, GrantConsent(frozenset({"core"}), "vpc-synthetic-1", frozenset(), frozenset(), world.holder()))
        raise RuntimeError("boom")
    assert world.gate() == LearnerGate.new(LEARNER, AgeBand.MINOR) and world.outbox.pending() == ()


def test_commit_callbacks_run_in_commit_order_and_not_after_a_rollback(world: World) -> None:
    seen: list[tuple[str, int]] = []
    one, two, rolled = world.begin(), world.begin(), world.begin()
    for name, tx in (("one", one), ("two", two), ("rolled", rolled)):
        tx.after_commit(lambda seq, name=name: seen.append((name, seq)))
    two.commit()
    rolled.rollback()
    one.commit()
    assert [name for name, _ in seen] == ["two", "one"] and seen[0][1] < seen[1][1]
    with pytest.raises(RuntimeError, match="^the transaction has ended$"):
        one.fetch("SELECT 1")


# --- the repositories ----------------------------------------------------------------------------------------------------------


def test_households_keep_their_guardians_and_learners_in_order_and_find_them_by_either(world: World) -> None:
    scope, learners = world.family(learners=2)
    world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")
    with world.db.begin(scope=scope) as tx:  # the household is read in the scope of one of its guardians
        household = world.households.of_guardian(tx, scope.guardian_id)
        assert [g.channel for g in household.guardians] == ["sms", "email"]
        assert [c.learner_id for c in household.learners] == learners
        assert household.learners[0].nickname == Nickname("learner0")
        assert (household.learners[0].band, household.learners[0].jurisdiction, household.learners[0].time_zone) == (
            AgeBand.MINOR, Jurisdiction("US"), TimeZone("UTC"))
        assert world.households.of_learner(tx, learners[1]) == household
        assert world.households.of_learner(tx, "learner-synthetic-9") is None
        assert world.households.of_guardian(tx, "guardian-synthetic-9") is None
        assert world.households.get(tx, "household-synthetic-9") is None


def test_an_adults_account_is_stored_and_read_back_in_the_learners_own_scope_and_goes_with_its_profile(world: World) -> None:
    me = world.adult(time_zone="Asia/Tokyo")
    with world.db.begin(scope=me) as tx:  # the adult's household is the adult's own row: no guardian is in it
        household = world.households.of_learner(tx, me.learner_id)
        assert household is not None and household.guardians == () and household.is_adult_account
        assert household.household_id == me.learner_id and world.households.get(tx, me.learner_id) == household
        profile = world.households.profile_of(tx, me.learner_id)
        assert profile is not None and (profile.band, profile.time_zone) == (AgeBand.ADULT, TimeZone("Asia/Tokyo"))
        assert profile.contact == Contact("email", GuardianContact("adult@synthetic.example"))
        assert world.households.has_learner(tx, me.learner_id) is True and world.households.of_guardian(tx, "guardian-synthetic-9") is None
    with world.db.begin(scope=me) as tx:
        assert world.households.remove_learner(tx, me.learner_id) is True
        assert world.households.remove_learner(tx, me.learner_id) is False
    with world.db.begin(scope=me) as tx:  # the account went with the profile: no household of the adult's is left
        assert world.households.of_learner(tx, me.learner_id) is None and world.households.get(tx, me.learner_id) is None


def test_putting_a_household_with_fewer_guardians_and_learners_removes_them_and_only_them(world: World) -> None:
    from dataclasses import replace

    other, (kept,) = world.family()
    one, (first, second) = world.family(learners=2)
    world.household.add_guardian(one, GuardianContact("dad@synthetic.example"), "email")
    with world.db.begin(scope=one) as tx:
        household = world.households.of_guardian(tx, one.guardian_id)
        smaller = replace(household, guardians=household.guardians[:1], learners=household.learners[:1])
        world.households.put(tx, smaller)
    with world.db.begin(scope=one) as tx:
        assert world.households.of_guardian(tx, one.guardian_id) == smaller
        assert [c.learner_id for c in smaller.learners] == [first] and world.households.has_learner(tx, second) is False
    with world.db.begin(scope=other) as tx:  # another household is not touched
        assert [c.learner_id for c in world.households.of_guardian(tx, other.guardian_id).learners] == [kept]


def test_consent_records_outbox_jobs_entitlements_and_requests_round_trip(world: World) -> None:
    now = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)
    world.new_learner()
    record = ConsentRecord(LEARNER, 1, "granted", "guardian", "guardian-synthetic-1", now, frozenset({"core", "audio"}),
                           frozenset({"h1"}), "vpc-synthetic-1", "ai-notice-v1", True)
    own = ConsentRecord(LEARNER, 2, "updated", "self", LEARNER, now.replace(hour=5), frozenset({"core"}), frozenset({"h1"}),
                        "vpc-self-synthetic-1", "ai-notice-v1", False)  # an adult's own: the party is the learner themselves
    job = PurgeJob(LEARNER, now, now.replace(day=25), (("tutoring", now), ("progress", now.replace(hour=4))), None)
    entitlement = Entitlement(LEARNER, "pilot", now)
    request = ReconsentRequest(LEARNER, frozenset({"h2", "h3"}), now)
    with world.begin() as tx:
        world.consents.append(tx, record)
        world.consents.append(tx, own)
        world.purges.put(tx, job)
        world.entitlement_rows.put(tx, entitlement)
        world.reconsent_rows.put(tx, request)
    assert world.records(LEARNER) == (record, own) and world.records("learner-synthetic-9") == ()
    assert world.purge_job(LEARNER) == job and world.purge_jobs() == (job,) and world.purge_job("learner-synthetic-9") is None
    assert world.entitlement(LEARNER) == entitlement and world.entitlement("learner-synthetic-9") is None
    assert world.reconsent_request(LEARNER) == request
    done = PurgeJob(LEARNER, now, job.due_at, job.done, now.replace(day=20))
    paid = Entitlement(LEARNER, "paid", now.replace(day=19))
    with world.begin() as tx:
        world.purges.put(tx, done)
        world.entitlement_rows.put(tx, paid)
        world.reconsent_rows.delete(tx, LEARNER)
    assert world.purge_job(LEARNER) == done and world.entitlement(LEARNER) == paid and world.reconsent_request(LEARNER) is None


def test_outbox_rows_are_delivered_in_order_and_leave_the_pending_list_when_done(world: World) -> None:
    world.granted_learner()
    world.command(LEARNER, RevokeConsent())
    pending = world.outbox.pending()
    assert [type(r.payload).__name__ for r in pending] == ["ConsentChanged", "ConsentChanged"]
    assert [r.payload.kind for r in pending] == ["granted", "revoked"]
    world.outbox.done(pending[0].row_id)
    assert [r.row_id for r in world.outbox.pending()] == [pending[1].row_id]


# --- the co-transactions of FAM-D3 ---------------------------------------------------------------------------------------------


@pytest.fixture()
def tutoring(storage, pg_database):
    """A stand-in for `001`'s event store: a table the same transaction writes `SessionStarted` into. The owner makes it; the
    application's role may read and insert, as it does in the real schemas."""

    async def create() -> None:
        owner = await pg_database.connect()
        try:
            await owner.execute("CREATE SCHEMA IF NOT EXISTS tutoring_fake; CREATE TABLE tutoring_fake.events "
                                "(session_id text PRIMARY KEY, learner_id text NOT NULL, kind text NOT NULL); "
                                "GRANT USAGE ON SCHEMA tutoring_fake TO socratic_ai_tutor_app; "
                                "GRANT SELECT, INSERT ON tutoring_fake.events TO socratic_ai_tutor_app")
        finally:
            await owner.close()

    asyncio.run(create())

    class Events:
        def append(self, tx, session_id: str, kind: str) -> None:
            tx.execute("INSERT INTO tutoring_fake.events (session_id, learner_id, kind) VALUES ($1, $2, $3)", session_id, LEARNER, kind)

        def kinds(self) -> list[tuple[str, str]]:
            with storage.db.begin() as tx:
                return [(r["session_id"], r["kind"]) for r in tx.fetch(
                    "SELECT session_id, kind FROM tutoring_fake.events ORDER BY session_id")]

    return Events()


def test_a_start_commits_the_lease_and_session_started_together(world: World, tutoring) -> None:
    world.granted_learner()
    with world.begin() as tx:
        grant = world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720)
        tutoring.append(tx, "session-synthetic-1", "SessionStarted")
    assert isinstance(grant, GateGrant)
    assert world.gate().lease.session_id == "session-synthetic-1" and tutoring.kinds() == [("session-synthetic-1", "SessionStarted")]


def test_a_start_whose_session_started_cannot_be_written_leaves_no_lease(world: World, tutoring) -> None:
    world.granted_learner()
    with world.begin() as tx:
        tutoring.append(tx, "session-synthetic-1", "SessionStarted")  # an earlier lesson's event, committed with its own start
    with pytest.raises(Exception, match="unique|duplicate"), world.begin() as tx:
        assert isinstance(world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720), GateGrant)
        tutoring.append(tx, "session-synthetic-1", "SessionStarted")  # the same id again: the event store refuses
    assert world.gate().lease is None and world.gate().ledger == ()
    assert tutoring.kinds() == [("session-synthetic-1", "SessionStarted")]


def test_a_crash_between_the_gate_and_the_event_store_leaves_neither(world: World, tutoring) -> None:
    world.granted_learner()
    with pytest.raises(RuntimeError, match="^the process died$"), world.begin() as tx:
        world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720)
        raise RuntimeError("the process died")
    assert world.gate().lease is None and tutoring.kinds() == []
    with world.begin() as tx:  # the retry after the crash starts the lesson once
        assert isinstance(world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720), GateGrant)
        tutoring.append(tx, "session-synthetic-1", "SessionStarted")
    assert tutoring.kinds() == [("session-synthetic-1", "SessionStarted")]


def test_the_unsafe_response_and_its_block_commit_together_and_the_next_start_is_refused(world: World, tutoring) -> None:
    world.granted_learner()
    with world.begin() as tx:
        world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-1", 720)
        tutoring.append(tx, "session-synthetic-1", "SessionStarted")
    with world.begin() as tx:
        assert world.gates.set_safety_block(tx, LEARNER, "event-synthetic-1") is None
        tutoring.append(tx, "session-synthetic-1-unsafe", "ResponseRecorded(Unsafe)")
    with world.begin() as tx:
        assert world.gates.release(tx, LEARNER, "session-synthetic-1", 30) is None
        tutoring.append(tx, "session-synthetic-1-closed", "SessionClosed")
    with world.begin() as tx:
        assert world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-2", 720) == GateRefusal("safety-block")
    assert world.gate().blocks == frozenset({"event-synthetic-1"}) and world.gate().lease is None
    assert len(tutoring.kinds()) == 3


def test_two_devices_starting_at_once_on_the_server_give_one_lease_and_one_session_started(world: World, tutoring) -> None:
    world.granted_learner()
    barrier = threading.Barrier(2)
    outcomes: dict[str, object] = {}

    def start(session: str) -> None:
        with world.begin(30) as tx:
            barrier.wait(30)
            outcome = world.gates.acquire_for_start(tx, LEARNER, session, 720)
            if isinstance(outcome, GateGrant):
                tutoring.append(tx, session, "SessionStarted")
            outcomes[session] = outcome

    threads = [threading.Thread(target=start, args=(s,), daemon=True) for s in ("session-synthetic-1", "session-synthetic-2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    grants = [s for s, o in outcomes.items() if isinstance(o, GateGrant)]
    assert len(grants) == 1 and [o for o in outcomes.values() if isinstance(o, GateRefusal)] == [GateRefusal("lease-held")]
    assert world.gate().lease.session_id == grants[0] and tutoring.kinds() == [(grants[0], "SessionStarted")]
