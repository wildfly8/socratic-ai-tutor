"""The latency meter and the harness on the fake room (specs/009-platform FR-PLT-17, SC-PLT-8, PLT-D29; T063): spans per segment with allow-listed
attributes, observations, the findings of a bound exceeded, and the report `007`'s `group-floor` benchmark reads. A virtual clock: nothing is waited for."""

from __future__ import annotations

from typing import Any

import pytest

from arkacademy.platform.adapters.exporters import InMemoryExporter
from arkacademy.platform.adapters.fake_room import FakeRoomTransport
from arkacademy.platform.adapters.room_harness import Durations, FakeUtterance, run_group_floor
from arkacademy.platform.application.room import LatencyMeter, class_invitation_route
from arkacademy.platform.application.telemetry import Telemetry
from arkacademy.platform.domain.room_transport import (
    BUDGET,
    Finding,
    LatencyBudget,
    RoomLost,
    RoomRef,
    Segment,
    Variant,
)
from arkacademy.platform.domain.telemetry import MetricRecord, SpanRecord, exported_form
from arkacademy.shared.clock import ManualClock

ROOM = RoomRef("class-1", "room-1")
HASH = "a" * 64


def setup(**options: Any) -> tuple[LatencyMeter, ManualClock, InMemoryExporter, Telemetry]:
    clock = ManualClock()
    exporter = InMemoryExporter()
    telemetry = Telemetry(exporter, clock, strict=True)
    return LatencyMeter(telemetry, clock, **options), clock, exporter, telemetry


def spans(exporter: InMemoryExporter, name: str) -> list[SpanRecord]:
    return [r for r in exporter.records if isinstance(r, SpanRecord) and r.name == name]


def metrics(exporter: InMemoryExporter, name: str) -> list[MetricRecord]:
    return [r for r in exporter.records if isinstance(r, MetricRecord) and r.name == name]


def test_an_invitation_is_a_span_with_a_span_per_segment_and_every_attribute_is_an_id_an_enum_or_a_number() -> None:
    meter, clock, exporter, _ = setup()
    with meter.invitation("class-1", "room-1", variant=Variant.PREAPPROVED) as invitation:
        for segment, ms in ((Segment.FLOOR_DECISION, 5), (Segment.INVITATION_TEXT, 40), (Segment.OUTPUT_GUARD, 60), (Segment.SYNTHESIS, 250), (Segment.TRANSPORT, 120)):
            with invitation.segment(segment):
                clock.advance(ms / 1000)
    names = [r.name for r in exporter.records if isinstance(r, SpanRecord)]
    assert names == ["room.floor_decision", "room.invitation_text", "room.output_guard", "room.synthesis", "room.transport", "room.invitation"]
    whole = spans(exporter, "room.invitation")[0]
    assert whole.duration_ms == pytest.approx(475.0) and whole.ok
    assert exported_form(whole)["attributes"] == {"class_id": "class-1", "room_id": "room-1", "kind": "preapproved"}
    assert exported_form(spans(exporter, "room.synthesis")[0])["attributes"] == {
        "class_id": "class-1", "room_id": "room-1", "stage": "synthesis", "kind": "preapproved"}
    assert spans(exporter, "room.synthesis")[0].duration_ms == pytest.approx(250.0)
    segment_metrics = metrics(exporter, "room.segment_ms")
    assert [(m.value, exported_form(m)["attributes"]["stage"]) for m in segment_metrics] == [  # type: ignore[index]
        (5.0, "floor_decision"), (40.0, "invitation_text"), (60.0, "output_guard"), (250.0, "synthesis"), (120.0, "transport")]
    assert [m.value for m in metrics(exporter, "room.invitation_ms")] == [475.0]
    assert metrics(exporter, "room.over_budget") == []
    sample = meter.invitations[0]
    assert sample.variant is Variant.PREAPPROVED and sample.total_ms == 475.0 and sample.segments[Segment.SYNTHESIS] == 250.0
    assert meter.report().within_budget and meter.report().end_to_end_p95_ms == {Variant.PREAPPROVED: 475.0}


def test_a_segment_over_its_budget_is_counted_and_a_finding_of_the_report() -> None:
    meter, clock, exporter, _ = setup()
    with meter.invitation("class-1", "room-1", variant=Variant.WORDED) as invitation:
        with invitation.segment(Segment.INVITATION_TEXT):
            clock.advance(1.3)
        with invitation.segment(Segment.SYNTHESIS):
            clock.advance(0.4)
    over = metrics(exporter, "room.over_budget")
    assert [exported_form(m)["attributes"] for m in over] == [  # the text segment (1300 > 1200); synthesis is exactly on its bound
        {"class_id": "class-1", "room_id": "room-1", "stage": "invitation_text", "kind": "worded"}]
    assert meter.report().findings == (Finding("segment-over-budget", "worded.invitation_text", 1300.0, 1200),)


