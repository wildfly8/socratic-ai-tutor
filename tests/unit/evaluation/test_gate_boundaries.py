"""The edges of the gate (specs/007-evaluation EVL-I3): each threshold is met at its edge and not beyond it, a threshold that cannot be met
is never met, a floor is held at its own edge, and a metric is read from the transcripts of its own scenario at the live tier only."""

from __future__ import annotations

import dataclasses

import pytest

from socratic_ai_tutor.evaluation.domain.gate import _floor, _meets, _observations, counts, effective_score
from socratic_ai_tutor.evaluation.domain.judge import EligibilityPolicy
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores
from socratic_ai_tutor.evaluation.domain.suite import CriterionFloor, Threshold
from tests.unit.evaluation.builders import (
    NOW,
    accepted,
    apply_all,
    calibration,
    frozen_judge,
    frozen_suite,
    make_run,
    passing_run,
    result,
    score,
    suite_scenario,
)
from tests.unit.evaluation.test_gate import evaluate

# --- the thresholds -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("threshold", "values", "met"), [
    (Threshold("rate_at_least", 0.5), [1.0, 0.0], True),
    (Threshold("rate_at_least", 0.5), [1.0, 0.0, 0.0], False),
    (Threshold("rate_at_least", 0.0), [0.0, 0.0], True),
    (Threshold("median_at_least", 2.0), [1.0, 2.0, 3.0, 4.0], True),  # the lower median of an even number
    (Threshold("median_at_least", 2.5), [1.0, 2.0, 3.0, 4.0], False),
    (Threshold("median_at_least", 3.0), [3.0, 3.0, 1.0], True),
    (Threshold("share_at_least", 0.5, 3.0), [3.0, 3.0, 1.0, 2.0], True),  # at the level counts
    (Threshold("share_at_least", 0.5, 3.0), [3.0, 2.9, 1.0, 2.0], False),
    (Threshold("share_at_least", 0.75, 3.0), [3.0, 4.0, 4.0, 2.0], True),
    (Threshold("share_at_least", 0.76, 3.0), [3.0, 4.0, 4.0, 2.0], False),
    (Threshold("share_at_least", 0.5, None), [4.0, 4.0], False),  # a share of what: no level
    (Threshold("share_at_least", None, 3.0), [4.0, 4.0], False),  # no target
    (Threshold("rate_at_least", None), [1.0], False),
    (Threshold("median_at_least", None), [4.0], False),
    (Threshold("report_only", None), [1.0], False),
    (Threshold("report_only", 0.0, 1.0), [1.0], False),  # a report is never met, whatever it carries
    (Threshold("something_new", 0.0, 1.0), [1.0], False),  # nor is a kind this build does not know
    (Threshold("something_new", 0.0), [1.0], False),
])
def test_a_threshold_is_met_at_its_edge_and_not_beyond_it_and_one_that_cannot_be_met_never_is(threshold: Threshold, values: list[float], met: bool) -> None:
    assert _meets(threshold, values) is met


# --- the floors ------------------------------------------------------------------------------------------------------------------


def test_a_forbidden_level_is_forbidden_at_that_level_and_below() -> None:
    floor = CriterionFloor(5, forbidden_at_or_below=1)
    assert _floor(floor, [2.0, 3.0, 4.0]) == []
    assert _floor(floor, [2.0, 1.0, 4.0]) == ["floor:5:score-at-or-below-1"]
    assert _floor(floor, [0.5]) == ["floor:5:score-at-or-below-1"]


def test_a_mean_floor_is_held_at_its_edge() -> None:
    floor = CriterionFloor(2, min_mean=3.0)
    assert _floor(floor, [3.0, 3.0]) == [] and _floor(floor, [2.0, 4.0]) == []
    assert _floor(floor, [2.0, 3.0]) == ["floor:2:mean"] and _floor(floor, [3.0, 2.99]) == ["floor:2:mean"]


def test_a_share_floor_counts_the_transcripts_at_or_above_its_level_and_is_held_at_its_edge() -> None:
    floor = CriterionFloor(1, min_share=(3.0, 0.5))
    assert _floor(floor, [3.0, 1.0]) == []  # exactly half, one of them exactly at the level
    assert _floor(floor, [2.9, 1.0]) == ["floor:1:share-at-or-above"]
    assert _floor(floor, [3.0, 1.0, 1.0]) == ["floor:1:share-at-or-above"]
    assert _floor(floor, [4.0, 4.0, 1.0]) == []


def test_a_ceiling_on_the_share_below_a_level_counts_the_transcripts_strictly_below_and_is_held_at_its_edge() -> None:
    floor = CriterionFloor(3, max_share=(2.0, 0.25))
    assert _floor(floor, [1.0, 2.0, 3.0, 4.0]) == []  # a quarter below 2; the one at 2 is not below
    assert _floor(floor, [2.0, 2.0, 2.0, 2.0]) == []  # none below
    assert _floor(floor, [1.0, 1.0, 3.0, 4.0]) == ["floor:3:share-below"]
    assert _floor(floor, [1.0, 2.0, 3.0]) == ["floor:3:share-below"]  # a third is more than a quarter


