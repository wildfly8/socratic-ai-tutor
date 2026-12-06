"""The shared kernel: ids, clock, events, results, scopes and learner data."""

from __future__ import annotations

import json
import pickle
import re
from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.clock import ManualClock, SystemClock
from socratic_ai_tutor.shared.events import EventEnvelope
from socratic_ai_tutor.shared.ids import SequentialIds, Uuid7Generator, is_valid_id, require_id
from socratic_ai_tutor.shared.learnerdata import (
    Frame,
    GuardianContact,
    Interests,
    LearnerDataError,
    Nickname,
    RedactedText,
    Transcript,
)
from socratic_ai_tutor.shared.result import Err, Ok, Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

UTC = UTC


# --- ids -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("good", ["a", "x" * 100, "0192-conn_1.2:3"])
def test_valid_ids(good: str) -> None:
    assert is_valid_id(good) and require_id(good) == good


@pytest.mark.parametrize("bad", ["", "x" * 101, "has space", "ünï", "a/b", None, 5, b"a"])
def test_invalid_ids(bad: object) -> None:
    assert not is_valid_id(bad)
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        require_id(bad, "a learner id")


def test_uuid7_has_the_version_and_variant_bits_and_the_time() -> None:
    generator = Uuid7Generator(now_ms=lambda: 1_700_000_000_123)
    text = generator.new()
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", text)
    assert int(text.replace("-", "")[:12], 16) == 1_700_000_000_123
    assert is_valid_id(text)


def test_uuid7_is_strictly_increasing_even_within_a_millisecond_and_when_the_clock_stands_still_or_goes_back() -> None:
    times = iter([1000] * 5000 + [999] * 10 + [1001] * 10)
    generator = Uuid7Generator(now_ms=lambda: next(times))
    ids = [generator.new() for _ in range(5020)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)


def test_sequential_ids() -> None:
    ids = SequentialIds("evt")
    assert [ids.new(), ids.new(), ids.new()] == ["evt-1", "evt-2", "evt-3"]
    with pytest.raises(ValueError):
        SequentialIds("has space")


# --- clock -----------------------------------------------------------------------------------------------------------


def test_clocks() -> None:
    now = SystemClock().now()
    assert now.utcoffset() == timedelta(0) and SystemClock().monotonic() >= 0
    clock = ManualClock()
    start = clock.now()
    clock.advance(90.5)
    assert clock.now() == start + timedelta(seconds=90.5) and clock.monotonic() == 90.5
    for bad in (-1, float("nan")):
        with pytest.raises(ValueError, match="^time does not go back$"):
            clock.advance(bad)
    with pytest.raises(ValueError):
        ManualClock(datetime(2027, 1, 1))  # naive
    with pytest.raises(ValueError):
        ManualClock(datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9))))  # not UTC


# --- events ----------------------------------------------------------------------------------------------------------

WHEN = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


def envelope(**changes) -> EventEnvelope:
    fields = dict(event_id="e-1", stream_id="s-1", seq=0, type="HintGiven", version=2, occurred_at=WHEN,
                  data={"level": 1, "text": "храбрый"})
    return EventEnvelope(**{**fields, **changes})


def test_an_envelope_round_trips_through_json_with_korean_intact() -> None:
    original = envelope()
    wire = original.to_json()
    assert "храбрый" in wire and original.type_ref == "HintGiven@v2"
    assert EventEnvelope.from_json(wire) == original
    assert json.loads(wire)["type"] == "HintGiven@v2"


def test_an_envelope_never_shows_its_data() -> None:
    assert "храбрый" not in repr(envelope()) and "HintGiven" in repr(envelope())


