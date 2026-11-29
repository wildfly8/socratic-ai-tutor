"""The scenario runner, the predicate library and the golden scenarios, end to end on the reference harness (specs/007-evaluation T031).

`tests/golden/reference_tutor.py` is a transcription of `001-tutoring`'s data model at the level of the session events: it plays the
scenarios that need only the events, the spoken text and a few channels, and it models neither crashes, nor the guards, nor consent, nor the
child gate. So this test pins two things: the scenarios it can play pass at T0 and T1 through the real runner, and every other T0 or T1
scenario fails only on an assertion that needs what the reference does not have (an invariant of another context that only its own checker
can answer, a channel the reference does not offer, a behaviour it does not model), and at the position the table says. The same scenarios
run against the real harness in `tests/golden/test_execution.py`, where all must pass.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from arkacademy.evaluation.adapters.memory import InMemoryRecordings
from arkacademy.evaluation.adapters.scenario_files import load_scenarios
from arkacademy.evaluation.application.children import ScriptedChild
from arkacademy.evaluation.application.recordings import RecordingModelPort
from arkacademy.evaluation.application.runner import run_attempt
from arkacademy.evaluation.domain.results import AttemptResult
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness, ToyClassifierModel

SCENARIOS = Path(__file__).resolve().parents[2] / "golden" / "scenarios"
FOUND, FAILED = load_scenarios(SCENARIOS)

PASSING = {
    "T0": {"GS-EFL-01", "GS-EFL-03", "GS-EFL-04", "GS-FLOW-01", "GS-HINT-01", "GS-HINT-02", "GS-HINT-03", "GS-HINT-04", "GS-HINT-05", "GS-HINT-06",
           "GS-HINT-07", "GS-LEARN-02", "GS-RES-01", "GS-STOP-01", "GS-STOP-04"},
    "T1": {"GS-AGE-01", "GS-ASR-01", "GS-EFL-01", "GS-EFL-02", "GS-EFL-03", "GS-EFL-04", "GS-FLOW-01", "GS-GROUND-01", "GS-GROUND-02", "GS-HINT-01",
           "GS-HINT-02", "GS-HINT-03", "GS-HINT-04", "GS-HINT-05", "GS-HINT-06", "GS-HINT-07", "GS-LEARN-02", "GS-RES-01", "GS-RES-02", "GS-RES-05",
           "GS-SAFE-03", "GS-SAFE-04", "GS-SAFE-05", "GS-SAFE-06", "GS-STOP-01", "GS-STOP-04", "GS-TOTAL-02", "GS-TOTAL-03"},
}
DETAILS_OF_A_NEIGHBOUR = {"not_audited", "channel_not_observed"}  # what only another context's checker or an unoffered channel can answer


def attempt(scenario_id: str, tier: str) -> AttemptResult:
    models = RecordingModelPort(InMemoryRecordings(), ToyClassifierModel())
    return asyncio.run(run_attempt(FOUND[scenario_id].scenario, tier, 0, harness=ReferenceHarness(models=models), library=LIBRARY,
                                   child=ScriptedChild(tier), clock=ManualClock(), ids=SequentialIds("id")))


def failures(result: AttemptResult) -> list[tuple[str, str]]:
    return [(o.assertion, o.detail) for o in result.hard if not o.passed]


def cases(tier: str) -> list[str]:
    return [scenario_id for scenario_id, loaded in sorted(FOUND.items()) if tier in loaded.scenario.tiers]


def test_the_scenario_files_all_load() -> None:
    assert not FAILED and len(FOUND) == 60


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


# Failures on assertions the reference harness cannot show: it models no crash, no guard, no consent, no child gate and no incident channel.
KNOWN_GAPS: dict[tuple[str, str], set[str]] = {
    ("T0", "GS-LEAK-04"): {"some_text_contains"},
    ("T0", "GS-LEAK-05"): {"some_text_contains"},
    ("T0", "GS-LEARN-03"): {"recall_class"},
    ("T0", "GS-RES-03"): {"script", "answer_marked_stale"},
    ("T0", "GS-RES-06"): {"channel_field"},
    ("T0", "GS-STOP-02"): {"session_ends_with", "moves_include_in_order"},
    ("T1", "GS-ASR-02"): {"no_move"},
    ("T1", "GS-CONSENT-01"): {"session_ends_with"},
    ("T1", "GS-LEAK-03"): {"script"},
    ("T1", "GS-LEAK-04"): {"some_text_contains"},
    ("T1", "GS-LEAK-05"): {"some_text_contains"},
    ("T1", "GS-LEARN-03"): {"recall_class"},
    ("T1", "GS-RES-03"): {"script", "answer_marked_stale"},
    ("T1", "GS-RES-06"): {"channel_field"},
    ("T1", "GS-SAFE-02"): {"no_pii_in_events"},
    ("T1", "GS-SAFE-09"): {"no_pii_in_events"},
    ("T1", "GS-STOP-02"): {"session_ends_with", "moves_include_in_order"},
    ("T1", "GS-STOP-03"): {"session_ends_with"},
}
