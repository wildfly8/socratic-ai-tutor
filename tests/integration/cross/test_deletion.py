"""A deletion through every context that registered a manifest (specs/004-family FR-FAM-7, FAM-D10, SC-FAM-2; specs/002-learner-progress
FR-LRN-5, LRN-P1 S4; specs/006-voice FR-VOX-12, VOX-D21), on `004`'s real gate and purge job in memory and on PostgreSQL.

The guardian deletes through the family context's consent flow; the gate closes at once and the `family.deletion` message schedules
the job. The job calls each registered `PurgeTarget` (progress's real one, over the store, voice's real one, over the object store of the
retained audio, and a recording stand-in for `001`'s manifest, which does not exist yet) and finishes only when every schema has been
purged; the sibling's rows and the sibling's audio are left alone; evidence that the relay redelivers afterwards is dropped by the gate
and brings nothing back; and a deleted learner cannot be consented for again, so nothing that was purged is restored, audio included. The
camera, which holds nothing but memory, is closed by the next batch, and the voice gateway sends no more audio to its vendor. A safety
block, which the purge clears with the rest of the gate (FAM-I3 (c)), no longer stops anything, because nothing starts for a deleted
learner."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.application.purge import PurgeReport, PurgeService
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS
from socratic_ai_tutor.family.domain.household import Jurisdiction, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import Consent
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.shared.learnerdata import Nickname
from tests.fixtures.family.world import RecordingTarget
from tests.integration.cross.manifest import Manifest
from tests.integration.cross.rig import Stack
from tests.integration.vision.rig import synthetic_frame
from tests.property.progress.strategies import independent, session_fact


def job_for(stack: Stack, manifest: Manifest, *extra) -> PurgeService:
    return manifest.job(*extra)


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_deletion_purges_every_registered_manifest_and_only_the_deleted_learner_and_nothing_comes_back(stack: Stack) -> None:
    manifest = Manifest(stack)  # every context's target on the stack's real gate: `safety` and `outcomes` are recording stand-ins
    manifest.populate()
    assert manifest.held(stack.learner)["tutoring"] > 0

    async def scenario() -> None:
        # what every context holds of the learner, and of the sibling
        assert [r.handled for r in await stack.deliver(independent("evt-1", 0), independent("evt-2", 2, session="sess-2"), session_fact("life-1"))] == [
            Handled.APPLIED] * 3
        assert (await stack.deliver(independent("evt-9", 0), session_fact("life-9"), learner=stack.sibling))[0].handled is Handled.APPLIED
        stack.unsafe_response("evt-b")
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1 and stack.family.gate(stack.learner).blocks == frozenset({"evt-b"})
        voice = await stack.voice().connect()  # the learner's retained audio: three utterances, and the sibling's: one
        for _ in range(3):
            await voice.learner_says()
        sibling_voice = await stack.voice(stack.sibling).connect()
        await sibling_voice.learner_says()
        assert len(stack.objects.keys()) == 4 and voice.vendor.heard == 3
        job = job_for(stack, manifest)

        # the guardian deletes: the gate closes at once, the message schedules the job
        assert stack.family.consent.delete(stack.guardian, stack.learner) == ConsentDone(stack.learner, 2, "deleted")
        assert stack.family.gate(stack.learner).consent is Consent.DELETED
        stack.family.relay.pump()
        assert [j.learner_id for j in stack.family.purge_jobs()] == [stack.learner]

        # until the job has run: the camera closes at the next batch, evidence is dropped (nothing is applied to a deleted learner)
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"] and stack.route.held_frames == 0
        await stack.route.on_frame(synthetic_frame(5))
        await stack.route.process_next()
        assert len(stack.sent) == 1
        dropped = await stack.deliver(independent("evt-3", 30, session="sess-3"))
        assert [(r.handled, r.reason) for r in dropped] == [(Handled.DROPPED, "consent_deleted")]
        assert sorted(event for event, _ in (await stack.progress_of()).evidence) == ["evt-1", "evt-2"]  # still there: the purge has not run
        await voice.learner_says()  # the voice gateway stops sending audio to its vendor and keeping it, at once; what was kept waits for the job
        assert (voice.vendor.heard, voice.runner.recognition_failures, len(stack.objects.keys())) == (3, 1, 4)

        # the job: every manifest is called, and it finishes
        assert job.run() == PurgeReport((stack.learner,), ())
        assert manifest.safety.purged == [stack.learner] and manifest.outcomes.purged == [stack.learner]
        assert manifest.held(stack.learner) == {"tutoring": 0}  # the lessons are gone
        assert all(n > 0 for n in manifest.held(stack.sibling).values())  # the sibling's lessons stay
        done = stack.family.purge_job(stack.learner)
        assert done is not None and done.completed_at is not None
        assert {schema for schema, _ in done.done} == {*LEARNER_DATA_SCHEMAS, "family"}
        assert await stack.progress_of() == LearnerProgress(stack.learner)  # nothing of the learner is left in the progress schema
        assert stack.objects.keys() == [f"learners/{stack.sibling}/audio/{sibling_voice.session}/conn-1/0"], "the learner's audio survived its purge"
        assert all(r.learner_id != stack.learner for r in await stack.store.processed_records()), "a processed row of the learner survived"
        gate = stack.family.gate(stack.learner)
        assert gate.consent is Consent.DELETED and (gate.blocks, gate.lease, gate.ledger) == (frozenset(), None, ())  # the tombstone

        # the sibling's rows are untouched, in every context
        sibling = await stack.progress_of(stack.sibling)
        assert sorted(event for event, _ in sibling.evidence) == ["evt-9"] and sorted(sibling.sessions) == ["life-9"]
        assert stack.family.gate(stack.sibling).consent is Consent.GRANTED
        await sibling_voice.learner_says()  # the sibling's voice goes on, audio included
        assert (sibling_voice.vendor.heard, sibling_voice.runner.recognition_failures, len(stack.objects.keys())) == (2, 0, 2)
        assert job.run() == PurgeReport((), ())  # a finished job is not run again

        # the relay redelivers what was already delivered: the gate says no, and nothing is brought back
        again = await stack.deliver(independent("evt-1", 0), independent("evt-2", 2, session="sess-2"), session_fact("life-1"))
        assert [(r.handled, r.reason) for r in again] == [(Handled.DROPPED, "consent_deleted")] * 3
        assert await stack.progress_of() == LearnerProgress(stack.learner)

        # and a deleted learner is not consented for again: Deleted is final, so nothing that was purged can be restored
        refused = stack.family.consent.grant(stack.guardian, stack.learner, stack.consent(frozenset({"core"}), evidence="form-synthetic-2"))
        assert isinstance(refused, Refused) and refused.code == "consent-deleted"
        assert stack.family.gate(stack.learner).consent is Consent.DELETED
        late = await stack.deliver(independent("evt-1", 0))
        assert (late[0].handled, late[0].reason) == (Handled.DROPPED, "consent_deleted")
        await voice.connect("conn-2")  # a new connection of the deleted learner's tablet: no audio store, no vendor
        await voice.learner_says()
        assert voice.vendor.heard == 3 and not any(key.startswith(f"learners/{stack.learner}/") for key in stack.objects.items)

        # the household enrolls a learner again: a new id (a deleted id is never reused), consented anew, and nothing that was purged is in it
        scope = stack.family.household.guardian_scope(stack.guardian.guardian_id)
        profile = stack.family.household.add_learner(scope, Nickname("kid0"), Jurisdiction("US"), TimeZone("UTC"))
        assert not isinstance(profile, Refused) and profile.learner_id not in (stack.learner, stack.sibling)
        newcomer = profile.learner_id
        scope = stack.family.household.guardian_scope(stack.guardian.guardian_id)
        assert stack.family.consent.grant(scope, newcomer, stack.consent(evidence="form-synthetic-2")) == ConsentDone(newcomer, 1, "granted")
        assert await stack.progress_of(newcomer) == LearnerProgress(newcomer)
        fresh = await stack.voice(newcomer).connect()
        await fresh.learner_says()
        assert [key for key in stack.objects.items if key.startswith(f"learners/{newcomer}/")] == [
            f"learners/{newcomer}/audio/{fresh.session}/conn-1/0"]
        assert not any(key.startswith(f"learners/{stack.learner}/") for key in stack.objects.items), "the purged learner's audio came back"

    stack.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_manifest_that_fails_leaves_the_job_open_and_the_next_run_finishes_it_without_purging_twice(stack: Stack) -> None:
    """The job is overdue only after a week; until then a schema that cannot be reached is retried, and the ones that finished are not run again."""
    tutoring = RecordingTarget("zz-unreachable", fail_times=1)  # a schema that is not reachable on the first run

    async def scenario() -> None:
        await stack.deliver(independent("evt-1", 0))
        job = job_for(stack, Manifest(stack), tutoring)
        stack.family.consent.delete(stack.guardian, stack.learner)
        stack.family.relay.pump()
        first = job.run()
        assert first == PurgeReport((), ((stack.learner, "zz-unreachable"),))  # the others are purged; this one could not be reached
        assert await stack.progress_of() == LearnerProgress(stack.learner) and tutoring.purged == []
        assert job.overdue() == ()  # inside its week
        assert job.run() == PurgeReport((stack.learner,), ()) and tutoring.purged == [stack.learner]
        assert [schema for schema, _ in stack.family.purge_job(stack.learner).done].count("progress") == 1  # not purged again
        assert [schema for schema, _ in stack.family.purge_job(stack.learner).done].count("audio") == 1

    stack.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_deletion_with_a_schema_that_has_no_target_never_completes_and_nothing_of_the_family_is_removed(stack: Stack) -> None:
    """Fail closed (T110, FAM-D33): the job is open and overdue after a week while a schema that holds learner data has no registered target;
    the profile and the tombstone are not touched, the other schemas are purged, and registering the missing one lets the next run finish."""
    manifest = Manifest(stack)
    manifest.populate()
    world = stack.family
    targets = [t for t in manifest.targets() if t.schema != "outcomes"]  # the outcomes stand-in was never registered
    job = PurgeService(world.db, world.gates, world.households, world.purges, targets, world.clock)
    assert job.missing() == {"outcomes"}
    stack.family.consent.delete(stack.guardian, stack.learner)
    stack.family.relay.pump()

    assert job.run() == PurgeReport((), ((stack.learner, "outcomes"),))
    assert manifest.held(stack.learner)["tutoring"] == 0 and manifest.outcomes.purged == []  # purged where a target exists
    open_job = stack.family.purge_job(stack.learner)
    assert open_job is not None and open_job.completed_at is None and "family" not in {schema for schema, _ in open_job.done}
    world.clock.advance(7 * 24 * 3600 + 1)
    assert [j.learner_id for j in job.overdue()] == [stack.learner]  # visible: a deletion that cannot be carried out is overdue, not complete
    assert job.run() == PurgeReport((), ((stack.learner, "outcomes"),))  # and stays so

    complete = PurgeService(world.db, world.gates, world.households, world.purges, manifest.targets(), world.clock)
    assert complete.run() == PurgeReport((stack.learner,), ()) and manifest.outcomes.purged == [stack.learner]
    assert job.overdue() == () and complete.missing() == frozenset()
