"""The refusals of telemetry's value types with their exact messages, the edge of each limit, and the odd cases of an error's summary: a class
declared inside a function, a file or a function whose name is not plain ASCII, a chain of causes that loops, an explicit cause beside an
implicit context, a line number out of range (specs/009-platform PLT-P1 S1, S2, PLT-D19). A refusal never quotes its value, so each message
is the same whole text whatever was refused. Synthetic values only."""

from __future__ import annotations

import math
import types
from collections.abc import Callable
from typing import Any

import pytest

from socratic_ai_tutor.platform.domain.telemetry import (
    MAX_LINE,
    ErrorSummary,
    Frame,
    Level,
    LogRecord,
    MetricRecord,
    SpanRecord,
    TelemetryAttributes,
    TelemetryRefused,
    safe_error_summary,
)

NONE = TelemetryAttributes()


class Outer:
    class Inner(Exception):
        pass


def refused(make: Callable[[], object], message: str) -> None:
    with pytest.raises(TelemetryRefused) as raised:
        make()
    assert str(raised.value) == message


# --- attributes ----------------------------------------------------------------------------------------------------------------------


def test_attributes_are_pairs_of_a_registered_key_and_an_acceptable_value() -> None:
    pairs = "attributes are (key, value) pairs"
    refused(lambda: TelemetryAttributes((["route", "tutoring.realize"],)), pairs)  # type: ignore[arg-type]  # a list is not a pair
    refused(lambda: TelemetryAttributes((("route", "tutoring.realize", "extra"),)), pairs)
    refused(lambda: TelemetryAttributes((("route",),)), pairs)
    refused(lambda: TelemetryAttributes(("route",)), pairs)  # type: ignore[arg-type]
    refused(lambda: TelemetryAttributes([("route", "tutoring.realize")]), "attributes are a tuple of at most 24 (key, value) pairs")  # type: ignore[arg-type]
    key = "an attribute key is not in the allow-list"
    refused(lambda: TelemetryAttributes((("prompt", "x"),)), key)
    refused(lambda: TelemetryAttributes(((["route"], "tutoring.realize"),)), key)  # type: ignore[arg-type]  # an unhashable key is refused, not raised
    refused(lambda: TelemetryAttributes(((5, "tutoring.realize"),)), key)  # type: ignore[arg-type]
    refused(lambda: TelemetryAttributes((("route", "a sentence of words"),)), "attribute route is not an acceptable name")
    refused(lambda: TelemetryAttributes((("route", "a.b"), ("route", "c.d"))), "an attribute key is given twice")


def test_attributes_come_out_sorted_by_key() -> None:
    attributes = TelemetryAttributes((("route", "a.b"), ("count", 3), ("fallback", True), ("latency_ms", 12.5), ("handler", "x.y")))
    assert [key for key, _ in attributes.items] == ["count", "fallback", "handler", "latency_ms", "route"]
    assert attributes.as_dict() == {"count": 3, "fallback": True, "handler": "x.y", "latency_ms": 12.5, "route": "a.b"}


# --- a frame and an error's summary -----------------------------------------------------------------------------------------------------


def test_a_frame_is_a_file_name_a_line_and_a_function_name() -> None:
    message = "a frame is a file name, a line and a function name"
    refused(lambda: Frame("two words.py", 3, "f"), message)
    refused(lambda: Frame("a.py", 3, "two words"), message)
    refused(lambda: Frame("a.py", -1, "f"), message)
    refused(lambda: Frame("a.py", MAX_LINE + 1, "f"), message)
    refused(lambda: Frame("a.py", True, "f"), message)  # type: ignore[arg-type]
    refused(lambda: Frame("a.py", 3.0, "f"), message)  # type: ignore[arg-type]
    assert Frame("a.py", 0, "f").line == 0 and Frame("a.py", MAX_LINE, "f").line == MAX_LINE  # both edges are lines a frame can have
    assert Frame("a.py", 12, "<lambda>").text() == "a.py:12:<lambda>"


