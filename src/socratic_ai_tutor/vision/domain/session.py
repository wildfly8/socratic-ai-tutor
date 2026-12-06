"""`VisionSession`: the camera's gate, ephemeral frames and published observations (010-vision VIS-I1, VIS-I2, VIS-P1).

A pure state machine: each input returns the next state and the effects the route must perform. It holds no pixels, only
frame ids and capture times; the route keeps the pixels and drops them when told to (`Drop`), so a frame is never in two
places and is never written anywhere. The capture guard (the deployment's gate open, consent granted with the `vision`
scope, the connection's lesson epoch current) is re-read from a fresh `GateView` at every batch; revocation, scope, gate
and fence events disarm at once, and a disarmed session holds no camera and no frames. The tap on the camera indicator
(`camera_off`) closes the camera and forgets the frames too, but the last passing check stands. Time only moves forward, and
every input that carries a time expires the frames older than two seconds first (S2.1).

The guard has no input that says who consented, and it needs none: the consent in the view is the learner's own for an adult and
the verified guardian's for a minor (`004`), and either one is only a conjunct. The gate is another, so a learner's consent, an
adult's included, never opens the camera while the deployment's gate is closed, which only the owner opens (AGENTS.md).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .observation import Observation, ObservationKind, Provenance, finite_float

MAX_FRAME_AGE_S = 2.0
FRAME_CAPACITY = 4
VISION_SCOPE = "vision"


@dataclass(frozen=True)
class GateView:
    """What the capture guard reads, fresh at each batch (a gate token of `004` and the deployment's flag). `consent_granted` is
    the account holder's consent as the gate has it: the learner's own for an adult, the guardian's for a minor."""

    gate_open: bool
    consent_granted: bool
    scopes: frozenset[str]
    consent_epoch: int
    session_epoch: int


@dataclass(frozen=True)
class BufferedFrame:
    frame_id: str
    captured_at: float


# --- effects ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CameraOn:
    """Tell the client it may open the camera (and show the indicator)."""


@dataclass(frozen=True)
class CameraOff:
    pass


@dataclass(frozen=True)
class CallPartner:
    """Send this frame, once, to the disclosed partner endpoint."""

    frame_id: str


@dataclass(frozen=True)
class Drop:
    """Forget this frame's pixels now."""

    frame_id: str


@dataclass(frozen=True)
class Refused:
    command: str
    reason: str


Effect = CameraOn | CameraOff | CallPartner | Drop | Refused
Step = tuple["VisionSession", tuple[Effect, ...]]


def capture_guard(view: GateView, conn_epoch: int) -> bool:
    return (
        view.gate_open
        and view.consent_granted
        and VISION_SCOPE in view.scopes
        and conn_epoch == view.session_epoch
    )


@dataclass(frozen=True)
class VisionSession:
    conn_epoch: int  # the connection's lesson epoch (`001` TUT-I2)
    labels: frozenset[str] = frozenset()  # the closed list of labels the session is given, empty until VIS-Q5: all an object may carry
    armed: bool = False  # the last batch passed the capture guard and nothing has revoked it since
    camera: bool = False
    buffer: tuple[BufferedFrame, ...] = ()
    published: tuple[Observation, ...] = ()
    closed: bool = False
    now: float = 0.0

    # --- the gate ------------------------------------------------------------------------------------------------

    def batch(self, view: GateView, now: float) -> Step:
        """At most once a second: read a fresh gate view and decide whether the camera may be on."""
        session, expired = self.expire(now)  # time passes: frames older than two seconds go first
        if session.closed or not capture_guard(view, session.conn_epoch):
            disarmed, effects = session._disarm()
            return disarmed, (*expired, *effects)
        return replace(session, armed=True), expired

    def camera_on(self) -> Step:
        if self.closed or not self.armed:
            return self, (Refused("camera_on", "the capture guard has not passed"),)
        return replace(self, camera=True), (CameraOn(),)

    def camera_off(self) -> Step:
        """The tap on the camera indicator (FR-VIS-4): the camera closes and the frames held are forgotten, so that nothing
        captured before the tap goes to the partner after it. The last passing check stands."""
        return self._stop()

    def revoked(self) -> Step:
        return self._disarm()

    def scope_changed(self) -> Step:
        return self._disarm()

    def gate_changed(self) -> Step:
        return self._disarm()

    def fenced(self, epoch: int) -> Step:
        """A newer connection holds the lesson. Any fence disarms: the next batch reads the epoch again, so a fence for an
        epoch that is not newer costs one batch and nothing else."""
        return self._disarm()

    def close(self) -> Step:
        session, effects = self._disarm()
        return replace(session, closed=True), effects

    def _stop(self) -> Step:
        """Camera off and no frame held; the client is told if it was on, and the route is told to forget every frame."""
        effects: list[Effect] = [CameraOff()] if self.camera else []
        effects.extend(Drop(frame.frame_id) for frame in self.buffer)
        return replace(self, camera=False, buffer=()), tuple(effects)

    def _disarm(self) -> Step:
        stopped, effects = self._stop()
        return replace(stopped, armed=False), effects

    # --- frames --------------------------------------------------------------------------------------------------

    def capture(self, frame_id: str, at: float) -> Step:
        """A frame arrived. It is kept at most two seconds, and at most four are kept. A refused frame is never stored by
        the route (it stores pixels only after `capture` has not refused), so a refusal has nothing to drop."""
        session, expired = self.expire(at)
        if not (session.armed and session.camera and not session.closed):
            return session, (*expired, Refused("capture", "the camera is not allowed"))
        if any(frame.frame_id == frame_id for frame in session.buffer):
            return session, (*expired, Refused("capture", "a frame with this id is held"))
        kept = (*session.buffer, BufferedFrame(frame_id, session.now))  # it arrives now, whatever time it was given
        evicted, kept = kept[:-FRAME_CAPACITY], kept[-FRAME_CAPACITY:]  # the oldest beyond four go
        return replace(session, buffer=kept), (*expired, *(Drop(frame.frame_id) for frame in evicted))

    def process(self, frame_id: str, at: float) -> Step:
        """Send one buffered frame to the partner, once. The frame leaves the buffer whatever the answer will be."""
        session, expired = self.expire(at)
        held = next((frame for frame in session.buffer if frame.frame_id == frame_id), None)
        if held is None or not session.armed:
            return session, (*expired, Refused("process", "the frame is not held"))
        remaining = tuple(frame for frame in session.buffer if frame.frame_id != frame_id)
        return replace(session, buffer=remaining), (*expired, CallPartner(frame_id), Drop(frame_id))

    def expire(self, at: float) -> Step:
        """Drop every frame held longer than two seconds."""
        session = self._at(at)
        stale = tuple(f for f in session.buffer if session.now - f.captured_at > MAX_FRAME_AGE_S)
        if not stale:
            return session, ()
        fresh = tuple(f for f in session.buffer if f not in stale)
        return replace(session, buffer=fresh), tuple(Drop(f.frame_id) for f in stale)

    def _at(self, at: float) -> VisionSession:
        seconds = finite_float(at)
        if seconds is None:
            raise ValueError("a time is a finite number of seconds")
        return replace(self, now=max(self.now, seconds))

    # --- observations --------------------------------------------------------------------------------------------

    def publish(self, observations: object) -> Step:
        """Publish observations that are of the taxonomy, with a confidence and a provenance; refuse the rest."""
        if not isinstance(observations, (list, tuple)):
            return self, (Refused("publish", "not a list of observations"),)
        accepted = [o for o in observations if self._valid(o)]
        effects = tuple(Refused("publish", "not an observation of the taxonomy") for _ in range(len(observations) - len(accepted)))
        return replace(self, published=(*self.published, *accepted)), effects

    def _valid(self, candidate: object) -> bool:
        if not isinstance(candidate, Observation) or not isinstance(candidate.kind, ObservationKind):
            return False
        confidence = candidate.confidence
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= confidence <= 1.0:
            return False
        provenance = candidate.provenance
        if not (isinstance(provenance, Provenance) and provenance.partner and provenance.model_version):
            return False
        if candidate.kind is ObservationKind.OBJECT_SHOWN:
            return isinstance(candidate.label, str) and candidate.label in self.labels
        return candidate.label is None
