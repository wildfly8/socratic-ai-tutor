"""VIS-I2: frames are ephemeral: two seconds at most, four at most, nowhere but memory and the one partner call.

pt-init, pt-step and pt-trace on `VisionSession`; the unit tests are the capacity, the expiry at two seconds, Expire before
every Capture, Process and Batch, and that an observation and a buffered frame hold no pixels. The route-level evidence (the
canary audit, the outage, the pixel store) is in tests/integration/vision/test_ephemeral_frames.py.
"""

from __future__ import annotations

from dataclasses import fields

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.vision.domain.observation import Observation, Provenance
from socratic_ai_tutor.vision.domain.session import (
    BufferedFrame,
    CallPartner,
    CameraOff,
    Drop,
    GateView,
    Refused,
    VisionSession,
)
from tests.property.vision.oracles import check_i2_step, j_i2
from tests.property.vision.strategies import (
    COMMANDS,
    DT,
    LABELS,
    apply,
    commands,
    j_i2_states,
    near_miss_view,
    passing_view,
)


def armed_with_camera(epoch: int = 0, now: float = 0.0) -> VisionSession:
    session, _ = VisionSession(epoch, LABELS).batch(passing_view(epoch), now)
    session, _ = session.camera_on()
    return session


@pytest.mark.invariant("VIS-I2", "pt-init")
def test_no_frame_is_held_at_the_start() -> None:
    session = VisionSession(0, LABELS)
    assert j_i2(session) and session.buffer == ()


@pytest.mark.invariant("VIS-I2", "pt-step")
@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_every_input_keeps_frames_young_few_and_unsent_twice(name: str) -> None:
    @given(j_i2_states(), COMMANDS[name])
    def step(state: VisionSession, command: tuple) -> None:
        assert j_i2(state)
        new, effects = apply(state, command)
        assert j_i2(new), (state, command, new)
        check_i2_step(state, new, effects, command)

    step()


@pytest.mark.invariant("VIS-I2", "pt-step")
@given(j_i2_states(), st.lists(commands, min_size=1, max_size=6))
def test_a_burst_of_inputs_keeps_the_frames_ephemeral(state: VisionSession, burst: list) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_i2(state)
        check_i2_step(old, state, effects, command)


class EphemeralFramesTrace(RuleBasedStateMachine):
    """Long runs with a partner that is slow or down: no frame older than two seconds is ever held or sent. The ghost records
    the route's pixel store from the effects alone, and the time of every capture from the commands alone."""

    def __init__(self) -> None:
        super().__init__()
        self.session = armed_with_camera()
        self.counter = 0
        self.sent: list[str] = []
        self.held_pixels: set[str] = set()  # ghost: the route's pixel store, driven by the effects alone
        self.captured_at: dict[str, float] = {}  # ghost: when each frame arrived, from the commands alone
        self.clock = 0.0  # ghost: the time of the latest input

    def _run(self, command: tuple) -> None:
        old = self.session
        self.session, effects = apply(old, command)
        if command[0] in ("batch", "batch_passing", "batch_near_miss", "capture", "process", "expire"):
            self.clock = max(self.clock, old.now + command[-1])
        check_i2_step(old, self.session, effects, command)
        for effect in effects:
            if isinstance(effect, CallPartner):
                assert effect.frame_id not in self.sent, "a frame went to the partner twice"
                assert self.clock - self.captured_at[effect.frame_id] <= 2.0 + 1e-9, "a stale frame went to the partner"
                self.sent.append(effect.frame_id)
            if isinstance(effect, Drop):
                self.held_pixels.discard(effect.frame_id)
        if command[0] == "capture" and not any(isinstance(e, Refused) for e in effects):
            self.held_pixels.add(command[1])
            self.captured_at[command[1]] = self.clock

    @rule(dt=DT)
    def frame_arrives(self, dt: float) -> None:
        self.counter += 1
        self._run(("capture", f"f-{self.counter}", dt))

    @rule(dt=DT)
    def partner_takes_the_oldest_when_it_can(self, dt: float) -> None:
        if self.session.buffer:
            self._run(("process", self.session.buffer[0].frame_id, dt))

    @rule(dt=DT)
    def the_partner_is_down_and_time_passes(self, dt: float) -> None:
        self._run(("expire", dt))

    @rule(dt=DT)
    def a_batch_passes(self, dt: float) -> None:
        self._run(("batch_passing", dt))

    @rule(broken=st.integers(0, 3), dt=DT)
    def a_batch_fails(self, broken: int, dt: float) -> None:
        self._run(("batch_near_miss", broken, dt))

    @rule()
    def camera_on(self) -> None:
        self._run(("camera_on",))

    @rule()
    def camera_off(self) -> None:
        self._run(("camera_off",))

    @rule()
    def revoked(self) -> None:
        self._run(("revoked",))

    @invariant()
    def frames_are_young_and_few(self) -> None:
        assert j_i2(self.session)

    @invariant()
    def the_pixels_held_are_the_frames_the_session_holds(self) -> None:
        assert self.held_pixels == {f.frame_id for f in self.session.buffer}

    @invariant()
    def no_frame_is_older_than_two_seconds_at_the_time_of_the_latest_input(self) -> None:
        assert all(self.clock - self.captured_at[f.frame_id] <= 2.0 + 1e-9 for f in self.session.buffer if f.frame_id in self.captured_at)


