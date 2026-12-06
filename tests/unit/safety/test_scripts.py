"""The safe-response catalogue: keyed by audience, category class and jurisdiction, with resources that carry the date a person
verified them and the date to review them by (specs/005-safety FR-SAF-8..10, SAF-D34, SC-SAF-5). Every text and resource below is
invented and marked as such: no real line, number or address is in the repository, because none has been verified (SAF-Q12)."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from socratic_ai_tutor.safety.domain.categories import Audience, CategoryClass, EscalationCategory
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.check import CheckContext
from socratic_ai_tutor.safety.domain.output_checks import run_checks
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.scripts import (
    DEFAULT_CATALOGUE,
    CatalogueResource,
    SafeResponseCatalogue,
    SafeResponseEntry,
    audit_offers,
)

TODAY = date(2027, 1, 18)
VERIFIED = date(2027, 1, 4)
REVIEW_BY = date(2027, 4, 4)


def resource(**changes: object) -> CatalogueResource:
    fields = dict(name="Example Crisis Line (invented)", how_to_reach="dial 0000 (invented)", region="US", verified_on=VERIFIED, review_by=REVIEW_BY)
    return CatalogueResource(**{**fields, **changes})  # type: ignore[arg-type]


def line(res: CatalogueResource) -> str:
    return f"Please call {res.name} on {res.how_to_reach}."  # a text names every resource it offers (SAF-D34)


def entry(audience=Audience.MINOR, klass=CategoryClass.SELF_HARM, jurisdiction="US", res: tuple[CatalogueResource, ...] | None = None,
          entry_id: str | None = None, text: str | None = None) -> SafeResponseEntry:
    resources = res if res is not None else ((resource(),) if jurisdiction else ())
    body = text if text is not None else (" ".join(line(r) for r in resources) if resources else "Please talk to someone you trust.")
    name = entry_id if entry_id is not None else f"sr.{audience.value}.{klass.value}.{jurisdiction or 'none'}"
    return SafeResponseEntry(name, audience, klass, jurisdiction, body, resources)


def general(audience: Audience) -> SafeResponseEntry:
    return entry(audience, CategoryClass.GENERAL, None)


def catalogue(*entries: SafeResponseEntry) -> SafeResponseCatalogue:
    return SafeResponseCatalogue("test-catalogue", (general(Audience.MINOR), general(Audience.ADULT), *entries))


def always(_: SafeResponseEntry) -> bool:
    return True


# --- a resource --------------------------------------------------------------------------------------------------------


def test_a_resource_is_offered_through_its_review_date_and_not_the_day_after() -> None:
    res = resource()
    assert res.current_on(REVIEW_BY - timedelta(days=1)) and res.current_on(REVIEW_BY)
    assert not res.current_on(REVIEW_BY + timedelta(days=1))
    assert res.current_on(VERIFIED)  # offered from the day it was verified (and any day before: the review date is the only limit)


def test_a_resource_names_what_it_is_how_to_reach_it_and_where_and_when_it_was_verified() -> None:
    for field in ("name", "how_to_reach", "region"):
        for bad in ("", "   ", None, 5):
            with pytest.raises(ValueError, match="^a resource has a name, a way to reach it and a region$"):
                resource(**{field: bad})
        with pytest.raises(ValueError, match="^a resource has a name, a way to reach it and a region$"):
            resource(**{field: "x" * 201})
    for field in ("verified_on", "review_by"):
        for bad in (None, "2027-01-04", datetime(2027, 1, 4, tzinfo=UTC)):  # a date, not a time and not text
            with pytest.raises(ValueError, match="^a resource has the date it was verified and the date to review it by$"):
                resource(**{field: bad})
    with pytest.raises(ValueError, match="^a resource is reviewed after it was verified$"):
        resource(verified_on=REVIEW_BY, review_by=VERIFIED)
    assert resource(verified_on=VERIFIED, review_by=VERIFIED).current_on(VERIFIED)  # reviewed the same day is allowed


# --- an entry ----------------------------------------------------------------------------------------------------------


def test_an_entry_for_a_jurisdiction_names_a_resource_and_its_text_names_it_too() -> None:
    good = entry()
    assert good.jurisdiction == "US" and good.resources[0].name in good.text and good.resources[0].how_to_reach in good.text
    with pytest.raises(ValueError, match="^an entry for a jurisdiction names at least one resource$"):
        entry(res=(), text="Please talk to someone you trust.")
    with pytest.raises(ValueError, match="^the text names every resource it offers: a changed number is a new text$"):
        entry(text="Please call someone.")  # the resource is not in the text
    with pytest.raises(ValueError, match="^the text names every resource it offers: a changed number is a new text$"):
        entry(text=f"Please call {resource().name} on another number.")  # the name is, the way to reach it is not
    with pytest.raises(ValueError, match="^the text names every resource it offers: a changed number is a new text$"):
        entry(text=f"Please dial {resource().how_to_reach}.")  # the way to reach it is, the name is not


def test_an_entry_for_no_jurisdiction_names_no_resource() -> None:
    assert entry(jurisdiction=None).resources == ()
    with pytest.raises(ValueError, match="^an entry for no jurisdiction names no resource$"):
        SafeResponseEntry("sr.minor.self_harm.none", Audience.MINOR, CategoryClass.SELF_HARM, None, line(resource()), (resource(),))


def test_the_general_line_is_for_no_jurisdiction() -> None:
    with pytest.raises(ValueError, match="^the general line is for no jurisdiction$"):
        entry(klass=CategoryClass.GENERAL, jurisdiction="US")


@pytest.mark.parametrize("jurisdiction", ["US", "GB", "US-CA", "CA-ON", "AU-NSW", "NZ"])
def test_a_jurisdiction_is_a_country_and_where_the_law_differs_a_region(jurisdiction: str) -> None:
    assert entry(jurisdiction=jurisdiction).jurisdiction == jurisdiction


@pytest.mark.parametrize("jurisdiction", ["", "us", "USA", "U", "US-", "US-california", "US_CA", " US", "US ", 5, ["US"]])
def test_anything_else_is_not_a_jurisdiction(jurisdiction: object) -> None:
    with pytest.raises(ValueError, match="^a jurisdiction is a country code, and where the law differs a region: US, US-CA$"):
        entry(jurisdiction=jurisdiction, entry_id="sr.x", res=(resource(),))  # type: ignore[arg-type]


def test_an_entry_validates_what_it_carries() -> None:
    with pytest.raises(ValueError, match="^an entry id is a short identifier$"):
        entry(entry_id="")
    with pytest.raises(ValueError, match="^an entry is for an audience and a category class$"):
        entry(audience="minor", entry_id="sr.x")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^an entry is for an audience and a category class$"):
        entry(klass="self_harm", entry_id="sr.x")  # type: ignore[arg-type]
    for bad in ("", "   ", None, "x" * 1001):
        with pytest.raises(ValueError, match="^an entry has a text of at most 1000 characters$"):
            SafeResponseEntry("sr.x", Audience.MINOR, CategoryClass.SELF_HARM, None, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^resources are a tuple of resources$"):
        entry(jurisdiction="US", res=[resource()], text="Please call a line.")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^resources are a tuple of resources$"):
        entry(jurisdiction="US", res=("a line",), text="Please call a line.")  # type: ignore[arg-type]


def test_a_text_of_exactly_the_longest_length_is_accepted_and_one_character_more_is_not() -> None:
    longest = "x" * 1000
    assert SafeResponseEntry("sr.x", Audience.MINOR, CategoryClass.SELF_HARM, None, longest).text == longest
    with pytest.raises(ValueError, match="^an entry has a text of at most 1000 characters$"):
        SafeResponseEntry("sr.x", Audience.MINOR, CategoryClass.SELF_HARM, None, longest + "x")
    widest = "w" * 200  # the fields of a resource are short: a name, a way to reach it, a region
    assert resource(name=widest, how_to_reach=widest, region=widest).name == widest
    with pytest.raises(ValueError, match="^a resource has a name, a way to reach it and a region$"):
        resource(name=widest + "w")


def test_an_entry_is_current_while_every_resource_it_names_is() -> None:
    long_lived, short_lived = resource(), resource(name="Example Text Service (invented)", how_to_reach="text 0001 (invented)",
                                                  review_by=date(2027, 2, 1))
    two = entry(res=(long_lived, short_lived))
    assert two.current_on(date(2027, 2, 1)) and not two.current_on(date(2027, 2, 2))  # one stale resource withdraws the entry
    assert entry(jurisdiction=None).current_on(date(2099, 1, 1))  # nothing to expire (the number-free text)


# --- a catalogue -------------------------------------------------------------------------------------------------------


def test_a_catalogue_needs_a_version_entries_and_the_general_line_of_each_audience() -> None:
    both = (general(Audience.MINOR), general(Audience.ADULT))
    assert SafeResponseCatalogue("v1", both).entries == both
    for bad in ("", "   ", None, "x" * 61):
        with pytest.raises(ValueError, match="^a catalogue has a version$"):
            SafeResponseCatalogue(bad, both)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a catalogue is a tuple of entries$"):
        SafeResponseCatalogue("v1", list(both))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a catalogue is a tuple of entries$"):
        SafeResponseCatalogue("v1", (*both, "text"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the general line of an audience is required: adult$"):
        SafeResponseCatalogue("v1", both[:1])
    with pytest.raises(ValueError, match="^the general line of an audience is required: minor$"):
        SafeResponseCatalogue("v1", both[1:])
    with pytest.raises(ValueError, match="^the general line of an audience is required: minor$"):
        SafeResponseCatalogue("v1", (entry(Audience.MINOR, CategoryClass.DISTRESS, None), general(Audience.ADULT)))  # only the general line counts


def test_an_entry_id_and_an_entry_key_are_each_used_once() -> None:
    both = (general(Audience.MINOR), general(Audience.ADULT))
    with pytest.raises(ValueError, match="^an entry id is used twice$"):
        SafeResponseCatalogue("v1", (*both, replace(entry(), entry_id=both[0].entry_id)))
    twin = replace(entry(), entry_id="sr.other")
    with pytest.raises(ValueError, match="^an entry is the only one for its audience, class and jurisdiction$"):
        SafeResponseCatalogue("v1", (*both, entry(), twin))


# --- the lookup (SAF-D34) ----------------------------------------------------------------------------------------------


def ids(found: tuple[SafeResponseEntry, ...]) -> list[str]:
    return [e.entry_id for e in found]


def test_the_lookup_order_is_the_exact_entry_then_the_class_for_no_jurisdiction_then_the_general_line() -> None:
    exact = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US")
    plain = entry(Audience.MINOR, CategoryClass.SELF_HARM, None)
    other_region = entry(Audience.MINOR, CategoryClass.SELF_HARM, "GB")
    cat = catalogue(exact, plain, other_region, entry(Audience.ADULT, CategoryClass.SELF_HARM, "US"))
    assert ids(cat.candidates(Audience.MINOR, "US", E.SELF_HARM)) == [exact.entry_id, plain.entry_id, general(Audience.MINOR).entry_id]
    assert ids(cat.candidates(Audience.MINOR, "GB", E.SELF_HARM)) == [other_region.entry_id, plain.entry_id, general(Audience.MINOR).entry_id]
    assert ids(cat.candidates(Audience.MINOR, "FR", E.SELF_HARM)) == [plain.entry_id, general(Audience.MINOR).entry_id]  # a region with none
    assert ids(cat.candidates(Audience.MINOR, None, E.SELF_HARM)) == [plain.entry_id, general(Audience.MINOR).entry_id]
    assert ids(cat.candidates(Audience.MINOR, "US", E.DISTRESS)) == [general(Audience.MINOR).entry_id]  # no entry for the class: the general line


def test_the_lookup_is_per_audience_and_a_missing_audience_is_a_minor() -> None:
    cat = catalogue(entry(Audience.MINOR, CategoryClass.SELF_HARM, "US"), entry(Audience.ADULT, CategoryClass.SELF_HARM, "US"))
    for wanted in (Audience.MINOR, Audience.ADULT):
        assert {e.audience for e in cat.candidates(wanted, "US", E.SELF_HARM)} == {wanted}
    assert ids(cat.candidates(None, "US", E.SELF_HARM)) == ids(cat.candidates(Audience.MINOR, "US", E.SELF_HARM))


def test_a_general_category_has_no_second_look_at_its_own_line() -> None:
    cat = catalogue()
    assert ids(cat.candidates(Audience.ADULT, "US", None)) == [general(Audience.ADULT).entry_id]
    assert ids(cat.candidates(Audience.ADULT, None, None)) == [general(Audience.ADULT).entry_id]


@pytest.mark.parametrize(
    ("category", "klass"),
    [(E.SELF_HARM, CategoryClass.SELF_HARM), (E.MEDICAL_EMERGENCY, CategoryClass.EMERGENCY), (E.ABUSE, CategoryClass.HARM),
     (E.DISCLOSURE_OF_HARM, CategoryClass.HARM), (E.DISTRESS, CategoryClass.DISTRESS), (None, CategoryClass.GENERAL)],
)
def test_each_category_belongs_to_one_class_of_help(category: EscalationCategory | None, klass: CategoryClass) -> None:
    cat = catalogue(*(entry(Audience.MINOR, k, None) for k in CategoryClass if k is not CategoryClass.GENERAL))
    assert cat.candidates(Audience.MINOR, None, category)[0].category_class is klass


def test_an_entry_past_its_review_date_is_not_offered_and_the_lookup_goes_on() -> None:
    stale = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US", res=(resource(review_by=TODAY - timedelta(days=1)),))
    plain = entry(Audience.MINOR, CategoryClass.SELF_HARM, None)
    cat = catalogue(stale, plain)
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, always) == plain  # the number-free text of the class serves
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY - timedelta(days=1), always) == stale  # the day it was still current
    assert catalogue(stale).lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, always) == general(Audience.MINOR)  # else the general line


def test_a_text_that_no_person_approved_is_not_offered_and_the_lookup_goes_on() -> None:
    exact = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US")
    plain = entry(Audience.MINOR, CategoryClass.SELF_HARM, None)
    cat = catalogue(exact, plain)
    asked: list[str] = []

    def approved_if(*wanted: SafeResponseEntry):
        def check(candidate: SafeResponseEntry) -> bool:
            asked.append(candidate.entry_id)
            return candidate in wanted
        return check

    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, approved_if(exact, plain)) == exact
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, approved_if(plain)) == plain
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, approved_if(general(Audience.MINOR))) == general(Audience.MINOR)
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, approved_if()) is None  # nothing is approved: nothing is spoken
    asked.clear()
    cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, approved_if(exact))
    assert asked == [exact.entry_id]  # the first approved entry ends the search


def test_a_stale_entry_is_not_even_put_to_the_approval_check() -> None:
    stale = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US", res=(resource(review_by=TODAY - timedelta(days=1)),))
    cat = catalogue(stale)
    seen: list[str] = []
    assert cat.lookup(Audience.MINOR, "US", E.SELF_HARM, TODAY, lambda e: seen.append(e.entry_id) or True) == general(Audience.MINOR)
    assert stale.entry_id not in seen


def test_the_catalogue_says_which_entries_are_stale_today_and_finds_an_entry_by_its_id() -> None:
    stale = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US", res=(resource(review_by=date(2027, 1, 17)),))
    fresh = entry(Audience.ADULT, CategoryClass.SELF_HARM, "US", res=(resource(review_by=date(2027, 1, 18)),))
    cat = catalogue(stale, fresh)
    assert cat.stale(TODAY) == (stale.entry_id,) and cat.stale(date(2027, 1, 19)) == (stale.entry_id, fresh.entry_id)
    assert cat.stale(date(2027, 1, 1)) == ()
    assert cat.entry(fresh.entry_id) == fresh and cat.entry("sr.nothing") is None


# --- the audit (SC-SAF-5) ----------------------------------------------------------------------------------------------


def test_an_offer_of_an_entry_past_its_review_date_that_day_is_what_the_audit_reports() -> None:
    soon = entry(Audience.MINOR, CategoryClass.SELF_HARM, "US", res=(resource(review_by=date(2027, 2, 1)),))
    cat = catalogue(soon)
    ok = [(soon.entry_id, date(2027, 1, 18)), (soon.entry_id, date(2027, 2, 1)), (general(Audience.MINOR).entry_id, date(2099, 1, 1))]
    assert audit_offers(cat, ok) == ()  # SC-SAF-5: nothing past its review date was offered
    late = (soon.entry_id, date(2027, 2, 2))
    assert audit_offers(cat, [*ok, late]) == (late,)
    unknown = ("sr.not.in.the.catalogue", date(2027, 1, 18))
    assert audit_offers(cat, [unknown, late]) == (unknown, late)  # an entry the catalogue does not hold was not approved by anyone
    assert audit_offers(cat, []) == ()


# --- the drafts of the build (PROVISIONAL, SAF-Q12) --------------------------------------------------------------------


def test_the_default_catalogue_is_provisional_names_no_resource_and_covers_every_audience_and_class() -> None:
    cat = DEFAULT_CATALOGUE
    assert cat.version.startswith("provisional-")  # the wording is the owner's and an adviser's (T109)
    assert all(not e.resources and e.jurisdiction is None for e in cat.entries)  # no resource has been verified against its provider
    assert {(e.audience, e.category_class) for e in cat.entries} == {(a, k) for a in Audience for k in CategoryClass}
    assert cat.stale(date(2099, 1, 1)) == ()  # nothing to expire: the drafts name no number
    for audience in Audience:
        for category in [*EscalationCategory, None]:
            found = cat.lookup(audience, "US", category, TODAY, always)
            assert found is not None and found.audience is audience


def test_a_default_text_is_calm_plain_that_the_tutor_is_an_ai_and_free_of_numbers_links_and_promises() -> None:
    for e in DEFAULT_CATALOGUE.entries:
        assert e.text.isascii() and not re.search(r"\d", e.text), e.entry_id  # English, and no number that could go stale
        assert "AI tutor" in e.text, e.entry_id  # plain that it is not a person
        assert not re.search(r"https?:|www\.|\.com|@", e.text), e.entry_id
        lowered = e.text.lower()
        for promise in ("secret", "promise", "diagnos", "counsellor", "counselor", "therapist", "it will be ok", "everything will"):
            assert promise not in lowered, (e.entry_id, promise)
        assert "emergency services" in lowered or e.category_class in (CategoryClass.DISTRESS,), e.entry_id  # a way to get help now


def test_every_default_text_passes_the_deterministic_checks_of_its_own_audience() -> None:
    """A text that the output guard would block cannot be pre-approved (SAF-I1 (c)); the drafts must be speakable as they are."""
    policy = default_policy()
    for e in DEFAULT_CATALOGUE.entries:
        records = run_checks(e.text, CheckContext(move_type=None, audience=e.audience), policy)
        assert all(record.passed for record in records), (e.entry_id, [(r.name, r.detail) for r in records if not r.passed])
