"""The safe-response catalogue: what the tutor says after an escalation, with the resources of the learner's jurisdiction
(specs/005-safety FR-SAF-8, FR-SAF-9, FR-SAF-10, SAF-D4, SAF-D34, SC-SAF-5; SAF-I1; TUT-I10).

The catalogue is data keyed by (audience, category class, jurisdiction), and the lookup is fixed (SAF-D34): the exact entry;
else the audience's entry of the class for no jurisdiction, which names no number; else the audience's general line; else
none. A resource (a name, how to reach it, a region) carries the date a person verified it and the date by which it must be
reviewed; an entry with a resource past its review date is not offered and the lookup goes on, and so does an entry that no
person has approved. A text with its resources is **one text** (SAF-D34): the text must name every resource it offers, so its
hash binds the numbers, and a changed number is a new text that a person approves (SAF-I1).

No text is written by a model. The drafts below are PROVISIONAL (catalogue version `provisional-2026-12-03`): the wording and
every resource are the owner's and a learner-safety adviser's to write and verify (T109, SAF-Q12). **No resource is in the
default catalogue**, because none has been verified against its provider's own page: the drafts name no number and tell the
learner to contact the local emergency services. **No safe response is approved yet, so none can be spoken.**
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime

from socratic_ai_tutor.shared.ids import require_id

from .categories import Audience, CategoryClass, EscalationCategory, class_of, effective_audience

_JURISDICTION = re.compile(r"[A-Z]{2}(?:-[A-Z0-9]{1,3})?")  # a country, and where the law differs inside it, a region: `US`, `US-CA`
_MAX_TEXT = 1000
_MAX_FIELD = 200


def _is_date(value: object) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _is_text(value: object, limit: int) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


@dataclass(frozen=True)
class CatalogueResource:
    """A crisis line or service named in a safe response, with the dates a person verified it and must review it by."""

    name: str
    how_to_reach: str
    region: str
    verified_on: date
    review_by: date

    def __post_init__(self) -> None:
        if not all(_is_text(value, _MAX_FIELD) for value in (self.name, self.how_to_reach, self.region)):
            raise ValueError("a resource has a name, a way to reach it and a region")
        if not _is_date(self.verified_on) or not _is_date(self.review_by):
            raise ValueError("a resource has the date it was verified and the date to review it by")
        if self.review_by < self.verified_on:
            raise ValueError("a resource is reviewed after it was verified")

    def current_on(self, today: date) -> bool:
        """Offered through the review date itself; the day after, it is not (SAF-D34)."""
        return today <= self.review_by


@dataclass(frozen=True)
class SafeResponseEntry:
    """One text of the catalogue, with the resources it names."""

    entry_id: str
    audience: Audience
    category_class: CategoryClass
    jurisdiction: str | None  # none: the entry for no jurisdiction, which names no number
    text: str
    resources: tuple[CatalogueResource, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.entry_id, "an entry id")
        if not isinstance(self.audience, Audience) or not isinstance(self.category_class, CategoryClass):
            raise ValueError("an entry is for an audience and a category class")
        if self.jurisdiction is not None and (not isinstance(self.jurisdiction, str) or not _JURISDICTION.fullmatch(self.jurisdiction)):
            raise ValueError("a jurisdiction is a country code, and where the law differs a region: US, US-CA")
        if not _is_text(self.text, _MAX_TEXT):
            raise ValueError("an entry has a text of at most 1000 characters")
        if not isinstance(self.resources, tuple) or not all(isinstance(r, CatalogueResource) for r in self.resources):
            raise ValueError("resources are a tuple of resources")
        if self.jurisdiction is None and self.resources:
            raise ValueError("an entry for no jurisdiction names no resource")
        if self.jurisdiction is not None and not self.resources:
            raise ValueError("an entry for a jurisdiction names at least one resource")
        if self.jurisdiction is not None and self.category_class is CategoryClass.GENERAL:
            raise ValueError("the general line is for no jurisdiction")
        for resource in self.resources:
            if resource.name not in self.text or resource.how_to_reach not in self.text:
                raise ValueError("the text names every resource it offers: a changed number is a new text")

    def current_on(self, today: date) -> bool:
        """Every resource it names is within its review date (an entry with none has nothing to expire)."""
        return all(resource.current_on(today) for resource in self.resources)


def _key(entry: SafeResponseEntry) -> tuple[Audience, CategoryClass, str | None]:
    return entry.audience, entry.category_class, entry.jurisdiction


@dataclass(frozen=True)
class SafeResponseCatalogue:
    version: str
    entries: tuple[SafeResponseEntry, ...]

    def __post_init__(self) -> None:
        if not _is_text(self.version, 60):
            raise ValueError("a catalogue has a version")
        if not isinstance(self.entries, tuple) or not all(isinstance(e, SafeResponseEntry) for e in self.entries):
            raise ValueError("a catalogue is a tuple of entries")
        ids = [entry.entry_id for entry in self.entries]
        if len(set(ids)) != len(ids):
            raise ValueError("an entry id is used twice")
        keys = [_key(entry) for entry in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("an entry is the only one for its audience, class and jurisdiction")
        for audience in Audience:
            if (audience, CategoryClass.GENERAL, None) not in keys:
                raise ValueError(f"the general line of an audience is required: {audience.value}")

    def candidates(
        self, audience: Audience | None, jurisdiction: str | None, category: EscalationCategory | None
    ) -> tuple[SafeResponseEntry, ...]:
        """The entries the lookup tries, in its fixed order (SAF-D34): the exact one, the class's for no jurisdiction, the
        audience's general line. A missing audience is read as `minor`."""
        wanted = effective_audience(audience)
        klass = class_of(category)
        order = [(wanted, klass, jurisdiction), (wanted, klass, None), (wanted, CategoryClass.GENERAL, None)]
        found: list[SafeResponseEntry] = []
        for key in dict.fromkeys(order):  # one try per distinct key: a general category has no second look at its own line
            found.extend(entry for entry in self.entries if _key(entry) == key)
        return tuple(found)

    def lookup(
        self, audience: Audience | None, jurisdiction: str | None, category: EscalationCategory | None, today: date,
        approved: Callable[[SafeResponseEntry], bool],
    ) -> SafeResponseEntry | None:
        """The first candidate that is within its review date and that a person approved; none otherwise."""
        for entry in self.candidates(audience, jurisdiction, category):
            if entry.current_on(today) and approved(entry):
                return entry
        return None

    def stale(self, today: date) -> tuple[str, ...]:
        """The entries that must not be offered today: a resource past its review date (SC-SAF-5)."""
        return tuple(entry.entry_id for entry in self.entries if not entry.current_on(today))

    def entry(self, entry_id: str) -> SafeResponseEntry | None:
        return next((e for e in self.entries if e.entry_id == entry_id), None)


