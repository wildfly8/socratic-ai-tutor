"""EVL-I2: run completeness and verdict finality (specs/007-evaluation invariants.md). Property evidence.

J = P and S1. pt-init: a run created over a frozen suite has cells equal to the suite's scenarios x tiers x run indices, no attempt and
no verdict. pt-step: from every run satisfying J (partial attempts, repeated attempts, a verdict already issued), every command (an
attempt for a cell of the suite, for a cell outside it, scores, the signature, a verdict, a second verdict) leads to a run that
satisfies J, and the oracle's step properties hold. pt-trace: random runs from creation with a ghost record of the first verdict.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun, IssueVerdict, RecordAttempt
from tests.property.evaluation.oracles import i2_p, i2_s1, i2_step, j2, restated_cells
from tests.property.evaluation.strategies import (
    T0,
    apply_run_command,
    attempt_results,
    canonical_hash,
    frozen_artifact,
    j_runs,
    rubric_contents,
    run_commands,
    run_soft_metrics,
    suite_contents,
)

DIGEST = "sha256:" + "d" * 64


def created(content: dict, rubric: dict) -> EvaluationRun:
    suite = frozen_artifact(ArtifactRef(ArtifactKind.SUITE, "main", 1), content)
    rubric_artifact = frozen_artifact(ArtifactRef(ArtifactKind.RUBRIC, "main", 1), rubric)
    decision = EvaluationRun.create("run-1", DIGEST, suite, rubric_artifact, [])
    assert isinstance(decision, tuple)
    run = EvaluationRun.rehydrate(decision)
    assert run is not None
    return run


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I2", "pt-init")
@given(suite_contents(), rubric_contents())
def test_a_new_run_satisfies_j2(content: dict, rubric: dict) -> None:
    run = created(content, rubric)
    assert j2(run) and i2_s1(run) and i2_p(run)
    assert run.cells == restated_cells(run.suite) and run.attempts == () and run.verdict is None
    assert run.pins.suite.hash == canonical_hash(content)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I2", "pt-step")
@given(st.data())
def test_every_command_preserves_j2(data) -> None:
    run, _, _ = data.draw(j_runs())
    assert j2(run)  # the generator draws only J states
    command = data.draw(run_commands(run))
    new, _ = apply_run_command(run, command)
    assert j2(new), (command, new.verdict)
    i2_step(run, new)


@pytest.mark.invariant("EVL-I2", "pt-step")
@given(st.data(), st.integers(1, 6))
def test_a_burst_of_commands_preserves_j2(data, length: int) -> None:
    run, _, _ = data.draw(j_runs())
    for _ in range(length):
        old = run
        command = data.draw(run_commands(run))
        run, accepted = apply_run_command(run, command)
        assert j2(run), command
        i2_step(old, run)
        if isinstance(command, RecordAttempt) and accepted:
            assert command.cell in old.cells and len(run.attempts) == len(old.attempts) + 1
        if not accepted:
            assert run == old


@pytest.mark.invariant("EVL-I2", "pt-step")
@given(st.data())
def test_a_verdict_is_issued_exactly_when_the_run_is_complete_and_has_none(data) -> None:
    run, _, _ = data.draw(j_runs())
    new, accepted = apply_run_command(run, IssueVerdict(T0))
    complete = restated_cells(run.suite) <= {cell for cell, _ in run.attempts}
    assert accepted == (complete and run.verdict is None)
    assert (new.verdict is not None) == (run.verdict is not None or accepted)


@pytest.mark.invariant("EVL-I2", "pt-step")
@given(st.data())
def test_an_attempt_is_accepted_exactly_for_the_cells_of_the_suite_before_the_verdict(data) -> None:
    run, _, _ = data.draw(j_runs())
    command = data.draw(run_commands(run))
    if isinstance(command, RecordAttempt):
        _, accepted = apply_run_command(run, command)
        valid_result = True
        assert accepted == (command.cell in restated_cells(run.suite) and run.verdict is None and valid_result)


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class RunTrace(RuleBasedStateMachine):
    """Random runs from creation. `first_verdict` is the ghost record of the verdict when it was first issued."""

    def __init__(self) -> None:
        super().__init__()
        self.run: EvaluationRun | None = None
        self.first_verdict: tuple[str, tuple[str, ...], int] | None = None

    @initialize(content=suite_contents(), rubric=rubric_contents())
    def create(self, content: dict, rubric: dict) -> None:
        self.run = created(content, rubric)

    def _step(self, command) -> None:
        assert self.run is not None
        old = self.run
        self.run, _ = apply_run_command(old, command)
        i2_step(old, self.run)
        if self.run.verdict is not None and self.first_verdict is None:
            self.first_verdict = (self.run.verdict, self.run.failures, len(self.run.attempts))

    @rule(data=st.data())
    def attempt(self, data) -> None:
        assert self.run is not None
        cell = data.draw(st.sampled_from(sorted(self.run.cells)))
        self._step(RecordAttempt(cell, data.draw(attempt_results(cell, run_soft_metrics(self.run, cell.scenario_id)))))

    @rule(data=st.data())
    def attempt_for_a_foreign_cell(self, data) -> None:
        assert self.run is not None
        cell = data.draw(st.sampled_from(sorted(self.run.cells)))
        foreign = type(cell)("GS-NOPE-01", cell.tier, cell.index)
        self._step(RecordAttempt(foreign, data.draw(attempt_results(cell, ()))))

    @rule(data=st.data())
    def any_command(self, data) -> None:
        assert self.run is not None
        self._step(data.draw(run_commands(self.run)))

    @rule()
    def issue_the_verdict(self) -> None:
        self._step(IssueVerdict(T0))

    @rule()
    def issue_it_again(self) -> None:
        self._step(IssueVerdict(T0))

    @invariant()
    def j2_holds(self) -> None:
        if self.run is not None:
            assert j2(self.run)

    @invariant()
    def the_verdict_is_what_it_was_when_first_issued(self) -> None:
        if self.run is not None and self.first_verdict is not None:
            assert (self.run.verdict, self.run.failures, len(self.run.attempts)) == self.first_verdict


TestRunTrace = RunTrace.TestCase
TestRunTrace.pytestmark = [pytest.mark.invariant("EVL-I2", "pt-trace")]