TestEphemeralFramesTrace = EphemeralFramesTrace.TestCase
TestEphemeralFramesTrace.pytestmark = [pytest.mark.invariant("VIS-I2", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VIS-I2", "unit")
def test_the_fifth_frame_evicts_the_oldest_and_the_buffer_never_exceeds_four() -> None:
    session = armed_with_camera()
    for number in range(4):
        session, effects = session.capture(f"f{number}", 0.1 * number)
        assert effects == ()
    session, effects = session.capture("f4", 0.5)
    assert [f.frame_id for f in session.buffer] == ["f1", "f2", "f3", "f4"] and effects == (Drop("f0"),)
    session, effects = session.capture("f5", 0.6)
    assert [f.frame_id for f in session.buffer] == ["f2", "f3", "f4", "f5"] and effects == (Drop("f1"),)


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_frame_is_held_for_exactly_two_seconds_and_not_a_moment_longer() -> None:
    session, _ = armed_with_camera().capture("f0", 10.0)
    kept, effects = session.expire(12.0)
    assert kept.buffer == (BufferedFrame("f0", 10.0),) and effects == ()
    gone, effects = session.expire(12.0001)
    assert gone.buffer == () and effects == (Drop("f0"),)
    _sent, effects = session.process("f0", 12.0)
    assert effects == (CallPartner("f0"), Drop("f0"))
    _stale, effects = session.process("f0", 12.5)
    assert effects == (Drop("f0"), Refused("process", "the frame is not held"))


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_processed_frame_leaves_the_buffer_and_cannot_be_sent_again() -> None:
    session, _ = armed_with_camera().capture("f0", 1.0)
    session, effects = session.process("f0", 1.2)
    assert session.buffer == () and effects == (CallPartner("f0"), Drop("f0"))
    _again, effects = session.process("f0", 1.3)
    assert effects == (Refused("process", "the frame is not held"),)


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_frame_that_arrives_when_the_camera_is_not_allowed_is_refused_and_never_held() -> None:
    session, effects = VisionSession(0, LABELS).capture("f0", 1.0)
    assert session.buffer == () and effects == (Refused("capture", "the camera is not allowed"),)
    armed = armed_with_camera().capture("f0", 1.0)[0]
    assert armed.capture("f0", 1.1)[1] == (Refused("capture", "a frame with this id is held"),)


@pytest.mark.invariant("VIS-I2", "unit")
def test_capture_expires_the_old_frames_before_it_adds_the_new_one() -> None:
    session, _ = armed_with_camera().capture("f0", 10.0)
    session, _ = session.capture("f1", 11.5)
    after, effects = session.capture("f2", 12.2)  # f0 is 2.2 s old, f1 is 0.7 s old
    assert [f.frame_id for f in after.buffer] == ["f1", "f2"] and effects == (Drop("f0"),)
    later, effects = after.capture("f3", 15.0)  # everything held is stale by now
    assert later.buffer == (BufferedFrame("f3", 15.0),) and effects == (Drop("f1"), Drop("f2"))


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_batch_that_passes_expires_the_stale_frames_before_it_judges() -> None:
    """S2.1 as amended: Expire runs before every Capture, Process and Batch. A batch moves time on, so a batch that did not
    expire would leave a frame in the buffer that has been held longer than two seconds."""
    session, _ = armed_with_camera().capture("f0", 10.0)
    session, _ = session.capture("f1", 11.9)
    after, effects = session.batch(passing_view(0), 12.5)  # f0 is 2.5 s old, f1 is 0.6 s old
    assert [f.frame_id for f in after.buffer] == ["f1"] and effects == (Drop("f0"),)
    assert after.now == 12.5
    _late, effects = after.process("f1", 12.6)
    assert effects == (CallPartner("f1"), Drop("f1"))


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_batch_that_fails_drops_every_frame_once_the_stale_ones_first() -> None:
    session, _ = armed_with_camera().capture("f0", 10.0)
    session, _ = session.capture("f1", 11.9)
    after, effects = session.batch(near_miss_view(0, 2), 12.5)
    assert after.buffer == ()
    assert effects == (Drop("f0"), CameraOff(), Drop("f1")), "each frame is dropped once, the stale one by Expire"


@pytest.mark.invariant("VIS-I2", "unit")
def test_expire_with_nothing_stale_changes_only_the_clock() -> None:
    session, _ = armed_with_camera().capture("f0", 10.0)
    after, effects = session.expire(11.0)
    assert effects == () and after == VisionSession(0, LABELS, armed=True, camera=True, buffer=session.buffer, now=11.0)


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_frame_holds_an_id_and_a_time_and_an_observation_holds_no_pixels() -> None:
    """S2.5: nothing a published value or the session's buffer carries can be an image, a crop or an embedding."""
    assert {f.name for f in fields(BufferedFrame)} == {"frame_id", "captured_at"}
    assert {f.name for f in fields(Observation)} == {"kind", "confidence", "provenance", "label"}
    assert {f.name for f in fields(Provenance)} == {"partner", "model_version", "frame_time"}
    session = VisionSession(0, LABELS)
    assert {f.name for f in fields(session)} == {
        "conn_epoch", "labels", "armed", "camera", "buffer", "published", "closed", "now",
    }


@pytest.mark.invariant("VIS-I2", "unit")
def test_the_gate_view_a_batch_reads_carries_no_frame() -> None:
    assert {f.name for f in fields(GateView)} == {"gate_open", "consent_granted", "scopes", "consent_epoch", "session_epoch"}
