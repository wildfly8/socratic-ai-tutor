"""VIS-D11: a partner call takes its permit from the gate, for the length of that call (specs/010-vision VIS-P1 S-P1.2; FAM-P2 S3,
FAM-P1 S2). With fakes of the neighbours: a gate that is read afresh, a client camera, a partner and the real Nuance adapter over a
fake transport. The same swap against `004`'s real gate on PostgreSQL is `test_capture_guard_pg.py`.

A `GateToken` is bound to the transaction that read it and permits nothing after it ends, so the route does not keep the token of
its last batch: the `GateReader` hands out a token for the block of one call (`permit()`), and the adapter's `ProcessorGuard` asks it
for the purpose `vision` before any byte leaves."""

from __future__ import annotations

import asyncio
import time

import pytest

from socratic_ai_tutor.family.contracts import GateToken, ProcessorNotPermitted
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.ports import GateUnavailable
from tests.integration.vision.rig import make_route, synthetic_frame

ANSWER = {"partner": "nuance", "model_version": "m-1", "frame_time": 0.0, "detections": [{"name": "face", "score": 0.9}]}


def real_adapter(sent: list[bytes]):
    """The Nuance adapter over a transport that records what leaves, built for the endpoint and region of its own entry."""

    async def transport(data: bytes):
        sent.append(data)
        return ANSWER

    return nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region)


async def stream(rig, frames: int = 2) -> None:
    await rig.route.open_camera()
    for number in range(frames):
        await rig.clock.advance(0.1)
        await rig.route.on_frame(synthetic_frame(number))


@pytest.mark.invariant("VIS-P1", "integration")
def test_every_partner_call_takes_a_permit_of_its_own_and_gives_it_back_when_the_call_ends() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)
        for _ in range(3):
            await rig.route.process_next()
        assert rig.gate.permits_taken == 3 == rig.partner.calls
        assert rig.gate.log == ["permit-enter", "analyze", "permit-exit"] * 3, "the call was made outside its permit"
        assert len({id(p) for p in rig.partner.permits}) == 3 and all(isinstance(p, GateToken) for p in rig.partner.permits)
        await rig.route.process_next()  # nothing is held: no call, so no permit either
        assert rig.gate.permits_taken == 3

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_permit_is_given_back_when_the_partner_fails_and_when_the_call_is_cut() -> None:
    async def scenario() -> None:
        rig = make_route(partner_fails=1)
        await stream(rig, frames=2)
        await rig.route.process_next()  # an outage: the frame fails
        assert rig.gate.log == ["permit-enter", "analyze", "permit-exit"] and rig.route.partner_failures == 1
        await rig.clock.advance(1.8)  # the second frame has 0.1 s left to live
        rig.partner.hold = asyncio.Event()
        await asyncio.wait_for(rig.route.process_next(), 3.0)
        assert rig.gate.log[3:] == ["permit-enter", "analyze", "permit-exit"] and rig.route.partner_failures == 2
        assert rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_time_to_obtain_a_permit_counts_against_the_frames_two_seconds() -> None:
    """A gate that is slow to give a permit does not keep a frame beyond its life: the wait is cut with the call, and nothing is sent."""

    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=1)
        await rig.clock.advance(1.85)  # 0.05 s to live
        rig.gate.permit_hold = asyncio.Event()  # the permit never comes
        started = time.monotonic()
        await asyncio.wait_for(rig.route.process_next(), 3.0)
        assert time.monotonic() - started < 2.0, "the route waited for the gate beyond the frame's life"
        assert rig.gate.permits_taken == 1 and rig.partner.calls == 0
        assert rig.route.partner_failures == 1 and rig.route.held_frames == 0 and rig.gate.log == []

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_permit_is_the_gate_as_it_is_at_the_call_not_as_it_was_at_the_batch() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=2)
        await rig.route.process_next()
        rig.gate.revoke()  # committed; the route has not heard (the propagation window of A3) and no batch has run since
        await rig.route.process_next()
        before, after = rig.partner.permits
        assert before.consent_granted is True and "vision" in before.scopes
        assert after.consent_granted is False and after.scopes == frozenset(), "the second call carried the first batch's consent"

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("breaks", ["revoke", "remove_scope"])
def test_the_real_adapter_sends_nothing_for_a_frame_captured_in_the_window_of_a_revocation_or_a_scope_removal(breaks: str) -> None:
    """Defence in depth: the next batch would drop the frame, but a call that is made first is refused by the permit itself."""

    async def scenario() -> None:
        sent: list[bytes] = []
        rig = make_route(partner=real_adapter(sent))
        await stream(rig, frames=2)
        await rig.route.process_next()
        assert len(sent) == 1 and len(rig.route.session.published) == 1
        getattr(rig.gate, breaks)()  # the change commits; no event and no batch has reached the route
        await rig.route.process_next()  # does not raise: a refusal is a failed frame
        assert len(sent) == 1, "a frame left after the consent stopped permitting the partner for the camera"
        assert rig.route.partner_failures == 1 and rig.route.held_frames == 0 and len(rig.route.session.published) == 1

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_partner_that_is_not_permitted_is_a_failed_frame_and_never_an_error_of_the_route() -> None:
    """`ProcessorNotPermitted` is `family.contracts`' own exception and not a `PartnerError`: the route has to name it."""

    class Refusing:
        def __init__(self) -> None:
            self.calls = 0

        async def analyze(self, frame, *, permit):
            self.calls += 1
            raise ProcessorNotPermitted("the consent in force does not permit this processor for this purpose")

    async def scenario() -> None:
        refusing = Refusing()
        rig = make_route(partner=refusing)
        await stream(rig, frames=2)
        await rig.route.process_next()
        await rig.route.process_next()
        assert refusing.calls == 2 and rig.route.partner_failures == 2 and rig.route.held_frames == 0
        assert rig.route.session.published == () and rig.route.session.armed is True  # the next batch decides about the camera

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_gate_that_cannot_give_a_permit_sends_nothing_and_closes_the_camera() -> None:
    async def scenario() -> None:
        rig = make_route()
        await stream(rig, frames=3)
        rig.gate.permit_error = GateUnavailable("the learner gate did not answer")
        await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.route.gate_failures == 1 and rig.route.partner_failures == 0
        assert rig.camera.sent == ["camera_on", "camera_off"] and rig.route.held_frames == 0 and rig.route.session.buffer == ()
        assert rig.route.session.armed is False
        await rig.route.on_frame(synthetic_frame(9))  # the client is a moment late closing the camera
        await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.route.held_frames == 0
        await rig.route.open_camera()  # a batch passes (its view is fine), the camera opens, and the next call has no permit either
        await rig.route.on_frame(synthetic_frame(10))
        await rig.route.process_next()
        assert rig.route.gate_failures == 2 and rig.partner.calls == 0 and rig.route.session.armed is False  # each one is counted
        assert rig.camera.sent == ["camera_on", "camera_off", "camera_on", "camera_off"]
        rig.gate.permit_error = None
        await rig.route.open_camera()  # a good read brings the check back, and the camera is asked for again
        await rig.route.on_frame(synthetic_frame(12))
        await rig.route.process_next()
        assert rig.partner.calls == 1 and rig.camera.sent == ["camera_on", "camera_off", "camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_route_has_no_permit_of_its_own_to_keep() -> None:
    """The token of a batch would be bound to a transaction that has ended: the route holds none, and asks for one per call."""
    rig = make_route()
    assert not any(isinstance(value, GateToken) for value in vars(rig.route).values())
    assert not hasattr(rig.route, "_permit")