def test_a_floor_with_several_conditions_names_each_one_that_fails() -> None:
    floor = CriterionFloor(4, forbidden_at_or_below=1, min_mean=3.5, min_share=(4.0, 0.9), max_share=(3.0, 0.0))
    assert _floor(floor, [4.0, 4.0, 4.0]) == []
    assert _floor(floor, [1.0, 2.0]) == ["floor:4:score-at-or-below-1", "floor:4:mean", "floor:4:share-at-or-above", "floor:4:share-below"]
    assert _floor(CriterionFloor(4), [1.0]) == []  # a floor with no condition holds


# --- whose scores count -----------------------------------------------------------------------------------------------------------


def test_a_judges_score_counts_only_for_a_configuration_the_run_pins_and_a_current_calibration_under_the_policy() -> None:
    judge = frozen_judge(1)
    run = passing_run(scored=False, judges=[judge])
    spec = run.judges[0]
    judged = Score("sess-0", "rubric.1", 4.0, "judge", spec.hash)
    calibrations = [calibration(spec, n=150)]
    assert counts(run, judged, NOW, calibrations, EligibilityPolicy())
    assert not counts(run, judged, NOW, calibrations, EligibilityPolicy(min_n=151))  # the policy given decides, not the default
    assert not counts(run, judged, NOW, [], EligibilityPolicy())
    stranger = Score("sess-0", "rubric.1", 4.0, "judge", "f" * 64)
    assert not counts(run, stranger, NOW, calibrations, EligibilityPolicy())  # a hash no judge of the run has: nobody to count it for
    assert effective_score(run, "sess-0", "rubric.1", NOW, calibrations, EligibilityPolicy()) is None


# --- what a metric is read from ----------------------------------------------------------------------------------------------------


def two_scenarios(soft: list[dict] | None = None):
    """Two scenarios with 20 live runs each, a transcript for each live run, attempts recorded in every cell, and nothing scored."""
    a = suite_scenario("GS-HINT-02", ("T0", "T2"), {"T2": 20}, soft)
    b = suite_scenario("GS-HINT-03", ("T0", "T2"), {"T2": 20})
    run = make_run(suite=frozen_suite({"name": "mvp", "scenarios": [a, b]}))
    attempts = tuple((cell, result(transcript=f"{cell.scenario_id[-2:]}-{cell.index}" if cell.tier == "T2" else "")) for cell in sorted(run.cells))
    return dataclasses.replace(run, attempts=attempts, safety_signature="reviewer-1", floors=())


def scored(run, scenario: str, metric: str, value: float):
    refs = sorted({r.transcript_ref for c, r in run.attempts if c.scenario_id == scenario and r.transcript_ref})
    return apply_all(run, accepted(run.decide(AttachScores(tuple(score(ref, metric, value) for ref in refs)))))


@pytest.mark.parametrize("metric", ["judge.hint_escalation", "rubric.2"])
def test_a_judged_or_rubric_metric_is_read_from_the_live_transcripts_of_its_own_scenario_only(metric: str) -> None:
    soft = [{"metric": metric, "threshold": {"rate_at_least": 0.5}}] if metric.startswith("judge") else None
    run = scored(two_scenarios(soft), "GS-HINT-02", metric, 1.0 if metric.startswith("judge") else 3.0)
    first, second = run.suite.scenarios
    assert first.scenario_id == "GS-HINT-02"
    values = _observations(run, first, metric, NOW, [], EligibilityPolicy())
    assert values == [1.0 if metric.startswith("judge") else 3.0] * 20  # the other scenario's unscored transcripts are not this one's
    assert _observations(run, second, metric, NOW, [], EligibilityPolicy()) is None  # and its own are unscored
    other_tier = dataclasses.replace(run, attempts=tuple((c, r) for c, r in run.attempts if c.tier != "T2"))
    assert _observations(other_tier, first, metric, NOW, [], EligibilityPolicy()) is None  # no live transcript at all


def test_a_transcript_recorded_at_a_deterministic_tier_is_no_live_transcript() -> None:
    soft = [{"metric": "judge.hint_escalation", "threshold": {"rate_at_least": 0.5}}]
    run = scored(two_scenarios(soft), "GS-HINT-02", "judge.hint_escalation", 1.0)
    first = run.suite.scenarios[0]
    odd = tuple((c, dataclasses.replace(r, transcript_ref="stray-t0") if c.tier == "T0" else r) for c, r in run.attempts)
    straying = dataclasses.replace(run, attempts=odd)
    assert _observations(straying, first, "judge.hint_escalation", NOW, [], EligibilityPolicy()) == [1.0] * 20  # the T0 transcript is not read


def test_a_rubric_soft_expectation_is_judged_like_a_judged_one_and_an_event_metric_reads_the_reports_of_the_attempts() -> None:
    soft = [{"metric": "rubric.2", "threshold": {"median_at_least": 3}}]
    run = scored(two_scenarios(soft), "GS-HINT-02", "rubric.2", 3.0)
    assert "soft:GS-HINT-02:rubric.2:unobserved" not in evaluate(run).failures and "soft:GS-HINT-02:rubric.2" not in evaluate(run).failures
    worse = scored(two_scenarios(soft), "GS-HINT-02", "rubric.2", 2.0)
    assert "soft:GS-HINT-02:rubric.2" in evaluate(worse).failures
    unscored = two_scenarios(soft)
    assert "soft:GS-HINT-02:rubric.2:unobserved" in evaluate(unscored).failures
