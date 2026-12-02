"""The foundations of the outcomes domain: the canonical serialization and its hash (A2), the owner's word, the word sets and the
protocol's calendar. Synthetic data only."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from enum import Enum
from fractions import Fraction

import pytest

from arkacademy.outcomes.domain.canonical import _text, canonical, digest, sha256_hex, to_jsonable
from arkacademy.outcomes.domain.draft_protocol import draft_schedule
from arkacademy.outcomes.domain.owner import OwnerAction, OwnerWord, reference_for
from arkacademy.outcomes.domain.schedule import AssessmentKind, DateWindow
from arkacademy.outcomes.domain.words import WordRef, WordSets
from arkacademy.shared.childdata import RedactedText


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
    assert canonical("용감") == '"용감"'  # not escaped: UTF-8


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
    (RedactedText("a child's words"), "^RedactedText has no canonical form$"),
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
    assert {a.value for a in OwnerAction} == {"lock_protocol", "enroll", "record_offer", "import_acceptance", "issue_decision", "lock_class_protocol",
                                          "enroll_class"}


# --- word sets -----------------------------------------------------------------------------------------------------------------


def words(*ids: str) -> tuple[WordRef, ...]:
    return tuple(WordRef(i, 1) for i in ids)


def test_a_word_ref_is_an_item_and_a_positive_version() -> None:
    assert WordRef("w-01", 2).version == 2
    with pytest.raises(ValueError, match="^an item id is a short identifier$"):
        WordRef("not an id", 1)
    for bad in (0, -1, True, 1.0):
        with pytest.raises(ValueError, match="^a version is a positive integer$"):
            WordRef("w-01", bad)  # type: ignore[arg-type]


def test_a_child_is_taught_one_set_and_held_out_the_other() -> None:
    sets = WordSets(words("a1", "a2"), words("b1", "b2"), words("c1"))
    assert sets.taught("A") == words("a1", "a2") and sets.held_out("A") == words("b1", "b2")
    assert sets.taught("B") == words("b1", "b2") and sets.held_out("B") == words("a1", "a2")
    assert sets.assessed() == words("a1", "a2", "b1", "b2")


@pytest.mark.parametrize("sets, problems", [
    (WordSets(words("a1"), words("b1"), words("c1")), ()),
    (WordSets(), ("word_sets_empty",)),
    (WordSets(words("a1"), (), ()), ("word_sets_empty", "word_sets_unequal")),
    (WordSets((), words("b1"), ()), ("word_sets_empty", "word_sets_unequal")),
    (WordSets(words("a1", "a2"), words("b1"), ()), ("word_sets_unequal",)),
    (WordSets(words("a1"), words("a1"), ()), ("word_sets_overlap",)),
    (WordSets(words("a1"), words("b1"), words("a1")), ("word_sets_overlap",)),
    (WordSets(words("a1", "a1"), words("b1", "b2"), ()), ("word_sets_overlap",)),
])
def test_word_sets_that_cannot_be_locked_say_why(sets: WordSets, problems: tuple[str, ...]) -> None:
    assert sets.problems() == problems


def test_a_word_in_two_versions_is_still_one_word() -> None:
    assert WordSets((WordRef("a1", 1),), (WordRef("a1", 2),), ()).problems() == ("word_sets_overlap",)


# --- the calendar ---------------------------------------------------------------------------------------------------------------


def test_a_window_is_inclusive_and_ends_on_or_after_it_starts() -> None:
    window = DateWindow(date(2027, 1, 11), date(2027, 1, 15))
    assert [window.contains(date(2027, 1, d)) for d in (10, 11, 13, 15, 16)] == [False, True, True, True, False]
    assert DateWindow(date(2027, 1, 11), date(2027, 1, 11)).contains(date(2027, 1, 11))
    with pytest.raises(ValueError, match="^a window ends on or after the day it starts$"):
        DateWindow(date(2027, 1, 12), date(2027, 1, 11))


def test_the_local_day_is_utc_plus_nine_hours_for_the_pilot() -> None:
    rules = draft_schedule()
    assert rules.local_day(datetime(2027, 1, 10, 14, 59, tzinfo=UTC)) == date(2027, 1, 10)
    assert rules.local_day(datetime(2027, 1, 10, 15, 0, tzinfo=UTC)) == date(2027, 1, 11)  # midnight in Seoul
    assert rules.local_day(datetime(2027, 1, 11, 14, 59, tzinfo=UTC)) == date(2027, 1, 11)


def test_each_kind_of_test_has_its_window_and_no_test_is_given_on_a_blackout_day() -> None:
    rules = draft_schedule()
    assert rules.window_for(AssessmentKind.PRE) == rules.enrollment
    assert rules.window_for(AssessmentKind.POST) == rules.immediate_post
    assert rules.window_for(AssessmentKind.DELAYED) == rules.delayed_post
    def noon(month: int, day: int) -> datetime:  # 12:00 in Seoul
        return datetime(2027, month, day, 3, 0, tzinfo=UTC)

    assert rules.assessment_allowed(AssessmentKind.PRE, noon(1, 12)) and not rules.assessment_allowed(AssessmentKind.PRE, noon(1, 16))
    assert rules.assessment_allowed(AssessmentKind.POST, noon(2, 1)) and not rules.assessment_allowed(AssessmentKind.POST, noon(2, 3))
    assert rules.assessment_allowed(AssessmentKind.DELAYED, noon(2, 9)) and not rules.assessment_allowed(AssessmentKind.DELAYED, noon(2, 13))
    blocked = DateWindow(date(2027, 2, 5), date(2027, 2, 8))
    assert all(day in rules.blackout for day in (blocked.start + timedelta(days=i) for i in range(4)))
    from dataclasses import replace

    seollal = replace(rules, delayed_post=DateWindow(date(2027, 2, 4), date(2027, 2, 9)))
    assert seollal.assessment_allowed(AssessmentKind.DELAYED, noon(2, 4)) and not seollal.assessment_allowed(AssessmentKind.DELAYED, noon(2, 6))


def test_the_draft_calendar_keeps_the_seven_days_and_the_order_of_its_steps() -> None:
    assert draft_schedule().problems() == ()
    from dataclasses import replace

    rules = draft_schedule()
    early = replace(rules, delayed_post=DateWindow(date(2027, 2, 7), date(2027, 2, 12)))
    assert early.problems() == ("delayed_test_too_soon",)
    assert replace(rules, delayed_post=DateWindow(date(2027, 2, 8), date(2027, 2, 12))).problems() == ()  # exactly seven days
    assert replace(rules, enrollment=DateWindow(date(2027, 1, 11), date(2027, 1, 18))).problems() == ("schedule_out_of_order",)
    assert replace(rules, immediate_post=DateWindow(date(2027, 1, 31), date(2027, 2, 2))).problems() == ("schedule_out_of_order",)
    assert replace(rules, delay_window_start=date(2027, 1, 31)).problems() == ("schedule_out_of_order",)  # the window opens after teaching


def test_the_teaching_window_is_the_fourteen_days_that_the_return_metric_counts() -> None:
    from dataclasses import replace

    from arkacademy.outcomes.domain.schedule import TEACHING_DAYS

    rules = draft_schedule()
    assert TEACHING_DAYS == 14 and (rules.teaching.end - rules.teaching.start).days + 1 == TEACHING_DAYS
    assert replace(rules, teaching=DateWindow(date(2027, 1, 18), date(2027, 1, 30))).problems() == ("teaching_window_length",)  # thirteen days
    assert replace(rules, teaching=DateWindow(date(2027, 1, 17), date(2027, 1, 31))).problems() == ("teaching_window_length",)  # fifteen days
    assert replace(rules, teaching=DateWindow(date(2027, 1, 16), date(2027, 1, 29))).problems() == ()  # fourteen days, moved
