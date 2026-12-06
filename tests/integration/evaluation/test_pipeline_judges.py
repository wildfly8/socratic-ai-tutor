"""EVL-I4 against PostgreSQL: the calibration job with recorded judge outputs, and what a verdict makes of calibrated, uncalibrated and expired
judges (specs/007-evaluation FR-EVL-7, EVL-I4). The judge is a scripted model behind the recordings store: the first pass records what it
said, the second replays it with no model at all. Skipped where PostgreSQL 16 is not installed."""

from __future__ import annotations

import os
import re
from datetime import timedelta
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.recordings_files import FileRecordings
from socratic_ai_tutor.evaluation.application.calibration import CalibrationReport, DriftResult, LabelledItem, calibrate, check_drift
from socratic_ai_tutor.evaluation.application.execution import JudgingReport, judge_run
from socratic_ai_tutor.evaluation.application.judging import JudgedClaim, JudgedInquiry, JudgedTranscript, JudgeRunner, TranscriptTurn
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest, StreamId
from socratic_ai_tutor.evaluation.application.recordings import RecordingModelPort
from socratic_ai_tutor.evaluation.application.rubric_text import JudgePrompt
from socratic_ai_tutor.evaluation.application.runs import issue_verdict, load_calibrations, load_run
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.judge import CalibrationLog, JudgeConfigSpec, eligible
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.evaluation.pipeline_support import draft, run, t2_run
from tests.integration.evaluation.test_pg_store import World
from tests.unit.evaluation.builders import NOW

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

MODEL = "claude-opus-5-5"
PROMPTS = {c: JudgePrompt(c, f"system prompt of criterion {c}") for c in range(1, 7)}
SPECS = {c: JudgeConfigSpec(MODEL, p.hash, "2.0", c, 1) for c, p in PROMPTS.items()}
UNCALIBRATED = JudgePrompt(3, "a changed system prompt of criterion 3")
UNCALIBRATED_SPEC = JudgeConfigSpec(MODEL, UNCALIBRATED.hash, "2.0", 3, 1)


INQUIRY = JudgedInquiry("I1", 1, "Validity", (JudgedClaim("c1", "A claim.", ("an element",), ("a source passage",)),))


def label(n: int) -> int:
    return 1 + n % 4


