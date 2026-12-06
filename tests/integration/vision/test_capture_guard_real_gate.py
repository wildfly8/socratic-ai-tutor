"""VIS-P1 against `004-family`'s real learner gate (specs/010-vision T022b, T043, T062): the vision route with the `GateReader` over
`LearnerGate.token`, the real Nuance adapter over a fake transport, a fake client camera, and the account holder who consents, revokes
and changes the scopes through the family context's own consent flow: a guardian for a minor, the learner themselves for an adult
(FAM-D35, FAM-D36). Every scenario runs for both holders, on the in-memory reference and on a throwaway PostgreSQL 16 (`make_world`);
T022 ran the same scenarios against a gate that was a fake read afresh at every batch.

What the real gate adds: a revocation commits under the gate's exclusive lock and so waits for a call that holds a permit; a token
read afterwards says so; a gate that is locked by a change in flight cannot be read in time, and no token means no camera.

The two cases of T062 (FR-VIS-8) are named in the tests: *a learner's own `vision` consent with the gate closed captures nothing* (an
adult's own consent never opens the camera while the deployment's gate is closed, which only the owner opens: AGENTS.md), and *consent
withdrawn by the learner or by a minor's guardian stops the next batch*.
GS-VIS-02, GS-CONSENT-01 (the vision part). Synthetic frames and synthetic learners only, no network, no real person."""

from __future__ import annotations

import asyncio
import itertools
import threading
from dataclasses import dataclass, field

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone, ConsentPolicy, ConsentRequest
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import RegistryRow
from socratic_ai_tutor.family.domain.learner_gate import Consent, Party
from socratic_ai_tutor.vision.adapters.family_gate import FamilyGateReader
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.route import VisionRoute
from socratic_ai_tutor.vision.domain.session import VisionSession
from tests.fixtures.family.world import World, registry_rows
from tests.integration.vision.rig import LABELS, FakeCamera, FakeClock, synthetic_frame

CORE_AND_VISION = frozenset({"core", "vision"})
ANSWER = {"partner": "nuance", "model_version": "m-1", "frame_time": 0.0,
          "detections": [{"name": "face", "score": 0.9}, {"name": "confused", "score": 0.8}]}
MINOR, ADULT = "guardian-for-a-minor", "adult-for-themselves"
HOLDERS = [MINOR, ADULT]  # whose consent it is: a verified guardian's for a minor, the learner's own for an adult (`004` FAM-D36)


@pytest.fixture(params=HOLDERS)
def kind(request) -> str:
    return request.param


@dataclass
class Wiring:
    world: World
    kind: str  # MINOR or ADULT
    holder: Party  # the account holder: the guardian that covers the minor, or the learner themselves
    learner: str
    route: VisionRoute
    clock: FakeClock
    camera: FakeCamera
    sent: list[bytes]
    session_epoch: list[int] = field(default_factory=lambda: [1])  # what `001` says the connection's lesson epoch is: one cell
    flag: list[bool] = field(default_factory=lambda: [True])  # the deployment's gate, as `009`'s configuration says
    in_call: threading.Event = field(default_factory=threading.Event)
    hold: asyncio.Event | None = None  # a transport that does not answer until it is told to

    def consent(self, scopes: frozenset[str], *, second: bool = False) -> ConsentRequest:
        """A consent request as this holder makes it: a guardian's signed form, or the adult's own authenticated session."""
        if self.kind == ADULT:
            evidence = self.world.self_verifier.open_session(self.learner)
        else:
            evidence = "form-synthetic-2" if second else "form-synthetic-1"
        return self.world.request(scopes, disclosure=self.world.consent.offer(scopes).required, evidence=evidence)


def wire(make_world, kind: str, *, lock_timeout_s: float = 30.0, vision_gate_open: bool = True, consent: bool = True) -> Wiring:
    """A learner of the kind, with a consent to `core` and `vision` unless `consent` is false, and a route over their real gate.

    `vision_gate_open` is the family's own switch (`ConsentPolicy`: whether a consent may name `vision` at all, FAM-D2); the
    deployment's gate, which the route reads at every batch, is the `flag` cell of the wiring, open until a test closes it."""
    rows = (*registry_rows(), RegistryRow(ENTRY, frozenset({"vision"})))  # the registry lists the partner the adapter is built for
    world = make_world(rows=rows, policy=ConsentPolicy(vision_gate_open=vision_gate_open))
    if kind == ADULT:
        holder: Party = world.adult()
        learner = holder.learner_id
    else:
        holder, (learner,) = world.family()
    clock, camera, sent = FakeClock(), FakeCamera(), []
    wiring = Wiring(world, kind, holder, learner, None, clock, camera, sent)  # type: ignore[arg-type]
    if consent:
        assert world.consent.grant(holder, learner, wiring.consent(CORE_AND_VISION)) == ConsentDone(learner, 1, "granted")

    async def transport(data: bytes):
        sent.append(data)
        wiring.in_call.set()
        if wiring.hold is not None:
            await wiring.hold.wait()
        return ANSWER

    reader = FamilyGateReader(world.gates, lambda who: world.begin(lock_timeout_s, who), learner,
                              gate_open=lambda: wiring.flag[0], session_epoch=lambda: wiring.session_epoch[0])
    numbers = itertools.count(1)
    wiring.route = VisionRoute(
        VisionSession(1, LABELS), gate=reader, partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region),
        camera=camera, clock=clock, new_frame_id=lambda: f"frame-{next(numbers)}")
    return wiring


