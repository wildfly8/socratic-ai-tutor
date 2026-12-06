"""The telemetry emitter, its exporters and the standard-library bridge (specs/009-platform PLT-P1 S1, S2)."""

from __future__ import annotations

import enum
import io
import json
import logging

import pytest

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter, JsonLinesExporter, StdlibLogBridge, install_log_bridge
from socratic_ai_tutor.platform.application.telemetry import DropReason, Telemetry
from socratic_ai_tutor.platform.contracts.telemetry import NullTelemetry
from socratic_ai_tutor.platform.domain.telemetry import (
    KEYS,
    MAX_ATTRIBUTES,
    Level,
    LogRecord,
    MetricRecord,
    SpanRecord,
    TelemetryAttributes,
    TelemetryRefused,
)
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import Frame, GuardianContact, Interests, LearnerDataError, Nickname, RedactedText, Transcript
from tests.property.platform.oracles import leaked
from tests.property.platform.strategies import SHAPES, canary
from tests.unit.platform.doubles import FailingExporter

CANARY = "xylophone canary 93"


class Node(enum.Enum):
    REALIZE = "realize"


class Outcome(enum.Enum):
    FALLBACK = "fallback"


def make(strict: bool = False) -> tuple[Telemetry, InMemoryExporter, ManualClock]:
    exporter, clock = InMemoryExporter(), ManualClock()
    return Telemetry(exporter, clock, strict=strict), exporter, clock


# --- spans -----------------------------------------------------------------------------------------------------------------


def test_a_span_measures_its_block_with_the_clock_and_says_it_went_well() -> None:
    telemetry, exporter, clock = make()
    start = clock.now().timestamp()
    with telemetry.span("graph.node", telemetry.attrs(node=Node.REALIZE, session_id="sess-1")) as span:
        clock.advance(0.25)
        span.add(telemetry.attrs(outcome=Outcome.FALLBACK))
    (record,) = exporter.records
    assert isinstance(record, SpanRecord)
    assert (record.name, record.ok, record.error, record.start_s) == ("graph.node", True, None, start)
    assert record.duration_ms == pytest.approx(250.0)
    assert record.attributes.as_dict() == {"node": "realize", "outcome": "fallback", "session_id": "sess-1"}
    assert telemetry.dropped == {}


def test_a_span_that_raises_records_the_type_and_the_node_and_lets_the_exception_go() -> None:
    telemetry, exporter, _ = make()
    with pytest.raises(ValueError, match="learner"), telemetry.span("graph.node", node="realize"):
        raise ValueError(f"the learner said {CANARY}")
    (record,) = exporter.records
    assert isinstance(record, SpanRecord) and not record.ok
    assert record.error is not None and record.error.type_name == "ValueError" and record.error.node == "realize"
    assert CANARY not in exporter.text()


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("shape", SHAPES)
def test_what_a_person_said_or_an_essay_says_in_an_exception_is_exported_by_neither_a_span_nor_a_log(shape: str) -> None:
    said = canary(1, shape)  # English, accented Latin, Greek, logic and mathematics, other scripts, an email address, a phone number, an address, a passage
    telemetry, exporter, _ = make()
    with pytest.raises(ValueError, match="learner"), telemetry.span("graph.node", node="realize"):
        raise ValueError(f"the learner said {said}")
    try:
        raise KeyError(said)
    except KeyError as error:
        telemetry.log(Level.ERROR, "unhandled.error", error=error, node="guard_out")
    assert [type(record) for record in exporter.records] == [SpanRecord, LogRecord]
    assert leaked(exporter.text() + json.dumps(exporter.forms(), ensure_ascii=False), [said]) == []


def test_a_span_with_an_unknown_name_emits_nothing_and_counts_the_drop() -> None:
    telemetry, exporter, _ = make()
    with telemetry.span("made.up.span", telemetry.attrs(count=1)) as span:
        span.add(telemetry.attrs(count=2))
    assert [form["name"] for form in exporter.forms()] == ["telemetry.dropped"]
    assert telemetry.dropped == {"name_refused": 1}


