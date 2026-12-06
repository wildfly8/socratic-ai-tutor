"""Helpers of the release-pipeline integration tests: a migrated database with the stores over it, and runs of the golden scenarios on the
reference harness (T0 and T1) or recorded T2 attempts with transcripts, all through the real use cases and PostgreSQL."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

from socratic_ai_tutor.evaluation.adapters.pg_evaluation import PgEventStore
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.execution import PinnedScenario, Tools, execute_run
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runs import (
    attach_scores,
    create_run,
    draft_artifact,
    record_attempt,
    sign_safety,
)
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.results import CapabilityPin, CapabilityRequirement, Score
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.result import Rejection
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness
from tests.integration.evaluation.test_pg_store import World
from tests.unit.evaluation.builders import DIGEST, NOW, result, rubric_content, sha

SCENARIOS = Path(__file__).resolve().parents[2] / "golden" / "scenarios"
FOUND, _ = load_scenarios(SCENARIOS)
LATER = NOW + timedelta(days=1)
RUBRIC = ArtifactRef(ArtifactKind.RUBRIC, "rubric", 1)
LIVE = ArtifactRef(ArtifactKind.SUITE, "live", 1)
DETERMINISTIC = ArtifactRef(ArtifactKind.SUITE, "deterministic", 1)


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def tools() -> Tools:
    return Tools(ReferenceHarness(), LIBRARY, ScriptedLearner, ManualClock, lambda: SequentialIds("id"))


def deterministic_suite(ids: Sequence[str]) -> dict[str, Any]:
    """A suite of golden scenarios at T0 and T1, with the hashes their files have."""
    return {"name": "deterministic", "scenarios": [
        {"id": i, "hash": FOUND[i].hash, "tiers": [t for t in ("T0", "T1") if t in FOUND[i].scenario.tiers]} for i in ids]}


def live_suite() -> dict[str, Any]:
    return {"name": "live", "scenarios": [{"id": "GS-HINT-02", "hash": sha("GS-HINT-02"), "tiers": ["T2"], "runs": {"T2": 20}}]}


def pinned(ids: Sequence[str]) -> dict[str, PinnedScenario]:
    return {i: PinnedScenario(FOUND[i].scenario, FOUND[i].hash) for i in ids}


async def draft(store: PgEventStore, ref: ArtifactRef, content: dict[str, Any]) -> None:
    """Draft a version, unless a test already did (a second run over the same suite and rubric)."""
    drafted = await draft_artifact(store, ref, content, NOW)
    assert not isinstance(drafted, Rejection) or drafted.code == "exists", drafted


async def play_deterministic(world: World, ids: Sequence[str], run_id: str = "run-1", digest: str = DIGEST) -> EvaluationRun:
    """Draft the suite of the scenarios and the rubric, create the run on PostgreSQL and play every T0 and T1 cell with the real runner."""
    await draft(world.events, DETERMINISTIC, deterministic_suite(ids))
    await draft(world.events, RUBRIC, rubric_content())
    created = await create_run(world.events, run_id, digest, DETERMINISTIC, RUBRIC, [], NOW)
    assert not isinstance(created, Rejection), created
    done = await execute_run(world.events, run_id, pinned(ids), tools(), ("T0", "T1"), lambda: NOW, concurrency=3)
    assert not isinstance(done, Rejection) and done.refused == (), done
    from socratic_ai_tutor.evaluation.application.runs import load_run
    loaded = await load_run(world.events, run_id)
    assert loaded is not None
    return loaded


async def t2_run(world: World, run_id: str = "run-1", digest: str = DIGEST, judges: Sequence[ArtifactRef] = (),
                 required: Sequence[CapabilityRequirement] = (), capabilities: Sequence[CapabilityPin] = (), educators: bool = True,
                 signed: bool = True, suite_content: dict[str, Any] | None = None) -> None:
    """A run with 20 recorded T2 attempts that have transcripts `t2-00` to `t2-19`; the educators scored every criterion 4 if `educators`."""
    await draft(world.events, LIVE, suite_content or live_suite())
    await draft(world.events, RUBRIC, rubric_content())
    created = await create_run(world.events, run_id, digest, LIVE, RUBRIC, judges, NOW, required, capabilities)
    assert not isinstance(created, Rejection), created
    for n in range(20):
        recorded = await record_attempt(world.events, run_id, Cell("GS-HINT-02", "T2", n), result(transcript=f"t2-{n:02d}", digest=sha(f"log-{n}")), NOW)
        assert not isinstance(recorded, Rejection), recorded
    if educators:
        scores = [Score(f"t2-{n:02d}", f"rubric.{c}", 4.0, "educator", None, "educators:week-1") for n in range(20) for c in range(1, 7)]
        assert not isinstance(await attach_scores(world.events, run_id, scores, NOW), Rejection)
    if signed:
        assert not isinstance(await sign_safety(world.events, run_id, "safety-lead", NOW), Rejection)
