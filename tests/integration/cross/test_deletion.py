"""A deletion through every context that registered a manifest (specs/004-family FR-FAM-7, FAM-D10, SC-FAM-2; specs/002-learner-progress
FR-LRN-5, LRN-P1 S4), on `004`'s real gate and purge job in memory and on PostgreSQL.

The guardian deletes through the family context's consent flow; the gate closes at once and the `family.deletion` message schedules
the job. The job calls each registered `PurgeTarget` (progress's real one, over the store, and a recording stand-in for `001`'s
manifest, which does not exist yet) and finishes only when every schema has been purged; the sibling's rows are left alone; evidence
that the relay redelivers afterwards is dropped by the gate and brings nothing back; and a deleted child cannot be consented for again,
so nothing that was purged is restored. The camera, which holds nothing but memory, is closed by the next batch. A safety block, which
the purge clears with the rest of the gate (FAM-I3 (c)), no longer stops anything, because nothing starts for a deleted child."""

from __future__ import annotations

import asyncio

import pytest

from arkacademy.family.application.consent import ConsentDone
from arkacademy.family.application.purge import PurgeReport, PurgeService
from arkacademy.family.application.refusal import Refused
from arkacademy.family.domain.child_gate import Consent
from arkacademy.progress.application.ports import Handled
from arkacademy.progress.domain.evidence import Outcome
from arkacademy.progress.domain.progress import LearnerProgress
from tests.fixtures.family.world import RecordingTarget
from tests.integration.cross.rig import Stack
from tests.integration.vision.rig import synthetic_frame
from tests.property.progress.strategies import intro, lesson, recall

INDEPENDENT = Outcome.INDEPENDENT


def job_for(stack: Stack, *targets) -> PurgeService:
    world = stack.family
    return PurgeService(world.db, world.gates, world.households, world.purges, [stack.purge_target, *targets], world.clock)


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_deletion_purges_every_registered_manifest_and_only_the_deleted_child_and_nothing_comes_back(stack: Stack) -> None:
    tutoring = RecordingTarget("tutoring")  # `001`'s manifest, which does not exist yet

    async def scenario() -> None:
        # what every context holds of the child, and of the sibling
        assert [r.handled for r in await stack.deliver(intro("evt-1", 0), recall("evt-2", INDEPENDENT, 2, session="sess-2"), lesson("life-1"))] == [
            Handled.APPLIED] * 3
        assert (await stack.deliver(intro("evt-9", 0), lesson("life-9"), child=stack.sibling))[0].handled is Handled.APPLIED
        stack.unsafe_response("evt-b")
        await stack.open_camera(frames=2)
        await stack.route.process_next()
        assert len(stack.sent) == 1 and stack.family.gate(stack.child).blocks == frozenset({"evt-b"})
        job = job_for(stack, tutoring)

        # the guardian deletes: the gate closes at once, the message schedules the job
        assert stack.family.consent.delete(stack.guardian, stack.child) == ConsentDone(stack.child, 2, "deleted")
        assert stack.family.gate(stack.child).consent is Consent.DELETED
        stack.family.relay.pump()
        assert [j.child_id for j in stack.family.purge_jobs()] == [stack.child]

        # until the job has run: the camera closes at the next batch, evidence is dropped (nothing is applied to a deleted child)
        await stack.route.tick()
        assert stack.camera.sent == ["camera_on", "camera_off"] and stack.route.held_frames == 0
        await stack.route.on_frame(synthetic_frame(5))
        await stack.route.process_next()
        assert len(stack.sent) == 1
        dropped = await stack.deliver(recall("evt-3", INDEPENDENT, 30, session="sess-3"))
        assert [(r.handled, r.reason) for r in dropped] == [(Handled.DROPPED, "consent_deleted")]
        assert sorted((await stack.progress_of()).evidence) == ["evt-1", "evt-2"]  # still there: the purge has not run

        # the job: every manifest is called, and it finishes
        assert job.run() == PurgeReport((stack.child,), ())
        assert tutoring.purged == [stack.child]
        done = stack.family.purge_job(stack.child)
        assert done is not None and done.completed_at is not None and {schema for schema, _ in done.done} == {"progress", "tutoring", "family"}
        assert await stack.progress_of() == LearnerProgress(stack.child)  # nothing of the child is left in the progress schema
        assert all(r.learner_id != stack.child for r in await stack.store.processed_records()), "a processed row of the child survived"
        gate = stack.family.gate(stack.child)
        assert gate.consent is Consent.DELETED and (gate.blocks, gate.lease, gate.ledger) == (frozenset(), None, ())  # the tombstone

        # the sibling's rows are untouched, in every context
        sibling = await stack.progress_of(stack.sibling)
        assert sorted(sibling.evidence) == ["evt-9"] and sorted(sibling.lessons) == ["life-9"]
        assert stack.family.gate(stack.sibling).consent is Consent.GRANTED
        assert job.run() == PurgeReport((), ())  # a finished job is not run again

        # the relay redelivers what was already delivered: the gate says no, and nothing is brought back
        again = await stack.deliver(intro("evt-1", 0), recall("evt-2", INDEPENDENT, 2, session="sess-2"), lesson("life-1"))
        assert [(r.handled, r.reason) for r in again] == [(Handled.DROPPED, "consent_deleted")] * 3
        assert await stack.progress_of() == LearnerProgress(stack.child)

        # and a deleted child is not consented for again: Deleted is final, so nothing that was purged can be restored
        refused = stack.family.consent.grant(stack.guardian, stack.child, stack.consent(frozenset({"core"}), evidence="form-synthetic-2"))
        assert isinstance(refused, Refused) and refused.code == "consent-deleted"
        assert stack.family.gate(stack.child).consent is Consent.DELETED
        late = await stack.deliver(intro("evt-1", 0))
        assert (late[0].handled, late[0].reason) == (Handled.DROPPED, "consent_deleted")

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_manifest_that_fails_leaves_the_job_open_and_the_next_run_finishes_it_without_purging_twice(stack: Stack) -> None:
    """The job is overdue only after a week; until then a schema that cannot be reached is retried, and the ones that finished are not run again."""
    tutoring = RecordingTarget("tutoring", fail_times=1)

    async def scenario() -> None:
        await stack.deliver(intro("evt-1", 0))
        job = job_for(stack, tutoring)
        stack.family.consent.delete(stack.guardian, stack.child)
        stack.family.relay.pump()
        first = job.run()
        assert first == PurgeReport((), ((stack.child, "tutoring"),))  # progress is purged; tutoring could not be reached
        assert await stack.progress_of() == LearnerProgress(stack.child) and tutoring.purged == []
        assert job.overdue() == ()  # inside its week
        assert job.run() == PurgeReport((stack.child,), ()) and tutoring.purged == [stack.child]
        assert [schema for schema, _ in stack.family.purge_job(stack.child).done].count("progress") == 1  # not purged again

    asyncio.run(scenario())
