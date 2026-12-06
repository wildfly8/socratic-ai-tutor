"""The family services and repositories under forced row-level security, on a real PostgreSQL 16 as a login that is no superuser
(skipped where PostgreSQL is not installed; not run in mutation runs, which use the in-memory implementation).

`test_postgres_rls.py` shows what the schema lets a scope do with plain SQL. These tests show it through the code that will run in
production: the gate's co-transactions, the repositories and the household use cases, each in the scope its transaction was given.
A sibling's scope reaches nothing of the other learner (the token it reads says no gate, a lock it asks for is taken on no row), a
household's guardians reach only their household even with a scope that claims another, a write naming another learner is refused
by the database whatever the code passed, a scope ends with its transaction, and a job that works across learners has the role
that reads and no other.
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from asyncpg import exceptions as pg

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.application.ports import ConsentRecord, PurgeJob, ReconsentRequest, UnknownLearner
from socratic_ai_tutor.family.contracts import Entitlement, GateRefusal
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Guardian, Household, Jurisdiction, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate, RevokeConsent
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.pg import APP, pg_storage
from tests.fixtures.family.world import World

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="mutation runs use the in-memory implementation")

NOW = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


@pytest.fixture()
def storage(pg_database):
    pg_db = pg_storage(pg_database)
    yield pg_db
    pg_db.close()


@pytest.fixture()
def world(storage) -> World:
    return World(storage=storage)


def two_siblings(world: World):
    scope, (a, b) = world.family(learners=2)
    for learner in (a, b):
        assert world.consent.grant(scope, learner, world.request()).epoch == 1
    return scope, a, b


# --- siblings: a learner's scope reaches its own gate and no other ---------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_learners_scope_gets_nothing_from_the_gate_of_its_sibling_through_any_of_the_co_transactions(world: World) -> None:
    _, a, b = two_siblings(world)
    with world.begin(learner_id=a) as tx:  # a lesson of `a` asking the gate about `b`
        token = world.gates.token(tx, b)
        assert (token.consent_granted, token.scopes, token.consent_status) == (False, frozenset(), "none")
        assert world.gates.check_for_commit(tx, b, "session-synthetic-1", 1) == GateRefusal("unknown-learner")
        assert world.gates.acquire_for_start(tx, b, "session-synthetic-1", 720) == GateRefusal("unknown-learner")
        assert world.gates.set_safety_block(tx, b, "event-synthetic-1") == GateRefusal("unknown-learner")
        assert world.gates.release(tx, b, "session-synthetic-1", 0) == GateRefusal("unknown-learner")
        with pytest.raises(UnknownLearner):
            world.gates.apply(tx, b, RevokeConsent())
        assert world.gate_rows.read_shared(tx, b) is None and world.gate_rows.peek(tx, b) is None
        assert world.gate_rows.learner_ids(tx) == (a,)
        with world.begin(0, learner_id=b) as other:  # nothing is held on `b`'s row: a writer that will not wait is not refused
            assert world.gate_rows.read_exclusive(other, b) is not None
    assert world.gate(b).consent is Consent.GRANTED and world.gate(b).lease is None and world.gate(b).blocks == frozenset()


def test_the_lock_a_learner_takes_on_its_own_gate_is_real_under_its_scope(world: World) -> None:
    _, a, b = two_siblings(world)
    with world.begin(0, learner_id=a) as reader:
        assert world.gate_rows.read_shared(reader, a) is not None
        with world.begin(0, learner_id=a) as writer, pytest.raises(LockTimeout):
            world.gate_rows.read_exclusive(writer, a)
        with world.begin(0, learner_id=b) as sibling:  # the sibling's row is another row
            assert world.gate_rows.read_exclusive(sibling, b) is not None


def test_a_scope_ends_with_its_transaction_even_on_a_connection_the_pool_hands_out_again(pg_database) -> None:
    storage = pg_storage(pg_database, pool_size=1)  # one connection: every transaction is the next one on it
    try:
        world = World(storage=storage)
        _, a, b = two_siblings(world)
        with world.begin(learner_id=a) as tx:
            assert world.gate_rows.peek(tx, a) is not None
        with world.db.begin() as tx:  # no scope: nothing, though the connection has just served `a`
            assert world.gate_rows.peek(tx, a) is None and world.gate_rows.learner_ids(tx) == ()
        with world.begin(learner_id=b) as tx:
            assert world.gate_rows.peek(tx, a) is None and world.gate_rows.peek(tx, b) is not None
    finally:
        storage.close()


def test_a_scope_is_local_to_its_transaction_and_is_gone_when_the_connection_goes_back_to_the_pool(world: World) -> None:
    """The pool resets a connection when it takes it back, which would hide a scope set for the whole session: the probe looks at the
    connection after the commit and before that reset."""
    _, a, _ = two_siblings(world)
    held: list[str] = []

    class ProbingPool:
        def __init__(self, pool) -> None:
            self._pool = pool

        def __getattr__(self, name: str):
            return getattr(self._pool, name)

        async def release(self, connection, *args, **kwargs):
            held.append(await connection.fetchval("SELECT coalesce(current_setting('app.learner_id', true), '') || "
                                                  "coalesce(current_setting('app.guardian_id', true), '')"))
            return await self._pool.release(connection, *args, **kwargs)

    pool = world.db._pool
    world.db._pool = ProbingPool(pool)
    try:
        with world.begin(learner_id=a) as tx:
            assert world.gate_rows.peek(tx, a) is not None
        with world.db.begin(scope=GuardianScope("guardian-synthetic-1", frozenset())):
            pass
    finally:
        world.db._pool = pool
    assert held == ["", ""]  # neither the learner's scope nor the guardian's outlived its transaction


def test_a_transaction_with_no_scope_sees_no_learners_row_and_its_token_permits_nothing(world: World) -> None:
    _, a, _ = two_siblings(world)
    with world.db.begin() as tx:
        assert world.gate_rows.peek(tx, a) is None and world.gate_rows.read_shared(tx, a) is None
        token = world.gates.token(tx, a)
        assert not token.consent_granted and token.consent_status == "none"
        assert world.consents.of_learner(tx, a) == () and world.entitlement_rows.get(tx, a) is None
        assert world.purges.all(tx) == () and world.reconsent_rows.get(tx, a) is None
        assert world.households.has_learner(tx, a) is False


# --- a write that names another learner is refused by the database, whatever the code passed -----------------------------------------


def test_a_write_naming_another_learner_is_refused_by_the_database_in_every_repository(world: World) -> None:
    _, a, b = two_siblings(world)
    record = ConsentRecord(b, 9, "granted", "guardian", "guardian-synthetic-1", NOW, frozenset({"core"}), frozenset(),
                           "vpc-synthetic-1", None, False)
    writes = [
        lambda tx: world.gate_rows.create(tx, LearnerGate.new("learner-synthetic-9", AgeBand.MINOR)),
        lambda tx: world.consents.append(tx, record),
        lambda tx: world.entitlement_rows.put(tx, Entitlement(b, "pilot", NOW)),
        lambda tx: world.reconsent_rows.put(tx, ReconsentRequest(b, frozenset({"h"}), NOW)),
        lambda tx: world.purges.put(tx, PurgeJob(b, NOW, NOW.replace(day=25))),
    ]
    for write in writes:
        with pytest.raises(pg.InsufficientPrivilegeError), world.begin(learner_id=a) as tx:
            write(tx)
    assert world.records(b) == world.records(b) and len(world.records(b)) == 1  # only the grant of `b`
    assert world.entitlement(b) is None and world.reconsent_request(b) is None and world.purge_job(b) is None
    assert world.gate(b).epoch == 1 and not world.gate_rows.__class__.__name__.startswith("Memory")


def test_a_guardians_consent_decision_is_made_in_the_scope_of_one_learner_and_leaves_the_other_untouched(world: World) -> None:
    scope, a, b = two_siblings(world)
    assert world.consent.revoke(scope, a).kind == "revoked"
    assert world.gate(a).consent is Consent.REVOKED and world.gate(b).consent is Consent.GRANTED
    assert [r.kind for r in world.records(a)] == ["granted", "revoked"] and [r.kind for r in world.records(b)] == ["granted"]
    assert world.consent.delete(scope, b).kind == "deleted"
    assert world.gate(a).consent is Consent.REVOKED and world.gate(b).consent is Consent.DELETED


# --- households: a guardian reaches their own, and a scope that claims another reaches nothing of it --------------------------------


def household_of(world: World, scope: GuardianScope):
    with world.db.begin(scope=scope) as tx:
        household = world.households.of_guardian(tx, scope.guardian_id)
    assert household is not None
    return household


def test_a_guardian_sees_their_household_and_no_other_through_the_repository(world: World) -> None:
    one, (a,) = world.family()
    two, (c,) = world.family()
    second = household_of(world, two)
    with world.db.begin(scope=one) as tx:
        assert [learner.learner_id for learner in world.households.of_guardian(tx, one.guardian_id).learners] == [a]
        assert world.households.of_learner(tx, a) is not None
        assert world.households.of_learner(tx, c) is None and world.households.of_guardian(tx, two.guardian_id) is None
        assert world.households.get(tx, second.household_id) is None
        assert world.households.has_learner(tx, c) is False
    with world.db.begin(scope=two) as tx:
        assert world.households.of_learner(tx, c) == second and world.households.of_learner(tx, a) is None


def test_a_guardian_cannot_change_another_household_even_by_putting_it_back_with_a_change(world: World) -> None:
    one, _ = world.family()
    two, (c,) = world.family()
    second = household_of(world, two)
    larger = second.add_guardian(Guardian("guardian-intruder", "sms", GuardianContact("intruder@synthetic.example")))
    with pytest.raises(pg.InsufficientPrivilegeError), world.db.begin(scope=one) as tx:
        world.households.put(tx, larger)
    with pytest.raises(pg.InsufficientPrivilegeError), world.db.begin(scope=one) as tx:  # nor can a guardian bring a stranger's learner in
        world.households.put(tx, household_of(world, one).add_learner(second.learners[0]))
    assert household_of(world, two) == second and world.household.learner(two, c) == second.learners[0]


def test_a_scope_that_claims_a_stranger_s_learner_still_reaches_none_of_the_learners_profile(world: World) -> None:
    one, _ = world.family()
    two, (c,) = world.family()
    profile = world.household.learner(two, c)
    forged = GuardianScope(one.guardian_id, frozenset({c}))  # a scope that says the learner is theirs
    assert world.household.learner(forged, c).code == "unknown-learner"  # the database shows the household no such learner
    renamed = replace(profile, nickname=Nickname("hijacked"))
    assert world.household.update_learner(forged, renamed).code == "unknown-learner"
    assert world.household.add_guardian(GuardianScope("guardian-unknown", frozenset()), GuardianContact("x@synthetic.example"), "sms").code \
        == "unknown-guardian"
    assert world.household.learner(two, c) == profile


def test_a_guardian_adds_a_second_guardian_and_both_reach_the_household_and_a_stranger_does_not(world: World) -> None:
    one, (a,) = world.family()
    stranger, _ = world.family()
    household = world.household.add_guardian(one, GuardianContact("dad@synthetic.example"), "email")
    second = household.guardians[1]
    second_scope = world.household.guardian_scope(second.guardian_id)
    assert second_scope.learner_ids == frozenset({a}) and household_of(world, second_scope) == household
    added = world.household.add_learner(second_scope, Nickname("newest"), Jurisdiction("US"), TimeZone("America/Chicago"))
    one = world.household.guardian_scope(one.guardian_id)  # a scope is issued for the household as it is now
    assert one.learner_ids == frozenset({a, added.learner_id})
    assert world.household.learner(one, added.learner_id) == added  # the first guardian sees what the second added
    assert household_of(world, stranger).guardians[0].guardian_id == stranger.guardian_id
    assert [g.guardian_id for g in household_of(world, one).guardians] == [g.guardian_id for g in household.guardians]


def test_a_new_guardian_signs_up_in_a_scope_that_knows_nothing_yet_and_a_learner_is_known_to_its_own_scope(world: World) -> None:
    household = world.household.create_household(GuardianContact("new@synthetic.example"), "sms")
    scope = world.household.guardian_scope(household.guardians[0].guardian_id)
    learner = world.household.add_learner(scope, Nickname("kid"), Jurisdiction("US"), TimeZone("UTC"))
    assert world.household.learner_scope(learner.learner_id) == LearnerScope(learner.learner_id)  # a learner's scope sees its own profile
    assert world.gate(learner.learner_id).consent is Consent.NONE  # and its gate was made in its scope
    with pytest.raises(Exception, match="not known"):
        world.household.learner_scope("learner-synthetic-9")


# --- an adult's account: the adult's own rows, in the learner's scope, and no guardian's -------------------------------------------


def test_an_adults_account_is_reached_in_the_learners_own_scope_and_by_no_other_adult_and_no_guardian(world: World) -> None:
    me, other = world.adult(), world.adult()
    guardian, (minor,) = world.family()
    with world.db.begin(scope=me) as tx:
        household = world.households.of_learner(tx, me.learner_id)
        assert household is not None and household.guardians == () and world.households.has_learner(tx, me.learner_id) is True
        assert world.households.of_learner(tx, other.learner_id) is None and world.households.has_learner(tx, other.learner_id) is False
        assert world.households.profile_of(tx, other.learner_id) is None and world.households.of_learner(tx, minor) is None
        assert world.gate_rows.peek(tx, me.learner_id) is not None and world.gate_rows.peek(tx, other.learner_id) is None
    with world.db.begin(scope=guardian) as tx:  # a guardian's scope never reaches an adult's account
        assert world.households.of_learner(tx, me.learner_id) is None and world.households.has_learner(tx, me.learner_id) is False
    forged = GuardianScope(guardian.guardian_id, frozenset({me.learner_id}))  # a scope that says the adult is theirs
    profile = world.household.own_profile(me)
    assert world.household.learner(forged, me.learner_id).code == "unknown-learner"  # the database shows the household no such learner
    assert world.household.update_learner(forged, replace(profile, nickname=Nickname("hijacked"))).code == "unknown-learner"
    assert world.household.own_profile(me) == profile


def test_an_adult_cannot_write_another_adults_account_nor_put_a_guardian_or_a_minor_into_their_own(world: World) -> None:
    me, other = world.adult(), world.adult()
    theirs = world.household.own_profile(other)
    with pytest.raises(pg.InsufficientPrivilegeError), world.db.begin(scope=me) as tx:  # another adult's household row
        world.households.put(tx, Household(other.learner_id, (), (theirs,)))
    with pytest.raises(pg.InsufficientPrivilegeError), world.db.begin(scope=me) as tx:  # a guardian in the adult's own household row
        world.households.put(tx, Household(me.learner_id, (Guardian("guardian-intruder", "sms", GuardianContact("x@synthetic.example")),)))
    with pytest.raises(pg.InsufficientPrivilegeError), world.db.begin(scope=me) as tx:  # a household of a guardian's, made by a learner
        world.households.put(tx, Household("household-intruder", (Guardian("guardian-intruder", "sms", GuardianContact("x@synthetic.example")),)))
    assert world.household.own_profile(other) == theirs


def test_a_minor_s_scope_reads_their_own_profile_and_no_household_and_cannot_change_it(world: World) -> None:
    guardian, (a, b) = world.family(learners=2)
    mine = world.household.learner_scope(a)
    with world.db.begin(scope=mine) as tx:
        assert world.households.of_learner(tx, a) is None  # the household is the guardian's
        profile = world.households.profile_of(tx, a)
        assert profile is not None and profile.band is AgeBand.MINOR and world.households.profile_of(tx, b) is None
    assert world.household.update_own_profile(mine, replace(profile, nickname=Nickname("me"))).code == "party-not-allowed"
    with world.db.begin(scope=mine) as tx:  # nor with the database alone: no policy lets a minor's scope update a row, so none is reached
        assert tx.execute("UPDATE family.learners SET nickname = 'me' WHERE learner_id = $1", a) == "UPDATE 0"
    assert world.household.learner(guardian, a).nickname == Nickname("learner0")


def test_an_adult_grants_their_own_consent_changes_their_profile_and_deletes_their_account_in_their_own_scope(world: World) -> None:
    me = world.adult(time_zone="Europe/London")
    session = world.self_verifier.open_session(me.learner_id)
    granted = world.consent.grant(me, me.learner_id, world.request(evidence=session))
    assert isinstance(granted, ConsentDone) and granted.epoch == 1
    assert world.gate(me.learner_id).consent is Consent.GRANTED and world.gate(me.learner_id).basis.value == "self"
    assert [(r.party_kind, r.party_id) for r in world.records(me.learner_id)] == [("self", me.learner_id)]
    profile = world.household.own_profile(me)
    changed = replace(profile, nickname=Nickname("sam2"), time_zone=TimeZone("Asia/Tokyo"))
    assert world.household.update_own_profile(me, changed) == changed and world.household.own_profile(me) == changed
    assert world.household.update_own_profile(me, replace(changed, jurisdiction=Jurisdiction("DE"))).code == "jurisdiction-is-fixed"
    assert world.consent.delete(me, me.learner_id).kind == "deleted"
    world.relay.pump()
    assert world.household.contacts_for(me.learner_id) == () and world.gate(me.learner_id).consent is Consent.DELETED


# --- the roles that work across learners read, and a login that is not a member of one cannot take it ------------------------------


def test_the_notifier_reaches_the_guardians_of_a_learner_in_any_household_and_a_deleted_learner_has_none(world: World) -> None:
    one, (a, b) = world.family(learners=2)
    two, (c,) = world.family()
    world.household.add_guardian(one, GuardianContact("dad@synthetic.example"), "email")
    for learner in (a, c):
        world.consent.grant(one if learner == a else two, learner, world.request())
    assert [(r.channel) for r in world.household.contacts_for(a)] == ["sms", "email"]
    assert [(r.channel) for r in world.household.contacts_for(c)] == ["sms"]
    assert world.household.contacts_for(b) != ()  # its gate says no consent, the household still has guardians to tell
    world.consent.delete(two, c)
    assert world.household.contacts_for(c) == () and world.household.contacts_for("learner-synthetic-9") == ()


def test_the_nightly_scan_and_the_purge_work_across_learners_with_the_roles_that_read(world: World) -> None:
    from socratic_ai_tutor.family.contracts import ProcessorEntry, RegistryRow
    from tests.fixtures.family.world import SPEECH, SPEECH_MOVED

    one, (a,) = world.family()
    two, (c,) = world.family()
    for scope, learner in ((one, a), (two, c)):
        world.consent.grant(scope, learner, world.request())
    world.registry.register(RegistryRow(SPEECH_MOVED, frozenset({"core"})))
    world.registry.retire(SPEECH.hash)
    assert sorted(r.learner_id for r in world.reconsent.scan()) == sorted([a, c])  # every learner, each renewed in its own scope
    assert world.reconsent_request(a) is not None and world.reconsent_request(c) is not None
    assert world.reconsent.scan() == world.reconsent.scan() and len(world.notifier.asked) == 2  # a guardian is asked once
    world.consent.delete(one, a)
    world.relay.pump()
    assert [job.learner_id for job in world.purge_jobs()] == [a] and world.purge.overdue() == ()
    assert world.purge.run().completed == (a,) and world.purge_job(a).completed_at is not None
    with world.begin(learner_id=a) as tx:
        assert world.households.has_learner(tx, a) is False  # the profile went in the learner's own scope
    assert world.household.learner(two, c) is not None and isinstance(ProcessorEntry, type)


def test_a_login_that_may_only_be_the_application_cannot_run_a_job_that_needs_another_role(pg_database) -> None:
    storage = pg_storage(pg_database, member_of=(APP,))
    try:
        world = World(storage=storage)
        scope, (learner,) = world.family()
        assert world.consent.grant(scope, learner, world.request()).epoch == 1  # what the application does, it does
        with pytest.raises(pg.InsufficientPrivilegeError):
            world.purge.overdue()  # the purge's role
        with pytest.raises(pg.InsufficientPrivilegeError):
            world.household.contacts_for(learner)  # the notifier's
        with pytest.raises(pg.InsufficientPrivilegeError):
            world.reconsent.scan()
    finally:
        storage.close()


def test_a_transaction_takes_one_of_the_roles_of_the_context_and_no_other(world: World) -> None:
    for role in ("socratic_ai_tutor_reviewer", "postgres", "x; DROP SCHEMA family", ""):
        with pytest.raises(ValueError, match="roles"):
            world.db.begin(role=role)
    with world.db.begin(role="socratic_ai_tutor_purge") as tx:
        assert tx.fetchval("SELECT current_user") == "socratic_ai_tutor_purge"
    with world.db.begin() as tx:
        assert tx.fetchval("SELECT current_user") == "socratic_ai_tutor_app" and tx.fetchval("SELECT current_setting('is_superuser')") == "off"
    with world.begin(learner_id="learner-synthetic-1") as tx:
        assert tx.fetchval("SELECT current_setting('app.learner_id', true)") == "learner-synthetic-1"
        assert tx.fetchval("SELECT coalesce(current_setting('app.guardian_id', true), '')") == ""
    with world.db.begin(scope=GuardianScope("guardian-synthetic-1", frozenset())) as tx:
        assert tx.fetchval("SELECT current_setting('app.guardian_id', true)") == "guardian-synthetic-1"
        assert tx.fetchval("SELECT coalesce(current_setting('app.learner_id', true), '')") == ""
    with pytest.raises(TypeError):
        world.db.begin(scope="learner-synthetic-1")  # type: ignore[arg-type]
