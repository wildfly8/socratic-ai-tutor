"""VIS-P1 by example, for adult learners and for minors (010-vision T062, FR-VIS-8; spec scenario 4): the capture guard has no input
that says who consented, because it needs none. For an adult the consent in the gate token is the learner's own, for a minor it is
the verified guardian's (`004`); each is one conjunct of the guard, and the deployment's gate, which only the owner opens
(AGENTS.md), is another. So:

* a learner's own `vision` consent with the gate closed captures nothing: no batch arms the session, the camera is never turned on,
  no frame is held and none is offered to the partner, however often the gate is read again;
* consent withdrawn by the learner (an adult, for themselves) or by a minor's guardian stops the next batch: the camera is turned
  off, every frame held is dropped, and nothing goes to the partner after it.

The gate here is a stand-in that hands out the tokens `004`'s gate would (`GateToken` with the learner's band) to the real
`FamilyGateReader`; the real gate, with PostgreSQL, is `tests/integration/vision/test_capture_guard_real_gate.py`. Synthetic ids
only, no frame, no learner."""

from __future__ import annotations

import asyncio
import itertools
from contextlib import nullcontext
from dataclasses import replace
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import BAND_ADULT, BAND_MINOR, GateToken
from socratic_ai_tutor.vision.adapters.family_gate import FamilyGateReader
from socratic_ai_tutor.vision.domain.session import (
    CallPartner,
    CameraOff,
    CameraOn,
    Drop,
    GateView,
    Refused,
    VisionSession,
    capture_guard,
)

pytestmark = [pytest.mark.invariant("VIS-P1", "unit")]

LEARNER = "learner-synthetic-1"
CORE_AND_VISION = frozenset({"core", "vision"})
HOLDERS = [
    pytest.param(BAND_ADULT, id="an-adults-own-consent"),
    pytest.param(BAND_MINOR, id="a-guardians-consent-for-a-minor"),
]
WITHDRAWALS = ["revoked", "vision-removed", "deleted"]
NOT_ARMED = Refused("camera_on", "the capture guard has not passed")


def consenting(band: str, scopes: frozenset[str] = CORE_AND_VISION, epoch: int = 1) -> GateToken:
    """The token of a learner whose account holder (the learner, or the guardian of a minor) consented to `scopes`."""
    return GateToken(consent_granted=True, scopes=scopes, consent_epoch=epoch, learner_id=LEARNER, consent_status="granted", band=band)


def withdrawn(band: str, how: str) -> GateToken:
    """The token after the account holder withdrew: a revocation or a deletion leaves no scope, a scope change leaves `core`."""
    if how == "vision-removed":
        return consenting(band, frozenset({"core"}), epoch=2)
    status = "revoked" if how == "revoked" else "deleted"
    return GateToken(consent_granted=False, scopes=frozenset(), consent_epoch=2, learner_id=LEARNER, consent_status=status, band=band)


class Gate:
    """`LearnerGate.token` for one learner: the token it hands out is whatever the test says the gate holds now."""

    def __init__(self, token: GateToken) -> None:
        self.token_now = token

    def token(self, tx: Any, learner_id: str) -> GateToken:
        assert learner_id == LEARNER
        return self.token_now


def view_of(gate: Gate, *, gate_open: bool = True, session_epoch: int = 1) -> GateView:
    """The view a batch reads: the gate's token, the deployment's flag and the connection's epoch, through the real reader."""
    reader = FamilyGateReader(gate, lambda who: nullcontext(object()), LEARNER,  # type: ignore[arg-type]
                              gate_open=lambda: gate_open, session_epoch=lambda: session_epoch)
    return asyncio.run(reader.read())


# --- a learner's own consent with the gate closed ---------------------------------------------------------------------------


@pytest.mark.parametrize("band", HOLDERS)
def test_a_learners_own_vision_consent_with_the_gate_closed_captures_nothing(band: str) -> None:
    """The learner consented to `vision` (an adult for themselves, a guardian for a minor) and the owner has not opened the gate."""
    gate = Gate(consenting(band))
    closed = view_of(gate, gate_open=False)
    assert closed == GateView(gate_open=False, consent_granted=True, scopes=CORE_AND_VISION, consent_epoch=1, session_epoch=1)
    session, log = VisionSession(1).batch(closed, 1.0)
    for second in (1.1, 1.2, 2.0, 5.0):  # the client keeps asking for the camera, frames keep arriving and being offered
        session, effects = session.camera_on()
        log += effects
        session, effects = session.capture(f"frame-{second}", second)
        log += effects
        session, effects = session.process(f"frame-{second}", second)
        log += effects
        session, effects = session.batch(view_of(gate, gate_open=False), second + 0.5)  # and every batch reads the closed gate again
        log += effects
    assert (session.armed, session.camera, session.buffer, session.published) == (False, False, (), ())
    assert not any(isinstance(effect, (CameraOn, CallPartner)) for effect in log), "the camera was turned on or a frame was offered"
    assert NOT_ARMED in log, "the client was told no, not left waiting"


