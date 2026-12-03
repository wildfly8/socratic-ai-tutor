"""VIS-P1 against `004-family`'s real child gate (specs/010-vision T022b, T043): the vision route with the `GateReader` over
`ChildGate.token`, the real Nuance adapter over a fake transport, a fake client camera, and a guardian who consents, revokes and
changes the scopes through the family context's own consent flow. On the in-memory reference and on a throwaway PostgreSQL 16
(`make_world`); T022 ran the same scenarios against a gate that was a fake read afresh at every batch.

What the real gate adds: a revocation commits under the gate's exclusive lock and so waits for a call that holds a permit; a token
read afterwards says so; a gate that is locked by a change in flight cannot be read in time, and no token means no camera.
GS-VIS-02, GS-CONSENT-01 (the vision part). Synthetic frames only, no network, no real child."""

from __future__ import annotations

import asyncio
import itertools
import threading
from dataclasses import dataclass, field
from typing import Any

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone, ConsentPolicy
from socratic_ai_tutor.family.contracts import RegistryRow
from socratic_ai_tutor.family.domain.child_gate import Consent
from socratic_ai_tutor.shared.scope import GuardianScope
from socratic_ai_tutor.vision.adapters.family_gate import FamilyGateReader
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.route import VisionRoute
from socratic_ai_tutor.vision.domain.session import VisionSession
from tests.fixtures.family.world import World, registry_rows
from tests.integration.vision.rig import WORDS, FakeCamera, FakeClock, synthetic_frame

CORE_AND_VISION = frozenset({"core", "vision"})
ANSWER = {"partner": "nuance", "model_version": "m-1", "frame_time": 0.0,
          "detections": [{"name": "face", "score": 0.9}, {"name": "confused", "score": 0.8}]}


@dataclass
class Wiring:
    world: World
    guardian: GuardianScope
    child: str
    route: VisionRoute
    clock: FakeClock
    camera: FakeCamera
    sent: list[bytes]
    lesson_epoch: list[int] = field(default_factory=lambda: [1])  # what `001` says the connection's lesson epoch is: one cell
    flag: list[bool] = field(default_factory=lambda: [True])  # the deployment's gate, as `009`'s configuration says
    in_call: threading.Event = field(default_factory=threading.Event)
    hold: asyncio.Event | None = None  # a transport that does not answer until it is told to

    def consent(self, scopes: frozenset[str]) -> Any:
        return self.world.request(scopes, disclosure=self.world.consent.offer(scopes).required)


def wire(make_world, *, lock_timeout_s: float = 30.0) -> Wiring:
    rows = (*registry_rows(), RegistryRow(ENTRY, frozenset({"vision"})))  # the registry lists the partner the adapter is built for
    world = make_world(rows=rows, policy=ConsentPolicy(vision_gate_open=True))  # the family's own switch, in a test world
    guardian, (child,) = world.family()
    request = world.request(CORE_AND_VISION, disclosure=world.consent.offer(CORE_AND_VISION).required)
    assert world.consent.grant(guardian, child, request) == ConsentDone(child, 1, "granted")
    clock, camera, sent = FakeClock(), FakeCamera(), []
    wiring = Wiring(world, guardian, child, None, clock, camera, sent)  # type: ignore[arg-type]

    async def transport(data: bytes):
        sent.append(data)
        wiring.in_call.set()
        if wiring.hold is not None:
            await wiring.hold.wait()
        return ANSWER

    reader = FamilyGateReader(world.gates, lambda who: world.begin(lock_timeout_s, who), child,
                              gate_open=lambda: wiring.flag[0], lesson_epoch=lambda: wiring.lesson_epoch[0])
    numbers = itertools.count(1)
    wiring.route = VisionRoute(
        VisionSession(1, WORDS), gate=reader, partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region),
        camera=camera, clock=clock, new_frame_id=lambda: f"frame-{next(numbers)}")
    return wiring


async def stream(wiring: Wiring, frames: int) -> None:
    await wiring.route.open_camera()
    for number in range(frames):
        await wiring.clock.advance(0.1)
        await wiring.route.on_frame(synthetic_frame(number))


@pytest.mark.invariant("VIS-P1", "integration")
def test_with_the_consent_a_frame_reaches_the_partner_and_what_it_saw_is_published(make_world) -> None:
    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 2)
        assert wiring.camera.sent == ["camera_on"]
        await wiring.route.process_next()
        assert wiring.sent == [synthetic_frame(0).reveal()]
        assert [o.kind.value for o in wiring.route.session.published] == ["face_present"]  # "confused" was dropped and counted
        assert wiring.route.dropped_detections == 1 and wiring.route.partner_failures == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("change", ["revoke", "remove_scope", "delete"])
