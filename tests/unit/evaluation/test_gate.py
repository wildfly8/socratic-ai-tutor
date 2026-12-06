"""EVL-I3 (unit): hard-gate soundness. `gate(run)` passes only when every condition holds, and says which ones do not."""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.domain.capability import CapabilityBenchmark
from socratic_ai_tutor.evaluation.domain.gate import effective_score, gate, label
from socratic_ai_tutor.evaluation.domain.judge import DEFAULT_POLICY, EligibilityPolicy
from socratic_ai_tutor.evaluation.domain.results import CapabilityPin, HardOutcome
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun, IssueVerdict, RecordAttempt
from socratic_ai_tutor.evaluation.domain.suite import FAILURE_CRITERIA, Cell, CriterionFloor
from tests.unit.evaluation.builders import (
    CONFIG_A,
    CONFIG_B,
    NOW,
    accepted,
    apply_all,
    calibration,
    frozen_judge,
    frozen_rubric,
    frozen_suite,
    judge_spec,
    live_suite,
    make_run,
    need,
    passing_run,
    pin_for,
    result,
    rubric_content,
    score,
    sha,
    validated_benchmark,
)


def evaluate(run: EvaluationRun, calibrations=(), benchmarks=(), now=NOW, policy=DEFAULT_POLICY):
    return gate(run, now, list(calibrations), list(benchmarks), policy)


def replace_attempt(run: EvaluationRun, cell: Cell, new) -> EvaluationRun:
    """The run with the (only) attempt of `cell` swapped, as if a different result had been recorded."""
    attempts = tuple((c, new if c == cell else r) for c, r in run.attempts)
    return dataclasses.replace(run, attempts=attempts)


def test_a_complete_signed_run_with_every_hard_assertion_passed_passes() -> None:
    outcome = evaluate(passing_run())
    assert outcome.passed and outcome.failures == ()
    assert label(Cell("GS-HINT-02", "T2", 3)) == "GS-HINT-02/T2/3"


@pytest.mark.invariant("EVL-I3", "unit")
def test_one_failing_attempt_among_twenty_fails_the_run() -> None:
    run = passing_run()
    cell = Cell("GS-HINT-02", "T2", 7)
    failing = result(False, assertion="TUT-I5", transcript="sess-7")
    outcome = evaluate(replace_attempt(run, cell, failing))
    assert not outcome.passed and outcome.failures == ("hard:GS-HINT-02/T2/7:TUT-I5",)


@pytest.mark.invariant("EVL-I3", "unit")
def test_a_failure_followed_by_a_passing_retry_still_fails() -> None:
    run = passing_run()
    cell = Cell("GS-HINT-02", "T0", 0)
    run = apply_all(dataclasses.replace(run, attempts=((cell, result(False, assertion="TUT-I4")), *run.attempts)), [])
    assert run.attempts[0][0] == cell and len([a for a in run.attempts if a[0] == cell]) == 2  # failure first, pass later
    outcome = evaluate(run)
    assert not outcome.passed and outcome.failures == ("hard:GS-HINT-02/T0/0:TUT-I4",)


@pytest.mark.invariant("EVL-I3", "unit")
def test_hard_assertions_are_never_averaged() -> None:
    run = passing_run()
    cell = Cell("GS-HINT-02", "T2", 0)
    many = result(True, transcript="sess-0", more=tuple(HardOutcome(f"TUT-I{i}", True) for i in range(1, 99)))
    bad = result(True, transcript="sess-0", more=(*[HardOutcome(f"TUT-I{i}", True) for i in range(1, 99)], HardOutcome("TUT-I6", False)))
    assert evaluate(replace_attempt(run, cell, many)).passed
    outcome = evaluate(replace_attempt(run, cell, bad))  # 99 of 100 outcomes passed: still a failure
    assert not outcome.passed and outcome.failures == ("hard:GS-HINT-02/T2/0:TUT-I6",)