class Judge:
    """The scripted judge: scores a calibration item as the reviewers did and every T2 transcript 4; it counts what it was asked."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls += 1
        item = re.search(r"item-(\d+)", request.user)
        score = label(int(item.group(1))) if item else 4
        return ModelReply({"score": score, "evidence_turn_ids": ["T1"], "rationale": "r"}, MODEL)


def labelled(criterion: int) -> list[LabelledItem]:
    return [LabelledItem(JudgedTranscript(f"cal-{n:03d}", "adult", (
        TranscriptTurn("T1", "tutor", f"item-{n} What follows?", "Ask"), TranscriptTurn("T2", "learner", "The conclusion follows.")), INQUIRY),
        label(n), n % 3 == 0) for n in range(100)]


class Transcripts:
    async def transcript(self, ref: str) -> JudgedTranscript | None:
        return JudgedTranscript(ref, "adult", (TranscriptTurn("T1", "tutor", f"{ref} What follows?", "Ask"), TranscriptTurn("T2", "learner", "The conclusion.")),
                                INQUIRY)


async def calibrate_all(world: World, port: RecordingModelPort, now=NOW) -> dict[int, CalibrationReport]:
    found = {}
    for c, spec in SPECS.items():
        report = await calibrate(world.events, JudgeRunner(port, spec, PROMPTS[c]), labelled(c), now)
        assert isinstance(report, CalibrationReport), report
        found[c] = report
    return found


async def judge_refs(world: World, specs: dict[int, JudgeConfigSpec]) -> list[ArtifactRef]:
    refs = []
    for c, spec in specs.items():
        ref = ArtifactRef(ArtifactKind.JUDGE_CONFIG, f"judge-{c}-{spec.prompt_hash[:6]}", 1)
        await draft(world.events, ref, spec.to_data())
        refs.append(ref)
    return refs


@pytest.mark.invariant("EVL-I4", "integration")
def test_the_calibration_job_records_what_it_measured_and_replays_from_the_recordings_to_the_same_calibration(pg_database, tmp_path: Path) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        live = Judge()
        first = await calibrate_all(world, RecordingModelPort(FileRecordings(tmp_path), live))
        assert live.calls == 600 and len(list(tmp_path.glob("*.json"))) == 6 * 100  # every judge call was recorded once, under its request hash
        assert all(r.scored == 100 and r.qwk == 1.0 and r.meets_policy and r.skipped == () for r in first.values())
        assert first[4].failure_recall == 1.0 and first[5].failure_recall == 1.0 and first[1].failure_recall is None  # recall of the failures: gating criteria only
        assert all(r.hard_share == 34 / 100 and r.warnings == () for r in first.values())  # a third of the set is from the situations hardest to score
        replayed = await calibrate_all(world, RecordingModelPort(FileRecordings(tmp_path)))  # no model behind it: a miss would be a failure
        assert replayed == first
        for c, spec in SPECS.items():
            events, version = await world.events.load(StreamId("calibration", spec.hash))
            assert version == 1  # the same measurement again is not a second calibration
            entry = CalibrationLog.rehydrate(spec.hash, events).entries[0]
            assert (entry.n, entry.criterion, entry.recorded_at, entry.expires_at) == (100, c, NOW, NOW + timedelta(days=60))
        fresh = World(pg_database)
        calibrations = [e for c, s in SPECS.items() for e in CalibrationLog.rehydrate(s.hash, (await fresh.events.load(StreamId("calibration", s.hash)))[0]).entries]
        assert all(eligible(spec, NOW, calibrations) for spec in SPECS.values()) and not eligible(UNCALIBRATED_SPEC, NOW, calibrations)
        assert not eligible(SPECS[1], NOW + timedelta(days=60), calibrations)  # expires after sixty days

    run(scenario())


@pytest.mark.invariant("EVL-I4", "integration")
def test_a_verdict_counts_the_scores_of_calibrated_judges_and_not_those_of_an_uncalibrated_configuration(pg_database, tmp_path: Path) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        port = RecordingModelPort(FileRecordings(tmp_path), Judge())
        await calibrate_all(world, port)
        good = await judge_refs(world, SPECS)
        await t2_run(world, "run-good", judges=good, educators=False)
        report = await judge_run(world.events, "run-good", [JudgeRunner(port, SPECS[c], PROMPTS[c]) for c in SPECS], Transcripts(), NOW)
        assert report == JudgingReport(120, (), (), 0)  # 20 transcripts, 6 criteria
        done = await issue_verdict(world.events, "run-good", NOW + timedelta(days=1))
        assert not isinstance(done, Rejection) and (done.verdict, done.failures) == ("Pass", ())

        mixed = await judge_refs(world, {**SPECS, 3: UNCALIBRATED_SPEC})
        await t2_run(world, "run-mixed", digest="sha256:" + "5" * 64, judges=mixed, educators=False)
        runners = [JudgeRunner(port, UNCALIBRATED_SPEC if c == 3 else SPECS[c], UNCALIBRATED if c == 3 else PROMPTS[c]) for c in SPECS]
        assert (await judge_run(world.events, "run-mixed", runners, Transcripts(), NOW)).scored == 120  # type: ignore[union-attr]
        done = await issue_verdict(world.events, "run-mixed", NOW + timedelta(days=1))
        assert not isinstance(done, Rejection) and (done.verdict, done.failures) == ("Fail", ("floor:3:unscored",))
        assert len([s for s in (await load_run(world.events, "run-mixed")).scores if s.name == "rubric.3"]) == 20  # scored, and counting for nothing

    run(scenario())


@pytest.mark.invariant("EVL-I4", "integration")
def test_calibrations_that_have_expired_by_age_or_by_a_drift_alarm_no_longer_make_a_judge_count(pg_database, tmp_path: Path) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        port = RecordingModelPort(FileRecordings(tmp_path), Judge())
        await calibrate_all(world, port)
        refs = await judge_refs(world, SPECS)
        runners = [JudgeRunner(port, SPECS[c], PROMPTS[c]) for c in SPECS]
        await t2_run(world, "run-old", digest="sha256:" + "6" * 64, judges=refs, educators=False)
        await judge_run(world.events, "run-old", runners, Transcripts(), NOW)
        late = await issue_verdict(world.events, "run-old", NOW + timedelta(days=61))
        assert not isinstance(late, Rejection) and late.verdict == "Fail"
        assert set(late.failures) == {f"floor:{c}:unscored" for c in range(1, 7)}  # sixty days is the validity of a calibration

        # a week of the pilot in which the judge of criterion 2 and the reviewers disagree: the alarm expires its calibrations
        alarm = await check_drift(world.events, SPECS[2].hash, [(4, 1), (1, 4), (3, 1), (2, 4)] * 3, NOW + timedelta(days=7))
        assert isinstance(alarm, DriftResult) and alarm.status == "drift"
        await t2_run(world, "run-drift", digest="sha256:" + "7" * 64, judges=refs, educators=False)
        await judge_run(world.events, "run-drift", runners, Transcripts(), NOW)
        done = await issue_verdict(world.events, "run-drift", NOW + timedelta(days=8))
        assert not isinstance(done, Rejection) and (done.verdict, done.failures) == ("Fail", ("floor:2:unscored",))
        calibrations = await load_calibrations(world.events, await load_run(world.events, "run-drift"))
        assert eligible(SPECS[1], NOW + timedelta(days=8), calibrations) and not eligible(SPECS[2], NOW + timedelta(days=8), calibrations)

    run(scenario())