def test_an_error_summary_names_the_type_and_holds_few_frames_and_causes() -> None:
    frames = tuple(Frame("a.py", n, "f") for n in range(20))
    assert len(ErrorSummary("ValueError", frames).frames) == 20
    refused(lambda: ErrorSummary("two words"), "an error summary names the exception's type")
    refused(lambda: ErrorSummary(5), "an error summary names the exception's type")  # type: ignore[arg-type]
    refused(lambda: ErrorSummary("ValueError", (*frames, Frame("a.py", 99, "f"))), "an error summary holds at most 20 frames")
    refused(lambda: ErrorSummary("ValueError", ["x"]), "an error summary holds at most 20 frames")  # type: ignore[arg-type]
    refused(lambda: ErrorSummary("ValueError", ("not a frame",)), "an error summary holds at most 20 frames")  # type: ignore[arg-type]
    assert len(ErrorSummary("ValueError", causes=("A", "B", "C", "D")).causes) == 4
    refused(lambda: ErrorSummary("ValueError", causes=("A", "B", "C", "D", "E")), "an error summary holds at most 4 cause types")
    refused(lambda: ErrorSummary("ValueError", causes=("two words",)), "an error summary holds at most 4 cause types")
    refused(lambda: ErrorSummary("ValueError", node="Not A Token"), "a node is a lower-case token")
    refused(lambda: ErrorSummary("ValueError", node=5), "a node is a lower-case token")  # type: ignore[arg-type]
    assert ErrorSummary("ValueError", node="graph.node").exported() == {"error.type": "ValueError", "error.frames": "", "error.node": "graph.node"}


# --- records -------------------------------------------------------------------------------------------------------------------------


def test_a_span_has_a_registered_name_validated_attributes_a_start_and_a_duration() -> None:
    first = "a span has a registered name and validated attributes"
    refused(lambda: SpanRecord("not.registered", NONE, 1.0, 1.0), first)
    refused(lambda: SpanRecord("turn.latency", {"route": "a.b"}, 1.0, 1.0), first)  # type: ignore[arg-type]
    second = "a span has a start and a non-negative duration"
    refused(lambda: SpanRecord("turn.latency", NONE, math.nan, 1.0), second)
    refused(lambda: SpanRecord("turn.latency", NONE, 1.0, math.inf), second)
    refused(lambda: SpanRecord("turn.latency", NONE, 1.0, -0.001), second)
    refused(lambda: SpanRecord("turn.latency", NONE, "1.0", 1.0), second)  # type: ignore[arg-type]
    assert SpanRecord("turn.latency", NONE, 0.0, 0.0).duration_ms == 0.0  # a span that took no time is a span


def test_a_metric_has_a_registered_name_validated_attributes_and_a_finite_value() -> None:
    first = "a metric has a registered name and validated attributes"
    refused(lambda: MetricRecord("not.registered", 1, NONE), first)
    refused(lambda: MetricRecord("model.calls", 1, {"route": "a.b"}), first)  # type: ignore[arg-type]
    second = "a metric value is finite, and a count is not negative"
    refused(lambda: MetricRecord("model.calls", -1, NONE), second)
    refused(lambda: MetricRecord("model.calls", math.nan, NONE), second)
    refused(lambda: MetricRecord("model.latency_ms", math.inf, NONE, is_count=False), second)
    assert MetricRecord("model.calls", 0, NONE).value == 0  # a count of none
    assert MetricRecord("model.latency_ms", -2.5, NONE, is_count=False).value == -2.5  # an observation may be below zero


def test_a_log_record_has_a_level_a_registered_event_and_validated_attributes() -> None:
    message = "a log record has a level, a registered event and validated attributes"
    refused(lambda: LogRecord("warning", "model.failure", NONE), message)  # type: ignore[arg-type]
    refused(lambda: LogRecord(Level.WARNING, "not.registered", NONE), message)
    refused(lambda: LogRecord(Level.WARNING, "model.failure", {"route": "a.b"}), message)  # type: ignore[arg-type]
    assert LogRecord(Level.INFO, "model.failure", NONE).error is None


# --- what an error's summary makes of the odd ----------------------------------------------------------------------------------------------


def raised(error: BaseException) -> BaseException:
    try:
        raise error
    except BaseException as caught:  # noqa: BLE001  (a helper that hands back whatever was raised)
        return caught