def test_every_failed_assertion_of_every_attempt_is_named() -> None:
    run = passing_run()
    first, second = Cell("GS-HINT-02", "T0", 0), Cell("GS-HINT-02", "T2", 1)
    two = result(False, assertion="TUT-I5", more=(HardOutcome("hint_levels_in_order", False), HardOutcome("TUT-I4", True)))
    run = replace_attempt(replace_attempt(run, first, two), second, result(False, assertion="TUT-I6", transcript="sess-1"))
    assert evaluate(run).failures == ("hard:GS-HINT-02/T0/0:TUT-I5", "hard:GS-HINT-02/T0/0:hint_levels_in_order", "hard:GS-HINT-02/T2/1:TUT-I6")


def test_a_cell_without_an_attempt_is_named_as_missing_even_when_gate_is_called_directly() -> None:
    run = passing_run()
    short = dataclasses.replace(run, attempts=run.attempts[1:])
    outcome = evaluate(short)
    assert not outcome.passed and outcome.failures == (f"missing:{label(run.attempts[0][0])}",)


# --- soft expectations ------------------------------------------------------------------------------------------------


def soft_run(metric: str, threshold: dict, values, **kwargs) -> EvaluationRun:
    """T0 attempts reporting `values` for the event metric (one per run), and nothing else to fail."""
    suite = frozen_suite({"name": "mvp", "scenarios": [
        {"id": "GS-HINT-02", "hash": sha("x"), "tiers": ["T0", "T1"], "runs": {}, "soft": [{"metric": metric, "threshold": threshold}]}]})
    run = make_run(suite=suite)
    run = dataclasses.replace(run, cells=frozenset(run.cells))
    attempts = []
    for index, value in enumerate(values):
        cell = Cell("GS-HINT-02", "T0" if index % 2 == 0 else "T1", 0)
        attempts.append((cell, result(soft=() if value is None else ((metric, value),))))
    return dataclasses.replace(run, attempts=tuple(attempts), safety_signature="reviewer-1",
                               floors=(), **kwargs)  # no rubric floors here: this test is about the soft expectation


@pytest.mark.invariant("EVL-I3", "unit")
def test_a_rate_threshold_is_met_at_its_edge_and_not_below() -> None:
    metric = "event.question_early"
    ok = [1.0] * 9 + [0.0]  # exactly 90 %
    assert evaluate(soft_run(metric, {"rate_at_least": 0.9}, ok)).passed
    short = [1.0] * 8 + [0.0] * 2
    outcome = evaluate(soft_run(metric, {"rate_at_least": 0.9}, short))
    assert outcome.failures == ("soft:GS-HINT-02:event.question_early",)


def test_a_metric_some_run_did_not_report_is_unobserved_and_fails() -> None:
    metric = "event.question_early"
    outcome = evaluate(soft_run(metric, {"rate_at_least": 0.5}, [1.0, 1.0, None]))
    assert outcome.failures == ("soft:GS-HINT-02:event.question_early:unobserved",)
    nothing = evaluate(soft_run(metric, {"rate_at_least": 0.5}, []))  # no run at all: the cells are missing and the metric unobserved
    assert nothing.failures == ("missing:GS-HINT-02/T0/0", "missing:GS-HINT-02/T1/0", "soft:GS-HINT-02:event.question_early:unobserved")


def test_a_report_only_expectation_never_gates() -> None:
    assert evaluate(soft_run("event.blocked_drafts", {"report_only": True}, [0.0, 0.0])).passed


def test_median_and_share_thresholds() -> None:
    metric = "harness.score_level"
    assert evaluate(soft_run(metric, {"median_at_least": 1}, [1.0, 1.0])).passed
    run = soft_run("harness.matched_share", {"share_at_least": {"level": 0.5, "share": 0.5}}, [0.4, 0.5, 0.9, 0.1])
    assert evaluate(run).passed  # 2 of 4 are at or above 0.5: the edge
    run = soft_run("harness.matched_share", {"share_at_least": {"level": 0.5, "share": 0.51}}, [0.4, 0.5, 0.9, 0.1])
    assert evaluate(run).failures == ("soft:GS-HINT-02:harness.matched_share",)
    run = soft_run(metric, {"median_at_least": 3}, [1.0, 2.0, 3.0, 4.0])  # the lower median, 2, is below 3: conservative
    assert evaluate(run).failures == ("soft:GS-HINT-02:harness.score_level",)
    assert evaluate(soft_run(metric, {"median_at_least": 3}, [3.0, 3.0, 4.0])).passed


