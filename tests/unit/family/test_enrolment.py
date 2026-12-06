"""Enrolment: the declarations, what a deployment admits (closed by default), the refusal that stores and logs nothing, and the accounts
it opens (FR-FAM-11; FAM-D34, FAM-D36, FAM-D37). Synthetic declarations only."""

from __future__ import annotations

import logging

import pytest

from socratic_ai_tutor.family.application.enrolment import (
    CLOSED,
    Admission,
    Declared,
    EnrolmentPolicy,
    EnrolmentService,
    zone_exists,
)
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, Jurisdiction, LearnerProfile, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import LearnerGate
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from tests.fixtures.family.world import World

BOTH = frozenset({AgeBand.MINOR, AgeBand.ADULT})
OPEN = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("US-CA", "review-synthetic-2"), Admission("GB", "review-synthetic-3")))
CONTACT = Contact("email", GuardianContact("adult@synthetic.example"))


def enrolment(world: World, policy: EnrolmentPolicy = OPEN) -> EnrolmentService:
    return EnrolmentService(world.household, policy)


def nothing_stored(world: World) -> bool:
    """No gate, no household and no id was ever drawn: the refusal left no trace in the storage."""
    with world.db.begin(0) as tx:
        no_gate = world.gate_rows.learner_ids(tx) == ()
    return no_gate and world.ids.new() == "id-1"


# --- closed by default -------------------------------------------------------------------------------------------------------


def test_a_deployment_admits_nothing_until_its_configuration_says_so() -> None:
    world = World()
    service = EnrolmentService(world.household)  # no policy given: the closed one
    assert service.policy is CLOSED and CLOSED.is_closed and EnrolmentPolicy().is_closed
    for band in ("minor", "adult"):
        assert service.declare(band, "US") == Refused("band-not-admitted")
    assert service.enrol_adult("adult", "US", None, Nickname("sam"), CONTACT) == Refused("band-not-admitted")
    assert nothing_stored(world)


def test_a_band_without_a_jurisdiction_and_a_jurisdiction_without_a_band_admit_nothing() -> None:
    world = World()
    bands_only = EnrolmentPolicy(BOTH)
    jurisdictions_only = EnrolmentPolicy(frozenset(), (Admission("US", "review-synthetic-1"),))
    assert bands_only.is_closed and jurisdictions_only.is_closed
    assert enrolment(world, bands_only).declare("adult", "US") == Refused("jurisdiction-not-admitted")
    assert enrolment(world, jurisdictions_only).declare("adult", "US") == Refused("band-not-admitted")


def test_each_band_is_admitted_on_its_own() -> None:
    world = World()
    adults_only = EnrolmentPolicy(frozenset({AgeBand.ADULT}), (Admission("US", "review-synthetic-1"),))
    assert enrolment(world, adults_only).declare("minor", "US") == Refused("band-not-admitted")
    assert isinstance(enrolment(world, adults_only).declare("adult", "US"), Declared)


def test_a_jurisdiction_is_admitted_by_name_and_a_subdivision_is_not_admitted_through_its_country() -> None:
    world = World()
    service = enrolment(world)
    assert isinstance(service.declare("adult", "US"), Declared) and isinstance(service.declare("adult", "US-CA"), Declared)
    assert service.declare("adult", "US-NY") == Refused("jurisdiction-not-admitted")  # its law may differ: it is admitted by name
    only_california = enrolment(world, EnrolmentPolicy(BOTH, (Admission("US-CA", "review-synthetic-2"),)))
    assert only_california.declare("adult", "US") == Refused("jurisdiction-not-admitted")
    assert service.declare("adult", "DE") == Refused("jurisdiction-not-admitted")


# --- the declarations --------------------------------------------------------------------------------------------------------


