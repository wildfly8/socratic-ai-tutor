"""`VisionSession` by example (010-vision VIS-I1, VIS-I2, VIS-P1): the exact messages and effects, the guard of `publish` branch by
branch, and the corners of time. The properties are in tests/property/vision; these are the cases a reader can check by eye."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from socratic_ai_tutor.vision.domain.observation import Observation, ObservationKind, Provenance
from socratic_ai_tutor.vision.domain.session import (
    FRAME_CAPACITY,
    MAX_FRAME_AGE_S,
    VISION_SCOPE,
    BufferedFrame,
    CallPartner,
    CameraOff,
    CameraOn,
    Drop,
    GateView,
    Refused,
    VisionSession,
)

LABELS = frozenset({"ball", "apple"})  # a closed list a test gives the session; the product has none until VIS-Q5 is answered
PROVENANCE = Provenance("nuance", "m-1", 1.0)
FACE, OBJECT = ObservationKind.FACE_PRESENT, ObservationKind.OBJECT_SHOWN
NOT_AN_OBSERVATION = Refused("publish", "not an observation of the taxonomy")


def view(**changes) -> GateView:
    return replace(GateView(True, True, frozenset({"core", "vision"}), 3, 7), **changes)


def streaming() -> VisionSession:
    session, _ = VisionSession(7, LABELS).batch(view(), 0.0)
    session, _ = session.camera_on()
    return session


def corrupted(kind: object = FACE, confidence: object = 0.5, provenance: object = PROVENANCE, label: object = None) -> Observation:
    """An observation that skipped its own validation, as no code path of the product can produce."""
    value = object.__new__(Observation)
    for name, field in (("kind", kind), ("confidence", confidence), ("provenance", provenance), ("label", label)):
        object.__setattr__(value, name, field)
    return value


def bare_provenance(partner: object, model_version: object, frame_time: object = 1.0) -> Provenance:
    value = object.__new__(Provenance)
    for name, field in (("partner", partner), ("model_version", model_version), ("frame_time", frame_time)):
        object.__setattr__(value, name, field)
    return value


# --- constants the invariants name -----------------------------------------------------------------------------------------


def test_the_constants_of_the_invariants() -> None:
    assert (MAX_FRAME_AGE_S, FRAME_CAPACITY, VISION_SCOPE) == (2.0, 4, "vision")


def test_a_new_session_holds_nothing_and_is_not_closed() -> None:
    session = VisionSession(7, LABELS)
    assert (session.conn_epoch, session.labels) == (7, LABELS)
    assert (session.armed, session.camera, session.buffer, session.published, session.closed, session.now) == (
        False, False, (), (), False, 0.0,
    )


def test_a_new_session_is_given_no_labels_unless_it_is_told_which() -> None:
    """VIS-Q5 is open: until the owner answers, the list of labels a session may show is empty."""
    assert VisionSession(7).labels == frozenset() and VisionSession(7) == VisionSession(7, frozenset())


# --- the camera -------------------------------------------------------------------------------------------------------------


def test_every_message_to_the_client_and_every_refusal_has_its_exact_words() -> None:
    fresh = VisionSession(7, LABELS)
    assert fresh.camera_on()[1] == (Refused("camera_on", "the capture guard has not passed"),)
    assert fresh.capture("f0", 1.0)[1] == (Refused("capture", "the camera is not allowed"),)
    assert fresh.process("f0", 1.0)[1] == (Refused("process", "the frame is not held"),)
    held, _ = streaming().capture("f0", 0.1)
    assert held.capture("f0", 0.2)[1] == (Refused("capture", "a frame with this id is held"),)
    assert fresh.publish("x")[1] == (Refused("publish", "not a list of observations"),)
    assert (Refused("a", "b").command, Refused("a", "b").reason) == ("a", "b")


def test_camera_on_sends_a_message_each_time_it_is_asked_under_a_passing_check() -> None:
    session = streaming()
    again, effects = session.camera_on()
    assert again == session and effects == (CameraOn(),)


def test_camera_off_says_nothing_when_the_camera_is_already_off() -> None:
    session, _ = VisionSession(7, LABELS).batch(view(), 0.0)
    assert session.camera_off() == (session, ())
    off, effects = streaming().camera_off()
    assert effects == (CameraOff(),) and off.camera is False and off.armed is True


def test_a_failed_batch_with_the_camera_off_and_nothing_held_says_nothing() -> None:
    session = VisionSession(7, LABELS)
    after, effects = session.batch(view(gate_open=False), 4.0)
    assert effects == () and after == replace(session, now=4.0)


def test_a_batch_that_passes_arms_and_moves_time_and_changes_nothing_else() -> None:
    session = VisionSession(7, LABELS)
    after, effects = session.batch(view(), 2.5)
    assert effects == () and after == replace(session, armed=True, now=2.5)


def test_the_view_may_carry_any_other_scope_and_any_consent_epoch() -> None:
    session, _ = VisionSession(7, LABELS).batch(view(consent_epoch=99, scopes=frozenset({"vision"})), 0.0)
    assert session.armed is True


@pytest.mark.parametrize("event", ["revoked", "scope_changed", "gate_changed"])
def test_an_event_on_a_session_that_holds_nothing_changes_nothing_but_the_armed_flag(event: str) -> None:
    session, _ = VisionSession(7, LABELS).batch(view(), 1.0)
    stopped, effects = getattr(session, event)()
    assert effects == () and stopped == replace(session, armed=False)


def test_a_fence_for_any_epoch_stops_capture() -> None:
    for epoch in (0, 7, 8, 1000):
        stopped, effects = streaming().fenced(epoch)
        assert stopped.armed is False and stopped.camera is False and effects == (CameraOff(),)


def test_closing_keeps_what_was_published_and_sends_the_camera_off_once() -> None:
    session, _ = streaming().publish([Observation(FACE, 0.5, PROVENANCE)])
    closed, effects = session.close()
    assert effects == (CameraOff(),) and closed.closed is True and len(closed.published) == 1
    again, effects = closed.close()
    assert effects == () and again == closed


# --- frames -------------------------------------------------------------------------------------------------------------------


def test_a_frame_is_kept_with_its_id_and_the_time_it_arrived() -> None:
    session, effects = streaming().capture("f0", 0.5)
    assert effects == () and session.buffer == (BufferedFrame("f0", 0.5),) and session.now == 0.5


def test_a_refused_capture_still_expires_what_is_stale_and_says_so_first() -> None:
    held, _ = streaming().capture("f0", 1.0)
    off, _ = held.camera_off()
    after, effects = off.capture("f1", 9.0)
    assert after.buffer == () and effects == (Refused("capture", "the camera is not allowed"),)
    held, _ = streaming().capture("f0", 1.0)
    dup, effects = held.capture("f0", 5.0)  # f0 is 4 s old: it expires, and the id is free again
    assert dup.buffer == (BufferedFrame("f0", 5.0),) and effects == (Drop("f0"),)


def test_capture_drops_the_evicted_frame_after_the_expired_ones() -> None:
    session = streaming()
    for number, at in enumerate((1.0, 1.1, 1.2, 1.3)):
        session, _ = session.capture(f"f{number}", at)
    after, effects = session.capture("f4", 1.4)
    assert effects == (Drop("f0"),) and [f.frame_id for f in after.buffer] == ["f1", "f2", "f3", "f4"]


def test_process_names_the_frame_once_and_then_forgets_it() -> None:
    held, _ = streaming().capture("f0", 1.0)
    held, _ = held.capture("f1", 1.1)
    after, effects = held.process("f1", 1.2)  # any held frame, not only the oldest
    assert effects == (CallPartner("f1"), Drop("f1")) and after.buffer == (BufferedFrame("f0", 1.0),)


def test_process_refuses_a_frame_that_is_not_held_and_one_when_nothing_is_armed() -> None:
    held, _ = streaming().capture("f0", 1.0)
    assert held.process("zz", 1.1)[1] == (Refused("process", "the frame is not held"),)
    unarmed = replace(held, armed=False)  # a state no run reaches: a frame held with no passing check
    after, effects = unarmed.process("f0", 1.1)
    assert effects == (Refused("process", "the frame is not held"),) and after.buffer == unarmed.buffer


def test_process_expires_every_stale_frame_and_reports_them_before_the_refusal() -> None:
    held, _ = streaming().capture("f0", 1.0)
    held, _ = held.capture("f1", 1.5)
    after, effects = held.process("f0", 3.6)  # f0 is 2.6 s old, f1 is 2.1 s old
    assert effects == (Drop("f0"), Drop("f1"), Refused("process", "the frame is not held"))
    assert after.buffer == ()


def test_expire_drops_in_the_order_the_frames_were_held_and_keeps_the_young() -> None:
    held, _ = streaming().capture("f0", 1.0)
    held, _ = held.capture("f1", 1.2)
    held, _ = held.capture("f2", 3.0)
    after, effects = held.expire(3.5)
    assert effects == (Drop("f0"), Drop("f1")) and after.buffer == (BufferedFrame("f2", 3.0),) and after.now == 3.5


# --- time -------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, None, "3", [1.0], True, False, 10**400, -(10**400)])
def test_every_input_that_carries_a_time_refuses_a_time_that_is_not_a_finite_number(bad: object) -> None:
    session = streaming()
    for call in (lambda: session.batch(view(), bad), lambda: session.capture("f", bad), lambda: session.process("f", bad),
                 lambda: session.expire(bad)):
        with pytest.raises(ValueError, match="^a time is a finite number of seconds$"):
            call()


def test_whole_numbers_are_times_too_and_a_time_that_goes_back_is_ignored() -> None:
    session = streaming()
    assert session.expire(5)[0].now == 5.0 and isinstance(session.expire(5)[0].now, float)
    later = session.expire(10.0)[0]
    assert later.expire(4.0)[0].now == 10.0
    held, _ = later.capture("f0", 11.0)
    assert held.capture("f1", 2.0)[0].buffer == (BufferedFrame("f0", 11.0), BufferedFrame("f1", 11.0)), "it arrived 'now', not in the past"


# --- publish: the guard, branch by branch ------------------------------------------------------------------------------------


def test_a_valid_observation_of_every_kind_is_published_in_the_order_it_was_offered() -> None:
    plain = [Observation(k, 0.5, PROVENANCE) for k in ObservationKind if k is not OBJECT]
    offered = [*plain, Observation(OBJECT, 0.0, PROVENANCE, "ball"), Observation(OBJECT, 1, PROVENANCE, "apple")]
    session, effects = VisionSession(7, LABELS).publish(offered)
    assert effects == () and session.published == tuple(offered)
    more, _ = session.publish((Observation(FACE, 1.0, PROVENANCE),))  # a tuple is a list of observations
    assert len(more.published) == len(offered) + 1 and more.published[-1].confidence == 1.0


def test_publish_adds_to_what_is_there_and_refuses_each_invalid_one_once() -> None:
    session, _ = VisionSession(7, LABELS).publish([Observation(FACE, 0.5, PROVENANCE)])
    after, effects = session.publish([corrupted(confidence=2.0), Observation(FACE, 0.7, PROVENANCE), corrupted(kind="confused")])
    assert [o.confidence for o in after.published] == [0.5, 0.7]
    assert effects == (NOT_AN_OBSERVATION, NOT_AN_OBSERVATION)
    assert session.publish([])[1] == () and session.publish([])[0] == session


@pytest.mark.parametrize(
    "candidate",
    [
        corrupted(kind="face_present"), corrupted(kind=None), corrupted(kind="confused"),
        corrupted(confidence=1.0001), corrupted(confidence=-0.0001), corrupted(confidence=math.nan), corrupted(confidence=None),
        corrupted(confidence="0.5"), corrupted(confidence=True), corrupted(confidence=False), corrupted(confidence=[0.5]),
        corrupted(provenance=None), corrupted(provenance="nuance"), corrupted(provenance=bare_provenance("", "m-1")),
        corrupted(provenance=bare_provenance("nuance", "")), corrupted(provenance=bare_provenance(None, "m-1")),
        corrupted(kind=OBJECT, label="cat"), corrupted(kind=OBJECT, label=None), corrupted(kind=OBJECT, label=""),
        corrupted(kind=OBJECT, label=["ball"]),
        corrupted(kind=FACE, label="ball"), corrupted(kind=FACE, label=""),
        "face_present", None, 5, {"kind": "face_present"}, ("face_present", 0.5),
    ],
)
def test_publish_refuses_whatever_is_not_a_complete_observation_of_the_taxonomy(candidate: object) -> None:
    session, effects = VisionSession(7, LABELS).publish([candidate])
    assert session.published == () and effects == (NOT_AN_OBSERVATION,)


@pytest.mark.parametrize("offer", ["face", None, 5, {"a": 1}, Observation(FACE, 0.5, PROVENANCE), (x for x in [1])])
def test_publish_wants_a_list_or_a_tuple(offer: object) -> None:
    session = VisionSession(7, LABELS)
    assert session.publish(offer) == (session, (Refused("publish", "not a list of observations"),))


def test_an_object_observation_must_carry_a_label_of_the_list_this_session_is_given() -> None:
    session, effects = VisionSession(7, frozenset({"cup"})).publish([Observation(OBJECT, 0.9, PROVENANCE, "ball")])
    assert session.published == () and effects == (NOT_AN_OBSERVATION,)
    assert VisionSession(7, frozenset({"ball"})).publish([Observation(OBJECT, 0.9, PROVENANCE, "ball")])[1] == ()


def test_a_session_with_no_labels_publishes_no_object_and_everything_else() -> None:
    """The empty list (the default, until VIS-Q5 is answered): an object is refused whatever it names; the other kinds publish."""
    for session in (VisionSession(7), VisionSession(7, frozenset())):
        shown, effects = session.publish([Observation(OBJECT, 1.0, PROVENANCE, "ball"), Observation(FACE, 0.5, PROVENANCE)])
        assert [o.kind for o in shown.published] == [FACE] and effects == (NOT_AN_OBSERVATION,)
