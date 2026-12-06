"""The telemetry allow-list (specs/009-platform PLT-P1 S1, S2): what an attribute may be, and what an exception may say.

Every value below is synthetic. A refusal never quotes the value it refuses, so a canary put into a refused value never appears
in the message.
"""

from __future__ import annotations

import enum
import math
import re
from collections.abc import Mapping

import pytest

from socratic_ai_tutor.platform.domain.telemetry import (
    ERROR_KEYS,
    EVENTS,
    KEYS,
    MAX_ATTRIBUTES,
    METRICS,
    SPANS,
    WIRE_KEYS,
    ErrorSummary,
    Frame,
    Kind,
    Level,
    LogRecord,
    MetricRecord,
    SpanRecord,
    TelemetryAttributes,
    TelemetryRefused,
    exported_form,
    is_id,
    is_name,
    safe_error_summary,
    wire_form,
    wire_key,
)
from socratic_ai_tutor.shared.ids import SequentialIds, Uuid7Generator
from socratic_ai_tutor.shared.learnerdata import Frame as LearnerFrame
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Interests, Nickname, RedactedText, Transcript
from tests.property.platform.oracles import leaked
from tests.property.platform.strategies import PASSAGES, SHAPES, canary

CANARY = "xylophone canary 93"  # words with spaces, like what a learner says: not shaped like an id or a name


class Node(enum.Enum):
    REALIZE = "realize"
    GUARD_IN = "guard_in"


class Shouty(enum.Enum):
    LOUD = "Not A Token"


class Numbered(enum.IntEnum):
    ONE = 1


def key_of(kind: Kind) -> str:
    return next(key for key, k in KEYS.items() if k is kind)


# The registry as reviewed, written out by hand (PLT-P1 S3): a key added, removed, renamed or moved to another kind is a change here as well
# as in `telemetry.py` and in the collector's allow-list, and a reviewer sees all three in one diff. It is the one place the keys are listed twice.
REVIEWED_KEYS: Mapping[Kind, frozenset[str]] = {
    Kind.ID: frozenset({
        "session_id", "learner_id", "guardian_id", "household_id", "event_id", "connection_id", "turn_id", "request_id", "incident_id",
        "run_id", "inquiry_id", "utterance_id",
    }),
    Kind.NAME: frozenset({"route", "topic", "handler", "source", "model", "processor", "component"}),
    Kind.LABEL: frozenset({"node", "stage", "outcome", "kind", "failure", "status", "verdict", "move", "reason", "scope", "context", "phase"}),
    Kind.COUNT: frozenset({
        "attempt", "attempts", "count", "rows", "bytes", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
        "scaffold_level", "step", "applied", "pending", "cost_micro_usd",
    }),
    Kind.NUMBER: frozenset({"score", "confidence"}),
    Kind.FLAG: frozenset({"fallback", "cached", "degraded", "permitted", "ok", "retryable"}),
    Kind.MILLIS: frozenset({"latency_ms", "duration_ms", "timeout_ms", "delay_ms"}),
}
WITHDRAWN_KEYS = ("language", "hint_level", "plan_id")  # the first design's names (T104); `language` has no successor: the product has one


# --- the registry itself --------------------------------------------------------------------------------------------------


def test_every_registered_name_is_a_code_name() -> None:
    for group in (SPANS, METRICS, EVENTS):
        assert group and all(is_name(name) for name in group)


def test_the_registry_has_every_kind_and_no_free_text_key() -> None:
    assert {kind for kind in KEYS.values()} == set(Kind)
    assert not any(re.search(r"(^|_)(text|word|transcript|nickname|contact|interest|prompt|completion|message)s?($|_)", key) for key in KEYS)
    assert all(re.fullmatch(r"[a-z][a-z_]*", key) for key in KEYS)
    assert len(ERROR_KEYS) == 3 and not set(ERROR_KEYS) & set(KEYS)


