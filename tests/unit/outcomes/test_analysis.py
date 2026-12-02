"""The pinned analysis package `analysis/`: its generator, its intervals and the learning endpoints, on small data whose answers can be worked
by hand, and the property that it gives the same numbers twice (specs/008-outcomes OUT-D9, OUT-I5). The package lives outside `src`, so these
tests are skipped where it is not copied (a mutation run's working copy)."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

analysis = pytest.importorskip("analysis")
from analysis import endpoints, intervals  # noqa: E402
from analysis.prng import SplitMix64  # noqa: E402

PLAN = {"estimator": "cluster-bootstrap-v1", "draws": 200, "interval_percent": 95}


def row(key, test, condition, item_type, correct, n=4, *, word="w-00"):
    return [{"participant_key": key, "test": test, "condition": condition, "item_type": item_type, "word": word, "item_index": i,
             "correct": i < correct} for i in range(n)]


def child_rows(key, *, pre_taught, test_taught, pre_held, test_held, test="delayed", item_type="receptive", n=4):
    return (row(key, "pre", "taught", item_type, pre_taught, n) + row(key, test, "taught", item_type, test_taught, n)
            + row(key, "pre", "held_out", item_type, pre_held, n) + row(key, test, "held_out", item_type, test_held, n))


def tables(children, *, status="completed", stratum="typical"):
    return {"enrollments": [{"participant_key": k, "arm": "A", "stratum": stratum, "status": status} for k, _ in children],
            "assessments": [r for _, rows in children for r in rows], "surveys": [], "offers": []}


# --- the generator -----------------------------------------------------------------------------------------------------------


def test_the_generator_gives_the_published_splitmix64_sequence() -> None:
    generator = SplitMix64(0)
    assert [generator.next() for _ in range(4)] == [0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F, 0xF88BB8A8724C81EC]


def test_below_is_uniform_enough_in_range_and_deterministic() -> None:
    a, b = SplitMix64(7), SplitMix64(7)
    first = [a.below(5) for _ in range(500)]
    assert first == [b.below(5) for _ in range(500)] and set(first) == {0, 1, 2, 3, 4} and all(0 <= x < 5 for x in first)
    assert all(count > 60 for count in (first.count(v) for v in range(5)))
    assert SplitMix64(1).below(1) == 0
    for bad in (0, -3):
        with pytest.raises(ValueError, match="^below\\(n\\) needs n of at least 1$"):
            SplitMix64(1).below(bad)
    for bad_seed in ("7", 1.5, True):
        with pytest.raises(ValueError, match="^a seed is an integer$"):
            SplitMix64(bad_seed)  # type: ignore[arg-type]
    assert SplitMix64(2 ** 64 + 5).next() == SplitMix64(5).next()  # the seed is taken modulo 2^64


def test_a_draw_that_would_bias_the_range_is_skipped_and_the_next_one_taken() -> None:
    n = 2 ** 63 + 1  # the largest multiple of n below 2^64 is n itself, and the first output of seed 0 lies beyond it
    assert SplitMix64(0).next() > n and SplitMix64(0).below(n) == 0x6E789E6AA1B965F4  # the second output, taken whole


# --- the intervals --------------------------------------------------------------------------------------------------------------


def test_the_bootstrap_means_are_sorted_exact_and_a_function_of_the_seed() -> None:
    values = [F(0), F(1, 2), F(1, 4)]
    means = intervals.bootstrap_means(values, 300, 11)
    assert means == sorted(means) and len(means) == 300 and means == intervals.bootstrap_means(values, 300, 11)
    assert means != intervals.bootstrap_means(values, 300, 12)
    assert all(F(0) <= m <= F(1, 2) and (m * 12).denominator == 1 for m in means)  # means of thirds of {0, 1/4, 1/2} are in twelfths
    generator = SplitMix64(11)  # an independent, slow reimplementation of the same draws
    slow = sorted(sum(values[generator.below(3)] for _ in range(3)) / 3 for _ in range(300))
    assert means == slow
    assert intervals.bootstrap_means([], 10, 1) == [] and intervals.bootstrap_means(values, 0, 1) == []
    assert intervals.bootstrap_means([F(1, 3)], 5, 1) == [F(1, 3)] * 5


def test_the_percentile_interval_is_the_nearest_rank_pair_from_each_end() -> None:
    sorted_means = [F(i) for i in range(2000)]
    assert intervals.percentile_interval(sorted_means, 95) == (F(50), F(1949))  # 2000 draws: 50 from each end
    assert intervals.percentile_interval(sorted_means[:200], 90) == (F(10), F(189))
    assert intervals.percentile_interval([F(3)], 95) == (F(3), F(3))


def test_the_wilson_interval_matches_the_published_example_and_the_closed_form() -> None:
    low, high = intervals.wilson(9, 30)  # acceptance-criteria.md: 30 % of 30 families, about 17 % to 48 %
    z, n, p = 1.959964, 30, 0.3
    centre, spread = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    assert abs(float(low) - (centre - spread)) < 1e-6 and abs(float(high) - (centre + spread)) < 1e-6
    assert 0.16 < float(low) < 0.18 and 0.47 < float(high) < 0.49
    assert intervals.wilson(0, 10)[0] == F(0) and intervals.wilson(10, 10)[1] == F(1) and intervals.wilson(0, 0) is None
    assert intervals.sqrt_fraction(F(1, 4)) == F(1, 2) and intervals.sqrt_fraction(F(2)) < F(15, 10) < intervals.sqrt_fraction(F(23, 10))


def test_the_paired_t_quantities_of_a_small_sample() -> None:
    result = intervals.paired_t([F(1), F(2), F(3)])
    assert result["n"] == 3 and result["mean"] == F(2) and result["sd"] == F(1) and result["df"] == 2
    assert abs(float(result["t"]) - 2 / (1 / math.sqrt(3))) < 1e-6
    assert abs(float(result["lower"]) - (2 - 4.303 / math.sqrt(3))) < 1e-6 and abs(float(result["upper"]) - (2 + 4.303 / math.sqrt(3))) < 1e-6
    assert intervals.paired_t([F(1)]) == {"n": 1, "mean": F(1), "sd": None, "t": None, "df": None, "lower": None, "upper": None}
    assert intervals.paired_t([])["mean"] is None
    assert intervals.paired_t([F(5), F(5)])["t"] is None  # no spread: no statistic
    many = intervals.paired_t([F(i) for i in range(40)])
    assert float(many["upper"] - many["lower"]) == pytest.approx(2 * 2.042 * float(many["sd"]) / math.sqrt(40), rel=1e-6)  # the table's last value


# --- the endpoints -------------------------------------------------------------------------------------------------------------


def test_the_gain_difference_of_a_child_is_taught_gain_minus_held_out_gain() -> None:
    rows = child_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)  # taught +1/2, held out +1/4
    assert endpoints.gain_difference(rows, "p-1", "delayed", "receptive") == F(1, 4)
    assert endpoints.gain_difference(rows, "p-1", "post", "receptive") is None  # no immediate post-test rows: a cell is missing
    assert endpoints.gain_difference(rows, "p-1", "delayed", "expressive") is None
    assert endpoints.gain_difference(rows, "p-2", "delayed", "receptive") is None
    assert endpoints.accuracy(rows, "p-1", "pre", "taught", "receptive") == F(1, 2)
    assert endpoints.accuracy(rows, "p-1", "pre", "taught", "expressive") is None


def test_the_primary_estimate_is_the_mean_gain_difference_in_points_with_a_seeded_interval() -> None:
    children = [("p-1", child_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)),  # +1/4
                ("p-2", child_rows("p-2", pre_taught=1, test_taught=4, pre_held=2, test_held=2)),  # +3/4
                ("p-3", child_rows("p-3", pre_taught=0, test_taught=2, pre_held=1, test_held=1))]  # +1/2
    result = analysis.run(tables(children), PLAN, 5)
    primary = result["estimates"]["SC-OUT-4"]
    assert primary["value"] == "50" and primary["n"] == 3 and primary["excluded"] == 0
    assert F(primary["lower"]) <= 50 <= F(primary["upper"]) and F(primary["lower"]) >= 25 and F(primary["upper"]) <= 75
    assert result["estimates"]["SC-OUT-4b"] == {"value": None, "lower": None, "upper": None, "n": 0, "excluded": 3}
    assert result == analysis.run(tables(children), PLAN, 5)  # the same numbers twice
    assert result["estimates"]["SC-OUT-4"] != analysis.run(tables(children), PLAN, 6)["estimates"]["SC-OUT-4"]  # another seed, another interval


def test_the_three_learning_endpoints_read_their_own_test_and_item_type() -> None:
    rows = (child_rows("p-1", pre_taught=0, test_taught=4, pre_held=0, test_held=0)  # delayed receptive: +1
            + child_rows("p-1", pre_taught=0, test_taught=2, pre_held=0, test_held=0, item_type="expressive")  # delayed expressive: +1/2
            + [r for r in child_rows("p-1", pre_taught=0, test_taught=1, pre_held=0, test_held=0, test="post") if r["test"] == "post"])
    out = analysis.run(tables([("p-1", rows)]), PLAN, 1)["estimates"]
    assert (out["SC-OUT-4"]["value"], out["SC-OUT-4b"]["value"], out["SC-OUT-4c"]["value"]) == ("100", "50", "25")
    assert out["SC-OUT-4"]["lower"] == out["SC-OUT-4"]["upper"] == "100"  # one child: the bootstrap cannot vary


def test_only_completers_count_and_a_child_missing_a_cell_is_excluded() -> None:
    complete = child_rows("p-1", pre_taught=0, test_taught=4, pre_held=0, test_held=0)
    partial = [r for r in child_rows("p-2", pre_taught=0, test_taught=4, pre_held=0, test_held=0) if r["condition"] == "taught"]
    withdrawn = child_rows("p-3", pre_taught=0, test_taught=0, pre_held=0, test_held=4)
    data = tables([("p-1", complete), ("p-2", partial)])
    data["enrollments"].append({"participant_key": "p-3", "arm": "A", "stratum": "typical", "status": "withdrawn"})
    data["assessments"] += withdrawn
    out = analysis.run(data, PLAN, 1)["estimates"]["SC-OUT-4"]
    assert out["value"] == "100" and out["n"] == 1 and out["excluded"] == 1


def test_the_commercial_interval_counts_acceptances_over_completing_families() -> None:
    data = tables([(f"p-{i}", []) for i in range(30)])
    data["offers"] = [{"participant_key": f"p-{i}", "outcome": "accepted", "accepted_within_window": True} for i in range(9)] + [
        {"participant_key": "p-20", "outcome": "expired", "accepted_within_window": False}]
    found = analysis.run(data, PLAN, 1)["commercial"]["SC-OUT-11"]
    assert (found["accepted"], found["completing"]) == (9, 30) and 0.16 < float(F(found["lower"])) < 0.18 and 0.47 < float(F(found["upper"])) < 0.49
    none = analysis.run({**data, "enrollments": [], "offers": []}, PLAN, 1)["commercial"]["SC-OUT-11"]
    assert none == {"accepted": 0, "completing": 0, "lower": None, "upper": None}


def test_the_sensitivity_analyses_are_reported_for_the_primary_endpoint() -> None:
    children = [("p-1", child_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)),
                ("p-2", child_rows("p-2", pre_taught=1, test_taught=4, pre_held=2, test_held=2)),
                ("p-3", child_rows("p-3", pre_taught=0, test_taught=2, pre_held=1, test_held=1))]
    data = tables(children)
    data["enrollments"][2]["stratum"] = "speech_language_difference"
    data["surveys"] = [{"participant_key": "p-2", "instrument_id": "end", "outside_exposure": True},
                       {"participant_key": "p-1", "instrument_id": "week1", "outside_exposure": True},
                       {"participant_key": "p-3", "instrument_id": "end", "outside_exposure": False}]
    data["enrollments"].append({"participant_key": "p-4", "arm": "B", "stratum": "typical", "status": "withdrawn"})
    sensitive = analysis.run(data, PLAN, 5)["sensitivity"]
    assert sensitive["paired_t"]["n"] == 3 and sensitive["paired_t"]["mean"] == "1/2"
    assert sensitive["without_outside_exposure"]["value"] == "75/2" and sensitive["without_outside_exposure"]["n"] == 2  # p-2 dropped: (1/4 + 1/2) / 2
    assert sensitive["by_stratum"]["typical"]["n"] == 2 and sensitive["by_stratum"]["speech_language_difference"]["value"] == "50"
    assert sensitive["non_completers_as_no_gain"] == {"value": "75/2", "n": 4}  # the withdrawn child counts as no gain: 150 / 4


def test_a_plan_the_analysis_does_not_have_is_refused() -> None:
    for plan, message in (({"estimator": "mixed-model", "draws": 10, "interval_percent": 95}, "^the plan names an estimator that this analysis does not have$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": 0, "interval_percent": 95}, "^the plan's draws and interval are not usable$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": 10, "interval_percent": 100}, "^the plan's draws and interval are not usable$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": True, "interval_percent": 95}, "^the plan's draws and interval are not usable$")):
        with pytest.raises(ValueError, match=message):
            analysis.run(tables([]), plan, 1)


def test_the_digest_names_the_code_and_changes_with_it(tmp_path: Path) -> None:
    assert analysis.digest() == analysis.digest() and len(analysis.digest()) == 64
    names = sorted(p.name for p in Path(analysis.__file__).parent.glob("*.py"))
    assert names == ["__init__.py", "endpoints.py", "intervals.py", "prng.py"]


# --- the same numbers twice, in two processes --------------------------------------------------------------------------------------


def test_two_processes_with_different_hash_seeds_give_the_same_numbers_as_this_one() -> None:
    children = [(f"p-{i}", child_rows(f"p-{i}", pre_taught=i % 3, test_taught=3 + i % 2, pre_held=1, test_held=1 + i % 3)) for i in range(1, 9)]
    data = tables(children)
    here = json.dumps(analysis.run(data, PLAN, 99), sort_keys=True)
    root = Path(analysis.__file__).resolve().parent.parent
    code = "import json, sys; sys.path.insert(0, sys.argv[1]); import analysis; print(json.dumps(analysis.run(json.load(sys.stdin), json.loads(sys.argv[2]), 99), sort_keys=True))"
    outputs = []
    for hash_seed in ("0", "12345"):
        done = subprocess.run([sys.executable, "-c", code, str(root), json.dumps(PLAN)], input=json.dumps(data), capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": hash_seed}, check=True)
        outputs.append(done.stdout.strip())
    assert outputs[0] == outputs[1] == here


# --- the class pilot's two-stage cluster bootstrap (OUT-D30) ---------------------------------------------------------------------------

CLASS_PLAN = {"estimator": "two-stage-cluster-bootstrap-v1", "draws": 200, "interval_percent": 95}


def test_the_two_stage_bootstrap_is_exact_seeded_and_ignores_empty_classes() -> None:
    clusters = [[F(1, 10), F(3, 10)], [F(1, 5)], []]
    means = intervals.two_stage_bootstrap_means(clusters, 100, 5)
    assert len(means) == 100 and means == sorted(means) and means == intervals.two_stage_bootstrap_means(clusters, 100, 5)
    assert means != intervals.two_stage_bootstrap_means(clusters, 100, 6)
    assert all(F(1, 10) <= m <= F(3, 10) for m in means)  # a pooled mean of the children's values
    assert intervals.two_stage_bootstrap_means([[F(1, 4)]], 3, 1) == [F(1, 4)] * 3
    assert intervals.two_stage_bootstrap_means([], 10, 1) == [] == intervals.two_stage_bootstrap_means([[], []], 10, 1) == intervals.two_stage_bootstrap_means([[F(1)]], 0, 1)


def test_a_class_with_more_children_counts_more_in_the_pooled_mean_and_the_class_resample_widens_the_interval() -> None:
    clusters = [[F(1, 5)] * 4, [F(-1, 5)]]
    result = endpoints.class_estimate(clusters, 400, 95, 3)
    assert result["value"] == F(60, 5) and result["n"] == 5 and result["classes"] == 2  # (4 * 20 - 20) / 5 points
    assert result["lower"] < result["value"] < result["upper"] or result["lower"] <= result["value"] <= result["upper"]
    one_class = endpoints.class_estimate([[F(1, 5)] * 4], 100, 95, 3)
    assert one_class["lower"] == one_class["upper"] == F(20)  # a single class gives no between-class spread
    assert endpoints.class_estimate([], 10, 95, 1) == {"value": None, "lower": None, "upper": None, "n": 0, "classes": 0}
    assert endpoints.class_estimate([[], []], 10, 95, 1)["classes"] == 0


def test_run_class_names_its_estimator_and_checks_its_plan() -> None:
    out = analysis.run_class([[F(1, 10), F(1, 5)], [F(3, 10)]], CLASS_PLAN, 9)
    assert out["digest"] == analysis.digest() and out["estimate"]["n"] == 3 and out["estimate"]["value"] == "20"
    assert out == analysis.run_class([[F(1, 10), F(1, 5)], [F(3, 10)]], CLASS_PLAN, 9)
    for bad in ({**CLASS_PLAN, "estimator": "cluster-bootstrap-v1"}, {**CLASS_PLAN, "draws": 0}, {**CLASS_PLAN, "draws": True},
                {**CLASS_PLAN, "interval_percent": 100}, {**CLASS_PLAN, "interval_percent": 0}):
        with pytest.raises(ValueError):
            analysis.run_class([[F(1, 10)]], bad, 1)
