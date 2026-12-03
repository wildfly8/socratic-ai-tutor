"""`HouseholdService`: sign-up, children, the scopes it issues and the contacts it supplies."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import GuardianContactRecord
from socratic_ai_tutor.family.domain.child_gate import ChildGate, Consent, RequestDeletion
from socratic_ai_tutor.family.domain.household import ChildProfile, Household
from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.fixtures.family.world import World


def signed_up(world: World) -> tuple[Household, GuardianScope]:
    household = world.household.create_household(GuardianContact("mum@synthetic.example"), "sms")
    return household, world.household.guardian_scope(household.guardians[0].guardian_id)


def test_a_guardian_signs_up_into_a_household_of_their_own() -> None:
    world = World()
    household, scope = signed_up(world)
    assert (household.household_id, household.guardians[0].guardian_id) == ("id-1", "id-2")
    assert household.guardians[0].channel == "sms" and household.children == ()
    assert scope == GuardianScope("id-2", frozenset())


def test_a_child_gets_a_pseudonymous_profile_and_a_gate_with_no_consent() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_child(scope, Nickname("kiki"), 5, Interests(("animals", "music")))
    assert isinstance(profile, ChildProfile) and profile.child_id == "id-3"
    assert profile.age_band == 5 and profile.interests.reveal() == ("animals", "music")
    gate = world.gate(profile.child_id)
    assert gate == ChildGate(profile.child_id) and gate.consent is Consent.NONE
    assert world.household.guardian_scope("id-2").child_ids == frozenset({profile.child_id})


@pytest.mark.parametrize(
    ("band", "interests", "code"),
    [(7, ("animals",), "age-band-not-supported"), (5, ("guns",), "interest-not-offered")],
)
def test_a_profile_that_breaks_a_rule_is_refused_and_leaves_no_gate(band, interests, code) -> None:
    world = World()
    _, scope = signed_up(world)
    assert world.household.add_child(scope, Nickname("kiki"), band, Interests(interests)) == Refused(code)
    assert world.household.guardian_scope("id-2").child_ids == frozenset()
    with world.db.begin(0) as tx:
        assert world.gate_rows.child_ids(tx) == ()


def test_an_unknown_guardian_can_add_no_child_and_no_guardian() -> None:
    world = World()
    ghost = GuardianScope("guardian-synthetic-9", frozenset())
    assert world.household.add_child(ghost, Nickname("kiki"), 5, Interests(())) == Refused("unknown-guardian")
    assert world.household.add_guardian(ghost, GuardianContact("x@synthetic.example"), "sms") == Refused("unknown-guardian")


def test_a_guardian_who_is_already_in_the_household_is_not_added_twice() -> None:
    world = World()
    household, scope = signed_up(world)
    world.household._ids = type("Same", (), {"new": lambda self: household.guardians[0].guardian_id})()
    assert world.household.add_guardian(scope, GuardianContact("again@synthetic.example"), "sms") == Refused("guardian-exists")


def test_a_second_guardian_joins_the_household_and_acts_for_its_children() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_child(scope, Nickname("kiki"), 5, Interests(()))
    household = world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")
    assert len(household.guardians) == 2
    second = household.guardians[1].guardian_id
    assert world.household.guardian_scope(second).child_ids == frozenset({profile.child_id})
    assert world.household.guardian_scope(second).guardian_id == second


def test_a_guardian_changes_their_childs_profile_and_only_their_own() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_child(scope, Nickname("kiki"), 5, Interests(()))
    scope = world.household.guardian_scope(scope.guardian_id)
    changed = ChildProfile(profile.child_id, Nickname("kiki2"), 6, Interests(("sports",)))
    assert world.household.update_child(scope, changed) == changed
    assert world.household.child(scope, profile.child_id) == changed
    stranger = GuardianScope("guardian-synthetic-9", frozenset())
    assert world.household.update_child(stranger, changed) == Refused("not-your-child")
    assert world.household.child(stranger, profile.child_id) == Refused("not-your-child")
    assert world.household.update_child(scope, ChildProfile(profile.child_id, Nickname("k"), 9, Interests(()))) == Refused(
        "age-band-not-supported")
    ghost = ChildProfile("child-synthetic-9", Nickname("k"), 5, Interests(()))
    covering = GuardianScope(scope.guardian_id, frozenset({"child-synthetic-9"}))
    assert world.household.update_child(covering, ghost) == Refused("unknown-child")
    assert world.household.child(covering, "child-synthetic-9") == Refused("unknown-child")


def test_the_scope_issuer_refuses_who_it_does_not_know() -> None:
    world = World()
    with pytest.raises(ScopeError, match="^the guardian is not known$"):
        world.household.guardian_scope("guardian-synthetic-9")
    with pytest.raises(ScopeError, match="^the child is not known$"):
        world.household.learner_scope("child-synthetic-9")
    _, scope = signed_up(world)
    profile = world.household.add_child(scope, Nickname("kiki"), 5, Interests(()))
    assert world.household.learner_scope(profile.child_id) == LearnerScope(profile.child_id)


def test_the_guardians_of_a_child_are_the_contacts_for_a_notice_until_the_child_is_deleted() -> None:
    world = World()
    _, scope = signed_up(world)
    profile = world.household.add_child(scope, Nickname("kiki"), 5, Interests(()))
    world.household.add_guardian(scope, GuardianContact("dad@synthetic.example"), "email")
    contacts = world.household.contacts_for(profile.child_id)
    assert [(c.guardian_id, c.channel) for c in contacts] == [("id-2", "sms"), ("id-4", "email")]
    assert contacts[0] == GuardianContactRecord("id-2", "sms", GuardianContact("mum@synthetic.example"))
    assert world.household.contacts_for("child-synthetic-9") == ()
    world.command(profile.child_id, RequestDeletion())
    assert world.household.contacts_for(profile.child_id) == ()


def test_a_child_without_a_gate_has_no_contacts() -> None:
    world = World()
    guardian = world.household.create_household(GuardianContact("mum@synthetic.example"), "sms").guardians[0]
    profile = ChildProfile("child-synthetic-5", Nickname("kiki"), 5, Interests(()))
    with world.db.begin() as tx:  # a defect: a profile whose gate was never created
        world.households.put(tx, Household("household-synthetic-5", (guardian,), (profile,)))
    assert world.household.contacts_for("child-synthetic-5") == ()


def test_putting_a_household_with_fewer_members_replaces_it_and_leaves_another_household_alone() -> None:
    from dataclasses import replace

    world = World()
    other, (kept,) = world.family()
    one, (first, second) = world.family(children=2)
    world.household.add_guardian(one, GuardianContact("dad@synthetic.example"), "email")
    with world.db.begin(scope=one) as tx:
        household = world.households.of_guardian(tx, one.guardian_id)
        smaller = replace(household, guardians=household.guardians[:1], children=household.children[:1])
        world.households.put(tx, smaller)
    with world.db.begin(scope=one) as tx:
        assert world.households.of_guardian(tx, one.guardian_id) == smaller and world.households.has_child(tx, second) is False
        assert world.households.has_child(tx, first) is True
    with world.db.begin(scope=other) as tx:
        assert [c.child_id for c in world.households.of_guardian(tx, other.guardian_id).children] == [kept]


def test_removing_a_childs_profile_leaves_the_household_and_says_whether_there_was_one() -> None:
    world = World()
    scope, (first, second) = world.family(children=2)
    with world.db.begin(scope=scope) as tx:
        assert world.households.remove_child(tx, first) is True
        assert world.households.remove_child(tx, first) is False
        assert world.households.remove_child(tx, "child-unknown") is False
        assert [c.child_id for c in world.households.of_guardian(tx, scope.guardian_id).children] == [second]
