"""Under whom each transaction of the family context runs (FAM-D18; 009-platform PLT-P2 S2, A3, PLT-D17).

Every use case opens its transactions as a database role and in a scope: a learner's own scope for what is a learner's (the gate and
everything keyed by the learner), a guardian's for the household, and a cross-learner role (the purge's, the notifier's) only for the
reads that must reach every learner. The in-memory database records the identity of each transaction it begins, so these tests say
which one each use case takes; what the database then lets that identity see and change is the integration tests' business
(`tests/integration/family/test_postgres_rls.py`, `test_rls_services.py`), the only place that can show it.
"""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.application.identity import APP_ROLE, NOTIFIER_ROLE, PURGE_ROLE, ROLES, learner_scope, sign_in_scope
from socratic_ai_tutor.family.contracts import ConsentChanged, LearnerDeleted
from socratic_ai_tutor.family.domain.household import Jurisdiction, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import Consent, GrantConsent, RequestDeletion, RevokeConsent
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.fixtures.family.world import LEARNER, OTHER_LEARNER, SHOWN, RecordingTarget, World
from tests.unit.family.test_reconsent_and_purge import moved_registry

APP = "socratic_ai_tutor_app"  # the platform's role names, as literals: a renamed constant must not pass for a renamed role
PURGE = "socratic_ai_tutor_purge"
NOTIFIER = "socratic_ai_tutor_notifier"


def taken(world: World, action) -> list[tuple[object, str]]:
    """The identities of the transactions that `action()` began, in order."""
    before = len(world.db.identities)
    action()
    return world.db.identities[before:]


# --- the identities themselves ----------------------------------------------------------------------------------------------


def test_the_roles_are_the_platforms_and_the_application_is_the_default() -> None:
    assert (APP_ROLE, PURGE_ROLE, NOTIFIER_ROLE) == (APP, PURGE, NOTIFIER) and {APP, PURGE, NOTIFIER} == ROLES


def test_a_learner_id_makes_a_scope_and_an_id_no_learner_can_have_makes_none() -> None:
    assert learner_scope("learner-1") == LearnerScope("learner-1")
    for malformed in ("", "has space", "x" * 101, "ünï"):
        assert learner_scope(malformed) is None  # a transaction with no scope sees no row


def test_a_guardian_signs_in_with_their_id_and_no_learners_yet() -> None:
    assert sign_in_scope("guardian-1") == GuardianScope("guardian-1", frozenset())
    for malformed in ("", "has space", "x" * 101):
        assert sign_in_scope(malformed) is None


def test_the_in_memory_database_records_the_scope_and_the_role_of_every_transaction_and_defaults_to_the_application() -> None:
    world = World()
    scope = LearnerScope("learner-1")
    world.db.begin().rollback()
    world.db.begin(scope=scope).rollback()
    world.db.begin(role=PURGE).rollback()
    world.db.begin(0, scope=scope, role=NOTIFIER).rollback()
    assert world.db.identities == [(None, APP), (scope, APP), (None, PURGE), (scope, NOTIFIER)]
    tx = world.db.begin(scope=scope, role=PURGE)
    assert (tx.scope, tx.role) == (scope, PURGE)
    tx.rollback()


def test_a_transaction_of_the_in_memory_database_takes_one_of_the_roles_of_the_context_and_no_other() -> None:
    world = World()
    for role in ("socratic_ai_tutor_reviewer", "postgres", "", "x; DROP SCHEMA family"):
        with pytest.raises(ValueError, match="^a transaction runs as one of the context's roles$"):
            world.db.begin(role=role)
    assert world.db.identities == []  # none of them began


