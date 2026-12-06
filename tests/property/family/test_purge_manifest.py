"""FAM-P1, the purge clause (004-family invariants.md; specs/004-family T110, FR-FAM-7, SC-FAM-2, FAM-D10, FAM-D33): a deletion job writes
nothing but the deletion, and **completes exactly when every expected schema has a target that has succeeded**.

The model is the real `PurgeService` over the in-memory reference gate, one to three deleted learners, a sibling that is never deleted, and
a manifest of recording targets: which schemas the deployment expects, which of them have a target, and which targets fail for a number of
runs. J, checked after every run: (1) a job is complete iff no expected schema lacks a target and every registered target has succeeded for the
learner, (2) only a complete job removes the family's rows of the learner (the profile, the gate's content beyond its tombstone) and an
incomplete one leaves them, (3) a target is called only for a deleted learner, never again after it succeeded for that learner, and never for
the sibling, (4) a schema with no target is reported in the run's failures for every open job, and (5) a job that is open for a week is
overdue. Mutants `FAM-P1/mu-7` (a job completes with a missing target) and `mu-8` (a job completes with a failed target) are killed here.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.family.application.purge import FAMILY_SCHEMA, PurgeService
from socratic_ai_tutor.family.domain.learner_gate import Consent, RequestDeletion
from tests.fixtures.family.world import RecordingTarget, World

POOL = ("progress", "audio", "tutoring", "vision", "safety")
DELETED_IDS = ("learner-synthetic-1", "learner-synthetic-2", "learner-synthetic-3")
SIBLING = "learner-synthetic-9"


@st.composite
def manifests(draw):
    expected = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=6, unique=True))
    registered = draw(st.lists(st.sampled_from(POOL), min_size=0, max_size=6, unique=True))
    fails = {schema: draw(st.integers(0, 2)) for schema in registered}
    learners = draw(st.integers(1, 3))
    return tuple(expected), tuple(registered), fails, learners


@pytest.mark.invariant("FAM-P1", "property")
@given(manifests(), st.integers(1, 4))
@settings(max_examples=120, deadline=None)
def test_a_deletion_completes_exactly_when_every_expected_schema_has_a_target_that_succeeded(manifest, runs: int) -> None:
    expected, registered, fails, count = manifest
    targets = tuple(RecordingTarget(schema, fail_times=fails[schema]) for schema in registered)
    world = World(targets=targets, expected=frozenset(expected))
    assert world.purge.missing() == frozenset(expected) - frozenset(registered)
    learners = DELETED_IDS[:count]
    for learner in (*learners, SIBLING):
        world.granted_learner(learner)
    for learner in learners:
        world.command(learner, RequestDeletion())
    world.relay.pump()
    completed: set[str] = set()
    missing = frozenset(expected) - frozenset(registered)
    for _ in range(runs):
        report = world.purge.run()
        for learner in report.completed:
            assert learner not in completed, "a finished job is never run again"
            completed.add(learner)
        for learner in learners:
            job = world.purge_job(learner)
            assert job is not None
            done = {schema for schema, _ in job.done}
            can_finish = not missing and done >= set(registered)
            assert (job.completed_at is not None) == (learner in completed) == can_finish and (FAMILY_SCHEMA in done) == can_finish  # (1), (2)
            if job.completed_at is None:
                assert all((learner, schema) in report.failed for schema in missing)  # (4)
        for target in targets:
            assert set(target.purged) <= set(learners) and len(target.purged) == len(set(target.purged))  # (3)
            assert SIBLING not in target.purged
    assert world.gate(SIBLING).consent is Consent.GRANTED
    world.clock.advance(7 * 24 * 3600 + 1)
    open_jobs = {job.learner_id for job in world.purge.overdue()}
    assert open_jobs == set(learners) - completed  # (5)


@pytest.mark.invariant("FAM-P1", "property")
@given(st.lists(st.sampled_from(POOL), min_size=0, max_size=5, unique=True))
@settings(max_examples=40, deadline=None)
def test_the_service_that_was_given_no_expectation_expects_the_whole_manifest(registered: list[str]) -> None:
    from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS

    world = World()
    service = PurgeService(world.db, world.gates, world.households, world.purges, [RecordingTarget(s) for s in registered], world.clock)
    assert service.missing() == LEARNER_DATA_SCHEMAS - set(registered) and LEARNER_DATA_SCHEMAS - set(registered)  # the pool lacks "outcomes"
    world.granted_learner(DELETED_IDS[0])
    world.command(DELETED_IDS[0], RequestDeletion())
    world.relay.pump()
    report = service.run()  # the default service never completes while a schema of the manifest has no target
    assert report.completed == () and {schema for _, schema in report.failed} >= (LEARNER_DATA_SCHEMAS - set(registered))
    job = world.purge_job(DELETED_IDS[0])
    assert job is not None and job.completed_at is None and FAMILY_SCHEMA not in {schema for schema, _ in job.done}
