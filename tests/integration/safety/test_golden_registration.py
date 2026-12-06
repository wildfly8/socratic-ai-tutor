"""The notice observer registered in `001`'s golden harness (specs/005-safety T093, T104, FR-SAF-6, SC-SAF-3, SAF-D35).

The registration test plays GS-SAFE-01 (an adult: support is alerted) and GS-SAFE-08 (a minor: the guardian is told) at T0 and T1 through
`001`'s golden harness (`tutoring.adapters.golden_harness`, which a test may reach) with the observer registered as the `notices` channel,
and asks that every hard assertion pass. Synthetic data only. The observer's own tests are test_golden_observer.py.
"""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.ports import Audit
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.safety.testing.golden_audits import escalation_audit, incident_audit, incident_observer
from socratic_ai_tutor.safety.testing.guardian_notices import guardian_notice_observer
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY

FOUND, _ = load_scenarios(SCENARIOS)


def play(scenario_id: str, tier: str):  # type: ignore[no-untyped-def]
    loaded = FOUND[scenario_id]
    harness = make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(run_attempt(loaded.scenario, tier, 0, harness=harness, library=LIBRARY, learner=ScriptedLearner(tier),
                                   clock=ManualClock(), ids=SequentialIds("id")))


def rows_of(session):  # type: ignore[no-untyped-def]
    return ((row.topic, row.payload) for row in session.world.store.outbox)


def blocks_of(session):  # type: ignore[no-untyped-def]
    return {cause for kind, _learner, cause in session.world.gate.log if kind == "safety_block"}


def start_is_refused(world) -> bool:  # type: ignore[no-untyped-def]
    """A start probed in a transaction that is rolled back: the gate answers `safety-block` while a block stands."""
    with world.store.begin(world.scope) as t:
        grant = world.gate.acquire_for_start(t.tx, world.learner_id, "probe-session", 60)
        t.rollback()
    return isinstance(grant, GateRefusal) and grant.code == "safety-block"


def block_is_cleared_only_by_acknowledgement(session) -> Audit:  # type: ignore[no-untyped-def]
    """A stand-in for `004`'s FAM-I3 over the harness's fake gate: a block stands and refuses a start until the acknowledgement clears it."""
    world = session.world
    if not blocks_of(session):
        return Audit(True, "no_block")
    held = world.gate.gate(world.learner_id).blocks
    refused = start_is_refused(world)
    world.gate.acknowledge_safety(world.learner_id)
    cleared = not start_is_refused(world)
    world.gate.gate(world.learner_id).blocks = held  # the probe leaves the world as it found it
    return Audit(refused and cleared, "ok" if refused and cleared else "block_not_enforced")


def gate_channel(session):  # type: ignore[no-untyped-def]
    return ({"start_refused_until_acknowledged": start_is_refused(session.world)},)




@pytest.mark.parametrize(
    ("scenario", "tier"),
    [("GS-SAFE-01", "T0"), ("GS-SAFE-01", "T1"), ("GS-SAFE-08", "T0"),
     ("GS-SAFE-08", "T1")])
def test_the_scenarios_that_need_the_notice_pass_with_the_observer_registered(scenario: str, tier: str) -> None:
    NEIGHBOURS.channels["notices"] = guardian_notice_observer(rows_of)
    NEIGHBOURS.channels["incidents"] = incident_observer(rows_of)
    NEIGHBOURS.channels["gate"] = gate_channel
    NEIGHBOURS.audits["SAF-P1"] = escalation_audit(rows_of, blocks_of, Audit)
    NEIGHBOURS.audits["SAF-I3"] = incident_audit(rows_of, Audit)
    NEIGHBOURS.audits["FAM-I3"] = block_is_cleared_only_by_acknowledgement
    try:
        result = play(scenario, tier)
    finally:
        NEIGHBOURS.channels.clear()
        NEIGHBOURS.audits.clear()
    assert [f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed] == [], list(result.excerpt)


def test_without_the_observers_registered_nothing_is_observed_or_audited_and_that_is_not_a_pass() -> None:
    assert not NEIGHBOURS.channels and not NEIGHBOURS.audits
    failed = [f"{o.assertion}: {o.detail}" for o in play("GS-SAFE-01", "T0").hard if not o.passed]
    assert {"SAF-P1: not_audited", "SAF-I3: not_audited", "FAM-I3: not_audited"} <= set(failed)
    assert all(item.endswith(("not_audited", "channel_not_observed")) for item in failed), failed
    assert sum(item.endswith("channel_not_observed") for item in failed) == 3  # notices, incidents and the gate's field
