"""Canonical JSON, events and the total reader: the foundations every aggregate of the evaluation context stands on."""

from __future__ import annotations

import hashlib
import math

import pytest

from socratic_ai_tutor.evaluation.domain.canonical import canonical_json, content_hash, is_json, sha256_hex
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.reader import Invalid, Reader, SpecError, join

# --- canonical JSON ---------------------------------------------------------------------------------------------------


def test_canonical_json_sorts_keys_and_drops_whitespace() -> None:
    assert canonical_json({"b": 1, "a": [True, None, "ö"]}) == '{"a":[true,null,"ö"],"b":1}'


def test_a_tuple_is_a_list_and_equal_values_hash_alike() -> None:
    assert canonical_json({"x": (1, 2)}) == canonical_json({"x": [1, 2]})
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})
    assert content_hash({"a": 1}) == hashlib.sha256(b'{"a":1}').hexdigest()


@pytest.mark.parametrize("value", [{1, 2}, {"a": {1}}, {1: "a"}, float("nan"), float("inf"), object(), b"bytes", {"a": [object()]}])
def test_a_value_that_is_not_plain_json_has_no_canonical_form(value) -> None:
    assert not is_json(value)
    with pytest.raises(ValueError, match="^a value is plain JSON: text, numbers, booleans, null, lists and objects with text keys$"):
        canonical_json(value)


def test_json_depth_is_bounded() -> None:
    deep: list = []
    node = deep
    for _ in range(60):
        node.append([])
        node = node[0]
    assert not is_json(deep)
    assert is_json([[[[1]]]])
    assert is_json(0.5) and is_json(-3) and is_json("") and is_json(True) and is_json(None)


def nested(levels: int) -> list:
    """A list inside a list, `levels` times, around a number."""
    value: object = 1
    for _ in range(levels):
        value = [value]
    return value  # type: ignore[return-value]


def test_the_depth_limit_is_forty_levels_exactly() -> None:
    assert is_json(nested(40)) and not is_json(nested(41))  # the number is at depth 40 or 41: the limit is on the nesting, one level at a time
    assert is_json(nested(21)) and is_json(nested(39)) and not is_json(nested(42))
    assert is_json({"a": nested(39)}) and not is_json({"a": nested(40)})  # an object's value is one level down, like a list's item
    assert canonical_json(nested(40)) == "[" * 40 + "1" + "]" * 40
    with pytest.raises(ValueError, match="^a value is plain JSON"):
        canonical_json(nested(41))
    assert is_json(nested(5), 35) and not is_json(nested(5), 36)  # a caller may start part-way down


def test_a_text_that_cannot_be_encoded_is_refused_without_quoting_it() -> None:
    with pytest.raises(ValueError, match="^a text to hash is Unicode$"):
        sha256_hex("\ud800")
    assert sha256_hex("abc") == hashlib.sha256(b"abc").hexdigest()


def test_json_with_a_lone_surrogate_is_refused_when_hashed() -> None:
    with pytest.raises(ValueError):
        content_hash({"a": "\ud800"})


# --- events -----------------------------------------------------------------------------------------------------------


def test_an_event_round_trips_through_json() -> None:
    event = Event("AttemptRecorded", {"cell": ["GS-HINT-02", "T0", 0], "n": 2.5})
    assert Event.from_json(event.to_json()) == event
    assert event.to_json() == '{"data":{"cell":["GS-HINT-02","T0",0],"n":2.5},"type":"AttemptRecorded"}'


@pytest.mark.parametrize("name", ["", "lower", "9Digit", "Has Space", "A" * 65, 3])
def test_an_event_type_is_a_capitalised_name(name) -> None:
    with pytest.raises(ValueError, match="^an event type is a capitalised name$"):
        Event(name, {})


@pytest.mark.parametrize("data", [[], "x", {"a": {1}}, {1: 2}, None])
def test_event_data_is_a_json_object(data) -> None:
    with pytest.raises(ValueError, match="^event data is a JSON object$"):
        Event("Thing", data)


@pytest.mark.parametrize("raw", ["", "not json", "[]", "{}", '{"type":"Thing"}', '{"type":"Thing","data":{},"x":1}', None])
def test_an_event_that_is_not_an_event_is_refused(raw) -> None:
    with pytest.raises(ValueError, match="^an event is JSON$|^an event is an object with a type and data$"):
        Event.from_json(raw)


def test_the_two_event_refusals_are_told_apart() -> None:
    with pytest.raises(ValueError, match="^an event is JSON$"):
        Event.from_json("{")
    with pytest.raises(ValueError, match="^an event is an object with a type and data$"):
        Event.from_json("[1]")


# --- the reader -------------------------------------------------------------------------------------------------------


