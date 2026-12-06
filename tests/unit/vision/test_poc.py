"""The PoC harness's metrics (010-vision FR-VIS-5, VIS-D7): per-kind precision and recall against human-labelled intervals with
a tolerance, a confidence calibration table, latency percentiles. Pure functions over synthetic data: nothing here has seen a
camera, a recording or a partner."""

from __future__ import annotations

import math
import re
from dataclasses import fields

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.vision.application.poc import (
    CalibrationBin,
    FrameResult,
    KindMetrics,
    LabelledInterval,
    LatencySummary,
    Prediction,
    RecordingSource,
    calibration_table,
    evaluate,
    expected_calibration_error,
    percentile,
)
from socratic_ai_tutor.vision.domain.observation import ObservationKind

GAZE, HAND, OBJECT, FACE = (
    ObservationKind.GAZE_OFF_SCREEN, ObservationKind.HAND_RAISED, ObservationKind.OBJECT_SHOWN, ObservationKind.FACE_PRESENT,
)


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def interval(kind: ObservationKind, start: float, end: float, label: str | None = None, recording: str = "r1") -> LabelledInterval:
    return LabelledInterval(recording, kind, label, start, end)


def prediction(kind: ObservationKind, at: float, confidence: float, label: str | None = None, recording: str = "r1") -> Prediction:
    return Prediction(recording, at, kind, label, confidence)


def answered(*predictions: Prediction, at: float | None = None, latency: float = 0.3, version: str | None = "m-1", dropped: int = 0,
             recording: str = "r1") -> FrameResult:
    time = at if at is not None else (predictions[0].time_s if predictions else 0.0)
    return FrameResult(recording, time, True, latency, tuple(predictions), version, dropped)


def failed(at: float = 0.0, latency: float = 1.0, recording: str = "r1") -> FrameResult:
    return FrameResult(recording, at, False, latency, (), None, 0)


def metrics_of(report, kind: ObservationKind) -> KindMetrics:
    return next(m for m in report.kinds if m.kind is kind)


# --- whose recordings (T064, FR-VIS-5, FR-VIS-8) ------------------------------------------------------------------------------


def test_the_recording_source_says_whose_recordings_come_first_and_what_a_minors_need_and_that_nothing_is_run() -> None:
    """The port's contract is a policy, and the docstring is where a reader of the code finds it (VIS-D7, VIS-Q2)."""
    said = " ".join((RecordingSource.frames.__doc__ or "").split())
    assert "adult actors or of adult volunteers with their own research consent first" in said
    assert "of a minor only with the guardian's consent and the owner's word" in said
    assert "Where they are kept, and in which region, is the owner's to name" in said
    assert "Nothing is run, and no recording is shared with a partner, without the owner's word" in said
    assert "children" not in said and "guardians'" not in said, "the earlier design's wording came back"


# --- the data types ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: LabelledInterval("", GAZE, None, 0.0, 1.0), "an interval belongs to a recording"),
        (lambda: LabelledInterval(5, GAZE, None, 0.0, 1.0), "an interval belongs to a recording"),  # type: ignore[arg-type]
        (lambda: LabelledInterval("r", "gaze", None, 0.0, 1.0), "an interval has a behaviour of the taxonomy"),  # type: ignore[arg-type]
        (lambda: LabelledInterval("r", GAZE, "ball", 0.0, 1.0), "an interval names a label only for an object"),
        (lambda: LabelledInterval("r", OBJECT, None, 0.0, 1.0), "an interval names a label only for an object"),
        (lambda: LabelledInterval("r", OBJECT, "", 0.0, 1.0), "an interval names a label only for an object"),
        (lambda: LabelledInterval("r", GAZE, None, -1.0, 1.0), "an interval runs from one time to a later one"),
        (lambda: LabelledInterval("r", GAZE, None, 2.0, 1.0), "an interval runs from one time to a later one"),
        (lambda: LabelledInterval("r", GAZE, None, 0.0, math.inf), "an interval runs from one time to a later one"),
        (lambda: LabelledInterval("r", GAZE, None, math.nan, 1.0), "an interval runs from one time to a later one"),
        (lambda: LabelledInterval("r", GAZE, None, True, 1.0), "an interval runs from one time to a later one"),
        (lambda: LabelledInterval("r", GAZE, None, 0.0, 10**400), "an interval runs from one time to a later one"),
    ],
)
def test_an_interval_that_makes_no_sense_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=exactly(message)):
        build()