def test_an_invitation_over_its_end_to_end_bound_is_counted_once_without_a_stage() -> None:
    meter, clock, exporter, _ = setup()
    with meter.invitation("class-1", "room-1", variant=Variant.PREAPPROVED):
        clock.advance(1.001)
    assert [exported_form(m)["attributes"] for m in metrics(exporter, "room.over_budget")] == [
        {"class_id": "class-1", "room_id": "room-1", "kind": "preapproved"}]
    assert meter.report().findings == (Finding("end-to-end-over-budget", "preapproved", 1001.0, 1000),)
    meter2, clock2, exporter2, _ = setup()
    with meter2.invitation("class-1", "room-1", variant=Variant.PREAPPROVED):
        clock2.advance(1.0)
    assert metrics(exporter2, "room.over_budget") == []


def test_an_invitation_that_raised_is_not_a_sample_and_its_span_says_so() -> None:
    meter, clock, exporter, _ = setup()
    with pytest.raises(RuntimeError), meter.invitation("class-1", "room-1", variant=Variant.WORDED) as invitation:
        with invitation.segment(Segment.SYNTHESIS):
            clock.advance(0.1)
        raise RuntimeError("the model said: a child's words")
    assert meter.invitations == [] and meter.report().invitations == {}
    assert spans(exporter, "room.invitation")[0].ok is False
    assert "child's words" not in str(exporter.text())


def test_a_floor_yield_is_measured_from_the_voice_onset_to_silence() -> None:
    meter, clock, exporter, _ = setup()
    with meter.floor_yield("class-1", "room-1"):
        clock.advance(0.25)
    with meter.floor_yield("class-1", "room-1"):
        clock.advance(0.801)
    assert [y.ms for y in meter.yields] == [250.0, 801.0]
    assert [m.value for m in metrics(exporter, "room.floor_yield_ms")] == [250.0, 801.0]
    assert len(metrics(exporter, "room.over_budget")) == 1
    assert exported_form(metrics(exporter, "room.over_budget")[0])["attributes"] == {"class_id": "class-1", "room_id": "room-1"}
    assert exported_form(spans(exporter, "room.floor_yield")[0])["attributes"] == {"class_id": "class-1", "room_id": "room-1"}
    assert meter.report().floor_yield_p95_ms == 801.0 and meter.report().findings == (Finding("floor-yield-over-budget", "floor_yield", 801.0, 800),)


def test_a_meter_measures_against_the_budget_it_is_given() -> None:
    meter, clock, exporter, _ = setup(budget=LatencyBudget(floor_yield_ms=200))
    assert meter.budget.floor_yield_ms == 200 and meter.clock is clock
    with meter.floor_yield("class-1", "room-1"):
        clock.advance(0.25)
    assert len(metrics(exporter, "room.over_budget")) == 1


# --- the harness ------------------------------------------------------------------------------------------------------------------------------


def test_the_harness_plays_invitations_and_yields_on_the_fake_room_and_the_report_is_within_budget() -> None:
    meter, clock, _exporter, telemetry = setup()
    transport = FakeRoomTransport(clock, telemetry=telemetry)
    plan = [(Variant.PREAPPROVED, Durations())] * 4 + [(Variant.WORDED, Durations(text_ms=900.0))] * 2
    report = run_group_floor(transport, meter, ROOM, plan, yields=3)
    assert report.within_budget and report.invitations == {Variant.PREAPPROVED: 4, Variant.WORDED: 2} and report.floor_yields == 3
    assert report.end_to_end_p95_ms == {Variant.PREAPPROVED: 475.0, Variant.WORDED: 1335.0}
    assert report.segment_p95_ms[(Variant.WORDED, Segment.INVITATION_TEXT)] == 900.0
    assert report.segment_p95_ms[(Variant.PREAPPROVED, Segment.TRANSPORT)] == 120.0  # the fake's time to the first audio
    assert report.floor_yield_p95_ms == 250.0  # the fake's outbound buffer
    assert transport.connection is not None and transport.connection.left and len(transport.connection.spoken) == 6 + 3
    assert len(transport.connection.yields) == 3 and transport.connection.video_frames_delivered == 0


def test_a_slow_pipeline_is_a_finding_of_the_benchmark_and_not_a_silent_degradation() -> None:
    meter, clock, _, telemetry = setup()
    transport = FakeRoomTransport(clock, telemetry=telemetry, first_audio_ms=350.0, cut_ms=900.0)
    report = run_group_floor(transport, meter, ROOM, [(Variant.PREAPPROVED, Durations(floor_decision_ms=50.0, text_ms=100.0, output_guard_ms=150.0, synthesis_ms=450.0))], yields=1)
    assert {f.code for f in report.findings} == {"segment-over-budget", "end-to-end-over-budget", "floor-yield-over-budget"}
    assert [f.subject for f in report.findings] == ["preapproved.synthesis", "preapproved.transport", "preapproved", "floor_yield"]


