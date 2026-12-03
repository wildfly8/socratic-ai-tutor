"""`Household`: guardians, children and the scopes of guardianship (FR-FAM-1, FAM-D1)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.domain.household import AGE_BANDS, ChildProfile, Guardian, Household
from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope

OFFERED = frozenset({"animals", "music", "sports"})


def guardian(number: int = 1, channel: str = "sms") -> Guardian:
    return Guardian(f"guardian-synthetic-{number}", channel, GuardianContact(f"guardian{number}@synthetic.example"))


def profile(number: int = 1, *, band: int = 5, interests: tuple[str, ...] = ("animals",)) -> ChildProfile:
    return ChildProfile(f"child-synthetic-{number}", Nickname(f"kid{number}"), band, Interests(interests))


def test_a_guardian_is_added_once() -> None:
    household = Household("household-synthetic-1").add_guardian(guardian(1))
    assert household.guardians == (guardian(1),)
    assert household.add_guardian(guardian(2)).guardians == (guardian(1), guardian(2))
    assert household.add_guardian(guardian(1, "email")) == Rejection("guardian-exists")


def test_a_child_needs_a_guardian_and_is_added_once() -> None:
    assert Household("h").add_child(profile(1), OFFERED) == Rejection("no-guardian")
    household = Household("h", (guardian(1),)).add_child(profile(1), OFFERED)
    assert household.children == (profile(1),)
    assert household.add_child(profile(2), OFFERED).children == (profile(1), profile(2))
    assert household.add_child(profile(1, band=6), OFFERED) == Rejection("child-exists")


@pytest.mark.parametrize("band", sorted(AGE_BANDS))
def test_the_age_bands_are_four_five_and_six(band: int) -> None:
    assert isinstance(Household("h", (guardian(),)).add_child(profile(band=band), OFFERED), Household)


@pytest.mark.parametrize("band", [3, 7, 0, -1, 14])
def test_other_ages_are_not_supported(band: int) -> None:
    assert Household("h", (guardian(),)).add_child(profile(band=band), OFFERED) == Rejection("age-band-not-supported")


def test_interests_come_from_the_fixed_list_and_may_be_none() -> None:
    household = Household("h", (guardian(),))
    assert isinstance(household.add_child(profile(interests=()), OFFERED), Household)
    assert isinstance(household.add_child(profile(interests=("animals", "music")), OFFERED), Household)
    assert isinstance(household.add_child(profile(interests=("animals", "music", "sports")), OFFERED), Household)  # all of them
    assert isinstance(household.add_child(profile(interests=()), frozenset()), Household)  # none of none
    assert household.add_child(profile(interests=("animals", "guns")), OFFERED) == Rejection("interest-not-offered")
    assert household.add_child(profile(interests=("animals",)), frozenset()) == Rejection("interest-not-offered")


def test_the_checks_come_in_order() -> None:
    household = Household("h", (guardian(),), (profile(1),))
    bad = profile(1, band=9, interests=("guns",))
    assert household.add_child(bad, OFFERED) == Rejection("child-exists")
    assert household.add_child(profile(2, band=9, interests=("guns",)), OFFERED) == Rejection("age-band-not-supported")
    assert Household("h").add_child(bad, OFFERED) == Rejection("no-guardian")


def test_a_profile_is_updated_in_place_and_only_when_valid() -> None:
    household = Household("h", (guardian(),), (profile(1), profile(2)))
    changed = profile(2, band=6, interests=("music",))
    updated = household.update_child(changed, OFFERED)
    assert updated.children == (profile(1), changed)
    assert household.update_child(profile(3), OFFERED) == Rejection("unknown-child")
    assert household.update_child(profile(2, band=2), OFFERED) == Rejection("age-band-not-supported")
    assert household.update_child(profile(2, interests=("guns",)), OFFERED) == Rejection("interest-not-offered")


def test_a_child_is_removed_by_its_id() -> None:
    household = Household("h", (guardian(),), (profile(1), profile(2)))
    assert household.remove_child("child-synthetic-1").children == (profile(2),)
    assert household.remove_child("child-synthetic-3") == Rejection("unknown-child")


def test_every_guardian_of_a_household_acts_for_every_child_of_it() -> None:
    household = Household("h", (guardian(1), guardian(2)), (profile(1), profile(2)))
    scope = household.scope_of("guardian-synthetic-2")
    assert scope == GuardianScope("guardian-synthetic-2", frozenset({"child-synthetic-1", "child-synthetic-2"}))
    assert household.scope_of("guardian-synthetic-9") == Rejection("unknown-guardian")
    assert Household("h", (guardian(1),)).scope_of("guardian-synthetic-1").child_ids == frozenset()


def test_lookups() -> None:
    household = Household("h", (guardian(1), guardian(2)), (profile(1), profile(2)))
    assert household.guardian("guardian-synthetic-2") == guardian(2) and household.guardian("x") is None
    assert household.child("child-synthetic-1") == profile(1) and household.child("x") is None


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Guardian("has space", "sms", GuardianContact("a@b.example")), "a guardian id is a short identifier"),
        (lambda: Guardian("g", "has space", GuardianContact("a@b.example")), "a channel is a short identifier"),
        (lambda: Guardian("g", "sms", "a@b.example"), "a guardian has a contact"),
        (lambda: ChildProfile("has space", Nickname("kid"), 5, Interests(())), "a child id is a short identifier"),
        (lambda: ChildProfile("c", "kid", 5, Interests(())), "a child has a nickname"),
        (lambda: ChildProfile("c", Nickname("kid"), True, Interests(())), "an age band is a whole number"),
        (lambda: ChildProfile("c", Nickname("kid"), 5.0, Interests(())), "an age band is a whole number"),
        (lambda: ChildProfile("c", Nickname("kid"), 5, ("animals",)), "a child has interests, possibly none"),
        (lambda: Household("has space"), "a household id is a short identifier"),
        (lambda: Household("h", (guardian(1), guardian(1))), "a guardian is in a household once"),
        (lambda: Household("h", (), (profile(1), profile(1))), "a child is in a household once"),
    ],
)
def test_a_malformed_household_part_cannot_be_built(build, message: str) -> None:
    import re

    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_a_profile_never_shows_a_nickname_or_a_contact_in_its_repr() -> None:
    household = Household("h", (guardian(1),), (profile(1),))
    shown = repr(household)
    assert "kid1" not in shown and "guardian1@synthetic.example" not in shown