def test_a_type_that_is_not_a_plain_name_is_summarised_as_exception_and_a_nested_one_by_its_dotted_name() -> None:
    def make() -> type[Exception]:
        class Local(Exception):
            pass

        return Local

    assert safe_error_summary(raised(make()("x"))).type_name == "Exception"  # `make.<locals>.Local` has characters no type name has
    assert [f.function for f in safe_error_summary(raised(make()("x"))).frames] == ["raised"]  # and the odd name costs the summary nothing else
    assert safe_error_summary(raised(Outer.Inner("x"))).type_name == "Outer.Inner"
    assert safe_error_summary(raised(ValueError("x"))).type_name == "ValueError"


def test_a_node_that_is_not_a_token_is_dropped_and_the_summary_keeps_its_type_and_frames() -> None:
    summary = safe_error_summary(raised(ValueError("x")), "Not A Node")
    assert summary.node is None and summary.type_name == "ValueError" and [f.function for f in summary.frames] == ["raised"]


def test_a_file_or_a_function_whose_name_is_not_plain_ascii_is_summarised_as_unknown() -> None:
    namespace: dict[str, Any] = {}
    code = compile("def naïve():\n    raise ValueError('x')\n", "dir with space/odd name.py", "exec")
    exec(code, namespace)
    try:
        namespace["naïve"]()
    except ValueError as error:
        frames = safe_error_summary(error).frames
    assert [(f.file, f.function) for f in frames][-1] == ("unknown", "unknown")  # `odd name.py` has a space; `naïve` has an ï
    ok = compile("def fine():\n    raise ValueError('x')\n", "dir/fine_file-1.py", "exec")
    exec(ok, namespace)
    try:
        namespace["fine"]()
    except ValueError as error:
        assert [(f.file, f.function) for f in safe_error_summary(error).frames][-1] == ("fine_file-1.py", "fine")


def test_a_line_number_out_of_range_is_clamped_into_the_range_a_frame_can_have() -> None:
    def frame_of() -> types.FrameType:
        try:
            raise ValueError("x")
        except ValueError as error:
            assert error.__traceback__ is not None
            return error.__traceback__.tb_frame

    frame = frame_of()
    for line, shown in ((0, 0), (-5, 0), (7, 7), (MAX_LINE, MAX_LINE), (10**9, MAX_LINE)):
        error = ValueError("x").with_traceback(types.TracebackType(None, frame, 0, line))
        assert [f.line for f in safe_error_summary(error).frames] == [shown]


def test_a_chain_of_causes_is_followed_once_each_and_an_explicit_cause_wins_over_the_context() -> None:
    first, second = KeyError("a"), OSError("b")
    first.__cause__ = second
    second.__cause__ = first  # a loop: each is the other's cause
    assert safe_error_summary(raised(first)).causes == ("OSError",)
    assert safe_error_summary(raised(second)).causes == ("KeyError",)
    start, middle, end = ValueError("start"), KeyError("middle"), OSError("end")
    start.__cause__, middle.__cause__, end.__cause__ = middle, end, middle  # a loop that does not pass through the start
    assert safe_error_summary(raised(start)).causes == ("KeyError", "OSError")  # each is named once, and the walk ends
    outer, explicit = ValueError("outer"), KeyError("explicit")
    outer.__cause__ = explicit
    explicit.__cause__, explicit.__context__ = RuntimeError("cause"), IndexError("context")
    assert safe_error_summary(raised(outer)).causes == ("KeyError", "RuntimeError")  # further down the chain, too, a cause wins
    try:
        try:
            raise KeyError("context")
        except KeyError:
            raise ValueError("outer") from RuntimeError("cause")
    except ValueError as chained:
        assert safe_error_summary(chained).causes == ("RuntimeError",)  # `from` names the cause; the context is only what was being handled
    try:
        try:
            raise KeyError("context")
        except KeyError:
            raise ValueError("outer") from None
    except ValueError as suppressed:
        assert safe_error_summary(suppressed).causes == ("KeyError",)  # `from None` hides the context in a traceback, and the summary still names its type


def test_the_node_is_kept_only_when_it_is_a_lower_case_token() -> None:
    error = raised(ValueError("x"))
    assert safe_error_summary(error, "graph.realize").node == "graph.realize"
    assert safe_error_summary(error, "Not A Token").node is None and safe_error_summary(error, "").node is None
    assert safe_error_summary(error).node is None
