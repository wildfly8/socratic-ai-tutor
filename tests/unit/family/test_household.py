"""`Household`: an account's guardians and learners and the rules of its shape (FR-FAM-1, FR-FAM-14; FAM-D1, FAM-D34, FAM-D36)."""

from __future__ import annotations

import re

import pytest

from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import (
    DEFAULT_TIME_ZONE,
    Contact,
    Guardian,
    Household,
    Jurisdiction,
    LearnerProfile,
    TimeZone,
)
from socratic_ai_tutor.shared.learnerdata import GuardianContact, LearnerDataError, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope


def guardian(number: int = 1, channel: str = "sms") -> Guardian:
    return Guardian(f"guardian-synthetic-{number}", channel, GuardianContact(f"guardian{number}@synthetic.example"))


def minor(number: int = 1, *, jurisdiction: str = "XA", zone: str = "UTC") -> LearnerProfile:
    return LearnerProfile(f"learner-synthetic-{number}", Nickname(f"teen{number}"), AgeBand.MINOR, Jurisdiction(jurisdiction),
                          TimeZone(zone))


def adult(number: int = 1, *, jurisdiction: str = "XA", zone: str = "UTC") -> LearnerProfile:
    return LearnerProfile(f"learner-synthetic-{number}", Nickname(f"adult{number}"), AgeBand.ADULT, Jurisdiction(jurisdiction),
                          TimeZone(zone), Contact("email", GuardianContact(f"adult{number}@synthetic.example")))


def guardians_account(*, guardians: int = 1, learners: int = 0) -> Household:
    return Household("household-synthetic-1", tuple(guardian(n) for n in range(1, guardians + 1)),
                     tuple(minor(n) for n in range(1, learners + 1)))


# --- the values -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["XA", "US", "KR", "DE", "US-CA", "GB-SCT", "CA-ON", "XB-1A"])
def test_a_jurisdiction_is_a_country_code_with_an_optional_subdivision(code: str) -> None:
    assert Jurisdiction(code).reveal() == code


@pytest.mark.parametrize("code", ["", "x", "xa", "USA", "U1", "US-", "US-california", "US-CA-1", " US", "US ", "US\n", "11", "US_CA"])
def test_anything_else_is_not_a_jurisdiction(code: str) -> None:
    with pytest.raises(ValueError, match="^a jurisdiction is an ISO 3166 country code, with an optional subdivision$"):
        Jurisdiction(code)


@pytest.mark.parametrize("name", ["UTC", "America/Los_Angeles", "Asia/Seoul", "America/Argentina/Buenos_Aires", "Etc/GMT+5", "Europe/Berlin"])
def test_a_time_zone_is_an_iana_name(name: str) -> None:
    assert TimeZone(name).reveal() == name


@pytest.mark.parametrize("name", ["", " UTC", "UTC ", "../etc/passwd", "a/b/c/d", "/UTC", "UTC/", "9UTC", "Mars Base/One", "a" * 65, "UTC\n"])
def test_anything_else_is_not_a_time_zone(name: str) -> None:
    with pytest.raises(ValueError, match="^a time zone is an IANA zone name$"):
        TimeZone(name)


def test_the_default_time_zone_is_utc_and_the_values_never_become_text() -> None:
    assert TimeZone("UTC") == DEFAULT_TIME_ZONE
    for value in (Jurisdiction("US-CA"), TimeZone("America/Los_Angeles")):
        with pytest.raises(LearnerDataError):
            str(value)
        assert "US" not in repr(value) and "America" not in repr(value)


def test_a_non_text_is_not_a_jurisdiction_or_a_time_zone() -> None:
    for kind, message in ((Jurisdiction, "a jurisdiction is an ISO 3166 country code, with an optional subdivision"),
                          (TimeZone, "a time zone is an IANA zone name")):
        with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
            kind(None)  # type: ignore[arg-type]


# --- the profile ------------------------------------------------------------------------------------------------------------


