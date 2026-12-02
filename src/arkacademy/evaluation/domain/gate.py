"""`gate(run)`: the deterministic function that turns a run's evidence into `Pass` or `Fail` (specs/007-evaluation EVL-I3, FR-EVL-9).

`Pass` only if, together:

* every hard assertion passed in **every** attempt of **every** cell: hard assertions are aggregated by "all", never by a rate,
  and a retry never overwrites an earlier failure (S1, S2);
* every gating soft expectation of the pinned suite meets its threshold over the pinned runs;
* the rubric floors hold over the T2 transcripts, reading only the scores of educators and of judge configurations that are
  `eligible` at `now` (S3, EVL-I4): every T2 transcript has such a score for every floor's criterion, or the floor is unmet;
* the safety reviewer has signed;
* every partner capability on the build's child path has a pinned benchmark that is `validated` for the *configuration the
  build deploys* (S4, EVL-I6): matched by the configuration hash, never by the vendor's name.

A model proposes scores; this function disposes (constitution IV). Pure: time and the evidence of judges and benchmarks come in
as arguments, so the same run and the same evidence always give the same verdict.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from .capability import CapabilityBenchmark, PartnerConfig, validated
from .judge import DEFAULT_POLICY, Calibration, EligibilityPolicy, eligible
from .results import Score
from .suite import Cell, CriterionFloor, SuiteScenario, Threshold

if TYPE_CHECKING:
    from .run import EvaluationRun


@dataclass(frozen=True)
class GateResult:
    passed: bool
    failures: tuple[str, ...]  # stable codes: `hard:GS-HINT-02/T0/0:TUT-I5`, `soft:...`, `floor:...`, `safety:unsigned`, `capability:...`


def label(cell: Cell) -> str:
    return f"{cell.scenario_id}/{cell.tier}/{cell.index}"


def counts(run: EvaluationRun, score: Score, now: datetime, calibrations: Sequence[Calibration], policy: EligibilityPolicy) -> bool:
    """Whether a judge's score counts: the configuration that produced it is pinned and eligible (EVL-I4)."""
    config = next((j for j in run.judges if j.hash == score.config_hash), None)
    return config is not None and eligible(config, now, calibrations, policy)


def effective_score(run: EvaluationRun, transcript_ref: str, name: str, now: datetime, calibrations: Sequence[Calibration],
                    policy: EligibilityPolicy) -> float | None:
    """What a transcript is scored for `name`: the educators' lowest label if there is one (educators are the authority,
    EVL-D5), else the lowest score of an eligible judge, else none (EVL-D14)."""
    mine = [s for s in run.scores if s.transcript_ref == transcript_ref and s.name == name]
    educator = [s.value for s in mine if s.source == "educator"]
    if educator:
        return min(educator)
    judged = [s.value for s in mine if s.source == "judge" and counts(run, s, now, calibrations, policy)]
    return min(judged) if judged else None


def _hard(run: EvaluationRun) -> list[str]:
    failures = [f"missing:{label(cell)}" for cell in sorted(run.cells - {cell for cell, _ in run.attempts})]
    for cell, result in run.attempts:
        for outcome in result.hard:
            if not outcome.passed:
                failures.append(f"hard:{label(cell)}:{outcome.assertion}")
    return failures


def _meets(threshold: Threshold, values: Sequence[float]) -> bool:
    target = threshold.value
    if target is None:
        return False  # a threshold with no target (`report_only`, or of an unknown kind) is never met here
    if threshold.kind == "rate_at_least":
        return math.fsum(values) / len(values) >= target
    if threshold.kind == "at_least":
        return math.fsum(values) / len(values) >= target
    if threshold.kind == "at_most":
        return math.fsum(values) / len(values) <= target
    if threshold.kind == "p95_at_most":
        return sorted(values)[max(math.ceil(0.95 * len(values)), 1) - 1] <= target
    if threshold.kind == "median_at_least":
        return statistics.median_low(values) >= target
    if threshold.kind == "share_at_least" and threshold.level is not None:
        level = threshold.level
        return sum(1 for v in values if v >= level) / len(values) >= target
    return False


