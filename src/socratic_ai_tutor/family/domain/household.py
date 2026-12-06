"""`Household`: an account's guardians and learners, and the rules of its shape (specs/004-family FR-FAM-1, FR-FAM-14; FAM-D1,
FAM-D34, FAM-D36; data-model.md section 2).

A learner profile holds a nickname, a declared age band, a declared jurisdiction and a time zone, and an adult's own contact;
no birth date, surname, photo, school, location or interest. An account is one of two shapes. A minor's account has at least one
guardian and holds minors only; an adult's account holds the adult alone and has no guardian. The band and the jurisdiction are
written at enrolment and never change (FAM-D36). Guardianship is the only thing that lets a person act for a minor, and it is
issued as a `GuardianScope` that every later call is made under. Pure: the methods return the new household or a `Rejection`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from socratic_ai_tutor.shared.ids import GuardianId, LearnerId, require_id
from socratic_ai_tutor.shared.learnerdata import GuardianContact, LearnerValue, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope

from .band import AgeBand

_JURISDICTION = re.compile(r"[A-Z]{2}(?:-[A-Z0-9]{1,3})?")
_TIME_ZONE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}")


class Jurisdiction(LearnerValue):
    """The country (with the subdivision where the law differs inside it) that a learner declares: ISO 3166-1, optionally
    ISO 3166-2. Declared and never verified (A4); admitted only by the deployment's configuration (FAM-D34)."""

    __slots__ = ()
    _what = "a jurisdiction"

    def _check(self, value: Any) -> None:
        if not isinstance(value, str) or _JURISDICTION.fullmatch(value) is None:
            raise ValueError("a jurisdiction is an ISO 3166 country code, with an optional subdivision")


class TimeZone(LearnerValue):
    """An IANA zone name, as declared; it gives the learner's local day (FAM-D37). That the name is a zone that exists is the
    application's check (it reads the zone database); the shape is the domain's."""

    __slots__ = ()
    _what = "a time zone"

    def _check(self, value: Any) -> None:
        if not isinstance(value, str) or len(value) > 64 or _TIME_ZONE.fullmatch(value) is None:
            raise ValueError("a time zone is an IANA zone name")


DEFAULT_TIME_ZONE = TimeZone("UTC")  # when none is given (FAM-D37)


@dataclass(frozen=True)
class Guardian:
    guardian_id: str
    channel: str  # how a notice reaches them: the name of a notification channel (SAF-Q4)
    contact: GuardianContact

    def __post_init__(self) -> None:
        require_id(self.guardian_id, "a guardian id")
        require_id(self.channel, "a channel")
        if not isinstance(self.contact, GuardianContact):
            raise ValueError("a guardian has a contact")


@dataclass(frozen=True)
class Contact:
    """An adult learner's own notice channel and address (FAM-D1): personal data, never in a log line."""

    channel: str
    address: GuardianContact

    def __post_init__(self) -> None:
        require_id(self.channel, "a channel")
        if not isinstance(self.address, GuardianContact):
            raise ValueError("a contact is a guarded text")


@dataclass(frozen=True)
class LearnerProfile:
    learner_id: str
    nickname: Nickname
    band: AgeBand
    jurisdiction: Jurisdiction
    time_zone: TimeZone
    contact: Contact | None = None  # an adult's own; a minor has none

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        if not isinstance(self.nickname, Nickname):
            raise ValueError("a learner has a nickname")
        if not isinstance(self.band, AgeBand):
            raise ValueError("a learner has an age band")
        if not isinstance(self.jurisdiction, Jurisdiction):
            raise ValueError("a learner has a jurisdiction")
        if not isinstance(self.time_zone, TimeZone):
            raise ValueError("a learner has a time zone")
        if self.contact is not None and not isinstance(self.contact, Contact):
            raise ValueError("a learner's contact is a contact or none")
        if self.band is AgeBand.ADULT and self.contact is None:
            raise ValueError("an adult learner has a contact of their own")
        if self.band is AgeBand.MINOR and self.contact is not None:
            raise ValueError("a minor has no contact")