async def stream(wiring: Wiring, frames: int) -> None:
    await wiring.route.open_camera()
    for number in range(frames):
        await wiring.clock.advance(0.1)
        await wiring.route.on_frame(synthetic_frame(number))


@pytest.mark.invariant("VIS-P1", "integration")
def test_with_the_consent_a_frame_reaches_the_partner_and_what_it_saw_is_published(make_world, kind: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 2)
        assert wiring.camera.sent == ["camera_on"]
        await wiring.route.process_next()
        assert wiring.sent == [synthetic_frame(0).reveal()]
        assert [o.kind.value for o in wiring.route.session.published] == ["face_present"]  # "confused" was dropped and counted
        assert wiring.route.dropped_detections == 1 and wiring.route.partner_failures == 0

    asyncio.run(scenario())


# --- a learner's own consent with the gate closed (T062, FR-VIS-8) ------------------------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_learners_own_vision_consent_with_the_gate_closed_captures_nothing(make_world, kind: str) -> None:
    """The learner consented to `vision` (an adult for themselves, a guardian for a minor) and the owner has not opened the
    deployment's gate: the camera is never turned on, no frame is held and none leaves, however often the route reads the gate. The
    consent is on the gate's record all the while, so that it is the closed gate alone that stops the camera."""

    async def scenario() -> None:
        wiring = wire(make_world, kind)
        wiring.flag[0] = False  # the owner's deploy has not opened the gate
        assert wiring.world.gate(wiring.learner).scopes == CORE_AND_VISION, "the consent to `vision` is on record"
        await wiring.route.open_camera()  # the learner asks for the camera ...
        for number in range(3):
            await wiring.clock.advance(0.1)
            await wiring.route.on_frame(synthetic_frame(number))  # ... a client streams frames all the same ...
            await wiring.route.tick()
            await wiring.route.process_next()  # ... and the loop offers them to the partner
        assert wiring.camera.sent == [], "the camera was turned on while the gate was closed"
        assert wiring.route.session.armed is False and wiring.route.held_frames == 0
        assert wiring.sent == [] and wiring.route.session.published == (), "a frame left while the gate was closed"
        assert wiring.route.refused > 0, "the client was refused, not left waiting"
        wiring.flag[0] = True  # the control: the owner opens the gate, and the very same consent now opens the camera
        await wiring.route.open_camera()
        assert wiring.camera.sent == ["camera_on"] and wiring.route.session.armed is True

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_an_adults_own_consent_never_opens_the_camera_in_the_default_build_where_both_gates_are_closed(make_world) -> None:
    """The default build: the family's switch is closed, so the adult's own request for `vision` is refused and what is recorded is
    `core`; the deployment's gate is closed too. Neither the one nor the other lets the camera open, and opening the deployment's
    gate alone does not either: the consent never held `vision`."""

    async def scenario() -> None:
        wiring = wire(make_world, ADULT, vision_gate_open=False, consent=False)
        wiring.flag[0] = False
        refused = wiring.world.consent.grant(wiring.holder, wiring.learner, wiring.consent(CORE_AND_VISION))
        assert refused == Refused("scope-not-offered"), "the family refuses a consent that names `vision` while its gate is closed"
        core = frozenset({"core"})
        assert wiring.world.consent.grant(wiring.holder, wiring.learner, wiring.consent(core)) == ConsentDone(wiring.learner, 1, "granted")
        await wiring.route.open_camera()
        await wiring.route.on_frame(synthetic_frame(0))
        await wiring.route.process_next()
        assert wiring.camera.sent == [] and wiring.sent == [] and wiring.route.held_frames == 0
        wiring.flag[0] = True  # the deployment's gate opens (the owner's word) and the consent still has no `vision`
        await wiring.route.open_camera()
        await wiring.route.on_frame(synthetic_frame(1))
        await wiring.route.process_next()
        assert wiring.camera.sent == [] and wiring.sent == [] and wiring.route.session.armed is False

    asyncio.run(scenario())


# --- consent withdrawn by the learner or by a minor's guardian (T062, FR-VIS-8) ---------------------------------------------


