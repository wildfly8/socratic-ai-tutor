"""The room transport's domain: the audio-only admission, the room's types and failures, the latency budget and its report (specs/009-platform
FR-PLT-16, FR-PLT-17, PLT-D28, PLT-D29; contracts/room-transport.md). Synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest

from arkacademy.platform.domain.room_transport import (
    BUDGET,
    FACILITATOR,
    SPAN_OF,
    ActiveSpeaker,
    AudioFrame,
    DeviceGroup,
    Finding,
    InvitationSample,
    LatencyBudget,
    ParticipantJoined,
    ParticipantLeft,
    RoomLost,
    RoomRef,
    Segment,
    SpeakFailed,
    TrackEnded,
    TrackKind,
    TrackLost,
    TrackPublished,
    Variant,
    YieldSample,
    admit,
    evaluate,
    is_late,
    percentile,
)
from arkacademy.platform.domain.telemetry import SPANS


def refused(build: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build()


# --- audio only -----------------------------------------------------------------------------------------------------------------


def test_only_an_audio_track_is_admitted() -> None:
    assert FACILITATOR == "facilitator"
    assert admit(TrackKind.AUDIO) is True
    assert admit(TrackKind.VIDEO) is False and admit(TrackKind.DATA) is False
    assert {kind.value for kind in TrackKind} == {"audio", "video", "data"}


# --- the types ------------------------------------------------------------------------------------------------------------------


def test_a_room_and_a_device_group() -> None:
    assert RoomRef("class-1", "room-1").room_id == "room-1"
    refused(lambda: RoomRef("bad id", "room-1"), "^a class id is a short identifier$")
    refused(lambda: RoomRef("class-1", ""), "^a room id is a short identifier$")
    own, shared = DeviceGroup("dev-1", ("child-a1",)), DeviceGroup("mic-1", ("child-a1", "child-a2"))
    assert not own.shared and shared.shared and shared.members == ("child-a1", "child-a2")
    for members in ((), ["child-a1"], ("child-a1", "child-a1")):
        refused(lambda m=members: DeviceGroup("mic-1", m), "^a device group has one or more different members$")  # type: ignore[misc]
    refused(lambda: DeviceGroup("bad id", ("child-a1",)), "^a device group id is a short identifier$")
    refused(lambda: DeviceGroup("mic-1", ("child a1",)), "^a participant id is a short identifier$")


def test_the_events_of_a_room_name_participants_and_tracks_by_pseudonymous_id() -> None:
    group = DeviceGroup("dev-1", ("child-a1",))
    assert TrackPublished("child-a1", "track-1", group).track == "track-1"
    for build, message in (
        (lambda: TrackPublished("bad id", "track-1", group), "^a participant id is a short identifier$"),
        (lambda: TrackPublished("child-a1", "bad id", group), "^a track id is a short identifier$"),
        (lambda: TrackEnded("bad id"), "^a track id is a short identifier$"),
        (lambda: ParticipantJoined("bad id"), "^a participant id is a short identifier$"),
        (lambda: ParticipantLeft("bad id"), "^a participant id is a short identifier$"),
        (lambda: ActiveSpeaker("bad id"), "^a participant id is a short identifier$"),
    ):
        refused(build, message)
    assert TrackEnded("track-1").track == "track-1" and ParticipantJoined("p-1").participant == "p-1"
    assert ParticipantLeft("p-1").participant == "p-1" and ActiveSpeaker("p-1").participant == "p-1"


def test_audio_is_child_data_and_its_repr_shows_its_size_only() -> None:
    frame = AudioFrame("track-1", 3, 12.5, b"\x01\x02\x03secret-voice")
    assert repr(frame) == "<AudioFrame track=track-1 seq=3 size=15>" and "secret" not in repr(frame)


def test_a_transport_failure_is_a_typed_result_with_a_code_from_a_closed_set() -> None:
    assert RoomLost("room_lost").code == "room_lost" and TrackLost("track-1", "not_audio").code == "not_audio"
    assert SpeakFailed("already_speaking").code == "already_speaking"
    for code in ("room_lost", "already_joined", "unknown_room", "refused"):
        RoomLost(code)
    for code in ("room_lost", "track_lost", "unknown_track", "not_audio"):
        TrackLost("track-1", code)
    for code in ("room_lost", "unknown_room", "already_speaking", "not_joined"):
        SpeakFailed(code)
    refused(lambda: RoomLost("a child said hello"), "^a room is lost for one of a fixed set of reasons$")
    refused(lambda: TrackLost("track-1", "x"), "^a track is lost for one of a fixed set of reasons$")
    refused(lambda: TrackLost("bad id", "room_lost"), "^a track id is a short identifier$")
    refused(lambda: SpeakFailed("x"), "^speech fails for one of a fixed set of reasons$")


# --- the budget -----------------------------------------------------------------------------------------------------------------


def test_the_budget_is_the_contracts_table() -> None:
    assert (BUDGET.floor_decision_ms, BUDGET.text_preapproved_ms, BUDGET.text_worded_ms) == (50, 100, 1200)
    assert (BUDGET.output_guard_ms, BUDGET.synthesis_ms, BUDGET.transport_ms) == (150, 400, 300)
    assert (BUDGET.end_to_end_preapproved_ms, BUDGET.end_to_end_worded_ms, BUDGET.floor_yield_ms) == (1000, 2500, 800)
    assert BUDGET.segment_ms(Segment.FLOOR_DECISION, Variant.WORDED) == 50
    assert BUDGET.segment_ms(Segment.INVITATION_TEXT, Variant.PREAPPROVED) == 100
    assert BUDGET.segment_ms(Segment.INVITATION_TEXT, Variant.WORDED) == 1200
    assert BUDGET.segment_ms(Segment.OUTPUT_GUARD, Variant.PREAPPROVED) == 150
    assert BUDGET.segment_ms(Segment.SYNTHESIS, Variant.PREAPPROVED) == 400
    assert BUDGET.segment_ms(Segment.TRANSPORT, Variant.WORDED) == 300
    assert BUDGET.end_to_end_ms(Variant.PREAPPROVED) == 1000 and BUDGET.end_to_end_ms(Variant.WORDED) == 2500
    assert BUDGET.segments_sum_ms(Variant.PREAPPROVED) == 1000 and BUDGET.segments_sum_ms(Variant.WORDED) == 2100


def test_a_budget_whose_segments_do_not_fit_its_end_to_end_bound_is_refused() -> None:
    LatencyBudget(text_preapproved_ms=100, end_to_end_preapproved_ms=1000)
    refused(lambda: LatencyBudget(text_preapproved_ms=101), "^the segments of a preapproved invitation do not fit its end-to-end bound$")
    refused(lambda: LatencyBudget(text_worded_ms=1601), "^the segments of a worded invitation do not fit its end-to-end bound$")
    LatencyBudget(text_worded_ms=1600)
    for name in ("floor_decision_ms", "text_preapproved_ms", "text_worded_ms", "output_guard_ms", "synthesis_ms", "transport_ms",
                 "end_to_end_preapproved_ms", "end_to_end_worded_ms", "floor_yield_ms"):
        for bad in (0, -1, 1.5, True):
            refused(lambda n=name, b=bad: LatencyBudget(**{n: b}), f"^{name} is a positive number of milliseconds$")


def test_every_segment_has_its_span_in_the_telemetry_registry() -> None:
    assert set(SPAN_OF) == set(Segment) and set(SPAN_OF.values()) <= SPANS and len(set(SPAN_OF.values())) == 5
    assert {"room.invitation", "room.floor_yield"} <= SPANS


def test_a_late_invitation_is_one_past_its_end_to_end_bound() -> None:
    assert not is_late(1000, Variant.PREAPPROVED) and is_late(1000.1, Variant.PREAPPROVED)
    assert not is_late(2500, Variant.WORDED) and is_late(2500.1, Variant.WORDED) and not is_late(1500, Variant.WORDED)
    assert is_late(950, Variant.PREAPPROVED, LatencyBudget(end_to_end_preapproved_ms=900, text_preapproved_ms=50, output_guard_ms=100))
    assert not is_late(900, Variant.PREAPPROVED, LatencyBudget(end_to_end_preapproved_ms=900, text_preapproved_ms=50, output_guard_ms=100))


# --- measurement ----------------------------------------------------------------------------------------------------------------


def test_the_percentile_is_the_nearest_rank() -> None:
    assert percentile([]) is None and percentile([7]) == 7
    values = list(range(1, 21))
    assert percentile(values) == 19 and percentile(values, 100) == 20 and percentile(values, 50) == 10 and percentile(values, 5) == 1
    assert percentile([5, 1, 3], 95) == 5 and percentile([5, 1, 3], 34) == 3 and percentile([5, 1, 3], 33) == 1
    for bad in (0, -1, 100.5):
        refused(lambda q=bad: percentile([1], q), "^a percentile is above 0 and at most 100$")


def sample(variant: Variant = Variant.PREAPPROVED, total: float = 500.0, **segments: float) -> InvitationSample:
    base = {Segment.FLOOR_DECISION: 5.0, Segment.INVITATION_TEXT: 40.0, Segment.OUTPUT_GUARD: 60.0, Segment.SYNTHESIS: 250.0, Segment.TRANSPORT: 120.0}
    return InvitationSample(variant, {**base, **{Segment(k): v for k, v in segments.items()}}, total)


def test_a_sample_has_a_variant_segments_and_non_negative_durations() -> None:
    refused(lambda: InvitationSample("worded", {}, 1.0), "^a sample has a variant and the segments of the budget$")  # type: ignore[arg-type]
    refused(lambda: InvitationSample(Variant.WORDED, {"synthesis": 1.0}, 1.0), "^a sample has a variant and the segments of the budget$")  # type: ignore[dict-item]
    refused(lambda: InvitationSample(Variant.WORDED, {Segment.SYNTHESIS: -1.0}, 1.0), "^a duration is a non-negative number of milliseconds$")
    refused(lambda: InvitationSample(Variant.WORDED, {Segment.SYNTHESIS: 1.0}, -0.1), "^a duration is a non-negative number of milliseconds$")
    refused(lambda: InvitationSample(Variant.WORDED, {Segment.SYNTHESIS: "1"}, 1.0), "^a duration is a non-negative number of milliseconds$")  # type: ignore[dict-item]
    refused(lambda: YieldSample(-1), "^a duration is a non-negative number of milliseconds$")
    refused(lambda: YieldSample("1"), "^a duration is a non-negative number of milliseconds$")  # type: ignore[arg-type]
    assert YieldSample(0).ms == 0 and InvitationSample(Variant.WORDED, {}, 0).total_ms == 0


def test_a_run_within_budget_has_no_finding_and_its_p95s_are_reported() -> None:
    report = evaluate([sample(), sample(total=800.0), sample(Variant.WORDED, 2000.0, invitation_text=1100.0)], [YieldSample(300.0), YieldSample(700.0)])
    assert report.findings == () and report.within_budget
    assert report.invitations == {Variant.PREAPPROVED: 2, Variant.WORDED: 1}
    assert report.end_to_end_p95_ms == {Variant.PREAPPROVED: 800.0, Variant.WORDED: 2000.0}
    assert report.segment_p95_ms[(Variant.WORDED, Segment.INVITATION_TEXT)] == 1100.0
    assert report.segment_p95_ms[(Variant.PREAPPROVED, Segment.SYNTHESIS)] == 250.0
    assert report.floor_yields == 2 and report.floor_yield_p95_ms == 700.0


def test_each_bound_exceeded_is_a_finding_and_a_bound_met_exactly_is_not() -> None:
    exact = evaluate([sample(total=1000.0, invitation_text=100.0, output_guard=150.0, synthesis=400.0, transport=300.0, floor_decision=50.0)], [YieldSample(800.0)])
    assert exact.findings == ()
    over = evaluate(
        [sample(total=1000.5, synthesis=400.5), sample(Variant.WORDED, 2500.5, invitation_text=1200.5)],
        [YieldSample(800.5)],
    )
    assert over.findings == (
        Finding("segment-over-budget", "preapproved.synthesis", 400.5, 400),
        Finding("end-to-end-over-budget", "preapproved", 1000.5, 1000),
        Finding("segment-over-budget", "worded.invitation_text", 1200.5, 1200),
        Finding("end-to-end-over-budget", "worded", 2500.5, 2500),
        Finding("floor-yield-over-budget", "floor_yield", 800.5, 800),
    )
    assert not over.within_budget
    for segment, limit in ((Segment.FLOOR_DECISION, 50), (Segment.OUTPUT_GUARD, 150), (Segment.TRANSPORT, 300)):
        report = evaluate([sample(**{segment.value: limit + 1.0})])
        assert report.findings == (Finding("segment-over-budget", f"preapproved.{segment.value}", limit + 1.0, limit),)
    assert evaluate([sample(Variant.WORDED, 100.0, floor_decision=51.0)]).findings == (Finding("segment-over-budget", "worded.floor_decision", 51.0, 50),)


def test_the_p95_is_what_the_budget_is_measured_by_so_one_slow_invitation_in_twenty_five_does_not_fail_it() -> None:
    fast = [sample(total=400.0 + n) for n in range(24)]
    slow = sample(total=5000.0, synthesis=3000.0)
    assert evaluate([*fast, slow]).findings == ()  # 25 samples: the 95th percentile is the 24th
    assert evaluate([*fast[:22], slow, slow]).findings != ()


def test_a_measure_with_no_sample_has_no_p95_and_no_finding() -> None:
    empty = evaluate([])
    assert empty.findings == () and empty.invitations == {} and empty.end_to_end_p95_ms == {} and empty.floor_yield_p95_ms is None
    assert empty.floor_yields == 0 and empty.within_budget
    partial = evaluate([InvitationSample(Variant.WORDED, {Segment.SYNTHESIS: 100.0}, 300.0)])
    assert set(partial.segment_p95_ms) == {(Variant.WORDED, Segment.SYNTHESIS)} and partial.end_to_end_p95_ms == {Variant.WORDED: 300.0}


def test_the_report_is_ids_enums_counts_and_milliseconds_only() -> None:
    report = evaluate([sample(), sample(Variant.WORDED, 3000.0)], [YieldSample(900.0)])
    shown = report.as_dict()
    assert shown["invitations"] == {"preapproved": 1, "worded": 1} and shown["floor_yields"] == 1 and shown["floor_yield_p95_ms"] == 900.0
    assert shown["end_to_end_p95_ms"] == {"preapproved": 500.0, "worded": 3000.0}
    assert list(shown["segment_p95_ms"]) == sorted(shown["segment_p95_ms"])  # type: ignore[call-overload]
    assert shown["segment_p95_ms"]["worded.invitation_text"] == 40.0  # type: ignore[index]
    assert shown["findings"] == [
        {"code": "end-to-end-over-budget", "subject": "worded", "observed_ms": 3000.0, "budget_ms": 2500},
        {"code": "floor-yield-over-budget", "subject": "floor_yield", "observed_ms": 900.0, "budget_ms": 800},
    ]
    assert set(shown) == {"invitations", "segment_p95_ms", "end_to_end_p95_ms", "floor_yields", "floor_yield_p95_ms", "findings"}
