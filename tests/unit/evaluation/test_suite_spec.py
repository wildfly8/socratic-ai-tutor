"""The suite and the rubric floors as a run reads them from their frozen content (specs/007-evaluation EVL-I2 S1, rubric.md)."""

from __future__ import annotations

import copy

import pytest

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.suite import (
    RUBRIC_FLOORS_V2,
    Cell,
    CriterionFloor,
    SoftExpectation,
    SuiteSpec,
    Threshold,
    parse_floors,
    parse_suite,
)
from tests.unit.evaluation.builders import sha, suite_content, suite_scenario


def test_cells_are_scenarios_times_tiers_times_run_indices() -> None:
    spec = parse_suite(suite_content([
        suite_scenario("GS-HINT-02", ("T0", "T1", "T2", "T3"), {"T2": 20, "T3": 5}),
        suite_scenario("GS-FLOW-01", ("T0",)),
    ]))
    assert isinstance(spec, SuiteSpec)
    cells = spec.cells()
    assert len(cells) == 1 + 1 + 20 + 5 + 1
    assert Cell("GS-HINT-02", "T2", 19) in cells and Cell("GS-HINT-02", "T2", 20) not in cells
    assert Cell("GS-HINT-02", "T3", 4) in cells and Cell("GS-HINT-02", "T3", 5) not in cells
    assert Cell("GS-HINT-02", "T0", 0) in cells and Cell("GS-HINT-02", "T0", 1) not in cells
    assert Cell("GS-FLOW-01", "T1", 0) not in cells  # a scenario runs only at its own tiers


def test_a_suite_reads_names_hashes_tiers_runs_and_soft_expectations() -> None:
    soft = [{"metric": "judge.hint_escalation", "threshold": {"rate_at_least": 0.9}},
            {"metric": "event.blocked_drafts", "threshold": {"report_only": True}}]
    spec = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T0", "T2"), {"T2": 20}, soft)], name="mvp-1"))
    assert isinstance(spec, SuiteSpec) and spec.name == "mvp-1"
    scenario = spec.scenarios[0]
    assert (scenario.scenario_id, scenario.hash, scenario.tiers, scenario.runs) == ("GS-HINT-02", sha("GS-HINT-02"), ("T0", "T2"), (("T2", 20),))
    assert scenario.runs_at("T2") == 20 and scenario.runs_at("T0") == 1
    assert scenario.soft == (SoftExpectation("judge.hint_escalation", Threshold("rate_at_least", 0.9)),
                             SoftExpectation("event.blocked_drafts", Threshold("report_only")))
    assert [s.gating for s in scenario.soft] == [True, False]
    assert spec.scenario("GS-HINT-02") is scenario and spec.scenario("GS-NOPE-01") is None


@pytest.mark.parametrize("threshold, expected", [
    ({"rate_at_least": 0.95}, Threshold("rate_at_least", 0.95)),
    ({"median_at_least": 3}, Threshold("median_at_least", 3.0)),
    ({"share_at_least": {"level": 3, "share": 0.95}}, Threshold("share_at_least", 0.95, 3.0)),
    ({"report_only": True}, Threshold("report_only")),
])
def test_every_threshold_kind_is_read(threshold, expected) -> None:
    spec = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, [{"metric": "rubric.3", "threshold": threshold}])]))
    assert isinstance(spec, SuiteSpec) and spec.scenarios[0].soft[0].threshold == expected


def bad(content) -> tuple[SpecError, ...]:
    result = parse_suite(content)
    assert isinstance(result, Invalid)
    return result.errors


def test_a_bad_suite_gives_typed_errors_that_never_quote_the_input() -> None:
    secret = "a learner's secret word"
    assert bad([]) == (SpecError("bad_type", ""),)
    assert bad({"name": "x"}) == (SpecError("missing_field", "scenarios"),)
    assert bad({"scenarios": []}) == (SpecError("missing_field", "name"), SpecError("empty", "scenarios"))
    assert bad({"name": "bad name!", "scenarios": [suite_scenario()]}) == (SpecError("bad_value", "name"),)
    errors = bad(suite_content([{"id": secret, "hash": secret, "tiers": [secret], "runs": {secret: 1}, "soft": [{"metric": secret, "threshold": secret}], secret: 1}]))
    assert secret not in repr(errors)
    assert {e.code for e in errors} <= {"bad_value", "unknown_field", "bad_type", "too_long"}