def test_an_age_under_thirteen_is_refused_and_nothing_is_stored_or_logged(caplog: pytest.LogCaptureFixture) -> None:
    world = World()
    service = enrolment(world)
    with caplog.at_level(logging.DEBUG):
        assert service.declare("under-13", "US") == Refused("age-under-13")
        assert service.enrol_adult("under-13", "US", "UTC", Nickname("kiki"), CONTACT) == Refused("age-under-13")
        assert service.enrol_household(GuardianContact("mum@synthetic.example"), "email", "under-13", "US", "UTC",
                                       Nickname("kiki")) == Refused("age-under-13")
    assert caplog.records == [] and nothing_stored(world)


def test_an_age_under_thirteen_is_refused_whatever_else_is_declared() -> None:
    world = World()
    service = enrolment(world, CLOSED)  # even where nothing is admitted the answer names the age, not the closed door
    assert service.declare("under-13", "ZZ", "not a zone") == Refused("age-under-13")


@pytest.mark.parametrize("declared", ["teen", "child", "13-17", "18-plus", "", " adult", "ADULT", 18, 13, None, True, ["adult"]])
def test_a_declaration_that_is_not_one_of_the_two_bands_is_refused_and_is_not_a_birth_date(declared: object) -> None:
    world = World()
    assert enrolment(world).declare(declared, "US") == Refused("age-band-not-supported")
    assert nothing_stored(world)


@pytest.mark.parametrize("jurisdiction", ["", "us", "USA", "U", "US-", "US-ca", "US CA", "5", 5, None, b"US", ["US"]])
def test_a_jurisdiction_that_is_not_an_iso_code_is_refused(jurisdiction: object) -> None:
    assert enrolment(World()).declare("adult", jurisdiction) == Refused("jurisdiction-invalid")


def test_a_time_zone_is_one_that_exists_and_none_declared_is_utc() -> None:
    service = enrolment(World())
    declared = service.declare("adult", "GB", "Europe/London")
    assert isinstance(declared, Declared) and declared.time_zone == TimeZone("Europe/London") and declared.band is AgeBand.ADULT
    assert declared.jurisdiction == Jurisdiction("GB")
    for none in (None, "UTC"):
        utc = service.declare("adult", "GB", none)
        assert isinstance(utc, Declared) and utc.time_zone == TimeZone("UTC")


@pytest.mark.parametrize("zone", ["Mars/Olympus", "Europe/Nowhere", "has space", "../etc/passwd", "", "a/b/c/d", 5, ["UTC"]])
def test_a_time_zone_that_does_not_exist_or_is_not_a_name_is_refused(zone: object) -> None:
    assert enrolment(World()).declare("adult", "GB", zone) == Refused("time-zone-invalid")


def test_the_check_of_a_zone_reads_the_time_zone_database_and_utc_is_always_a_zone() -> None:
    assert zone_exists("UTC") and zone_exists("Asia/Tokyo") and zone_exists("America/Los_Angeles")
    assert not zone_exists("Mars/Olympus") and not zone_exists("../etc/passwd") and not zone_exists("")
    unknown = EnrolmentService(World().household, OPEN, zone_known=lambda name: False)
    assert unknown.declare("adult", "GB", "Europe/London") == Refused("time-zone-invalid")
    assert isinstance(unknown.declare("adult", "GB", None), Declared) is False  # the injected check is asked for UTC as well


# --- the accounts it opens ---------------------------------------------------------------------------------------------------


def test_an_adult_enrols_into_an_account_of_their_own_with_the_zone_they_declared(caplog: pytest.LogCaptureFixture) -> None:
    world = World()
    with caplog.at_level(logging.DEBUG):
        profile = enrolment(world).enrol_adult("adult", "GB", "Europe/London", Nickname("sam"), CONTACT)
    assert isinstance(profile, LearnerProfile) and profile.band is AgeBand.ADULT and profile.contact == CONTACT
    assert (profile.jurisdiction, profile.time_zone) == (Jurisdiction("GB"), TimeZone("Europe/London"))
    assert world.gate(profile.learner_id) == LearnerGate.new(profile.learner_id, AgeBand.ADULT)
    assert world.household.own_profile(world.household.learner_scope(profile.learner_id)) == profile
    assert caplog.records == []