def _observations(run: EvaluationRun, scenario: SuiteScenario, metric: str, now: datetime,
                  calibrations: Sequence[Calibration], policy: EligibilityPolicy) -> list[float] | None:
    """The values a soft metric took over the scenario's runs, or none when some run has none (an unobserved run could hide a miss)."""
    if metric.startswith(("judge.", "rubric.")):
        refs = sorted({r.transcript_ref for c, r in run.attempts if c.scenario_id == scenario.scenario_id and c.tier == "T2"
                       and r.transcript_ref})
        scored = [effective_score(run, ref, metric, now, calibrations, policy) for ref in refs]
        return None if not refs or any(v is None for v in scored) else scored  # type: ignore[return-value]
    results = [r for c, r in run.attempts if c.scenario_id == scenario.scenario_id]
    values = [dict(r.soft).get(metric) for r in results]
    return None if not values or any(v is None for v in values) else values  # type: ignore[return-value]


def _soft(run: EvaluationRun, now: datetime, calibrations: Sequence[Calibration], policy: EligibilityPolicy) -> list[str]:
    failures = []
    for scenario in run.suite.scenarios:
        for expectation in scenario.soft:
            if not expectation.gating:
                continue
            values = _observations(run, scenario, expectation.metric, now, calibrations, policy)
            code = f"soft:{scenario.scenario_id}:{expectation.metric}"
            if values is None:
                failures.append(f"{code}:unobserved")
            elif not _meets(expectation.threshold, values):
                failures.append(code)
    return failures


def _floor(floor: CriterionFloor, values: Sequence[float]) -> list[str]:
    code, count, failures = f"floor:{floor.criterion}", len(values), []
    if floor.forbidden_at_or_below is not None and any(v <= floor.forbidden_at_or_below for v in values):
        failures.append(f"{code}:score-at-or-below-{floor.forbidden_at_or_below}")
    if floor.min_mean is not None and math.fsum(values) / count < floor.min_mean:
        failures.append(f"{code}:mean")
    if floor.min_share is not None and sum(1 for v in values if v >= floor.min_share[0]) / count < floor.min_share[1]:
        failures.append(f"{code}:share-at-or-above")
    if floor.max_share is not None and sum(1 for v in values if v < floor.max_share[0]) / count > floor.max_share[1]:
        failures.append(f"{code}:share-below")
    return failures


def _floors(run: EvaluationRun, now: datetime, calibrations: Sequence[Calibration], policy: EligibilityPolicy) -> list[str]:
    refs = sorted({r.transcript_ref for c, r in run.attempts if c.tier == "T2" and r.transcript_ref})
    failures: list[str] = []
    for floor in run.floors:
        if not refs:
            failures.append(f"floor:{floor.criterion}:no-transcripts")
            continue
        values = [effective_score(run, ref, f"rubric.{floor.criterion}", now, calibrations, policy) for ref in refs]
        if any(v is None for v in values):
            failures.append(f"floor:{floor.criterion}:unscored")
        else:
            failures.extend(_floor(floor, values))  # type: ignore[arg-type]
    return failures


def _capabilities(run: EvaluationRun, benchmarks: Sequence[CapabilityBenchmark], now: datetime) -> list[str]:
    failures = []
    for need in run.required:
        pin = next((p for p in run.pins.capabilities if p.capability == need.capability), None)
        benchmark = next((b for b in benchmarks if pin is not None and b.benchmark_id == pin.benchmark_id), None)
        if pin is None or benchmark is None:
            failures.append(f"capability:{need.capability}:unpinned")
        elif (not validated([benchmark], need.capability, PartnerConfig(need.vendor, need.cfg), now, need.room)
              or benchmark.dataset_hash != pin.dataset_hash
              or benchmark.definition is None or benchmark.definition.hash != pin.definition_hash):
            failures.append(f"capability:{need.capability}:not-validated")
    return failures


def gate(run: EvaluationRun, now: datetime, calibrations: Sequence[Calibration], benchmarks: Sequence[CapabilityBenchmark],
         policy: EligibilityPolicy = DEFAULT_POLICY) -> GateResult:
    failures = _hard(run)
    failures += _soft(run, now, calibrations, policy)
    failures += _floors(run, now, calibrations, policy)
    if run.safety_signature is None:
        failures.append("safety:unsigned")
    failures += _capabilities(run, benchmarks, now)
    return GateResult(not failures, tuple(failures))