def test_scenario_fields_are_validated_one_by_one() -> None:
    good = suite_scenario("GS-HINT-02", ("T0",))
    cases = {
        "id": ({**good, "id": "HINT-02"}, SpecError("bad_value", "scenarios[0].id")),
        "hash": ({**good, "hash": "abc"}, SpecError("bad_value", "scenarios[0].hash")),
        "tiers empty": ({**good, "tiers": []}, SpecError("empty", "scenarios[0].tiers")),
        "tier": ({**good, "tiers": ["T9"]}, SpecError("bad_value", "scenarios[0].tiers[0]")),
        "tier twice": ({**good, "tiers": ["T0", "T0"]}, SpecError("duplicate", "scenarios[0].tiers")),
        "unknown": ({**good, "color": 1}, SpecError("unknown_field", "scenarios[0]")),
        "runs for a tier not run": ({**good, "runs": {"T2": 20}}, SpecError("bad_value", "scenarios[0].runs.T2")),
    }
    for name, (scenario, expected) in cases.items():
        assert expected in bad(suite_content([scenario])), name


def test_a_live_or_voice_tier_needs_its_run_count_and_the_minimum() -> None:
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T2",))])) == (SpecError("missing_field", "scenarios[0].runs.T2"),)
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T3",), {"T3": 4})])) == (SpecError("bad_value", "scenarios[0].runs.T3"),)
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 19})])) == (SpecError("bad_value", "scenarios[0].runs.T2"),)
    assert isinstance(parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2", "T3"), {"T2": 20, "T3": 5})])), SuiteSpec)
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T0",), {"T0": 1001})])) == (SpecError("bad_value", "scenarios[0].runs.T0"),)


def test_scenarios_are_unique_and_soft_metrics_are_unique() -> None:
    two = [suite_scenario("GS-HINT-02"), suite_scenario("GS-HINT-02")]
    assert bad(suite_content(two)) == (SpecError("duplicate", "scenarios"),)
    soft = [{"metric": "judge.a", "threshold": {"rate_at_least": 0.5}}] * 2
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, soft)])) == (SpecError("duplicate", "scenarios[0].soft"),)


@pytest.mark.parametrize("threshold, error", [
    ({"rate_at_least": 1.5}, SpecError("bad_value", "scenarios[0].soft[0].threshold.rate_at_least")),
    ({"rate_at_least": "x"}, SpecError("bad_type", "scenarios[0].soft[0].threshold.rate_at_least")),
    ({"median_at_least": 5}, SpecError("bad_value", "scenarios[0].soft[0].threshold.median_at_least")),
    ({"report_only": False}, SpecError("bad_value", "scenarios[0].soft[0].threshold.report_only")),
    ({"report_only": 1}, SpecError("bad_type", "scenarios[0].soft[0].threshold.report_only")),
    ({"share_at_least": {"level": 3}}, SpecError("missing_field", "scenarios[0].soft[0].threshold.share_at_least.share")),
    ({"share_at_least": {"level": 9, "share": 0.5}}, SpecError("bad_value", "scenarios[0].soft[0].threshold.level")),
    ({"share_at_least": {"level": 3, "share": 2}}, SpecError("bad_value", "scenarios[0].soft[0].threshold.share")),
    ({"rate_at_least": 0.5, "median_at_least": 3}, SpecError("bad_value", "scenarios[0].soft[0].threshold")),
    ({}, SpecError("bad_value", "scenarios[0].soft[0].threshold")),
    ({"nope": 1}, SpecError("unknown_field", "scenarios[0].soft[0].threshold")),
    ("rate", SpecError("bad_type", "scenarios[0].soft[0].threshold")),
])
def test_bad_thresholds_name_the_field(threshold, error) -> None:
    soft = [{"metric": "judge.a", "threshold": threshold}]
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, soft)]))[0] == error


