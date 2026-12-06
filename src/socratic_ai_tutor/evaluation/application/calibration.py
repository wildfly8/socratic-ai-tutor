"""The calibration job and the drift alarm (specs/007-evaluation FR-EVL-7, EVL-I4; rubric.md "Calibration protocol").

`calibrate` scores a labelled set with one judge configuration and measures it against the educators' consensus: quadratic weighted kappa,
and for the two gating criteria (accuracy against the source essay, safety) the recall of the transcripts the educators scored at 2 or
below. What it records (`CalibrationLog`) is
bound to the configuration's hash, the set's hash and the number of items actually scored; an item the judge could not score does not
count, so a set that mostly fails to score cannot calibrate (EVL-I4: at least `min_n` items). The report also carries what the protocol
asks to be reported at each calibration: the correlation of score with transcript length and the judge-educator gap, and the share of
items drawn from the situations where scoring is hardest (the protocol wants at least 30 %).

`check_drift` is the weekly alarm of the pilot: the overlap between judges and educators is measured the same way, and a kappa below the
policy's expires the configuration's calibrations (a drift alarm), so its scores stop gating until it is calibrated again.

Nothing here quotes a lesson: a report holds ids, counts and statistics.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa, share_flagged
from socratic_ai_tutor.evaluation.domain.canonical import content_hash, sha256_hex
from socratic_ai_tutor.evaluation.domain.judge import (
    DEFAULT_POLICY,
    Calibration,
    CalibrationLog,
    EligibilityPolicy,
    ExpireCalibrations,
    RecordCalibration,
)
from socratic_ai_tutor.shared.result import Rejection

from .judging import JudgedScore, JudgedTranscript, JudgeRunner, render_transcript
from .ports import EventStore, StreamId
from .streams import run_command

MIN_HARD_SHARE = 0.3  # rubric.md, calibration step 1: at least 30 % of the set from the situations where scoring is hardest
CONCURRENCY = 8
LOW = 2  # a consensus or a judged score at or below this is a failure (recall of failures)


@dataclass(frozen=True)
class LabelledItem:
    """A transcript with the educators' consensus level for the configuration's criterion (1 to 4). `hard_to_score` marks an item drawn from
    the situations where scoring is hardest (the family SOC and the frustrated, stuck and off-topic scenarios of HINT): the set's
    builder says so, the job only counts them."""

    transcript: JudgedTranscript
    consensus: int
    hard_to_score: bool = False


@dataclass(frozen=True)
class CalibrationReport:
    config_hash: str
    criterion: int
    set_hash: str
    requested: int
    scored: int  # the `n` of the calibration
    skipped: tuple[tuple[str, str], ...]  # (transcript ref, failure kind) of the items a judge could not score
    qwk: float
    failure_recall: float | None
    length_correlation: float | None  # Pearson correlation of the judged score with the transcript's length
    mean_gap: float | None  # the mean of (judge - educators): positive is a lenient judge
    flagged: int  # items whose samples disagreed by two levels or more
    hard_share: float  # of the items of the set that were drawn from the situations where scoring is hardest
    meets_policy: bool  # the calibration just recorded makes the configuration eligible under the policy, as of now
    warnings: tuple[str, ...]


def set_hash(items: Sequence[LabelledItem]) -> str:
    """The identity of a labelled set: each transcript's ref and the hash of what a judge reads of it, and its consensus label."""
    return content_hash(sorted([i.transcript.transcript_ref, sha256_hex(render_transcript(i.transcript)), i.consensus] for i in items))


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """The correlation of two samples, or none when it is not defined (fewer than three points or no spread in one of them)."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    mx, my = math.fsum(xs) / len(xs), math.fsum(ys) / len(ys)
    sxx, syy = math.fsum((x - mx) ** 2 for x in xs), math.fsum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / math.sqrt(sxx * syy)


def _problem(items: Sequence[LabelledItem]) -> Rejection | None:
    if not items:
        return Rejection("empty_set", "a calibration is measured on a labelled set")
    refs = [i.transcript.transcript_ref for i in items]
    if len(set(refs)) != len(refs):
        return Rejection("duplicate_item", "a transcript is in the set once")
    if any(isinstance(i.consensus, bool) or not isinstance(i.consensus, int) or not 1 <= i.consensus <= 4 for i in items):
        return Rejection("bad_label", "an educators' label is a level from 1 to 4")
    return None


async def calibrate(store: EventStore, runner: JudgeRunner, items: Sequence[LabelledItem], now: datetime,
                    policy: EligibilityPolicy = DEFAULT_POLICY, concurrency: int = CONCURRENCY) -> CalibrationReport | Rejection:
    """Score the set with `runner`, measure the agreement with the consensus and record the calibration of the configuration."""
    problem = _problem(items)
    if problem is not None:
        return problem
    ordered = sorted(items, key=lambda i: i.transcript.transcript_ref)
    gate = asyncio.Semaphore(concurrency)

    async def one(item: LabelledItem) -> JudgedScore | str:
        async with gate:
            result = await runner.score(item.transcript)
        return result if isinstance(result, JudgedScore) else result.kind

    results = await asyncio.gather(*(one(item) for item in ordered))
    scored = [(item, r) for item, r in zip(ordered, results, strict=True) if isinstance(r, JudgedScore)]
    paired = list(zip(ordered, results, strict=True))
    skipped = tuple((item.transcript.transcript_ref, r) for item, r in paired if not isinstance(r, JudgedScore))
    if not scored:
        return Rejection("nothing_scored", "no item of the set could be scored by this configuration")
    judged = [r.value for _, r in scored]
    consensus = [item.consensus for item, _ in scored]
    qwk = cast(float, quadratic_weighted_kappa(judged, consensus))  # the levels were validated: always measurable
    gating = runner.config.criterion in policy.failure_criteria
    recall = share_flagged(consensus, judged, LOW) if gating else None
    lengths = [float(item.transcript.length()) for item, _ in scored]
    gap = math.fsum(j - c for j, c in zip(judged, consensus, strict=True)) / len(scored)
    hard = sum(1 for i in ordered if i.hard_to_score) / len(ordered)
    digest = set_hash(items)
    record = RecordCalibration(runner.config, digest, len(scored), qwk, recall, now, policy)
    done = await run_command(store, StreamId("calibration", runner.config.hash),
                             lambda events: CalibrationLog.rehydrate(runner.config.hash, events), lambda log: log.decide(record), now)
    if isinstance(done, Rejection):
        return done
    expires = now + timedelta(days=policy.validity_days)
    meets = Calibration(runner.config.hash, runner.config.criterion, digest, len(scored), qwk, recall, now, expires).meets(policy)
    # `meets` is the rule `eligible` applies: never a second copy of it here
    warnings = tuple(w for w, bad in (("hard_share_below_30_percent", hard < MIN_HARD_SHARE),
                                      ("fewer_items_than_the_policy_needs", len(scored) < policy.min_n)) if bad)
    correlation = pearson(lengths, [float(v) for v in judged])
    flagged = sum(1 for _, r in scored if r.flagged)
    return CalibrationReport(runner.config.hash, runner.config.criterion, digest, len(items), len(scored), skipped, qwk, recall,
                             correlation, gap, flagged, hard, meets, warnings)


# --- the drift alarm --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DriftPolicy:
    """The weekly check of the pilot (FR-EVL-7): the fewest judge-educator pairs it takes seriously, and the kappa below which it alarms
    (by default the policy's own, 0.6). Both are configuration, to be fixed with the lead educator (EVL-Q6)."""

    min_pairs: int = 10
    min_qwk: float = DEFAULT_POLICY.min_qwk


@dataclass(frozen=True)
class DriftResult:
    status: str  # `ok`, `drift`, `not_enough_pairs` or `not_measurable`
    pairs: int
    qwk: float | None


async def check_drift(store: EventStore, config_hash: str, pairs: Sequence[tuple[int, int]], now: datetime,
                      policy: DriftPolicy = DriftPolicy()) -> DriftResult | Rejection:
    """Compare a week's (judge level, educator level) pairs; a kappa below the policy's expires the configuration's calibrations."""
    if len(pairs) < policy.min_pairs:
        return DriftResult("not_enough_pairs", len(pairs), None)
    qwk = quadratic_weighted_kappa([j for j, _ in pairs], [e for _, e in pairs])
    if qwk is None:
        return DriftResult("not_measurable", len(pairs), None)
    if qwk >= policy.min_qwk:
        return DriftResult("ok", len(pairs), qwk)
    stream = StreamId("calibration", config_hash)
    done = await run_command(store, stream, lambda events: CalibrationLog.rehydrate(config_hash, events),
                             lambda log: log.decide(ExpireCalibrations("drift", now)), now)
    if isinstance(done, Rejection):
        return done
    return DriftResult("drift", len(pairs), qwk)