@pytest.mark.parametrize(
    "bad",
    [
        {"event_id": ""}, {"stream_id": "a b"}, {"seq": -1}, {"seq": True}, {"type": "has space"}, {"type": ""},
        {"version": 0}, {"version": True}, {"occurred_at": datetime(2027, 1, 1)},
        {"occurred_at": datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9)))},
        {"data": []}, {"data": {"x": float("nan")}}, {"data": {"x": object()}}, {"data": {1: "a"}},
    ],
)
def test_an_invalid_envelope_cannot_be_built(bad: dict) -> None:
    with pytest.raises(ValueError):
        envelope(**bad)


@given(st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=5),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=3), c, max_size=3), max_leaves=8))
def test_property_any_json_data_round_trips(value: object) -> None:
    original = envelope(data={"v": value})
    assert EventEnvelope.from_json(original.to_json()) == original


# --- results ---------------------------------------------------------------------------------------------------------


def test_results_and_rejections() -> None:
    assert Ok(3).is_ok and not Err("no").is_ok and Ok(3).value == 3 and Err("no").error == "no"
    assert Rejection("hint_after_reveal", "the answer was already revealed").code == "hint_after_reveal"
    for bad in ("", "has space", "a.b"):
        with pytest.raises(ValueError):
            Rejection(bad)


# --- scopes ----------------------------------------------------------------------------------------------------------


def test_a_guardian_scope_narrows_only_to_their_own_learners() -> None:
    scope = GuardianScope("g-1", frozenset({"c-1", "c-2"}))
    assert scope.covers("c-1") and not scope.covers("c-9")
    assert scope.learner("c-2") == LearnerScope("c-2")
    with pytest.raises(ScopeError):
        scope.learner("c-9")
    with pytest.raises(ValueError):
        GuardianScope("g-1", {"c-1"})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LearnerScope("has space")
    assert GuardianScope("g-1", frozenset()).learner_ids == frozenset()


# --- learner data ------------------------------------------------------------------------------------------------------

WORDS = "xylophone"


@pytest.mark.parametrize(
    "value",
    [Transcript(WORDS), RedactedText(WORDS), Nickname(WORDS), GuardianContact(WORDS), Interests((WORDS, "robots")), Frame(WORDS.encode())],
)
def test_learner_data_never_becomes_text_by_accident(value) -> None:
    for make_text in (str, lambda v: f"{v}", lambda v: "%s" % v, lambda v: "{}".format(v), lambda v: format(v, ">10")):  # noqa: UP031, UP032
        with pytest.raises(LearnerDataError):
            make_text(value)
    assert WORDS not in repr(value) and type(value).__name__ in repr(value)
    with pytest.raises(TypeError):
        json.dumps(value)
    with pytest.raises(TypeError):
        pickle.dumps(value)
    with pytest.raises(AttributeError):
        value._value = "other"
    assert value.reveal() is not None and value == value and hash(value) == hash(value)


def test_reveal_returns_the_value_and_equality_is_by_type_and_value() -> None:
    assert Transcript("brave").reveal() == "brave"
    assert Transcript("brave") == Transcript("brave") and Transcript("brave") != RedactedText("brave")
    assert Transcript("brave") != "brave" and Transcript("a") != Transcript("b")
    assert Interests(("a", "b")).reveal() == ("a", "b") and "count=2" in repr(Interests(("a", "b")))
    assert "bytes=3" in repr(Frame(b"abc")) and "size=5" in repr(Transcript("brave"))


@pytest.mark.parametrize(
    "build",
    [lambda: Transcript(""), lambda: Transcript("   "), lambda: Transcript(5), lambda: Transcript("x" * 2001),
     lambda: Nickname("x" * 41), lambda: GuardianContact("x" * 255), lambda: Interests(["a"]), lambda: Interests(("",)),
     lambda: Interests(tuple("abcdefghijklmnopqrstu")), lambda: Frame(b""), lambda: Frame("text")],
)
def test_invalid_learner_data_cannot_be_built(build) -> None:
    with pytest.raises(ValueError):
        build()
    Nickname("x" * 40), GuardianContact("x" * 254), Transcript("x" * 2000), Interests(tuple("abcdefghijklmnopqrst"))
