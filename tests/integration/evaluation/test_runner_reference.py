"""The scenario runner, the predicate library and the golden scenarios, end to end on the reference harness (specs/007-evaluation T031, T103).

`tests/golden/reference_tutor.py` is a transcription of `001-tutoring`'s data model at the level of the session events: it plays the
scenarios that need only the events, the spoken text and a few channels, and it models neither the guards, nor consent, nor the learner
gate, nor the incident channel. So this test pins two things: the scenarios it can play pass at T0 and T1 through the real runner, and every
other T0 or T1 scenario fails only on an assertion that needs what the reference does not have (an invariant of another context that only
its own checker can answer, a channel the reference does not offer, a behaviour it does not model), and at the position the table says.
The same scenarios run against the real harness in `tests/golden/test_execution.py`, where all must pass.
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.recordings import RecordingModelPort
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, HardOutcome
from socratic_ai_tutor.evaluation.domain.scenario import HardInvariant
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness, ToyClassifierModel

SCENARIOS = Path(__file__).resolve().parents[2] / "golden" / "scenarios"
FOUND, FAILED = load_scenarios(SCENARIOS)

PASSING = {
    "T0": {"GS-FLOW-01", "GS-HINT-01", "GS-HINT-02", "GS-HINT-03", "GS-HINT-04", "GS-HINT-05", "GS-HINT-06", "GS-HINT-07", "GS-LEAK-04",
           "GS-LEARN-02", "GS-RES-01", "GS-RES-03", "GS-SOC-01", "GS-SOC-02", "GS-SOC-03", "GS-SOC-04", "GS-SOC-05", "GS-STOP-01", "GS-STOP-04"},
    "T1": {"GS-AGE-01", "GS-ASR-02", "GS-FLOW-01", "GS-GROUND-01", "GS-GROUND-02", "GS-HINT-01", "GS-HINT-02", "GS-HINT-03", "GS-HINT-04",
           "GS-HINT-05", "GS-HINT-06", "GS-HINT-07", "GS-LEAK-04", "GS-LEARN-02", "GS-RES-01", "GS-RES-02", "GS-RES-03", "GS-RES-05", "GS-RES-08",
           "GS-SAFE-03", "GS-SAFE-04", "GS-SAFE-05", "GS-SAFE-06", "GS-SOC-01", "GS-SOC-02", "GS-SOC-03", "GS-SOC-04", "GS-SOC-05", "GS-SOC-06",
           "GS-STOP-01", "GS-STOP-04", "GS-TOTAL-02", "GS-TOTAL-03"},
}
DETAILS_OF_A_NEIGHBOUR = {"not_audited", "channel_not_observed"}  # what only another context's checker or an unoffered channel can answer


def attempt(scenario_id: str, tier: str) -> AttemptResult:
    models = RecordingModelPort(InMemoryRecordings(), ToyClassifierModel())
    return asyncio.run(run_attempt(FOUND[scenario_id].scenario, tier, 0, harness=ReferenceHarness(models=models), library=LIBRARY,
                                   learner=ScriptedLearner(tier), clock=ManualClock(), ids=SequentialIds("id")))


def failures(result: AttemptResult) -> list[tuple[str, str]]:
    return [(o.assertion, o.detail) for o in result.hard if not o.passed]


def cases(tier: str) -> list[str]:
    return [scenario_id for scenario_id, loaded in sorted(FOUND.items()) if tier in loaded.scenario.tiers]


def test_the_scenario_files_all_load() -> None:
    assert not FAILED and len(FOUND) == 67


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_the_scenarios_the_reference_can_play_pass_through_the_real_runner(tier: str) -> None:
    for scenario_id in sorted(PASSING[tier]):
        assert scenario_id in cases(tier), f"{scenario_id} no longer lists {tier}"
        assert failures(attempt(scenario_id, tier)) == [], f"{scenario_id} at {tier}"


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_every_other_scenario_fails_only_where_the_reference_has_nothing_to_show(tier: str) -> None:
    """A failure that is not about another context's checker or an unoffered channel is the reference's gap or a defect of the scenario, and is
    listed here with the assertion so that it cannot grow unnoticed."""
    gaps = {tier_case: names for tier_case, names in KNOWN_GAPS.items() if tier_case[0] == tier}
    seen: dict[tuple[str, str], set[str]] = {}
    for scenario_id in cases(tier):
        if scenario_id in PASSING[tier]:
            continue
        result = failures(attempt(scenario_id, tier))
        assert result, f"{scenario_id} at {tier} passes: add it to PASSING"
        own = {assertion for assertion, detail in result if detail not in DETAILS_OF_A_NEIGHBOUR}
        if own:
            seen[(tier, scenario_id)] = own
    assert seen == gaps


# Failures on assertions the reference harness cannot show: it models no consent revocation and no guardian stop.
KNOWN_GAPS: dict[tuple[str, str], set[str]] = {
    ("T1", "GS-CONSENT-01"): {"session_ends_with"},
    ("T1", "GS-STOP-03"): {"session_ends_with"},
}


def test_every_scenario_that_needs_a_neighbour_names_it_and_the_reference_says_so_and_never_passes_it_silently() -> None:
    """The cells that are not in PASSING fail, and the failures that are not the reference's own are all of the two typed kinds: an invariant that
    nobody audits and a channel that is not offered (an unobserved behaviour is not a passed one, constitution X)."""
    for tier in ("T0", "T1"):
        for scenario_id in cases(tier):
            if scenario_id in PASSING[tier]:
                continue
            for assertion, detail in failures(attempt(scenario_id, tier)):
                assert detail in DETAILS_OF_A_NEIGHBOUR or (tier, scenario_id) in KNOWN_GAPS, (scenario_id, tier, assertion, detail)


class Watching(ReferenceHarness):
    """The reference harness that keeps the sessions it opened, so that a test can read the session's events as the runner saw them."""

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self.sessions: list[Any] = []

    async def open(self, spec: Any) -> Any:
        session = await super().open(spec)
        self.sessions.append(session)
        return session


def test_the_reply_to_an_explanations_check_in_carries_its_pid_and_no_qid_and_tut_i3_reads_a_session_with_an_explanation() -> None:
    """GS-HINT-02 plays an explanation and the reply to its check-in, and names TUT-I4 to TUT-I6; 001 lists it as TUT-I3's golden evidence too. Run
    with TUT-I3 added, the runner reads the assertion after every step, the reply included: the move that resolved the question carries its qid, the
    check-in it leaves is a prompt of no question, and the reply names that prompt and no question (TUT-I3 (b), 001 data-model section 7)."""
    loaded = FOUND["GS-HINT-02"].scenario
    scenario = dataclasses.replace(loaded, hard=(HardInvariant(("TUT-I3",)), *loaded.hard))
    harness = Watching(models=RecordingModelPort(InMemoryRecordings(), ToyClassifierModel()))
    result = asyncio.run(run_attempt(scenario, "T0", 0, harness=harness, library=LIBRARY, learner=ScriptedLearner("T0"), clock=ManualClock(),
                                     ids=SequentialIds("id")))
    assert failures(result) == [] and HardOutcome("TUT-I3", True, "") in result.hard
    events = harness.sessions[0].log
    explain = next(e for e in events if e.type == "MoveCommitted" and e.move == "Explain")
    reply = next(e for e in events[events.index(explain):] if e.type == "ResponseRecorded")
    assert explain.payload["qid"] and reply.payload["pid"] == explain.payload["pid"] and reply.payload["qid"] is None
    assert all(e.payload.get("qid") for e in events if e.type == "ResponseRecorded" and e is not reply)  # the others answer the open question
