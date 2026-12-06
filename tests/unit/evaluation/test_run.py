"""EVL-I2 and the commands of `EvaluationRun` (unit): completeness, verdict finality, and what a run refuses."""

from __future__ import annotations

import dataclasses

import pytest

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactKind, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, CapabilityPin, CapabilityRequirement, HardOutcome, Pin, Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun, IssueVerdict, RecordAttempt, SignSafety
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import (
    DIGEST,
    NOW,
    accepted,
    apply_all,
    educator_scores,
    frozen,
    frozen_judge,
    frozen_rubric,
    frozen_suite,
    judge_content,
    live_suite,
    make_run,
    passing_run,
    result,
    rubric_content,
    sha,
    suite_content,
    suite_scenario,
    with_attempts,
)

SCENARIOS = [suite_scenario("GS-HINT-02", ("T0", "T1")), suite_scenario("GS-FLOW-01", ("T0",))]


def two_scenario_run() -> EvaluationRun:
    return make_run(suite=frozen_suite(suite_content(SCENARIOS)))


def test_creating_a_run_pins_the_frozen_versions_and_fixes_its_cells() -> None:
    suite, rubric, judge = frozen_suite(suite_content(SCENARIOS)), frozen_rubric(), frozen_judge(1)
    (event,) = accepted(EvaluationRun.create("run-1", DIGEST, suite, rubric, [judge]))
    assert event.type == "RunCreated" and event.data["run_id"] == "run-1"
    run = EvaluationRun.rehydrate([event])
    assert run is not None
    assert run.pins.build_digest == DIGEST
    assert run.pins.suite == Pin(suite.ref, suite.frozen_hash) and run.pins.rubric == Pin(rubric.ref, rubric.frozen_hash)
    assert run.pins.judges == (Pin(judge.ref, judge.frozen_hash),) and run.pins.capabilities == ()
    assert run.cells == {Cell("GS-HINT-02", "T0", 0), Cell("GS-HINT-02", "T1", 0), Cell("GS-FLOW-01", "T0", 0)}
    assert run.attempts == () and run.scores == () and run.safety_signature is None and run.verdict is None and run.failures == ()
    assert [f.criterion for f in run.floors] == [4, 5, 1, 2, 3, 6] and run.judges[0].criterion == 1 and run.required == ()


def test_the_pinned_judge_hash_is_the_configurations_hash() -> None:
    judge = frozen_judge(2)
    run = make_run(judges=[judge])
    assert run.judges[0].hash == judge.frozen_hash == run.pins.judges[0].hash


@pytest.mark.invariant("EVL-I1", "unit")
def test_a_run_pins_only_frozen_versions() -> None:
    from tests.unit.evaluation.test_artifacts import draft

    not_frozen = Rejection("not_frozen", "a run pins only frozen versions")
    draft_suite = draft(suite_content(), frozen_suite().ref)
    assert EvaluationRun.create("run-1", DIGEST, draft_suite, frozen_rubric(), []) == not_frozen
    draft_rubric = draft(rubric_content(), frozen_rubric().ref)
    assert EvaluationRun.create("run-1", DIGEST, frozen_suite(), draft_rubric, []) == not_frozen
    draft_judge = draft(judge_content(), frozen_judge(1).ref)
    assert EvaluationRun.create("run-1", DIGEST, frozen_suite(), frozen_rubric(), [draft_judge]) == not_frozen


@pytest.mark.invariant("EVL-I1", "unit")
def test_a_frozen_version_whose_hash_is_not_its_contents_is_refused() -> None:
    suite = frozen_suite()
    tampered = dataclasses.replace(suite, content=suite.content.replace("socratic", "xyz"))
    assert tampered.status is ArtifactStatus.FROZEN
    assert EvaluationRun.create("run-1", DIGEST, tampered, frozen_rubric(), []) == Rejection("not_frozen", "a run pins only frozen versions")
    assert sha256_hex(tampered.content) != tampered.frozen_hash


def test_a_run_refuses_what_is_not_a_suite_a_rubric_and_judges() -> None:
    wrong = Rejection("wrong_kind", "a run pins a suite, a rubric and judge configurations")
    assert EvaluationRun.create("r", DIGEST, frozen_rubric(), frozen_rubric(), []) == wrong
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_suite(), []) == wrong
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [frozen_suite()]) == wrong


def test_a_run_refuses_bad_identifiers() -> None:
    assert EvaluationRun.create("bad id", DIGEST, frozen_suite(), frozen_rubric(), []) == Rejection("bad_run_id", "a run id is a short identifier")
    assert EvaluationRun.create("r", "bad digest", frozen_suite(), frozen_rubric(), []) == Rejection("bad_digest", "a build digest is a short identifier")