@pytest.mark.invariant("VIS-P1", "integration")
@pytest.mark.parametrize("change", ["revoke", "remove_scope", "delete"])
def test_consent_withdrawn_by_the_learner_or_by_a_minors_guardian_stops_the_next_batch_and_no_frame_leaves_after_it(
    make_world, kind: str, change: str,
) -> None:
    """GS-VIS-02 against the real gate: the account holder's change commits (the learner's own for an adult, the guardian's for a
    minor); the route has not heard (the window of A3); the frames captured meanwhile are dropped by the next batch before any call,
    and the camera stays off."""

    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 3)
        await wiring.route.process_next()
        assert len(wiring.sent) == 1
        if change == "revoke":
            assert wiring.world.consent.revoke(wiring.holder, wiring.learner) == ConsentDone(wiring.learner, 2, "revoked")
        elif change == "delete":
            assert wiring.world.consent.delete(wiring.holder, wiring.learner) == ConsentDone(wiring.learner, 2, "deleted")
        else:
            update = wiring.world.consent.update(wiring.holder, wiring.learner, wiring.consent(frozenset({"core"})))
            assert update == ConsentDone(wiring.learner, 2, "updated")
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
def test_a_call_made_before_the_next_batch_is_refused_by_the_permit_and_sends_nothing(make_world, kind: str, change: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 2)
        if change == "revoke":
            wiring.world.consent.revoke(wiring.holder, wiring.learner)
        else:
            wiring.world.consent.update(wiring.holder, wiring.learner, wiring.consent(frozenset({"core"})))
        await wiring.route.process_next()  # no batch and no event yet: the permit itself says no
        assert wiring.sent == [] and wiring.route.partner_failures == 1 and wiring.route.held_frames == 1

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_revocation_that_arrives_during_a_call_waits_for_it_and_the_frame_that_follows_is_refused(make_world, kind: str) -> None:
    """The call holds the gate row shared: the revocation is ordered after it (FAM-P1), so no frame is sent after the revocation
    commits, and the one that was in flight was sent under a consent that held when it left."""

    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 2)
        wiring.hold = asyncio.Event()
        committed: list[object] = []
        revoker = threading.Thread(
            target=lambda: committed.append(wiring.world.consent.revoke(wiring.holder, wiring.learner)), daemon=True)
        calling = asyncio.create_task(wiring.route.process_next())
        while not wiring.in_call.is_set():
            await asyncio.sleep(0.01)  # the frame is with the partner, and the call holds its permit
        revoker.start()
        await asyncio.sleep(0.4)
        assert committed == [] and wiring.world.gate(wiring.learner).consent is Consent.GRANTED, "the revocation did not wait for the call"
        wiring.hold.set()
        await calling
        revoker.join(30)
        assert committed == [ConsentDone(wiring.learner, 2, "revoked")]
        assert wiring.world.gate(wiring.learner).consent is Consent.REVOKED
        assert len(wiring.sent) == 1 and len(wiring.route.session.published) == 1
        await wiring.route.process_next()  # the second frame was held before the revocation: its permit says revoked
        assert len(wiring.sent) == 1 and wiring.route.partner_failures == 1
        await wiring.route.tick()
        assert wiring.route.session.armed is False and wiring.camera.sent == ["camera_on", "camera_off"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_gate_that_a_change_in_flight_keeps_locked_cannot_be_read_in_time_and_no_token_means_no_camera(make_world, kind: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, kind, lock_timeout_s=0.3)
        await stream(wiring, 2)
        holder = wiring.world.begin(30, wiring.learner)
        wiring.world.gate_rows.read_exclusive(holder, wiring.learner)  # the account holder's change is in the middle of its transaction
        await wiring.route.tick()
        assert wiring.route.gate_failures == 1 and wiring.camera.sent == ["camera_on", "camera_off"]
        assert wiring.route.held_frames == 0 and wiring.route.session.armed is False
        holder.rollback()
        await wiring.route.open_camera()  # the change did not commit: a good read brings the check back
        assert wiring.route.session.armed is True and wiring.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_after_a_re_consent_the_camera_comes_back_only_when_it_is_asked_for(make_world, kind: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 1)
        wiring.world.consent.revoke(wiring.holder, wiring.learner)
        await wiring.route.tick()
        assert wiring.camera.sent == ["camera_on", "camera_off"]
        again = wiring.consent(CORE_AND_VISION, second=True)
        assert wiring.world.consent.grant(wiring.holder, wiring.learner, again) == ConsentDone(wiring.learner, 3, "granted")
        await wiring.route.tick()  # the check passes again ...
        assert wiring.route.session.armed is True and wiring.camera.sent == ["camera_on", "camera_off"]
        await wiring.route.on_frame(synthetic_frame(3))  # ... but nobody asked for the camera
        assert wiring.route.held_frames == 0
        await wiring.route.open_camera()
        assert wiring.camera.sent == ["camera_on", "camera_off", "camera_on"]

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_deployments_gate_and_the_session_epoch_still_decide_whatever_the_consent_says(make_world, kind: str) -> None:
    async def scenario() -> None:
        wiring = wire(make_world, kind)
        await stream(wiring, 1)
        wiring.flag[0] = False  # the owner's deploy closes the gate
        await wiring.route.tick()
        assert wiring.camera.sent == ["camera_on", "camera_off"] and wiring.route.session.armed is False
        wiring.flag[0] = True
        wiring.session_epoch[0] = 2  # a newer connection holds the lesson: this one is fenced
        await wiring.route.tick()
        assert wiring.route.session.armed is False
        wiring.session_epoch[0] = 1
        await wiring.route.tick()
        assert wiring.route.session.armed is True

    asyncio.run(scenario())
