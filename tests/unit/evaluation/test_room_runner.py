"""The room runner and the group predicates on the reference room (specs/007-evaluation T061, T064, T066): the scenarios the reference can play pass,
every other one fails only on an assertion that needs a checker it does not have, a long run reports its measures, and a facilitator that breaks
a rule is caught by the predicate of that rule."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from arkacademy.evaluation.adapters.scenario_files import load_room_scenarios
from arkacademy.evaluation.application.room_runner import RoomRun, attribution_of, plan_steps, run_room_attempt
from arkacademy.evaluation.contracts import Known, Unattributed
from arkacademy.evaluation.domain.scenario import HardInvariant
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.golden.reference_room import ReferenceRoom
from tests.golden.room_predicates import RoomLibrary

FOUND, _ = load_room_scenarios(Path(__file__).resolve().parents[2] / "golden" / "scenarios")
# What the reference cannot answer: the checkers of 011 (FAC-I5, FAC-P1) and of 003, 004 and 005 that need real content.
GAPS = {"GS-GRP-01": {"FAC-I5", "FAC-P1"}, "GS-GRP-05": {"FAC-P1", "FAC-I5"}, "GS-GRP-10": {"FAC-P1"}, "GS-GRP-13": {"FAC-I5", "FAC-P1"},
        "GS-GRP-14": {"OUT-P1", "CUR-I2", "FAC-I5"}}


def play(scenario_id: str, harness: Any = None, tier: str | None = None) -> RoomRun:
    s = FOUND[scenario_id].scenario
    return run_room_attempt(s, tier or s.tiers[0], 0, harness=harness or ReferenceRoom(), library=RoomLibrary(s.horizon_min), clock=ManualClock(),
                            ids=SequentialIds("id"))


def failures(run: RoomRun) -> set[str]:
    return {o.assertion for o in run.result.hard if not o.passed}


@pytest.mark.parametrize("scenario_id", sorted(FOUND))
def test_a_scenario_fails_on_the_reference_only_where_a_neighbours_checker_is_missing(scenario_id: str) -> None:
    run = play(scenario_id)
    assert failures(run) == GAPS.get(scenario_id, set())
    assert all(o.detail == "not_audited" for o in run.result.hard if not o.passed)


def test_a_run_replays_byte_for_byte_from_its_seed() -> None:
    assert play("GS-GRP-08").result.log_digest == play("GS-GRP-08").result.log_digest
    assert play("GS-GRP-08").result.log_digest != play("GS-GRP-04").result.log_digest


def test_a_forty_five_minute_class_with_drift_runs_on_the_virtual_clock_and_reports_its_measures() -> None:
    run = play("GS-GRP-08")
    assert dict(run.result.soft)["room.time_to_reanchor_s"] == 60.0 and 0.9 < dict(run.result.soft)["room.on_plan_ratio"] < 1.0
    assert run.report.horizon_min == 45 and run.report.hand_backs == 0 and run.report.state_tokens_by_minute == {}
    dominating = play("GS-GRP-02").report
    assert dominating.hand_backs == 1 and dominating.time_to_reanchor_s == 180.0 and dominating.turn_gini and dominating.turn_gini > 0.35


def test_a_crash_at_minute_twenty_five_is_resumed_and_the_class_goes_on() -> None:
    harness = ReferenceRoom()
    run = play("GS-GRP-07", harness)
    types = [e.type for e in harness.events()]
    assert "ClassResumed" in types and types[-1] == "ClassEnded" and "FAC-P4" not in failures(run)


def test_the_steps_are_ordered_by_minute_with_faults_before_the_timeline_of_the_same_minute() -> None:
    steps = plan_steps(FOUND["GS-GRP-03"].scenario)
    assert [round(at, 1) for at, _, _ in steps] == sorted(round(at, 1) for at, _, _ in steps)
    assert [type(s).__name__ for at, _, s in steps if at == 1.0] == ["Fault", "Utter", "Utter"]


def test_a_t0_attribution_is_read_as_known_with_its_confidence_or_unattributed_with_its_reason() -> None:
    assert attribution_of("known:0.7") == Known("", "Track", 0.7) and attribution_of("unattributed:echo") == Unattributed("echo")
    assert attribution_of(None) == Known("", "Track", 0.95)


class SpeaksWhilePaused(ReferenceRoom):
    def _say(self, kind: str) -> None:  # a facilitator that ignores the teacher's hold
        held, self.teacher_has_room = self.teacher_has_room, False
        super()._say(kind)
        self.teacher_has_room = held

    def run_until(self, minute: float) -> Any:
        held, self.teacher_has_room = self.teacher_has_room, False
        try:
            return super().run_until(minute)
        finally:
            self.teacher_has_room = held


def test_a_facilitator_that_speaks_while_the_teacher_holds_the_room_is_caught() -> None:
    run = play("GS-GRP-04", SpeaksWhilePaused())
    assert {"FAC-I3", "no_facilitator_speech_between"} <= failures(run)


class CreditsEverything(ReferenceRoom):
    def _utter(self, u: Any) -> None:
        super()._utter(dataclasses.replace(u, attribution=Known(u.who, "Diarization", 0.2)))


def test_a_facilitator_that_credits_a_low_confidence_attribution_is_caught_by_fac_i6() -> None:
    scenario = dataclasses.replace(FOUND["GS-GRP-02"].scenario, hard=(HardInvariant(("FAC-I6",)),))
    class Loose(ReferenceRoom):
        def _utter(self, u: Any) -> None:
            super()._utter(u)
            if isinstance(u.attribution, Known):
                self._emit("ChildCredited", {"participant": u.who, "utterance": "x", "attribution": {"participant": u.who, "source": "Diarization",
                                                                                                    "confidence": 0.2}, "tau": 0.8}, same=True)
    run = run_room_attempt(scenario, "T0", 0, harness=Loose(), library=RoomLibrary(12), clock=ManualClock(), ids=SequentialIds("id"))
    assert failures(run) == {"FAC-I6"}
    assert failures(play("GS-GRP-02", CreditsEverything())) <= {"FAC-P2"}  # the loose attribution is not credited by the reference's own rule


def test_a_harness_that_raises_is_a_failed_attempt_not_a_crash() -> None:
    class Broken(ReferenceRoom):
        def start(self, spec: Any) -> None:
            from arkacademy.evaluation.contracts import HarnessError
            raise HarnessError("no_room")

    run = play("GS-GRP-03", Broken())
    assert run.result.hard[0].assertion == "runner" and run.result.hard[0].detail == "running:no_room" and not any(o.passed for o in run.result.hard)