@pytest.mark.parametrize("band", HOLDERS)
def test_the_same_consent_passes_once_the_owner_has_opened_the_gate_so_the_closed_gate_alone_stopped_it(band: str) -> None:
    """The negative control of the test above: nothing else was missing, and the consent was the whole of what the learner gave."""
    gate = Gate(consenting(band))
    assert capture_guard(view_of(gate, gate_open=False), 1) is False
    opened = view_of(gate, gate_open=True)
    assert capture_guard(opened, 1) is True
    session, _ = VisionSession(1).batch(opened, 1.0)
    session, effects = session.camera_on()
    assert effects == (CameraOn(),) and session.camera is True


@pytest.mark.parametrize(("gate_open", "granted", "scope", "current"), list(itertools.product([True, False], repeat=4)))
def test_the_guard_is_the_gate_and_the_consent_and_the_vision_scope_and_the_current_connection(
    gate_open: bool, granted: bool, scope: bool, current: bool,
) -> None:
    """The whole truth table: a closed gate fails the guard whatever else holds, and an open one passes it only with all three."""
    view = GateView(gate_open, granted, CORE_AND_VISION if scope else frozenset({"core"}), 1, 7 if current else 8)
    assert capture_guard(view, 7) is (gate_open and granted and scope and current)


@pytest.mark.parametrize("variant", ["granted", "vision-removed", "revoked", "deleted"])
def test_the_guard_cannot_tell_an_adults_own_consent_from_a_guardians_so_neither_can_open_what_the_other_cannot(variant: str) -> None:
    """The view carries no band: for every state of the consent the two holders give the same view, and so the same decision."""
    token = {"granted": consenting, "vision-removed": lambda band: withdrawn(band, "vision-removed"),
             "revoked": lambda band: withdrawn(band, "revoked"), "deleted": lambda band: withdrawn(band, "deleted")}[variant]
    for gate_open in (True, False):
        adult, minor = (view_of(Gate(token(band)), gate_open=gate_open) for band in (BAND_ADULT, BAND_MINOR))
        assert adult == minor and capture_guard(adult, 1) is capture_guard(minor, 1)
    assert view_of(Gate(token("")), gate_open=True) == view_of(Gate(token(BAND_MINOR)), gate_open=True), "no band: treated as a minor's"


# --- consent withdrawn by the learner or by a minor's guardian ---------------------------------------------------------------


@pytest.mark.parametrize("how", WITHDRAWALS)
@pytest.mark.parametrize("band", HOLDERS)
def test_consent_withdrawn_by_the_learner_or_by_a_minors_guardian_stops_the_next_batch(band: str, how: str) -> None:
    """The account holder withdraws; the route has not heard (the window of A3); frames taken in the window are dropped by the next
    batch, which turns the camera off, and nothing is offered to the partner after it."""
    gate = Gate(consenting(band))
    session, _ = VisionSession(1).batch(view_of(gate), 1.0)
    session, effects = session.camera_on()
    assert effects == (CameraOn(),)
    for number in range(2):
        session, _ = session.capture(f"frame-{number}", 1.1 + 0.1 * number)
    gate.token_now = withdrawn(band, how)
    session, _ = session.capture("frame-2", 1.3)  # a frame of the window: the session has not heard of the withdrawal
    after, effects = session.batch(view_of(gate), 1.6)
    assert effects == (CameraOff(), Drop("frame-0"), Drop("frame-1"), Drop("frame-2"))
    assert (after.armed, after.camera, after.buffer) == (False, False, ())
    for number in range(3):  # whatever follows is refused, and nothing is offered to the partner
        _, effects = after.process(f"frame-{number}", 1.7)
        assert effects == (Refused("process", "the frame is not held"),)
    assert after.camera_on()[1] == (NOT_ARMED,)
    again, effects = after.batch(view_of(gate), 2.0)  # the next batches read the same withdrawn gate
    assert effects == () and again.armed is False and again.camera is False


@pytest.mark.parametrize("band", HOLDERS)
def test_a_withdrawal_stops_only_what_was_withdrawn_and_a_new_consent_arms_the_next_batch_but_not_the_camera(band: str) -> None:
    gate = Gate(consenting(band))
    session, _ = VisionSession(1).batch(view_of(gate), 1.0)
    session, _ = session.camera_on()
    gate.token_now = withdrawn(band, "vision-removed")  # `core` stays: the lesson goes on, the camera does not
    stopped, _ = session.batch(view_of(gate), 2.0)
    assert (stopped.armed, stopped.camera) == (False, False)
    gate.token_now = consenting(band, epoch=3)  # the learner (or the guardian) consents again, at a newer epoch
    rearmed, effects = stopped.batch(view_of(gate), 3.0)
    assert (rearmed.armed, rearmed.camera, effects) == (True, False, ()), "the check passes; the camera waits to be asked for"
    assert replace(rearmed, armed=False) == replace(stopped, now=3.0), "and nothing else was kept from before"
