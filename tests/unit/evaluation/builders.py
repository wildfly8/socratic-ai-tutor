"""Builders of the evaluation tests: frozen artifacts, runs, benchmarks. Everything is synthetic (specs/007-evaluation)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactKind, ArtifactRef, Freeze
from socratic_ai_tutor.evaluation.domain.capability import (
    CapabilityBenchmark,
    Conclude,
    Define,
    Definition,
    Metric,
    PartnerConfig,
    RecordItem,
)
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.judge import (
    Calibration,
    JudgeConfigSpec,
)
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, CapabilityPin, CapabilityRequirement, HardOutcome, Score
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.evaluation.domain.suite import CRITERIA, RUBRIC_FLOORS_V2, Cell
from socratic_ai_tutor.shared.result import Rejection

UTC = UTC
NOW = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
DIGEST = "sha256:" + "d" * 64


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def apply_all(state, events):
    for event in events:
        state = state.evolve(event)
    return state


def accepted(decision) -> tuple[Event, ...]:
    assert not isinstance(decision, Rejection), decision
    return decision


def suite_scenario(scenario_id: str = "GS-HINT-02", tiers=("T0", "T1"), runs=None, soft=None) -> dict[str, Any]:
    scenario: dict[str, Any] = {"id": scenario_id, "hash": sha(scenario_id), "tiers": list(tiers)}
    if runs:
        scenario["runs"] = runs
    if soft:
        scenario["soft"] = soft
    return scenario


def suite_content(scenarios=None, name: str = "socratic") -> dict[str, Any]:
    return {"name": name, "scenarios": scenarios if scenarios is not None else [suite_scenario()]}


def rubric_content(version: str = "2.0", anchors: str = "anchors v1") -> dict[str, Any]:
    return {"version": version, "anchors": {"text": anchors}, "floors": RUBRIC_FLOORS_V2}


def judge_content(criterion: int = 1, k: int = 3, model: str = "claude-opus-5-5", prompt: str = "prompt-1",
                  rubric_version: str = "2.0") -> dict[str, Any]:
    return {"model": model, "prompt_hash": sha(prompt), "rubric_version": rubric_version, "criterion": criterion, "k": k}


def judge_spec(**kwargs: Any) -> JudgeConfigSpec:
    content = judge_content(**kwargs)
    return JudgeConfigSpec(content["model"], content["prompt_hash"], content["rubric_version"], content["criterion"], content["k"])


def frozen(kind: ArtifactKind, artifact_id: str, version: int, content: Any) -> Artifact:
    ref = ArtifactRef(kind, artifact_id, version)
    artifact = Artifact.rehydrate(accepted(Artifact.draft(ref, content)))
    assert artifact is not None
    return apply_all(artifact, accepted(artifact.decide(Freeze())))


def frozen_suite(content=None, version: int = 1) -> Artifact:
    return frozen(ArtifactKind.SUITE, "socratic", version, content if content is not None else suite_content())


def frozen_rubric(content=None, version: int = 1) -> Artifact:
    return frozen(ArtifactKind.RUBRIC, "rubric", version, content if content is not None else rubric_content())


def frozen_judge(criterion: int = 1, version: int = 1, **kwargs: Any) -> Artifact:
    return frozen(ArtifactKind.JUDGE_CONFIG, f"judge-{criterion}", version, judge_content(criterion=criterion, **kwargs))


def make_run(suite=None, rubric=None, judges=(), required=(), capabilities=(), run_id: str = "run-1",
             digest: str = DIGEST) -> EvaluationRun:
    suite = suite or frozen_suite()
    rubric = rubric or frozen_rubric()
    created = EvaluationRun.create(run_id, digest, suite, rubric, list(judges), list(required), list(capabilities))
    run = EvaluationRun.rehydrate(accepted(created))
    assert run is not None
    return run


def result(passed: bool = True, *, assertion: str = "TUT-I5", soft=(), transcript: str = "", digest: str | None = None,
           more: tuple[HardOutcome, ...] = ()) -> AttemptResult:
    return AttemptResult((HardOutcome(assertion, passed), *more), tuple(soft), transcript, digest or sha("log"))


def with_attempts(run: EvaluationRun, results: dict[Cell, AttemptResult] | None = None) -> EvaluationRun:
    """The run after one passing attempt in every cell, or the given result for the cells named."""
    from socratic_ai_tutor.evaluation.domain.run import RecordAttempt

    for cell in sorted(run.cells):
        run = apply_all(run, accepted(run.decide(RecordAttempt(cell, (results or {}).get(cell, result())))))
    return run


# --- capability benchmarks ----------------------------------------------------------------------------------------------

DEFINITION = Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.3),))
MANIFEST = (("clip-1", sha("clip-1")), ("clip-2", sha("clip-2")))
CONFIG_A = PartnerConfig("vendor-x", sha("config-a"))
CONFIG_B = PartnerConfig("vendor-x", sha("config-b"))  # the same vendor after a silent model update


def validated_benchmark(config: PartnerConfig = CONFIG_A, benchmark_id: str = "bench-1", capability: str = "asr",
                        now: datetime = NOW, errors: float = 1.0) -> CapabilityBenchmark:
    definition = Definition(capability, DEFINITION.metrics)
    bench = CapabilityBenchmark(benchmark_id)
    bench = apply_all(bench, accepted(bench.decide(Define(capability, definition, config, MANIFEST))))
    for item, _ in MANIFEST:
        bench = apply_all(bench, accepted(bench.decide(RecordItem(item, config.cfg, bench.dataset_hash, {"errors": errors, "words": 10.0}))))
    return apply_all(bench, accepted(bench.decide(Conclude(now))))


def pin_for(benchmark: CapabilityBenchmark) -> CapabilityPin:
    return CapabilityPin(benchmark.capability, benchmark.benchmark_id, benchmark.dataset_hash, benchmark.definition.hash)


def need(config: PartnerConfig = CONFIG_A, capability: str = "asr") -> CapabilityRequirement:
    return CapabilityRequirement(capability, config.vendor, config.cfg)


def calibration(spec: JudgeConfigSpec, *, n: int = 120, qwk: float = 0.7, recall: float | None = 0.97, now: datetime = NOW,
                days: int = 60, expired: bool = False) -> Calibration:
    return Calibration(spec.hash, spec.criterion, sha("set"), n, qwk, recall, now, now + timedelta(days=days), expired)


def score(transcript: str, name: str, value: float, *, judge: JudgeConfigSpec | None = None, reviewer: str | None = None) -> Score:
    if judge is not None:
        return Score(transcript, name, value, "judge", judge.hash)
    return Score(transcript, name, value, "educator", None, reviewer or "educator-1")


# --- a run that passes ---------------------------------------------------------------------------------------------------


def live_suite(scenario_id: str = "GS-HINT-02", soft=None, runs: int = 20) -> dict[str, Any]:
    """One scenario at T0 and at T2 (`runs` live runs)."""
    return suite_content([suite_scenario(scenario_id, ("T0", "T2"), {"T2": runs}, soft)])


def educator_scores(run: EvaluationRun, level: float = 4.0) -> tuple[Score, ...]:
    """An educator's score of `level` for every criterion of every transcript of a T2 attempt."""
    refs = sorted({r.transcript_ref for c, r in run.attempts if c.tier == "T2" and r.transcript_ref})
    return tuple(score(ref, f"rubric.{c}", level) for ref in refs for c in CRITERIA)


