"""The parent portal over the real family services, on the in-memory reference and on a real PostgreSQL 16 through a login that is no superuser
(FAM-D18: every transaction runs as the application's role in a child's or a guardian's scope, under forced row-level security): the
consent, gate and deletion flows that a guardian drives from a screen, and the isolation of one household from another by every route.
Synthetic guardians and children only (specs/004-family FAM-D19 to FAM-D26)."""

from __future__ import annotations

import threading

import pytest

from socratic_ai_tutor.family.application.purge import PURGE_WITHIN
from socratic_ai_tutor.family.application.revocation import OutboxRelay, RevocationHandler
from socratic_ai_tutor.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, RegistryRow
from socratic_ai_tutor.family.domain.child_gate import Consent, SetSafetyBlock
from tests.fixtures.family.world import CLAUDE, SPEECH, SPEECH_MOVED, RecordingTarget, World
from tests.unit.family.portal_support import (
    SKIP_IN_MUTATION_RUNS,
    Guardian,
    PortalRig,
    consent_body,
    make_rig,
    two_households,
    week_of_progress,
)
from tests.unit.family.test_portal_isolation import (
    CHILD_ROUTES,
    assert_only_household_a_was_touched,
    call,
    identities_so_far,
    scopes_opened,
    snapshot,
)

pytestmark = SKIP_IN_MUTATION_RUNS


def relay_of(rig: PortalRig) -> OutboxRelay:
    """The outbox relay of the platform, as it would deliver the family's messages: a revocation or a deletion ends the lesson that is
    running (through `001`'s closer, which here is the portal's scripted tutoring) and a deletion schedules its purge."""
    world = rig.world
    ender = RevocationHandler(world.db, world.gate_rows, rig.tutoring)
    return OutboxRelay(world.outbox, {TOPIC_CONSENT: [ender.handle], TOPIC_DELETION: [ender.handle, world.purge.schedule]})


@pytest.fixture()
def rig(make_world) -> PortalRig:
    return make_rig(make_world())


# --- the story of a family, from the first sign-in to the deletion ------------------------------------------------------------------------


def test_a_guardian_signs_in_adds_a_child_consents_sets_a_limit_has_a_lesson_reads_the_progress_and_deletes(make_world) -> None:
    targets = (RecordingTarget("tutoring"), RecordingTarget("progress"))
    rig = make_rig(make_world(targets=targets))
    g = rig.guardian("alpha", children=0)
    relay = relay_of(rig)

    cid = g.post("/api/children", json={"nickname": "Bori", "age_band": 5, "interests": ["music"]}).json()["child_id"]
    assert g.get("/api/me").json()["child_ids"] == [cid]
    assert g.post(f"/api/children/{cid}/lesson").json() == {"error": "lesson_not_started", "detail": "consent_needed"}  # nothing before consent

    assert g.post(f"/api/children/{cid}/consent", json=consent_body(g, cid, ("core", "audio"))).status_code == 201
    assert g.put(f"/api/children/{cid}/limit", json={"minutes": 30}).json()["limit"] == {"minutes": 30, "applies_from": "2027-01-19"}
    assert g.post(f"/api/children/{cid}/lesson").json() == {"lesson": {"running": True, "budget_minutes": 12}}
    assert g.get(f"/api/children/{cid}").json()["lesson"] == {"running": True}
    assert g.delete(f"/api/children/{cid}/lesson").json() == {"lesson": {"running": False}}
    assert g.get(f"/api/children/{cid}").json()["limit"] == {"minutes": 30, "today_minutes": 20, "used_minutes": 5, "remaining_minutes": 15}

    rig.progress.set(cid, **week_of_progress(cid))
    progress = g.get(f"/api/children/{cid}/progress?lang=en").json()
    assert [w["word"] for w in progress["met"]] == ["brave", "calm"] and progress["mastered"] == ["brave"] and progress["lessons_completed"] == 2

    challenge = g.post(f"/api/children/{cid}/deletion").json()["deletion"]["challenge"]
    assert g.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "bori"}).json() == {
        "deletion": {"state": "requested", "purge_within_days": 7}}
    assert rig.world.gate(cid).consent is Consent.DELETED  # the gate is closed at once
    assert g.post(f"/api/children/{cid}/lesson").json()["detail"] == "consent_needed"
    assert g.get(f"/api/children/{cid}").json()["profile"] is None

    relay.pump()  # `family.deletion` reaches the purge
    job = rig.world.purge_job(cid)
    assert job is not None and job.due_at - job.requested_at == PURGE_WITHIN and job.completed_at is None
    assert rig.world.purge.run().completed == (cid,)
    assert [t.purged for t in targets] == [[cid], [cid]]  # every context's manifest ran
    assert g.get("/api/me").json()["child_ids"] == [] and g.get("/api/children").json() == {"children": []}
    gone = g.get(f"/api/children/{cid}")
    assert gone.status_code == 404 and gone.json() == {"error": "not_found"}  # once purged, a child is an unknown child
    assert rig.world.gate(cid).consent is Consent.DELETED  # and the id is never reused: the gate keeps its tombstone


