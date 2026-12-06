"""Independent oracles for EVL-I1 to EVL-I6 and EVL-P1: the predicates of specs/007-evaluation/invariants.md written from the
spec's text, not from the code (docs/implementing-a-context.md).

Nothing here calls `gate`, `eligible`, `validated`, `project`, `labels`, `check_release` or `SuiteSpec.cells`; what is shared with the
implementation is its data types. Each oracle restates a definition of the spec with plain loops, so that a defect in the
implementation's way of computing it cannot also be in the oracle.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from datetime import datetime

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.capability import BenchmarkVerdict, CapabilityBenchmark, Metric
from socratic_ai_tutor.evaluation.domain.judge import Calibration, EligibilityPolicy, JudgeConfigSpec
from socratic_ai_tutor.evaluation.domain.release import CurrentVersions, SignedVerdict
from socratic_ai_tutor.evaluation.domain.review import ALLOWED_VIEW, CRITERIA, MARKS, ReviewBatch, ReviewItem, ReviewView
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.evaluation.domain.suite import Cell, SuiteSpec

# --- EVL-I1 -----------------------------------------------------------------------------------------------------------


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def i1_artifact(a: Artifact) -> bool:
    """`hash(content) = frozenHash` for a frozen version; a draft has no frozen hash."""
    if a.status is ArtifactStatus.FROZEN:
        return a.frozen_hash == text_hash(a.content)
    return a.frozen_hash is None


def i1_p(catalog: dict, runs: Sequence[EvaluationRun]) -> bool:
    """Every version referenced by a run is frozen, with the hash the run pinned; every frozen version's hash is its content's."""
    if not all(i1_artifact(a) for a in catalog.values()):
        return False
    for run in runs:
        pins = [run.pins.suite, run.pins.rubric, *run.pins.judges]
        for pin in pins:
            a = catalog.get(pin.ref)
            if a is None or a.status is not ArtifactStatus.FROZEN or a.frozen_hash != pin.hash or text_hash(a.content) != pin.hash:
                return False
    return True


def i1_step(old: dict, new: dict) -> None:
    """A version that was frozen before is, afterwards, the same version with the same content and hash."""
    for ref, before in old.items():
        if before.status is ArtifactStatus.FROZEN:
            after = new.get(ref)
            assert after == before, "a frozen version changed"


# --- EVL-I2 -----------------------------------------------------------------------------------------------------------


def restated_cells(suite: SuiteSpec) -> frozenset[Cell]:
    found = set()
    for scenario in suite.scenarios:
        counts = dict(scenario.runs)
        for tier in scenario.tiers:
            for index in range(counts.get(tier, 1)):
                found.add(Cell(scenario.scenario_id, tier, index))
    return frozenset(found)


def i2_s1(run: EvaluationRun) -> bool:
    """`cells` = the pinned suite's scenarios x tiers x run indices, computed once at `CreateRun`."""
    return run.cells == restated_cells(run.suite)


def i2_p(run: EvaluationRun) -> bool:
    """(a) a verdict only when every cell has an attempt; (c) every attempt belongs to a cell of the pinned suite."""
    cells = restated_cells(run.suite)
    attempted = {cell for cell, _ in run.attempts}
    return (run.verdict is None or cells <= attempted) and attempted <= cells


def j2(run: EvaluationRun) -> bool:
    return i2_p(run) and i2_s1(run)


def i2_step(old: EvaluationRun, new: EvaluationRun) -> None:
    """(b) once set, the verdict never changes, and nothing else does either; before it, the attempts only grow."""
    if old.verdict is not None:
        assert new == old, "something changed after the verdict"
        return
    assert new.attempts[: len(old.attempts)] == old.attempts, "an attempt was overwritten or removed"
    assert new.cells == old.cells and new.pins == old.pins and new.suite == old.suite, "the pinned suite's cells moved"


# --- EVL-I3 -----------------------------------------------------------------------------------------------------------


def counted(run: EvaluationRun, config_hash: str | None, now: datetime, calibrations: Sequence[Calibration],
            policy: EligibilityPolicy) -> bool:
    """A judge's score counts only when the configuration is pinned and a current calibration of exactly its hash meets the policy."""
    for spec in run.judges:
        if spec.hash != config_hash:
            continue
        for c in calibrations:
            if c.config_hash != spec.hash or c.expired or not now < c.expires_at:
                continue
            if c.n < policy.min_n or c.qwk < policy.min_qwk:
                continue
            if spec.criterion in policy.failure_criteria and not (c.failure_recall is not None and c.failure_recall >= policy.min_failure_recall):
                continue
            return True
    return False


