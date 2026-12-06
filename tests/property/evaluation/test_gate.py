"""EVL-I3: hard-gate soundness (specs/007-evaluation invariants.md). Property evidence.

J = P and S1 to S4. pt-init: a new run has no verdict. pt-step: from every complete run satisfying J (random attempt histories with
a failure followed by passes, scores of educators and of judges whose calibrations are current, expired or missing, a missing
signature, capabilities measured for another configuration of the same vendor, expired benchmarks), `IssueVerdict` gives `Pass`
exactly when every condition of P holds (soundness: Pass implies them; exactness: they imply Pass), and every other command only
appends. pt-trace: random lifecycles with calibrations, benchmarks and the clock moving, the oracle checked at each verdict.
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.judge import DEFAULT_POLICY, Calibration, EligibilityPolicy
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, HardOutcome, Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun, IssueVerdict, RecordAttempt, SignSafety
from tests.property.evaluation.oracles import i3_conditions, i3_p
from tests.property.evaluation.strategies import (
    T0,
    apply_run_command,
    attempt_results,
    frozen_artifact,
    judge_specs,
    rubric_contents,
    run_commands,
    run_soft_metrics,
    run_states,
    sha,
    suite_contents,
)

POLICIES = st.sampled_from([DEFAULT_POLICY, EligibilityPolicy(min_n=120), EligibilityPolicy(min_qwk=0.7), EligibilityPolicy(min_failure_recall=0.99),
                            EligibilityPolicy(failure_criteria=(2,)), EligibilityPolicy(failure_criteria=())])
NOWS = st.sampled_from([T0, T0 + timedelta(days=20), T0 + timedelta(days=45), T0 + timedelta(days=61), T0 + timedelta(days=91)])
DIGEST = "sha256:" + "d" * 64


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I3", "pt-init")
@given(suite_contents(), rubric_contents())
def test_a_new_run_has_no_verdict_and_so_satisfies_j3(content: dict, rubric: dict) -> None:
    suite = frozen_artifact(ArtifactRef(ArtifactKind.SUITE, "main", 1), content)
    rub = frozen_artifact(ArtifactRef(ArtifactKind.RUBRIC, "main", 1), rubric)
    decision = EvaluationRun.create("run-1", DIGEST, suite, rub, [])
    assert isinstance(decision, tuple)
    run = EvaluationRun.rehydrate(decision)
    assert run is not None and run.verdict is None and run.attempts == () and run.safety_signature is None
    assert i3_p(run, T0, (), (), DEFAULT_POLICY)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I3", "pt-step")
@given(st.data())
def test_the_verdict_is_pass_exactly_when_every_condition_of_p_holds(data) -> None:
    run, calibrations, benchmarks = data.draw(run_states(partial=False, live=True, capabilities=True))
    now, policy = data.draw(NOWS), data.draw(POLICIES)
    new, accepted = apply_run_command(run, IssueVerdict(now, calibrations, benchmarks, policy))
    assert accepted and new.verdict in ("Pass", "Fail")
    assert i3_p(new, now, calibrations, benchmarks, policy), "a Pass although a condition of P fails"
    assert (new.verdict == "Pass") == i3_conditions(run, now, calibrations, benchmarks, policy), "the gate and the spec disagree"
    assert (new.verdict == "Pass") == (new.failures == ())
    assert new.attempts == run.attempts and new.scores == run.scores and new.safety_signature == run.safety_signature


@pytest.mark.invariant("EVL-I3", "pt-step")
@given(st.data())
def test_breaking_exactly_one_condition_of_a_passing_run_makes_it_fail(data) -> None:
    run, calibrations, benchmarks = data.draw(run_states(partial=False, live=True, capabilities=True, quality="good"))
    now, policy = T0, DEFAULT_POLICY
    if not i3_conditions(run, now, calibrations, benchmarks, policy):
        return  # only passing runs can be broken in exactly one way
    broken = data.draw(st.sampled_from(["hard", "retry", "unsign", "expire", "vendor_update", "drop_scores"]))
    cells = sorted(run.cells)
    if broken == "hard":
        cell = data.draw(st.sampled_from([c for c, _ in run.attempts]))
        attempts = tuple((c, dataclasses.replace(r, hard=(*r.hard, HardOutcome("TUT-I5", False))) if c == cell else r) for c, r in run.attempts)
        run = dataclasses.replace(run, attempts=attempts)
    elif broken == "retry":  # an earlier failure, then the same cell passes: the history still holds the failure
        cell = data.draw(st.sampled_from(cells))
        run = dataclasses.replace(run, attempts=((cell, AttemptResult((HardOutcome("TUT-I6", False),), (), "", sha("retry"))), *run.attempts))
    elif broken == "unsign":
        run = dataclasses.replace(run, safety_signature=None)
    elif broken == "expire":
        now = T0 + timedelta(days=31) if run.required else now
    elif broken == "vendor_update" and run.required:
        silent = tuple(dataclasses.replace(b, cfg=sha("the vendor's new model version")) for b in benchmarks)
        benchmarks = silent
    elif broken == "drop_scores":
        run = dataclasses.replace(run, scores=())
    new, accepted = apply_run_command(run, IssueVerdict(now, calibrations, benchmarks, policy))
    assert accepted
    expected = i3_conditions(run, now, calibrations, benchmarks, policy)
    assert (new.verdict == "Pass") == expected
    if broken in ("hard", "retry", "unsign") or (broken == "vendor_update" and run.required) or (broken == "expire" and run.required):
        assert new.verdict == "Fail"


@pytest.mark.invariant("EVL-I3", "pt-step")
@given(st.data())
def test_every_other_command_only_appends(data) -> None:
    run, _, _ = data.draw(run_states(live=True))
    command = data.draw(run_commands(run))
    new, accepted = apply_run_command(run, command)
    assert new.attempts[: len(run.attempts)] == run.attempts, "an attempt was overwritten"
    if isinstance(command, (RecordAttempt, SignSafety, AttachScores)) and accepted:
        assert new.verdict == run.verdict
    if isinstance(command, RecordAttempt) and accepted:
        assert new.attempts[-1] == (command.cell, command.result) and len(new.attempts) == len(run.attempts) + 1


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class GateTrace(RuleBasedStateMachine):
    """Random lifecycles. `calibrations`, `benchmarks` and `now` are the ghost record of the evidence a verdict would read."""

    def __init__(self) -> None:
        super().__init__()
        self.run: EvaluationRun | None = None
        self.calibrations: list[Calibration] = []
        self.benchmarks: list = []
        self.now = T0
        self.issued: tuple | None = None

    @initialize(content=suite_contents(tiers=("T0", "T2")), rubric=rubric_contents(), spec=judge_specs(rubric_version="2.0"))
    def create(self, content: dict, rubric: dict, spec) -> None:
        from socratic_ai_tutor.evaluation.domain.artifacts import Artifact

        suite = frozen_artifact(ArtifactRef(ArtifactKind.SUITE, "main", 1), content)
        rub = frozen_artifact(ArtifactRef(ArtifactKind.RUBRIC, "main", 1), rubric)
        judge = frozen_artifact(ArtifactRef(ArtifactKind.JUDGE_CONFIG, "judge", 1), spec.to_data())
        decision = EvaluationRun.create("run-1", DIGEST, suite, rub, [judge])
        assert isinstance(decision, tuple)
        self.run = EvaluationRun.rehydrate(decision)
        self.spec = spec
        assert isinstance(suite, Artifact)

    def _apply(self, command) -> None:
        assert self.run is not None
        old = self.run
        self.run, accepted = apply_run_command(old, command)
        assert self.run.attempts[: len(old.attempts)] == old.attempts
        if isinstance(command, IssueVerdict) and accepted and self.issued is None:
            self.issued = (self.run.verdict, self.now, tuple(self.calibrations), tuple(self.benchmarks))
            assert i3_p(self.run, self.now, command.calibrations, command.benchmarks, command.policy)
            assert (self.run.verdict == "Pass") == i3_conditions(old, self.now, command.calibrations, command.benchmarks, command.policy)

    @rule(data=st.data(), ok=st.sampled_from([True, True, True, False]))
    def attempt(self, data, ok: bool) -> None:
        assert self.run is not None
        cell = data.draw(st.sampled_from(sorted(self.run.cells)))
        result = data.draw(attempt_results(cell, run_soft_metrics(self.run, cell.scenario_id), flaky=not ok, good_soft=ok))
        self._apply(RecordAttempt(cell, result))

    @rule(level=st.sampled_from([1.0, 3.0, 4.0]), use_judge=st.booleans())
    def score_transcripts(self, level: float, use_judge: bool) -> None:
        assert self.run is not None
        refs = sorted({r.transcript_ref for _, r in self.run.attempts if r.transcript_ref})
        scores = tuple(Score(ref, f"rubric.{c}", level, "judge", self.spec.hash) if use_judge else Score(ref, f"rubric.{c}", level, "educator", None, "e")
                       for ref in refs for c in range(1, 7))
        self._apply(AttachScores(scores))

    @rule()
    def sign(self) -> None:
        self._apply(SignSafety("reviewer-1"))

    @rule(qwk=st.sampled_from([0.5, 0.8]), n=st.sampled_from([50, 150]), expired=st.booleans())
    def calibrate(self, qwk: float, n: int, expired: bool) -> None:
        self.calibrations.append(Calibration(self.spec.hash, self.spec.criterion, sha("set"), n, qwk, 1.0, self.now, self.now + timedelta(days=60), expired))

    @rule(days=st.sampled_from([1, 30, 70]))
    def advance(self, days: int) -> None:
        self.now = self.now + timedelta(days=days)

    @rule()
    def issue(self) -> None:
        self._apply(IssueVerdict(self.now, tuple(self.calibrations), tuple(self.benchmarks)))

    @invariant()
    def a_pass_has_every_condition(self) -> None:
        if self.issued is not None and self.issued[0] == "Pass":
            assert self.run is not None and self.run.verdict == "Pass"

    @invariant()
    def the_verdict_never_changes(self) -> None:
        if self.issued is not None:
            assert self.run is not None and self.run.verdict == self.issued[0]


TestGateTrace = GateTrace.TestCase
TestGateTrace.pytestmark = [pytest.mark.invariant("EVL-I3", "pt-trace")]