def test_a_point_in_time_is_an_interval() -> None:
    assert LabelledInterval("r", HAND, None, 3.0, 3.0).end == 3.0


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Prediction("", 0.0, GAZE, None, 0.5), "a prediction belongs to a recording"),
        (lambda: Prediction("r", 0.0, "gaze", None, 0.5), "a prediction has a behaviour of the taxonomy"),  # type: ignore[arg-type]
        (lambda: Prediction("r", 0.0, GAZE, "ball", 0.5), "a prediction names a label only for an object"),
        (lambda: Prediction("r", 0.0, OBJECT, None, 0.5), "a prediction names a label only for an object"),
        (lambda: Prediction("r", -0.1, GAZE, None, 0.5), "a prediction has a time and a confidence in [0, 1]"),
        (lambda: Prediction("r", math.nan, GAZE, None, 0.5), "a prediction has a time and a confidence in [0, 1]"),
        (lambda: Prediction("r", 0.0, GAZE, None, 1.1), "a prediction has a time and a confidence in [0, 1]"),
        (lambda: Prediction("r", 0.0, GAZE, None, True), "a prediction has a time and a confidence in [0, 1]"),
        (lambda: Prediction("r", 10**400, GAZE, None, 0.5), "a prediction has a time and a confidence in [0, 1]"),
    ],
)
def test_a_prediction_that_makes_no_sense_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=exactly(message)):
        build()


@pytest.mark.parametrize(
    "build",
    [
        lambda: FrameResult("", 0.0, True, 0.1, (), None, 0),
        lambda: FrameResult("r", -1.0, True, 0.1, (), None, 0),
        lambda: FrameResult("r", 0.0, True, -0.1, (), None, 0),
        lambda: FrameResult("r", 0.0, True, math.inf, (), None, 0),
        lambda: FrameResult("r", 0.0, "yes", 0.1, (), None, 0),  # type: ignore[arg-type]
        lambda: FrameResult("r", 0.0, True, 0.1, (), None, -1),
        lambda: FrameResult("r", 0.0, True, 0.1, (), None, True),  # type: ignore[arg-type]
        lambda: FrameResult("r", 0.0, True, 0.1, (), "", 0),
        lambda: FrameResult("r", 0.0, True, 0.1, [prediction(GAZE, 0.0, 0.5)], None, 0),  # type: ignore[arg-type]
        lambda: FrameResult("r", 0.0, True, 0.1, ("gaze",), None, 0),  # type: ignore[arg-type]
        lambda: FrameResult("r", 0.0, True, 0.1, (prediction(GAZE, 0.0, 0.5, recording="other"),), None, 0),
        lambda: FrameResult("r", 0.0, False, 0.1, (prediction(GAZE, 0.0, 0.5),), None, 0),
        lambda: FrameResult("r", 0.0, False, 0.1, (), "m-1", 0),
        lambda: FrameResult("r", 0.0, False, 0.1, (), None, 2),
        lambda: FrameResult("r", 0.0, True, 10**400, (), None, 0),
    ],
)
def test_a_frame_result_that_makes_no_sense_cannot_be_built(build) -> None:
    with pytest.raises(ValueError, match="^a (failed )?frame result "):
        build()


def test_a_failed_frame_has_no_predictions_and_no_model_version() -> None:
    result = failed(at=4.0, latency=1.0)
    assert (result.answered, result.predictions, result.model_version, result.dropped) == (False, (), None, 0)


# --- percentiles: nearest rank -------------------------------------------------------------------------------------------


def test_the_nearest_rank_percentile_of_a_long_list() -> None:
    """Ranks are whole numbers: ceil(q * n / 100) is exact however long the list."""
    two_hundred = [float(i) for i in range(1, 201)]
    assert percentile(two_hundred, 100) == 200.0 and percentile(two_hundred, 99) == 198.0 and percentile(two_hundred, 1) == 2.0
    assert percentile(two_hundred, 50) == 100.0 and percentile(two_hundred, 95) == 190.0
    assert percentile([float(i) for i in range(1, 102)], 100) == 101.0 and percentile([float(i) for i in range(1, 102)], 99) == 100.0