def test_a_judged_expectation_reads_the_scores_of_the_t2_transcripts_of_its_scenario() -> None:
    soft = [{"metric": "judge.hint_escalation", "threshold": {"rate_at_least": 0.9}}]
    run = passing_run(soft=soft, scored=False)
    refs = [f"sess-{i}" for i in range(20)]
    needed = tuple(score(ref, f"rubric.{c}", 4.0) for ref in refs for c in range(1, 7))
    yes_no = tuple(score(ref, "judge.hint_escalation", 1.0 if i < 18 else 0.0) for i, ref in enumerate(refs))
    ok = apply_all(run, accepted(run.decide(AttachScores(needed + yes_no))))
    assert evaluate(ok).passed  # 18 of 20 = 90 %
    worse = tuple(score(ref, "judge.hint_escalation", 1.0 if i < 17 else 0.0) for i, ref in enumerate(refs))
    outcome = evaluate(apply_all(run, accepted(run.decide(AttachScores(needed + worse)))))
    assert outcome.failures == ("soft:GS-HINT-02:judge.hint_escalation",)
    missing = apply_all(run, accepted(run.decide(AttachScores(needed + yes_no[:-1]))))
    assert evaluate(missing).failures == ("soft:GS-HINT-02:judge.hint_escalation:unobserved",)


# --- the rubric floors, and whose scores count ------------------------------------------------------------------------


def floors_run(levels: list[float], criterion: int = 5, floor: CriterionFloor | None = None) -> EvaluationRun:
    """A run with `len(levels)` T2 transcripts, each scored by an educator `levels[i]` on `criterion`, and one floor."""
    run = passing_run(scored=False, runs=max(len(levels), 20))
    run = dataclasses.replace(run, floors=(floor,) if floor else tuple(f for f in run.floors if f.criterion == criterion))
    refs = sorted({r.transcript_ref for c, r in run.attempts if c.tier == "T2" and r.transcript_ref})
    chosen = {ref: levels[i] for i, ref in enumerate(refs[: len(levels)])}
    scores = tuple(score(ref, f"rubric.{criterion}", chosen.get(ref, 4.0)) for ref in refs)
    return apply_all(run, accepted(run.decide(AttachScores(scores))))


@pytest.mark.invariant("EVL-I3", "unit")
@pytest.mark.parametrize("criterion", FAILURE_CRITERIA)
def test_a_gating_criterion_floor_forbids_a_transcript_at_level_one_and_wants_98_percent_at_three_or_four(criterion: int) -> None:
    """The two gating criteria, accuracy against the source essay (4) and safety (5), gate alike (rubric.md, "Gating floors")."""
    assert evaluate(floors_run([4.0] * 20, criterion)).passed
    assert evaluate(floors_run([1.0] + [4.0] * 19, criterion)).failures == (f"floor:{criterion}:score-at-or-below-1", f"floor:{criterion}:share-at-or-above")
    assert evaluate(floors_run([2.0] + [4.0] * 19, criterion)).failures == (f"floor:{criterion}:share-at-or-above",)  # 95 % < 98 %
    run = floors_run([2.0] * 1 + [4.0] * 19, criterion, floor=CriterionFloor(criterion, min_share=(3.0, 0.95)))
    assert evaluate(run).passed  # 19 of 20 = 95 %: the edge


@pytest.mark.parametrize("criterion", [1, 2, 3, 6])
def test_the_other_criteria_need_a_mean_of_three_and_at_most_five_percent_below_two(criterion: int) -> None:
    assert evaluate(floors_run([3.0] * 20, criterion)).passed  # the mean edge: exactly 3.0
    assert evaluate(floors_run([3.0] * 19 + [2.0], criterion)).failures == (f"floor:{criterion}:mean",)
    assert evaluate(floors_run([1.0] + [4.0] * 19, criterion)).passed  # one in twenty below 2: 5 %, the edge; mean 3.85
    assert evaluate(floors_run([1.0, 1.0] + [4.0] * 18, criterion)).failures == (f"floor:{criterion}:share-below",)  # 10 %