@dataclass(frozen=True)
class Household:
    household_id: str
    guardians: tuple[Guardian, ...] = ()
    learners: tuple[LearnerProfile, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.household_id, "a household id")
        if len({g.guardian_id for g in self.guardians}) != len(self.guardians):
            raise ValueError("a guardian is in a household once")
        if len({c.learner_id for c in self.learners}) != len(self.learners):
            raise ValueError("a learner is in a household once")
        if any(c.band is AgeBand.ADULT for c in self.learners) and (self.guardians or len(self.learners) != 1):
            raise ValueError("an adult's account holds the adult alone")
        if self.learners and not self.guardians and not self.is_adult_account:
            raise ValueError("a minor's account has a guardian")

    @staticmethod
    def for_adult(household_id: str, profile: LearnerProfile) -> Household | Rejection:
        """An adult's account (FAM-D36): the adult alone, and no guardian."""
        if profile.band is not AgeBand.ADULT:
            return Rejection("not-an-adult")
        return Household(household_id, (), (profile,))

    @property
    def is_adult_account(self) -> bool:
        return any(c.band is AgeBand.ADULT for c in self.learners)

    def guardian(self, guardian_id: str) -> Guardian | None:
        return next((g for g in self.guardians if g.guardian_id == guardian_id), None)

    def learner(self, learner_id: str) -> LearnerProfile | None:
        return next((c for c in self.learners if c.learner_id == learner_id), None)

    def add_guardian(self, guardian: Guardian) -> Household | Rejection:
        if self.is_adult_account:
            return Rejection("adult-account")
        if self.guardian(guardian.guardian_id) is not None:
            return Rejection("guardian-exists")
        return replace(self, guardians=(*self.guardians, guardian))

    def add_learner(self, profile: LearnerProfile) -> Household | Rejection:
        if self.is_adult_account:
            return Rejection("adult-account")
        if profile.band is not AgeBand.MINOR:
            return Rejection("not-a-minor")
        if not self.guardians:
            return Rejection("no-guardian")
        if self.learner(profile.learner_id) is not None:
            return Rejection("learner-exists")
        return replace(self, learners=(*self.learners, profile))

    def update_learner(self, profile: LearnerProfile) -> Household | Rejection:
        """A learner's nickname, time zone and (an adult's) contact change; the band and the jurisdiction never do (FAM-D36)."""
        current = self.learner(profile.learner_id)
        if current is None:
            return Rejection("unknown-learner")
        if profile.band is not current.band:
            return Rejection("band-is-fixed")
        if profile.jurisdiction != current.jurisdiction:
            return Rejection("jurisdiction-is-fixed")
        return replace(self, learners=tuple(profile if c.learner_id == profile.learner_id else c for c in self.learners))

    def remove_learner(self, learner_id: str) -> Household | Rejection:
        if self.learner(learner_id) is None:
            return Rejection("unknown-learner")
        return replace(self, learners=tuple(c for c in self.learners if c.learner_id != learner_id))

    def remove_guardian(self, guardian_id: str) -> Household | Rejection:
        """A minor's account keeps at least one guardian (FR-FAM-14): the last one is not removed while a learner depends on them."""
        if self.guardian(guardian_id) is None:
            return Rejection("unknown-guardian")
        if self.learners and len(self.guardians) == 1:
            return Rejection("last-guardian")
        return replace(self, guardians=tuple(g for g in self.guardians if g.guardian_id != guardian_id))

    def scope_of(self, guardian_id: str) -> GuardianScope | Rejection:
        """Every guardian of a household acts for every minor of it; an adult's account has no guardian."""
        if self.guardian(guardian_id) is None:
            return Rejection("unknown-guardian")
        return GuardianScope(GuardianId(guardian_id), frozenset(LearnerId(c.learner_id) for c in self.learners))