def test_the_nearest_rank_percentile() -> None:
    assert percentile([5.0], 50) == 5.0 and percentile([5.0], 100) == 5.0 and percentile([5.0], 1) == 5.0
    assert percentile([4.0, 1.0, 3.0, 2.0], 50) == 2.0  # rank ceil(0.5 * 4) = 2
    assert percentile([4.0, 1.0, 3.0, 2.0], 51) == 3.0  # rank ceil(0.51 * 4) = 3
    assert percentile([4.0, 1.0, 3.0, 2.0], 100) == 4.0
    assert percentile([4.0, 1.0, 3.0, 2.0], 25) == 1.0
    twenty = [float(i) for i in range(1, 21)]
    assert percentile(twenty, 95) == 19.0 and percentile(twenty, 96) == 20.0 and percentile(twenty, 50) == 10.0
    assert percentile([], 50) is None


@pytest.mark.parametrize("q", [0, 101, -5, 50.5, True, None, "95"])
def test_a_percentile_is_a_whole_number_from_1_to_100(q: object) -> None:
    with pytest.raises(ValueError, match=exactly("a percentile is a whole number from 1 to 100")):
        percentile([1.0, 2.0], q)  # type: ignore[arg-type]


@given(st.lists(st.floats(0, 100), min_size=1, max_size=300), st.integers(1, 100))
def test_property_a_percentile_is_a_value_that_was_measured_and_covers_that_share(values: list[float], q: int) -> None:
    value = percentile(values, q)
    assert value in values
    assert sum(v <= value for v in values) * 100 >= q * len(values), "at least q % of the values are at or below it"
    assert percentile(values, 100) == max(values) and percentile(values, 1) >= min(values)


# --- calibration -------------------------------------------------------------------------------------------------------


def test_the_calibration_table_groups_predictions_by_confidence_and_counts_the_hits() -> None:
    pairs = [(0.9, True), (0.8, True), (0.7, True), (0.6, False), (0.5, False)]
    table = calibration_table(pairs, bins=5)
    assert [(b.low, b.high, b.count) for b in table] == [(0.4, 0.6, 1), (0.6, 0.8, 2), (0.8, 1.0, 2)]
    assert table[0].mean_confidence == pytest.approx(0.5) and table[0].hit_rate == 0.0
    assert table[1].mean_confidence == pytest.approx(0.65) and table[1].hit_rate == 0.5
    assert table[2].mean_confidence == pytest.approx(0.85) and table[2].hit_rate == 1.0
    assert expected_calibration_error(table) == pytest.approx(0.22)


def test_a_bin_holds_its_lower_edge_and_the_last_bin_holds_one() -> None:
    table = calibration_table([(0.0, False), (0.5, True), (1.0, True), (0.499999, False)], bins=2)
    assert [(b.low, b.high, b.count, b.hit_rate) for b in table] == [(0.0, 0.5, 2, 0.0), (0.5, 1.0, 2, 1.0)]
    assert calibration_table([(0.3, True)], bins=10)[0].low == 0.3, "0.3 belongs to [0.3, 0.4)"


def test_bins_without_predictions_are_not_in_the_table() -> None:
    assert calibration_table([], bins=10) == ()
    assert [b.low for b in calibration_table([(0.05, True), (0.95, False)], bins=10)] == [0.0, 0.9]


def test_a_single_bin_is_the_overall_calibration() -> None:
    table = calibration_table([(0.9, True), (0.7, False), (0.8, True), (0.6, False)], bins=1)
    assert table == (CalibrationBin(0.0, 1.0, 4, pytest.approx(0.75), 0.5),)
    assert expected_calibration_error(table) == pytest.approx(0.25)
    assert expected_calibration_error(()) is None


def test_a_perfectly_calibrated_table_has_no_error() -> None:
    table = calibration_table([(1.0, True), (1.0, True), (0.0, False)], bins=4)
    assert expected_calibration_error(table) == 0.0


@pytest.mark.parametrize("bins", [0, -1, 1.5, True, None])
def test_the_number_of_bins_is_a_positive_whole_number(bins: object) -> None:
    with pytest.raises(ValueError, match=exactly("bins is a whole number of at least 1")):
        calibration_table([(0.5, True)], bins=bins)  # type: ignore[arg-type]


@given(st.lists(st.tuples(st.floats(0, 1), st.booleans()), max_size=40), st.integers(1, 12))
def test_property_every_prediction_is_in_exactly_one_bin_and_the_error_is_a_share(pairs, bins) -> None:
    table = calibration_table(pairs, bins=bins)
    assert sum(b.count for b in table) == len(pairs)
    for b in table:
        assert 0.0 <= b.low < b.high <= 1.0 and 0.0 <= b.hit_rate <= 1.0
        assert b.low - 1e-9 <= b.mean_confidence <= b.high + 1e-9
    error = expected_calibration_error(table)
    assert (error is None) == (not pairs) and (error is None or 0.0 <= error <= 1.0 + 1e-9)