def test_a_lesson_that_runs_when_consent_is_withdrawn_is_closed_when_the_outbox_delivers_the_change(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=1)
    cid = g.child_ids[0]
    relay = relay_of(rig)
    rig.granted(g, cid)
    relay.pump()
    g.post(f"/api/children/{cid}/lesson")
    assert g.delete(f"/api/children/{cid}/consent").json()["consent"]["status"] == "revoked"
    assert g.get(f"/api/children/{cid}").json()["lesson"] == {"running": True}  # until the outbox delivers
    relay.pump()
    assert rig.tutoring.closed == [(cid, "lesson-1", "ConsentRevoked")]
    assert g.get(f"/api/children/{cid}").json()["lesson"] == {"running": False}
    assert g.post(f"/api/children/{cid}/lesson").json() == {"error": "lesson_not_started", "detail": "consent_needed"}
    assert g.post(f"/api/children/{cid}/consent", json=consent_body(g, cid)).status_code == 201  # and it can be given again
    assert g.post(f"/api/children/{cid}/lesson").status_code == 200


def test_a_lesson_that_runs_when_deletion_is_confirmed_is_ended_and_not_charged_to_a_deleted_child(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=1)
    cid = g.child_ids[0]
    relay = relay_of(rig)
    rig.granted(g, cid)
    g.post(f"/api/children/{cid}/lesson")
    challenge = g.post(f"/api/children/{cid}/deletion").json()["deletion"]["challenge"]
    assert g.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "kid0"}).status_code == 200
    relay.pump()
    assert rig.tutoring.closed == [(cid, "lesson-1", "ConsentRevoked")] and rig.world.gate(cid).lease is None


def test_a_notice_that_waits_keeps_the_next_lesson_until_the_guardian_acknowledges_it_by_the_screen(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=1)
    cid = g.child_ids[0]
    rig.granted(g, cid)
    g.post(f"/api/children/{cid}/lesson")
    rig.world.command(cid, SetSafetyBlock("event-1"))  # the unsafe-response co-transaction of `001`
    g.delete(f"/api/children/{cid}/lesson")
    assert g.post(f"/api/children/{cid}/lesson").json() == {"error": "lesson_not_started", "detail": "safety_notice_pending"}
    assert g.get(f"/api/children/{cid}").json()["safety"] == {"pending": ["event-1"]}
    assert g.post(f"/api/children/{cid}/safety/acknowledgement", json={"cause": "event-1"}).json() == {"safety": {"pending_count": 0}}
    assert g.post(f"/api/children/{cid}/lesson").status_code == 200


def test_a_disclosure_that_changed_is_asked_for_again_through_the_screen(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=1)
    cid = g.child_ids[0]
    rig.granted(g, cid)
    rig.world.registry.register(RegistryRow(SPEECH_MOVED, frozenset({"core"})))
    rig.world.registry.retire(SPEECH.hash)
    assert g.get(f"/api/children/{cid}").json()["consent"]["reconsent_needed"] is True
    assert g.put(f"/api/children/{cid}/consent", json=consent_body(g, cid)).status_code == 200
    assert g.get(f"/api/children/{cid}").json()["consent"]["reconsent_needed"] is False
    assert rig.world.gate(cid).disclosure == {SPEECH_MOVED.hash, CLAUDE.hash}  # the moved entry is accepted, with the one that did not change


# --- the gate under two devices ---------------------------------------------------------------------------------------------------------------