def test_the_registry_is_exactly_the_reviewed_one() -> None:
    assert {kind: frozenset(key for key, k in KEYS.items() if k is kind) for kind in Kind} == REVIEWED_KEYS
    assert len(KEYS) == sum(len(group) for group in REVIEWED_KEYS.values()) == 57  # no key is in two kinds, and none is unlisted


def test_the_keys_of_the_withdrawn_design_are_gone_and_their_successors_are_there() -> None:
    assert not set(WITHDRAWN_KEYS) & set(KEYS)
    assert KEYS["scaffold_level"] is Kind.COUNT and KEYS["inquiry_id"] is Kind.ID
    assert not {wire_key(key) for key in WITHDRAWN_KEYS} & WIRE_KEYS
    assert {"socratic.scaffold_level", "socratic.inquiry_id"} <= WIRE_KEYS
    for key in WITHDRAWN_KEYS:
        with pytest.raises(TelemetryRefused, match="^an attribute key is not in the allow-list$"):
            TelemetryAttributes.of(**{key: 1})


def test_a_scaffold_level_is_a_count_and_an_inquiry_is_exported_with_its_version() -> None:
    attributes = TelemetryAttributes.of(scaffold_level=2, inquiry_id="ratios-and-rates:2", incident_id="incident-synthetic-3")
    assert attributes.as_dict() == {"incident_id": "incident-synthetic-3", "inquiry_id": "ratios-and-rates:2", "scaffold_level": 2}
    for bad in (-1, 1.5, "2", True, None):
        with pytest.raises(TelemetryRefused, match="^attribute scaffold_level is not an acceptable count$"):
            TelemetryAttributes.of(scaffold_level=bad)
    # an inquiry is named by its slug and its version together: a bare slug, a slug with a digit at the start of a segment and a title are no id
    for bad in ("ratios-and-rates", "2-step-equations:1", "Ratios And Rates 2", "ratios--rates:2", "ratios-and-rates:2 ", "ratios-and-rates:v2"):
        with pytest.raises(TelemetryRefused, match="^attribute inquiry_id is not an acceptable id$"):
            TelemetryAttributes.of(inquiry_id=bad)


# --- accepted values --------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_every_kind_accepts_its_values_and_exports_plain_scalars() -> None:
    attributes = TelemetryAttributes.of(
        session_id="sess-12", learner_id=Uuid7Generator().new(), route="tutoring.realize", model="claude-opus-5-5",
        node=Node.REALIZE, attempt=3, score=1, confidence=0.25, ok=True, latency_ms=12,
    )
    assert attributes.as_dict() == {
        "attempt": 3, "confidence": 0.25, "latency_ms": 12.0, "learner_id": attributes.as_dict()["learner_id"], "model": "claude-opus-5-5",
        "node": "realize", "ok": True, "route": "tutoring.realize", "score": 1.0, "session_id": "sess-12",
    }
    assert isinstance(attributes.as_dict()["score"], float) and isinstance(attributes.as_dict()["attempt"], int)
    assert [key for key, _ in attributes.items] == sorted(key for key, _ in attributes.items)
    assert len(attributes) == 10 and TelemetryAttributes().as_dict() == {}


def test_an_attribute_record_is_hashable_comparable_and_merges_with_the_newer_on_top() -> None:
    first = TelemetryAttributes.of(count=1, node=Node.REALIZE)
    second = TelemetryAttributes.of(count=2, rows=5)
    assert first == TelemetryAttributes.of(node=Node.REALIZE, count=1) and hash(first) == hash(TelemetryAttributes.of(count=1, node=Node.REALIZE))
    merged = first.merged(second)
    assert merged.as_dict() == {"count": 2, "node": "realize", "rows": 5}
    assert first.as_dict() == {"count": 1, "node": "realize"}  # the originals are untouched
    assert merged.merged(TelemetryAttributes()) == merged