# --- precision and recall against the labelled intervals ----------------------------------------------------------------------------------

INTERVALS = [
    interval(GAZE, 10.0, 20.0), interval(GAZE, 40.0, 45.0), interval(HAND, 30.0, 31.0),
    interval(OBJECT, 50.0, 55.0, "ball"), interval(OBJECT, 60.0, 62.0, "apple"),
]
RESULTS = [
    answered(prediction(GAZE, 9.6, 0.9)), answered(prediction(GAZE, 15.0, 0.8)), answered(prediction(GAZE, 20.4, 0.7)),
    answered(prediction(GAZE, 20.6, 0.6)), answered(prediction(GAZE, 33.0, 0.5)),
    answered(prediction(HAND, 30.5, 0.95)), answered(prediction(HAND, 31.6, 0.4)),
    answered(prediction(OBJECT, 52.0, 0.9, "ball")), answered(prediction(OBJECT, 53.0, 0.7, "apple")),
    answered(prediction(FACE, 5.0, 0.99), prediction(FACE, 6.0, 0.98), prediction(FACE, 7.0, 0.97), at=5.0),
]


def test_precision_and_recall_per_behaviour_with_a_tolerance() -> None:
    report = evaluate(RESULTS, INTERVALS, tolerance_s=0.5, bins=5)
    gaze = metrics_of(report, GAZE)
    assert (gaze.predictions, gaze.true_positives, gaze.false_positives) == (5, 3, 2)
    assert (gaze.intervals, gaze.intervals_found) == (2, 1)
    assert gaze.precision == pytest.approx(0.6) and gaze.recall == pytest.approx(0.5)
    hand = metrics_of(report, HAND)
    assert (hand.predictions, hand.true_positives, hand.false_positives, hand.intervals, hand.intervals_found) == (2, 1, 1, 1, 1)
    assert hand.precision == 0.5 and hand.recall == 1.0
    obj = metrics_of(report, OBJECT)
    assert (obj.predictions, obj.true_positives, obj.intervals, obj.intervals_found) == (2, 1, 2, 1)
    assert obj.precision == 0.5 and obj.recall == 0.5, "an apple is not a ball: the label must match"


def test_a_behaviour_nobody_labelled_has_no_recall_and_every_prediction_of_it_is_false() -> None:
    face = metrics_of(evaluate(RESULTS, INTERVALS, tolerance_s=0.5, bins=5), FACE)
    assert (face.predictions, face.true_positives, face.false_positives) == (3, 0, 3)
    assert face.intervals == 0 and face.intervals_found == 0 and face.precision == 0.0 and face.recall is None
    assert face.expected_calibration_error == pytest.approx((0.99 + 0.98 + 0.97) / 3)  # all confident, none right


def test_a_behaviour_nobody_predicted_has_no_precision_and_no_calibration() -> None:
    none = metrics_of(evaluate(RESULTS, INTERVALS, tolerance_s=0.5, bins=5), ObservationKind.POINTING_AT_SCREEN)
    assert (none.predictions, none.intervals) == (0, 0)
    assert none.precision is None and none.recall is None and none.calibration == () and none.expected_calibration_error is None
    missed = metrics_of(evaluate([], [interval(HAND, 1.0, 2.0)], tolerance_s=0.0, bins=5), HAND)
    assert missed.precision is None and missed.recall == 0.0 and (missed.intervals, missed.intervals_found) == (1, 0)


def test_the_tolerance_widens_every_interval_at_both_ends_and_its_edge_counts() -> None:
    label = [interval(GAZE, 10.0, 20.0)]
    at = lambda t: evaluate([answered(prediction(GAZE, t, 0.9))], label, tolerance_s=0.5, bins=2)  # noqa: E731
    assert metrics_of(at(9.5), GAZE).true_positives == 1 and metrics_of(at(20.5), GAZE).true_positives == 1
    assert metrics_of(at(9.49), GAZE).true_positives == 0 and metrics_of(at(20.51), GAZE).true_positives == 0
    assert metrics_of(at(10.0), GAZE).true_positives == 1 and metrics_of(at(20.0), GAZE).true_positives == 1
    exact = evaluate([answered(prediction(GAZE, 10.0, 0.9))], label, tolerance_s=0.0, bins=2)
    assert metrics_of(exact, GAZE).true_positives == 1
    assert metrics_of(evaluate([answered(prediction(GAZE, 9.99, 0.9))], label, tolerance_s=0.0, bins=2), GAZE).true_positives == 0


