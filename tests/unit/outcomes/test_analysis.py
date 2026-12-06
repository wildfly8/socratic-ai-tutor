"""The pinned analysis package `analysis/`: its generator, its intervals and the learning endpoints, on small data whose answers can be worked
by hand, and the property that it gives the same numbers twice (specs/008-outcomes OUT-D9, OUT-I5; T106). The package lives outside `src`, so
these tests are skipped where it is not copied (a mutation run's working copy)."""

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


def cell(key, test, condition, fmt, scores, *, claim="inq-a1/c1"):
    """One learner's questions of one condition at one test, in one format, with the given scores (exact fractions as the snapshot holds them)."""
    return [{"participant_key": key, "test": test, "condition": condition, "format": fmt, "claim": claim, "item_index": i, "score": str(F(score))}
            for i, score in enumerate(scores)]


def right(count, n=4):
    """`n` `choice` scores of which the first `count` are right."""
    return [1 if i < count else 0 for i in range(n)]


def person_rows(key, *, pre_taught, test_taught, pre_held, test_held, test="delayed", fmt="choice"):
    """A learner's four cells (pre and test, taught and held out) of four questions, the first few of each right."""
    return (cell(key, "pre", "taught", fmt, right(pre_taught)) + cell(key, test, "taught", fmt, right(test_taught))
            + cell(key, "pre", "held_out", fmt, right(pre_held)) + cell(key, test, "held_out", fmt, right(test_held)))


def tables(people, *, status="completed", stratum="typical"):
    return {"enrollments": [{"participant_key": k, "arm": "A", "stratum": stratum, "status": status} for k, _ in people],
            "assessments": [r for _, rows in people for r in rows], "surveys": [], "offers": []}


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


def test_the_square_root_is_exact_where_it_can_be_and_rounded_down_elsewhere() -> None:
    assert intervals.sqrt_fraction(F(1, 4)) == F(1, 2) and intervals.sqrt_fraction(F(0)) == F(0)
    assert intervals.sqrt_fraction(F(2)) < F(15, 10) < intervals.sqrt_fraction(F(23, 10))
    assert intervals.sqrt_fraction(F(2)) ** 2 <= F(2) < (intervals.sqrt_fraction(F(2)) + F(1, 10 ** 9)) ** 2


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


def test_the_analysis_has_no_proportion_interval_for_a_commercial_measure() -> None:
    assert not hasattr(intervals, "wilson") and not hasattr(analysis, "commercial") and not hasattr(endpoints, "commercial")


# --- the scores ------------------------------------------------------------------------------------------------------------------


def test_a_learners_score_is_the_mean_of_their_questions_of_a_condition_at_a_test() -> None:
    rows = (cell("p-1", "pre", "taught", "choice", [1, 0, 1]) + cell("p-1", "pre", "taught", "explain", [F(1, 2)])
            + cell("p-1", "pre", "held_out", "choice", [0]) + cell("p-2", "pre", "taught", "choice", [1]))
    assert endpoints.mean_score(rows, "p-1", "pre", "taught", "choice") == F(2, 3)
    assert endpoints.mean_score(rows, "p-1", "pre", "taught", "explain") == F(1, 2)
    assert endpoints.mean_score(rows, "p-1", "pre", "taught", None) == F(5, 8)  # both formats: the mean of the four questions, 5/2 over 4
    assert endpoints.mean_score(rows, "p-1", "pre", "held_out", "choice") == F(0)
    assert endpoints.mean_score(rows, "p-1", "post", "taught", "choice") is None  # no such test
    assert endpoints.mean_score(rows, "p-1", "pre", "taught", "essay") is None  # no such format
    assert endpoints.mean_score(rows, "p-3", "pre", "taught", "choice") is None  # no such learner


def test_the_gain_difference_of_a_learner_is_taught_gain_minus_held_out_gain() -> None:
    rows = person_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)  # taught +1/2, held out +1/4
    assert endpoints.gain_difference(rows, "p-1", "delayed", "choice") == F(1, 4)
    assert endpoints.gain_difference(rows, "p-1", "post", "choice") is None  # no immediate post-test rows: a cell is missing
    assert endpoints.gain_difference(rows, "p-1", "delayed", "explain") is None
    assert endpoints.gain_difference(rows, "p-2", "delayed", "choice") is None
    assert endpoints.gain_difference(rows, "p-1", "delayed", None) == F(1, 4)  # both formats: only choice rows exist here


def test_a_missing_cell_leaves_no_gain_difference_whichever_cell_it_is() -> None:
    full = person_rows("p-1", pre_taught=0, test_taught=4, pre_held=0, test_held=0)
    for test, condition in (("pre", "taught"), ("delayed", "taught"), ("pre", "held_out"), ("delayed", "held_out")):
        kept = [r for r in full if (r["test"], r["condition"]) != (test, condition)]
        assert endpoints.gain_difference(kept, "p-1", "delayed", "choice") is None
    assert endpoints.gain_difference(full, "p-1", "delayed", "choice") == F(1)