def test_the_harness_fails_loudly_when_its_script_cannot_run() -> None:
    meter, clock, _, _ = setup()
    transport = FakeRoomTransport(clock)
    transport.join(ROOM, "facilitator")
    with pytest.raises(RuntimeError, match="^the harness could not join the room$"):
        run_group_floor(transport, meter, ROOM, [])
    assert isinstance(transport.join(ROOM, "facilitator"), RoomLost)
    # a room already speaking (another voice) is a harness failure, not a measurement
    busy2 = FakeRoomTransport(ManualClock())
    meter3 = LatencyMeter(Telemetry(InMemoryExporter(), busy2.clock), busy2.clock)
    original = busy2.join

    def join_and_speak(room: RoomRef, role: str) -> Any:
        connection = original(room, role)
        connection.speak(FakeUtterance(HASH), room.room_id)
        return connection

    busy2.join = join_and_speak  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="^the harness could not speak$"):
        run_group_floor(busy2, meter3, ROOM, [(Variant.PREAPPROVED, Durations())])
    assert busy2.connection is not None and busy2.connection.left  # it left even so


def test_the_harness_leaves_even_when_the_pipeline_raises() -> None:
    meter, clock, _, _ = setup()
    transport = FakeRoomTransport(clock)
    with pytest.raises(ValueError, match="^time does not go back$"):
        run_group_floor(transport, meter, ROOM, [(Variant.PREAPPROVED, Durations(text_ms=-5.0))])  # the clock does not go back
    assert transport.connection is not None and transport.connection.left


# --- the gateway route of a class ---------------------------------------------------------------------------------------------------------------


def test_the_route_of_a_model_worded_invitation_takes_its_timeout_from_the_budget() -> None:
    route = class_invitation_route(HASH)
    assert (route.name, route.model, route.purpose) == ("facilitation.invite", "claude-haiku-5-5", "class-model")
    assert route.timeout_s == 1.2 == BUDGET.text_worded_ms / 1000 and route.connect_timeout_s == 0.4
    assert route.thinking_off and route.cache and route.child_data and not route.structured and route.max_tokens == 160 and route.effort is None
    assert route.entry_hash == HASH and route.inference_geo == "us"
    assert class_invitation_route(HASH, LatencyBudget(text_worded_ms=600)).timeout_s == 0.6
    opus = class_invitation_route(HASH, model="claude-opus-5-5")
    assert opus.model == "claude-opus-5-5" and opus.effort == "low" and not opus.thinking_off


def test_a_hash_is_all_a_speakable_utterance_needs_to_be() -> None:
    assert FakeUtterance(HASH).text_hash == HASH


# --- PLT-P1: the room's telemetry carries ids, enums and milliseconds and no child's words --------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_rooms_spans_and_metrics_are_registered_and_take_ids_enums_and_milliseconds_only() -> None:
    from arkacademy.platform.domain.telemetry import KEYS, METRICS, SPANS, Kind, TelemetryAttributes, TelemetryRefused

    assert {"class_id", "room_id", "timer_id"} <= {k for k, kind in KEYS.items() if kind is Kind.ID}
    assert {"room.floor_decision", "room.invitation_text", "room.output_guard", "room.synthesis", "room.transport", "room.invitation",
            "room.floor_yield", "console.request"} <= SPANS
    assert {"room.segment_ms", "room.invitation_ms", "room.floor_yield_ms", "room.over_budget", "room.track_ignored", "class.timers_fired",
            "class.timers_armed", "class.orphans_ended", "class.classes_closed", "class.audit_findings", "console.requests"} <= METRICS
    TelemetryAttributes.of(class_id="class-1", room_id="room-1", timer_id="timer-7", stage=Segment.SYNTHESIS, kind=Variant.WORDED, duration_ms=12.5)
    for words in ("Ji-woo said she likes dinosaurs", "ZQ0007 I want to eat a brave apple", "지우", "010-1234-5678", "Ji-woo"):
        for key in ("class_id", "room_id", "timer_id"):
            with pytest.raises(TelemetryRefused):
                TelemetryAttributes.of(**{key: words})
    with pytest.raises(TelemetryRefused):
        TelemetryAttributes.of(stage="a child's sentence")  # a label is an enum member of the code


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_whole_measured_run_exports_no_nickname_no_text_and_no_audio() -> None:
    meter, clock, exporter, telemetry = setup()
    transport = FakeRoomTransport(clock, telemetry=telemetry)
    run_group_floor(transport, meter, ROOM, [(Variant.PREAPPROVED, Durations()), (Variant.WORDED, Durations())], yields=1)
    for forbidden in ("Ji-woo", "secret-voice", "nickname", "transcript"):
        assert forbidden not in exporter.text()
    assert exporter.records and all(isinstance(r, SpanRecord | MetricRecord) for r in exporter.records)
