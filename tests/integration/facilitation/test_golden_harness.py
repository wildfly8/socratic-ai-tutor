"""`011`'s adapter of the evaluation's facilitation harness (specs/011-facilitation T060; specs/007-evaluation contracts/facilitation-harness.md): the
conformance checks of `tests/golden/test_room_harness_contract.py` run against `make_harness`, and the 16 scenarios of the family GRP are played
by the real aggregate and runner over the virtual clock. The scenarios that fail are pinned, each for the one reason that names what is owed:
every one fails only on an invariant that another context's own checker answers (`not_audited`: unobserved fails, never passes)."""

from __future__ import annotations

from pathlib import Path

import pytest

from arkacademy.evaluation.adapters.scenario_files import load_room_scenarios
from arkacademy.evaluation.application.room_runner import RoomRun, run_room_attempt
from arkacademy.facilitation.adapters.golden_harness import make_harness
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.golden.room_predicates import RoomLibrary
from tests.golden.test_room_harness_contract import CHECKS

FOUND, _ = load_room_scenarios(Path(__file__).resolve().parents[2] / "golden" / "scenarios")

# What `011` cannot answer for the neighbours: SAF-P1 and the guardian's notice (005), FAM-I1..I3 and FAM-P2 (004's checkers on the real gate), PLT-P2 (009),
# OUT-P1 and CUR-I2 (008 and 003 over real content), VOX-I3 (006's retention check), VIS-P1 (010). The adapter offers none of them.
OWED = {
    "GS-GRP-05": {"SAF-P1", "FAM-I3"}, "GS-GRP-06": {"FAM-I1", "VOX-I3"}, "GS-GRP-09": {"FAM-P2", "PLT-P2"}, "GS-GRP-10": {"SAF-P1"},
    "GS-GRP-13": {"PLT-P2"}, "GS-GRP-14": {"OUT-P1", "CUR-I2"}, "GS-GRP-15": {"VIS-P1"}, "GS-GRP-16": {"FAM-I2", "FAM-I3"},
}


def play(scenario_id: str, harness: object = None) -> RoomRun:
    s = FOUND[scenario_id].scenario
    return run_room_attempt(s, s.tiers[0], 0, harness=harness or make_harness(), library=RoomLibrary(s.horizon_min), clock=ManualClock(),  # type: ignore[arg-type]
                            ids=SequentialIds("id"))


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("check_"))
def test_the_adapter_meets_the_harness_contract(check) -> None:  # type: ignore[no-untyped-def]
    check(make_harness)


@pytest.mark.parametrize("scenario_id", sorted(FOUND))
def test_a_scenario_fails_only_where_a_neighbours_checker_is_owed(scenario_id: str) -> None:
    run = play(scenario_id)
    failed = {o.assertion for o in run.result.hard if not o.passed}
    assert failed == OWED.get(scenario_id, set()), scenario_id
    assert all(o.detail == "not_audited" for o in run.result.hard if not o.passed)


def test_eight_of_the_sixteen_scenarios_pass_outright() -> None:
    assert sorted(set(FOUND) - set(OWED)) == ["GS-GRP-01", "GS-GRP-02", "GS-GRP-03", "GS-GRP-04", "GS-GRP-07", "GS-GRP-08", "GS-GRP-11", "GS-GRP-12"]


def test_a_run_replays_byte_for_byte() -> None:
    assert play("GS-GRP-08").result.log_digest == play("GS-GRP-08").result.log_digest != play("GS-GRP-04").result.log_digest


def test_a_class_of_forty_five_minutes_with_drift_reanchors_and_keeps_its_plan() -> None:
    run = play("GS-GRP-08")
    soft = dict(run.result.soft)
    assert soft["room.time_to_reanchor_s"] == 60.0 and soft["room.on_plan_ratio"] > 0.9 and run.report.horizon_min == 45


def test_a_dominating_child_takes_the_ladder_to_the_hand_back_and_the_teacher_is_alerted() -> None:
    h = make_harness()
    run = play("GS-GRP-02", h)
    assert run.report.hand_backs <= 1 and dict(run.result.soft)["room.time_to_reanchor_s"] <= 90
    assert h.channels().get("teacher_alerts") is not None and h.channels().get("guardian_notices") is None


def test_a_crash_at_minute_twenty_five_is_resumed_and_the_class_goes_on() -> None:
    h = make_harness()
    run = play("GS-GRP-07", h)
    types = [e.type for e in h.events()]
    assert "ClassResumed" in types and all(o.passed for o in run.result.hard)
    assert h.audits().get("FAC-P4") is not None and h.audits().get("FAC-P4").holds  # type: ignore[union-attr]


def test_a_removed_child_is_never_invited_again_and_the_reading_of_the_log_is_in_the_published_language() -> None:
    h = make_harness()
    play("GS-GRP-06", h)
    events = h.events()
    cut = next(i for i, e in enumerate(events) if e.type == "ParticipantRemoved")
    assert not any(e.payload.get("participant") == events[cut].payload["participant"] for e in events[cut + 1:] if e.type in ("TurnOpened", "ChildCredited"))
    assert all(isinstance(e.payload.get("eligible"), bool) for e in events if e.type in ("ChildAdmitted", "ParticipantRemoved", "EligibilityChanged"))
    assert not any("text" in e.payload for e in events if e.type == "SpeechObserved")


def test_an_echo_is_excluded_before_the_runner_and_credits_nobody() -> None:
    h = make_harness()
    run = play("GS-GRP-12", h)
    assert all(o.passed for o in run.result.hard) and not any(e.type == "ChildCredited" for e in h.events())
