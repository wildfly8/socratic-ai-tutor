"""The portal over the real family services, on the in-memory reference and on a real PostgreSQL 16 through a login that is no superuser
(FAM-D18: every transaction runs as the application's role in a learner's or a guardian's scope, under forced row-level security): the
flows that an account holder drives from a screen (a guardian of a minor, or an adult for themselves: sign-up, consent, limit, notice,
stop, report, deletion), a minor's own read-only screen, and the isolation of one account from another by every route.

A lesson is started by the learner from the talk screen and never by the portal (FAM-D38): here the scripted tutoring service starts
one as `001` would, asking the real gate, and the portal only reads it and, for a minor's guardian, stops it. Synthetic guardians,
adults and learners only (specs/004-family FAM-D19 to FAM-D26, FAM-D35, FAM-D38)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date

import pytest

from socratic_ai_tutor.family.application.purge import PURGE_WITHIN
from socratic_ai_tutor.family.application.revocation import OutboxRelay, RevocationHandler
from socratic_ai_tutor.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, GateRefusal, RegistryRow
from socratic_ai_tutor.family.domain.band import PartyKind
from socratic_ai_tutor.family.domain.learner_gate import Consent, SetSafetyBlock
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.fixtures.family.world import SHOWN, SPEECH, SPEECH_MOVED, RecordingTarget, World
from tests.unit.family.portal_support import (
    ORIGIN,
    SKIP_IN_MUTATION_RUNS,
    Browser,
    Guardian,
    Learner,
    PortalRig,
    consent_body,
    make_rig,
    population,
    week_of_progress,
)
from tests.unit.family.test_portal_isolation import (
    LEARNER_ROUTES,
    SELF_ROUTES,
    assert_only_household_a_was_touched,
    assert_only_the_learner_was_touched,
    at,
    call,
    identities_so_far,
    scopes_opened,
    snapshot,
)

pytestmark = SKIP_IN_MUTATION_RUNS

HOUSEHOLD = {"age_band": "minor", "jurisdiction": "US", "time_zone": "America/Los_Angeles", "nickname": "Bori", "channel": "sms",
             "guardian_contact": "bori-parent@synthetic.example"}
ADULT = {"age_band": "adult", "jurisdiction": "US", "time_zone": "America/Los_Angeles", "nickname": "Quill", "channel": "email",
         "contact": "quill@synthetic.example"}
DAY = date(2027, 1, 17)  # 00:00 UTC on the 18th is 16:00 on the 17th in Los Angeles


def relay_of(rig: PortalRig) -> OutboxRelay:
    """The outbox relay of the platform, as it would deliver the family's messages: a revocation or a deletion ends the lesson that is
    running (through `001`'s closer, which here is the portal's scripted tutoring) and a deletion schedules its purge."""
    world = rig.world
    ender = RevocationHandler(world.db, world.gate_rows, rig.tutoring)
    return OutboxRelay(world.outbox, {TOPIC_CONSENT: [ender.handle], TOPIC_DELETION: [ender.handle, world.purge.schedule]})


@pytest.fixture()
def rig(make_world) -> PortalRig:
    return make_rig(make_world())


@dataclass
class Holder:
    """An account holder as a screen sees one: a guardian of a minor or an adult for themselves. `prefix` is where their routes are."""

    rig: PortalRig
    browser: Browser
    prefix: str
    learner_id: str
    nickname: str
    is_adult: bool

    def consent(self, scopes: frozenset[str] = frozenset({"core"})) -> None:
        if self.is_adult:
            assert isinstance(self.browser, Learner)
            self.rig.granted_by(self.browser, scopes)
        else:
            assert isinstance(self.browser, Guardian)
            self.rig.granted(self.browser, self.learner_id, scopes)

    def state(self) -> dict:
        return self.browser.get(self.prefix if not self.is_adult else "/api/self").json()


@pytest.fixture(params=["guardian", "adult"])
def holder(request: pytest.FixtureRequest, rig: PortalRig) -> Holder:
    if request.param == "guardian":
        g = rig.guardian("alpha", learners=1)
        return Holder(rig, g, f"/api/learners/{g.learner_ids[0]}", g.learner_ids[0], "learner0", False)
    a = rig.adult("ada")
    return Holder(rig, a, "/api/self", a.learner_id, "adult0", True)


# --- the story of an account, from the sign-up to the deletion ------------------------------------------------------------------------------


def test_a_guardian_signs_up_adds_a_minor_consents_sets_a_limit_stops_a_lesson_reads_the_progress_and_deletes(make_world) -> None:
    targets = (RecordingTarget("tutoring"), RecordingTarget("progress"))
    rig = make_rig(make_world(targets=targets))
    relay = relay_of(rig)
    g = Browser(rig.app)

    signed_up = g.start("/api/enrol/household", HOUSEHOLD)
    (cid,) = signed_up["learner_ids"]
    prefix = f"/api/learners/{cid}"
    assert signed_up["role"] == "guardian" and g.get("/api/me").json()["learner_ids"] == [cid]
    assert g.get(prefix).json()["profile"] == {"nickname": "Bori", "band": "minor", "jurisdiction": "US", "time_zone": "America/Los_Angeles"}
    second = g.post("/api/learners", json={"nickname": "Pip", "age_band": "minor", "jurisdiction": "US", "time_zone": "UTC"}).json()["learner_id"]
    assert g.get("/api/me").json()["learner_ids"] == sorted([cid, second])

    assert rig.tutoring.start(cid) == GateRefusal("consent-not-granted")  # nothing before consent
    assert g.post(f"{prefix}/consent", json=consent_body(g, prefix, ("core", "audio"))).status_code == 201
    assert g.put(f"{prefix}/limit", json={"minutes": 30}).json()["limit"] == {"minutes": 30, "applies_from": "2027-01-18"}  # the 17th is today there
    assert g.post(f"{prefix}/lesson").status_code in (404, 405)  # the portal starts nothing (FAM-D38)
    assert isinstance(rig.tutoring.start(cid), str)  # the learner starts a lesson from their own screen
    assert g.get(prefix).json()["lesson"] == {"running": True}
    assert g.delete(f"{prefix}/lesson").json() == {"lesson": {"running": False}}  # the guardian's stop stays
    assert g.get(prefix).json()["limit"] == {"minutes": 30, "today_minutes": 20, "used_minutes": 5, "remaining_minutes": 15}

    rig.progress.set(cid, **week_of_progress())
    progress = g.get(f"{prefix}/progress").json()
    assert [item["concept"] for item in progress["met"]] == ["bravery", "calm"] and progress["understood"] == ["bravery"]
    assert progress["sessions_completed"] == 2 and progress["complete"] is True and "Bori" in progress["text"]

    challenge = g.post(f"{prefix}/deletion").json()["deletion"]["challenge"]
    assert g.post(f"{prefix}/deletion/confirm", json={"challenge": challenge, "typed": "bori"}).json() == {
        "deletion": {"state": "requested", "purge_within_days": 7}}
    assert rig.world.gate(cid).consent is Consent.DELETED  # the gate is closed at once
    assert rig.tutoring.start(cid) == GateRefusal("consent-not-granted")
    assert g.get(prefix).json()["profile"] is None

    relay.pump()  # `family.deletion` reaches the purge
    job = rig.world.purge_job(cid)
    assert job is not None and job.due_at - job.requested_at == PURGE_WITHIN and job.completed_at is None
    assert rig.world.purge.run().completed == (cid,)
    assert [t.purged for t in targets] == [[cid], [cid]]  # every context's manifest ran
    assert g.get("/api/me").json()["learner_ids"] == [second] and [c["learner_id"] for c in g.get("/api/learners").json()["learners"]] == [second]
    gone = g.get(prefix)
    assert gone.status_code == 404 and gone.json() == {"error": "not_found"}  # once purged, a learner is an unknown learner
    assert rig.world.gate(cid).consent is Consent.DELETED  # and the id is never reused: the gate keeps its tombstone


def test_an_adult_signs_up_consents_sets_a_limit_has_a_lesson_reads_their_progress_and_deletes_their_account(make_world) -> None:
    targets = (RecordingTarget("tutoring"), RecordingTarget("progress"))
    rig = make_rig(make_world(targets=targets))
    relay = relay_of(rig)
    a = Browser(rig.app)

    signed_up = a.start("/api/enrol/adult", ADULT)
    cid = signed_up["learner"]["learner_id"]
    me = a.get("/api/me").json()
    assert signed_up["role"] == "adult" and me["role"] == "adult" and me["learner_id"] == cid
    assert me["options"]["limit_minutes"] == {"min": 10, "max": 240, "default": 60, "step": 5}
    assert a.get("/api/self").json()["profile"]["contact"] == {"channel": "email", "address": "quill@synthetic.example"}  # their own, to them
    assert a.get("/api/learners").status_code == 401  # an adult has no household

    assert rig.tutoring.start(cid) == GateRefusal("consent-not-granted")
    assert a.post("/api/self/consent", json=consent_body(a, "/api/self", ("core", "audio"))).status_code == 201
    assert rig.world.gate(cid).basis is PartyKind.SELF  # an adult's consent is their own: the gate records whose it is
    assert a.put("/api/self/limit", json={"minutes": 90}).json()["limit"] == {"minutes": 90, "applies_from": "2027-01-18"}
    assert a.put("/api/self/limit", json={"minutes": 241}).status_code == 422  # an adult's bound is an adult's
    lesson = rig.tutoring.start(cid)
    assert isinstance(lesson, str)
    assert a.get("/api/self").json()["lesson"] == {"running": True}
    assert rig.world.gate(cid).lease is not None

    rig.progress.set(cid, **week_of_progress())
    progress = a.get("/api/self/progress").json()
    assert progress["sessions_completed"] == 2 and "Quill" not in progress["text"]  # the learner's own report is not titled with a name

    challenge = a.post("/api/self/deletion").json()["deletion"]["challenge"]
    assert a.post("/api/self/deletion/confirm", json={"challenge": challenge, "typed": "QUILL"}).status_code == 200
    assert rig.world.gate(cid).consent is Consent.DELETED and a.get("/api/self").json()["profile"] is None
    relay.pump()
    assert rig.tutoring.closed == [(cid, lesson, "ConsentRevoked")] and rig.world.gate(cid).lease is None  # not charged to a deleted account
    assert rig.world.purge.run().completed == (cid,) and [t.purged for t in targets] == [[cid], [cid]]
    assert a.get("/api/self").status_code == 401  # the account is gone: so is the session


def test_a_minor_signs_in_with_the_guardians_invitation_and_reads_only_their_own_screen(rig: PortalRig) -> None:
    g = rig.guardian("alpha", learners=2)
    first, second = g.learner_ids
    rig.granted(g, first)
    rig.progress.set(first, **week_of_progress())
    code = g.post(f"/api/learners/{first}/invitation").json()["invitation"]["code"]

    minor = Learner(rig.app, "", LearnerScope(first))  # type: ignore[arg-type]
    minor.redeem(code)
    assert minor.get("/api/self").json() == {"learner_id": first, "role": "minor", "profile": {"nickname": "learner0", "band": "minor"}}
    assert minor.get("/api/self/progress").json()["sessions_completed"] == 2
    reuse = Browser(rig.app).client.post("/api/self/session/invitation", json={"code": code}, headers={"Origin": ORIGIN})
    assert reuse.status_code == 401  # a code works once

    assert minor.put("/api/self/limit", json={"minutes": 30}).status_code == 403  # FAM-D38: the guardian decides, the minor reads
    assert minor.post("/api/self/consent", json=consent_body(g, f"/api/learners/{second}")).status_code == 403  # a body that is valid for the guardian
    assert minor.delete("/api/self/consent").status_code == 403
    assert rig.world.gate(first).consent is Consent.GRANTED and rig.world.gate(first).limit_setting_s == 1200
    assert minor.get(f"/api/learners/{second}").status_code == 401  # their cookie is no guardian's

    assert isinstance(rig.tutoring.start(first), str)
    assert g.delete(f"/api/learners/{first}/lesson").json() == {"lesson": {"running": False}}  # the guardian's stop stays


# --- what each kind of account holder does, from the same screens ---------------------------------------------------------------------------


def test_a_lesson_that_runs_when_consent_is_withdrawn_is_closed_when_the_outbox_delivers_the_change(rig: PortalRig, holder: Holder) -> None:
    relay = relay_of(rig)
    holder.consent()
    relay.pump()
    assert isinstance(rig.tutoring.start(holder.learner_id), str)
    assert holder.browser.delete(f"{holder.prefix}/consent").json()["consent"]["status"] == "revoked"
    assert holder.state()["lesson"] == {"running": True}  # until the outbox delivers
    relay.pump()
    assert rig.tutoring.closed == [(holder.learner_id, "lesson-1", "ConsentRevoked")]
    assert holder.state()["lesson"] == {"running": False}
    assert rig.tutoring.start(holder.learner_id) == GateRefusal("consent-not-granted")
    assert holder.browser.post(f"{holder.prefix}/consent", json=consent_body(holder.browser, holder.prefix)).status_code == 201  # given again
    assert isinstance(rig.tutoring.start(holder.learner_id), str)


def test_a_lesson_that_runs_when_deletion_is_confirmed_is_ended_and_not_charged_to_a_deleted_account(rig: PortalRig, holder: Holder) -> None:
    relay = relay_of(rig)
    holder.consent()
    assert isinstance(rig.tutoring.start(holder.learner_id), str)
    challenge = holder.browser.post(f"{holder.prefix}/deletion").json()["deletion"]["challenge"]
    typed = holder.browser.post(f"{holder.prefix}/deletion/confirm", json={"challenge": challenge, "typed": holder.nickname})
    assert typed.status_code == 200
    relay.pump()
    assert rig.tutoring.closed == [(holder.learner_id, "lesson-1", "ConsentRevoked")] and rig.world.gate(holder.learner_id).lease is None


def test_a_notice_that_waits_keeps_the_next_lesson_until_the_account_holder_acknowledges_it_by_the_screen(rig: PortalRig, holder: Holder) -> None:
    holder.consent()
    assert isinstance(rig.tutoring.start(holder.learner_id), str)
    rig.world.command(holder.learner_id, SetSafetyBlock("event-1"))  # the unsafe-response co-transaction of `001`
    rig.tutoring.end_session(holder.learner_id, "lesson-1", "UnsafeResponse")
    assert rig.tutoring.start(holder.learner_id) == GateRefusal("safety-block")
    assert holder.state()["safety"] == {"pending": ["event-1"]}
    assert holder.browser.post(f"{holder.prefix}/safety/acknowledgement", json={"cause": "event-1"}).json() == {"safety": {"pending_count": 0}}
    assert isinstance(rig.tutoring.start(holder.learner_id), str)


def test_a_disclosure_that_changed_is_asked_for_again_through_the_screen(rig: PortalRig, holder: Holder) -> None:
    holder.consent()
    rig.world.registry.register(RegistryRow(SPEECH_MOVED, frozenset({"core"})))
    rig.world.registry.retire(SPEECH.hash)
    assert holder.state()["consent"]["reconsent_needed"] is True
    assert holder.browser.put(f"{holder.prefix}/consent", json=consent_body(holder.browser, holder.prefix)).status_code == 200
    assert holder.state()["consent"]["reconsent_needed"] is False
    assert rig.world.gate(holder.learner_id).disclosure == (SHOWN - {SPEECH.hash}) | {SPEECH_MOVED.hash}  # the moved entry is accepted, with those that did not change


def test_the_limit_is_set_within_the_bounds_of_the_band_and_applies_from_the_next_local_day(rig: PortalRig, holder: Holder) -> None:
    bounds = (10, 60) if not holder.is_adult else (10, 240)
    for minutes, status in ((bounds[0] - 5, 422), (bounds[0], 200), (bounds[1], 200), (bounds[1] + 5, 422)):
        answer = holder.browser.put(f"{holder.prefix}/limit", json={"minutes": minutes})
        assert answer.status_code == status, (minutes, answer.text)
    assert holder.state()["limit"]["minutes"] == bounds[1]


# --- the gate under two devices ---------------------------------------------------------------------------------------------------------------


def test_two_devices_that_stop_the_same_lesson_at_the_same_moment_stop_it_once_and_charge_it_once(rig: PortalRig) -> None:
    first = rig.guardian("alpha", learners=1)
    second = Guardian(rig.app, "alpha", first.scope).sign_in()  # the same guardian on another device
    cid = first.learner_ids[0]
    rig.granted(first, cid)
    assert isinstance(rig.tutoring.start(cid), str)
    barrier = threading.Barrier(2)
    answers: list[int] = []

    def stop(device: Guardian) -> None:
        barrier.wait()
        answers.append(device.delete(f"/api/learners/{cid}/lesson").status_code)

    threads = [threading.Thread(target=stop, args=(device,)) for device in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers) in ([200, 200], [200, 409])  # the second sees no lesson, or races the first to the same release
    gate = rig.world.gate(cid)
    assert gate.lease is None and gate.used_s(DAY) + gate.used_s(date(2027, 1, 18)) == 300  # one lesson, charged once


def test_a_revocation_and_a_start_that_race_leave_a_gate_that_agrees_with_what_the_learner_was_told(rig: PortalRig) -> None:
    g = rig.guardian("alpha", learners=1)
    cid = g.learner_ids[0]
    rig.granted(g, cid)
    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def start() -> None:
        barrier.wait()
        results["start"] = rig.tutoring.start(cid)

    def revoke() -> None:
        barrier.wait()
        results["revoke"] = g.delete(f"/api/learners/{cid}/consent").status_code

    threads = [threading.Thread(target=start), threading.Thread(target=revoke)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    gate = rig.world.gate(cid)
    started = isinstance(results["start"], str)
    assert results["revoke"] == 200 and gate.consent is Consent.REVOKED
    assert started or results["start"] == GateRefusal("consent-not-granted")
    assert (gate.lease is not None) == started  # a lesson that was started holds the lease until the relay ends it
    relay_of(rig).pump()
    assert rig.world.gate(cid).lease is None  # and the revocation closes it: no lesson outlives the account holder's word


# --- one account from another, by every route --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), sorted(LEARNER_ROUTES))
def test_a_guardian_reaches_nothing_of_another_household_or_of_an_adult_by_any_route_on_either_storage(make_world, method: str, template: str) -> None:
    pop = population(make_rig(make_world()))
    body = LEARNER_ROUTES[(method, template)](pop)
    before, opened = snapshot(pop, "a"), identities_so_far(pop)
    for target in (*pop.b_learners, pop.d.learner_id, "learner-nobody-has"):
        answer = call(pop.a, method, at(template, target), body)
        assert (answer.status_code, answer.json()) == (404, {"error": "not_found"})
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "a") == before
    assert_only_household_a_was_touched(pop, used)


@pytest.mark.parametrize(("method", "template"), sorted(SELF_ROUTES))
def test_an_adults_own_routes_touch_nothing_of_another_account_on_either_storage(make_world, method: str, template: str) -> None:
    pop = population(make_rig(make_world()))
    body = SELF_ROUTES[(method, template)](pop)
    before, opened = snapshot(pop, "c", reads=False), identities_so_far(pop)
    answer = call(pop.c, method, template, body)
    assert answer.status_code not in (401, 403, 404) and answer.status_code < 500, (method, template, answer.text)
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "c", reads=False) == before
    assert_only_the_learner_was_touched(used, pop.c.learner_id)


def test_each_account_sees_its_own_learners_and_their_state_and_no_other_on_either_storage(make_world) -> None:
    pop = population(make_rig(make_world()))
    listed_by_a = pop.a.get("/api/learners").json()["learners"]
    listed_by_b = pop.b.get("/api/learners").json()["learners"]
    assert [c["learner_id"] for c in listed_by_a] == pop.a_learners and [c["learner_id"] for c in listed_by_b] == pop.b_learners
    assert {c["profile"]["nickname"] for c in listed_by_b} == {"Qxb-one", "Qxb-two"} and "Qxb" not in pop.a.get("/api/learners").text
    first, second = pop.b_learners
    assert pop.b.get(f"/api/learners/{first}").json()["consent"]["status"] == "granted"
    assert pop.b.get(f"/api/learners/{first}").json()["lesson"] == {"running": True}
    assert pop.b.get(f"/api/learners/{second}").json()["safety"] == {"pending": ["event-b"]}
    assert all(c["consent"]["status"] == "none" and c["lesson"] == {"running": False} for c in listed_by_a)
    assert pop.d.get("/api/self").json()["consent"]["status"] == "granted" and pop.c.get("/api/self").json()["consent"]["status"] == "none"
    assert "Qxd" not in pop.c.get("/api/self").text and "Qxc" not in pop.d.get("/api/self").text


# --- the real database ------------------------------------------------------------------------------------------------------------------------------


def test_the_portal_on_postgres_runs_as_the_applications_role_in_a_scope_and_the_login_is_no_superuser(make_world) -> None:
    world: World = make_world()
    if not hasattr(world.db, "run"):
        pytest.skip("the in-memory reference has no role and no row-level security: the PostgreSQL variant is the evidence")
    rig = make_rig(world)
    g = rig.guardian("alpha", learners=1)
    a = rig.adult("ada")
    cid = g.learner_ids[0]
    with world.db.begin() as tx:  # the application's role and no scope: no learner's row is visible
        assert tx.fetchval("SELECT current_user") == "socratic_ai_tutor_app"
        assert tx.fetchval("SELECT count(*) FROM family.learner_gate") == 0
        assert tx.fetchval("SELECT count(*) FROM family.learners") == 0
    with world.db.begin() as tx:
        login = tx.fetchval("SELECT session_user")
        flags = tx.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = $1", login)
        assert flags is not None and not flags["rolsuper"] and not flags["rolbypassrls"]
    assert g.get(f"/api/learners/{cid}").status_code == 200  # and the portal works under exactly that
    assert a.get("/api/self").status_code == 200