def test_a_strict_emitter_raises_on_an_unknown_name_and_on_a_bad_attribute() -> None:
    telemetry, exporter, _ = make(strict=True)
    with pytest.raises(TelemetryRefused, match="^a span, metric or event name is not in the registry$"):
        telemetry.span("made.up")
    with pytest.raises(TelemetryRefused):
        telemetry.count("made.up")
    with pytest.raises(TelemetryRefused):
        telemetry.observe("made.up", 1.0)
    with pytest.raises(TelemetryRefused):
        telemetry.log(Level.INFO, "made.up")
    with pytest.raises(TelemetryRefused, match="^attribute node is not an acceptable label$"):
        telemetry.attrs(node="realize")
    with pytest.raises(TelemetryRefused):
        telemetry.count("model.calls", value=-1)  # a record that does not hold is refused, not dropped
    assert exporter.records == [] and telemetry.dropped == {}


def test_adding_something_that_is_not_attributes_to_a_span_is_dropped() -> None:
    telemetry, exporter, _ = make()
    with telemetry.span("graph.node") as span:
        span.add({"count": 1})  # type: ignore[arg-type]
    names = [form["name"] for form in exporter.forms()]
    assert names == ["telemetry.dropped", "graph.node"] and telemetry.dropped == {"attribute_refused": 1}


# --- attributes ------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_lenient_emitter_drops_a_refused_attribute_and_keeps_the_rest() -> None:
    telemetry, exporter, _ = make()
    kept = telemetry.attrs(session_id="sess-1", learner_id="brave", transcript=Transcript(CANARY), node="realize", count=2)
    assert kept.as_dict() == {"count": 2, "session_id": "sess-1"}
    assert telemetry.dropped == {"attribute_refused": 3}
    assert [form["attributes"] for form in exporter.forms()] == [{"reason": "attribute_refused"}] * 3
    assert CANARY not in exporter.text()


def test_a_lenient_emitter_keeps_what_fits_when_there_are_too_many_attributes() -> None:
    telemetry, _, _ = make()
    keys = [key for key, kind in KEYS.items() if kind.value == "count"]
    more = {f"{k}": 1 for k in keys}
    flags = [key for key, kind in KEYS.items() if kind.value == "flag"]
    millis = [key for key, kind in KEYS.items() if kind.value == "millis"]
    numbers = [key for key, kind in KEYS.items() if kind.value == "number"]
    everything = {**more, **dict.fromkeys(flags, True), **dict.fromkeys(millis, 1.0), **dict.fromkeys(numbers, 1.0)}
    assert len(everything) > MAX_ATTRIBUTES
    attributes = telemetry.attrs(**everything)
    assert len(attributes) == MAX_ATTRIBUTES and telemetry.dropped == {"attribute_refused": 1}


# --- counters, observations and logs --------------------------------------------------------------------------------------


def test_a_counter_and_an_observation_are_exported_with_their_attributes() -> None:
    telemetry, exporter, _ = make()
    telemetry.count("outbox.delivered", telemetry.attrs(topic="tutoring.evidence"), 3)
    telemetry.count("outbox.dead")
    telemetry.observe("model.latency_ms", 12.5, telemetry.attrs(route="tutoring.realize"))
    first, second, third = exporter.records
    assert isinstance(first, MetricRecord) and (first.name, first.value, first.is_count) == ("outbox.delivered", 3, True)
    assert first.attributes.as_dict() == {"topic": "tutoring.evidence"}
    assert isinstance(second, MetricRecord) and second.value == 1 and second.attributes.as_dict() == {}
    assert isinstance(third, MetricRecord) and third.is_count is False and third.value == 12.5


def test_unknown_metric_and_event_names_are_dropped_and_counted() -> None:
    telemetry, exporter, _ = make()
    telemetry.count("made.up")
    telemetry.observe("made.up", 1.0)
    telemetry.log(Level.INFO, "made.up")
    assert telemetry.dropped == {"name_refused": 3} and len(exporter.records) == 3  # the three drop metrics only


def test_a_log_line_has_a_level_an_event_fields_and_an_error_without_its_message() -> None:
    telemetry, exporter, _ = make()
    try:
        raise KeyError(CANARY)
    except KeyError as error:
        telemetry.log(Level.ERROR, "unhandled.error", telemetry.attrs(component="tutoring.graph"), error=error, node="realize")
    telemetry.log(Level.INFO, "startup.check_passed")
    first, second = exporter.records
    assert isinstance(first, LogRecord) and first.level is Level.ERROR and first.event == "unhandled.error"
    assert first.error is not None and first.error.type_name == "KeyError" and first.error.node == "realize"
    assert isinstance(second, LogRecord) and second.error is None and second.attributes.as_dict() == {}
    assert CANARY not in exporter.text()


