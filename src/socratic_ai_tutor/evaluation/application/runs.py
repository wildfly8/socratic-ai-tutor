"""The use cases of artifacts and runs over the event store (specs/007-evaluation EVL-I1, EVL-I2, EVL-I3).

`create_run` is where "the first run that references a version freezes it" happens (invariants.md): each pinned version is frozen
(an idempotent command of its own aggregate), then read back frozen, and only then handed to `EvaluationRun.create`, which refuses
anything that is not frozen. Reading before freezing would pin a copy that the freeze then outdates (the race of EVL-I1 `mu-2`).
`issue_verdict` gathers the evidence `gate` reads (the calibrations of the pinned judge configurations, the pinned benchmarks) and
lets the aggregate decide.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactRef, Edit, Freeze
from socratic_ai_tutor.evaluation.domain.capability import CapabilityBenchmark
from socratic_ai_tutor.evaluation.domain.judge import DEFAULT_POLICY, Calibration, CalibrationLog, EligibilityPolicy
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, CapabilityPin, CapabilityRequirement, Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun, IssueVerdict, RecordAttempt, SignSafety
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.result import Rejection

from .ports import EventStore, StreamId
from .streams import create_stream, run_command


def artifact_stream(ref: ArtifactRef) -> StreamId:
    return StreamId("artifact", ref.stream_id)


async def load_artifact(store: EventStore, ref: ArtifactRef) -> Artifact | None:
    events, _ = await store.load(artifact_stream(ref))
    return Artifact.rehydrate(events)


async def draft_artifact(store: EventStore, ref: ArtifactRef, content: Any, at: datetime) -> Artifact | Rejection:
    decision = Artifact.draft(ref, content)
    if isinstance(decision, Rejection):
        return decision
    created = await create_stream(store, artifact_stream(ref), decision, at)
    return created if isinstance(created, Rejection) else Artifact.rehydrate(created)  # type: ignore[return-value]


async def edit_artifact(store: EventStore, ref: ArtifactRef, content: Any, at: datetime) -> Artifact | Rejection:
    done = await run_command(store, artifact_stream(ref), Artifact.rehydrate, lambda a: a.decide(Edit(content)), at)
    return done if isinstance(done, Rejection) else await _current(store, ref)


async def freeze_artifact(store: EventStore, ref: ArtifactRef, at: datetime) -> Artifact | Rejection:
    done = await run_command(store, artifact_stream(ref), Artifact.rehydrate, lambda a: a.decide(Freeze()), at)
    return done if isinstance(done, Rejection) else await _current(store, ref)


async def fork_artifact(store: EventStore, ref: ArtifactRef, version: int, at: datetime) -> Artifact | Rejection:
    source = await load_artifact(store, ref)
    if source is None:
        return Rejection("unknown_stream", "there is no such stream")
    decision = source.fork(version)
    if isinstance(decision, Rejection):
        return decision
    created = await create_stream(store, artifact_stream(ArtifactRef(ref.kind, ref.artifact_id, version)), decision, at)
    return created if isinstance(created, Rejection) else Artifact.rehydrate(created)  # type: ignore[return-value]


async def _current(store: EventStore, ref: ArtifactRef) -> Artifact:
    artifact = await load_artifact(store, ref)
    assert artifact is not None
    return artifact


# --- runs -------------------------------------------------------------------------------------------------------------


def run_stream(run_id: str) -> StreamId:
    return StreamId("run", run_id)


async def load_run(store: EventStore, run_id: str) -> EvaluationRun | None:
    events, _ = await store.load(run_stream(run_id))
    return EvaluationRun.rehydrate(events)


async def create_run(store: EventStore, run_id: str, build_digest: str, suite: ArtifactRef, rubric: ArtifactRef,
                     judges: Sequence[ArtifactRef], at: datetime, required: Sequence[CapabilityRequirement] = (),
                     capabilities: Sequence[CapabilityPin] = ()) -> EvaluationRun | Rejection:
    refs = [suite, rubric, *judges]
    for ref in refs:  # the first run that references a version freezes it
        frozen = await freeze_artifact(store, ref, at)
        if isinstance(frozen, Rejection):
            return frozen
    artifacts = [await _current(store, ref) for ref in refs]
    decision = EvaluationRun.create(run_id, build_digest, artifacts[0], artifacts[1], artifacts[2:], required, capabilities)
    if isinstance(decision, Rejection):
        return decision
    created = await create_stream(store, run_stream(run_id), decision, at)
    return created if isinstance(created, Rejection) else EvaluationRun.rehydrate(created)  # type: ignore[return-value]


async def _run_command(store: EventStore, run_id: str, command: Any, at: datetime) -> EvaluationRun | Rejection:
    done = await run_command(store, run_stream(run_id), EvaluationRun.rehydrate, lambda run: run.decide(command), at)
    if isinstance(done, Rejection):
        return done
    run = await load_run(store, run_id)
    assert run is not None
    return run


async def record_attempt(store: EventStore, run_id: str, cell: Cell, result: AttemptResult, at: datetime) -> EvaluationRun | Rejection:
    return await _run_command(store, run_id, RecordAttempt(cell, result), at)


async def attach_scores(store: EventStore, run_id: str, scores: Sequence[Score], at: datetime) -> EvaluationRun | Rejection:
    return await _run_command(store, run_id, AttachScores(tuple(scores)), at)


async def sign_safety(store: EventStore, run_id: str, reviewer: str, at: datetime) -> EvaluationRun | Rejection:
    return await _run_command(store, run_id, SignSafety(reviewer), at)


async def load_calibrations(store: EventStore, run: EvaluationRun) -> tuple[Calibration, ...]:
    found: list[Calibration] = []
    for judge in run.judges:
        events, _ = await store.load(StreamId("calibration", judge.hash))
        found.extend(CalibrationLog.rehydrate(judge.hash, events).entries)
    return tuple(found)


async def load_benchmarks(store: EventStore, run: EvaluationRun) -> tuple[CapabilityBenchmark, ...]:
    found = []
    for pin in run.pins.capabilities:
        events, _ = await store.load(StreamId("benchmark", pin.benchmark_id))
        found.append(CapabilityBenchmark.rehydrate(pin.benchmark_id, events))
    return tuple(found)


async def issue_verdict(store: EventStore, run_id: str, now: datetime,
                        policy: EligibilityPolicy = DEFAULT_POLICY) -> EvaluationRun | Rejection:
    """Decide the run's verdict from the evidence as it stands at `now`; a second call, or a lost race, is refused."""
    run = await load_run(store, run_id)
    if run is None:
        return Rejection("unknown_stream", "there is no such stream")
    evidence = IssueVerdict(now, await load_calibrations(store, run), await load_benchmarks(store, run), policy)
    return await _run_command(store, run_id, evidence, now)
