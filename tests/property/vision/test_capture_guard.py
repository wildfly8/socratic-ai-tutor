"""VIS-P1: a learner's frame is captured or processed only with the gate open, the `vision` scope at the current consent epoch
and a current connection (010-vision invariants.md).

pt-init: the initial state satisfies J. pt-step: from every state that satisfies J, every input leads to a state that
satisfies J, and its effects tell the client and the route the truth. pt-trace: revocations, scope removals, gate closures and
fences race the batches; a ghost record kept outside the implementation says what the last passing batch allowed.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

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
from tests.property.vision.oracles import check_p1_step, guard, j_p1
from tests.property.vision.strategies import (
    COMMANDS,
    DT,
    EPOCHS,
    LABELS,
    apply,
    commands,
    j_p1_states,
    near_miss_view,
    passing_view,
    view_for,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "pt-init")
@given(EPOCHS)
def test_the_initial_state_has_the_camera_off_and_holds_nothing(conn_epoch: int) -> None:
    session = VisionSession(conn_epoch, LABELS)
    assert j_p1(session)
    assert (session.armed, session.camera, session.buffer, session.closed) == (False, False, (), False)


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "pt-step")
@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_every_input_keeps_the_camera_behind_a_passing_check(name: str) -> None:
    @given(j_p1_states(), COMMANDS[name])
    def step(state: VisionSession, command: tuple) -> None:
        assert j_p1(state)  # the generator draws only J states
        new, effects = apply(state, command)
        assert j_p1(new), (state, command, new)
        check_p1_step(state, new, effects, command, view_for(state, command))

    step()


@pytest.mark.invariant("VIS-P1", "pt-step")
@given(j_p1_states(), st.lists(commands, min_size=1, max_size=6))
def test_a_burst_of_inputs_keeps_the_camera_behind_a_passing_check(state: VisionSession, burst: list) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_p1(state)
        check_p1_step(old, state, effects, command, view_for(old, command))


# --- pt-trace --------------------------------------------------------------------------------------------------------


class CaptureGuardTrace(RuleBasedStateMachine):
    """Revocations racing batches. The *world* is the gate's truth (the deployment's flag, the consent, the scopes, the lesson
    epoch); it changes without telling the route, which is the propagation window of A3. *Events* tell the route, at least
    once and at any later time. A *batch* reads the world as it is. The ghost record is kept outside the implementation: whether
    the last batch passed and nothing has disarmed it since, and whether the client's camera is open, which is what the
    client does with the messages it receives (A1)."""

    def __init__(self) -> None:
        super().__init__()
        self.conn_epoch = 1
        self.session = VisionSession(self.conn_epoch, LABELS)
        self.world: GateView = passing_view(self.conn_epoch)
        self.ghost_armed = False
        self.ghost_closed = False
        self.client_camera_open = False
        self.window_frames: set[str] = set()  # frames captured after the world stopped passing, before the next batch
        self.counter = 0
        self.calls = 0

    def _finish(self, command: tuple, step: tuple, view: GateView | None = None) -> None:
        old = self.session
        self.session, effects = step
        check_p1_step(old, self.session, effects, command, view)
        for effect in effects:
            if isinstance(effect, CameraOn):
                self.client_camera_open = True
            if isinstance(effect, CameraOff):
                self.client_camera_open = False
            if isinstance(effect, CallPartner):
                self.calls += 1
                assert self.ghost_armed and not self.ghost_closed, "a frame went to the partner without a passing check"

    # the world changes; nobody is told

    @rule(change=st.sampled_from(["revoke the consent", "remove the scope", "close the gate", "fence the connection", "recover"]))
    def the_world_changes(self, change: str) -> None:
        if change == "revoke the consent":
            self.world = replace(self.world, consent_granted=False)
        elif change == "remove the scope":
            self.world = replace(self.world, scopes=self.world.scopes - {"vision"})
        elif change == "close the gate":
            self.world = replace(self.world, gate_open=False)
        elif change == "fence the connection":
            self.world = replace(self.world, session_epoch=self.world.session_epoch + 1)
        else:
            self.world = passing_view(self.conn_epoch)

    # the route is told, at least once

    @rule(name=st.sampled_from(["revoked", "scope_changed", "gate_changed", "fenced", "fenced", "close"]), epoch=EPOCHS)
    def an_event_arrives(self, name: str, epoch: int) -> None:
        self.ghost_armed = False
        if name == "close":
            self.ghost_closed = True
        arguments = (epoch,) if name == "fenced" else ()
        self._finish((name, *arguments), getattr(self.session, name)(*arguments))

    @rule()
    def restart(self) -> None:
        """A crash and a new connection: Init, with the camera off (O4)."""
        self.session = VisionSession(self.conn_epoch, LABELS)
        self.ghost_armed = self.ghost_closed = self.client_camera_open = False
        self.window_frames.clear()
        assert j_p1(self.session) and not self.session.camera and self.session.buffer == ()

    # the route works

    @rule(dt=DT)
    def batch(self, dt: float) -> None:
        passes = guard(self.world, self.conn_epoch) and not self.ghost_closed
        self.ghost_armed = passes
        self._finish(("batch", self.world, dt), self.session.batch(self.world, self.session.now + dt), self.world)
        if not guard(self.world, self.conn_epoch):
            held = {f.frame_id for f in self.session.buffer}
            assert not held & self.window_frames, "a frame captured in the propagation window survived the next batch"
        self.window_frames.clear()

    @rule()
    def camera_on(self) -> None:
        self._finish(("camera_on",), self.session.camera_on())

    @rule()
    def camera_off(self) -> None:
        self._finish(("camera_off",), self.session.camera_off())

    def _frame(self, dt: float) -> None:
        self.counter += 1
        frame_id = f"f-{self.counter}"
        self._finish(("capture", frame_id, dt), self.session.capture(frame_id, self.session.now + dt))
        if frame_id in {f.frame_id for f in self.session.buffer} and not guard(self.world, self.conn_epoch):
            self.window_frames.add(frame_id)

    @rule(dt=DT)
    def frame(self, dt: float) -> None:
        self._frame(dt)

    @precondition(lambda self: self.session.armed and not self.session.closed)
    @rule(frames=st.integers(1, 3))
    def the_camera_streams(self, frames: int) -> None:
        """Progress: once a check has passed, the camera opens and a few frames arrive, so that the rules that attack
        (events, world changes, the tap, the next batch) meet a session that holds something."""
        if not self.session.camera:
            self._finish(("camera_on",), self.session.camera_on())
        for _ in range(frames):
            self._frame(0.1)

    @precondition(lambda self: self.session.buffer)
    @rule(dt=DT)
    def process_the_oldest(self, dt: float) -> None:
        frame_id = self.session.buffer[0].frame_id
        self._finish(("process", frame_id, dt), self.session.process(frame_id, self.session.now + dt))

    @rule(dt=DT)
    def time_passes(self, dt: float) -> None:
        self._finish(("expire", dt), self.session.expire(self.session.now + dt))

    @invariant()
    def the_session_agrees_with_the_ghost_record(self) -> None:
        session = self.session
        assert j_p1(session)
        assert session.armed == self.ghost_armed and session.closed == self.ghost_closed
        assert session.camera == self.client_camera_open, "the client was not told what the session thinks"
        if session.camera or session.buffer:
            assert self.ghost_armed and not self.ghost_closed, "the camera or a frame outlived the last passing check"


TestCaptureGuardTrace = CaptureGuardTrace.TestCase
TestCaptureGuardTrace.pytestmark = [pytest.mark.invariant("VIS-P1", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------


def armed(epoch: int = 1, now: float = 0.0) -> VisionSession:
    session, _ = VisionSession(epoch, LABELS).batch(passing_view(epoch), now)
    return session


def streaming(epoch: int = 1, now: float = 0.0) -> VisionSession:
    """Armed, the camera on, two frames held."""
    session, _ = armed(epoch, now).camera_on()
    session, _ = session.capture("f0", now + 0.1)
    session, _ = session.capture("f1", now + 0.2)
    return session


CAMERA_REFUSED = Refused("camera_on", "the capture guard has not passed")


@pytest.mark.invariant("VIS-P1", "unit")
def test_the_camera_is_refused_before_any_batch() -> None:
    session = VisionSession(1, LABELS)
    assert session.camera_on() == (session, (CAMERA_REFUSED,))


@pytest.mark.invariant("VIS-P1", "unit")
@pytest.mark.parametrize("broken", [0, 1, 2, 3], ids=["gate closed", "consent not granted", "no vision scope", "fenced"])
def test_the_camera_is_refused_after_a_batch_that_fails_in_one_conjunct(broken: int) -> None:
    session, effects = VisionSession(1, LABELS).batch(near_miss_view(1, broken), 1.0)
    assert effects == () and session.armed is False
    assert session.camera_on() == (session, (CAMERA_REFUSED,))


@pytest.mark.invariant("VIS-P1", "unit")
def test_the_camera_opens_after_a_passing_batch_and_not_before() -> None:
    session = armed()
    assert session.camera is False, "a passing batch alone opens nothing"
    opened, effects = session.camera_on()
    assert opened.camera is True and effects == (CameraOn(),)


@pytest.mark.invariant("VIS-P1", "unit")
def test_the_guard_needs_the_gate_the_consent_the_scope_and_the_current_epoch() -> None:
    assert capture_guard(passing_view(2), 2) is True
    assert capture_guard(near_miss_view(2, 0), 2) is False  # the deployment's gate is closed
    assert capture_guard(near_miss_view(2, 1), 2) is False  # the consent is not granted
    assert capture_guard(near_miss_view(2, 2), 2) is False  # the `vision` scope is not in the token
    assert capture_guard(near_miss_view(2, 3), 2) is False  # the connection's epoch is no longer the lesson's
    only_other_scopes = GateView(True, True, frozenset({"core", "audio", "research"}), 1, 2)
    assert capture_guard(only_other_scopes, 2) is False, "any scope but `vision` is not the camera's scope"


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_closed_gate_refuses_every_batch_and_takes_the_camera_with_it() -> None:
    session = streaming()
    closed, effects = session.batch(near_miss_view(1, 0), 1.0)
    assert (closed.armed, closed.camera, closed.buffer) == (False, False, ())
    assert effects == (CameraOff(), Drop("f0"), Drop("f1"))
    again, effects = closed.batch(near_miss_view(1, 0), 2.0)
    assert again == replace(closed, now=2.0) and effects == ()


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_scope_removed_during_the_lesson_is_seen_by_the_next_batch_even_if_no_event_arrived() -> None:
    session = streaming()
    removed, effects = session.batch(near_miss_view(1, 2), 1.0)
    assert (removed.armed, removed.camera, removed.buffer) == (False, False, ())
    assert effects == (CameraOff(), Drop("f0"), Drop("f1"))
    refused, effects = removed.capture("f2", 1.1)
    assert refused.buffer == () and effects == (Refused("capture", "the camera is not allowed"),)


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_fence_turns_the_camera_off_and_the_old_connection_cannot_turn_it_back_on() -> None:
    session = streaming(epoch=1)
    fenced, effects = session.fenced(2)
    assert (fenced.armed, fenced.camera, fenced.buffer) == (False, False, ())
    assert effects == (CameraOff(), Drop("f0"), Drop("f1"))
    still_old, effects = fenced.batch(GateView(True, True, frozenset({"vision"}), 1, 2), 1.0)  # the lesson is at epoch 2
    assert still_old.armed is False and effects == ()
    assert still_old.camera_on() == (still_old, (CAMERA_REFUSED,))
    assert armed(epoch=2).camera_on()[1] == (CameraOn(),), "the new connection, at epoch 2, may"


@pytest.mark.invariant("VIS-P1", "unit")
@pytest.mark.parametrize("event", ["revoked", "scope_changed", "gate_changed"])
def test_an_event_stops_capture_at_once_without_waiting_for_a_batch(event: str) -> None:
    stopped, effects = getattr(streaming(), event)()
    assert (stopped.armed, stopped.camera, stopped.buffer, stopped.closed) == (False, False, (), False)
    assert effects == (CameraOff(), Drop("f0"), Drop("f1"))
    assert getattr(stopped, event)() == (stopped, ()), "a second delivery of the same event changes nothing"


@pytest.mark.invariant("VIS-P1", "unit")
def test_after_an_event_a_passing_batch_arms_again_but_the_camera_stays_off_until_asked() -> None:
    stopped, _ = streaming().revoked()
    rearmed, effects = stopped.batch(passing_view(1), 1.0)
    assert (rearmed.armed, rearmed.camera, rearmed.buffer) == (True, False, ()) and effects == ()
    assert rearmed.capture("f9", 1.1)[1] == (Refused("capture", "the camera is not allowed"),)
    assert rearmed.camera_on()[1] == (CameraOn(),)


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_passing_batch_changes_nothing_about_a_camera_that_is_on() -> None:
    session = streaming(now=0.0)
    after, effects = session.batch(passing_view(1), 0.5)
    assert effects == () and after == replace(session, now=0.5)


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_closed_session_is_never_armed_again() -> None:
    closed, effects = streaming().close()
    assert effects == (CameraOff(), Drop("f0"), Drop("f1"))
    assert (closed.closed, closed.armed, closed.camera, closed.buffer) == (True, False, False, ())
    again, effects = closed.batch(passing_view(1), 5.0)
    assert again.armed is False and again.closed is True and effects == ()
    assert again.camera_on() == (again, (CAMERA_REFUSED,))
    assert again.capture("f0", 5.1)[1] == (Refused("capture", "the camera is not allowed"),)


@pytest.mark.invariant("VIS-P1", "unit")
def test_the_tap_on_the_indicator_closes_the_camera_and_forgets_the_frames_but_keeps_the_check() -> None:
    session = streaming()
    off, effects = session.camera_off()
    assert (off.armed, off.camera, off.buffer) == (True, False, ())
    assert effects == (CameraOff(), Drop("f0"), Drop("f1")), "frames held at the tap are not sent afterwards"
    assert off.camera_off() == (off, ()), "tapping a closed camera says nothing"
    assert off.process("f0", 0.5)[1] == (Refused("process", "the frame is not held"),)


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_frame_is_captured_only_while_the_camera_is_on() -> None:
    assert armed().capture("f0", 0.1)[1] == (Refused("capture", "the camera is not allowed"),)  # armed, camera never opened
    closed, _ = streaming().close()
    assert closed.capture("f9", 0.3)[1] == (Refused("capture", "the camera is not allowed"),)


@pytest.mark.invariant("VIS-P1", "unit")
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, "1.0", None, True, 10**400])
def test_a_time_is_a_finite_number(bad: object) -> None:
    with pytest.raises(ValueError, match="^a time is a finite number of seconds$"):
        VisionSession(1, LABELS).batch(passing_view(1), bad)  # type: ignore[arg-type]


@pytest.mark.invariant("VIS-P1", "unit")
def test_time_never_goes_back() -> None:
    session = armed(now=10.0)
    assert session.now == 10.0
    assert session.expire(3.0)[0].now == 10.0
