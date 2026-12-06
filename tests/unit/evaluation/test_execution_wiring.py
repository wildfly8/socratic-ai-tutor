"""How the execution of a run is wired (specs/007-evaluation FR-EVL-3, EVL-I2): which run index and tier each attempt is played with, how many
at a time when the caller says nothing, the time each attempt and each score is recorded at."""

from __future__ import annotations

import asyncio
from typing import Any

from socratic_ai_tutor.evaluation.application.execution import Execution, JudgingReport, PinnedScenario, Tools, execute_run, judge_run
from socratic_ai_tutor.evaluation.application.judging import JudgeRunner
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.evaluation.application.runs import create_run, draft_artifact, record_attempt
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.result import Rejection
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness
from tests.unit.evaluation.builders import DIGEST, result, rubric_content, sha
from tests.unit.evaluation.test_execution import (
    FOUND,
    MODEL,
    NOW,
    PROMPT,
    RUBRIC_REF,
    SUITE_REF,
    ManualClock,
    ScriptedLearner,
    SequentialIds,
    Transcripts,
    judge_content,
    run_,
    spec,
)
from tests.unit.evaluation.test_service_times import TimedStore, hours

ID = "GS-HINT-01"
ONE = {ID: PinnedScenario(FOUND[ID].scenario, FOUND[ID].hash)}


def several_runs() -> dict[str, Any]:
    """One scenario, twice at T0 and three times at T1."""
    return {"name": "mini", "scenarios": [{"id": ID, "hash": FOUND[ID].hash, "tiers": ["T0", "T1"], "runs": {"T0": 2, "T1": 3}}]}


class Observing(ReferenceHarness):
    """The reference harness that remembers what each lesson was opened with and how many were being opened at once."""

    def __init__(self) -> None:
        super().__init__()
        self.opened: list[tuple[str, str, int]] = []
        self.live = self.peak = 0

    async def open(self, spec: Any) -> Any:
        self.opened.append((spec.scenario_id, spec.tier, spec.index))
        self.live += 1
        self.peak = max(self.peak, self.live)
        await asyncio.sleep(0.01)  # a lesson takes a moment: whatever may start meanwhile does
        self.live -= 1
        return await super().open(spec)


def observed_run(*args: Any) -> tuple[Observing, TimedStore, Execution | Rejection]:
    harness, store = Observing(), TimedStore()
    run_(draft_artifact(store, SUITE_REF, several_runs(), NOW))
    run_(draft_artifact(store, RUBRIC_REF, rubric_content(), NOW))
    assert not isinstance(run_(create_run(store, "run-1", DIGEST, SUITE_REF, RUBRIC_REF, [], NOW)), Rejection)
    mark = len(store.stamps)
    tool = Tools(harness, LIBRARY, ScriptedLearner, ManualClock, lambda: SequentialIds("id"))
    done = run_(execute_run(store, "run-1", ONE, tool, ("T0", "T1"), lambda: hours(9), *args))
    store.stamps = store.stamps[mark:]
    return harness, store, done


def test_every_attempt_is_played_with_the_tier_and_the_run_index_of_its_cell_and_recorded_at_the_time_the_caller_gives() -> None:
    harness, store, done = observed_run()
    assert isinstance(done, Execution) and done.refused == ()
    assert done.executed == (Cell(ID, "T0", 0), Cell(ID, "T0", 1), Cell(ID, "T1", 0), Cell(ID, "T1", 1), Cell(ID, "T1", 2))
    assert sorted(harness.opened) == [(ID, "T0", 0), (ID, "T0", 1), (ID, "T1", 0), (ID, "T1", 1), (ID, "T1", 2)]
    assert store.stamps and [at for _, _, at in store.stamps] == [hours(9)] * 5 and {kind for kind, _, _ in store.stamps} == {"run"}


def test_without_a_word_on_it_the_attempts_are_played_one_at_a_time_and_with_one_they_are_played_that_many_side_by_side() -> None:
    assert observed_run()[0].peak == 1
    assert observed_run(1)[0].peak == 1
    assert observed_run(2)[0].peak == 2
    assert observed_run(3)[0].peak == 3
    assert observed_run(5)[0].peak == 5


class Counting:
    """A model that scores 3 and remembers how many of its calls were running at once."""

    def __init__(self) -> None:
        self.live = self.peak = 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.live += 1
        self.peak = max(self.peak, self.live)
        await asyncio.sleep(0.01)
        self.live -= 1
        return ModelReply({"score": 3, "evidence_turn_ids": ["T1"], "rationale": "r"}, MODEL)


def judged(*args: Any) -> tuple[Counting, TimedStore]:
    """The 20 transcripts of a T2 scenario, judged by one pinned judge in a store that remembers the times, and what judging did."""
    store, judge = TimedStore(), ArtifactRef(ArtifactKind.JUDGE_CONFIG, "judge-0", 1)
    suite = {"name": "live", "scenarios": [{"id": "GS-HINT-02", "hash": sha("GS-HINT-02"), "tiers": ["T2"], "runs": {"T2": 20}}]}
    for ref, content in ((SUITE_REF, suite), (RUBRIC_REF, rubric_content()), (judge, judge_content(PROMPT))):
        run_(draft_artifact(store, ref, content, NOW))
    assert not isinstance(run_(create_run(store, "run-1", DIGEST, SUITE_REF, RUBRIC_REF, [judge], NOW)), Rejection)
    for n in range(20):
        recorded = run_(record_attempt(store, "run-1", Cell("GS-HINT-02", "T2", n), result(transcript=f"s-{n:02d}", digest=sha(f"log-{n}")), NOW))
        assert not isinstance(recorded, Rejection)
    model, mark = Counting(), len(store.stamps)
    report = run_(judge_run(store, "run-1", [JudgeRunner(model, spec(PROMPT), PROMPT)], Transcripts(), hours(2), *args))
    assert isinstance(report, JudgingReport) and report.scored == 20
    store.stamps = store.stamps[mark:]
    return model, store


def test_without_a_word_on_it_a_judge_asks_four_at_a_time_and_scores_are_attached_at_the_time_the_caller_gives() -> None:
    model, store = judged()
    assert model.peak == 4
    assert [(kind, at) for kind, _, at in store.stamps] == [("run", hours(2))]  # one attachment of every score
    assert judged(1)[0].peak == 1 and judged(2)[0].peak == 2 and judged(7)[0].peak == 7