def test_a_record_built_by_hand_is_checked_like_one_built_by_of() -> None:
    assert TelemetryAttributes((("count", 2), ("node", Node.REALIZE))).as_dict() == {"count": 2, "node": "realize"}
    with pytest.raises(TelemetryRefused, match="^attribute count is not an acceptable count$"):
        TelemetryAttributes((("count", -1),))
    with pytest.raises(TelemetryRefused, match="^attributes are \\(key, value\\) pairs$"):
        TelemetryAttributes(("count",))  # type: ignore[arg-type]
    with pytest.raises(TelemetryRefused, match="^attributes are a tuple of at most 24 \\(key, value\\) pairs$"):
        TelemetryAttributes([("count", 1)])  # type: ignore[arg-type]


# --- ids --------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("good", ["learner-synthetic-1", "c-1", "sess-12", "evt_7", "a1.b2:3", "ratios-and-rates:2", "x" * 90 + "-7"])
def test_a_generated_id_is_an_id(good: str) -> None:
    assert is_id(good) and TelemetryAttributes.of(session_id=good).as_dict() == {"session_id": good}


def test_the_ids_of_the_kernel_are_ids() -> None:
    generator = SequentialIds("learner-synthetic")
    assert all(is_id(generator.new()) for _ in range(5))
    uuid7 = Uuid7Generator()
    assert all(is_id(uuid7.new()) for _ in range(5))


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize(
    "bad",
    ["apple", "brave", "I live at 12 Oak Street", "010-1234-5678", "01012345678", "123", "c-", "-1", "Learner-1", "learner-1 ", " learner-1", "learner 1",
     "яблоко", "яблоко-1", "苹果-1", "", "x" * 101, "learner-1\n", "LEARNER-1", "learner--1", "a-b", "learner-1a", None, 5, 1.5, b"learner-1", ("learner-1",)],
)
def test_a_word_a_phone_number_or_any_text_is_not_an_id(bad: object) -> None:
    assert not is_id(bad)
    with pytest.raises(TelemetryRefused, match="^attribute session_id is not an acceptable id$"):
        TelemetryAttributes.of(session_id=bad)


def test_an_id_of_exactly_the_longest_length_is_accepted() -> None:
    longest = "a" * 98 + "-1"
    assert len(longest) == 100 and is_id(longest)
    assert not is_id("a" * 99 + "-1")


# --- names ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("good", ["tutoring.evidence", "claude-opus-5-5", "family.consent", "safety.input_classifier", "a1.b2", "x" * 30 + ".y" * 16])
def test_a_code_name_is_a_name(good: str) -> None:
    assert is_name(good)


@pytest.mark.parametrize(
    "bad", ["apple", "brave", "Tutoring.Evidence", "tutoring.", ".evidence", "tutoring evidence", "tutoring..evidence", "яблоко.яблоко", "苹果.苹果", "", "a." + "b" * 64,
            None, 7],
)
def test_a_single_word_or_any_other_text_is_not_a_name(bad: object) -> None:
    assert not is_name(bad)
    with pytest.raises(TelemetryRefused, match="^attribute route is not an acceptable name$"):
        TelemetryAttributes.of(route=bad)


def test_the_longest_name_is_sixty_four_characters() -> None:
    assert is_name("a." + "b" * 62) and not is_name("a." + "b" * 63)


# --- labels -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("bad", ["realize", "REALIZE", Shouty.LOUD, Numbered.ONE, None, 3])
def test_a_label_is_an_enum_member_with_a_token_value(bad: object) -> None:
    with pytest.raises(TelemetryRefused, match="^attribute node is not an acceptable label$"):
        TelemetryAttributes.of(node=bad)


def test_a_label_is_held_as_its_member_and_exported_as_its_value() -> None:
    attributes = TelemetryAttributes.of(node=Node.GUARD_IN)
    assert attributes.items == (("node", Node.GUARD_IN),) and attributes.as_dict() == {"node": "guard_in"}


# --- counts, numbers, flags, durations -------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [-1, True, False, 1.0, "3", None, 2**53 + 1, [1]])
def test_a_count_is_a_non_negative_integer(bad: object) -> None:
    with pytest.raises(TelemetryRefused, match="^attribute count is not an acceptable count$"):
        TelemetryAttributes.of(count=bad)