def test_the_notifier_reads_the_consent_status_of_a_gate_and_nothing_else_of_it() -> None:
    world = World()
    with world.db.begin(role=NOTIFIER) as tx:
        assert world.gate_rows.consent_of(tx, LEARNER) is None
    world.new_learner()
    with world.db.begin(role=NOTIFIER) as tx:
        assert world.gate_rows.consent_of(tx, LEARNER) is Consent.NONE
    world.granted_learner(OTHER_LEARNER)
    world.command(LEARNER, GrantConsent(frozenset({"core"}), "vpc-1", SHOWN, frozenset()))
    with world.db.begin(role=NOTIFIER) as tx:
        assert world.gate_rows.consent_of(tx, LEARNER) is Consent.GRANTED and world.gate_rows.consent_of(tx, OTHER_LEARNER) is Consent.GRANTED
    world.command(LEARNER, RevokeConsent())
    world.command(OTHER_LEARNER, RequestDeletion())
    with world.db.begin(role=NOTIFIER) as tx:
        assert world.gate_rows.consent_of(tx, LEARNER) is Consent.REVOKED and world.gate_rows.consent_of(tx, OTHER_LEARNER) is Consent.DELETED


def test_a_deleted_learner_has_no_contacts_and_a_revoked_one_still_has_its_guardians() -> None:
    world = World()
    scope, (learner, other) = world.family(learners=2)
    for each in (learner, other):
        world.consent.grant(scope, each, world.request())
    world.consent.revoke(scope, learner)
    world.consent.delete(scope, other)
    assert [c.channel for c in world.household.contacts_for(learner)] == ["sms"] and world.household.contacts_for(other) == ()


# --- the gate, the consent flow and what a guardian does for one learner: that learner's scope ----------------------------------------


def test_a_gate_transaction_for_a_writer_runs_in_the_scope_of_its_learner() -> None:
    world = World()
    world.granted_learner()
    def enter_and_leave() -> None:
        with world.gates.transaction(LEARNER):
            pass

    assert taken(world, enter_and_leave) == [(LearnerScope(LEARNER), APP)]
    with world.gates.audio_gate(LEARNER).transaction() as token:
        assert token.learner_id == LEARNER
    assert world.db.identities[-1] == (LearnerScope(LEARNER), APP)


def test_a_gate_transaction_for_an_id_no_learner_has_runs_in_no_scope_and_its_token_permits_nothing() -> None:
    world = World()
    with world.gates.transaction("has space") as token:
        assert not token.consent_granted and token.consent_status == "none"
    assert world.db.identities[-1] == (None, APP)


def test_every_decision_of_consent_runs_in_the_scope_of_the_learner_it_is_about() -> None:
    world = World()
    scope, (learner, other) = world.family(learners=2)
    request = world.request()
    expected = [(LearnerScope(learner), APP)] * 2  # the first reads who holds the account (the band), the second decides
    assert taken(world, lambda: world.consent.grant(scope, learner, request)) == expected
    assert taken(world, lambda: world.consent.update(scope, learner, request)) == expected
    assert taken(world, lambda: world.consent.revoke(scope, learner)) == expected
    assert taken(world, lambda: world.consent.grant(scope, other, request)) == [(LearnerScope(other), APP)] * 2
    assert taken(world, lambda: world.consent.delete(scope, other)) == [(LearnerScope(other), APP)] * 2


def test_a_guardian_who_does_not_cover_the_learner_opens_no_transaction_for_it() -> None:
    world = World()
    _, (learner,) = world.family()
    stranger, _ = world.family()
    for action in (lambda: world.consent.grant(stranger, learner, world.request()), lambda: world.consent.revoke(stranger, learner),
                   lambda: world.consent.delete(stranger, learner), lambda: world.safety_ack.acknowledge(stranger, learner, "event-1")):
        assert taken(world, action) == []


def test_an_acknowledgement_runs_in_the_scope_of_the_learner_and_a_guardian_who_does_not_cover_it_is_refused_first() -> None:
    world = World()
    scope, (learner,) = world.family()
    assert taken(world, lambda: world.safety_ack.acknowledge(scope, learner, "event-1")) == [(LearnerScope(learner), APP)]
    stranger, _ = world.family()
    refused = world.safety_ack.acknowledge(stranger, learner, "event-1")
    assert refused.code == "not-a-guardian-of-this-learner"
    unknown = GuardianScope(scope.guardian_id, frozenset({"learner-unknown"}))  # a scope that names a learner that has no gate
    assert world.safety_ack.acknowledge(unknown, "learner-unknown", "event-1").code == "unknown-learner"


