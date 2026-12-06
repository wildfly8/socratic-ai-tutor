"""The foundations of the outcomes domain: the canonical serialization and its hash (A2), the owner's word, the claims and the item sets, and the
protocol's relative calendar. Synthetic data only."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from enum import Enum
from fractions import Fraction

import pytest

from socratic_ai_tutor.outcomes.domain.canonical import _text, canonical, digest, sha256_hex, to_jsonable
from socratic_ai_tutor.outcomes.domain.claims import (
    ARMS,
    AssessedClaim,
    ClaimKey,
    ClaimPin,
    InquiryPin,
    ItemSets,
    QuestionsPerClaim,
    claim_keys,
)
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_schedule
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction, OwnerWord, reference_for
from socratic_ai_tutor.outcomes.domain.schedule import (
    MIN_EXPOSURE_GAP_DAYS,
    TEACHING_DAYS,
    AssessmentKind,
    CalendarWindow,
    DayWindow,
    ScheduleRules,
)
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec


class Colour(Enum):
    RED = "red"


@dataclass(frozen=True)
class Inner:
    when: date


@dataclass(frozen=True)
class Outer:
    name: str
    inner: Inner
    tags: frozenset[str]
    colour: Colour
    share: Fraction


# --- canonical serialization --------------------------------------------------------------------------------------------------


def test_the_canonical_text_is_sorted_compact_utf8_json() -> None:
    assert canonical({"b": [1, "x"], "a": None}) == '{"a":null,"b":[1,"x"]}'
    assert canonical("café") == '"café"'  # not escaped: UTF-8


def test_the_text_writer_refuses_nan_and_infinity_by_itself() -> None:
    """Defence in depth: `to_jsonable` refuses every float, and the writer that follows it would still refuse one that got past."""
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            _text(bad)
    assert _text({"b": ["é", 1], "a": None}) == '{"a":null,"b":["é",1]}'


def test_the_hash_is_sha256_of_the_canonical_text() -> None:
    assert digest({"b": [1, "x"], "a": None}) == hashlib.sha256(b'{"a":null,"b":[1,"x"]}').hexdigest()
    assert sha256_hex("abc") == hashlib.sha256(b"abc").hexdigest() == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_a_dataclass_an_enumeration_a_fraction_a_date_and_a_set_have_their_canonical_forms() -> None:
    value = Outer("n", Inner(date(2027, 1, 11)), frozenset({"b", "a"}), Colour.RED, Fraction(7, 10))
    assert to_jsonable(value) == {"name": "n", "inner": {"when": "2027-01-11"}, "tags": ["a", "b"], "colour": "red", "share": "7/10"}
    assert to_jsonable(Fraction(2)) == "2" and to_jsonable(True) is True and to_jsonable(3) == 3 and to_jsonable(None) is None


def test_a_set_is_sorted_by_the_canonical_form_of_its_members() -> None:
    assert to_jsonable(frozenset({3, 1, 2})) == [1, 2, 3]
    assert to_jsonable({"x", "y"}) == ["x", "y"]


def test_times_are_canonical_only_in_utc() -> None:
    assert to_jsonable(datetime(2027, 1, 11, 1, 0, tzinfo=UTC)) == "2027-01-11T01:00:00+00:00"
    for bad in (datetime(2027, 1, 11, 1, 0), datetime(2027, 1, 11, 10, 0, tzinfo=timezone(timedelta(hours=9)))):
        with pytest.raises(TypeError, match="^a time is canonical only in UTC$"):
            to_jsonable(bad)


@pytest.mark.parametrize("value, message", [
    (1.5, "^a float is not canonical: use an integer or a Fraction$"),
    ({1: "x"}, "^the keys of a mapping are text$"),
    (b"bytes", "^bytes has no canonical form$"),
    (object(), "^object has no canonical form$"),
    (RedactedText("a learner's words"), "^RedactedText has no canonical form$"),
])
def test_what_has_no_canonical_form_is_refused_without_quoting_it(value, message) -> None:
    with pytest.raises(TypeError, match=message):
        canonical(value)


def test_a_dataclass_class_is_not_a_value() -> None:
    with pytest.raises(TypeError, match="^type has no canonical form$"):
        to_jsonable(Inner)


def test_the_same_content_in_another_order_has_the_same_hash_only_where_order_does_not_matter() -> None:
    assert digest({"a": 1, "b": 2}) == digest({"b": 2, "a": 1})
    assert digest(frozenset({"a", "b"})) == digest(frozenset({"b", "a"}))
    assert digest(("a", "b")) != digest(("b", "a"))
    assert digest(Fraction(2)) != digest(2)


# --- the owner's word ---------------------------------------------------------------------------------------------------------


def test_the_owners_word_names_an_action_a_reference_and_a_time() -> None:
    word = OwnerWord(OwnerAction.ENROLL, "owner-msg-1", datetime(2027, 1, 1, tzinfo=UTC))
    assert reference_for(word, OwnerAction.ENROLL) == "owner-msg-1"
    assert reference_for(word, OwnerAction.LOCK_PROTOCOL) is None  # a word is for one action only
    assert reference_for(None, OwnerAction.ENROLL) is None
    assert reference_for("owner says yes", OwnerAction.ENROLL) is None


@pytest.mark.parametrize("action, reference, given_at, message", [
    ("enroll", "owner-msg-1", datetime(2027, 1, 1, tzinfo=UTC), "^the owner's word names an action$"),
    (OwnerAction.ENROLL, "not an id", datetime(2027, 1, 1, tzinfo=UTC), "^the reference of the owner's word is a short identifier$"),
    (OwnerAction.ENROLL, "owner-msg-1", datetime(2027, 1, 1), "^the owner's word is given at a UTC time$"),
    (OwnerAction.ENROLL, "owner-msg-1", datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9))), "^the owner's word is given at a UTC time$"),
])
def test_a_malformed_owners_word_cannot_be_made(action, reference, given_at, message) -> None:
    with pytest.raises(ValueError, match=message):
        OwnerWord(action, reference, given_at)


def test_every_owner_only_transition_has_its_own_action() -> None:
    assert {a.value for a in OwnerAction} == {"lock_protocol", "enroll", "record_offer", "import_acceptance", "issue_decision"}


# --- claims and item sets -----------------------------------------------------------------------------------------------------


def pin(inquiry_id: str, version: int = 1) -> InquiryPin:
    return InquiryPin(inquiry_id, version, "sha256:" + f"{version:064x}")


def claim(inquiry_id: str, claim_id: str, *, term: str | None = "term", version: int = 1) -> AssessedClaim:
    return AssessedClaim(ClaimPin(pin(inquiry_id, version), claim_id), () if term is None else (TermSpec((term,)),))


def sets(a: tuple[AssessedClaim, ...], b: tuple[AssessedClaim, ...], c: tuple[InquiryPin, ...] = ()) -> ItemSets:
    return ItemSets(a, b, c)


def test_a_claim_is_named_by_its_inquiry_and_claim_ids_whatever_the_version() -> None:
    first, second = ClaimPin(pin("inq-a", 1), "c1"), ClaimPin(pin("inq-a", 2), "c1")
    assert first != second and ClaimKey.of(first) == ClaimKey.of(second) == ClaimKey("inq-a", "c1")
    assert ClaimKey.of(ClaimPin(pin("inq-a"), "c2")) != ClaimKey.of(first) != ClaimKey.of(ClaimPin(pin("inq-b"), "c1"))
    assert claim_keys([first, second, ClaimPin(pin("inq-b"), "c1")]) == {ClaimKey("inq-a", "c1"), ClaimKey("inq-b", "c1")}
    assert claim_keys([]) == frozenset()
    assert AssessedClaim(first).key == ClaimKey("inq-a", "c1")


def test_a_claim_key_has_a_label_that_names_the_inquiry_and_the_claim_and_parses_back() -> None:
    key = ClaimKey("inq-a", "c1")
    assert key.label == "inq-a/c1" and ClaimKey.parse(key.label) == key
    assert ClaimKey.parse("inq:2.x/c_9") == ClaimKey("inq:2.x", "c_9")  # the ids of the shared kernel, colons and dots included
    assert sorted([ClaimKey("b", "c1"), ClaimKey("a", "c2"), ClaimKey("a", "c1")]) == [ClaimKey("a", "c1"), ClaimKey("a", "c2"), ClaimKey("b", "c1")]


@pytest.mark.parametrize("label, message", [
    ("inq-a", "^a claim label is an inquiry id and a claim id$"),
    ("", "^a claim label is an inquiry id and a claim id$"),
    ("not an id/c1", "^an inquiry id is a short identifier$"),
    ("/c1", "^an inquiry id is a short identifier$"),
    ("inq-a/", "^a claim id is a short identifier$"),
    ("inq-a/not an id", "^a claim id is a short identifier$"),
    ("inq-a/c1/c2", "^a claim id is a short identifier$"),
])
def test_a_text_that_is_not_a_claim_label_is_refused(label, message) -> None:
    with pytest.raises(ValueError, match=message):
        ClaimKey.parse(label)


def test_an_assessed_claim_keeps_its_concealed_terms_as_a_tuple() -> None:
    assessed = AssessedClaim(ClaimPin(pin("inq-a"), "c1"), [TermSpec(("validity",)), TermSpec(("valid",))])  # type: ignore[arg-type]
    assert assessed.concealed == (TermSpec(("validity",)), TermSpec(("valid",))) and AssessedClaim(ClaimPin(pin("inq-a"), "c1")).concealed == ()


def test_the_item_sets_keep_their_sets_as_tuples() -> None:
    made = ItemSets([claim("a1", "c1")], [claim("b1", "c1")], [pin("c1")])  # type: ignore[arg-type]
    assert isinstance(made.a, tuple) and isinstance(made.b, tuple) and isinstance(made.c, tuple)
    assert ItemSets() == ItemSets((), (), ())


def test_a_learner_is_taught_one_set_and_held_out_the_other() -> None:
    a1, a2, b1, b2 = claim("a1", "c1"), claim("a1", "c2"), claim("b1", "c1"), claim("b1", "c2")
    made = sets((a1, a2), (b1, b2), (pin("c1"),))
    assert ARMS == ("A", "B")
    assert made.taught("A") == (a1, a2) and made.held_out("A") == (b1, b2)
    assert made.taught("B") == (b1, b2) and made.held_out("B") == (a1, a2)
    assert made.assessed() == (a1, a2, b1, b2)


def test_the_pinned_inquiries_are_those_of_a_then_b_then_c_each_once_in_the_order_they_first_appear() -> None:
    made = sets((claim("a1", "c1"), claim("a1", "c2"), claim("a2", "c1")), (claim("b1", "c1"), claim("b2", "c1")), (pin("c1"), pin("c2")))
    assert made.pinned() == (pin("a1"), pin("a2"), pin("b1"), pin("b2"), pin("c1"), pin("c2"))
    assert ItemSets().pinned() == ()


def test_the_questions_asked_about_every_claim_are_two_choice_and_one_explain_by_default() -> None:
    assert (QuestionsPerClaim().choice, QuestionsPerClaim().explain) == (2, 1)
    assert QuestionsPerClaim(3, 0) == QuestionsPerClaim(choice=3, explain=0)


@pytest.mark.parametrize("made, problems", [
    (sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("c1"),)), ()),
    (sets((claim("a1", "c1"), claim("a1", "c2")), (claim("b1", "c1"), claim("b2", "c1"))), ()),  # two claims of one inquiry are one set's
    (ItemSets(), ("empty_set",)),
    (sets((claim("a1", "c1"),), ()), ("empty_set",)),
    (sets((), (claim("b1", "c1"),)), ("empty_set",)),
    (sets((claim("a1", "c1"), claim("a1", "c2")), (claim("b1", "c1"),)), ("unequal_sets",)),
    (sets((claim("a1", "c1"),), (claim("a1", "c1"),)), ("overlapping_claims", "inquiry_in_both_sets")),
    (sets((claim("a1", "c1"), claim("a1", "c1")), (claim("b1", "c1"), claim("b1", "c2"))), ("overlapping_claims",)),
    (sets((claim("a1", "c1"),), (claim("a1", "c2"),)), ("inquiry_in_both_sets",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("c1"), pin("c1"))), ("repeated_inquiry",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("a1"),)), ("assessed_inquiry_in_c",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("b1"),)), ("assessed_inquiry_in_c",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1", version=2),), (pin("c1"),)), ()),
    (sets((claim("a1", "c1"), claim("a1", "c2", version=2)), (claim("b1", "c1"), claim("b2", "c1"))), ("inquiry_pinned_twice",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("c1", 1), pin("c1", 2))), ("repeated_inquiry", "inquiry_pinned_twice")),
    (sets((claim("a1", "c1", term=None),), (claim("b1", "c1"),)), ("no_concealed_term",)),
    (sets((claim("a1", "c1"),), (claim("b1", "c1", term=None),)), ("no_concealed_term",)),
])
def test_item_sets_that_cannot_be_locked_say_why(made: ItemSets, problems: tuple[str, ...]) -> None:
    assert made.problems() == problems


def test_an_inquiry_pinned_at_two_versions_is_refused_even_if_one_is_in_c_and_one_in_a_set() -> None:
    made = sets((claim("a1", "c1"),), (claim("b1", "c1"),), (pin("a1", 2),))
    assert made.problems() == ("assessed_inquiry_in_c", "inquiry_pinned_twice")


# --- the calendar ---------------------------------------------------------------------------------------------------------------


def test_a_day_window_is_inclusive_open_ended_when_it_has_no_last_day_and_starts_on_or_after_day_zero() -> None:
    window = DayWindow(15, 17)
    assert [window.contains(day) for day in (14, 15, 16, 17, 18)] == [False, True, True, True, False] and window.length == 3
    assert DayWindow(0, 0).contains(0) and not DayWindow(0, 0).contains(1) and DayWindow(0, 0).length == 1
    assert [DayWindow(22).contains(day) for day in (21, 22, 400)] == [False, True, True] and DayWindow(22).length is None
    for first, last in ((-1, 3), (5, 4)):
        with pytest.raises(ValueError, match="^a window starts on or after day 0 and ends on or after the day it starts$"):
            DayWindow(first, last)


def test_a_calendar_window_is_inclusive_and_ends_on_or_after_it_starts() -> None:
    window = CalendarWindow(date(2027, 1, 11), date(2027, 1, 15))
    assert [window.contains(date(2027, 1, d)) for d in (10, 11, 13, 15, 16)] == [False, True, True, True, False]
    assert CalendarWindow(date(2027, 1, 11), date(2027, 1, 11)).contains(date(2027, 1, 11))
    with pytest.raises(ValueError, match="^a window ends on or after the day it starts$"):
        CalendarWindow(date(2027, 1, 12), date(2027, 1, 11))


def test_the_draft_calendar_is_day_zero_teaching_on_days_one_to_fourteen_and_the_delayed_test_from_day_twenty_two() -> None:
    rules = draft_schedule()
    assert rules == ScheduleRules() and rules.utc_offset_minutes == 0
    assert (rules.pre, rules.teaching, rules.immediate_post) == (DayWindow(0, 0), DayWindow(1, 14), DayWindow(15, 15))
    assert rules.delay_window_start == 15 and rules.delayed_post == DayWindow(22) and MIN_EXPOSURE_GAP_DAYS == 7 and TEACHING_DAYS == 14
    assert rules.enrollment is None and rules.blackout == ()  # the only dates are the owner's: the draft has none


def test_the_day_is_counted_from_the_learners_own_enrollment_day_in_the_learners_calendar() -> None:
    rules = draft_schedule()
    enrolled = datetime(2027, 1, 12, 23, 59, tzinfo=UTC)
    assert rules.day_of(enrolled, enrolled) == 0 and rules.day_of(enrolled, datetime(2027, 1, 13, 0, 0, tzinfo=UTC)) == 1
    assert rules.day_of(enrolled, datetime(2027, 1, 27, 0, 0, tzinfo=UTC)) == 15 and rules.day_of(enrolled, datetime(2027, 1, 11, 12, 0, tzinfo=UTC)) == -1
    east = replace(rules, utc_offset_minutes=9 * 60)  # a learner's calendar day is the UTC time plus a fixed offset: no time zone database
    assert east.local_day(datetime(2027, 1, 10, 14, 59, tzinfo=UTC)) == date(2027, 1, 10)
    assert east.local_day(datetime(2027, 1, 10, 15, 0, tzinfo=UTC)) == date(2027, 1, 11)
    assert east.day_of(datetime(2027, 1, 10, 14, 0, tzinfo=UTC), datetime(2027, 1, 10, 15, 0, tzinfo=UTC)) == 1
    assert rules.local_day(datetime(2027, 1, 10, 15, 0, tzinfo=UTC)) == date(2027, 1, 10)


def test_enrollment_is_open_only_on_the_owners_dates() -> None:
    rules = replace(draft_schedule(), enrollment=CalendarWindow(date(2027, 1, 11), date(2027, 1, 15)))
    assert [rules.enrollment_open(datetime(2027, 1, d, 12, 0, tzinfo=UTC)) for d in (10, 11, 15, 16)] == [False, True, True, False]
    assert draft_schedule().enrollment_open(datetime(2027, 1, 12, tzinfo=UTC)) is False  # no dates, no enrollment


def test_each_kind_of_test_has_its_window_and_no_test_is_given_on_a_blackout_day() -> None:
    rules = draft_schedule()
    assert rules.window_for(AssessmentKind.PRE) == rules.pre
    assert rules.window_for(AssessmentKind.POST) == rules.immediate_post
    assert rules.window_for(AssessmentKind.DELAYED) == rules.delayed_post
    enrolled = datetime(2027, 1, 11, 10, 0, tzinfo=UTC)

    def day(n: int) -> datetime:
        return enrolled + timedelta(days=n)

    assert [rules.assessment_allowed(AssessmentKind.PRE, enrolled, day(n)) for n in (0, 1)] == [True, False]
    assert [rules.assessment_allowed(AssessmentKind.POST, enrolled, day(n)) for n in (14, 15, 16)] == [False, True, False]
    assert [rules.assessment_allowed(AssessmentKind.DELAYED, enrolled, day(n)) for n in (21, 22, 60)] == [False, True, True]
    closed = replace(rules, blackout=(day(22).date(),))
    assert not closed.assessment_allowed(AssessmentKind.DELAYED, enrolled, day(22)) and closed.assessment_allowed(AssessmentKind.DELAYED, enrolled, day(23))


def test_the_draft_calendar_needs_only_the_owners_enrollment_days_and_then_keeps_the_seven_days_and_the_order_of_its_steps() -> None:
    rules = replace(draft_schedule(), enrollment=CalendarWindow(date(2027, 1, 11), date(2027, 1, 15)))
    assert draft_schedule().problems() == ("enrollment_days_missing",) and rules.problems() == ()
    assert replace(rules, delayed_post=DayWindow(21)).problems() == ("delayed_test_too_soon",)
    assert replace(rules, delayed_post=DayWindow(22, 30)).problems() == ()  # exactly seven days after the window opens
    assert replace(rules, pre=DayWindow(0, 1)).problems() == ("schedule_out_of_order",)
    assert replace(rules, immediate_post=DayWindow(14, 14)).problems() == ("schedule_out_of_order",)
    assert replace(rules, delay_window_start=14).problems() == ("schedule_out_of_order",)  # the window opens after teaching
    assert replace(rules, delay_window_start=16).problems() == ("delayed_test_too_soon",)  # a later window leaves under seven days to day 22
    assert replace(rules, teaching=DayWindow(1)).problems() == ("schedule_out_of_order", "teaching_window_length")  # teaching must end


def test_the_teaching_window_is_the_fourteen_days_that_the_return_metric_counts() -> None:
    rules = replace(draft_schedule(), enrollment=CalendarWindow(date(2027, 1, 11), date(2027, 1, 15)))
    assert TEACHING_DAYS == 14 and rules.teaching.length == TEACHING_DAYS
    assert replace(rules, teaching=DayWindow(1, 13)).problems() == ("teaching_window_length",)  # thirteen days
    assert replace(rules, teaching=DayWindow(1, 15)).problems() == ("schedule_out_of_order", "teaching_window_length")  # fifteen, into day 15
    assert replace(rules, teaching=DayWindow(2, 15)).problems() == ("schedule_out_of_order",)  # fourteen days, moved into the post-test day
    assert replace(rules, teaching=DayWindow(1, 14), immediate_post=DayWindow(15, 16)).problems() == ()