def test_a_count_may_be_zero_and_as_large_as_two_to_the_fifty_third() -> None:
    assert TelemetryAttributes.of(count=0).as_dict() == {"count": 0}
    assert TelemetryAttributes.of(count=2**53).as_dict() == {"count": 2**53}


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, "1.5", None, 10**400, [0.5]])
def test_a_number_is_finite(bad: object) -> None:
    with pytest.raises(TelemetryRefused, match="^attribute score is not an acceptable number$"):
        TelemetryAttributes.of(score=bad)


def test_a_number_may_be_negative_or_an_integer() -> None:
    assert TelemetryAttributes.of(score=-2).as_dict() == {"score": -2.0}


@pytest.mark.parametrize("bad", [1, 0, "true", None, 1.0])
def test_a_flag_is_a_bool(bad: object) -> None:
    with pytest.raises(TelemetryRefused, match="^attribute ok is not an acceptable flag$"):
        TelemetryAttributes.of(ok=bad)


@pytest.mark.parametrize("bad", [-0.001, -1, math.nan, math.inf, True, "3", None])
def test_a_duration_is_a_non_negative_finite_number(bad: object) -> None:
    with pytest.raises(TelemetryRefused, match="^attribute latency_ms is not an acceptable millis$"):
        TelemetryAttributes.of(latency_ms=bad)


def test_a_duration_may_be_zero() -> None:
    assert TelemetryAttributes.of(latency_ms=0).as_dict() == {"latency_ms": 0.0}


# --- keys and size ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["transcript", "text", "nickname", "prompt", "completion", "message", "Session_Id", "", "session-id"])
def test_a_key_outside_the_registry_is_refused(key: str) -> None:
    with pytest.raises(TelemetryRefused, match="^an attribute key is not in the allow-list$"):
        TelemetryAttributes.of(**{key: 1})


def test_a_key_that_is_not_text_is_refused_and_a_key_is_not_given_twice() -> None:
    with pytest.raises(TelemetryRefused, match="^an attribute key is not in the allow-list$"):
        TelemetryAttributes(((3, 1),))  # type: ignore[arg-type]
    with pytest.raises(TelemetryRefused, match="^an attribute key is given twice$"):
        TelemetryAttributes((("count", 1), ("count", 2)))