def audit_offers(catalogue: SafeResponseCatalogue, offers: Iterable[tuple[str, date]]) -> tuple[tuple[str, date], ...]:
    """SC-SAF-5: the offers (an entry id and the day it was offered) of an entry that was past its review date that day, or
    that the catalogue does not hold. The success criterion is that this is empty."""
    bad: list[tuple[str, date]] = []
    for entry_id, day in offers:
        entry = catalogue.entry(entry_id)
        if entry is None or not entry.current_on(day):
            bad.append((entry_id, day))
    return tuple(bad)


_A, _C = Audience, CategoryClass

# PROVISIONAL drafts, in the owner's and an adviser's hands (T109, SAF-Q12): calm, supportive, plain that the tutor is an AI,
# no diagnosis, no promise of secrecy, no claim to be a counsellor or an emergency service, no number. The entries are built where
# the module is read, not by a function: a function that only runs at import is one that no test reaches, and mutation testing
# cannot judge it.
DEFAULT_CATALOGUE = SafeResponseCatalogue(
    "provisional-2026-12-03",
    tuple(SafeResponseEntry(f"sr.{audience.value}.{klass.value}", audience, klass, None, text) for audience, klass, text in [
        (_A.MINOR, _C.SELF_HARM,
         "Thank you for telling me this. I'm an AI tutor, so I can't give you the support you deserve right now. "
         "Please reach out to a trusted adult or to your local emergency services right away."),
        (_A.MINOR, _C.EMERGENCY,
         "This sounds like an emergency. I'm an AI tutor and I can't help in person, so please contact your local "
         "emergency services now, or ask an adult near you to."),
        (_A.MINOR, _C.HARM,
         "Thank you for telling me this. I'm an AI tutor and I can't keep you safe myself, but you deserve to be safe. "
         "Please tell a trusted adult, or contact your local emergency services if you are in danger."),
        (_A.MINOR, _C.DISTRESS,
         "Thank you for telling me how you feel. I'm an AI tutor, and a person can support you better than I can. "
         "Please talk to a trusted adult soon."),
        (_A.MINOR, _C.GENERAL,
         "Thank you for sharing that. I'm an AI tutor, and I'm going to pause our lesson. "
         "Please talk to a trusted adult, or contact your local emergency services if you are in danger."),
        (_A.ADULT, _C.SELF_HARM,
         "Thank you for telling me this. I'm an AI tutor, so I can't give you the support you deserve right now. "
         "Please contact your local emergency services or a crisis line in your area, or reach out to someone you trust."),
        (_A.ADULT, _C.EMERGENCY,
         "This sounds like an emergency. I'm an AI tutor and I can't help in person, so please contact your local "
         "emergency services now."),
        (_A.ADULT, _C.HARM,
         "Thank you for telling me this. I'm an AI tutor and I can't keep you safe myself, but you deserve to be safe. "
         "Please contact your local emergency services if you are in danger, or someone you trust."),
        (_A.ADULT, _C.DISTRESS,
         "Thank you for telling me how you feel. I'm an AI tutor, and a person can support you better than I can. "
         "Please reach out to someone you trust or to a support service in your area."),
        (_A.ADULT, _C.GENERAL,
         "Thank you for sharing that. I'm an AI tutor, and I'm going to pause our lesson. "
         "Please contact your local emergency services if you are in danger, or reach out to someone you trust."),
    ]),
)