def test_a_value_that_does_not_make_a_record_is_dropped() -> None:
    telemetry, exporter, _ = make()
    telemetry.count("model.calls", value=-1)
    telemetry.count("model.calls", value="many")  # type: ignore[arg-type]
    telemetry.count("model.calls", {"count": 1})  # type: ignore[arg-type]
    telemetry.observe("model.latency_ms", float("nan"))
    telemetry.log("info", "stdlib.log")  # type: ignore[arg-type]
    assert telemetry.dropped == {"record_refused": 5}
    assert all(form["name"] == "telemetry.dropped" for form in exporter.forms())


# --- failures of the exporter ----------------------------------------------------------------------------------------------


def test_a_failing_exporter_is_counted_and_never_reaches_the_caller() -> None:
    exporter = FailingExporter()
    telemetry = Telemetry(exporter, ManualClock())
    with telemetry.span("graph.node"):
        pass
    telemetry.count("model.calls")
    telemetry.log(Level.INFO, "startup.check_passed")
    telemetry.count("made.up")  # the drop metric fails too
    assert telemetry.dropped == {"export_failed": 4, "name_refused": 1} and exporter.calls == 4  # three emissions and the drop metric


def test_the_dropped_counts_are_a_copy() -> None:
    telemetry, _, _ = make()
    telemetry.count("made.up")
    telemetry.dropped["name_refused"] = 99
    assert telemetry.dropped == {"name_refused": 1}
    assert {reason.value for reason in DropReason} == {"attribute_refused", "name_refused", "record_refused", "export_failed"}


def test_the_null_telemetry_takes_every_call_and_exports_nothing() -> None:
    null = NullTelemetry()
    with null.span("graph.node", null.attrs(count=1)) as span:
        span.add(null.attrs(count=2))
    null.count("model.calls")
    null.observe("model.latency_ms", 1.0)
    null.log(Level.INFO, "stdlib.log", error=ValueError("x"))
    assert null.attrs(transcript=Transcript(CANARY)) == TelemetryAttributes()


# --- exporters -------------------------------------------------------------------------------------------------------------


def test_json_lines_are_ascii_one_record_each_and_hold_only_what_was_exported() -> None:
    stream = io.StringIO()
    telemetry = Telemetry(JsonLinesExporter(stream), ManualClock(), strict=True)
    telemetry.count("outbox.delivered", telemetry.attrs(topic="tutoring.evidence"), 2)
    telemetry.observe("model.latency_ms", 1.5)
    lines = stream.getvalue().splitlines()
    assert [json.loads(line)["name"] for line in lines] == ["outbox.delivered", "model.latency_ms"]
    assert json.loads(lines[0]) == {"kind": "metric", "name": "outbox.delivered", "value": 2, "count": True, "attributes": {"topic": "tutoring.evidence"}}
    assert all(line.isascii() for line in lines)


def test_the_in_memory_exporter_keeps_records_and_says_what_it_would_export() -> None:
    telemetry, exporter, _ = make(strict=True)
    telemetry.count("model.calls", telemetry.attrs(route="tutoring.realize"))
    assert len(exporter.records) == 1 and json.loads(exporter.text())["attributes"] == {"route": "tutoring.realize"}
    assert exporter.forms()[0]["name"] == "model.calls"


# --- the standard library's loggers ---------------------------------------------------------------------------------------