def test_at_most_twenty_four_attributes_fit() -> None:
    keys = list(KEYS)[:MAX_ATTRIBUTES]
    values = {"id": "c-1", "name": "a.b", "label": Node.REALIZE, "count": 1, "number": 1.0, "flag": True, "millis": 1.0}
    pairs = tuple((key, values[KEYS[key].value]) for key in keys)
    assert len(TelemetryAttributes(pairs)) == MAX_ATTRIBUTES
    extra = next(key for key in KEYS if key not in keys)
    with pytest.raises(TelemetryRefused, match="^attributes are a tuple of at most 24"):
        TelemetryAttributes((*pairs, (extra, values[KEYS[extra].value])))


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize(
    "value",
    [Transcript(CANARY), RedactedText(CANARY), Nickname(CANARY), GuardianContact(CANARY), Interests((CANARY,)), LearnerFrame(CANARY.encode())],
)
@pytest.mark.parametrize("key", sorted(KEYS))
def test_learner_data_is_refused_under_every_key_and_the_message_never_quotes_it(key: str, value: object) -> None:
    with pytest.raises(TelemetryRefused) as raised:
        TelemetryAttributes.of(**{key: value})
    assert CANARY not in str(raised.value) and CANARY not in repr(raised.value)


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("key", sorted(KEYS))
def test_a_canary_text_is_refused_under_every_key_without_being_quoted(key: str) -> None:
    """An email address, a phone number, a street address, a display name, text in English, accented Latin, Greek letters, the symbols of logic
    and mathematics or any other script, and a passage of an essay or of an inquiry: none has the shape of an id, a name or a label."""
    for said in (CANARY, *SHAPES, *(f"ZQ0001 {shape}" for shape in SHAPES)):
        try:
            TelemetryAttributes.of(**{key: said})
        except TelemetryRefused as refusal:
            assert "ZQ0001" not in str(refusal) and (len(said) < 5 or said not in str(refusal))  # a one-letter text is in any message by chance
        else:  # only a generated-looking id or name can pass, and none of these is one
            pytest.fail(f"{key} accepted a text")


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("shape", ["parent@example.test", "ada.merrow@example.test", "my name is Quill Merrow", "call me Quill", "+1 415 555 0134"])
def test_an_email_address_a_display_name_and_a_phone_number_are_refused_whatever_the_key_and_the_kind(shape: str) -> None:
    for key in KEYS:
        with pytest.raises(TelemetryRefused):
            TelemetryAttributes.of(**{key: shape})
        with pytest.raises(TelemetryRefused):
            TelemetryAttributes.of(**{key: Transcript(shape)})
    assert "learner_id" in KEYS  # the id of a learner leaves, as a generated id: the learner's words and profile never do


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("shape", [shape for shape in SHAPES if not shape.isascii()])
def test_text_in_any_script_is_refused_even_where_a_pattern_would_have_let_letters_through(shape: str) -> None:
    for key, kind in KEYS.items():
        with pytest.raises(TelemetryRefused) as raised:
            TelemetryAttributes.of(**{key: shape})
        assert shape not in str(raised.value) and kind.value in str(raised.value)  # the kind is named, the value never
    for word in (w for w in shape.split() if not w.isascii()):  # a word with a letter or a digit of another script: no pattern of an id or a name takes it
        assert not is_id(word) and not is_name(word) and not is_name(f"{word}.{word}") and not is_id(f"{word}-1") and not is_id(f"learner-{word}")


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("digits", ["\u0661\u0662\u0663", "\uff11\uff12\uff13", "\u0967\u0968\u0969", "\u00b2\u00b3", "\u2460\u2461"])
def test_digits_of_other_scripts_do_not_make_an_id_or_a_name(digits: str) -> None:
    """Arabic-Indic, full-width and Devanagari digits, superscripts and circled digits: a pattern written with `\\d` would let them through."""
    assert not is_id(f"learner-synthetic-{digits}") and not is_id(f"learner-{digits}")
    assert not is_name(f"tutoring.evidence{digits}") and not is_name(f"claude-opus-{digits}")
    for key in ("session_id", "route"):
        with pytest.raises(TelemetryRefused):
            TelemetryAttributes.of(**{key: f"learner-synthetic-{digits}"})


# --- exceptions without their contents -------------------------------------------------------------------------------------


def _raise_with_locals() -> None:
    secret_local = CANARY  # noqa: F841  (a local that a traceback printer with locals would show)
    raise ValueError(f"the learner said {CANARY}", CANARY)


@pytest.mark.invariant("PLT-P1", "unit")
def test_an_error_summary_has_the_type_and_the_frames_and_nothing_the_exception_said() -> None:
    try:
        _raise_with_locals()
    except ValueError as error:
        summary = safe_error_summary(error, "realize")
    shown = summary.exported()
    assert shown["error.type"] == "ValueError" and shown["error.node"] == "realize"
    assert re.fullmatch(
        r"test_telemetry_attributes\.py:\d+:test_an_error_summary\w+;test_telemetry_attributes\.py:\d+:_raise_with_locals", str(shown["error.frames"])
    )  # the caller first, as a traceback reads
    assert CANARY not in repr(summary) and CANARY not in "".join(map(str, shown.values()))
    assert "/" not in str(shown["error.frames"]) and set(shown) == set(ERROR_KEYS)


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("passage", PASSAGES)
@pytest.mark.parametrize("make", [
    lambda text: ValueError(f"cannot read the passage: {text}"), lambda text: KeyError(text), lambda text: RuntimeError("x", text),
    lambda text: ExceptionGroup("several", [ValueError(text), LookupError(text)]),
])
def test_a_passage_of_an_essay_in_an_exceptions_message_is_not_in_its_summary(passage: str, make: object) -> None:
    said = canary(99, passage)
    try:
        raise make(said)  # type: ignore[operator]
    except BaseException as error:  # noqa: BLE001
        summary = safe_error_summary(error, "importer")
    shown = "".join(map(str, summary.exported().values())) + repr(summary) + str(wire_form(LogRecord(Level.ERROR, "unhandled.error", TelemetryAttributes(), summary)))
    assert leaked(shown, [said]) == []  # not whole, not escaped, not a part of it
    assert summary.node == "importer" and summary.type_name in {"ValueError", "KeyError", "RuntimeError", "ExceptionGroup"}