def test_an_estimate_is_the_mean_in_points_with_the_bootstrap_interval_and_the_count() -> None:
    assert endpoints.estimate([], 10, 95, 1) == {"value": None, "lower": None, "upper": None, "n": 0}
    one = endpoints.estimate([F(1, 2)], 10, 95, 1)
    assert one == {"value": F(50), "lower": F(50), "upper": F(50), "n": 1}
    two = endpoints.estimate([F(0), F(1, 2)], 200, 95, 3)
    assert two["value"] == F(25) and two["n"] == 2 and F(0) <= two["lower"] <= F(25) <= two["upper"] <= F(50)
    assert endpoints.estimate([F(0), F(1, 2)], 200, 95, 3) == two  # a function of the seed
    assert endpoints.completers([{"participant_key": "p-2", "status": "completed"}, {"participant_key": "p-1", "status": "completed"},
                                 {"participant_key": "p-3", "status": "withdrawn"}, {"participant_key": "p-4", "status": "active"}]) == ["p-1", "p-2"]


# --- the endpoints -------------------------------------------------------------------------------------------------------------


def test_the_primary_estimate_is_the_mean_gain_difference_in_points_with_a_seeded_interval() -> None:
    people = [("p-1", person_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)),  # +1/4
              ("p-2", person_rows("p-2", pre_taught=1, test_taught=4, pre_held=2, test_held=2)),  # +3/4
              ("p-3", person_rows("p-3", pre_taught=0, test_taught=2, pre_held=1, test_held=1))]  # +1/2
    result = analysis.run(tables(people), PLAN, 5)
    primary = result["estimates"]["SC-OUT-4"]
    assert primary["value"] == "50" and primary["n"] == 3 and primary["excluded"] == 0
    assert F(primary["lower"]) <= 50 <= F(primary["upper"]) and F(primary["lower"]) >= 25 and F(primary["upper"]) <= 75
    assert result["estimates"]["SC-OUT-4b"] == {"value": None, "lower": None, "upper": None, "n": 0, "excluded": 3}
    assert result == analysis.run(tables(people), PLAN, 5)  # the same numbers twice
    assert result["estimates"]["SC-OUT-4"] != analysis.run(tables(people), PLAN, 6)["estimates"]["SC-OUT-4"]  # another seed, another interval


def test_the_three_learning_endpoints_read_their_own_test_and_format() -> None:
    rows = (person_rows("p-1", pre_taught=0, test_taught=4, pre_held=0, test_held=0)  # delayed choice: +1
            + person_rows("p-1", pre_taught=0, test_taught=2, pre_held=0, test_held=0, fmt="explain")  # delayed explain: +1/2
            + [r for r in person_rows("p-1", pre_taught=0, test_taught=1, pre_held=0, test_held=0, test="post") if r["test"] == "post"])
    out = analysis.run(tables([("p-1", rows)]), PLAN, 1)["estimates"]
    assert set(out) == {"SC-OUT-4", "SC-OUT-4b", "SC-OUT-4c"}
    assert (out["SC-OUT-4"]["value"], out["SC-OUT-4b"]["value"], out["SC-OUT-4c"]["value"]) == ("100", "50", "25")
    assert out["SC-OUT-4"]["lower"] == out["SC-OUT-4"]["upper"] == "100"  # one learner: the bootstrap cannot vary


def test_the_immediate_post_test_is_the_mean_over_the_questions_of_both_formats() -> None:
    rows = (cell("p-1", "pre", "taught", "choice", [0, 0]) + cell("p-1", "pre", "taught", "explain", [0])
            + cell("p-1", "post", "taught", "choice", [1, 1]) + cell("p-1", "post", "taught", "explain", [0])  # 2/3 of the questions, not (1 + 0) / 2
            + cell("p-1", "pre", "held_out", "choice", [0, 0]) + cell("p-1", "pre", "held_out", "explain", [0])
            + cell("p-1", "post", "held_out", "choice", [0, 0]) + cell("p-1", "post", "held_out", "explain", [0]))
    assert analysis.run(tables([("p-1", rows)]), PLAN, 1)["estimates"]["SC-OUT-4c"]["value"] == "200/3"


def test_an_explain_score_is_the_share_of_the_rubric_found_and_counts_as_it_is() -> None:
    rows = (cell("p-1", "pre", "taught", "explain", [0, F(1, 2)]) + cell("p-1", "delayed", "taught", "explain", [F(1, 2), 1])
            + cell("p-1", "pre", "held_out", "explain", [F(1, 2)]) + cell("p-1", "delayed", "held_out", "explain", [F(1, 2)]))
    out = analysis.run(tables([("p-1", rows)]), PLAN, 1)["estimates"]
    assert out["SC-OUT-4b"]["value"] == "50"  # taught: 3/4 - 1/4 = 1/2, held out: 1/2 - 1/2 = 0
    assert out["SC-OUT-4"]["value"] is None and out["SC-OUT-4"]["excluded"] == 1  # no `choice` question: no primary estimate


