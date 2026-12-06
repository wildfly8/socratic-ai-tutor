"""A changed registry asks the account holders again (a minor's guardian, an adult themselves); a deletion is purged from every schema
within seven days."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.family.application.ports import PurgeJob, ReconsentRequest
from socratic_ai_tutor.family.application.purge import FAMILY_SCHEMA, PURGE_WITHIN, PurgeReport, PurgeService
from socratic_ai_tutor.family.contracts import ConsentChanged, LearnerDeleted, ProcessorEntry, RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate, RequestDeletion, RevokeConsent, SetSafetyBlock
from tests.fixtures.family.world import LEARNER, OTHER_LEARNER, SHOWN, SPEECH, SPEECH_MOVED, RecordingTarget, World

CORE = frozenset({"core"})
MOVED = (SHOWN - {SPEECH.hash}) | {SPEECH_MOVED.hash}  # what an account holder must have accepted once the vendor has moved


# --- re-consent --------------------------------------------------------------------------------------------------------


def moved_registry(world: World) -> None:
    world.registry.register(RegistryRow(SPEECH_MOVED, CORE))
    world.registry.retire(SPEECH.hash)


def test_nothing_is_asked_while_the_disclosure_covers_the_registry() -> None:
    world = World()
    world.granted_learner()
    assert world.reconsent.scan() == () and world.notifier.asked == []


def test_a_vendor_that_moves_its_processing_asks_every_affected_guardian_once() -> None:
    world = World()
    world.granted_learner()
    world.granted_learner(OTHER_LEARNER)
    moved_registry(world)
    requests = world.reconsent.scan()
    assert requests == (ReconsentRequest(LEARNER, frozenset({SPEECH_MOVED.hash}), world.clock.now()),
                        ReconsentRequest(OTHER_LEARNER, frozenset({SPEECH_MOVED.hash}), world.clock.now()))
    assert world.notifier.asked == [(LEARNER, frozenset({SPEECH_MOVED.hash})), (OTHER_LEARNER, frozenset({SPEECH_MOVED.hash}))]
    world.clock.advance(3600)
    assert world.reconsent.scan() == requests and len(world.notifier.asked) == 2  # asked once, not every night


def test_a_second_change_asks_again_with_what_is_now_missing() -> None:
    world = World()
    world.granted_learner()
    moved_registry(world)
    world.reconsent.scan()
    world.clock.advance(60)
    second = ProcessorEntry("Analytics provider (open)", "Analytics Vendor Inc.", "region-b", ("analytics.synthetic.example",),
                            "counts of the lessons that a learner took", ("lesson counts",))
    world.registry.register(RegistryRow(second, CORE))
    (request,) = world.reconsent.scan()
    assert request.missing == frozenset({SPEECH_MOVED.hash, second.hash}) and request.asked_at == world.clock.now()
    assert len(world.notifier.asked) == 2


def test_an_adult_is_asked_as_their_own_account_holder_and_answers_in_their_own_scope() -> None:
    world = World()
    me = world.adult()
    ref = world.self_verifier.open_session(me.learner_id)
    assert world.consent.grant(me, me.learner_id, world.request(evidence=ref)).kind == "granted"
    moved_registry(world)
    (request,) = world.reconsent.scan()
    assert request == ReconsentRequest(me.learner_id, frozenset({SPEECH_MOVED.hash}), world.clock.now())
    assert world.notifier.asked == [(me.learner_id, frozenset({SPEECH_MOVED.hash}))]
    assert world.reconsent_request(me.learner_id) == request  # what the adult's own settings screen shows
    done = world.consent.update(me, me.learner_id, world.request(disclosure=world.consent.offer(CORE).required))
    assert done.kind == "updated" and world.reconsent_request(me.learner_id) is None
    assert world.reconsent.scan() == () and len(world.notifier.asked) == 1


def test_an_adult_and_a_minor_are_asked_alike_and_no_one_answers_for_the_other() -> None:
    world = World()
    guardian, (minor,) = world.family()
    me = world.adult()
    world.consent.grant(guardian, minor, world.request())
    world.consent.grant(me, me.learner_id, world.request(evidence=world.self_verifier.open_session(me.learner_id)))
    moved_registry(world)
    assert sorted(r.learner_id for r in world.reconsent.scan()) == sorted([minor, me.learner_id])
    answer = world.request(disclosure=world.consent.offer(CORE).required)
    assert world.consent.update(guardian, me.learner_id, answer).code == "not-your-learner"  # a guardian has no claim on an adult
    assert world.consent.update(me, minor, answer).code == "not-your-learner"  # nor does an adult on a minor
    assert [r.learner_id for r in world.reconsent.scan()] == sorted([minor, me.learner_id])  # neither request was answered
    assert world.consent.update(guardian, minor, answer).kind == "updated"
    assert [r.learner_id for r in world.reconsent.scan()] == [me.learner_id]


def test_the_request_goes_when_the_guardian_re_consents_or_the_consent_ends() -> None:
    world = World()
    scope, (first, second) = world.family(learners=2)
    for learner in (first, second):
        world.consent.grant(scope, learner, world.request(frozenset({"core"})))
    moved_registry(world)
    assert len(world.reconsent.scan()) == 2
    world.consent.update(scope, first, world.request(disclosure=world.consent.offer(CORE).required))
    assert [r.learner_id for r in world.reconsent.scan()] == [second]
    world.consent.revoke(scope, second)
    assert world.reconsent.scan() == ()


def test_only_learners_whose_consent_is_granted_are_asked_and_the_scopes_decide_what_is_needed() -> None:
    world = World()
    world.new_learner()  # never consented
    world.granted_learner(OTHER_LEARNER, scopes=frozenset({"core", "audio"}))
    world.registry.register(RegistryRow(SPEECH_MOVED, frozenset({"vision"})))  # needs `vision`, which nobody consented to
    assert world.reconsent.scan() == () and world.notifier.asked == []


def test_a_gate_that_is_not_granted_is_not_asked_even_if_it_still_holds_scopes() -> None:
    world = World()
    moved_registry(world)
    world.put(LearnerGate(LEARNER, AgeBand.MINOR, Consent.REVOKED, CORE, None, frozenset(), 2))  # leftovers a defective writer could leave
    world.put(LearnerGate(OTHER_LEARNER, AgeBand.MINOR, Consent.DELETED, CORE, None, frozenset(), 2))
    assert world.reconsent.scan() == () and world.notifier.asked == []


def test_a_learner_that_needs_nothing_does_not_keep_the_scan_from_the_learners_after_it() -> None:
    world = World()
    world.put(LearnerGate("learner-synthetic-0", AgeBand.MINOR, Consent.REVOKED, CORE, None, frozenset(), 2))  # not granted: skipped
    world.granted_learner("learner-synthetic-1", disclosure=MOVED)  # covered: nothing to ask
    world.granted_learner("learner-synthetic-2")  # the one whose disclosure the vendor's move outdated
    moved_registry(world)
    assert [r.learner_id for r in world.reconsent.scan()] == ["learner-synthetic-2"]
    assert world.notifier.asked == [("learner-synthetic-2", frozenset({SPEECH_MOVED.hash}))]


def test_a_request_is_withdrawn_by_the_scan_once_the_disclosure_covers_the_registry_again() -> None:
    from socratic_ai_tutor.family.domain.learner_gate import UpdateConsent

    world = World()
    world.granted_learner()
    moved_registry(world)
    assert len(world.reconsent.scan()) == 1
    world.command(LEARNER, UpdateConsent(CORE, MOVED, frozenset()))  # not through the flow
    assert world.reconsent_request(LEARNER) is not None  # still on the books until the next scan
    assert world.reconsent.scan() == () and world.reconsent_request(LEARNER) is None


def test_a_stale_request_for_a_revoked_learner_is_withdrawn() -> None:
    world = World()
    world.granted_learner()
    moved_registry(world)
    world.reconsent.scan()
    assert world.reconsent_request(LEARNER) is not None
    world.command(LEARNER, RevokeConsent())
    assert world.reconsent.scan() == ()
    assert world.reconsent_request(LEARNER) is None  # withdrawn from the learner's own row, not only left out of the answer


def test_a_channel_that_is_down_leaves_nothing_half_done() -> None:
    world = World()
    world.granted_learner()
    moved_registry(world)
    world.notifier.fail = True
    with pytest.raises(ConnectionError):
        world.reconsent.scan()
    assert world.reconsent_request(LEARNER) is None
    world.notifier.fail = False
    assert len(world.reconsent.scan()) == 1 and len(world.notifier.asked) == 1


# --- the purge ---------------------------------------------------------------------------------------------------------


def purge_world(**kwargs) -> tuple[World, RecordingTarget, RecordingTarget]:
    tutoring, progress = RecordingTarget("tutoring"), RecordingTarget("progress")
    return World(targets=(tutoring, progress), **kwargs), tutoring, progress


def delete_learner(world: World) -> str:
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    world.consent.delete(scope, learner)
    world.relay.pump()
    return learner


def test_a_deletion_schedules_one_job_due_in_a_week_whatever_the_number_of_deliveries() -> None:
    world, *_ = purge_world()
    message = LearnerDeleted(LEARNER, 2)
    world.purge.schedule(message)
    world.clock.advance(3600)
    world.purge.schedule(message)
    world.purge.schedule(ConsentChanged(LEARNER, 2, "deleted"))
    job = world.purge_job(LEARNER)
    assert job == PurgeJob(LEARNER, world.clock.now() - timedelta(hours=1), world.clock.now() - timedelta(hours=1) + PURGE_WITHIN)
    assert timedelta(days=7) == PURGE_WITHIN and len(world.purge_jobs()) == 1


def test_the_purge_empties_every_schema_then_the_familys_own_rows_and_keeps_the_tombstone() -> None:
    world, tutoring, progress = purge_world()
    learner = delete_learner(world)
    with world.db.begin() as tx:
        world.gates.acquire_for_start(tx, learner, "s", 720)  # (refused: deleted) the gate has nothing to purge but its setting
    assert world.purge.run() == PurgeReport((learner,), ())
    assert tutoring.purged == [learner] and progress.purged == [learner]
    job = world.purge_job(learner)
    assert job.completed_at == world.clock.now()
    assert [schema for schema, _ in job.done] == ["tutoring", "progress", FAMILY_SCHEMA]
    gate = world.gate(learner)
    assert gate.consent is Consent.DELETED and gate.epoch == 2 and gate.ledger == () and gate.blocks == frozenset()
    with world.db.begin() as tx:
        assert world.households.of_learner(tx, learner) is None
    assert world.purge.run() == PurgeReport((), ()) and tutoring.purged == [learner]  # a finished job is not run again


def test_the_purge_of_the_gate_drops_what_the_gate_held_beyond_its_tombstone() -> None:
    world, _, _ = purge_world()
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    world.command(learner, SetSafetyBlock("cause-synthetic-1"))
    world.consent.delete(scope, learner)
    world.relay.pump()
    world.purge.run()
    assert world.gate(learner).blocks == frozenset() and world.gate(learner).limit_setting_s == 1200


def test_a_schema_that_fails_is_retried_and_the_others_are_not_run_again() -> None:
    world, tutoring, progress = purge_world()
    learner = delete_learner(world)
    progress.fail_times = 1
    assert world.purge.run() == PurgeReport((), ((learner, "progress"),))
    assert tutoring.purged == [learner] and progress.purged == []
    job = world.purge_job(learner)
    assert [schema for schema, _ in job.done] == ["tutoring"] and job.completed_at is None
    with world.db.begin() as tx:
        assert world.households.of_learner(tx, learner) is not None  # this context's own rows go last
    assert world.purge.run() == PurgeReport((learner,), ())
    assert tutoring.purged == [learner] and progress.purged == [learner]


def test_a_manifest_that_fails_does_not_keep_the_others_from_running_in_the_same_pass() -> None:
    first, second = RecordingTarget("first"), RecordingTarget("second")
    world = World(targets=(first, second))
    learner = delete_learner(world)
    first.fail_times = 1
    assert world.purge.run() == PurgeReport((), ((learner, "first"),))
    assert second.purged == [learner] and first.purged == []
    assert world.purge.run() == PurgeReport((learner,), ())
    assert first.purged == [learner] and second.purged == [learner]


def test_a_finished_job_does_not_hide_the_jobs_after_it() -> None:
    tutoring = RecordingTarget("tutoring")
    world = World(targets=(tutoring,))
    for learner in ("learner-synthetic-1", "learner-synthetic-2"):
        world.granted_learner(learner)
        world.command(learner, RequestDeletion())
    world.relay.pump()
    with world.db.begin() as tx:  # the first learner's job is already finished
        job = world.purge_job("learner-synthetic-1")
        world.purges.put(tx, PurgeJob(job.learner_id, job.requested_at, job.due_at, (("tutoring", world.clock.now()),),
                                      world.clock.now()))
    assert world.purge.run() == PurgeReport(("learner-synthetic-2",), ()) and tutoring.purged == ["learner-synthetic-2"]


def test_a_job_is_overdue_only_after_its_week() -> None:
    world, *_ = purge_world()
    learner = delete_learner(world)
    world.clock.advance(7 * 24 * 3600)
    assert world.purge.overdue() == ()  # due exactly now: not yet overdue
    world.clock.advance(1)
    assert [job.learner_id for job in world.purge.overdue()] == [learner]
    world.purge.run()
    assert world.purge.overdue() == ()


def test_two_manifests_for_one_schema_and_one_for_the_familys_own_are_refused() -> None:
    world = World()
    args = (world.db, world.gates, world.households, world.purges)
    PurgeService(*args, [RecordingTarget("a"), RecordingTarget("b")], world.clock, expected=())
    with pytest.raises(ValueError, match="^a schema has one manifest, and the family schema is this service's own$"):
        PurgeService(*args, [RecordingTarget("a"), RecordingTarget("a")], world.clock)
    with pytest.raises(ValueError, match="^a schema has one manifest, and the family schema is this service's own$"):
        PurgeService(*args, [RecordingTarget(FAMILY_SCHEMA)], world.clock)


def test_a_learner_that_was_never_a_member_of_a_household_is_purged_without_error() -> None:
    world, tutoring, _ = purge_world()
    world.granted_learner()
    world.command(LEARNER, RequestDeletion())
    world.relay.pump()
    assert world.purge.run().completed == (LEARNER,) and tutoring.purged == [LEARNER]