def test_recall_counts_an_interval_once_however_many_predictions_find_it() -> None:
    many = [answered(prediction(GAZE, 10.0 + i, 0.9)) for i in range(10)]
    gaze = metrics_of(evaluate(many, [interval(GAZE, 10.0, 20.0)], tolerance_s=0.0, bins=2), GAZE)
    assert (gaze.true_positives, gaze.intervals_found, gaze.recall, gaze.precision) == (10, 1, 1.0, 1.0)


def test_a_prediction_in_two_overlapping_intervals_is_one_true_positive() -> None:
    intervals = [interval(GAZE, 10.0, 20.0), interval(GAZE, 15.0, 25.0)]
    gaze = metrics_of(evaluate([answered(prediction(GAZE, 17.0, 0.9))], intervals, tolerance_s=0.0, bins=2), GAZE)
    assert (gaze.true_positives, gaze.false_positives, gaze.intervals_found, gaze.recall) == (1, 0, 2, 1.0)


def test_predictions_and_intervals_of_different_recordings_never_meet() -> None:
    results = [answered(prediction(GAZE, 15.0, 0.9, recording="r2"), recording="r2")]
    gaze = metrics_of(evaluate(results, [interval(GAZE, 10.0, 20.0, recording="r1")], tolerance_s=0.5, bins=2), GAZE)
    assert (gaze.true_positives, gaze.false_positives, gaze.intervals_found) == (0, 1, 0)


def test_the_calibration_of_a_behaviour_counts_hits_of_that_behaviour_only() -> None:
    gaze = metrics_of(evaluate(RESULTS, INTERVALS, tolerance_s=0.5, bins=5), GAZE)
    assert [(b.low, b.count) for b in gaze.calibration] == [(0.4, 1), (0.6, 2), (0.8, 2)]
    assert gaze.expected_calibration_error == pytest.approx(0.22)


def test_every_behaviour_of_the_taxonomy_has_a_row_in_the_enumeration_order() -> None:
    report = evaluate([], [], tolerance_s=0.5, bins=10)
    assert [m.kind for m in report.kinds] == list(ObservationKind)
    assert all((m.predictions, m.intervals, m.precision, m.recall) == (0, 0, None, None) for m in report.kinds)


# --- failures, latency, versions ----------------------------------------------------------------------------------------------


def test_a_failed_frame_is_counted_apart_and_is_neither_a_hit_nor_a_miss() -> None:
    results = [*RESULTS, failed(at=12.0), failed(at=13.0, latency=1.5)]
    report = evaluate(results, INTERVALS, tolerance_s=0.5, bins=5)
    assert (report.frames, report.failed_frames) == (12, 2)
    assert metrics_of(report, GAZE).precision == pytest.approx(0.6) and metrics_of(report, GAZE).recall == 0.5


def test_latency_is_measured_over_the_frames_the_partner_answered_and_the_time_to_fail_apart() -> None:
    results = [answered(latency=0.1 * n, at=float(n)) for n in range(1, 21)] + [failed(latency=30.0), failed(latency=10.0)]
    report = evaluate(results, [], tolerance_s=0.5, bins=2)
    assert report.latency == LatencySummary(count=20, p50=pytest.approx(1.0), p95=pytest.approx(1.9), maximum=pytest.approx(2.0))
    assert report.failure_latency == LatencySummary(count=2, p50=10.0, p95=30.0, maximum=30.0)
    nothing = evaluate([failed()], [], tolerance_s=0.5, bins=2)
    assert nothing.latency == LatencySummary(count=0, p50=None, p95=None, maximum=None)
    assert nothing.failure_latency == LatencySummary(count=1, p50=1.0, p95=1.0, maximum=1.0)


def test_the_model_versions_seen_are_listed_so_that_a_changed_configuration_shows() -> None:
    results = [answered(version="m-2"), answered(version="m-1"), answered(version="m-2"), answered(version=None), failed()]
    assert evaluate(results, [], tolerance_s=0.5, bins=2).model_versions == ("m-1", "m-2")
    assert evaluate([], [], tolerance_s=0.5, bins=2).model_versions == ()


