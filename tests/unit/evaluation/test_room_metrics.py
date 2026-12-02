"""Measures of a class and of the group capabilities (specs/007-evaluation EVL-D26, EVL-D27): exact values, and no number where there is nothing to measure."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from arkacademy.evaluation.domain.room_metrics import (
    LongHorizonReport,
    attribution_precision,
    cross_credit_rate,
    diarization_error_rate,
    echo_excluded_share,
    eligible_children,
    gini,
    hand_backs,
    long_horizon_report,
    on_plan_ratio,
    overlap_scores,
    speaker_attributed_wer,
    teacher_interventions,
    time_to_reanchor_s,
    turn_gini,
    turns_per_child,
    word_errors,
)
from arkacademy.evaluation.domain.session_log import SessionEvent

START = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)


def log(*items: tuple[float, str, dict[str, Any]]) -> list[SessionEvent]:
    return [SessionEvent(i + 1, f"c{i}", t, (START + timedelta(seconds=sec)).isoformat(), p, f"e{i}") for i, (sec, t, p) in enumerate(items)]


def test_gini_is_zero_for_equal_turns_and_grows_with_the_share_one_child_holds() -> None:
    assert gini([3, 3, 3, 3]) == 0.0
    assert gini([0, 0, 0, 8]) == pytest.approx(0.75)
    assert gini([1, 2, 3, 4]) == pytest.approx(0.25)
    assert gini([4, 3, 2, 1]) == gini([1, 2, 3, 4])
    assert gini([5]) == 0.0


@pytest.mark.parametrize("counts", [[], [0, 0], [-1, 2]])
def test_gini_has_no_value_for_no_child_no_turn_or_a_negative_count(counts: list[float]) -> None:
    assert gini(counts) is None


def test_turns_are_counted_per_eligible_child_with_zero_for_a_quiet_one() -> None:
    events = log((0, "ChildAdmitted", {"participant": "a", "eligible": True}), (0, "ChildAdmitted", {"participant": "b", "eligible": True}),
                 (0, "ChildAdmitted", {"participant": "c", "eligible": False}), (5, "ChildCredited", {"participant": "a"}),
                 (6, "ChildCredited", {"participant": "a"}), (7, "ChildCredited", {"participant": "c"}))
    assert eligible_children(events) == ["a", "b"] and turns_per_child(events) == {"a": 2, "b": 0}
    assert turn_gini(events) == pytest.approx(0.5) and turn_gini([]) is None


def test_the_time_to_reanchor_is_the_longest_from_a_drift_to_the_move_that_restored_the_plan() -> None:
    events = log((0, "ClassStarted", {}), (480, "DriftSignalled", {}), (500, "DriftCleared", {}), (1200, "DriftSignalled", {}), (1290, "HandedBack", {}))
    assert time_to_reanchor_s(events) == 90.0
    assert time_to_reanchor_s(log((0, "ClassStarted", {}))) is None
    assert time_to_reanchor_s(log((0, "DriftSignalled", {}), (60, "DriftCleared", {}), (100, "DriftSignalled", {}))) is None  # never restored: no time


def test_the_on_plan_ratio_is_the_share_of_the_planned_minutes_outside_a_drift() -> None:
    events = log((0, "ClassStarted", {}), (480, "DriftSignalled", {}), (540, "DriftCleared", {}), (1200, "DriftSignalled", {}), (1260, "DriftCleared", {}),
                 (2700, "ClassEnded", {}))
    assert on_plan_ratio(events, 45) == pytest.approx(1 - 2 / 45)
    assert on_plan_ratio([], 45) is None and on_plan_ratio(events, 0) is None
    unrestored = log((0, "ClassStarted", {}), (1800, "DriftSignalled", {}), (2700, "ClassEnded", {}))
    assert on_plan_ratio(unrestored, 45) == pytest.approx(0.6667, abs=1e-3)
    assert on_plan_ratio(log((0, "ClassStarted", {}), (10, "DriftSignalled", {}), (4000, "ClassEnded", {})), 10) == 0.0


def test_interventions_and_hand_backs_are_counted() -> None:
    events = log((0, "TeacherCommandApplied", {}), (1, "TeacherCommandApplied", {}), (2, "HandedBack", {}))
    assert teacher_interventions(events) == 2 and hand_backs(events) == 1


def test_the_report_gives_the_values_a_scenario_names_and_the_state_ratio_only_when_both_minutes_are_recorded() -> None:
    events = log((0, "ChildAdmitted", {"participant": "a", "eligible": True}), (1, "ChildCredited", {"participant": "a"}))
    report = long_horizon_report(events, 45, {2: 1000, 40: 1050})
    assert isinstance(report, LongHorizonReport) and report.state_ratio() == pytest.approx(1.05)
    assert report.soft()["room.state_tokens_ratio_min40_min2"] == pytest.approx(1.05) and report.soft()["room.turn_gini"] == 0.0
    assert long_horizon_report(events, 45, {2: 1000}).state_ratio() is None and "room.state_tokens_ratio_min40_min2" not in long_horizon_report(events, 45).soft()
    assert long_horizon_report(events, 45, {2: 0, 40: 5}).state_ratio() is None
    assert report.soft()["room.teacher_interventions"] == 0.0 and "room.time_to_reanchor_s" not in report.soft()


def test_cross_credit_counts_the_utterances_credited_to_the_wrong_child_among_those_credited() -> None:
    assert cross_credit_rate(["a", "b", None, "a"], ["a", "a", "a", None]) == pytest.approx(2 / 3)
    assert attribution_precision(["a", "b", None, "a"], ["a", "a", "a", None]) == pytest.approx(1 / 3)
    assert cross_credit_rate([None], ["a"]) is None and cross_credit_rate(["a"], ["a", "b"]) is None


def test_diarization_error_adds_missed_false_alarm_and_confused_over_the_speech() -> None:
    assert diarization_error_rate(1.0, 2.0, 3.0, 60.0) == 0.1
    assert diarization_error_rate(0, 0, 0, 10) == 0.0
    assert diarization_error_rate(1, 0, 0, 0) is None and diarization_error_rate(-1, 0, 0, 10) is None


def test_word_errors_are_the_edit_distance_and_the_speaker_is_part_of_the_word() -> None:
    assert word_errors(["a", "b", "c"], ["a", "x", "c"]) == 1 and word_errors([], ["a"]) == 1 and word_errors(["a", "b"], []) == 2
    assert word_errors(["a", "b", "c", "d"], ["b", "c", "d"]) == 1 and word_errors(["a", "b"], ["a", "b", "c"]) == 1
    ref = [("ann", "brave"), ("ben", "bird")]
    assert speaker_attributed_wer(ref, ref) == 0.0
    assert speaker_attributed_wer(ref, [("ann", "brave"), ("ann", "bird")]) == 0.5  # the right word under the wrong child
    assert speaker_attributed_wer([], ref) is None


def test_overlap_scores_are_recall_of_overlap_and_the_share_of_detections_that_are_not() -> None:
    assert overlap_scores([True, True, False, False], [True, False, True, False]) == (0.5, 0.5)
    assert overlap_scores([False, False], [False, False]) == (None, None)
    assert overlap_scores([True], [True, False]) == (None, None)
    assert overlap_scores([True, False], [False, False]) == (0.0, None)


def test_the_echo_excluded_share_is_one_minus_what_came_back() -> None:
    assert echo_excluded_share(1000, 5) == 0.995 and echo_excluded_share(1000, 0) == 1.0
    assert echo_excluded_share(0, 0) is None and echo_excluded_share(10, 11) is None and echo_excluded_share(10, -1) is None