def test_an_entitlement_is_recorded_and_read_in_the_scope_of_its_learner() -> None:
    world = World()
    world.granted_learner()
    assert taken(world, lambda: world.entitlements.record(LEARNER, "pilot")) == [(LearnerScope(LEARNER), APP)]
    assert taken(world, lambda: world.entitlements.entitlement_of(LEARNER)) == [(LearnerScope(LEARNER), APP)]
    assert taken(world, lambda: world.entitlements.entitlement_of("has space")) == [(None, APP)]


def test_the_revocation_handler_looks_at_the_gate_in_the_scope_of_the_learner_the_message_names() -> None:
    world = World()
    world.granted_learner()
    assert taken(world, lambda: world.revocation.handle(ConsentChanged(LEARNER, 1, "granted"))) == [(LearnerScope(LEARNER), APP)]
    assert taken(world, lambda: world.revocation.handle(LearnerDeleted(LEARNER, 2))) == [(LearnerScope(LEARNER), APP)]
    assert taken(world, lambda: world.revocation.handle("not a message")) == []


# --- the household: the guardian's scope, and the learner's own for what is the learner's -----------------------------------------------


def test_a_guardian_signing_up_has_a_scope_of_their_own_id_and_no_learners() -> None:
    world = World()
    seen: list[object] = []
    household = None

    def sign_up() -> None:
        nonlocal household
        household = world.household.create_household(GuardianContact("guardian@synthetic.example"), "sms")

    seen = taken(world, sign_up)
    assert household is not None
    assert seen == [(GuardianScope(household.guardians[0].guardian_id, frozenset()), APP)]