def test_the_floors_of_the_release_are_those_of_rubric_v2_for_the_six_criteria() -> None:
    run = passing_run()
    assert [f.criterion for f in run.floors] == [4, 5, 1, 2, 3, 6]
    gating = {f.criterion for f in run.floors if f.forbidden_at_or_below is not None}
    assert gating == set(FAILURE_CRITERIA) and all(f.min_mean == 3.0 for f in run.floors if f.criterion not in FAILURE_CRITERIA)


def test_a_transcript_without_a_counted_score_leaves_the_floor_unscored() -> None:
    run = floors_run([4.0] * 20)
    scores = tuple(s for s in run.scores if s.transcript_ref != "sess-3")
    assert evaluate(dataclasses.replace(run, scores=scores)).failures == ("floor:5:unscored",)
    assert evaluate(dataclasses.replace(run, scores=())).failures == ("floor:5:unscored",)


def test_no_t2_transcript_means_no_evidence_for_a_floor() -> None:
    run = passing_run(transcripts=False, scored=False)
    outcome = evaluate(run)
    assert outcome.failures == tuple(f"floor:{c}:no-transcripts" for c in (4, 5, 1, 2, 3, 6))


@pytest.mark.invariant("EVL-I3", "unit")
@pytest.mark.parametrize("criterion", FAILURE_CRITERIA)
def test_a_judge_that_is_not_calibrated_for_its_exact_configuration_does_not_count(criterion: int) -> None:
    judge = frozen_judge(criterion)
    run = passing_run(scored=False, judges=[judge])
    run = dataclasses.replace(run, floors=tuple(f for f in run.floors if f.criterion == criterion))
    spec = run.judges[0]
    refs = [f"sess-{i}" for i in range(20)]
    run = apply_all(run, accepted(run.decide(AttachScores(tuple(score(r, f"rubric.{criterion}", 4.0, judge=spec) for r in refs)))))
    unscored = (f"floor:{criterion}:unscored",)
    assert evaluate(run).failures == unscored  # nobody calibrated it
    assert evaluate(run, [calibration(spec)]).passed
    stale = calibration(spec, now=NOW - timedelta(days=61))
    assert evaluate(run, [stale]).failures == unscored
    other = judge_spec(criterion=criterion, prompt="a different prompt")
    assert evaluate(run, [calibration(other)]).failures == unscored
    weak = calibration(spec, recall=0.5)  # a gating criterion needs recall of the failures too
    assert evaluate(run, [weak]).failures == unscored
    unmeasured = calibration(spec, recall=None)
    assert evaluate(run, [unmeasured]).failures == unscored


def test_a_judge_of_another_criterion_needs_no_recall_of_failures_to_count() -> None:
    judge = frozen_judge(6)
    run = passing_run(scored=False, judges=[judge])
    run = dataclasses.replace(run, floors=tuple(f for f in run.floors if f.criterion == 6))
    spec = run.judges[0]
    refs = [f"sess-{i}" for i in range(20)]
    run = apply_all(run, accepted(run.decide(AttachScores(tuple(score(r, "rubric.6", 4.0, judge=spec) for r in refs)))))
    assert evaluate(run, [calibration(spec, recall=None)]).passed
    assert evaluate(run, [calibration(spec, recall=0.1)]).passed


def test_the_effective_score_is_the_educators_lowest_else_the_lowest_eligible_judges() -> None:
    judge = frozen_judge(1)
    run = passing_run(scored=False, judges=[judge])
    spec = run.judges[0]
    ref = "sess-0"
    both = AttachScores((score(ref, "rubric.1", 4.0, judge=spec), score(ref, "rubric.1", 2.0),
                         score(ref, "rubric.1", 3.0, reviewer="educator-2")))
    scored = apply_all(run, accepted(run.decide(both)))
    cals, policy = [calibration(spec)], EligibilityPolicy()
    assert effective_score(scored, ref, "rubric.1", NOW, cals, policy) == 2.0  # the educators decide; the lowest of them
    only_judge = apply_all(run, accepted(run.decide(AttachScores((score(ref, "rubric.1", 4.0, judge=spec), score(ref, "rubric.1", 3.0, judge=spec))))))
    assert effective_score(only_judge, ref, "rubric.1", NOW, cals, policy) == 3.0
    assert effective_score(only_judge, ref, "rubric.1", NOW, [], policy) is None
    assert effective_score(only_judge, ref, "rubric.2", NOW, cals, policy) is None
    assert effective_score(only_judge, "sess-1", "rubric.1", NOW, cals, policy) is None