def test_two_devices_that_start_a_lesson_at_the_same_moment_get_one_lesson_between_them(rig: PortalRig) -> None:
    first = rig.guardian("alpha", children=1)
    second = Guardian(rig.app, "alpha", first.scope).sign_in()  # the same guardian on another device
    cid = first.child_ids[0]
    rig.granted(first, cid)
    barrier = threading.Barrier(2)
    answers: list[int] = []

    def start(device: Guardian) -> None:
        barrier.wait()
        answers.append(device.post(f"/api/children/{cid}/lesson").status_code)

    threads = [threading.Thread(target=start, args=(device,)) for device in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers) == [200, 409] and len(rig.tutoring.started) == 1
    assert rig.world.gate(cid).lease is not None


def test_a_revocation_and_a_start_that_race_leave_a_gate_that_agrees_with_what_the_guardian_was_told(rig: PortalRig) -> None:
    first = rig.guardian("alpha", children=1)
    second = Guardian(rig.app, "alpha", first.scope).sign_in()
    cid = first.child_ids[0]
    rig.granted(first, cid)
    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def start() -> None:
        barrier.wait()
        results["start"] = first.post(f"/api/children/{cid}/lesson").status_code

    def revoke() -> None:
        barrier.wait()
        results["revoke"] = second.delete(f"/api/children/{cid}/consent").status_code

    threads = [threading.Thread(target=start), threading.Thread(target=revoke)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    gate = rig.world.gate(cid)
    assert results["revoke"] == 200 and gate.consent is Consent.REVOKED
    assert results["start"] in (200, 409)
    assert (gate.lease is not None) == (results["start"] == 200)  # a lesson that was started holds the lease until the relay ends it
    relay_of(rig).pump()
    assert rig.world.gate(cid).lease is None  # and the revocation closes it: no lesson outlives the guardian's word


# --- one household from another, by every route --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), sorted(CHILD_ROUTES))
def test_a_guardian_of_another_household_reaches_nothing_by_any_route_on_either_storage(make_world, method: str, template: str) -> None:
    two = two_households(make_rig(make_world()))
    body = CHILD_ROUTES[(method, template)](two)
    before, opened = snapshot(two), identities_so_far(two)
    for target in (*two.b_children, "child-nobody-has"):
        answer = call(two.a, method, template, target, body)
        assert (answer.status_code, answer.json()) == (404, {"error": "not_found"})
    used = scopes_opened(two, opened)
    assert snapshot(two) == before
    assert_only_household_a_was_touched(two, used)


def test_each_household_sees_its_own_children_and_their_state_and_no_other_on_either_storage(make_world) -> None:
    two = two_households(make_rig(make_world()))
    listed_by_a = two.a.get("/api/children").json()["children"]
    listed_by_b = two.b.get("/api/children").json()["children"]
    assert [c["child_id"] for c in listed_by_a] == two.a_children and [c["child_id"] for c in listed_by_b] == two.b_children
    assert {c["profile"]["nickname"] for c in listed_by_b} == {"Qxb-one", "Qxb-two"} and "Qxb" not in two.a.get("/api/children").text
    first, second = two.b_children
    assert two.b.get(f"/api/children/{first}").json()["consent"]["status"] == "granted"
    assert two.b.get(f"/api/children/{first}").json()["lesson"] == {"running": True}
    assert two.b.get(f"/api/children/{second}").json()["safety"] == {"pending": ["event-b"]}
    assert all(c["consent"]["status"] == "none" and c["lesson"] == {"running": False} for c in listed_by_a)


# --- the real database ------------------------------------------------------------------------------------------------------------------------------


def test_the_portal_on_postgres_runs_as_the_applications_role_in_a_scope_and_the_login_is_no_superuser(make_world) -> None:
    world: World = make_world()
    if not hasattr(world.db, "run"):
        pytest.skip("the in-memory reference has no role and no row-level security: the PostgreSQL variant is the evidence")
    rig = make_rig(world)
    g = rig.guardian("alpha", children=1)
    cid = g.child_ids[0]
    with world.db.begin() as tx:  # the application's role and no scope: no child's row is visible
        assert tx.fetchval("SELECT current_user") == "socratic_ai_tutor_app"
        assert tx.fetchval("SELECT count(*) FROM family.child_gate") == 0
        assert tx.fetchval("SELECT count(*) FROM family.children") == 0
    with world.db.begin() as tx:
        login = tx.fetchval("SELECT session_user")
        flags = tx.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = $1", login)
        assert flags is not None and not flags["rolsuper"] and not flags["rolbypassrls"]
    assert g.get(f"/api/children/{cid}").status_code == 200  # and the portal works under exactly that
