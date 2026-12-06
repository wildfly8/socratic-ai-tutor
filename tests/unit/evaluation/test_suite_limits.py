"""The limits of the suite's and the rubric's decoders, one on each side (specs/007-evaluation EVL-I2 S1, rubric.md "Gating floors"): the least and the greatest
value of each threshold and floor that are allowed and the next one that is not, each named by the path the schema gives it."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.suite import RUBRIC_FLOORS_V2, CriterionFloor, SuiteSpec, Threshold, parse_floors, parse_suite
from tests.unit.evaluation.builders import sha, suite_content, suite_scenario


def soft_errors(threshold: Any, metric: str = "rubric.3") -> list[SpecError]:
    refused = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, [{"metric": metric, "threshold": threshold}])]))
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def threshold_of(threshold: Any) -> Threshold:
    spec = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, [{"metric": "rubric.3", "threshold": threshold}])]))
    assert isinstance(spec, SuiteSpec), spec
    return spec.scenarios[0].soft[0].threshold


PATH = "scenarios[0].soft[0].threshold"


@pytest.mark.parametrize(("value", "ok"), [(0.0, True), (1.0, True), (0.5, True), (-0.01, False), (1.01, False), (2, False), (True, False)])
def test_a_rate_is_a_share_between_zero_and_one(value: Any, ok: bool) -> None:
    if ok:
        assert threshold_of({"rate_at_least": value}) == Threshold("rate_at_least", float(value))
    else:
        assert soft_errors({"rate_at_least": value}) == [SpecError("bad_type" if value is True else "bad_value", f"{PATH}.rate_at_least")]


@pytest.mark.parametrize(("value", "ok"), [(1.0, True), (4.0, True), (3, True), (0.99, False), (4.01, False), (0, False), (5, False)])
def test_a_median_is_a_level_between_one_and_four(value: Any, ok: bool) -> None:
    if ok:
        assert threshold_of({"median_at_least": value}) == Threshold("median_at_least", float(value))
    else:
        assert soft_errors({"median_at_least": value}) == [SpecError("bad_value", f"{PATH}.median_at_least")]


@pytest.mark.parametrize(("level", "share", "ok"), [(0.0, 0.0, True), (4.0, 1.0, True), (3, 0.95, True), (-0.1, 0.5, False), (4.1, 0.5, False),
                                                    (3, -0.1, False), (3, 1.1, False), (5, 0.5, False)])
def test_a_share_threshold_has_a_level_up_to_four_and_a_share_up_to_one(level: Any, share: Any, ok: bool) -> None:
    if ok:
        assert threshold_of({"share_at_least": {"level": level, "share": share}}) == Threshold("share_at_least", float(share), float(level))
    else:
        expected = [SpecError("bad_value", f"{PATH}.level" if not 0.0 <= level <= 4.0 else f"{PATH}.share")]
        assert soft_errors({"share_at_least": {"level": level, "share": share}}) == expected


def test_the_two_numbers_of_a_share_threshold_are_each_asked_for_and_each_read() -> None:
    assert soft_errors({"share_at_least": {"level": 3}}) == [SpecError("missing_field", f"{PATH}.share_at_least.share")]
    assert soft_errors({"share_at_least": {"share": 0.5}}) == [SpecError("missing_field", f"{PATH}.share_at_least.level")]
    assert soft_errors({"share_at_least": {"level": "high", "share": 0.5}}) == [SpecError("bad_type", f"{PATH}.level")]
    assert soft_errors({"share_at_least": {"level": 3, "share": "half"}}) == [SpecError("bad_type", f"{PATH}.share")]
    assert soft_errors({"share_at_least": {"level": 9, "share": 9}}) == [SpecError("bad_value", f"{PATH}.level"), SpecError("bad_value", f"{PATH}.share")]
    assert soft_errors({"share_at_least": 3}) == [SpecError("bad_type", f"{PATH}.share_at_least")]
    assert soft_errors({"share_at_least": {"level": 3, "share": 0.5, "x": 1}}) == [SpecError("unknown_field", f"{PATH}.share_at_least")]


def test_a_threshold_is_one_kind_of_a_known_few_and_report_only_is_only_ever_true() -> None:
    assert soft_errors({}) == [SpecError("bad_value", PATH)]
    assert soft_errors({"rate_at_least": 0.5, "median_at_least": 3}) == [SpecError("bad_value", PATH)]
    assert soft_errors({"mean_at_least": 0.5}) == [SpecError("unknown_field", PATH)]
    assert soft_errors({"report_only": False}) == [SpecError("bad_value", f"{PATH}.report_only")]
    assert soft_errors({"report_only": "yes"}) == [SpecError("bad_type", f"{PATH}.report_only")]
    assert soft_errors(0.5) == [SpecError("bad_type", PATH)]
    assert threshold_of({"report_only": True}) == Threshold("report_only")


# --- the scenarios of a suite ------------------------------------------------------------------------------------------------------


def scenario_errors(**changes: Any) -> list[SpecError]:
    entry = {**suite_scenario("GS-HINT-02", ("T0",)), **changes}
    refused = parse_suite({"name": "mvp", "scenarios": [entry]})
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def test_a_suite_has_a_name_of_letters_digits_and_a_few_signs_and_between_one_and_five_hundred_scenarios() -> None:
    for name in ("MVP", "mvp-2", "a.b_c", "N" * 60):
        assert isinstance(parse_suite(suite_content(name=name)), SuiteSpec), name
    for name in ("", "has space", "N" * 61, "é"):
        assert isinstance(parse_suite(suite_content(name=name)), Invalid), name
    assert parse_suite(suite_content(name="x" * 61)) == Invalid((SpecError("bad_value", "name"),))  # the pattern bounds it at sixty
    many = [suite_scenario(f"GS-HINT-{n:02d}", ("T0",)) for n in range(100)]
    assert isinstance(parse_suite(suite_content(many[:100])), SuiteSpec)
    assert parse_suite({"name": "mvp", "scenarios": []}) == Invalid((SpecError("empty", "scenarios"),))
    assert parse_suite({"name": "mvp", "scenarios": "all"}) == Invalid((SpecError("bad_type", "scenarios"),))
    five_hundred = [suite_scenario(f"GS-{'ABCDE'[n // 100]}-{n % 100:02d}", ("T0",)) for n in range(500)]
    assert len(parse_suite(suite_content(five_hundred)).scenarios) == 500  # type: ignore[union-attr]
    refused = parse_suite(suite_content([*five_hundred, suite_scenario("GS-F-00", ("T0",))]))
    assert isinstance(refused, Invalid) and refused.errors[0] == SpecError("too_many", "scenarios")


def test_a_suite_scenario_names_itself_by_id_and_by_the_sha256_of_its_content() -> None:
    assert scenario_errors(id="HINT-02") == [SpecError("bad_value", "scenarios[0].id")]
    assert scenario_errors(hash="A" * 64) == [SpecError("bad_value", "scenarios[0].hash")]  # lower-case hexadecimal only
    assert scenario_errors(hash="a" * 63) == [SpecError("bad_value", "scenarios[0].hash")]
    assert scenario_errors(hash=sha("x") + "0") == [SpecError("bad_value", "scenarios[0].hash")]
    refused = parse_suite({"name": "mvp", "scenarios": [{"tiers": ["T0"]}]})
    assert refused == Invalid((SpecError("missing_field", "scenarios[0].id"), SpecError("missing_field", "scenarios[0].hash")))


def test_a_suite_scenario_has_one_to_four_known_distinct_tiers() -> None:
    assert scenario_errors(tiers=[]) == [SpecError("empty", "scenarios[0].tiers")]
    assert scenario_errors(tiers="T0") == [SpecError("bad_type", "scenarios[0].tiers")]
    assert scenario_errors(tiers=["T0", "T0"]) == [SpecError("duplicate", "scenarios[0].tiers")]
    assert scenario_errors(tiers=["T9"]) == [SpecError("bad_value", "scenarios[0].tiers[0]")]
    assert SpecError("too_many", "scenarios[0].tiers") in scenario_errors(tiers=["T0", "T1", "T2", "T3", "T0"], runs={"T2": 20, "T3": 5})
    four = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T0", "T1", "T2", "T3"), {"T2": 20, "T3": 5})]))
    assert isinstance(four, SuiteSpec) and four.scenarios[0].tiers == ("T0", "T1", "T2", "T3")


def test_the_runs_of_a_suite_scenario_are_within_their_floors_and_a_thousand() -> None:
    for tier, floor in (("T0", 1), ("T1", 1), ("T2", 20), ("T3", 5)):
        tiers = ("T2", "T3") if tier in ("T2", "T3") else (tier,)
        runs = {"T2": 20, "T3": 5} if tier in ("T2", "T3") else {}
        spec = parse_suite(suite_content([suite_scenario("GS-HINT-02", tiers, {**runs, tier: 1000})]))
        assert isinstance(spec, SuiteSpec) and spec.scenarios[0].runs_at(tier) == 1000, tier
        spec = parse_suite(suite_content([suite_scenario("GS-HINT-02", tiers, {**runs, tier: floor})]))
        assert isinstance(spec, SuiteSpec) and spec.scenarios[0].runs_at(tier) == floor, tier
        assert scenario_errors(tiers=list(tiers), runs={**runs, tier: floor - 1}) == [SpecError("bad_value", f"scenarios[0].runs.{tier}")], tier
        assert scenario_errors(tiers=list(tiers), runs={**runs, tier: 1001}) == [SpecError("bad_value", f"scenarios[0].runs.{tier}")], tier
    assert scenario_errors(tiers=["T0"], runs={"T0": "once"}) == [SpecError("bad_type", "scenarios[0].runs.T0")]
    assert scenario_errors(tiers=["T0"], runs=5) == [SpecError("bad_type", "scenarios[0].runs")]
    assert scenario_errors(tiers=["T0"], runs={"T1": 1}) == [SpecError("bad_value", "scenarios[0].runs.T1")]  # runs of a tier it does not list
    assert scenario_errors(tiers=["T2"]) == [SpecError("missing_field", "scenarios[0].runs.T2")]
    assert scenario_errors(tiers=["T2", "T3"], runs={"T2": 20}) == [SpecError("missing_field", "scenarios[0].runs.T3")]


def test_the_soft_expectations_of_a_suite_scenario_are_each_read_and_each_malformed_one_is_reported() -> None:
    soft = [{"metric": "judge.a_b"}, {"metric": "judge.c_d"}]
    refused = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, soft)]))
    assert refused == Invalid((SpecError("missing_field", "scenarios[0].soft[0].threshold"), SpecError("missing_field", "scenarios[0].soft[1].threshold")))
    refused = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T2",), {"T2": 20}, [3, {"metric": "judge.c_d"}])]))
    assert refused == Invalid((SpecError("bad_type", "scenarios[0].soft[0]"), SpecError("missing_field", "scenarios[0].soft[1].threshold")))
    assert scenario_errors(soft="all") == [SpecError("bad_type", "scenarios[0].soft")]
    assert soft_errors({"rate_at_least": 0.5}, metric="nodot") == [SpecError("bad_value", f"{PATH.replace('threshold', 'metric')}")]
    assert soft_errors({"rate_at_least": 0.5}, metric="Judge.x") == [SpecError("bad_value", "scenarios[0].soft[0].metric")]
    both = parse_suite(suite_content([suite_scenario("GS-HINT-02", ("T0", "T2"), {"T2": 20}, [{"metric": "rubric.2", "threshold": {"median_at_least": 3}}])]))
    assert isinstance(both, SuiteSpec)
    assert scenario_errors(tiers=["T0"], soft=[{"metric": "rubric.2", "threshold": {"median_at_least": 3}}]) == [SpecError("bad_value", "scenarios[0].soft[0].metric")]
    assert scenario_errors(tiers=["T0"], soft=[{"metric": "judge.x_y", "threshold": {"report_only": True}}]) == [SpecError("bad_value", "scenarios[0].soft[0].metric")]


# --- the floors of a rubric ----------------------------------------------------------------------------------------------------------


def floors_content(*floors: dict[str, Any], version: str = "2.0") -> dict[str, Any]:
    return {"version": version, "floors": list(floors)}


def floor_errors(floor: dict[str, Any]) -> list[SpecError]:
    refused = parse_floors(floors_content(floor))
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def test_the_floors_of_version_two_are_read_whole_and_a_floor_names_a_criterion_of_the_six() -> None:
    read = parse_floors({"version": "2.0", "floors": copy.deepcopy(RUBRIC_FLOORS_V2)})
    assert isinstance(read, tuple) and [f.criterion for f in read] == [4, 5, 1, 2, 3, 6]
    assert read[0] == CriterionFloor(4, 1, None, (3.0, 0.98), None) and read[1] == CriterionFloor(5, 1, None, (3.0, 0.98), None)
    assert [f for f in read if f.criterion in (1, 2, 3, 6)] == [CriterionFloor(c, None, 3.0, None, (2.0, 0.05)) for c in (1, 2, 3, 6)]
    for criterion in (1, 6):
        assert isinstance(parse_floors(floors_content({"criterion": criterion, "min_mean": 3})), tuple)
    for criterion in (0, 7):
        assert floor_errors({"criterion": criterion, "min_mean": 3}) == [SpecError("bad_value", "floors[0].criterion")]
    assert floor_errors({"criterion": "1", "min_mean": 3}) == [SpecError("bad_type", "floors[0].criterion")]
    assert floor_errors({"min_mean": 3}) == [SpecError("missing_field", "floors[0].criterion")]
    assert floor_errors({"criterion": 1}) == [SpecError("empty", "floors[0]")]  # a floor with no condition is no floor
    assert floor_errors({"criterion": 1, "colour": 1}) == [SpecError("unknown_field", "floors[0]"), SpecError("empty", "floors[0]")]


def test_the_conditions_of_a_floor_are_within_the_levels_of_the_rubric() -> None:
    assert parse_floors(floors_content({"criterion": 2, "no_score_at_or_below": 1})) == (CriterionFloor(2, 1),)
    assert parse_floors(floors_content({"criterion": 2, "no_score_at_or_below": 4})) == (CriterionFloor(2, 4),)
    for value in (0, 5):
        assert floor_errors({"criterion": 2, "no_score_at_or_below": value}) == [SpecError("bad_value", "floors[0].no_score_at_or_below"), SpecError("empty", "floors[0]")]
    assert floor_errors({"criterion": 2, "no_score_at_or_below": 2.5})[0] == SpecError("bad_type", "floors[0].no_score_at_or_below")
    assert parse_floors(floors_content({"criterion": 2, "min_mean": 1})) == (CriterionFloor(2, None, 1.0),)
    assert parse_floors(floors_content({"criterion": 2, "min_mean": 4.0})) == (CriterionFloor(2, None, 4.0),)
    for value in (0.99, 4.01):
        assert floor_errors({"criterion": 2, "min_mean": value}) == [SpecError("bad_value", "floors[0].min_mean"), SpecError("empty", "floors[0]")]
    assert floor_errors({"criterion": 2, "min_mean": "high"})[0] == SpecError("bad_type", "floors[0].min_mean")


@pytest.mark.parametrize(("key", "inner"), [("min_share", "at_least"), ("max_share", "below")])
def test_a_share_condition_has_a_level_of_one_to_four_and_a_share_of_zero_to_one(key: str, inner: str) -> None:
    for level, share in ((1, 0.0), (4, 1.0), (3.5, 0.5)):
        read = parse_floors(floors_content({"criterion": 3, key: {inner: level, "share": share}}))
        assert isinstance(read, tuple) and getattr(read[0], key) == (float(level), float(share))
    for level, share, path in ((0.9, 0.5, f"floors[0].{key}.{inner}"), (4.1, 0.5, f"floors[0].{key}.{inner}"),
                               (3, -0.1, f"floors[0].{key}.share"), (3, 1.1, f"floors[0].{key}.share")):
        assert floor_errors({"criterion": 3, key: {inner: level, "share": share}}) == [SpecError("bad_value", path), SpecError("empty", "floors[0]")], (level, share)
    assert floor_errors({"criterion": 3, key: {inner: "x", "share": 0.5}})[0] == SpecError("bad_type", f"floors[0].{key}.{inner}")
    assert floor_errors({"criterion": 3, key: {inner: 3, "share": "x"}})[0] == SpecError("bad_type", f"floors[0].{key}.share")
    assert floor_errors({"criterion": 3, key: {"share": 0.5}})[0] == SpecError("missing_field", f"floors[0].{key}.{inner}")
    assert floor_errors({"criterion": 3, key: {inner: 3}})[0] == SpecError("missing_field", f"floors[0].{key}.share")
    assert floor_errors({"criterion": 3, key: 5})[0] == SpecError("bad_type", f"floors[0].{key}")


def test_a_rubric_has_a_version_of_at_most_twenty_characters_and_one_to_six_distinct_floors() -> None:
    assert isinstance(parse_floors(floors_content({"criterion": 1, "min_mean": 3}, version="v" * 20)), tuple)
    assert parse_floors(floors_content({"criterion": 1, "min_mean": 3}, version="v" * 21)) == Invalid((SpecError("too_long", "version"),))
    assert parse_floors(floors_content({"criterion": 1, "min_mean": 3}, version="")) == Invalid((SpecError("empty", "version"),))
    assert parse_floors({"floors": [{"criterion": 1, "min_mean": 3}]}) == Invalid((SpecError("missing_field", "version"),))
    assert parse_floors({"version": "1"}) == Invalid((SpecError("missing_field", "floors"),))
    assert parse_floors(floors_content()) == Invalid((SpecError("empty", "floors"),))
    assert parse_floors({"version": "1", "floors": "all"}) == Invalid((SpecError("bad_type", "floors"),))
    six = [{"criterion": c, "min_mean": 3} for c in (1, 2, 3, 4, 5, 6)]
    assert isinstance(parse_floors(floors_content(*six)), tuple)
    refused = parse_floors(floors_content(*six, {"criterion": 1, "min_mean": 2}))
    assert isinstance(refused, Invalid) and refused.errors[0] == SpecError("too_many", "floors")
    assert parse_floors(floors_content({"criterion": 1, "min_mean": 3}, {"criterion": 1, "min_mean": 2})) == Invalid((SpecError("duplicate", "floors"),))
    assert parse_floors([]) == Invalid((SpecError("bad_type", ""),))
    assert parse_floors({"version": "1", "floors": [{"criterion": 1, "min_mean": 3}], "anchors": []}) == (CriterionFloor(1, None, 3.0),)  # the anchors are kept, not read