def test_a_change_of_consent_stops_the_camera_at_the_next_batch_and_no_frame_leaves_after_it(make_world, change: str) -> None:
    """GS-VIS-02 against the real gate: the guardian's change commits; the route has not heard (the window of A3); the frames
    captured meanwhile are dropped by the next batch before any call, and the camera stays off."""

    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 3)
        await wiring.route.process_next()
        assert len(wiring.sent) == 1
        if change == "revoke":
            assert wiring.world.consent.revoke(wiring.guardian, wiring.child) == ConsentDone(wiring.child, 2, "revoked")
        elif change == "delete":
            assert wiring.world.consent.delete(wiring.guardian, wiring.child) == ConsentDone(wiring.child, 2, "deleted")
        else:
            update = wiring.world.consent.update(wiring.guardian, wiring.child, wiring.consent(frozenset({"core"})))
            assert update == ConsentDone(wiring.child, 2, "updated")
        await wiring.clock.advance(0.1)
        await wiring.route.on_frame(synthetic_frame(7))  # a frame of the window
        await wiring.route.tick()
        assert wiring.camera.sent == ["camera_on", "camera_off"] and wiring.route.held_frames == 0
        for _ in range(3):
            await wiring.route.process_next()
        await wiring.route.on_frame(synthetic_frame(8))
        await wiring.route.process_next()
        assert len(wiring.sent) == 1, "a frame left after the batch that saw the change"
        assert wiring.route.session.armed is False

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("change", ["revoke", "remove_scope"])
def test_a_call_made_before_the_next_batch_is_refused_by_the_permit_and_sends_nothing(make_world, change: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 2)
        if change == "revoke":
            wiring.world.consent.revoke(wiring.guardian, wiring.child)
        else:
            wiring.world.consent.update(wiring.guardian, wiring.child, wiring.consent(frozenset({"core"})))
        await wiring.route.process_next()  # no batch and no event yet: the permit itself says no
        assert wiring.sent == [] and wiring.route.partner_failures == 1 and wiring.route.held_frames == 1

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_revocation_that_arrives_during_a_call_waits_for_it_and_the_frame_that_follows_is_refused(make_world) -> None:
    """The call holds the gate row shared: the revocation is ordered after it (FAM-P1), so no frame is sent after the revocation
    commits, and the one that was in flight was sent under a consent that held when it left."""

    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 2)
        wiring.hold = asyncio.Event()
        committed: list[object] = []
        revoker = threading.Thread(
            target=lambda: committed.append(wiring.world.consent.revoke(wiring.guardian, wiring.child)), daemon=True)
        calling = asyncio.create_task(wiring.route.process_next())
        while not wiring.in_call.is_set():
            await asyncio.sleep(0.01)  # the frame is with the partner, and the call holds its permit
        revoker.start()
        await asyncio.sleep(0.4)
        assert committed == [] and wiring.world.gate(wiring.child).consent is Consent.GRANTED, "the revocation did not wait for the call"
        wiring.hold.set()
        await calling
        revoker.join(30)
        assert committed == [ConsentDone(wiring.child, 2, "revoked")] and wiring.world.gate(wiring.child).consent is Consent.REVOKED
        assert len(wiring.sent) == 1 and len(wiring.route.session.published) == 1
        await wiring.route.process_next()  # the second frame was held before the revocation: its permit says revoked
        assert len(wiring.sent) == 1 and wiring.route.partner_failures == 1
        await wiring.route.tick()
        assert wiring.route.session.armed is False and wiring.camera.sent == ["camera_on", "camera_off"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_gate_that_a_change_in_flight_keeps_locked_cannot_be_read_in_time_and_no_token_means_no_camera(make_world) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, lock_timeout_s=0.3)
        await stream(wiring, 2)
        holder = wiring.world.begin(30, wiring.child)
        wiring.world.gate_rows.read_exclusive(holder, wiring.child)  # a guardian's change is in the middle of its transaction
        await wiring.route.tick()
        assert wiring.route.gate_failures == 1 and wiring.camera.sent == ["camera_on", "camera_off"]
        assert wiring.route.held_frames == 0 and wiring.route.session.armed is False
        holder.rollback()
        await wiring.route.open_camera()  # the change did not commit: a good read brings the check back
        assert wiring.route.session.armed is True and wiring.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_after_a_re_consent_the_camera_comes_back_only_when_it_is_asked_for(make_world) -> None:
    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 1)
        wiring.world.consent.revoke(wiring.guardian, wiring.child)
        await wiring.route.tick()
        assert wiring.camera.sent == ["camera_on", "camera_off"]
        request = wiring.world.request(CORE_AND_VISION, disclosure=wiring.world.consent.offer(CORE_AND_VISION).required,
                                       evidence="form-synthetic-2")
        assert wiring.world.consent.grant(wiring.guardian, wiring.child, request) == ConsentDone(wiring.child, 3, "granted")
        await wiring.route.tick()  # the check passes again ...
        assert wiring.route.session.armed is True and wiring.camera.sent == ["camera_on", "camera_off"]
        await wiring.route.on_frame(synthetic_frame(3))  # ... but nobody asked for the camera
        assert wiring.route.held_frames == 0
        await wiring.route.open_camera()
        assert wiring.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_deployments_gate_and_the_lesson_epoch_still_decide_whatever_the_consent_says(make_world) -> None:
    async def scenario() -> None:
        wiring = wire(make_world)
        await stream(wiring, 1)
        wiring.flag[0] = False  # the owner's deploy closes the gate
        await wiring.route.tick()
        assert wiring.camera.sent == ["camera_on", "camera_off"] and wiring.route.session.armed is False
        wiring.flag[0] = True
        wiring.lesson_epoch[0] = 2  # a newer connection holds the lesson: this one is fenced
        await wiring.route.tick()
        assert wiring.route.session.armed is False
        wiring.lesson_epoch[0] = 1
        await wiring.route.tick()
        assert wiring.route.session.armed is True

    asyncio.run(scenario())
