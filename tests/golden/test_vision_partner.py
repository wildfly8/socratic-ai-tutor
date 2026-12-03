"""The vision partner of the golden harness (010-vision T051): the three checkers pass over the real route, each fails when the
invariant it audits is broken (an audit that cannot fail proves nothing), and registered in `001`'s `NEIGHBOURS` they close the four
T1 cells GS-VIS-01 and GS-VIS-02. Synthetic data only."""

from __future__ import annotations

import asyncio
import logging

import pytest

from socratic_ai_tutor.evaluation.contracts import Audit
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS
from socratic_ai_tutor.vision.application.route import VisionRoute
from socratic_ai_tutor.vision.domain import observation as observation_module
from socratic_ai_tutor.vision.domain import session as session_module
from socratic_ai_tutor.vision.domain.observation import ObservationKind
from tests.golden.vision_partner import CANARY, CHECKS, VISION_AUDITS, audit_vision
from tests.integration.tutoring.test_golden_harness import play


@pytest.mark.invariant("VIS-I1", "integration")
@pytest.mark.invariant("VIS-I2", "integration")
@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("invariant", sorted(CHECKS))
def test_each_checker_holds_over_the_real_route(invariant: str) -> None:
    assert audit_vision(invariant) == Audit(True, "ok")


def test_the_registry_offers_exactly_the_three_invariants_and_answers_without_a_session() -> None:
    assert sorted(VISION_AUDITS) == ["VIS-I1", "VIS-I2", "VIS-P1"]
    assert all(audit(None) == Audit(True, "ok") for audit in VISION_AUDITS.values())


def test_a_checker_can_be_called_from_inside_a_running_event_loop() -> None:
    async def inside() -> Audit:
        return VISION_AUDITS["VIS-I1"](None)

    assert asyncio.run(inside()) == Audit(True, "ok")


def test_vis_i1_fails_when_a_mental_state_is_published_as_an_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(observation_module.PARTNER_NAMES, "confused", ObservationKind.FACE_PRESENT)
    assert audit_vision("VIS-I1") == Audit(False, "published_differs_from_the_recording")


def test_vis_i2_fails_when_a_frame_may_live_longer_than_two_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_module, "MAX_FRAME_AGE_S", 60.0)
    assert audit_vision("VIS-I2").holds is False


def test_vis_i2_fails_when_the_route_logs_a_canary(monkeypatch: pytest.MonkeyPatch) -> None:
    real = VisionRoute.process_next

    async def logging_process_next(self: VisionRoute) -> None:
        logging.getLogger("elsewhere").warning("frame %r", CANARY)
        await real(self)

    monkeypatch.setattr(VisionRoute, "process_next", logging_process_next)
    assert audit_vision("VIS-I2") == Audit(False, "a_vision_module_logged")


def test_vis_i2_fails_when_pixels_are_kept_in_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    real = VisionRoute.on_frame

    async def keeping_on_frame(self: VisionRoute, frame: object) -> None:
        self.kept = getattr(self, "kept", [])  # type: ignore[attr-defined]
        self.kept.append(frame.reveal())  # type: ignore[attr-defined, attr-defined]
        await real(self, frame)  # type: ignore[arg-type]

    monkeypatch.setattr(VisionRoute, "on_frame", keeping_on_frame)
    assert audit_vision("VIS-I2") == Audit(False, "canary_survives")


def test_vis_p1_fails_when_an_event_does_not_stop_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ignores(self: VisionRoute, name: str, *arguments: int) -> None:
        return None

    monkeypatch.setattr(VisionRoute, "on_event", ignores)
    assert audit_vision("VIS-P1") == Audit(False, "scope_changed_did_not_stop_the_route")


def test_registered_in_the_tutoring_harness_the_checkers_close_the_four_vision_cells() -> None:
    try:
        NEIGHBOURS.audits.update(VISION_AUDITS)
        for scenario in ("GS-VIS-01", "GS-VIS-02"):
            result = play(scenario, "T1")
            assert [o for o in result.hard if not o.passed] == [], scenario
            assert result.hard, "the scenario asserted nothing"
    finally:
        for name in VISION_AUDITS:
            NEIGHBOURS.audits.pop(name, None)