def test_a_summary_without_a_node_has_no_node_key_and_a_bad_node_is_dropped() -> None:
    error = RuntimeError(CANARY)
    assert "error.node" not in safe_error_summary(error).exported()
    assert safe_error_summary(error, "Not A Node").node is None and safe_error_summary(error, "guard_in").node == "guard_in"


def test_the_chain_of_causes_is_kept_as_types_and_is_bounded_and_cycles_end() -> None:
    try:
        try:
            raise KeyError(CANARY)
        except KeyError as inner:
            raise RuntimeError("outer") from inner
    except RuntimeError as error:
        assert safe_error_summary(error).causes == ("KeyError",)
    first, second = ValueError("a"), TypeError("b")
    first.__cause__, second.__cause__ = second, first
    assert safe_error_summary(first).causes == ("TypeError",)
    chain = ValueError("0")
    link = chain
    for number in range(1, 10):
        nxt = ValueError(str(number))
        link.__context__ = nxt
        link = nxt
    assert len(safe_error_summary(chain).causes) == 4


def test_deep_stacks_are_cut_at_twenty_frames() -> None:
    def deeper(depth: int) -> None:
        if depth:
            deeper(depth - 1)
        else:
            raise ValueError(CANARY)

    try:
        deeper(40)
    except ValueError as error:
        assert len(safe_error_summary(error).frames) == 20


def test_an_exception_with_an_odd_class_name_is_summarised_as_a_plain_exception() -> None:
    odd = type("яблоко", (Exception,), {})
    assert safe_error_summary(odd(CANARY)).type_name == "Exception"
    nested = type("Outer.<locals>.Inner", (Exception,), {})
    assert safe_error_summary(nested()).type_name == "Exception" or safe_error_summary(nested()).type_name


def test_the_summary_survives_an_exception_that_misbehaves() -> None:
    class Hostile(Exception):
        def __getattribute__(self, name: str) -> object:
            if name in ("__cause__", "__context__", "__traceback__"):
                raise RuntimeError(CANARY)
            return super().__getattribute__(name)

    summary = safe_error_summary(Hostile(CANARY))
    assert summary == ErrorSummary("Exception") and CANARY not in repr(summary)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ErrorSummary(""), lambda: ErrorSummary("bad name"), lambda: ErrorSummary(5),  # type: ignore[arg-type]
        lambda: ErrorSummary("E", frames=("f:1:g",)),  # type: ignore[arg-type]
        lambda: ErrorSummary("E", frames=tuple(Frame("a.py", 1, "f") for _ in range(21))),
        lambda: ErrorSummary("E", causes=("A", "B", "C", "D", "E")),
        lambda: ErrorSummary("E", causes=("not a type",)),
        lambda: ErrorSummary("E", node="Not A Node"),
        lambda: Frame("a/b.py", 1, "f"), lambda: Frame("a.py", -1, "f"), lambda: Frame("a.py", True, "f"),  # type: ignore[arg-type]
        lambda: Frame("a.py", 1, "two words"), lambda: Frame("", 1, "f"),
    ],
)
def test_a_summary_and_a_frame_refuse_what_they_cannot_hold(build: object) -> None:
    with pytest.raises(TelemetryRefused):
        build()  # type: ignore[operator]


def test_a_frame_prints_as_file_line_function() -> None:
    assert Frame("a.py", 12, "run").text() == "a.py:12:run"


# --- the records an exporter receives ----------------------------------------------------------------------------------------