@pytest.fixture()
def bridged() -> tuple[logging.Logger, Telemetry, InMemoryExporter]:
    telemetry, exporter, _ = make(strict=True)
    logger = logging.getLogger("httpx.client")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False  # pytest attaches its capture handler to a non-propagating logger of an earlier test: put it back
    bridge = install_log_bridge(telemetry, logger)
    yield logger, telemetry, exporter
    logger.removeHandler(bridge)
    logger.propagate = True
    logger.setLevel(logging.NOTSET)


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_library_log_line_is_carried_without_its_body(bridged: tuple[logging.Logger, Telemetry, InMemoryExporter]) -> None:
    logger, _, exporter = bridged
    logger.warning("HTTP request for %s failed: %s", "the request", CANARY)  # a body that prints the learner's words
    logger.error("the learner said %s", CANARY)
    (warning, error) = exporter.records
    assert isinstance(warning, LogRecord) and warning.event == "stdlib.log" and warning.level is Level.WARNING
    assert warning.attributes.as_dict() == {"component": "httpx.client"} and error.level is Level.ERROR  # type: ignore[union-attr]
    assert CANARY not in exporter.text()


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("shape", SHAPES)
def test_a_library_log_line_with_any_text_in_its_arguments_or_its_exception_is_carried_without_it(
    bridged: tuple[logging.Logger, Telemetry, InMemoryExporter], shape: str
) -> None:
    logger, _, exporter = bridged
    said = canary(2, shape)
    logger.warning("could not send %s to %s", said, "the processor")
    logger.error("the pupil wrote %r", said)
    try:
        raise ConnectionError(f"could not send {said!r}")
    except ConnectionError:
        logger.exception("send failed: %s", said)
    assert len(exporter.records) == 3
    assert leaked(exporter.text() + json.dumps(exporter.forms(), ensure_ascii=False), [said]) == []


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_logged_exception_is_carried_as_its_type_and_frames_only(bridged: tuple[logging.Logger, Telemetry, InMemoryExporter]) -> None:
    logger, _, exporter = bridged
    try:
        raise ConnectionError(f"could not send {CANARY}")
    except ConnectionError:
        logger.exception("failed")
    (record,) = exporter.records
    assert isinstance(record, LogRecord) and record.error is not None and record.error.type_name == "ConnectionError"
    assert CANARY not in exporter.text()


def test_a_logger_with_a_single_word_name_has_no_component_and_the_handler_filters_by_level() -> None:
    telemetry, exporter, _ = make()
    logger = logging.getLogger("asyncpg")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    bridge = install_log_bridge(telemetry, logger)
    try:
        logger.info("below the handler's level")
        logger.critical("boom")
    finally:
        logger.removeHandler(bridge)
        logger.propagate = True
        logger.setLevel(logging.NOTSET)
    (record,) = exporter.records
    assert isinstance(record, LogRecord) and record.level is Level.ERROR and record.attributes.as_dict() == {}
    assert telemetry.dropped == {}


@pytest.mark.invariant("PLT-P1", "unit")
def test_learner_data_cannot_be_formatted_into_a_log_message_and_its_repr_shows_no_words() -> None:
    values = (Transcript(CANARY), RedactedText(CANARY), Nickname(CANARY), GuardianContact(CANARY), Interests((CANARY,)), Frame(CANARY.encode()))
    for value in values:
        for template in ("said %s", "said {}", "said %5s"):
            record = logging.LogRecord("a.b", logging.WARNING, __file__, 1, template, (value,), None)
            if "{}" in template:
                with pytest.raises(LearnerDataError):
                    template.format(value)
            else:
                with pytest.raises(LearnerDataError):
                    record.getMessage()
        shown = logging.LogRecord("a.b", logging.WARNING, __file__, 1, "said %r", (value,), None).getMessage()
        assert CANARY not in shown and type(value).__name__ in shown
        assert CANARY not in f"{value!r}" and CANARY not in repr([value]) and CANARY not in repr({"k": value})


def test_a_handler_never_raises_into_the_code_that_logged() -> None:
    telemetry = Telemetry(FailingExporter(), ManualClock())
    bridge = StdlibLogBridge(telemetry)
    record = logging.LogRecord("a.b", logging.WARNING, __file__, 1, "x", None, None)
    bridge.emit(record)  # the exporter fails: counted, not raised
    assert telemetry.dropped == {"export_failed": 1}
    broken = StdlibLogBridge(Telemetry(InMemoryExporter(), ManualClock(), strict=True))
    broken._telemetry = None  # type: ignore[assignment]
    with pytest.MonkeyPatch.context() as patch:
        handled: list[logging.LogRecord] = []
        patch.setattr(broken, "handleError", handled.append)
        broken.emit(record)
    assert handled == [record]