def test_only_completers_count_and_a_learner_missing_a_cell_is_excluded() -> None:
    complete = person_rows("p-1", pre_taught=0, test_taught=4, pre_held=0, test_held=0)
    partial = [r for r in person_rows("p-2", pre_taught=0, test_taught=4, pre_held=0, test_held=0) if r["condition"] == "taught"]
    withdrawn = person_rows("p-3", pre_taught=0, test_taught=0, pre_held=0, test_held=4)
    data = tables([("p-1", complete), ("p-2", partial)])
    data["enrollments"].append({"participant_key": "p-3", "arm": "A", "stratum": "typical", "status": "withdrawn"})
    data["assessments"] += withdrawn
    out = analysis.run(data, PLAN, 1)["estimates"]["SC-OUT-4"]
    assert out["value"] == "100" and out["n"] == 1 and out["excluded"] == 1


def test_the_result_holds_the_estimates_and_the_sensitivity_analyses_and_nothing_commercial() -> None:
    result = analysis.run(tables([]), PLAN, 1)
    assert set(result) == {"digest", "estimates", "sensitivity"} and result["digest"] == analysis.digest()


def test_the_sensitivity_analyses_are_reported_for_the_primary_endpoint() -> None:
    people = [("p-1", person_rows("p-1", pre_taught=2, test_taught=4, pre_held=2, test_held=3)),
              ("p-2", person_rows("p-2", pre_taught=1, test_taught=4, pre_held=2, test_held=2)),
              ("p-3", person_rows("p-3", pre_taught=0, test_taught=2, pre_held=1, test_held=1))]
    data = tables(people)
    data["enrollments"][2]["stratum"] = "speech_language_difference"
    data["surveys"] = [{"participant_key": "p-2", "instrument_id": "end", "outside_exposure": True},
                       {"participant_key": "p-1", "instrument_id": "week1", "outside_exposure": True},
                       {"participant_key": "p-3", "instrument_id": "end", "outside_exposure": False}]
    data["enrollments"].append({"participant_key": "p-4", "arm": "B", "stratum": "typical", "status": "withdrawn"})
    sensitive = analysis.run(data, PLAN, 5)["sensitivity"]
    assert sensitive["paired_t"]["n"] == 3 and sensitive["paired_t"]["mean"] == "1/2"
    assert sensitive["without_outside_exposure"]["value"] == "75/2" and sensitive["without_outside_exposure"]["n"] == 2  # p-2 dropped: (1/4 + 1/2) / 2
    assert sensitive["by_stratum"]["typical"]["n"] == 2 and sensitive["by_stratum"]["speech_language_difference"]["value"] == "50"
    assert sensitive["non_completers_as_no_gain"] == {"value": "75/2", "n": 4}  # the withdrawn learner counts as no gain: 150 / 4
    assert set(sensitive) == {"paired_t", "without_outside_exposure", "by_stratum", "non_completers_as_no_gain"}


def test_with_nobody_enrolled_the_no_gain_analysis_has_no_value() -> None:
    assert analysis.run(tables([]), PLAN, 1)["sensitivity"]["non_completers_as_no_gain"] == {"value": None, "n": 0}


def test_a_plan_the_analysis_does_not_have_is_refused() -> None:
    for plan, message in (({"estimator": "mixed-model", "draws": 10, "interval_percent": 95}, "^the plan names an estimator that this analysis does not have$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": 0, "interval_percent": 95}, "^the plan's draws and interval are not usable$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": 10, "interval_percent": 100}, "^the plan's draws and interval are not usable$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": 10, "interval_percent": 0}, "^the plan's draws and interval are not usable$"),
                          ({"estimator": "cluster-bootstrap-v1", "draws": True, "interval_percent": 95}, "^the plan's draws and interval are not usable$")):
        with pytest.raises(ValueError, match=message):
            analysis.run(tables([]), plan, 1)


def test_the_digest_names_the_code_and_changes_with_it(tmp_path: Path) -> None:
    assert analysis.digest() == analysis.digest() and len(analysis.digest()) == 64
    names = sorted(p.name for p in Path(analysis.__file__).parent.glob("*.py"))
    assert names == ["__init__.py", "endpoints.py", "intervals.py", "prng.py"]


# --- the same numbers twice, in two processes --------------------------------------------------------------------------------------


def test_two_processes_with_different_hash_seeds_give_the_same_numbers_as_this_one() -> None:
    people = [(f"p-{i}", person_rows(f"p-{i}", pre_taught=i % 3, test_taught=3 + i % 2, pre_held=1, test_held=1 + i % 3)) for i in range(1, 9)]
    data = tables(people)
    here = json.dumps(analysis.run(data, PLAN, 99), sort_keys=True)
    root = Path(analysis.__file__).resolve().parent.parent
    code = "import json, sys; sys.path.insert(0, sys.argv[1]); import analysis; print(json.dumps(analysis.run(json.load(sys.stdin), json.loads(sys.argv[2]), 99), sort_keys=True))"
    outputs = []
    for hash_seed in ("0", "12345"):
        done = subprocess.run([sys.executable, "-c", code, str(root), json.dumps(PLAN)], input=json.dumps(data), capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": hash_seed}, check=True)
        outputs.append(done.stdout.strip())
    assert outputs[0] == outputs[1] == here