def test_a_minor_cannot_open_an_account_of_their_own() -> None:
    world = World()
    assert enrolment(world).enrol_adult("minor", "US", "UTC", Nickname("kiki"), CONTACT) == Refused("guardian-required")
    assert nothing_stored(world)


def test_a_minor_enrols_with_the_guardian_who_declares_them_and_both_are_stored_only_when_the_declaration_is_accepted() -> None:
    world = World()
    service = enrolment(world)
    refused = service.enrol_household(GuardianContact("mum@synthetic.example"), "email", "minor", "DE", "UTC", Nickname("kiki"))
    assert refused == Refused("jurisdiction-not-admitted") and nothing_stored(world)  # not even the guardian's contact was kept
    outcome = service.enrol_household(GuardianContact("mum@synthetic.example"), "email", "minor", "US-CA", "America/Los_Angeles",
                                      Nickname("kiki"))
    assert not isinstance(outcome, Refused)
    household, profile = outcome
    assert profile.band is AgeBand.MINOR and profile.contact is None and [c.learner_id for c in household.learners] == [profile.learner_id]
    assert len(household.guardians) == 1 and household.guardians[0].channel == "email"
    assert world.gate(profile.learner_id) == LearnerGate.new(profile.learner_id, AgeBand.MINOR)
    scope = world.household.guardian_scope(household.guardians[0].guardian_id)
    assert world.household.learner(scope, profile.learner_id) == profile


def test_a_minor_is_added_to_a_household_that_has_a_guardian_and_an_adult_is_not() -> None:
    world = World()
    service = enrolment(world)
    household = world.household.create_household(GuardianContact("mum@synthetic.example"), "sms")
    scope = world.household.guardian_scope(household.guardians[0].guardian_id)
    assert service.enrol_minor(scope, "adult", "US", "UTC", Nickname("sam")) == Refused("not-a-minor")
    assert service.enrol_minor(scope, "under-13", "US", "UTC", Nickname("kiki")) == Refused("age-under-13")
    assert service.enrol_minor(scope, "minor", "DE", "UTC", Nickname("kiki")) == Refused("jurisdiction-not-admitted")
    added = service.enrol_minor(scope, "minor", "US", "Asia/Tokyo", Nickname("kiki"))
    assert isinstance(added, LearnerProfile) and added.time_zone == TimeZone("Asia/Tokyo")
    assert world.household.guardian_scope(scope.guardian_id).learner_ids == frozenset({added.learner_id})  # only the accepted one
    household_in_scope = enrolment(world).enrol_household(GuardianContact("dad@synthetic.example"), "sms", "adult", "US", "UTC",
                                                          Nickname("sam"))
    assert household_in_scope == Refused("not-a-minor")


# --- what a production profile refuses ---------------------------------------------------------------------------------------


def test_an_admission_names_the_record_of_its_legal_review_and_a_production_profile_refuses_one_that_names_none() -> None:
    assert OPEN.problems() == ()
    missing = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("GB"), Admission("DE", "   ")))
    assert missing.problems() == ("jurisdiction-without-review:GB", "jurisdiction-without-review:DE")
    twice = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("US", "review-synthetic-2")))
    assert twice.problems() == ("jurisdiction-listed-twice:US",)
    assert CLOSED.problems() == ()  # nothing admitted, nothing to refuse: the closed policy is what a production profile starts from


@pytest.mark.parametrize("name", ["us", "USA", "", "U1", "US-"])
def test_an_admission_for_something_that_is_not_a_jurisdiction_is_refused_where_the_configuration_is_read(name: str) -> None:
    with pytest.raises(ValueError, match="jurisdiction"):
        Admission(name, "review-synthetic-1")