def test_join_builds_paths_from_names_and_positions() -> None:
    assert join("", "script") == "script"
    assert join("script", 2) == "script[2]"
    assert join("script[2]", "say") == "script[2].say"
    assert str(SpecError("bad_type", "script[2].say")) == "script[2].say: bad_type"
    assert str(SpecError("bad_type", "")) == "(root): bad_type"


def test_an_object_is_checked_for_required_and_unknown_keys_without_quoting_them() -> None:
    reader = Reader()
    assert reader.obj({"a": 1, "secret key": 2}, "x", required=("a", "b"), optional=("c",)) == {"a": 1, "secret key": 2}
    assert reader.errors == [SpecError("missing_field", "x.b"), SpecError("unknown_field", "x")]
    assert "secret" not in repr(reader.errors)


def test_a_non_object_is_a_bad_type_and_a_clean_object_has_no_error() -> None:
    reader = Reader()
    assert reader.obj([], "x") is None and reader.errors == [SpecError("bad_type", "x")]
    clean = Reader()
    assert clean.obj({"a": 1}, "", required=("a",)) == {"a": 1} and clean.errors == []
    assert clean.invalid() is None


def test_a_non_text_key_is_an_unknown_field() -> None:
    reader = Reader()
    reader.obj({1: "a"}, "x", optional=("a",))
    assert reader.errors == [SpecError("unknown_field", "x")]


def test_text_checks_type_emptiness_length_pattern_and_choices() -> None:
    reader = Reader()
    assert reader.text("ok", "t", max_len=5) == "ok"
    assert reader.text(3, "t") is None
    assert reader.text("  ", "t") is None
    assert reader.text("toolong", "t", max_len=3) is None
    assert reader.text("abc", "t", pattern=r"\d+") is None
    assert reader.text("c", "t", choices=("a", "b")) is None
    assert reader.text("a", "t", choices=("a", "b")) == "a"
    assert [e.code for e in reader.errors] == ["bad_type", "empty", "too_long", "bad_value", "bad_value"]
    assert reader.text("x" * 200, "t") == "x" * 200
    assert reader.text("x" * 201, "t") is None


def test_integer_rejects_bools_floats_and_out_of_range() -> None:
    reader = Reader()
    assert reader.integer(3, "n", minimum=1, maximum=3) == 3
    assert reader.integer(True, "n") is None
    assert reader.integer(1.5, "n") is None
    assert reader.integer(0, "n", minimum=1) is None
    assert reader.integer(4, "n", maximum=3) is None
    assert [e.code for e in reader.errors] == ["bad_type", "bad_type", "bad_value", "bad_value"]
    assert reader.integer(1, "n", minimum=1) == 1


def test_real_accepts_ints_and_refuses_bools_nan_infinity_and_huge_ints() -> None:
    reader = Reader()
    assert reader.real(2, "r", minimum=1.0, maximum=2.0) == 2.0
    assert isinstance(reader.real(2, "r"), float)
    assert reader.real("1", "r") is None
    assert reader.real(False, "r") is None
    assert reader.real(float("nan"), "r") is None
    assert reader.real(float("inf"), "r") is None
    assert reader.real(10**400, "r") is None
    assert reader.real(0.5, "r", minimum=0.6) is None
    assert reader.real(0.7, "r", maximum=0.6) is None
    assert [e.code for e in reader.errors] == ["bad_type", "bad_type", "bad_value", "bad_value", "bad_value", "bad_value", "bad_value"]
    assert reader.real(0.5, "r", minimum=0.5, maximum=0.5) == 0.5


def test_flag_and_items_and_unique() -> None:
    reader = Reader()
    assert reader.flag(True, "f") is True and reader.flag(False, "f") is False
    assert reader.flag(1, "f") is None
    assert reader.items([1, 2], "i", min_items=1, max_items=2) == [1, 2]
    assert reader.items((1,), "i") is None
    assert reader.items([], "i", min_items=1) is None
    assert reader.items([1, 2, 3], "i", max_items=2) is None
    assert reader.items([1], "i", min_items=2) is None
    assert reader.unique([1, 2], "u") and not reader.unique([1, 1], "u")
    assert [e.code for e in reader.errors] == ["bad_type", "bad_type", "empty", "too_many", "too_few", "duplicate"]


def test_invalid_names_the_first_error_and_counts_the_rest() -> None:
    reader = Reader()
    reader.fail("bad_type", "a")
    assert str(reader.invalid()) == "a: bad_type"
    reader.fail("empty", "b")
    assert str(reader.invalid()) == "a: bad_type (and 1 more)"
    assert isinstance(reader.invalid(), Invalid)
    assert math.isfinite(1.0)
