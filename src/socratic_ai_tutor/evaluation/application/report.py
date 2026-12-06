"""The run report (specs/007-evaluation FR-EVL-10, T038): what a release's evaluation found, for the people who decide and for `008`.

A report lists each failed hard assertion with where it happened (scenario, tier, run index), the shape of the event log around the first
failure of its attempt and the checkpoint to replay from; the distribution of rubric levels over the T2 transcripts, from the scores that
count (an educator's, or an eligible judge's, EVL-I4); the agreement between the judges and the educators where both scored a transcript
(quadratic weighted kappa per criterion); and the trend against the previous release's report. It is built from the run and the evidence
alone and holds no text of a lesson: ids, codes, counts and the labels of events (`5:MoveCommitted:Scaffold`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa
from socratic_ai_tutor.evaluation.domain.gate import counts, effective_score
from socratic_ai_tutor.evaluation.domain.judge import DEFAULT_POLICY, Calibration, EligibilityPolicy
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.evaluation.domain.suite import CRITERIA

LEVELS = (1, 2, 3, 4)


@dataclass(frozen=True)
class FailureEntry:
    scenario_id: str
    tier: str
    index: int
    assertion: str
    detail: str  # a short code
    excerpt: tuple[str, ...]  # the shape of the log around the attempt's first failure; on that failure only
    checkpoint_id: str | None
    transcript_ref: str


@dataclass(frozen=True)
class Distribution:
    criterion: int
    levels: tuple[tuple[int, int], ...]  # (level, number of T2 transcripts), for levels 1 to 4
    unscored: int  # T2 transcripts with no score that counts
    mean: float | None


@dataclass(frozen=True)
class Agreement:
    criterion: int
    pairs: int  # transcripts scored by an educator and by an eligible judge
    qwk: float | None


@dataclass(frozen=True)
class Trend:
    metric: str  # `rubric.1.mean`, `hard_failures`, `gate_failures`
    previous: float | None
    current: float | None
    delta: float | None


@dataclass(frozen=True)
class RunReport:
    run_id: str
    build_digest: str
    result: str | None  # `Pass`, `Fail`, or none while the run has no verdict
    issued_at: datetime | None
    cells: int
    attempts: int
    gate_failures: tuple[str, ...]  # the stable codes the verdict was decided by
    hard_failures: tuple[FailureEntry, ...]
    distributions: tuple[Distribution, ...]
    agreements: tuple[Agreement, ...]
    trend: tuple[Trend, ...]
    previous_run_id: str | None

    # What `008-outcomes` reads of the verdict (its `ReleaseVerdict`): derived from the codes it was decided by; false until there is one.

    @property
    def hard_assertions_passed(self) -> bool:
        return self.result is not None and not any(code.startswith(("hard:", "missing:")) for code in self.gate_failures)

    @property
    def rubric_floors_met(self) -> bool:
        return self.result is not None and not any(code.startswith("floor:") for code in self.gate_failures)

    @property
    def safety_signed(self) -> bool:
        return self.result is not None and "safety:unsigned" not in self.gate_failures


def _failures(run: EvaluationRun) -> tuple[FailureEntry, ...]:
    found: list[FailureEntry] = []
    for cell, result in sorted(run.attempts, key=lambda item: item[0]):
        first = True
        for outcome in result.hard:
            if not outcome.passed:
                found.append(FailureEntry(cell.scenario_id, cell.tier, cell.index, outcome.assertion, outcome.detail,
                                          result.excerpt if first else (), result.checkpoint_id, result.transcript_ref))
                first = False
    return tuple(found)


def _transcripts(run: EvaluationRun) -> list[str]:
    return sorted({result.transcript_ref for cell, result in run.attempts if cell.tier == "T2" and result.transcript_ref})


def _distribution(run: EvaluationRun, criterion: int, now: datetime, calibrations: Sequence[Calibration],
                  policy: EligibilityPolicy) -> Distribution:
    values = [effective_score(run, ref, f"rubric.{criterion}", now, calibrations, policy) for ref in _transcripts(run)]
    scored = [int(v) for v in values if v is not None]
    return Distribution(criterion, tuple((level, scored.count(level)) for level in LEVELS), len(values) - len(scored),
                        math.fsum(scored) / len(scored) if scored else None)


def _agreement(run: EvaluationRun, criterion: int, now: datetime, calibrations: Sequence[Calibration],
               policy: EligibilityPolicy) -> Agreement:
    name = f"rubric.{criterion}"
    judged: list[int] = []
    educated: list[int] = []
    for ref in _transcripts(run):
        mine = [s for s in run.scores if s.transcript_ref == ref and s.name == name]
        educators = [s.value for s in mine if s.source == "educator"]
        judges = [s.value for s in mine if s.source == "judge" and counts(run, s, now, calibrations, policy)]
        if educators and judges:
            educated.append(int(min(educators)))
            judged.append(int(min(judges)))
    return Agreement(criterion, len(judged), quadratic_weighted_kappa(judged, educated) if judged else None)


def _trend(metric: str, previous: float | None, current: float | None) -> Trend:
    delta = None if previous is None or current is None else current - previous
    return Trend(metric, previous, current, delta)


def build_report(run: EvaluationRun, now: datetime, calibrations: Sequence[Calibration] = (), policy: EligibilityPolicy = DEFAULT_POLICY,
                 previous: RunReport | None = None) -> RunReport:
    failures = _failures(run)
    distributions = tuple(_distribution(run, c, now, calibrations, policy) for c in CRITERIA)
    agreements = tuple(_agreement(run, c, now, calibrations, policy) for c in CRITERIA)
    gate_failures = run.failures if run.verdict is not None else ()
    before = {d.criterion: d.mean for d in previous.distributions} if previous is not None else {}
    trend = [_trend(f"rubric.{d.criterion}.mean", before.get(d.criterion), d.mean) for d in distributions]
    trend.append(_trend("hard_failures", None if previous is None else float(len(previous.hard_failures)), float(len(failures))))
    trend.append(_trend("gate_failures", None if previous is None else float(len(previous.gate_failures)), float(len(gate_failures))))
    return RunReport(run.run_id, run.pins.build_digest, run.verdict, run.verdict_at, len(run.cells), len(run.attempts), gate_failures,
                     failures, distributions, agreements, tuple(trend), None if previous is None else previous.run_id)
