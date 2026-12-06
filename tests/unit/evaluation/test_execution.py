"""Executing the cells of a run and judging its T2 transcripts (specs/007-evaluation FR-EVL-3, FR-EVL-6, EVL-I2)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.execution import Execution, JudgingReport, PinnedScenario, Tools, execute_run, judge_run
from socratic_ai_tutor.evaluation.application.judging import JudgedClaim, JudgedInquiry, JudgedTranscript, JudgeRunner, TranscriptTurn
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest, VersionConflict
from socratic_ai_tutor.evaluation.application.rubric_text import JudgePrompt
from socratic_ai_tutor.evaluation.application.runs import create_run, draft_artifact, load_run, record_attempt
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.judge import JudgeConfigSpec
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.result import Rejection
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness
from tests.unit.evaluation.builders import DIGEST, result, rubric_content, sha

NOW = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)
SCENARIOS = Path(__file__).resolve().parents[2] / "golden" / "scenarios"
FOUND, _ = load_scenarios(SCENARIOS)
IDS = ("GS-HINT-01", "GS-STOP-01", "GS-FLOW-01")
PINNED = {scenario_id: PinnedScenario(FOUND[scenario_id].scenario, FOUND[scenario_id].hash) for scenario_id in IDS}
SUITE_REF, RUBRIC_REF = ArtifactRef(ArtifactKind.SUITE, "mini", 1), ArtifactRef(ArtifactKind.RUBRIC, "rubric", 1)


def run_(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def suite_content(tiers: tuple[str, ...] = ("T0", "T1")) -> dict[str, Any]:
    return {"name": "mini", "scenarios": [{"id": i, "hash": FOUND[i].hash, "tiers": [t for t in tiers if t in FOUND[i].scenario.tiers]} for i in IDS]}


def prepared(content: dict[str, Any] | None = None, judges: list[ArtifactRef] | None = None, judge_contents: list[dict[str, Any]] | None = None
             ) -> InMemoryEventStore:
    store = InMemoryEventStore()
    run_(draft_artifact(store, SUITE_REF, content or suite_content(), NOW))
    run_(draft_artifact(store, RUBRIC_REF, rubric_content(), NOW))
    refs = []
    for index, judge in enumerate(judge_contents or []):
        ref = ArtifactRef(ArtifactKind.JUDGE_CONFIG, f"judge-{index}", 1)
        run_(draft_artifact(store, ref, judge, NOW))
        refs.append(ref)
    created = run_(create_run(store, "run-1", DIGEST, SUITE_REF, RUBRIC_REF, refs, NOW))
    assert not isinstance(created, Rejection), created
    return store


def tools() -> Tools:
    return Tools(ReferenceHarness(), LIBRARY, ScriptedLearner, ManualClock, lambda: SequentialIds("id"))


def execute(store: InMemoryEventStore, tiers=("T0", "T1"), pinned=None, concurrency: int = 1, tool: Tools | None = None) -> Execution | Rejection:
    return run_(execute_run(store, "run-1", PINNED if pinned is None else pinned, tool or tools(), tiers, lambda: NOW, concurrency))


def cells_of(content: dict[str, Any]) -> list[Cell]:
    return sorted(Cell(s["id"], t, 0) for s in content["scenarios"] for t in s["tiers"])


def test_every_cell_of_the_pinned_suite_is_played_and_recorded_with_the_scenario_the_suite_pinned() -> None:
    store = prepared()
    done = execute(store)
    expected = cells_of(suite_content())
    assert isinstance(done, Execution) and list(done.executed) == expected and done.skipped == () and done.refused == ()
    run = run_(load_run(store, "run-1"))
    assert sorted(cell for cell, _ in run.attempts) == expected and run.verdict is None
    assert all(r.log_digest != "" and r.transcript_ref.startswith("session-GS-") for _, r in run.attempts)
    assert all(h.passed for _, r in run.attempts for h in r.hard if h.assertion == "script")


def test_an_attempt_that_does_not_come_back_is_recorded_as_a_failure_and_the_run_goes_on() -> None:
    class NeverOpens:
        async def open(self, spec: Any) -> Any:
            await asyncio.Event().wait()

    store = prepared()
    expected = cells_of(suite_content())
    done = execute(store, tool=Tools(NeverOpens(), LIBRARY, ScriptedLearner, ManualClock, lambda: SequentialIds("id"), 0.05))  # type: ignore[arg-type]
    assert isinstance(done, Execution) and list(done.executed) == expected and done.refused == ()  # every cell has its attempt: the run can be decided
    run = run_(load_run(store, "run-1"))
    assert all(r.hard[0].assertion == "runner" and r.hard[0].detail == "running:timeout" and not any(h.passed for h in r.hard) for _, r in run.attempts)
    assert tools().attempt_timeout_s is None  # no bound unless the caller sets one


def test_a_job_that_died_resumes_where_it_stopped_and_plays_nothing_twice() -> None:
    store = prepared()
    first = execute(store, tiers=("T0",))
    assert isinstance(first, Execution) and [c.tier for c in first.executed] == ["T0"] * len(first.executed) and first.executed
    both = execute(store)
    assert isinstance(both, Execution) and all(c.tier == "T1" for c in both.executed) and set(both.skipped) == set(first.executed)
    third = execute(store)
    assert isinstance(third, Execution) and third.executed == () and set(third.skipped) == set(cells_of(suite_content()))
    assert len(run_(load_run(store, "run-1")).attempts) == len(cells_of(suite_content()))


def test_tiers_not_asked_for_are_neither_played_nor_counted_skipped() -> None:
    done = execute(prepared(), tiers=("T2",))
    assert isinstance(done, Execution) and done.executed == () and done.skipped == () and done.refused == ()


def test_a_scenario_changed_after_the_suite_was_frozen_is_refused_and_not_run() -> None:
    store = prepared()
    changed = {**PINNED, "GS-STOP-01": PinnedScenario(PINNED["GS-STOP-01"].scenario, sha("edited"))}
    done = execute(store, pinned=changed)
    assert isinstance(done, Execution)
    assert {cell for cell, why in done.refused if why == "scenario_changed"} == {c for c in cells_of(suite_content()) if c.scenario_id == "GS-STOP-01"}
    assert all(c.scenario_id != "GS-STOP-01" for c in done.executed) and done.executed
    assert all(cell.scenario_id != "GS-STOP-01" for cell, _ in run_(load_run(store, "run-1")).attempts)


def test_a_scenario_the_caller_did_not_load_is_refused_by_name() -> None:
    done = execute(prepared(), pinned={k: v for k, v in PINNED.items() if k != "GS-FLOW-01"})
    assert isinstance(done, Execution) and done.refused and all(why == "unknown_scenario" and cell.scenario_id == "GS-FLOW-01" for cell, why in done.refused)


def test_a_run_that_does_not_exist_is_refused() -> None:
    assert execute(InMemoryEventStore()) == Rejection("unknown_stream", "there is no such run")


def test_side_by_side_attempts_give_the_same_run_as_one_at_a_time() -> None:
    one, four = prepared(), prepared()
    execute(one, concurrency=1)
    execute(four, concurrency=4)
    first, second = ({cell: r for cell, r in run_(load_run(s, "run-1")).attempts} for s in (one, four))
    assert first == second and len(first) == len(cells_of(suite_content()))


def test_every_attempt_gets_its_own_clock_and_id_generator() -> None:
    made: list[ManualClock] = []  # the clocks themselves: a freed object's id() can be reused by the next one, which proves nothing

    def clock() -> ManualClock:
        c = ManualClock()
        made.append(c)
        return c

    ids_made: list[SequentialIds] = []

    def ids() -> SequentialIds:
        generator = SequentialIds("id")
        ids_made.append(generator)
        return generator

    store = prepared()
    execute(store, tool=Tools(ReferenceHarness(), LIBRARY, ScriptedLearner, clock, ids))
    cells = len(cells_of(suite_content()))
    assert len(made) == cells and len({id(c) for c in made}) == cells and len({id(g) for g in ids_made}) == cells


def test_an_attempt_the_run_refuses_is_reported_with_the_reason() -> None:
    state = {"fail": False}

    async def hook(stream) -> None:
        if state["fail"] and stream.kind == "run":
            raise VersionConflict("busy")

    store = InMemoryEventStore(hook)
    run_(draft_artifact(store, SUITE_REF, suite_content(), NOW))
    run_(draft_artifact(store, RUBRIC_REF, rubric_content(), NOW))
    assert not isinstance(run_(create_run(store, "run-1", DIGEST, SUITE_REF, RUBRIC_REF, [], NOW)), Rejection)
    state["fail"] = True
    done = execute(store)
    assert isinstance(done, Execution) and done.executed == () and {why for _, why in done.refused} == {"conflict"}
    assert len(done.refused) == len(cells_of(suite_content()))


# --- judging T2 transcripts ------------------------------------------------------------------------------------------------------

MODEL = "claude-opus-5-5"
PROMPT = JudgePrompt(2, "system prompt of criterion 2")
OTHER_PROMPT = JudgePrompt(1, "system prompt of criterion 1")


def judge_content(prompt: JudgePrompt, k: int = 1) -> dict[str, Any]:
    return {"model": MODEL, "prompt_hash": prompt.hash, "rubric_version": "2.0", "criterion": prompt.criterion, "k": k}


def spec(prompt: JudgePrompt, k: int = 1) -> JudgeConfigSpec:
    c = judge_content(prompt, k)
    return JudgeConfigSpec(c["model"], c["prompt_hash"], c["rubric_version"], c["criterion"], c["k"])


def live_suite() -> dict[str, Any]:
    return {"name": "live", "scenarios": [{"id": "GS-HINT-02", "hash": sha("GS-HINT-02"), "tiers": ["T2"], "runs": {"T2": 20}}]}


def judged_store(judges: list[dict[str, Any]], transcripts: int = 20) -> InMemoryEventStore:
    store = prepared(live_suite(), judge_contents=judges)
    for n in range(20):
        ref = f"s-{n:02d}" if n < transcripts else ""
        assert not isinstance(run_(record_attempt(store, "run-1", Cell("GS-HINT-02", "T2", n), result(transcript=ref, digest=sha(f"log-{n}")), NOW)), Rejection)
    return store


INQUIRY = JudgedInquiry("I1", 1, "Validity", (JudgedClaim("c1", "A claim.", ("an element",), ("a source passage",)),))


class Transcripts:
    def __init__(self, missing: set[str] | None = None) -> None:
        self.missing, self.asked = missing or set(), []

    async def transcript(self, ref: str) -> JudgedTranscript | None:
        self.asked.append(ref)
        if ref in self.missing:
            return None
        return JudgedTranscript(ref, "adult", (TranscriptTurn("T1", "tutor", f"{ref} What follows?", "Ask"), TranscriptTurn("T2", "learner", "The conclusion.")),
                                INQUIRY)


class Scores:
    """A model that scores 3 and keeps what it was asked; some transcripts it fails on, some it disagrees with itself on."""

    def __init__(self, fail: dict[str, str] | None = None, wide: set[str] | None = None) -> None:
        self.fail, self.wide, self.calls = fail or {}, wide or set(), 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls += 1
        ref = next(word for word in request.user.split() if word.startswith("s-"))
        if ref in self.fail:
            return ModelFailure(self.fail[ref])
        score = (1, 3, 4)[self.calls % 3] if ref in self.wide else 3
        return ModelReply({"score": score, "evidence_turn_ids": ["T1"], "rationale": "r"}, MODEL)


def judging(store: InMemoryEventStore, runners: list[JudgeRunner], transcripts: Transcripts | None = None) -> JudgingReport | Rejection:
    return run_(judge_run(store, "run-1", runners, transcripts or Transcripts(), NOW + timedelta(hours=1)))


def test_the_t2_transcripts_are_scored_by_each_pinned_judge_and_the_scores_are_attached_to_the_run() -> None:
    store = judged_store([judge_content(PROMPT), judge_content(OTHER_PROMPT)])
    runners = [JudgeRunner(Scores(), spec(PROMPT), PROMPT), JudgeRunner(Scores(), spec(OTHER_PROMPT), OTHER_PROMPT)]
    report = judging(store, runners)
    assert report == JudgingReport(40, (), (), 0)
    scores = run_(load_run(store, "run-1")).scores
    assert len(scores) == 40
    assert Score("s-07", "rubric.2", 3.0, "judge", spec(PROMPT).hash) in scores and Score("s-07", "rubric.1", 3.0, "judge", spec(OTHER_PROMPT).hash) in scores
    assert [(s.transcript_ref, s.name) for s in scores] == sorted((s.transcript_ref, s.name) for s in scores)


def test_judging_again_scores_only_what_is_not_scored_yet() -> None:
    store = judged_store([judge_content(PROMPT)])
    runner = JudgeRunner(Scores(), spec(PROMPT), PROMPT)
    judging(store, [runner])
    transcripts, model = Transcripts(), Scores()
    again = judging(store, [JudgeRunner(model, spec(PROMPT), PROMPT)], transcripts)
    assert again == JudgingReport(0, (), (), 20) and model.calls == 0 and transcripts.asked == []  # nothing is fetched or asked for
    assert len(run_(load_run(store, "run-1")).scores) == 20


def test_a_transcript_a_judge_could_not_score_is_reported_by_kind_and_the_rest_are_still_attached() -> None:
    store = judged_store([judge_content(PROMPT)])
    model = Scores(fail={"s-03": "timeout", "s-04": "refusal"})
    report = judging(store, [JudgeRunner(model, spec(PROMPT), PROMPT)], Transcripts(missing={"s-05"}))
    assert report == JudgingReport(17, (("s-03", 2, "model_timeout"), ("s-04", 2, "model_refusal"), ("s-05", 2, "transcript_unavailable")), (), 0)
    assert len(run_(load_run(store, "run-1")).scores) == 17


def test_a_transcript_whose_samples_disagree_is_flagged_for_an_educator() -> None:
    store = judged_store([judge_content(PROMPT, k=3)])
    report = judging(store, [JudgeRunner(Scores(wide={"s-09"}), spec(PROMPT, 3), PROMPT)])
    assert isinstance(report, JudgingReport) and report.flagged == (("s-09", 2),) and report.scored == 20


def test_a_judge_the_run_does_not_pin_is_refused_before_anything_is_asked() -> None:
    store = judged_store([judge_content(PROMPT)])
    model = Scores()
    stranger = JudgeRunner(model, spec(OTHER_PROMPT), OTHER_PROMPT)
    assert judging(store, [stranger]) == Rejection("unpinned_judge", "a run is judged only by the configurations it pins") and model.calls == 0


def test_only_t2_attempts_with_a_transcript_are_judged() -> None:
    store = judged_store([judge_content(PROMPT)], transcripts=12)
    report = judging(store, [JudgeRunner(Scores(), spec(PROMPT), PROMPT)])
    assert isinstance(report, JudgingReport) and report.scored == 12
    transcripts = Transcripts()
    judging(store, [], transcripts)
    assert transcripts.asked == []


def test_a_run_that_does_not_exist_is_not_judged() -> None:
    assert judging(InMemoryEventStore(), []) == Rejection("unknown_stream", "there is no such run")
