"""The shared kernel's edges, pinned: every refusal with its exact message, the fields of a generated id worked out bit by bit, the depth and the
shapes `EventEnvelope` accepts, the form of its JSON, the clock's default and its arithmetic (specs/009-platform T010; constitution, Domain
Modelling Rules). A message is what a caller reads when a value is refused, and it never quotes the value. Synthetic values only."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from arkacademy.shared.childdata import ChildDataError, Frame, GuardianContact, Interests, Nickname, RedactedText, Transcript
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.events import EventEnvelope
from arkacademy.shared.ids import SequentialIds, Uuid7Generator, require_id
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope, LearnerScope, ScopeError


def refused(make: Callable[[], object], message: str, kind: type[Exception] = ValueError) -> None:
    with pytest.raises(kind, match="^" + re.escape(message) + "$"):
        make()


# --- ids ---------------------------------------------------------------------------------------------------------------------------------


def test_an_id_that_is_not_one_says_so_in_the_words_it_was_asked_in_and_in_its_own_by_default() -> None:
    refused(lambda: require_id(""), "an id is a short identifier")
    refused(lambda: require_id("x y", "a prefix"), "a prefix is a short identifier")
    refused(lambda: SequentialIds("two words"), "a prefix is a short identifier")
    assert SequentialIds().new() == "id-1"  # the prefix is `id` unless one is given
    generated = SequentialIds("run")
    assert [generated.new(), generated.new()] == ["run-1", "run-2"]


def fields_of(text: str) -> dict[str, int]:
    value = uuid.UUID(text).int
    return {"ms": value >> 80, "version": (value >> 76) & 0xF, "counter": (value >> 64) & 0xFFF, "variant": (value >> 62) & 0x3, "tail": value & ((1 << 62) - 1)}


def counting_bytes(n: int) -> bytes:
    """1, 2, 3, ... as many bytes as asked for: the value of a read says how many bytes it read."""
    return bytes(range(1, n + 1))


def test_a_uuid7s_fields_are_the_time_the_version_a_counter_the_variant_and_the_tail_of_what_was_read() -> None:
    first = Uuid7Generator(now_ms=lambda: 0, random_bytes=counting_bytes).new()
    fields = fields_of(first)
    assert fields["ms"] == 0 and fields["version"] == 7 and fields["variant"] == 0b10  # a clock at zero is time zero, not time one
    assert fields["counter"] == 0x0102 & 0x7FF  # two bytes, masked to leave room to count up
    assert fields["tail"] == 0x0102030405060708  # eight bytes, and the high two bits belong to the variant
    ones = Uuid7Generator(now_ms=lambda: 5, random_bytes=lambda n: b"\xff" * n).new()
    fields = fields_of(ones)
    assert fields["tail"] == (1 << 62) - 1 and fields["variant"] == 0b10 and fields["counter"] == 0x7FF and fields["ms"] == 5
    zeros = fields_of(Uuid7Generator(now_ms=lambda: 5, random_bytes=lambda n: b"\x00" * n).new())
    assert zeros["tail"] == 0 and zeros["counter"] == 0


def test_a_uuid7s_counter_counts_up_by_one_within_a_millisecond_and_rolls_the_millisecond_over_after_its_last_value() -> None:
    generator = Uuid7Generator(now_ms=lambda: 1000, random_bytes=lambda n: b"\x07\xff"[:n] if n == 2 else b"\x00" * n)
    start = 0x7FF
    seen = [fields_of(generator.new()) for _ in range(0xFFF - start + 1)]  # 0x7FF up to 0xFFF
    assert [f["counter"] for f in seen] == list(range(start, 0xFFF + 1)) and {f["ms"] for f in seen} == {1000}  # 0xFFF is a value of the counter
    rolled = fields_of(generator.new())
    assert (rolled["ms"], rolled["counter"]) == (1001, 0)  # past the last value the millisecond moves on by one and the counter starts again
    after = fields_of(generator.new())
    assert (after["ms"], after["counter"]) == (1001, 1)


def test_a_uuid7_holds_forty_eight_bits_of_time_and_no_more() -> None:
    wrapped = fields_of(Uuid7Generator(now_ms=lambda: 2**48 + 5, random_bytes=counting_bytes).new())
    assert wrapped["ms"] == 5  # the time is taken modulo 2**48, as the layout says


# --- the clock ---------------------------------------------------------------------------------------------------------------------------


def test_a_manual_clock_starts_at_the_first_morning_of_the_pilot_unless_told_otherwise_and_adds_up() -> None:
    clock = ManualClock()
    assert clock.now() == datetime(2027, 1, 18, 0, 0, tzinfo=UTC) and clock.monotonic() == 0.0
    clock.advance(1.5)
    clock.advance(2.0)
    clock.advance(0)  # no time is a time that may pass
    assert clock.monotonic() == 3.5 and clock.now() == datetime(2027, 1, 18, 0, 0, 3, 500_000, tzinfo=UTC)
    refused(lambda: clock.advance(-0.001), "time does not go back")
    refused(lambda: clock.advance(float("nan")), "time does not go back")
    started = ManualClock(datetime(2030, 5, 6, 7, 8, tzinfo=UTC))
    assert started.now() == datetime(2030, 5, 6, 7, 8, tzinfo=UTC)


def test_a_clock_starts_at_a_utc_time_and_says_so() -> None:
    refused(lambda: ManualClock(datetime(2027, 1, 18)), "a clock starts at a UTC time")
    refused(lambda: ManualClock(datetime(2027, 1, 18, tzinfo=timezone(timedelta(hours=9)))), "a clock starts at a UTC time")


# --- results and scopes --------------------------------------------------------------------------------------------------------------------


def test_a_rejection_code_is_letters_digits_underscores_and_hyphens() -> None:
    for code in ("unknown_item", "not-allowed", "a1", "x_y-z"):
        assert Rejection(code).code == code
    for bad in ("", "has space", "dot.ted", "a b_c", "semi;colon", "_", "-", "_-_"):  # separators alone are not a word
        refused(lambda bad=bad: Rejection(bad), "a rejection code is a short identifier")


def test_a_scope_says_which_of_its_ids_is_not_one_and_that_a_childs_set_is_a_frozenset() -> None:
    refused(lambda: LearnerScope(""), "a child id is a short identifier")
    refused(lambda: GuardianScope("", frozenset()), "a guardian id is a short identifier")
    refused(lambda: GuardianScope("guardian-1", {"child-1"}), "child_ids is a frozenset")  # type: ignore[arg-type]
    refused(lambda: GuardianScope("guardian-1", frozenset({"child 1"})), "a child id is a short identifier")
    scope = GuardianScope("guardian-1", frozenset({"child-1"}))
    refused(lambda: scope.learner("child-2"), "the child is not in this guardian's scope", ScopeError)
    assert scope.learner("child-1") == LearnerScope("child-1")


# --- child data ----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "name"), [(Transcript("synthetic words"), "Transcript"), (Nickname("Mimi"), "Nickname"),
                                              (Interests(("trains",)), "Interests"), (Frame(b"\x01\x02"), "Frame"),
                                              (GuardianContact("synthetic@example.test"), "GuardianContact"), (RedactedText("a b"), "RedactedText")])
def test_child_data_refuses_to_become_text_serialised_or_confused_with_another_kind_and_names_its_type(value: Any, name: str) -> None:
    refused(lambda: str(value), f"{name} cannot be turned into text; reveal() it where it is needed", ChildDataError)
    refused(lambda: f"{value}", f"{name} cannot be formatted; reveal() it where it is needed", ChildDataError)
    refused(lambda: value.__reduce__(), f"{name} is not serializable", TypeError)
    assert hash(value) == hash((name, value.reveal())) and value == type(value)(value.reveal())
    assert repr(value).startswith(f"<{name} ") and "synthetic" not in repr(value)


def test_two_kinds_of_child_data_with_the_same_value_are_different_values_with_different_hashes() -> None:
    assert Transcript("same") != RedactedText("same") and hash(Transcript("same")) != hash(RedactedText("same"))
    assert Nickname("same") != Transcript("same")


def test_child_data_says_what_it_takes_when_it_is_refused() -> None:
    refused(lambda: Transcript(""), "a transcript is a non-empty text of at most 2000 characters")
    refused(lambda: Transcript("x" * 2001), "a transcript is a non-empty text of at most 2000 characters")
    refused(lambda: Nickname("x" * 41), "a nickname is a non-empty text of at most 40 characters")
    refused(lambda: GuardianContact(" "), "a guardian's contact is a non-empty text of at most 254 characters")
    refused(lambda: Interests(["a"]), "interests are at most twenty non-empty strings, in a tuple")  # type: ignore[arg-type]
    refused(lambda: Interests(("a",) * 21), "interests are at most twenty non-empty strings, in a tuple")
    refused(lambda: Interests((" ",)), "interests are at most twenty non-empty strings, in a tuple")
    refused(lambda: Frame(b""), "a frame is non-empty bytes")
    refused(lambda: Frame("text"), "a frame is non-empty bytes")  # type: ignore[arg-type]
    assert len(Transcript("x" * 2000).reveal()) == 2000 and len(Interests(("a",) * 20).reveal()) == 20


# --- the event envelope ---------------------------------------------------------------------------------------------------------------------


AT = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)


def envelope(**changes: Any) -> EventEnvelope:
    fields: dict[str, Any] = {"event_id": "evt-1", "stream_id": "stream-1", "seq": 0, "type": "Started", "version": 1, "occurred_at": AT, "data": {}}
    return EventEnvelope(**{**fields, **changes})


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"event_id": ""}, "an event id is a short identifier"),
        ({"stream_id": "x y"}, "a stream id is a short identifier"),
        ({"seq": -1}, "seq is a non-negative integer"),
        ({"seq": True}, "seq is a non-negative integer"),
        ({"seq": 1.5}, "seq is a non-negative integer"),
        ({"type": "bad type"}, "an event type is a name"),
        ({"type": "1Started"}, "an event type is a name"),
        ({"type": 5}, "an event type is a name"),
        ({"version": 0}, "a version is a positive integer"),
        ({"version": True}, "a version is a positive integer"),
        ({"version": "1"}, "a version is a positive integer"),
        ({"occurred_at": datetime(2027, 1, 18)}, "occurred_at is a UTC time"),
        ({"occurred_at": datetime(2027, 1, 18, tzinfo=timezone(timedelta(hours=9)))}, "occurred_at is a UTC time"),
        ({"occurred_at": "2027-01-18"}, "occurred_at is a UTC time"),
        ({"data": []}, "data is a JSON object"),
        ({"data": {"x": float("nan")}}, "data is a JSON object"),
    ],
)
def test_an_envelope_that_is_not_one_says_which_field_is_wrong(changes: dict[str, Any], message: str) -> None:
    refused(lambda: envelope(**changes), message)


def test_the_limits_an_envelope_accepts() -> None:
    assert envelope(seq=0).seq == 0 and envelope(version=1).version == 1 and envelope(type="A" + "b" * 63).type == "A" + "b" * 63
    assert envelope(occurred_at=datetime(2027, 1, 18, 9, tzinfo=timezone(timedelta(0)))).occurred_at.utcoffset() == timedelta(0)


def nested(levels: int, wrap: Callable[[Any], Any]) -> Any:
    value: Any = 1
    for _ in range(levels):
        value = wrap(value)
    return value


@pytest.mark.parametrize("wrap", [lambda inner: [inner], lambda inner: (inner,), lambda inner: {"k": inner}])
def test_data_may_be_nested_nineteen_levels_deep_under_its_own_object_and_no_deeper(wrap: Callable[[Any], Any]) -> None:
    assert envelope(data={"k": nested(19, wrap)}).data  # the leaf is at depth 20
    refused(lambda: envelope(data={"k": nested(20, wrap)}), "data is a JSON object")  # at depth 21
    refused(lambda: envelope(data={"k": nested(40, wrap)}), "data is a JSON object")


def test_every_element_of_a_list_and_every_value_of_an_object_must_be_json_too() -> None:
    assert envelope(data={"words": ["a", 1, None, True, 1.5, [2], {"x": 3}], "pair": (1, 2)}).data["pair"] == (1, 2)
    for bad in (float("inf"), object(), {1, 2}, b"bytes", datetime(2027, 1, 18)):
        refused(lambda bad=bad: envelope(data={"x": [bad]}), "data is a JSON object")
        refused(lambda bad=bad: envelope(data={"x": [[bad]]}), "data is a JSON object")
        refused(lambda bad=bad: envelope(data={"x": {"y": bad}}), "data is a JSON object")
        refused(lambda bad=bad: envelope(data={"x": (1, bad)}), "data is a JSON object")
    refused(lambda: envelope(data={"x": {1: "key that is not text"}}), "data is a JSON object")
    refused(lambda: envelope(data={1: "key that is not text"}), "data is a JSON object")


def test_an_envelope_is_json_in_sorted_compact_form_with_the_words_as_written() -> None:
    text = envelope(data={"z": "사과", "a": [1, {"b": None}]}, type="Spoke", version=2, seq=3, event_id="e-1", stream_id="s-1").to_json()
    assert text == (
        '{"data":{"a":[1,{"b":null}],"z":"사과"},"event_id":"e-1","occurred_at":"2027-01-18T00:00:00+00:00","seq":3,"stream_id":"s-1",'
        '"type":"Spoke@v2"}'
    )
    assert EventEnvelope.from_json(text) == envelope(data={"z": "사과", "a": [1, {"b": None}]}, type="Spoke", version=2, seq=3, event_id="e-1", stream_id="s-1")


def test_an_envelope_whose_data_was_changed_after_it_was_made_to_hold_a_non_number_cannot_be_written() -> None:
    made = envelope(data={"x": 1.5})
    made.data["x"] = float("nan")  # the dict is the caller's to change; the writer does not trust it
    with pytest.raises(ValueError, match="Out of range float values are not JSON compliant"):
        made.to_json()


def test_an_envelope_read_back_is_in_utc_whatever_the_machine_says_the_local_time_is(monkeypatch: pytest.MonkeyPatch) -> None:
    text = '{"data":{},"event_id":"e-1","occurred_at":"2027-01-18T09:00:00+09:00","seq":0,"stream_id":"s-1","type":"Started@v1"}'
    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    try:
        read = EventEnvelope.from_json(text)
        assert read.occurred_at == datetime(2027, 1, 18, 0, 0, tzinfo=UTC) and read.occurred_at.utcoffset() == timedelta(0)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_the_class_operator_scopes_name_their_ids_and_no_child_and_a_child_repository_refuses_them() -> None:
    from arkacademy.shared.scope import ClassScope, OperatorScope, require_child_scope

    refused(lambda: OperatorScope(""), "an operator id is a short identifier")
    refused(lambda: ClassScope("", "op-1"), "a class id is a short identifier")  # type: ignore[arg-type]
    refused(lambda: ClassScope("class-1", "bad id"), "an operator id is a short identifier")  # type: ignore[arg-type]
    scope = ClassScope("class-1", "op-1")  # type: ignore[arg-type]
    assert scope.operator == OperatorScope("op-1")  # type: ignore[arg-type]
    assert not hasattr(scope, "child_ids") and not hasattr(scope, "learner")
    for bad in (scope, scope.operator):
        refused(lambda bad=bad: require_child_scope(bad), "a class operator's scope reaches no child's record", ScopeError)
    refused(lambda: require_child_scope("x"), "a scope is a LearnerScope or a GuardianScope", TypeError)
    assert require_child_scope(LearnerScope("child-1")) == LearnerScope("child-1")
    guardian = GuardianScope("guardian-1", frozenset({"child-1"}))
    assert require_child_scope(guardian) is guardian