def test_the_household_use_cases_run_in_the_guardians_scope_and_the_new_learners_gate_in_the_learners() -> None:
    world = World()
    scope, (learner,) = world.family()
    scope = world.household.guardian_scope(scope.guardian_id)
    assert taken(world, lambda: world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")) == [(scope, APP)]
    added: list = []
    seen = taken(world, lambda: added.append(world.household.add_learner(scope, Nickname("kid"), Jurisdiction("US"), TimeZone("UTC"))))
    assert seen == [(scope, APP), (LearnerScope(added[0].learner_id), APP)]  # the gate of the new learner is made in that learner's scope
    profile = world.household.learner(scope, learner)
    assert taken(world, lambda: world.household.update_learner(scope, profile)) == [(scope, APP)]
    assert taken(world, lambda: world.household.learner(scope, learner)) == [(scope, APP)]


def test_a_guardian_who_does_not_cover_the_learner_opens_no_transaction_to_read_or_change_a_profile() -> None:
    world = World()
    scope, (learner,) = world.family()
    stranger, _ = world.family()
    profile = world.household.learner(scope, learner)
    assert taken(world, lambda: world.household.learner(stranger, learner)) == []
    assert taken(world, lambda: world.household.update_learner(stranger, profile)) == []


def test_the_scope_issuer_reads_as_the_guardian_or_the_learner_it_issues_for() -> None:
    world = World()
    scope, (learner,) = world.family()
    assert taken(world, lambda: world.household.guardian_scope(scope.guardian_id)) == [
        (GuardianScope(scope.guardian_id, frozenset()), APP)]
    assert taken(world, lambda: world.household.learner_scope(learner)) == [(LearnerScope(learner), APP)]
    for call in (lambda: world.household.guardian_scope("has space"), lambda: world.household.guardian_scope("guardian-unknown"),
                 lambda: world.household.learner_scope("has space"), lambda: world.household.learner_scope("learner-unknown")):
        with pytest.raises(ScopeError):
            call()


def test_a_learners_scope_knows_the_learner_by_its_profile_alone() -> None:
    world = World()
    _, (learner,) = world.family()
    with world.db.begin(scope=LearnerScope(learner)) as tx:
        assert world.households.has_learner(tx, learner) and not world.households.has_learner(tx, "learner-unknown")


def test_the_contacts_of_a_learners_guardians_are_read_by_the_notifier_across_households() -> None:
    world = World()
    _, (learner,) = world.family()
    world.granted_learner(learner)
    seen = taken(world, lambda: world.household.contacts_for(learner))
    assert seen == [(None, NOTIFIER)]
    assert taken(world, lambda: world.household.contacts_for("learner-unknown")) == [(None, NOTIFIER)]


# --- the nightly jobs and the purge: a cross-learner role to read, the learner's scope to write ---------------------------------------


def test_the_reconsent_scan_lists_the_learners_as_the_notifier_and_renews_each_in_its_own_scope() -> None:
    world = World()
    world.granted_learner(LEARNER)
    world.granted_learner(OTHER_LEARNER)
    moved_registry(world)
    seen = taken(world, world.reconsent.scan)
    assert seen == [(None, NOTIFIER), (LearnerScope(LEARNER), APP), (LearnerScope(OTHER_LEARNER), APP)]  # in the order of the learner ids
    assert [r.learner_id for r in world.reconsent.scan()] == [LEARNER, OTHER_LEARNER]


def test_a_scan_with_no_learners_reads_as_the_notifier_and_writes_nothing() -> None:
    world = World()
    assert taken(world, world.reconsent.scan) == [(None, NOTIFIER)] and world.reconsent.scan() == ()


def test_a_run_that_stops_half_way_has_renewed_the_learners_it_reached() -> None:
    world = World()
    world.granted_learner(LEARNER)
    world.granted_learner(OTHER_LEARNER)
    moved_registry(world)
    calls = []

    def ask(learner_id: str, missing: frozenset[str]) -> None:
        calls.append(learner_id)
        if learner_id == OTHER_LEARNER and len(calls) == 2:
            raise ConnectionError("the channel went down")

    world.notifier.ask_to_reconsent = ask  # type: ignore[method-assign]
    with pytest.raises(ConnectionError):
        world.reconsent.scan()
    assert world.reconsent_request(LEARNER) is not None and world.reconsent_request(OTHER_LEARNER) is None
    world.notifier.ask_to_reconsent = lambda learner_id, missing: calls.append(learner_id)  # type: ignore[method-assign]
    assert [r.learner_id for r in world.reconsent.scan()] == [LEARNER, OTHER_LEARNER] and calls == [LEARNER, OTHER_LEARNER, OTHER_LEARNER]


def test_a_deletion_schedules_its_job_in_the_learners_scope_and_the_purge_reads_the_jobs_as_the_purge() -> None:
    world = World(targets=(RecordingTarget("tutoring"), RecordingTarget("progress")))
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    world.consent.delete(scope, learner)
    assert taken(world, lambda: world.purge.schedule(LearnerDeleted(learner, 2))) == [(LearnerScope(learner), APP)]
    assert taken(world, lambda: world.purge.schedule("not a message")) == []
    assert taken(world, world.purge.overdue) == [(None, PURGE)]
    seen = taken(world, world.purge.run)
    assert seen == [(None, PURGE), *[(LearnerScope(learner), APP)] * 3]  # the jobs; one record per schema; the learner's own rows
    assert taken(world, world.purge.run) == [(None, PURGE)]  # nothing is left to purge


def test_a_gate_command_is_applied_in_the_scope_of_its_learner_by_the_helper_of_the_tests_too() -> None:
    world = World()
    world.new_learner()
    assert taken(world, lambda: world.command(LEARNER, GrantConsent(frozenset({"core"}), "vpc-1", SHOWN, frozenset()))) == [
        (LearnerScope(LEARNER), APP)]