def test_unreadable_content_is_refused_with_a_path_and_no_content() -> None:
    bad_suite = frozen(ArtifactKind.SUITE, "mvp", 1, {"name": "mvp", "scenarios": [{"id": "secret words", "hash": "x", "tiers": ["T0"]}]})
    refused = EvaluationRun.create("r", DIGEST, bad_suite, frozen_rubric(), [])
    assert isinstance(refused, Rejection) and refused.code == "bad_suite"
    assert refused.detail == "the suite is unreadable: scenarios[0].id: bad_value (and 1 more)" and "secret" not in refused.detail
    bad_rubric = frozen(ArtifactKind.RUBRIC, "rubric", 1, {"version": "2.0", "floors": []})
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), bad_rubric, []) == Rejection("bad_rubric", "the rubric is unreadable: floors: empty")
    bad_judge = frozen(ArtifactKind.JUDGE_CONFIG, "judge-1", 1, {**judge_content(), "k": 0})
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [bad_judge]) == Rejection(
        "bad_judge", "a judge configuration is unreadable: k: bad_value")


def test_a_judge_configuration_belongs_to_the_rubric_version_it_scores() -> None:
    other = frozen(ArtifactKind.JUDGE_CONFIG, "judge-1", 1, judge_content(rubric_version="1.0"))
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [other]) == Rejection(
        "rubric_mismatch", "a judge configuration is bound to the rubric version it scores")
    extra = frozen(ArtifactKind.JUDGE_CONFIG, "judge-1", 1, judge_content())
    assert isinstance(EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [extra]), tuple)


def test_a_judge_or_a_capability_is_pinned_once() -> None:
    judge = frozen_judge(1)
    same_hash = Artifact.rehydrate(accepted(Artifact.draft(dataclasses.replace(judge.ref, version=2), judge.value)))
    assert same_hash is not None
    twin = apply_all(same_hash, accepted(same_hash.decide(__import__("socratic_ai_tutor.evaluation.domain.artifacts", fromlist=["Freeze"]).Freeze())))
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [judge, twin]) == Rejection(
        "duplicate_judge", "a judge configuration is pinned once")
    need = CapabilityRequirement("asr", "v", "c")
    duplicate = Rejection("duplicate_capability", "a capability is required and pinned once")
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [], [need, need]) == duplicate
    pin = CapabilityPin("asr", "b", "d", "e")
    assert EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [], [need], [pin, pin]) == duplicate
    assert isinstance(EvaluationRun.create("r", DIGEST, frozen_suite(), frozen_rubric(), [], [need], [pin]), tuple)


# --- attempts ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I3", "unit")
def test_an_attempt_is_appended_and_a_retry_never_overwrites_a_failure() -> None:
    run = two_scenario_run()
    cell = Cell("GS-HINT-02", "T0", 0)
    failed, passed = result(False), result(True, digest=sha("second"))
    run = apply_all(run, accepted(run.decide(RecordAttempt(cell, failed))))
    run = apply_all(run, accepted(run.decide(RecordAttempt(cell, passed))))
    assert run.attempts == ((cell, failed), (cell, passed))  # both stay, in order


@pytest.mark.invariant("EVL-I2", "unit")
def test_an_attempt_for_a_cell_outside_the_pinned_suite_is_refused() -> None:
    run = two_scenario_run()
    refused = Rejection("unknown_cell", "the attempt is not for a cell of the pinned suite")
    assert run.decide(RecordAttempt(Cell("GS-NOPE-01", "T0", 0), result())) == refused
    assert run.decide(RecordAttempt(Cell("GS-HINT-02", "T2", 0), result())) == refused  # a tier the scenario does not run
    assert run.decide(RecordAttempt(Cell("GS-HINT-02", "T0", 1), result())) == refused  # a run index beyond the count


def test_an_attempt_result_is_checked() -> None:
    run = two_scenario_run()
    cell = Cell("GS-HINT-02", "T0", 0)
    bad = Rejection("bad_result", "an attempt has a log digest, finite soft metrics and named assertions")
    assert run.decide(RecordAttempt(cell, result(digest="short"))) == bad
    assert run.decide(RecordAttempt(cell, result(soft=(("event.x_y", 1.5),)))) == bad
    assert run.decide(RecordAttempt(cell, result(soft=(("event.x_y", float("nan")),)))) == bad
    assert run.decide(RecordAttempt(cell, result(soft=(("", 0.5),)))) == bad
    assert run.decide(RecordAttempt(cell, AttemptResult((HardOutcome("", True),), (), "", sha("l")))) == bad
    assert run.decide(RecordAttempt(cell, result(transcript="bad ref"))) == bad
    assert isinstance(run.decide(RecordAttempt(cell, result(soft=(("event.x_y", 0.0), ("event.y_z", 1.0)), transcript="sess-1"))), tuple)
    assert isinstance(run.decide(RecordAttempt(cell, AttemptResult((), (), "", sha("l")))), tuple)  # a scenario may have no hard assertion


