"""VIS-P1 through the route: the gate, the scope and the connection's epoch, with fakes of the neighbours (a gate that is read
afresh at every batch, a client camera, a partner) and a clock that moves only when told to. GS-VIS-02: a scope removal and a
fence during a session. The revocation race on `004`'s real learner gate, on PostgreSQL, is `test_capture_guard_real_gate.py` (tasks T022b)."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.vision.application.ports import GateUnavailable
from socratic_ai_tutor.vision.domain.observation import ObservationKind
from tests.integration.vision.rig import make_route, synthetic_frame

SIX_FRAMES = range(6)


async def stream(rig, frames: int = 2, *, dt: float = 0.1) -> None:
    """Open the camera and let a few frames arrive, as a client that obeys `camera_on` would send them."""
    await rig.route.open_camera()
    for number in range(frames):
        await rig.clock.advance(dt)
        await rig.route.on_frame(synthetic_frame(number))


# --- the camera opens only after camera_on ---------------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_camera_opens_only_after_camera_on_and_a_frame_before_it_is_refused() -> None:
    async def scenario() -> None:
        rig = make_route()
        await rig.route.on_frame(synthetic_frame())  # a client that streams before it was told to
        assert rig.route.held_frames == 0 and rig.route.refused == 1 and rig.camera.sent == []
        await rig.route.tick()  # a passing batch alone opens nothing
        assert rig.camera.sent == [] and rig.camera.is_open is False
        await rig.route.on_frame(synthetic_frame())
        assert rig.route.held_frames == 0 and rig.route.refused == 2
        await rig.route.open_camera()
        assert rig.camera.sent == ["camera_on"] and rig.camera.is_open is True
        await rig.route.on_frame(synthetic_frame())
        assert rig.route.held_frames == 1 and rig.route.refused == 2

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("breaks", ["close_gate", "revoke", "remove_scope", "fence"])
def test_no_camera_and_no_partner_call_without_the_gate_the_consent_the_scope_or_the_epoch(breaks: str) -> None:
    async def scenario() -> None:
        rig = make_route()
        getattr(rig.gate, breaks)()
        await rig.route.open_camera()
        await rig.route.on_frame(synthetic_frame())
        await rig.route.process_next()
        assert rig.camera.sent == [] and rig.route.held_frames == 0 and rig.partner.calls == 0
        assert rig.route.refused == 2 and rig.route.session.armed is False

    asyncio.run(scenario())


# --- a revocation racing frames --------------------------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("breaks", ["revoke", "remove_scope", "close_gate", "fence"])
def test_a_change_racing_frames_drops_the_frames_of_the_window_before_any_partner_call(breaks: str) -> None:
    """GS-VIS-02. The gate commits the change at 0.5 s; the route has not heard (the propagation window of A3), so frames
    still arrive and are captured. The next batch reads the gate afresh, turns the camera off and drops them; none is sent."""

    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)  # 0.1, 0.2, 0.3
        await rig.route.process_next()
        assert rig.partner.calls == 1  # before the change, processing is allowed
        await rig.clock.advance(0.2)
        getattr(rig.gate, breaks)()  # the commit
        window = []
        for number in (10, 11):
            await rig.clock.advance(0.1)
            await rig.route.on_frame(synthetic_frame(number))
            window.append(synthetic_frame(number).reveal())
        assert rig.route.held_frames == 4  # two older frames and the two of the window: the route has not heard yet
        calls_before_the_batch = rig.partner.calls
        await rig.clock.advance(0.1)
        await rig.route.tick()  # the next batch
        assert rig.camera.sent == ["camera_on", "camera_off"]
        assert rig.route.held_frames == 0 and rig.route.session.buffer == ()
        for _ in range(3):
            await rig.route.process_next()
        await rig.route.on_frame(synthetic_frame(12))  # the client is a moment late closing the camera
        await rig.route.process_next()
        assert rig.partner.calls == calls_before_the_batch, "a frame was processed after the batch that saw the change"
        assert not any(frame in rig.partner.received for frame in window), "a frame of the window reached the partner"
        assert rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_every_batch_asks_the_gate_again_and_a_later_change_is_seen_by_the_very_next_one() -> None:
    async def scenario() -> None:
        rig = make_route()
        for expected in (1, 2, 3):
            await rig.route.tick()
            assert rig.gate.reads == expected and rig.route.session.armed is True
        rig.gate.revoke()
        await rig.route.tick()
        assert rig.gate.reads == 4 and rig.route.session.armed is False
        rig.gate.regrant()
        await rig.route.tick()
        assert rig.gate.reads == 5 and rig.route.session.armed is True

    asyncio.run(scenario())


# --- events act at once -----------------------------------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("event", [("revoked",), ("scope_changed",), ("gate_changed",), ("fenced", 2)])
def test_an_event_turns_the_camera_off_and_drops_the_frames_at_once_without_a_batch(event: tuple) -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)
        reads = rig.gate.reads
        await rig.route.on_event(*event)
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.camera.is_open is False
        assert rig.route.held_frames == 0 and rig.gate.reads == reads, "the route waited for a batch"
        await rig.route.on_frame(synthetic_frame())
        await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.route.held_frames == 0
        await rig.route.on_event(*event)  # delivered at least once, so perhaps twice
        assert rig.camera.sent == ["camera_on", "camera_off"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_after_a_scope_is_removed_and_granted_again_the_camera_does_not_reopen_by_itself() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=1)
        rig.gate.remove_scope()
        await rig.route.on_event("scope_changed")
        rig.gate.grant_scope()
        await rig.route.tick()  # the check passes again ...
        assert rig.route.session.armed is True and rig.camera.sent == ["camera_on", "camera_off"]
        await rig.route.on_frame(synthetic_frame())  # ... but nobody asked for the camera
        assert rig.route.held_frames == 0
        await rig.route.open_camera()
        assert rig.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_fenced_tablet_that_keeps_streaming_is_stopped_by_the_next_batch_and_stays_stopped() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=2)
        rig.gate.fence()  # a newer connection took the lesson; this one never hears of it
        await rig.route.tick()
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.route.held_frames == 0
        for number in range(5):
            await rig.clock.advance(0.5)
            await rig.route.tick()
            await rig.route.on_frame(synthetic_frame(number))
            await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.route.held_frames == 0 and rig.route.session.armed is False

    asyncio.run(scenario())


# --- what the route does with a race it can see -----------------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_batch_whose_token_was_taken_before_an_event_cannot_arm_the_session_after_it() -> None:
    """The gate read is slow: its token says the consent stands, but the revocation commits and its event reaches the route
    before the token is applied. The token is older than the event, so it must not arm the session or open the camera."""

    async def scenario() -> None:
        rig = make_route()
        rig.gate.hold = asyncio.Event()
        opening = asyncio.create_task(rig.route.open_camera())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert rig.gate.reads == 1 and not opening.done()  # the token is taken, and in flight
        rig.gate.revoke()
        await rig.route.on_event("revoked")
        rig.gate.hold.set()
        await opening
        assert rig.route.session.armed is False, "a stale token armed the session after the event"
        assert rig.camera.sent == [] and rig.camera.is_open is False

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_an_older_batch_that_finishes_after_a_newer_one_cannot_undo_it() -> None:
    """`open_camera` is called on the client's request while the gateway's loop ticks, so two batches can overlap. The newer
    one read the gate after the revocation and disarmed; the older one's token, taken before it, must not arm the session."""

    async def scenario() -> None:
        rig = make_route()
        rig.gate.hold = asyncio.Event()
        older = asyncio.create_task(rig.route.open_camera())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert rig.gate.reads == 1 and not older.done()  # the older batch has its token (the consent stands) and waits
        held, rig.gate.hold = rig.gate.hold, None
        rig.gate.revoke()
        await rig.route.tick()  # the newer batch reads the revoked gate and applies at once
        assert rig.route.session.armed is False and rig.gate.reads == 2
        held.set()
        await older
        assert rig.route.session.armed is False, "an older token armed the session after a newer batch had disarmed it"
        assert rig.camera.sent == [] and rig.camera.is_open is False

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_newer_batch_that_finishes_after_an_older_one_is_applied() -> None:
    async def scenario() -> None:
        rig = make_route()
        first, second = asyncio.Event(), asyncio.Event()
        rig.gate.hold = first
        older = asyncio.create_task(rig.route.tick())  # its token says the consent stands
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        rig.gate.hold = second
        rig.gate.revoke()
        newer = asyncio.create_task(rig.route.tick())  # started later and reads the revoked gate, but is slower to finish
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert rig.gate.reads == 2 and not older.done() and not newer.done()
        first.set()  # the older finishes first
        await older
        assert rig.route.session.armed is True
        second.set()
        await newer
        assert rig.route.session.armed is False, "the newer token, which saw the revocation, must win"

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_every_event_is_seen_by_a_batch_in_flight_not_only_the_first() -> None:
    async def scenario() -> None:
        rig = make_route()
        await rig.route.on_event("scope_changed")  # an earlier event, long since dealt with
        rig.gate.hold = asyncio.Event()
        opening = asyncio.create_task(rig.route.open_camera())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert rig.gate.reads == 1 and not opening.done()
        await rig.route.on_event("gate_changed")  # a second one arrives while the token is on its way
        rig.gate.hold.set()
        await opening
        assert rig.route.session.armed is False and rig.camera.sent == []
        await rig.route.on_event("revoked")  # and a third, with nothing in flight, changes nothing it should not
        await rig.route.open_camera()
        assert rig.route.session.armed is True and rig.camera.sent == ["camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_gate_that_cannot_be_read_takes_the_camera_down_and_the_next_good_read_brings_the_check_back() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=2)

        async def unreadable() -> None:
            raise GateUnavailable("the learner gate did not answer")

        real_read, rig.gate.read = rig.gate.read, unreadable
        await rig.route.tick()
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.route.held_frames == 0
        assert rig.route.session.armed is False and rig.route.gate_failures == 1
        await rig.route.on_frame(synthetic_frame())
        await rig.route.process_next()
        assert rig.partner.calls == 0
        await rig.route.tick()  # still unreadable: counted again, and nothing comes back by itself
        assert rig.route.gate_failures == 2 and rig.route.session.armed is False and rig.camera.sent == ["camera_on", "camera_off"]
        rig.gate.read = real_read
        await rig.route.tick()
        assert rig.route.session.armed is True and rig.route.gate_failures == 2

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_an_answer_that_arrives_after_a_revocation_is_not_published() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=1)
        rig.partner.hold = asyncio.Event()
        processing = asyncio.create_task(rig.route.process_next())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert rig.partner.calls == 1 and not processing.done()  # the frame is with the partner
        rig.gate.revoke()
        await rig.route.on_event("revoked")
        rig.partner.hold.set()
        await processing
        assert rig.route.session.published == (), "the answer to a frame was used after the consent was revoked"
        assert rig.route.partner_failures == 0 and rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_closing_the_route_turns_the_camera_off_and_forgets_every_frame() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)
        await rig.route.close()
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.route.held_frames == 0
        await rig.route.tick()
        await rig.route.open_camera()
        await rig.route.on_frame(synthetic_frame())
        assert rig.route.session.armed is False and rig.route.held_frames == 0
        assert rig.camera.sent == ["camera_on", "camera_off"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_tap_on_the_indicator_closes_the_camera_and_what_was_held_never_reaches_the_partner() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)
        await rig.route.close_camera()
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.route.held_frames == 0
        await rig.route.process_next()
        assert rig.partner.calls == 0
        await rig.route.close_camera()  # a second tap says nothing
        assert rig.camera.sent == ["camera_on", "camera_off"]
        await rig.route.open_camera()  # the check stands, so the camera may be asked for again
        assert rig.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("name", ["batch", "capture", "process", "close", "nonsense", ""])