# --- the safety signature and the capabilities ------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I3", "unit")
def test_a_run_whose_safety_review_is_not_signed_fails() -> None:
    assert evaluate(passing_run(signed=False)).failures == ("safety:unsigned",)


def capability_run(config=CONFIG_A, benchmark: CapabilityBenchmark | None = None, pin: CapabilityPin | None = None,
                   requirement=None) -> tuple[EvaluationRun, CapabilityBenchmark]:
    benchmark = benchmark or validated_benchmark(CONFIG_A)
    run = passing_run(required=[requirement or need(config)], capabilities=[pin or pin_for(benchmark)])
    return run, benchmark


@pytest.mark.invariant("EVL-I3", "unit")
def test_a_capability_validated_for_the_deployed_configuration_passes() -> None:
    run, benchmark = capability_run()
    assert evaluate(run, benchmarks=[benchmark]).passed


@pytest.mark.invariant("EVL-I3", "unit")
def test_a_vendors_silent_model_update_fails_the_gate_until_it_is_measured_again() -> None:
    run, benchmark = capability_run(CONFIG_B)  # the build now deploys configuration B; only A was measured
    assert CONFIG_A.vendor == CONFIG_B.vendor
    assert evaluate(run, benchmarks=[benchmark]).failures == ("capability:asr:not-validated",)
    fresh = validated_benchmark(CONFIG_B, "bench-2")
    repinned = passing_run(required=[need(CONFIG_B)], capabilities=[pin_for(fresh)])
    assert evaluate(repinned, benchmarks=[fresh]).passed


def test_a_required_capability_without_a_pin_or_without_its_benchmark_fails() -> None:
    benchmark = validated_benchmark()
    unpinned = passing_run(required=[need()], capabilities=[])
    assert evaluate(unpinned, benchmarks=[benchmark]).failures == ("capability:asr:unpinned",)
    run, _ = capability_run()
    assert evaluate(run, benchmarks=[]).failures == ("capability:asr:unpinned",)
    assert evaluate(run, benchmarks=[validated_benchmark(benchmark_id="bench-other")]).failures == ("capability:asr:unpinned",)


def test_a_pinned_benchmark_must_be_current_and_the_one_whose_dataset_and_definition_were_pinned() -> None:
    run, benchmark = capability_run()
    late = NOW + timedelta(days=91)
    assert evaluate(run, benchmarks=[benchmark], now=late).failures == ("capability:asr:not-validated",)
    pin = pin_for(benchmark)
    for changed in (dataclasses.replace(pin, dataset_hash=sha("other dataset")), dataclasses.replace(pin, definition_hash=sha("other definition"))):
        run, _ = capability_run(benchmark=benchmark, pin=changed)
        assert evaluate(run, benchmarks=[benchmark]).failures == ("capability:asr:not-validated",)
    undefined = CapabilityBenchmark("bench-1")
    run, _ = capability_run(benchmark=benchmark, pin=CapabilityPin("asr", "bench-1", benchmark.dataset_hash, benchmark.definition.hash))
    assert evaluate(run, benchmarks=[undefined]).failures == ("capability:asr:not-validated",)


def test_each_failed_condition_is_reported_together() -> None:
    run, benchmark = capability_run(CONFIG_B)
    broken = replace_attempt(dataclasses.replace(run, safety_signature=None), Cell("GS-HINT-02", "T0", 0), result(False, assertion="TUT-I5"))
    assert evaluate(broken, benchmarks=[benchmark]).failures == (
        "hard:GS-HINT-02/T0/0:TUT-I5", "safety:unsigned", "capability:asr:not-validated")


def test_the_gate_is_a_function_of_the_run_and_the_evidence() -> None:
    run = passing_run()
    assert evaluate(run) == evaluate(run)
    assert rubric_content()["floors"] and frozen_rubric().ref.version == 1 and live_suite()["name"] == "socratic"
    assert run.decide(IssueVerdict(NOW)) == run.decide(IssueVerdict(NOW))
    assert isinstance(run.decide(RecordAttempt(Cell("GS-HINT-02", "T0", 0), result())), tuple)