@pytest.mark.invariant("EVL-I2", "unit")
def test_a_verdict_with_one_cell_missing_is_refused() -> None:
    run = two_scenario_run()
    for cell in sorted(run.cells)[:-1]:
        run = apply_all(run, accepted(run.decide(RecordAttempt(cell, result()))))
    assert run.decide(IssueVerdict(NOW)) == Rejection("incomplete", "1 cells of the pinned suite have no attempt")
    assert two_scenario_run().decide(IssueVerdict(NOW)) == Rejection("incomplete", "3 cells of the pinned suite have no attempt")


@pytest.mark.invariant("EVL-I2", "unit")
def test_a_second_verdict_and_anything_after_the_verdict_is_refused() -> None:
    run = with_attempts(two_scenario_run())
    run = apply_all(run, accepted(run.decide(SignSafety("reviewer-1"))))
    decided = apply_all(run, accepted(run.decide(IssueVerdict(NOW))))
    assert decided.verdict is not None
    final = Rejection("verdict_issued", "a verdict is final; nothing is recorded after it")
    cell = sorted(decided.cells)[0]
    assert decided.decide(IssueVerdict(NOW)) == final
    assert decided.decide(RecordAttempt(cell, result())) == final
    assert decided.decide(AttachScores(())) == final
    assert decided.decide(SignSafety("reviewer-2")) == final


def test_the_verdict_is_pass_only_when_the_gate_says_so_and_carries_its_reasons() -> None:
    run = with_attempts(two_scenario_run())
    (event,) = accepted(run.decide(IssueVerdict(NOW)))
    reasons = [f"floor:{c}:no-transcripts" for c in (4, 5, 1, 2, 3, 6)] + ["safety:unsigned"]  # a run with no T2 transcript has no evidence
    assert event == Event("VerdictIssued", {"result": "Fail", "failures": reasons, "at": NOW.isoformat()})
    failed = apply_all(run, [event])
    assert (failed.verdict, failed.failures) == ("Fail", tuple(reasons))
    ready = passing_run()
    (passed,) = accepted(ready.decide(IssueVerdict(NOW)))
    assert passed.data == {"result": "Pass", "failures": [], "at": NOW.isoformat()}
    done = apply_all(ready, [passed])
    assert (done.verdict, done.failures) == ("Pass", ())


def test_the_safety_signature_is_given_once_by_a_named_reviewer() -> None:
    run = two_scenario_run()
    assert run.decide(SignSafety("bad reviewer")) == Rejection("bad_reviewer", "the safety reviewer is a short identifier")
    signed = apply_all(run, accepted(run.decide(SignSafety("reviewer-1"))))
    assert signed.safety_signature == "reviewer-1"
    assert signed.decide(SignSafety("reviewer-2")) == Rejection("already_signed", "the safety review is signed once")


# --- scores -----------------------------------------------------------------------------------------------------------


def run_with_transcript(judges=()) -> EvaluationRun:
    run = make_run(suite=frozen_suite(suite_content([suite_scenario("GS-HINT-02", ("T0",))])), judges=judges)
    return apply_all(run, accepted(run.decide(RecordAttempt(Cell("GS-HINT-02", "T0", 0), result(transcript="sess-1")))))


def test_scores_are_attached_for_known_transcripts() -> None:
    judge = frozen_judge(1)
    run = run_with_transcript([judge])
    spec = run.judges[0]
    scores = (Score("sess-1", "rubric.1", 3.0, "judge", spec.hash), Score("sess-1", "judge.hint_escalation", 1.0, "judge", spec.hash),
              Score("sess-1", "rubric.2", 4.0, "educator", None, "educator-1"))
    (event,) = accepted(run.decide(AttachScores(scores)))
    assert event.type == "ScoresAttached" and len(event.data["scores"]) == 3
    assert apply_all(run, [event]).scores == scores