def test_an_event_that_is_not_one_of_the_four_is_refused_loudly_and_changes_nothing(name: str) -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=1)
        before = (rig.route.session, list(rig.camera.sent))
        with pytest.raises(ValueError, match="^an event of the vision route is revoked, scope_changed, gate_changed or fenced$"):
            await rig.route.on_event(name)
        assert (rig.route.session, rig.camera.sent) == before

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_what_is_dropped_and_what_is_published_add_up_over_frames() -> None:
    async def scenario() -> None:
        rig = make_route(detections=[{"name": "face", "score": 0.9}, {"name": "bored", "score": 0.5}, {"name": "sad", "score": 0.5}])
        await stream(rig, frames=3)
        for _ in range(3):
            await rig.route.process_next()
        assert rig.route.dropped_detections == 6 and len(rig.route.session.published) == 3 and rig.route.partner_failures == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_what_the_partner_saw_is_published_while_the_check_stands() -> None:
    async def scenario() -> None:
        rig = make_route(detections=[{"name": "gaze_off_screen", "score": 0.7}, {"name": "confused", "score": 0.81}])
        await stream(rig, frames=1)
        await rig.route.process_next()
        published = rig.route.session.published
        assert [(o.kind, o.confidence) for o in published] == [(ObservationKind.GAZE_OFF_SCREEN, 0.7)]
        assert rig.route.dropped_detections == 1 and rig.route.partner_failures == 0

    asyncio.run(scenario())