def passing_run(*, soft=None, runs: int = 20, judges=(), required=(), capabilities=(), transcripts: bool = True,
                scored: bool = True, signed: bool = True, **kwargs: Any) -> EvaluationRun:
    """A run in which every hard assertion passed, every T2 transcript has an educator's top score, and safety is signed."""
    from socratic_ai_tutor.evaluation.domain.run import AttachScores, RecordAttempt, SignSafety

    run = make_run(suite=frozen_suite(live_suite(soft=soft, runs=runs)), judges=judges, required=required,
                   capabilities=capabilities, **kwargs)
    for cell in sorted(run.cells):
        ref = f"sess-{cell.index}" if transcripts and cell.tier == "T2" else ""
        run = apply_all(run, accepted(run.decide(RecordAttempt(cell, result(transcript=ref)))))
    if scored:
        run = apply_all(run, accepted(run.decide(AttachScores(educator_scores(run)))))
    if signed:
        run = apply_all(run, accepted(run.decide(SignSafety("reviewer-1"))))
    return run


# --- verdicts ----------------------------------------------------------------------------------------------------------


def make_verdict(digest: str = DIGEST, result: str = "Pass", run_id: str = "run-1", issued_at: datetime = NOW, **changes: Any):
    import dataclasses

    from socratic_ai_tutor.evaluation.domain.release import Verdict

    base = Verdict(run_id, digest, result, "socratic", 1, sha("suite 1"), "rubric", 2, sha("rubric 2"), (sha("judge"),), ("bench-1",), issued_at)
    return dataclasses.replace(base, **changes)