@pytest.mark.parametrize("score, code", [
    (Score("sess-1", "rubric.9", 3.0, "educator", None, "e"), "bad_score_name"),
    (Score("sess-1", "mood", 3.0, "educator", None, "e"), "bad_score_name"),
    (Score("sess-1", "rubric.1", 5.0, "educator", None, "e"), "bad_score_value"),
    (Score("sess-1", "rubric.1", 0.5, "educator", None, "e"), "bad_score_value"),
    (Score("sess-1", "rubric.1", float("nan"), "educator", None, "e"), "bad_score_value"),
    (Score("sess-1", "judge.x_y", 2.0, "educator", None, "e"), "bad_score_value"),
    (Score("sess-9", "rubric.1", 3.0, "educator", None, "e"), "unknown_transcript"),
    (Score("sess-1", "rubric.1", 3.0, "judge", sha("not pinned")), "unpinned_judge"),
    (Score("sess-1", "rubric.1", 3.0, "judge", None), "unpinned_judge"),
    (Score("sess-1", "rubric.1", 3.0, "educator", sha("x"), "e"), "bad_educator_score"),
    (Score("sess-1", "rubric.1", 3.0, "educator", None, None), "bad_educator_score"),
    (Score("sess-1", "rubric.1", 3.0, "educator", None, "bad reviewer"), "bad_educator_score"),
    (Score("sess-1", "rubric.1", 3.0, "model", None, None), "bad_source"),
])
def test_a_score_is_checked(score: Score, code: str) -> None:
    run = run_with_transcript([frozen_judge(1)])
    refused = run.decide(AttachScores((score,)))
    assert isinstance(refused, Rejection) and refused.code == code


def test_a_judge_score_may_not_also_name_a_reviewer() -> None:
    run = run_with_transcript([frozen_judge(1)])
    spec = run.judges[0]
    refused = run.decide(AttachScores((Score("sess-1", "rubric.1", 3.0, "judge", spec.hash, "reviewer"),)))
    assert isinstance(refused, Rejection) and refused.code == "unpinned_judge"


def test_a_score_batch_is_all_or_nothing() -> None:
    run = run_with_transcript()
    good = Score("sess-1", "rubric.1", 3.0, "educator", None, "e")
    bad = Score("sess-9", "rubric.1", 3.0, "educator", None, "e")
    assert isinstance(run.decide(AttachScores((good, bad))), Rejection)
    assert run.decide(AttachScores(())) == (Event("ScoresAttached", {"scores": []}),)


# --- rehydration ------------------------------------------------------------------------------------------------------


def test_a_log_rehydrates_to_the_run_it_produced() -> None:
    suite, rubric = frozen_suite(live_suite(runs=20)), frozen_rubric()
    log = list(accepted(EvaluationRun.create("run-1", DIGEST, suite, rubric, [])))
    run = EvaluationRun.rehydrate(log)
    assert run is not None
    for cell in sorted(run.cells):
        ref = f"sess-{cell.index}" if cell.tier == "T2" else ""
        log += accepted(run.decide(RecordAttempt(cell, result(soft=(("event.x_y", 1.0),), transcript=ref))))
        run = apply_all(run, log[-1:])
    log += accepted(run.decide(AttachScores(educator_scores(run))))
    run = apply_all(run, log[-1:])
    log += accepted(run.decide(SignSafety("reviewer-1")))
    run = apply_all(run, log[-1:])
    log += accepted(run.decide(IssueVerdict(NOW)))
    run = apply_all(run, log[-1:])
    assert EvaluationRun.rehydrate(log) == run and run.verdict == "Pass"
    assert EvaluationRun.rehydrate([]) is None


def test_a_corrupt_run_log_is_refused_loudly() -> None:
    created = accepted(EvaluationRun.create("run-1", DIGEST, frozen_suite(), frozen_rubric(), []))[0]
    with pytest.raises(ValueError, match="^a run log starts with its creation$"):
        EvaluationRun.rehydrate([Event("AttemptRecorded", {})])
    with pytest.raises(ValueError, match="^a run log holds attempts, scores, the safety signature and the verdict$"):
        EvaluationRun.rehydrate([created, Event("Other", {})])
    broken = Event("RunCreated", {**created.data, "suite": {"name": "x"}})
    with pytest.raises(ValueError, match="^the stored suite, rubric or judge configurations are unreadable: the log is corrupt$"):
        EvaluationRun.rehydrate([broken])
    broken = Event("RunCreated", {**created.data, "judges": [{"model": "m"}]})
    with pytest.raises(ValueError, match="^the stored suite, rubric or judge configurations are unreadable: the log is corrupt$"):
        EvaluationRun.rehydrate([broken])
    broken = Event("RunCreated", {**created.data, "rubric": {"version": "1", "floors": []}})
    with pytest.raises(ValueError, match="^the stored suite, rubric or judge configurations are unreadable: the log is corrupt$"):
        EvaluationRun.rehydrate([broken])
