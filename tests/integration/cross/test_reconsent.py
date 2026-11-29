"""A guardian's changes of consent after the first grant, through every context that is swapped by now (specs/004-family FAM-I1, FAM-I3,
FAM-D11; specs/010-vision VIS-P1; specs/002-learner-progress LRN-P1, LRN-D9; specs/005-safety SAF-P1), on `004`'s real gate in memory
and on PostgreSQL.

A re-consent after a revocation is a new consent (the epoch moves on): what the progress consumer dropped meanwhile and the relay
delivers again is applied now, and its record says so; the camera does not reopen by itself; and the safety block that an unsafe
response set before the revocation is still on the gate, so no lesson starts until a guardian acknowledges it. A change of scope that
leaves `core` stops the camera and nothing else. What a deletion purged is not restored by any consent: that is `test_deletion.py`."""

from __future__ import annotations

import asyncio

import pytest

from arkacademy.family.application.consent import ConsentDone
from arkacademy.family.application.safety_ack import Acknowledged
from arkacademy.family.contracts import GateGrant, GateRefusal
from arkacademy.progress.application.ports import Handled, ProcessedRecord
from arkacademy.progress.domain.evidence import Outcome
from tests.integration.cross.rig import Stack
from tests.integration.vision.rig import synthetic_frame
from tests.property.progress.strategies import intro, lesson, recall

INDEPENDENT = Outcome.INDEPENDENT


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_re_consent_applies_what_was_redelivered_reopens_the_camera_only_on_request_and_keeps_the_block_until_it_is_acknowledged(stack: Stack) -> None:
    async def scenario() -> None:
        await stack.deliver(intro("evt-1", 0))
        stack.unsafe_response("evt-9")
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1

        # revoked: the camera closes, and the evidence of the weeks of the revocation is dropped, with its reason
        assert stack.family.consent.revoke(stack.guardian, stack.child) == ConsentDone(stack.child, 2, "revoked")
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"]
        dropped = await stack.deliver(recall("evt-2", INDEPENDENT, 2, session="sess-2"), lesson("life-1"))
        assert [(r.handled, r.reason) for r in dropped] == [(Handled.DROPPED, "consent_revoked")] * 2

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

        # safety: the block of the unsafe response outlived the revocation and the re-consent; a guardian clears it, and then a lesson starts
        assert stack.family.gate(stack.child).blocks == frozenset({"evt-9"})
        with stack.family.begin(30, stack.child) as tx:
            assert stack.family.gates.acquire_for_start(tx, stack.child, "sess-new", 720) == GateRefusal("safety-block")
        assert stack.family.safety_ack.acknowledge(stack.guardian, stack.child, "evt-9") == Acknowledged(stack.child, "evt-9", 0)
        with stack.family.begin(30, stack.child) as tx:
            grant = stack.family.gates.acquire_for_start(tx, stack.child, "sess-new", 720)
        assert isinstance(grant, GateGrant) and grant.consent_epoch == 3

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_taking_the_vision_scope_away_stops_the_camera_and_nothing_else_and_giving_it_back_does_not_reopen_it(stack: Stack) -> None:
    async def scenario() -> None:
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1
        assert (await stack.deliver(intro("evt-1", 0)))[0].handled is Handled.APPLIED

        # the guardian keeps `core` and takes `vision` away: the epoch moves, the camera closes, evidence is still applied
        update = stack.family.consent.update(stack.guardian, stack.child, stack.consent(frozenset({"core"})))
        assert update == ConsentDone(stack.child, 2, "updated")
        await stack.route.on_frame(synthetic_frame(6))  # a frame of the window
        await stack.route.process_next()  # refused by the permit: `vision` is not in the consent
        assert len(stack.sent) == 1 and stack.route.partner_failures == 1
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"] and stack.route.held_frames == 0
        assert (await stack.deliver(recall("evt-2", INDEPENDENT, 3, session="sess-2")))[0].handled is Handled.APPLIED  # `core` is enough for progress

        # `vision` again: the check passes, and the camera stays closed until it is asked for
        assert stack.family.consent.update(stack.guardian, stack.child, stack.consent()) == ConsentDone(stack.child, 3, "updated")
        await stack.route.tick()
        assert stack.route.session.armed is True and stack.camera.sent == ["camera_on", "camera_off"]
        assert sorted((await stack.progress_of()).evidence) == ["evt-1", "evt-2"]

    asyncio.run(scenario())
