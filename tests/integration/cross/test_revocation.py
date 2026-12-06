"""A revocation through every context that is swapped by now (GS-CONSENT-01; specs/004-family FAM-P1; specs/010-vision VIS-P1;
specs/002-learner-progress LRN-P1; specs/005-safety SAF-P1; specs/006-voice VOX-I3, VOX-D20), on `004`'s real gate in memory and on
PostgreSQL.

The guardian revokes through the family context's own consent flow. Then, in each context that holds something of the learner: the
vision session is disarmed and a frame is refused (by the permit itself when a call is made before the next batch, and by the batch
that closes the camera); the progress consumer drops every later delivery with the reason it records and leaves what it applied
before (a revocation purges nothing: a deletion does); the safety block that an unsafe response set stays in place, so that no
lesson starts; and the voice gateway sends the learner's audio to no vendor and keeps none of it, the tutor's sentences included. A
revocation that arrives while writers of three contexts hold the gate waits for them."""

from __future__ import annotations

import asyncio
import threading

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.family.domain.learner_gate import Consent
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import ConfiguredZone
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.safety.contracts import TOPIC
from tests.integration.cross.rig import Stack
from tests.integration.progress.fakes import AuditedUnitOfWork
from tests.integration.progress.harness import evidence_row
from tests.integration.vision.rig import synthetic_frame
from tests.property.progress.strategies import ZONE, independent, session_fact


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_revocation_disarms_the_camera_refuses_a_frame_drops_later_evidence_leaves_the_safety_block_and_silences_the_voice_vendor(
        stack: Stack,
    ) -> None:
    async def scenario() -> None:
        # before: evidence applied, an unsafe response blocked, the camera on and one frame answered
        before = await stack.deliver(independent("evt-1", 0), independent("evt-2", 2, session="sess-2"))
        assert [r.handled for r in before] == [Handled.APPLIED] * 2
        stack.unsafe_response("evt-9")
        assert stack.family.gate(stack.learner).blocks == frozenset({"evt-9"}) and [t for t, _ in stack.outbox.rows] == [TOPIC]
        await stack.open_camera(frames=3)
        await stack.route.process_next()
        assert len(stack.sent) == 1 and stack.camera.sent == ["camera_on"] and len(stack.route.session.published) == 1
        voice = await stack.voice().connect()  # the learner talks: the audio reaches the vendor and is kept, the tutor answers
        await voice.learner_says()
        await voice.tutor_says("Can you say brave?")
        assert (voice.vendor.heard, voice.vendor.spoke, len(stack.objects.keys())) == (1, 1, 1) and voice.socket.audio
        assert voice.delivered == 1 and voice.runner.recognition_failures == 0

        # the guardian revokes
        assert stack.family.consent.revoke(stack.guardian, stack.learner) == ConsentDone(stack.learner, 2, "revoked")

        # vision: a frame that is held, or captured in the window before the next batch, is refused by the permit itself ...
        await stack.clock.advance(0.1)
        await stack.route.on_frame(synthetic_frame(7))
        await stack.route.process_next()
        assert len(stack.sent) == 1 and stack.route.partner_failures == 1, "a frame reached the partner after the revocation"
        # ... and the next batch closes the camera and drops what was held
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"] and stack.route.held_frames == 0
        assert stack.route.session.armed is False
        await stack.route.on_frame(synthetic_frame(8))  # a client that is late closing the camera
        await stack.route.process_next()
        assert len(stack.sent) == 1 and stack.route.held_frames == 0

        # progress: later evidence is dropped with its recorded reason, and what was applied before stays
        late = await stack.deliver(independent("evt-3", 30, session="sess-3"), session_fact("life-1"))
        assert [(r.handled, r.reason) for r in late] == [(Handled.DROPPED, "consent_revoked")] * 2
        state = await stack.progress_of()
        assert sorted(event for event, _ in state.evidence) == ["evt-1", "evt-2"] and state.version == 2
        dropped = {r.event_id: (r.reason, r.learner_id) for r in await stack.store.processed_records() if r.handled is Handled.DROPPED}
        assert dropped == {"evt-3": ("consent_revoked", None), "life-1": ("consent_revoked", None)}, "a drop wrote a row about the learner"

        # safety: the block is still on the gate and the row of the incident is still there; no lesson starts without consent
        assert stack.family.gate(stack.learner).blocks == frozenset({"evt-9"}) and len(stack.outbox.rows) == 1
        with stack.family.begin(30, stack.learner) as tx:
            assert stack.family.gates.acquire_for_start(tx, stack.learner, "sess-new", 720) == GateRefusal("consent-not-granted")

        # voice: the learner's next answer reaches no vendor and is kept nowhere (the permit refuses, the audio store refuses), and neither
        # does the tutor's next sentence; the connection itself goes on, counting what it could not do
        await voice.learner_says()
        assert voice.vendor.heard == 1, "the learner's audio reached the vendor after the revocation"
        assert (voice.runner.recognition_failures, voice.runner.audio_stopped) == (1, True)
        assert stack.objects.keys() == [f"learners/{stack.learner}/audio/{voice.session}/conn-1/0"], "audio was kept after the revocation"
        assert voice.delivered == 1, "a transcript was made of audio that the vendor never heard"
        await voice.tutor_says("Great!", event="e-2")
        assert voice.vendor.spoke == 1 and voice.runner.speech_failures == 1, "a sentence reached the vendor after the revocation"

        # the sibling, whose guardian did not revoke, is served as before in every context
        assert (await stack.deliver(independent("evt-5", 0), learner=stack.sibling))[0].handled is Handled.APPLIED
        assert stack.family.gate(stack.sibling).consent is Consent.GRANTED
        sibling = await stack.voice(stack.sibling).connect()
        await sibling.learner_says()
        await sibling.tutor_says()
        assert (sibling.vendor.heard, sibling.vendor.spoke) == (1, 1) and len(stack.objects.keys()) == 2
        assert (sibling.runner.recognition_failures, sibling.runner.speech_failures, sibling.runner.audio_stopped) == (0, 0, False)

    stack.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_revocation_waits_for_the_evidence_transaction_and_the_partner_and_vendor_calls_that_hold_the_gate_and_all_end_under_the_consent(
    stack: Stack,
) -> None:
    """Share locks are compatible: a consumer's transaction, a partner call and a speech vendor's call hold the gate row together, and
    the revocation, which takes it exclusively, waits for all three. None is cut off, and after the revocation every context refuses."""
    outcome: list[object] = []

    async def scenario() -> None:
        slow = EvidenceConsumer(AuditedUnitOfWork(stack.store, delay=0.6), ConfiguredZone(ZONE))  # a transaction that stays open for 0.6 s
        holding = asyncio.Event()
        slow._uow.on_load = holding.set  # type: ignore[attr-defined]  # set once the consumer holds the gate's share lock
        await stack.open_camera(frames=2)
        stack.hold[0] = asyncio.Event()
        calling = asyncio.create_task(stack.route.process_next())
        while not stack.in_call.is_set():
            await asyncio.sleep(0.01)  # the frame is with the partner, and the call holds its permit
        voice = await stack.voice().connect()
        voice.vendor.hold = asyncio.Event()
        listening = asyncio.create_task(voice.learner_says())
        while not voice.vendor.in_call.is_set():
            await asyncio.sleep(0.01)  # the learner's answer is with the speech vendor, and that call holds its permit too
        applying = asyncio.create_task(slow.handle(evidence_row(independent("evt-1", 0), learner=stack.learner)))
        await holding.wait()  # the consumer holds the gate row too
        revoker = threading.Thread(target=lambda: outcome.append(stack.family.consent.revoke(stack.guardian, stack.learner)), daemon=True)
        revoker.start()
        await asyncio.sleep(0.3)
        assert outcome == [] and stack.family.gate(stack.learner).consent is Consent.GRANTED, "the revocation did not wait for the writers"
        stack.hold[0].set()
        voice.vendor.hold.set()
        await calling
        await listening
        result = await applying
        revoker.join(60)
        assert result.handled is Handled.APPLIED and outcome == [ConsentDone(stack.learner, 2, "revoked")]
        assert len(stack.sent) == 1 and len(stack.route.session.published) == 1  # the call that was in flight ended under its consent
        assert voice.vendor.heard == 1 and voice.delivered == 1 and voice.runner.recognition_failures == 0
        assert sorted(event for event, _ in (await stack.progress_of()).evidence) == ["evt-1"]  # and so did the transaction
        # after the revocation both refuse
        late = await stack.deliver(independent("evt-2", 5, session="sess-2"))
        assert (late[0].handled, late[0].reason) == (Handled.DROPPED, "consent_revoked")
        await stack.route.process_next()  # the second frame was held before the revocation: its permit says revoked
        assert len(stack.sent) == 1 and stack.route.partner_failures == 1
        voice.vendor.hold = None
        await voice.learner_says()  # and the next answer of the learner reaches no vendor
        assert voice.vendor.heard == 1 and voice.runner.recognition_failures == 1

    stack.run(scenario())
