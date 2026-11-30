"""A guardian's changes of consent after the first grant, through every context that is swapped by now (specs/004-family FAM-I1, FAM-I3,
FAM-D11; specs/010-vision VIS-P1; specs/002-learner-progress LRN-P1, LRN-D9; specs/005-safety SAF-P1; specs/006-voice VOX-I3, VOX-D20),
on `004`'s real gate in memory and on PostgreSQL.

A re-consent after a revocation is a new consent (the epoch moves on): what the progress consumer dropped meanwhile and the relay
delivers again is applied now, and its record says so; the camera does not reopen by itself; the voice gateway calls its vendor
again at the next utterance, and keeps audio again only on a connection that opens under the new consent (VOX-I3 S2); and the safety
block that an unsafe response set before the revocation is still on the gate, so no lesson starts until a guardian acknowledges it.
A change of scope that leaves `core` stops what the scope was for and nothing else: the camera for `vision`, the retention of audio for
`audio`. What a deletion purged is not restored by any consent: that is `test_deletion.py`."""

from __future__ import annotations

import pytest

from arkacademy.family.application.consent import ConsentDone
from arkacademy.family.application.safety_ack import Acknowledged
from arkacademy.family.contracts import GateGrant, GateRefusal, RegistryRow
from arkacademy.progress.application.ports import Handled, ProcessedRecord
from arkacademy.progress.domain.evidence import Outcome
from arkacademy.vision.adapters.nuance import ENTRY as VISION_ENTRY
from arkacademy.voice.adapters.azure_speech import AzureSpeechConfig
from tests.fixtures.family.world import AZURE, AZURE_MOVED
from tests.integration.cross.rig import ALL_SCOPES, CORE_AND_AUDIO, CORE_AND_VISION, Stack
from tests.integration.vision.rig import synthetic_frame
from tests.property.progress.strategies import intro, lesson, recall