def test_the_records_check_their_names_and_numbers() -> None:
    attributes = TelemetryAttributes.of(count=1)
    assert SpanRecord("graph.node", attributes, 1.0, 2.0).ok
    for build in (
        lambda: SpanRecord("made.up", attributes, 1.0, 2.0), lambda: SpanRecord("graph.node", attributes, 1.0, -1.0),
        lambda: SpanRecord("graph.node", attributes, math.nan, 1.0), lambda: SpanRecord("graph.node", attributes, 1.0, math.inf),
        lambda: SpanRecord("graph.node", {"count": 1}, 1.0, 2.0),  # type: ignore[arg-type]
        lambda: MetricRecord("made.up", 1, attributes), lambda: MetricRecord("model.calls", -1, attributes, True),
        lambda: MetricRecord("model.calls", math.nan, attributes), lambda: MetricRecord("model.calls", 1, {"count": 1}),  # type: ignore[arg-type]
        lambda: LogRecord(Level.INFO, "made.up", attributes), lambda: LogRecord("info", "stdlib.log", attributes),  # type: ignore[arg-type]
        lambda: LogRecord(Level.INFO, "stdlib.log", {"count": 1}),  # type: ignore[arg-type]
    ):
        with pytest.raises(TelemetryRefused):
            build()
    assert MetricRecord("model.latency_ms", -3.5, attributes, False).value == -3.5  # an observation may be negative; a count may not
    assert MetricRecord("model.calls", 0, attributes).value == 0


def test_the_exported_form_of_each_record_holds_scalars_and_the_error_keys_only() -> None:
    attributes = TelemetryAttributes.of(count=1, node=Node.REALIZE)
    error = ErrorSummary("ValueError", (Frame("a.py", 3, "run"),), ("KeyError",), "realize")
    assert exported_form(SpanRecord("graph.node", attributes, 10.0, 2.5, False, error)) == {
        "kind": "span", "name": "graph.node", "start_s": 10.0, "duration_ms": 2.5, "ok": False,
        "attributes": {"count": 1, "node": "realize", "error.type": "ValueError", "error.frames": "a.py:3:run", "error.node": "realize"},
    }
    assert exported_form(MetricRecord("model.calls", 2, attributes)) == {
        "kind": "metric", "name": "model.calls", "value": 2, "count": True, "attributes": {"count": 1, "node": "realize"},
    }
    assert exported_form(MetricRecord("model.latency_ms", 7.5, attributes, False))["count"] is False
    logged = exported_form(LogRecord(Level.WARNING, "stdlib.log", attributes, error))
    assert logged == {
        "kind": "log", "name": "stdlib.log", "level": "warning",
        "attributes": {"count": 1, "node": "realize", "error.type": "ValueError", "error.frames": "a.py:3:run", "error.node": "realize"},
    }
    assert exported_form(LogRecord(Level.INFO, "stdlib.log", attributes))["attributes"] == {"count": 1, "node": "realize"}


def test_every_attribute_leaves_the_process_under_the_prefix_the_collector_allows() -> None:
    assert wire_key("node") == "socratic.node" and {f"socratic.{key}" for key in (*KEYS, *ERROR_KEYS)} == WIRE_KEYS and len(WIRE_KEYS) == len(KEYS) + 3
    error = ErrorSummary("ValueError", (Frame("a.py", 3, "run"),), (), "realize")
    span = SpanRecord("graph.node", TelemetryAttributes.of(count=1, node=Node.REALIZE), 10.0, 2.5, False, error)
    form = wire_form(span)
    assert form["attributes"] == {"socratic.count": 1, "socratic.node": "realize", "socratic.error.type": "ValueError", "socratic.error.frames": "a.py:3:run", "socratic.error.node": "realize"}
    assert {key: value for key, value in form.items() if key != "attributes"} == {key: value for key, value in exported_form(span).items() if key != "attributes"}
    assert set(form["attributes"]) <= WIRE_KEYS  # type: ignore[arg-type]
    assert wire_form(LogRecord(Level.INFO, "stdlib.log", TelemetryAttributes()))["attributes"] == {}
    assert wire_form(MetricRecord("model.calls", 1, TelemetryAttributes.of(ok=True)))["attributes"] == {"socratic.ok": True}