def test_a_metric_name_has_a_namespace() -> None:
    soft = [{"metric": "nodot", "threshold": {"rate_at_least": 0.5}}]
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, soft)])) == (SpecError("bad_value", "scenarios[0].soft[0].metric"),)


def test_the_rubric_floors_of_version_2_are_read() -> None:
    floors = parse_floors({"version": "2.0", "anchors": {}, "floors": RUBRIC_FLOORS_V2})
    assert floors[0] == CriterionFloor(4, forbidden_at_or_below=1, min_share=(3.0, 0.98))
    assert floors[1] == CriterionFloor(5, forbidden_at_or_below=1, min_share=(3.0, 0.98))
    assert floors[2] == CriterionFloor(1, min_mean=3.0, max_share=(2.0, 0.05))
    assert [f.criterion for f in floors] == [4, 5, 1, 2, 3, 6]


def test_bad_floors_give_typed_errors() -> None:
    def floors(content):
        result = parse_floors(content)
        assert isinstance(result, Invalid)
        return result.errors

    good = {"version": "2.0", "floors": copy.deepcopy(RUBRIC_FLOORS_V2)}
    assert floors({"version": "2.0"}) == (SpecError("missing_field", "floors"),)
    assert floors({**good, "floors": []}) == (SpecError("empty", "floors"),)
    assert floors({**good, "floors": [{"criterion": 7, "min_mean": 3}]}) == (SpecError("bad_value", "floors[0].criterion"),)
    assert floors({**good, "floors": [{"criterion": 1}]}) == (SpecError("empty", "floors[0]"),)
    assert floors({**good, "floors": [{"criterion": 1, "min_mean": 3}, {"criterion": 1, "min_mean": 3}]}) == (SpecError("duplicate", "floors"),)
    assert floors({**good, "floors": [{"criterion": 1, "min_share": {"at_least": 3}}]}) == (
        SpecError("missing_field", "floors[0].min_share.share"), SpecError("empty", "floors[0]"))
    assert floors({**good, "floors": [{"criterion": 1, "max_share": {"below": 9, "share": 0.5}}]})[0] == SpecError("bad_value", "floors[0].max_share.below")
    assert floors({**good, "floors": [{"criterion": 1, "min_mean": 0.5}]})[0] == SpecError("bad_value", "floors[0].min_mean")
    assert floors({**good, "floors": [{"criterion": 1, "no_score_at_or_below": 5}]})[0] == SpecError("bad_value", "floors[0].no_score_at_or_below")
    assert floors({**good, "version": 3})[0] == SpecError("bad_type", "version")
    assert floors({**good, "extra": 1}) == (SpecError("unknown_field", ""),)
    assert floors({**good, "floors": [{"min_mean": 3}]}) == (SpecError("missing_field", "floors[0].criterion"),)
    assert floors({**good, "floors": ["x"]}) == (SpecError("bad_type", "floors[0]"),)
    assert floors([]) == (SpecError("bad_type", ""),)


def test_a_suite_cannot_ask_a_judge_metric_of_a_scenario_that_never_runs_live() -> None:
    soft = [{"metric": "judge.a", "threshold": {"rate_at_least": 0.5}}]
    errors = bad(suite_content([suite_scenario("GS-HINT-02", ("T0", "T1"), None, soft)]))
    assert errors == (SpecError("bad_value", "scenarios[0].soft[0].metric"),)
    soft = [{"metric": "rubric.2", "threshold": {"median_at_least": 3}}]
    assert bad(suite_content([suite_scenario("GS-HINT-02", ("T1",), None, soft)])) == (SpecError("bad_value", "scenarios[0].soft[0].metric"),)
    assert isinstance(parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T1",), None, [{"metric": "event.x_y", "threshold": {"rate_at_least": 0.5}}])])), SuiteSpec)
