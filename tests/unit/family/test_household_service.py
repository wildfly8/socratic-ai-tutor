"""`HouseholdService`: sign-up, minors, adult accounts, the scopes it issues, the profile it supplies and the contacts it supplies."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import LearnerProfile as LearnerProfileView
from socratic_ai_tutor.family.contracts import NoticeRecipient
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, Household, Jurisdiction, LearnerProfile, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate, RequestDeletion
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.fixtures.family.world import World

US, UTC_ZONE = Jurisdiction("US"), TimeZone("UTC")


def signed_up(world: World) -> tuple[Household, GuardianScope]:
    household = world.household.create_household(GuardianContact("mum@synthetic.example"), "sms")
    return household, world.household.guardian_scope(household.guardians[0].guardian_id)


def adult_contact() -> Contact:
    return Contact("email", GuardianContact("sam@synthetic.example"))


def test_a_guardian_signs_up_into_a_household_of_their_own() -> None:
    world = World()
    household, scope = signed_up(world)
    assert (household.household_id, household.guardians[0].guardian_id) == ("id-1", "id-2")
    assert household.guardians[0].channel == "sms" and household.learners == ()
    assert scope == GuardianScope("id-2", frozenset())


# --- a minor's account -------------------------------------------------------------------------------------------------------


def test_a_minor_gets_a_pseudonymous_profile_and_a_gate_with_no_consent_in_the_minors_band() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), Jurisdiction("US-CA"), TimeZone("America/Los_Angeles"))
    assert isinstance(profile, LearnerProfile) and profile.learner_id == "id-3"
    assert (profile.band, profile.jurisdiction, profile.time_zone, profile.contact) == (
        AgeBand.MINOR, Jurisdiction("US-CA"), TimeZone("America/Los_Angeles"), None)
    gate = world.gate(profile.learner_id)
    assert gate == LearnerGate.new(profile.learner_id, AgeBand.MINOR) and gate.consent is Consent.NONE and gate.limit_setting_s == 20 * 60
    assert world.household.guardian_scope("id-2").learner_ids == frozenset({profile.learner_id})


def test_an_unknown_guardian_can_add_no_learner_and_no_guardian_and_a_refusal_leaves_no_gate() -> None:
    world = World()
    ghost = GuardianScope("guardian-synthetic-9", frozenset())
    assert world.household.add_learner(ghost, Nickname("kiki"), US, UTC_ZONE) == Refused("unknown-guardian")
    assert world.household.add_guardian(ghost, GuardianContact("x@synthetic.example"), "sms") == Refused("unknown-guardian")
    with world.db.begin(0) as tx:
        assert world.gate_rows.learner_ids(tx) == ()


def test_a_guardian_who_is_already_in_the_household_is_not_added_twice() -> None:
    world = World()
    household, scope = signed_up(world)
    world.household._ids = type("Same", (), {"new": lambda self: household.guardians[0].guardian_id})()
    assert world.household.add_guardian(scope, GuardianContact("again@synthetic.example"), "sms") == Refused("guardian-exists")


def test_a_second_guardian_joins_the_household_and_acts_for_its_minors() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    household = world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")
    assert len(household.guardians) == 2
    second = household.guardians[1].guardian_id
    assert world.household.guardian_scope(second).learner_ids == frozenset({profile.learner_id})
    assert world.household.guardian_scope(second).guardian_id == second


def test_a_guardian_changes_their_minors_nickname_and_time_zone_and_only_their_own() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    scope = world.household.guardian_scope(scope.guardian_id)
    changed = replace(profile, nickname=Nickname("kiki2"), time_zone=TimeZone("Asia/Tokyo"))
    assert world.household.update_learner(scope, changed) == changed
    assert world.household.learner(scope, profile.learner_id) == changed
    stranger = GuardianScope("guardian-synthetic-9", frozenset())
    assert world.household.update_learner(stranger, changed) == Refused("not-your-learner")
    assert world.household.learner(stranger, profile.learner_id) == Refused("not-your-learner")
    ghost = LearnerProfile("learner-synthetic-9", Nickname("k"), AgeBand.MINOR, US, UTC_ZONE)
    covering = GuardianScope(scope.guardian_id, frozenset({"learner-synthetic-9"}))
    assert world.household.update_learner(covering, ghost) == Refused("unknown-learner")
    assert world.household.learner(covering, "learner-synthetic-9") == Refused("unknown-learner")


def test_the_band_and_the_jurisdiction_never_change_after_enrolment() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    scope = world.household.guardian_scope(scope.guardian_id)
    as_adult = replace(profile, band=AgeBand.ADULT, contact=adult_contact())
    assert world.household.update_learner(scope, as_adult) == Refused("band-is-fixed")
    assert world.household.update_learner(scope, replace(profile, jurisdiction=Jurisdiction("DE"))) == Refused("jurisdiction-is-fixed")
    assert world.household.learner(scope, profile.learner_id) == profile
    assert world.gate(profile.learner_id).band is AgeBand.MINOR


def test_a_minor_cannot_change_their_own_profile_and_a_guardian_cannot_change_an_adults() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    own = world.household.learner_scope(profile.learner_id)
    assert world.household.update_own_profile(own, replace(profile, nickname=Nickname("me"))) == Refused("party-not-allowed")
    assert world.household.learner(world.household.guardian_scope(scope.guardian_id), profile.learner_id) == profile
    me = world.adult()
    issued = world.household.guardian_scope(scope.guardian_id)  # the scope the service issues never covers an adult's account
    assert not issued.covers(me.learner_id)
    assert world.household.learner(issued, me.learner_id) == Refused("not-your-learner")
    adults = replace(profile, learner_id=me.learner_id, band=AgeBand.ADULT, contact=adult_contact())
    assert world.household.update_learner(issued, adults) == Refused("not-your-learner")  # the row-level wall is PostgreSQL's (test_postgres_rls)


# --- an adult's account ------------------------------------------------------------------------------------------------------


def test_an_adult_opens_an_account_of_their_own_with_no_guardian_and_a_gate_in_the_adults_band() -> None:
    world = World()
    profile = world.household.open_adult_account(Nickname("sam"), Jurisdiction("GB"), TimeZone("Europe/London"), adult_contact())
    assert isinstance(profile, LearnerProfile) and profile.learner_id == "id-1"
    assert (profile.band, profile.jurisdiction, profile.time_zone) == (AgeBand.ADULT, Jurisdiction("GB"), TimeZone("Europe/London"))
    gate = world.gate(profile.learner_id)
    assert gate == LearnerGate.new(profile.learner_id, AgeBand.ADULT) and gate.consent is Consent.NONE and gate.limit_setting_s == 60 * 60
    scope = world.household.learner_scope(profile.learner_id)
    assert scope == LearnerScope(profile.learner_id)
    assert world.household.own_profile(scope) == profile and profile.contact == adult_contact()
    with world.db.begin(scope=scope) as tx:
        household = world.households.of_learner(tx, profile.learner_id)
    assert household is not None and household.guardians == () and household.is_adult_account


def test_an_adult_changes_their_own_nickname_time_zone_and_contact_and_not_their_band_or_jurisdiction() -> None:
    world = World()
    profile = world.household.open_adult_account(Nickname("sam"), US, UTC_ZONE, adult_contact())
    me = world.household.learner_scope(profile.learner_id)
    changed = replace(profile, nickname=Nickname("sam2"), time_zone=TimeZone("America/New_York"),
                      contact=Contact("sms", GuardianContact("+10000000001")))
    assert world.household.update_own_profile(me, changed) == changed and world.household.own_profile(me) == changed
    assert world.household.update_own_profile(me, replace(changed, jurisdiction=Jurisdiction("DE"))) == Refused("jurisdiction-is-fixed")
    other = world.household.open_adult_account(Nickname("pat"), US, UTC_ZONE, adult_contact())
    assert world.household.update_own_profile(me, replace(other, nickname=Nickname("x"))) == Refused("not-your-learner")
    assert world.household.own_profile(me) == changed


def test_an_adults_account_names_no_guardian_and_so_no_one_is_told_but_the_adult() -> None:
    world = World()
    profile = world.household.open_adult_account(Nickname("sam"), US, UTC_ZONE, adult_contact())
    assert world.household.contacts_for(profile.learner_id) == ()  # FAM-Q17: `005` notifies support only; the adult reads the notice in the product


def test_the_profile_the_other_contexts_read_has_the_band_the_jurisdiction_and_the_zone_and_nothing_else() -> None:
    world = World()
    _, scope = signed_up(world)
    minor = world.household.add_learner(scope, Nickname("kiki"), Jurisdiction("US-CA"), TimeZone("America/Los_Angeles"))
    adult = world.household.open_adult_account(Nickname("sam"), Jurisdiction("GB"), TimeZone("Europe/London"), adult_contact())
    with world.db.begin(scope=LearnerScope(minor.learner_id)) as tx:
        seen = world.household.profile_of(tx, minor.learner_id)
    assert seen == LearnerProfileView(minor.learner_id, Nickname("kiki"), "minor", "US-CA", "America/Los_Angeles")
    with world.db.begin(scope=LearnerScope(adult.learner_id)) as tx:
        assert world.household.profile_of(tx, adult.learner_id) == LearnerProfileView(
            adult.learner_id, Nickname("sam"), "adult", "GB", "Europe/London")
        assert world.household.profile_of(tx, "learner-synthetic-9") is None
    assert "@" not in repr(seen) and "kiki" not in repr(seen)  # the nickname is a guarded value


# --- the scopes it issues ----------------------------------------------------------------------------------------------------


def test_the_scope_issuer_refuses_who_it_does_not_know() -> None:
    world = World()
    with pytest.raises(ScopeError, match="^the guardian is not known$"):
        world.household.guardian_scope("guardian-synthetic-9")
    with pytest.raises(ScopeError, match="^the learner is not known$"):
        world.household.learner_scope("learner-synthetic-9")
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    assert world.household.learner_scope(profile.learner_id) == LearnerScope(profile.learner_id)


# --- the notice contacts -----------------------------------------------------------------------------------------------------


def test_the_guardians_of_a_minor_are_the_contacts_for_a_notice_until_the_learner_is_deleted() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_learner(scope, Nickname("kiki"), US, UTC_ZONE)
    world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")
    contacts = world.household.contacts_for(profile.learner_id)
    assert [(c.guardian_id, c.channel) for c in contacts] == [("id-2", "sms"), ("id-4", "email")]
    assert contacts[0] == NoticeRecipient("id-2", "sms", GuardianContact("mum@synthetic.example"))
    assert world.household.contacts_for("learner-synthetic-9") == ()
    world.command(profile.learner_id, RequestDeletion())
    assert world.household.contacts_for(profile.learner_id) == ()


def test_a_learner_without_a_gate_has_no_contacts() -> None:
    world = World()
    guardian = world.household.create_household(GuardianContact("mum@synthetic.example"), "sms").guardians[0]
    profile = LearnerProfile("learner-synthetic-5", Nickname("kiki"), AgeBand.MINOR, US, UTC_ZONE)
    with world.db.begin() as tx:  # a defect: a profile whose gate was never created
        world.households.put(tx, Household("household-synthetic-5", (guardian,), (profile,)))
    assert world.household.contacts_for("learner-synthetic-5") == ()


def test_putting_a_household_with_fewer_members_replaces_it_and_leaves_another_household_alone() -> None:
    world = World()
    other, (kept,) = world.family()
    one, (first, second) = world.family(learners=2)
    world.household.add_guardian(one, GuardianContact("dad@synthetic.example"), "email")
    with world.db.begin(scope=one) as tx:
        household = world.households.of_guardian(tx, one.guardian_id)
        smaller = replace(household, guardians=household.guardians[:1], learners=household.learners[:1])
        world.households.put(tx, smaller)
    with world.db.begin(scope=one) as tx:
        assert world.households.of_guardian(tx, one.guardian_id) == smaller and world.households.has_learner(tx, second) is False
        assert world.households.has_learner(tx, first) is True
    with world.db.begin(scope=other) as tx:
        assert [c.learner_id for c in world.households.of_guardian(tx, other.guardian_id).learners] == [kept]


def test_removing_a_learners_profile_leaves_the_household_and_says_whether_there_was_one() -> None:
    world = World()
    scope, (first, second) = world.family(learners=2)
    with world.db.begin(scope=scope) as tx:
        assert world.households.remove_learner(tx, first) is True
        assert world.households.remove_learner(tx, first) is False
        assert world.households.remove_learner(tx, "learner-unknown") is False
        assert [c.learner_id for c in world.households.of_guardian(tx, scope.guardian_id).learners] == [second]


def test_removing_an_adults_profile_removes_their_account_with_it() -> None:
    world = World()
    profile = world.household.open_adult_account(Nickname("sam"), US, UTC_ZONE, adult_contact())
    me = world.household.learner_scope(profile.learner_id)
    with world.db.begin(scope=me) as tx:
        assert world.households.remove_learner(tx, profile.learner_id) is True
        assert world.households.of_learner(tx, profile.learner_id) is None and world.households.has_learner(tx, profile.learner_id) is False
