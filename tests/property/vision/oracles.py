"""Independent oracles for VIS-I1, VIS-I2 and VIS-P1, written from invariants.md and not from the code.

They know the taxonomy, the partner's vocabulary and the guard as literals of their own; nothing here reads a constant of the
code under test, so a mutant that changes one of those constants is seen, not echoed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from socratic_ai_tutor.vision.domain.observation import Observation, ObservationKind, Provenance
from socratic_ai_tutor.vision.domain.session import CallPartner, CameraOff, CameraOn, Drop, VisionSession

MAX_AGE_S = 2.0
CAPACITY = 4
EPS = 1e-9

# --- VIS-I1 ----------------------------------------------------------------------------------------------------------

# VIS-D3: the observable behaviours, and nothing that names a mind
TAXONOMY = frozenset({"face_present", "gaze_off_screen", "hand_raised", "pointing_at_screen", "object_shown", "speaking_visible"})
# the neutral payload's names for what the partner sees, and the behaviour each stands for
PARTNER_VOCABULARY = {
    "face": "face_present",
    "gaze_off_screen": "gaze_off_screen",
    "hand_raised": "hand_raised",
    "pointing_at_screen": "pointing_at_screen",
    "object": "object_shown",
    "speaking": "speaking_visible",
}
INTERPRETATIONS = ("confus", "bored", "sad", "happy", "attentive", "frustrat", "clever", "engag", "anxious", "emotion", "trait")


def is_number(value: object) -> bool:
    """A finite number: not a bool, not text, not nan or an infinity, and not an integer too large to be a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def is_name(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 64


def is_valid_observation(o: object, labels: frozenset[str]) -> bool:
    if not isinstance(o, Observation) or not isinstance(o.kind, ObservationKind) or not isinstance(o.provenance, Provenance):
        return False
    if o.kind.value not in TAXONOMY or any(term in o.kind.value for term in INTERPRETATIONS):
        return False
    if not is_number(o.confidence) or not 0.0 <= o.confidence <= 1.0:
        return False
    if not (o.provenance.partner and o.provenance.model_version):
        return False
    return (o.label in labels) if o.kind.value == "object_shown" else o.label is None


def j_i1(s: VisionSession) -> bool:
    return all(is_valid_observation(o, s.labels) for o in s.published)


def reference_translation(payload: object, labels: frozenset[str]) -> tuple[list[tuple], int]:
    """What the anti-corruption layer must make of a partner payload, from S1.1 to S1.3 and the neutral payload's shape
    `{"partner", "model_version", "frame_time", "detections": [{"name", "score", "object"?}]}`.

    Returns the observations as `(kind, confidence, label, partner, model version, frame time)` and the number dropped. A
    detection is kept only if the partner named a behaviour of the vocabulary and gave a confidence in [0, 1] itself (a
    missing or malformed one is never defaulted), and an object only if its label is in the closed list the session is given (empty until VIS-Q5 is
    answered: then no object at all). Valid for payloads of at most 64 detections (the layer's cap, tested on its own).
    """
    if not isinstance(payload, Mapping):
        return [], 1
    detections = payload.get("detections")
    if not isinstance(detections, list):
        return [], 1
    partner, model, at = payload.get("partner"), payload.get("model_version"), payload.get("frame_time")
    if not (is_name(partner) and is_name(model) and is_number(at) and at >= 0):
        return [], len(detections)
    kept: list[tuple] = []
    dropped = 0
    for detection in detections:
        if not isinstance(detection, Mapping):
            dropped += 1
            continue
        name, score = detection.get("name"), detection.get("score")
        kind = PARTNER_VOCABULARY.get(name) if isinstance(name, str) else None
        if kind is None or not is_number(score) or not 0 <= score <= 1:
            dropped += 1
            continue
        label = None
        if kind == "object_shown":
            label = detection.get("object")
            if not isinstance(label, str) or label not in labels:
                dropped += 1
                continue
        kept.append((kind, float(score), label, partner, model, float(at)))
    return kept, dropped


# --- VIS-I2 ----------------------------------------------------------------------------------------------------------


def j_i2(s: VisionSession) -> bool:
    """P and S2.3: at most four frames, none held longer than two seconds at the session's own time."""
    return len(s.buffer) <= CAPACITY and all(s.now - f.captured_at <= MAX_AGE_S + EPS for f in s.buffer)


def command_time(old: VisionSession, command: tuple) -> float | None:
    """The time at which an input is made: the state's own time plus the command's delta. It is taken from the command, never
    from the state the implementation returns, so an implementation that forgets to move time forward is still caught."""
    if command[0] in ("batch", "batch_passing", "batch_near_miss", "capture", "process", "expire"):
        return old.now + command[-1]
    return None


def check_i2_step(old: VisionSession, new: VisionSession, effects: tuple, command: tuple) -> None:
    at = command_time(old, command)
    sent = [e for e in effects if isinstance(e, CallPartner)]
    assert len(sent) <= 1, "one partner call per input"
    for call in sent:
        held = next((f for f in old.buffer if f.frame_id == call.frame_id), None)
        assert held is not None, "a frame that was not buffered was sent"
        assert at is not None and at - held.captured_at <= MAX_AGE_S + EPS, "a stale frame was sent"
        assert call.frame_id not in {f.frame_id for f in new.buffer}, "a processed frame stayed buffered"
    if at is not None:
        assert all(at - f.captured_at <= MAX_AGE_S + EPS for f in new.buffer), "a frame older than two seconds is still buffered"
    before = {f.frame_id for f in old.buffer}
    after = {f.frame_id for f in new.buffer}
    arrivals = {command[1]} if command[0] == "capture" else set()
    assert after <= before | arrivals, "a frame appeared that did not arrive"
    dropped = {e.frame_id for e in effects if isinstance(e, Drop)}
    assert before - after <= dropped, "a frame left the buffer without a Drop: the route would keep its pixels"
    assert dropped <= before | arrivals, "a Drop for a frame that was never held"
    allowed = {"CameraOn", "CameraOff", "CallPartner", "Drop", "Refused"}
    assert {type(e).__name__ for e in effects} <= allowed, "an effect that could write a frame somewhere"


# --- VIS-P1 ----------------------------------------------------------------------------------------------------------


def j_p1(s: VisionSession) -> bool:
    """P and S-P1.1 to S-P1.3 as a state predicate: the camera is on only while a check has passed and nothing has revoked
    it, frames are held only while the camera is on, and a closed session holds nothing."""
    return (not s.camera or s.armed) and (not s.buffer or s.camera) and (not s.closed or (not s.armed and not s.camera))


def guard(view, conn_epoch: int) -> bool:
    """The capture guard of invariants.md: gate open, consent granted, the `vision` scope, the connection's epoch current."""
    return view.gate_open and view.consent_granted and "vision" in view.scopes and conn_epoch == view.session_epoch


def check_p1_step(old: VisionSession, new: VisionSession, effects: tuple, command: tuple, view=None) -> None:
    name = command[0]
    told_on = [e for e in effects if isinstance(e, CameraOn)]
    told_off = [e for e in effects if isinstance(e, CameraOff)]
    calls = [e for e in effects if isinstance(e, CallPartner)]
    assert not old.closed or (new.closed and not new.armed and not new.camera and new.buffer == ()), "a closed session came back"
    if name.startswith("batch"):
        assert view is not None
        passes = guard(view, old.conn_epoch) and not old.closed
        assert new.armed == passes, "a batch must re-read the whole guard"
        assert not told_on and not calls, "a batch opens no camera and sends no frame"
        if passes:
            assert new.camera == old.camera, "a passing batch changed the camera"
        else:
            assert not new.camera and new.buffer == (), "a failed check left the camera on or a frame held"
    elif name in ("revoked", "scope_changed", "gate_changed", "fenced", "close"):
        assert not new.armed and not new.camera and new.buffer == (), "an event did not stop capture at once"
        assert new.closed == (old.closed or name == "close")
    elif name == "camera_on":
        if old.armed and not old.closed:
            assert new.camera and told_on, "a camera was refused under a passing check"
        else:
            assert not told_on and new.camera == old.camera, "the camera was opened without a passing check"
    elif name == "camera_off":
        assert not new.camera and new.buffer == () and new.armed == old.armed, "the tap on the indicator keeps frames or the check"
    else:  # capture, process, expire, publish
        assert (new.armed, new.camera, new.closed) == (old.armed, old.camera, old.closed)
    if old.camera and not new.camera:
        assert told_off, "the client was not told the camera is off"
    if told_off:
        assert old.camera, "a camera-off for a camera that was not on"
    before = {f.frame_id for f in old.buffer}
    captured = {f.frame_id for f in new.buffer} - before
    if captured or calls or told_on:
        assert old.armed and not old.closed, "a camera, a frame or a partner call without a passing check"
    if captured:
        assert old.camera, "a frame was captured while the camera was not on"