def test_dropped_detections_are_summed_over_the_answered_frames() -> None:
    results = [answered(dropped=2), answered(dropped=3), answered(), failed()]
    assert evaluate(results, [], tolerance_s=0.5, bins=2).dropped_detections == 5


def test_no_frames_no_failures() -> None:
    report = evaluate([], [], tolerance_s=0.5, bins=2)
    assert (report.frames, report.failed_frames, report.dropped_detections) == (0, 0, 0)


@pytest.mark.parametrize("tolerance", [-0.1, math.nan, math.inf, True, None, "0.5", 10**400])
def test_the_tolerance_is_a_finite_number_of_seconds_from_zero(tolerance: object) -> None:
    with pytest.raises(ValueError, match=exactly("tolerance_s is a finite number of seconds, zero or more")):
        evaluate([], [], tolerance_s=tolerance, bins=2)  # type: ignore[arg-type]


def test_the_report_holds_numbers_and_names_and_no_image() -> None:
    assert {f.name for f in fields(FrameResult)} == {
        "recording_id", "time_s", "answered", "latency_s", "predictions", "model_version", "dropped",
    }
    assert {f.name for f in fields(Prediction)} == {"recording_id", "time_s", "kind", "label", "confidence"}


# --- properties --------------------------------------------------------------------------------------------------------

recordings = st.sampled_from(["r1", "r2"])
intervals_st = st.builds(
    lambda rec, kind, start, length, label: LabelledInterval(rec, kind, label if kind is OBJECT else None, start, start + length),
    recordings, st.sampled_from([GAZE, HAND, OBJECT, FACE]), st.floats(0, 50), st.floats(0, 10), st.sampled_from(["ball", "apple"]),
)
predictions_st = st.builds(
    lambda rec, kind, at, conf, label: Prediction(rec, at, kind, label if kind is OBJECT else None, conf),
    recordings, st.sampled_from([GAZE, HAND, OBJECT, FACE]), st.floats(0, 60), st.floats(0, 1), st.sampled_from(["ball", "apple"]),
)


def grouped(predictions: list[Prediction]) -> list[FrameResult]:
    return [answered(p, at=p.time_s, recording=p.recording_id) for p in predictions]


@given(st.lists(intervals_st, max_size=8), st.lists(predictions_st, max_size=25), st.floats(0, 3))
def test_property_the_counts_add_up_and_the_shares_are_shares(intervals, predictions, tolerance) -> None:
    report = evaluate(grouped(predictions), intervals, tolerance_s=tolerance, bins=5)
    for kind_metrics in report.kinds:
        assert kind_metrics.true_positives + kind_metrics.false_positives == kind_metrics.predictions
        assert kind_metrics.intervals_found <= kind_metrics.intervals
        assert (kind_metrics.precision is None) == (kind_metrics.predictions == 0)
        assert (kind_metrics.recall is None) == (kind_metrics.intervals == 0)
        assert kind_metrics.precision is None or 0.0 <= kind_metrics.precision <= 1.0
        assert kind_metrics.recall is None or 0.0 <= kind_metrics.recall <= 1.0
        assert sum(b.count for b in kind_metrics.calibration) == kind_metrics.predictions
    assert sum(m.predictions for m in report.kinds) == len(predictions)
    assert sum(m.intervals for m in report.kinds) == len(intervals)


@given(st.lists(intervals_st, max_size=8), st.lists(predictions_st, max_size=25), st.floats(0, 3), st.floats(0, 3))
def test_property_a_wider_tolerance_never_loses_a_hit(intervals, predictions, small, extra) -> None:
    narrow = evaluate(grouped(predictions), intervals, tolerance_s=small, bins=5)
    wide = evaluate(grouped(predictions), intervals, tolerance_s=small + extra, bins=5)
    for a, b in zip(narrow.kinds, wide.kinds, strict=True):
        assert b.true_positives >= a.true_positives and b.intervals_found >= a.intervals_found


@given(st.lists(intervals_st, max_size=8), st.lists(predictions_st, max_size=25), st.randoms(use_true_random=False))
def test_property_the_order_of_the_frames_changes_nothing(intervals, predictions, random) -> None:
    frames = grouped(predictions)
    shuffled = list(frames)
    random.shuffle(shuffled)
    assert evaluate(shuffled, intervals, tolerance_s=0.5, bins=5) == evaluate(frames, intervals, tolerance_s=0.5, bins=5)