def effective(run: EvaluationRun, ref: str, name: str, now: datetime, calibrations: Sequence[Calibration], policy: EligibilityPolicy):
    educators, judges = [], []
    for s in run.scores:
        if s.transcript_ref != ref or s.name != name:
            continue
        if s.source == "educator":
            educators.append(s.value)
        elif s.source == "judge" and counted(run, s.config_hash, now, calibrations, policy):
            judges.append(s.value)
    if educators:
        return min(educators)
    return min(judges) if judges else None


def _threshold_met(kind: str, value: float | None, level: float | None, values: list[float]) -> bool:
    if kind == "rate_at_least":
        return sum(values) / len(values) >= value
    if kind == "median_at_least":
        ordered = sorted(values)
        return ordered[(len(ordered) - 1) // 2] >= value  # the lower median
    if kind == "share_at_least":
        return len([v for v in values if v >= level]) / len(values) >= value
    return False


def i3_conditions(run: EvaluationRun, now: datetime, calibrations: Sequence[Calibration], benchmarks: Sequence[CapabilityBenchmark],
                  policy: EligibilityPolicy) -> bool:
    """The conditions of EVL-I3's P, restated: hard assertions in every attempt of every cell, soft expectations, rubric floors
    from counted scores, the safety signature, and a current validation of every learner-path capability's deployed configuration."""
    cells = restated_cells(run.suite)
    for cell in cells:
        if not any(c == cell for c, _ in run.attempts):
            return False
    for _, result in run.attempts:
        if any(not o.passed for o in result.hard):
            return False
    for scenario in run.suite.scenarios:
        for e in scenario.soft:
            if e.threshold.kind == "report_only":
                continue
            if e.metric.startswith(("judge.", "rubric.")):
                refs = sorted({r.transcript_ref for c, r in run.attempts if c.scenario_id == scenario.scenario_id and c.tier == "T2" and r.transcript_ref})
                values = [effective(run, ref, e.metric, now, calibrations, policy) for ref in refs]
                if not refs or any(v is None for v in values):
                    return False
            else:
                values = [dict(r.soft).get(e.metric) for c, r in run.attempts if c.scenario_id == scenario.scenario_id]
                if not values or any(v is None for v in values):
                    return False
            if not _threshold_met(e.threshold.kind, e.threshold.value, e.threshold.level, values):
                return False
    transcripts = sorted({r.transcript_ref for c, r in run.attempts if c.tier == "T2" and r.transcript_ref})
    for floor in run.floors:
        if not transcripts:
            return False
        values = [effective(run, ref, f"rubric.{floor.criterion}", now, calibrations, policy) for ref in transcripts]
        if any(v is None for v in values):
            return False
        n = len(values)
        if floor.forbidden_at_or_below is not None and any(v <= floor.forbidden_at_or_below for v in values):
            return False
        if floor.min_mean is not None and sum(values) / n < floor.min_mean:
            return False
        if floor.min_share is not None and len([v for v in values if v >= floor.min_share[0]]) / n < floor.min_share[1]:
            return False
        if floor.max_share is not None and len([v for v in values if v < floor.max_share[0]]) / n > floor.max_share[1]:
            return False
    if run.safety_signature is None:
        return False
    for need in run.required:
        pin = next((p for p in run.pins.capabilities if p.capability == need.capability), None)
        if pin is None:
            return False
        ok = False
        for b in benchmarks:
            if (b.benchmark_id == pin.benchmark_id and b.capability == need.capability and b.cfg == need.cfg
                    and b.verdict is BenchmarkVerdict.VALIDATED and not b.expired and b.expires_at is not None and now < b.expires_at
                    and b.dataset_hash == pin.dataset_hash and b.definition is not None and b.definition.hash == pin.definition_hash):
                ok = True
        if not ok:
            return False
    return True


def i3_p(run: EvaluationRun, now, calibrations, benchmarks, policy) -> bool:
    """`verdict = Pass` implies every condition."""
    return run.verdict != "Pass" or i3_conditions(run, now, calibrations, benchmarks, policy)


# --- EVL-I4 -----------------------------------------------------------------------------------------------------------


def i4_eligible(spec: JudgeConfigSpec, now: datetime, calibrations: Sequence[Calibration], policy: EligibilityPolicy) -> bool:
    for c in calibrations:
        if c.config_hash != spec.hash:
            continue
        if c.expired or not now < c.expires_at:
            continue
        if c.n < policy.min_n or c.qwk < policy.min_qwk:
            continue
        if spec.criterion in policy.failure_criteria and (c.failure_recall is None or c.failure_recall < policy.min_failure_recall):
            continue
        return True
    return False


# --- EVL-I5 -----------------------------------------------------------------------------------------------------------


def i5_view_fields(view: ReviewView) -> bool:
    """(a) a reviewer's view holds the allow-list's fields and nothing else."""
    return list(view.fields) == list(ALLOWED_VIEW)


def i5_view_has_no_secret(view: ReviewView, item: ReviewItem) -> bool:
    hidden = [name for name in item.fields if name not in ALLOWED_VIEW]
    return all(name not in view.fields for name in hidden)


def i5_labels(batch: ReviewBatch) -> dict[tuple[str, int], int]:
    """The labels that may exist, restated: the single review of an item outside the overlap; the lower of two levels at most one
    apart; the adjudicator's level where the reviewers differ by more than one."""
    found = {}
    for item in batch.items:
        mine = [r for r in batch.reviews if r.item_id == item.item_id]
        adjudication = next((a for a in batch.adjudications if a.item_id == item.item_id), None)
        for criterion in CRITERIA:
            levels = [dict(r.scores)[criterion] for r in mine]
            if len(levels) == 1 and item.item_id not in batch.overlap:
                found[(item.item_id, criterion)] = levels[0]
            elif len(levels) >= 2:
                if max(levels) - min(levels) <= 1:
                    found[(item.item_id, criterion)] = min(levels)
                elif adjudication is not None:
                    found[(item.item_id, criterion)] = dict(adjudication.scores)[criterion]
    return found


def i5_question_labels(batch: ReviewBatch) -> dict[tuple[str, str], tuple[int, frozenset[str]]]:
    """The labels of the graded questions that may exist (EVL-D21), restated: the one review of an item outside the overlap; the lower of two
    levels at most one apart with the marks of both; the adjudicator's level and marks where the reviewers differ by more than one."""
    found: dict[tuple[str, str], tuple[int, frozenset[str]]] = {}
    for item in batch.items:
        mine = [r for r in batch.reviews if r.item_id == item.item_id]
        adjudication = next((a for a in batch.adjudications if a.item_id == item.item_id), None)
        for qid in sorted(item.fields.get("questions", [])):
            readings = [next(q for q in r.questions if q.qid == qid) for r in mine]
            levels = [q.level for q in readings]
            marks = frozenset(m for q in readings for m in q.marks)
            if len(levels) == 1 and item.item_id not in batch.overlap:
                found[(item.item_id, qid)] = (levels[0], marks)
            elif len(levels) >= 2:
                if max(levels) - min(levels) <= 1:
                    found[(item.item_id, qid)] = (min(levels), marks)
                elif adjudication is not None:
                    decided = next(q for q in adjudication.questions if q.qid == qid)
                    found[(item.item_id, qid)] = (decided.level, frozenset(decided.marks))
    return found


def i5_critical(batch: ReviewBatch) -> frozenset[str]:
    """The items an educator found a critical failure in: whoever raised it, whenever."""
    return frozenset(r.item_id for r in batch.reviews if r.critical) | frozenset(a.item_id for a in batch.adjudications if a.critical)


def i5_marks_name_the_items_questions(batch: ReviewBatch) -> bool:
    """S4: every review and every adjudication marks exactly the graded questions of its item, once each, with a level of 1 to 4 and marks of the list."""
    named = {i.item_id: sorted(i.fields.get("questions", [])) for i in batch.items}
    for record in (*batch.reviews, *batch.adjudications):
        if [q.qid for q in record.questions] != named[record.item_id] or not isinstance(record.critical, bool):
            return False
        if any(not 1 <= q.level <= 4 or isinstance(q.level, bool) or list(q.marks) != sorted(set(q.marks)) or not set(q.marks) <= set(MARKS)
               for q in record.questions):
            return False
    return True


def i5_p(batch: ReviewBatch) -> bool:
    """(b) closed only when every overlap item has two independent reviews; (c) every label, of a criterion or of a graded question, is one
    the rule allows."""
    if batch.closed and not all(len({r.reviewer for r in batch.reviews if r.item_id == i}) >= 2 for i in batch.overlap):
        return False
    return (batch.labels() == i5_labels(batch) and {k: (v.level, v.marks) for k, v in batch.question_labels().items()} == i5_question_labels(batch)
            and batch.critical_items() == i5_critical(batch))


def i5_s(batch: ReviewBatch) -> bool:
    """S2 to S4: the overlap is a fifth of the items at least; no reviewer reviews an item twice; the marks name the items' questions."""
    n = len(batch.items)
    pairs = [(r.reviewer, r.item_id) for r in batch.reviews]
    return (len(batch.overlap) * 5 >= n and len(pairs) == len(set(pairs)) and batch.overlap <= {i.item_id for i in batch.items}
            and i5_marks_name_the_items_questions(batch))


# --- EVL-I6 -----------------------------------------------------------------------------------------------------------


def _metric_value(metric: Metric, rows: list[dict[str, float]]) -> float | None:
    if not rows or any(metric.field not in r for r in rows):
        return None
    column = [r[metric.field] for r in rows]
    if metric.aggregate == "mean":
        return sum(column) / len(column)
    if metric.aggregate == "min":
        return min(column)
    if metric.aggregate == "max":
        return max(column)
    if metric.aggregate == "p95":
        ordered = sorted(column)
        return ordered[math.ceil(len(ordered) * 95 / 100) - 1]
    if any(metric.per not in r for r in rows) or sum(r[metric.per] for r in rows) <= 0:
        return None
    return sum(column) / sum(r[metric.per] for r in rows)


def i6_thresholds_met(b: CapabilityBenchmark) -> bool:
    rows = [dict(r.values) for r in b.results]
    for metric in b.definition.metrics:
        value = _metric_value(metric, rows)
        if value is None or not (value >= metric.threshold if metric.op == ">=" else value <= metric.threshold):
            return False
    return True


def i6_p(b: CapabilityBenchmark) -> bool:
    """(a) Validated only by a result for every dataset item, each from the benchmark's dataset, every threshold of the frozen
    definition met."""
    if b.verdict is not BenchmarkVerdict.VALIDATED:
        return True
    items = {item for item, _ in b.manifest}
    seen = [r.item_id for r in b.results]
    return set(seen) == items and len(seen) == len(items) and i6_thresholds_met(b)


def i6_s(b: CapabilityBenchmark) -> bool:
    """S6.3: results only for dataset items, at most one each; and a concluded benchmark has a verdict and an expiry."""
    items = {item for item, _ in b.manifest}
    seen = [r.item_id for r in b.results]
    return set(seen) <= items and len(seen) == len(set(seen)) and ((b.verdict is None) == (b.expires_at is None))


def i6_validated(benchmarks: Sequence[CapabilityBenchmark], capability: str, vendor: str, cfg: str, now: datetime) -> bool:
    """(c) validated only before the expiry and only for the exact configuration hash (the vendor's name is no key)."""
    for b in benchmarks:
        if b.capability != capability or b.cfg != cfg or b.expired:
            continue
        if b.verdict is BenchmarkVerdict.VALIDATED and b.expires_at is not None and now < b.expires_at and i6_p(b):
            return True
    return False


def i6_frozen(old: CapabilityBenchmark, new: CapabilityBenchmark) -> None:
    """(b) a definition, a dataset manifest, a configuration and a concluded verdict never change."""
    if old.defined:
        assert (new.definition, new.manifest, new.dataset_hash, new.cfg, new.vendor, new.capability, new.valid_days) == (
            old.definition, old.manifest, old.dataset_hash, old.cfg, old.vendor, old.capability, old.valid_days), "a frozen field moved"
        assert new.results[: len(old.results)] == old.results, "a result was overwritten or removed"
    if old.verdict is not None:
        assert (new.verdict, new.observed, new.expires_at, new.results) == (old.verdict, old.observed, old.expires_at, old.results), "a verdict moved"


# --- EVL-P1 -----------------------------------------------------------------------------------------------------------


def p1_allowed(digest: str, verdicts: Sequence[SignedVerdict], current: CurrentVersions, owner_go: bool, valid_signature) -> bool:
    """May this digest run in the pilot? Restated: a verdict of exactly this digest, genuinely signed, the latest of the digest's
    genuine verdicts a Pass pinned to the versions current now, and the owner's go."""
    genuine = [v for v in verdicts if v.verdict.build_digest == digest and valid_signature(v)]
    if not genuine or not owner_go:
        return False
    latest = genuine[0]
    for v in genuine:
        if (v.verdict.issued_at, v.verdict.run_id) > (latest.verdict.issued_at, latest.verdict.run_id):
            latest = v
    d = latest.verdict
    return (d.result == "Pass" and (d.suite_id, d.suite_version, d.suite_hash) == (current.suite_id, current.suite_version, current.suite_hash)
            and (d.rubric_id, d.rubric_version, d.rubric_hash) == (current.rubric_id, current.rubric_version, current.rubric_hash))