def test_a_minor_has_no_contact_and_an_adult_has_their_own() -> None:
    assert minor().contact is None
    assert adult().contact == Contact("email", GuardianContact("adult1@synthetic.example"))
    with pytest.raises(ValueError, match="^an adult learner has a contact of their own$"):
        LearnerProfile("c", Nickname("a"), AgeBand.ADULT, Jurisdiction("XA"), TimeZone("UTC"))
    with pytest.raises(ValueError, match="^a minor has no contact$"):
        LearnerProfile("c", Nickname("a"), AgeBand.MINOR, Jurisdiction("XA"), TimeZone("UTC"),
                       Contact("email", GuardianContact("a@b.example")))


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Guardian("has space", "sms", GuardianContact("a@b.example")), "a guardian id is a short identifier"),
        (lambda: Guardian("g", "has space", GuardianContact("a@b.example")), "a channel is a short identifier"),
        (lambda: Guardian("g", "sms", "a@b.example"), "a guardian has a contact"),
        (lambda: Contact("has space", GuardianContact("a@b.example")), "a channel is a short identifier"),
        (lambda: Contact("sms", "a@b.example"), "a contact is a guarded text"),
        (lambda: LearnerProfile("has space", Nickname("kid"), AgeBand.MINOR, Jurisdiction("XA"), TimeZone("UTC")),
         "a learner id is a short identifier"),
        (lambda: LearnerProfile("c", "kid", AgeBand.MINOR, Jurisdiction("XA"), TimeZone("UTC")), "a learner has a nickname"),
        (lambda: LearnerProfile("c", Nickname("kid"), 5, Jurisdiction("XA"), TimeZone("UTC")), "a learner has an age band"),
        (lambda: LearnerProfile("c", Nickname("kid"), "minor", Jurisdiction("XA"), TimeZone("UTC")), "a learner has an age band"),
        (lambda: LearnerProfile("c", Nickname("kid"), AgeBand.MINOR, "XA", TimeZone("UTC")), "a learner has a jurisdiction"),
        (lambda: LearnerProfile("c", Nickname("kid"), AgeBand.MINOR, Jurisdiction("XA"), "UTC"), "a learner has a time zone"),
        (lambda: LearnerProfile("c", Nickname("kid"), AgeBand.MINOR, Jurisdiction("XA"), TimeZone("UTC"), "a@b.example"),
         "a learner's contact is a contact or none"),
        (lambda: Household("has space"), "a household id is a short identifier"),
        (lambda: Household("h", (guardian(1), guardian(1))), "a guardian is in a household once"),
        (lambda: Household("h", (guardian(1),), (minor(1), minor(1))), "a learner is in a household once"),
        (lambda: Household("h", (), (minor(1),)), "a minor's account has a guardian"),
        (lambda: Household("h", (guardian(1),), (adult(1),)), "an adult's account holds the adult alone"),
        (lambda: Household("h", (), (adult(1), adult(2))), "an adult's account holds the adult alone"),
        (lambda: Household("h", (guardian(1),), (minor(1), adult(2))), "an adult's account holds the adult alone"),
    ],
)
def test_a_malformed_part_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


# --- the rules of the account (FR-FAM-14, FAM-D36) ---------------------------------------------------------------------------


def test_a_guardian_is_added_once() -> None:
    household = Household("household-synthetic-1").add_guardian(guardian(1))
    assert household.guardians == (guardian(1),)
    assert household.add_guardian(guardian(2)).guardians == (guardian(1), guardian(2))
    assert household.add_guardian(guardian(1, "email")) == Rejection("guardian-exists")


def test_a_minor_needs_a_guardian_and_is_added_once() -> None:
    assert Household("h").add_learner(minor(1)) == Rejection("no-guardian")
    household = Household("h", (guardian(1),)).add_learner(minor(1))
    assert household.learners == (minor(1),)
    assert household.add_learner(minor(2)).learners == (minor(1), minor(2))
    assert household.add_learner(minor(1, jurisdiction="XB")) == Rejection("learner-exists")


def test_an_account_with_guardians_takes_minors_only() -> None:
    assert Household("h", (guardian(1),)).add_learner(adult(1)) == Rejection("not-a-minor")
    assert Household("h").add_learner(adult(1)) == Rejection("not-a-minor")  # before the missing guardian


def test_an_adult_account_is_one_adult_and_nothing_else() -> None:
    account = Household.for_adult("household-synthetic-9", adult(1))
    assert isinstance(account, Household)
    assert (account.household_id, account.guardians, account.learners) == ("household-synthetic-9", (), (adult(1),))
    assert account.add_guardian(guardian(1)) == Rejection("adult-account")
    assert account.add_learner(minor(2)) == Rejection("adult-account")
    assert account.add_learner(adult(2)) == Rejection("adult-account")
    assert account.scope_of("guardian-synthetic-1") == Rejection("unknown-guardian")
    assert Household.for_adult("h", minor(1)) == Rejection("not-an-adult")