INDEPENDENT = Outcome.INDEPENDENT
CORE = frozenset({"core"})


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_re_consent_applies_what_was_redelivered_reopens_the_camera_only_on_request_calls_the_vendor_again_and_keeps_the_block_until_it_is_acknowledged(
    stack: Stack,
) -> None:
    async def scenario() -> None:
        await stack.deliver(intro("evt-1", 0))
        stack.unsafe_response("evt-9")
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1
        voice = await stack.voice().connect()
        await voice.child_says()
        assert (voice.vendor.heard, len(stack.objects.keys())) == (1, 1)

        # revoked: the camera closes, and the evidence of the weeks of the revocation is dropped, with its reason
        assert stack.family.consent.revoke(stack.guardian, stack.child) == ConsentDone(stack.child, 2, "revoked")
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"]
        dropped = await stack.deliver(recall("evt-2", INDEPENDENT, 2, session="sess-2"), lesson("life-1"))
        assert [(r.handled, r.reason) for r in dropped] == [(Handled.DROPPED, "consent_revoked")] * 2
        await voice.child_says()  # the vendor hears nothing of the weeks of the revocation, and nothing is kept
        assert (voice.vendor.heard, voice.runner.recognition_failures, voice.runner.audio_stopped, len(stack.objects.keys())) == (1, 1, True, 1)

        # re-consent: a new consent, epoch 3
        assert stack.family.consent.grant(stack.guardian, stack.child, stack.consent(evidence="form-synthetic-2")) == ConsentDone(
            stack.child, 3, "granted")

        # progress: the relay delivers again what it had dropped, and it is applied now; the record of the drop is replaced
        again = await stack.deliver(recall("evt-2", INDEPENDENT, 2, session="sess-2"), lesson("life-1"))
        assert [r.handled for r in again] == [Handled.APPLIED] * 2
        state = await stack.progress_of()
        assert sorted(state.evidence) == ["evt-1", "evt-2"] and sorted(state.lessons) == ["life-1"] and state.version == 3
        processed = {r.event_id: r for r in await stack.store.processed_records()}
        assert processed["evt-2"] == ProcessedRecord("evt-2", "tutoring.evidence", Handled.APPLIED, None, stack.child)
        assert processed["life-1"].handled is Handled.APPLIED and processed["life-1"].learner_id == stack.child

        # vision: the check passes again, and the camera does not reopen by itself; it does when it is asked for
        await stack.route.tick()
        assert stack.route.session.armed is True and stack.camera.sent == ["camera_on", "camera_off"]
        await stack.route.on_frame(synthetic_frame(4))
        assert stack.route.held_frames == 0  # nobody asked for the camera
        await stack.open_camera(frames=1)
        await stack.route.process_next()
        assert stack.camera.sent == ["camera_on", "camera_off", "camera_on"] and len(stack.sent) == 2

        # voice: the same connection is recognized again at once (every call asks the gate afresh), but it stopped keeping audio when the
        # scope was refused and does not start again by itself; a connection that opens under the new consent keeps audio again
        await voice.child_says()
        assert (voice.vendor.heard, voice.runner.recognition_failures, len(stack.objects.keys())) == (2, 1, 1)
        await voice.connect("conn-2")
        await voice.child_says()
        assert voice.vendor.heard == 3 and len(stack.objects.keys()) == 2 and voice.runner.audio_stopped is False

        # safety: the block of the unsafe response outlived the revocation and the re-consent; a guardian clears it, and then a lesson starts
        assert stack.family.gate(stack.child).blocks == frozenset({"evt-9"})
        with stack.family.begin(30, stack.child) as tx:
            assert stack.family.gates.acquire_for_start(tx, stack.child, "sess-new", 720) == GateRefusal("safety-block")
        assert stack.family.safety_ack.acknowledge(stack.guardian, stack.child, "evt-9") == Acknowledged(stack.child, "evt-9", 0)
        with stack.family.begin(30, stack.child) as tx:
            grant = stack.family.gates.acquire_for_start(tx, stack.child, "sess-new", 720)
        assert isinstance(grant, GateGrant) and grant.consent_epoch == 3

    stack.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_taking_the_vision_scope_away_stops_the_camera_and_nothing_else_and_giving_it_back_does_not_reopen_it(stack: Stack) -> None:
    async def scenario() -> None:
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1
        assert (await stack.deliver(intro("evt-1", 0)))[0].handled is Handled.APPLIED
        voice = await stack.voice().connect()
        await voice.child_says()
        assert (voice.vendor.heard, len(stack.objects.keys())) == (1, 1)

        # the guardian keeps `core` and `audio` and takes `vision` away: the epoch moves, the camera closes, the rest goes on
        update = stack.family.consent.update(stack.guardian, stack.child, stack.consent(CORE_AND_AUDIO))
        assert update == ConsentDone(stack.child, 2, "updated")
        await stack.route.on_frame(synthetic_frame(6))  # a frame of the window
        await stack.route.process_next()  # refused by the permit: `vision` is not in the consent
        assert len(stack.sent) == 1 and stack.route.partner_failures == 1
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"] and stack.route.held_frames == 0
        assert (await stack.deliver(recall("evt-2", INDEPENDENT, 3, session="sess-2")))[0].handled is Handled.APPLIED  # `core` is enough for progress
        await voice.child_says()
        assert (voice.vendor.heard, voice.runner.recognition_failures, len(stack.objects.keys())) == (2, 0, 2)  # and for the voice, audio included

        # `vision` again: the check passes, and the camera stays closed until it is asked for
        assert stack.family.consent.update(stack.guardian, stack.child, stack.consent()) == ConsentDone(stack.child, 3, "updated")
        await stack.route.tick()
        assert stack.route.session.armed is True and stack.camera.sent == ["camera_on", "camera_off"]
        assert sorted((await stack.progress_of()).evidence) == ["evt-1", "evt-2"]

    stack.run(scenario())


