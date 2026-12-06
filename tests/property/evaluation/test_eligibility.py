"""EVL-I4: a judge score gates only if that exact configuration is calibrated and current (specs/007-evaluation invariants.md).

J = P and S1 and S2. pt-init: with no calibration nothing is eligible. pt-step: from every set of calibration logs (random hashes,
thresholds on both sides of the policy's, expiries, early ends by a drift alarm) every command (record a calibration, expire a
configuration's calibrations, a new configuration that differs in one field, the clock moving) leaves `eligible` equal to the
oracle's statement for every configuration, and never makes another configuration eligible. pt-trace: random histories with a
ghost record of the calibrations as recorded.
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.evaluation.domain.judge import (
    DEFAULT_POLICY,
    Calibration,
    CalibrationLog,
    EligibilityPolicy,
    ExpireCalibrations,
    JudgeConfigSpec,
    RecordCalibration,
    eligible,
)
from tests.property.evaluation.oracles import i4_eligible
from tests.property.evaluation.strategies import T0, calibration_pools, judge_specs, sha

POLICIES = st.sampled_from([DEFAULT_POLICY, EligibilityPolicy(min_n=120), EligibilityPolicy(min_qwk=0.7), EligibilityPolicy(min_failure_recall=0.99),
                            EligibilityPolicy(failure_criteria=(2,)), EligibilityPolicy(failure_criteria=()), EligibilityPolicy(validity_days=30)])


def variants(spec: JudgeConfigSpec) -> list[JudgeConfigSpec]:
    """Configurations that differ from `spec` in exactly one of the five fields: each is a different configuration."""
    return [dataclasses.replace(spec, model=spec.model + "-2"), dataclasses.replace(spec, prompt_hash=sha("edited " + spec.prompt_hash)),
            dataclasses.replace(spec, rubric_version="9.9"), dataclasses.replace(spec, criterion=spec.criterion % 6 + 1),
            dataclasses.replace(spec, k=spec.k + 2)]


def entries(logs: dict[str, CalibrationLog]) -> tuple[Calibration, ...]:
    return tuple(e for log in logs.values() for e in log.entries)


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I4", "pt-init")
@given(judge_specs(), POLICIES)
def test_with_no_calibration_nothing_is_eligible(spec: JudgeConfigSpec, policy: EligibilityPolicy) -> None:
    assert not eligible(spec, T0, (), policy) and not i4_eligible(spec, T0, (), policy)
    assert CalibrationLog(spec.hash).entries == ()


# --- pt-step ----------------------------------------------------------------------------------------------------------


@st.composite
def world(draw):
    """Configurations, their calibration logs (built directly, as J states) and the time."""
    specs = draw(st.lists(judge_specs(), min_size=1, max_size=4, unique_by=lambda s: s.hash))
    logs = {s.hash: CalibrationLog(s.hash, draw(calibration_pools(tuple(s for s in [s]), T0, eligible_bias=draw(st.booleans()))))
            for s in specs}
    for spec in specs:  # a pool may hold a stranger's calibration: keep each log to its own configuration (J)
        logs[spec.hash] = CalibrationLog(spec.hash, tuple(e for e in logs[spec.hash].entries if e.config_hash == spec.hash))
    return specs, logs, T0 + timedelta(days=draw(st.sampled_from([0, 10, 45, 59, 61, 100])))


def apply(logs: dict[str, CalibrationLog], spec: JudgeConfigSpec, command) -> dict[str, CalibrationLog]:
    log = logs.get(spec.hash, CalibrationLog(spec.hash))
    decision = log.decide(command)
    if isinstance(decision, tuple):
        for event in decision:
            log = log.evolve(event)
    return {**logs, spec.hash: log}


@pytest.mark.invariant("EVL-I4", "pt-step")
@given(world(), st.data(), POLICIES)
def test_every_command_leaves_eligibility_as_the_spec_states_it(state, data, policy) -> None:
    specs, logs, now = state
    for spec in specs:
        assert eligible(spec, now, entries(logs), policy) == i4_eligible(spec, now, entries(logs), policy)
    target = data.draw(st.sampled_from(specs))
    choice = data.draw(st.sampled_from(["record", "expire", "time", "edited"]))
    others_before = {s.hash: eligible(s, now, entries(logs), policy) for s in specs if s.hash != target.hash}
    if choice == "record":
        command = RecordCalibration(target, sha(f"set-{data.draw(st.integers(0, 2))}"), data.draw(st.sampled_from([50, 100, 130])),
                                    data.draw(st.sampled_from([0.4, 0.6, 0.9])), data.draw(st.sampled_from([None, 0.9, 0.95, 1.0])), now, policy)
        logs = apply(logs, target, command)
    elif choice == "expire":
        logs = apply(logs, target, ExpireCalibrations("drift", now))
    elif choice == "time":
        now = now + timedelta(days=data.draw(st.sampled_from([1, 30, 70])))
        others_before = {s.hash: eligible(s, now, entries(logs), policy) for s in specs if s.hash != target.hash}
    all_entries = entries(logs)
    for spec in specs:
        assert eligible(spec, now, all_entries, policy) == i4_eligible(spec, now, all_entries, policy), (choice, spec)
    for spec in specs:
        if spec.hash != target.hash:
            assert eligible(spec, now, all_entries, policy) == others_before[spec.hash], "another configuration's eligibility moved"
    for spec in specs:  # a configuration that differs in one field has no calibration, so it is not eligible, whatever the criterion's
        for other in variants(spec):
            if other.hash not in logs:
                assert not eligible(other, now, all_entries, policy), ("an edited configuration inherited a calibration", other)


@pytest.mark.invariant("EVL-I4", "pt-step")
@given(world(), POLICIES, st.sampled_from([0, 59, 60, 61]))
def test_a_calibration_stops_counting_at_its_expiry_and_a_drift_alarm_stops_it_at_once(state, policy, days: int) -> None:
    specs, _, now = state
    spec = specs[0]
    fresh = apply({}, spec, RecordCalibration(spec, sha("fresh"), 500, 1.0, 1.0, now, policy))  # alone: the world's own entries may outlive it
    assert eligible(spec, now + timedelta(days=days), entries(fresh), policy) == (days < policy.validity_days)
    ended = apply(fresh, spec, ExpireCalibrations("drift", now))
    assert all(e.expired for e in entries(ended) if e.config_hash == spec.hash)
    assert not eligible(spec, now, entries(ended), policy)


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class EligibilityTrace(RuleBasedStateMachine):
    """Random histories. `ghost` holds the calibrations as the test computed them from the commands, outside the implementation."""

    specs = st.sampled_from([JudgeConfigSpec("m", sha("p1"), "2.0", c, k) for c in (1, 4, 5) for k in (1, 3)])

    def __init__(self) -> None:
        super().__init__()
        self.logs: dict[str, CalibrationLog] = {}
        self.ghost: list[Calibration] = []
        self.known: dict[str, JudgeConfigSpec] = {}
        self.now = T0
        self.policy = DEFAULT_POLICY

    @rule(spec=specs, n=st.sampled_from([50, 100, 200]), qwk=st.sampled_from([0.5, 0.6, 0.9]), recall=st.sampled_from([None, 0.9, 0.95, 1.0]))
    def calibrate(self, spec: JudgeConfigSpec, n: int, qwk: float, recall) -> None:
        self.known[spec.hash] = spec
        before = len(self.logs.get(spec.hash, CalibrationLog(spec.hash)).entries)
        self.logs = apply(self.logs, spec, RecordCalibration(spec, sha("set"), n, qwk, recall, self.now, self.policy))
        if len(self.logs[spec.hash].entries) > before:
            self.ghost.append(Calibration(spec.hash, spec.criterion, sha("set"), n, qwk, recall, self.now,
                                          self.now + timedelta(days=self.policy.validity_days)))
        elif len(self.logs[spec.hash].entries) == before:
            assert any(g.config_hash == spec.hash and (g.n, g.qwk, g.failure_recall) == (n, qwk, recall) for g in self.ghost)  # a repeat

    @rule(spec=specs)
    def drift_alarm(self, spec: JudgeConfigSpec) -> None:
        self.known[spec.hash] = spec
        self.logs = apply(self.logs, spec, ExpireCalibrations("drift", self.now))
        self.ghost = [dataclasses.replace(g, expired=True) if g.config_hash == spec.hash else g for g in self.ghost]

    @rule(days=st.sampled_from([1, 30, 59, 61]))
    def advance(self, days: int) -> None:
        self.now = self.now + timedelta(days=days)

    @invariant()
    def eligibility_is_the_specs(self) -> None:
        for spec in self.known.values():
            assert eligible(spec, self.now, entries(self.logs), self.policy) == i4_eligible(spec, self.now, tuple(self.ghost), self.policy)
            for other in variants(spec):
                if other.hash not in self.known:
                    assert not eligible(other, self.now, entries(self.logs), self.policy)


TestEligibilityTrace = EligibilityTrace.TestCase
TestEligibilityTrace.pytestmark = [pytest.mark.invariant("EVL-I4", "pt-trace")]