def test_the_checks_come_in_order() -> None:
    account = Household("h", (guardian(1),), (minor(1),))
    assert account.add_learner(minor(1)) == Rejection("learner-exists")
    assert Household.for_adult("h", adult(1)).add_learner(adult(1)) == Rejection("adult-account")  # before the duplicate


def test_the_band_and_the_jurisdiction_of_a_learner_never_change() -> None:
    account = Household("h", (guardian(),), (minor(1), minor(2)))
    renamed = LearnerProfile("learner-synthetic-2", Nickname("new"), AgeBand.MINOR, Jurisdiction("XA"), TimeZone("Asia/Seoul"))
    updated = account.update_learner(renamed)
    assert updated.learners == (minor(1), renamed)
    older = LearnerProfile("learner-synthetic-2", Nickname("new"), AgeBand.ADULT, Jurisdiction("XA"), TimeZone("UTC"),
                           Contact("email", GuardianContact("a@b.example")))
    assert account.update_learner(older) == Rejection("band-is-fixed")
    moved = LearnerProfile("learner-synthetic-2", Nickname("new"), AgeBand.MINOR, Jurisdiction("XB"), TimeZone("UTC"))
    assert account.update_learner(moved) == Rejection("jurisdiction-is-fixed")
    assert account.update_learner(minor(3)) == Rejection("unknown-learner")


def test_an_adult_may_change_their_nickname_their_zone_and_their_contact() -> None:
    account = Household.for_adult("h", adult(1))
    changed = LearnerProfile("learner-synthetic-1", Nickname("other"), AgeBand.ADULT, Jurisdiction("XA"), TimeZone("Europe/Berlin"),
                             Contact("sms", GuardianContact("+10000000000")))
    assert account.update_learner(changed).learners == (changed,)
    assert account.update_learner(adult(1, jurisdiction="XB")) == Rejection("jurisdiction-is-fixed")
    assert account.update_learner(minor(1)) == Rejection("band-is-fixed")


def test_the_band_is_checked_before_the_jurisdiction() -> None:
    account = Household("h", (guardian(),), (minor(1),))
    both = LearnerProfile("learner-synthetic-1", Nickname("n"), AgeBand.ADULT, Jurisdiction("XB"), TimeZone("UTC"),
                          Contact("sms", GuardianContact("a@b.example")))
    assert account.update_learner(both) == Rejection("band-is-fixed")


def test_a_learner_is_removed_by_its_id() -> None:
    account = Household("h", (guardian(),), (minor(1), minor(2)))
    assert account.remove_learner("learner-synthetic-1").learners == (minor(2),)
    assert account.remove_learner("learner-synthetic-3") == Rejection("unknown-learner")
    assert Household.for_adult("h", adult(1)).remove_learner("learner-synthetic-1").learners == ()


def test_the_last_guardian_of_a_minors_account_is_never_removed() -> None:
    account = Household("h", (guardian(1), guardian(2)), (minor(1),))
    assert account.remove_guardian("guardian-synthetic-1").guardians == (guardian(2),)
    assert account.remove_guardian("guardian-synthetic-1").remove_guardian("guardian-synthetic-2") == Rejection("last-guardian")
    assert account.remove_guardian("guardian-synthetic-9") == Rejection("unknown-guardian")
    assert Household("h", (guardian(1),)).remove_guardian("guardian-synthetic-1").guardians == ()  # no learner depends on them


def test_every_guardian_of_a_household_acts_for_every_minor_of_it() -> None:
    account = guardians_account(guardians=2, learners=2)
    scope = account.scope_of("guardian-synthetic-2")
    assert scope == GuardianScope("guardian-synthetic-2", frozenset({"learner-synthetic-1", "learner-synthetic-2"}))
    assert account.scope_of("guardian-synthetic-9") == Rejection("unknown-guardian")
    assert guardians_account().scope_of("guardian-synthetic-1").learner_ids == frozenset()


def test_lookups() -> None:
    account = guardians_account(guardians=2, learners=2)
    assert account.guardian("guardian-synthetic-2") == guardian(2) and account.guardian("x") is None
    assert account.learner("learner-synthetic-1") == minor(1) and account.learner("x") is None
    assert account.is_adult_account is False
    assert Household.for_adult("h", adult(1)).is_adult_account is True
    assert guardians_account().is_adult_account is False


def test_a_household_never_shows_a_nickname_or_a_contact_in_its_repr() -> None:
    shown = repr(Household("h", (guardian(1),), (minor(1),))) + repr(Household.for_adult("h", adult(1)))
    for secret in ("teen1", "adult1", "guardian1@synthetic.example", "adult1@synthetic.example"):
        assert secret not in shown