@pytest.mark.invariant("VOX-I3", "integration")
def test_taking_the_audio_scope_away_stops_the_retention_of_audio_and_nothing_else_and_giving_it_back_needs_a_new_connection(stack: Stack) -> None:
    async def scenario() -> None:
        await stack.open_camera(frames=2)
        voice = await stack.voice().connect()
        await voice.child_says()
        assert (voice.vendor.heard, len(stack.objects.keys())) == (1, 1)

        # the guardian keeps `core` and `vision` and takes `audio` away: the very next utterance is recognized and kept nowhere
        assert stack.family.consent.update(stack.guardian, stack.child, stack.consent(CORE_AND_VISION)) == ConsentDone(stack.child, 2, "updated")
        await voice.child_says()
        assert (voice.vendor.heard, voice.runner.recognition_failures, voice.runner.audio_stopped) == (2, 0, True)
        assert len(stack.objects.keys()) == 1, "audio was kept after the scope was taken away"
        await voice.tutor_says()
        assert voice.vendor.spoke == 1 and voice.runner.speech_failures == 0  # the tutor goes on speaking
        await stack.route.process_next()  # the camera was never the audio's business
        assert len(stack.sent) == 1 and stack.route.partner_failures == 0
        assert (await stack.deliver(intro("evt-1", 0)))[0].handled is Handled.APPLIED

        # `audio` again: a connection that opens under it keeps audio; the one that stopped does not start again by itself
        assert stack.family.consent.update(stack.guardian, stack.child, stack.consent()) == ConsentDone(stack.child, 3, "updated")
        await voice.child_says()
        assert len(stack.objects.keys()) == 1
        await voice.connect("conn-2")
        await voice.child_says()
        assert len(stack.objects.keys()) == 2 and voice.vendor.heard == 4

    stack.run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_vendor_that_moves_receives_nothing_from_the_voice_gateway_until_the_guardian_accepts_the_new_entry(stack: Stack) -> None:
    """GS-CONSENT-04 through the voice gateway: the vendor moves its processing (a new registry entry, not an edit), the gateway is
    deployed with the new region, and the consent in force, which names the old entry, permits nothing until the guardian re-consents."""

    async def scenario() -> None:
        old = await stack.voice().connect()
        await old.child_says()
        assert old.vendor.heard == 1  # Korea Central, as the guardian accepted

        world = stack.family
        world.registry.register(RegistryRow(AZURE_MOVED, CORE))  # the vendor moves: a new entry; the old one is retired
        world.registry.retire(AZURE.hash)
        moved = await stack.voice(stack.sibling, AzureSpeechConfig(region="japaneast")).connect()  # a gateway deployed with the new region
        await moved.child_says()
        await moved.tutor_says()
        assert (moved.vendor.heard, moved.vendor.spoke) == (0, 0), "the vendor was sent something that the guardian never accepted"
        assert (moved.runner.recognition_failures, moved.runner.speech_failures) == (1, 1) and moved.delivered == 0

        # the guardian is shown the new entry and accepts it: the next utterance goes to the new region
        offer = world.consent.offer(ALL_SCOPES)
        assert AZURE_MOVED.hash in offer.required and AZURE.hash not in offer.required and VISION_ENTRY.hash in offer.required
        refused = world.consent.update(stack.guardian, stack.sibling, world.request(ALL_SCOPES, disclosure=world.consent.offer(CORE).required))
        assert refused.code == "disclosure-incomplete"  # a screen that does not show everything the scopes need is no consent
        assert world.consent.update(stack.guardian, stack.sibling, stack.consent()) == ConsentDone(stack.sibling, 2, "updated")
        await moved.child_says()
        assert moved.vendor.heard == 1 and moved.runner.recognition_failures == 1 and moved.delivered == 1
        assert {request.url.host for request in moved.vendor.requests} == {AzureSpeechConfig(region="japaneast").stt_host}

    stack.run(scenario())
