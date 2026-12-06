"""Enrolment: what a person declares when they open an account, and what a deployment admits (specs/004-family FR-FAM-11,
FR-FAM-14; FAM-D34, FAM-D36, FAM-D37).

A learner declares an age band (`minor`, 13 to 17, or `adult`, 18 and over; `under-13` is what a younger person declares), a
jurisdiction and a time zone, never a birth date. None of it is verified (A4). What a deployment admits is **configuration, closed by
default** (`EnrolmentPolicy`): no band and no jurisdiction is admitted until the deployment's configuration lists it, and each admitted
jurisdiction names the record of its legal review (FAM-Q3), so that the review cannot be forgotten: a production profile refuses to start
with an admission that names none (`EnrolmentPolicy.problems`, read by the portal's `configuration_problems`). Nothing in this module
admits anything; the policy is handed in.

A declaration that is refused creates nothing: no profile, no gate, no household, no contact and no log line (FAM-D34). This module
logs nothing at all, so no line can name the person. The checks run before anything is written, in this order: an age under 13, a
declaration that is not a band, a band that is not admitted, a jurisdiction that is not well formed or not admitted (a subdivision is
admitted by name and not through its country: its law may differ), a time zone that does not exist. A declared time zone is the one the
learner's day is counted in (FAM-D37); none declared is UTC.

The accounts are made through `HouseholdService`: an adult's own (no guardian), a minor's with its first guardian, and a minor added to a
household that has a guardian already.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from socratic_ai_tutor.family.application.household_service import HouseholdService
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.domain.band import AgeBand, declared_band
from socratic_ai_tutor.family.domain.household import DEFAULT_TIME_ZONE, Contact, Household, Jurisdiction, LearnerProfile, TimeZone
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope


@dataclass(frozen=True)
class Admission:
    """One jurisdiction that a deployment admits, with the record of its legal review (FAM-Q3, FAM-D34). `legal_review` is the id of that
    record, never its text; empty means the review has not been recorded, which a production profile refuses."""

    jurisdiction: str  # an ISO 3166 country code, with a subdivision where the law differs inside the country: "US", "US-CA"
    legal_review: str = ""

    def __post_init__(self) -> None:
        Jurisdiction(self.jurisdiction)  # the shape of a jurisdiction: a configuration that is not one fails where it is read


@dataclass(frozen=True)
class EnrolmentPolicy:
    """The bands and the jurisdictions that a deployment admits: closed by default (FAM-D34). Configuration, not decided here."""

    bands: frozenset[AgeBand] = frozenset()
    admissions: tuple[Admission, ...] = ()

    def admits_band(self, band: AgeBand) -> bool:
        return band in self.bands

    def admits_jurisdiction(self, jurisdiction: str) -> bool:
        return any(admission.jurisdiction == jurisdiction for admission in self.admissions)

    def problems(self) -> tuple[str, ...]:
        """What a production profile is refused for: an admitted jurisdiction that names no legal review, or one that is listed twice."""
        found = [f"jurisdiction-without-review:{a.jurisdiction}" for a in self.admissions if not a.legal_review.strip()]
        names = [admission.jurisdiction for admission in self.admissions]
        found += [f"jurisdiction-listed-twice:{name}" for name in sorted({n for n in names if names.count(n) > 1})]
        return tuple(found)

    @property
    def is_closed(self) -> bool:
        """Nothing is admitted: the default, and what a deployment is until its configuration says otherwise."""
        return not self.bands or not self.admissions


CLOSED = EnrolmentPolicy()  # the policy of a deployment whose configuration admits nothing


def zone_exists(name: str) -> bool:
    """Whether the name is a zone of the time zone database. `UTC` is the default of the product and is always a zone."""
    if name == "UTC":
        return True
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


@dataclass(frozen=True)
class Declared:
    """A declaration that enrolment accepts: a band that is admitted, a jurisdiction that is admitted and a zone that exists."""

    band: AgeBand
    jurisdiction: Jurisdiction
    time_zone: TimeZone


class EnrolmentService:
    def __init__(self, households: HouseholdService, policy: EnrolmentPolicy = CLOSED, *,
                 zone_known: Callable[[str], bool] = zone_exists) -> None:
        self._households = households
        self._policy = policy
        self._zone_known = zone_known

    @property
    def policy(self) -> EnrolmentPolicy:
        return self._policy

    def declare(self, age_band: object, jurisdiction: object, time_zone: object = None) -> Declared | Refused:
        """What a declaration means, or the refusal and nothing else: it writes nothing and logs nothing."""
        band = declared_band(age_band)
        if isinstance(band, Rejection):
            return Refused("age-under-13" if band.code == "age-under-13" else "age-band-not-supported")
        if not self._policy.admits_band(band):
            return Refused("band-not-admitted")
        try:
            place = Jurisdiction(jurisdiction)  # a value of any type is refused, not trusted
        except ValueError:
            return Refused("jurisdiction-invalid")
        if not self._policy.admits_jurisdiction(place.reveal()):
            return Refused("jurisdiction-not-admitted")
        zone = DEFAULT_TIME_ZONE if time_zone is None else time_zone
        try:
            declared_zone = zone if isinstance(zone, TimeZone) else TimeZone(zone)
        except ValueError:
            return Refused("time-zone-invalid")
        if not self._zone_known(declared_zone.reveal()):
            return Refused("time-zone-invalid")
        return Declared(band, place, declared_zone)

    def enrol_adult(self, age_band: object, jurisdiction: object, time_zone: object, nickname: Nickname,
                    contact: Contact) -> LearnerProfile | Refused:
        """An adult's own account: the adult alone and no guardian. A declaration of a minor is not an adult's account."""
        declared = self.declare(age_band, jurisdiction, time_zone)
        if isinstance(declared, Refused):
            return declared
        if declared.band is not AgeBand.ADULT:
            return Refused("guardian-required")  # a minor's account is a guardian's to open
        return self._households.open_adult_account(nickname, declared.jurisdiction, declared.time_zone, contact)

    def enrol_minor(self, scope: GuardianScope, age_band: object, jurisdiction: object, time_zone: object,
                    nickname: Nickname) -> LearnerProfile | Refused:
        """A minor in the household of a guardian that is known already."""
        declared = self.declare(age_band, jurisdiction, time_zone)
        if isinstance(declared, Refused):
            return declared
        if declared.band is not AgeBand.MINOR:
            return Refused("not-a-minor")
        return self._households.add_learner(scope, nickname, declared.jurisdiction, declared.time_zone)

    def enrol_household(self, guardian_contact: GuardianContact, channel: str, age_band: object, jurisdiction: object,
                        time_zone: object, nickname: Nickname) -> tuple[Household, LearnerProfile] | Refused:
        """A minor's account with its first guardian: the declaration is checked first, so that a refusal leaves not even the guardian's
        contact behind."""
        declared = self.declare(age_band, jurisdiction, time_zone)
        if isinstance(declared, Refused):
            return declared
        if declared.band is not AgeBand.MINOR:
            return Refused("not-a-minor")
        household = self._households.create_household(guardian_contact, channel)
        scope = self._households.guardian_scope(household.guardians[0].guardian_id)
        added = self._households.add_learner(scope, nickname, declared.jurisdiction, declared.time_zone)
        if isinstance(added, Refused):
            return added
        return Household(household.household_id, household.guardians, (added,)), added  # the household as it is now
