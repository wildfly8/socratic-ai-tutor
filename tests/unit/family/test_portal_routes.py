"""The portal's routes: sessions, enrolment, a guardian's minors, a learner's own screen, and what the account holder does (specs/004-family
FR-FAM-13, FAM-D19, FAM-D34, FAM-D35, FAM-D38). Synthetic people only; the isolation between people is in `test_portal_isolation.py`."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from socratic_ai_tutor.family.adapters.http_portal import PortalConfig
from socratic_ai_tutor.family.application.enrolment import CLOSED
from socratic_ai_tutor.family.domain.learner_gate import SetSafetyBlock
from tests.fixtures.family.world import SHOWN
from tests.unit.family.portal_support import (
    ORIGIN,
    SKIP_IN_MUTATION_RUNS,
    Browser,
    PortalRig,
    consent_body,
    make_rig,
    week_of_progress,
)

pytestmark = SKIP_IN_MUTATION_RUNS

SESSION_COOKIE, CSRF_COOKIE = "__Host-ark_portal_session", "__Host-ark_portal_csrf"
ADULT_BODY = {"age_band": "adult", "jurisdiction": "US", "time_zone": "America/Los_Angeles", "nickname": "Quill", "channel": "email",
              "contact": "quill@synthetic.example"}
HOUSEHOLD_BODY = {"age_band": "minor", "jurisdiction": "GB", "time_zone": "Europe/London", "nickname": "Wren", "channel": "sms",
                  "guardian_contact": "wren-parent@synthetic.example"}


def anonymous(rig: PortalRig) -> Browser:
    return Browser(rig.app)


def nothing_stored(rig: PortalRig) -> bool:
    """No gate, no household and no id was ever drawn: a refusal left no trace."""
    with rig.world.db.begin(0) as tx:
        no_gate = rig.world.gate_rows.learner_ids(tx) == ()
    return no_gate and rig.world.ids.new() == "id-1"


def has_a_session(browser: Browser) -> bool:
    return SESSION_COOKIE in browser.client.cookies and CSRF_COOKIE in browser.client.cookies


# --- sessions ----------------------------------------------------------------------------------------------------------------------


def test_the_sign_in_screen_is_told_what_kind_of_sign_in_this_is_and_what_enrolment_admits() -> None:
    rig = make_rig()
    rig.guardian("alpha", sign_in=False)
    rig.adult("ada", sign_in=False)
    body = anonymous(rig).get("/api/session/options").json()
    assert body["guardian"] == {"kind": "development", "choices": ["alpha"]} and body["learner"] == {"kind": "development", "choices": ["ada"]}
    assert body["enrolment"] == {"open": True, "bands": ["adult", "minor"], "jurisdictions": ["GB", "US"]}
    closed = make_rig(config=PortalConfig(profile="test", allowed_origins=frozenset({ORIGIN}), enrolment=CLOSED))
    assert anonymous(closed).get("/api/session/options").json()["enrolment"] == {"open": False, "bands": [], "jurisdictions": []}


def test_a_persona_signs_in_and_the_cookies_are_host_prefixed_secure_http_only_and_strict() -> None:
    rig = make_rig()
    guardian = rig.guardian("alpha", sign_in=False)
    response = guardian.client.post("/api/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN})
    assert response.status_code == 200 and set(response.json()) == {"csrf_token"}
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    for cookie in cookies:
        assert cookie.startswith("__Host-") and "Secure" in cookie and "Path=/" in cookie and "SameSite=strict" in cookie
    assert any("HttpOnly" in cookie for cookie in cookies if cookie.startswith(SESSION_COOKIE))


@pytest.mark.parametrize("path", ["/api/session", "/api/self/session"])
def test_a_proof_that_is_not_recognised_is_refused_and_does_not_say_why(path: str) -> None:
    rig = make_rig()
    rig.guardian("alpha", sign_in=False)
    rig.adult("ada", sign_in=False)
    browser = anonymous(rig)
    for proof in ("nobody", "ALPHA", "ada "):
        response = browser.client.post(path, json={"proof": proof}, headers={"Origin": ORIGIN})
        assert response.status_code == 401 and response.json() == {"error": "sign_in_failed"} and not has_a_session(browser)


def test_a_guardians_persona_does_not_sign_a_learner_in_and_the_other_way_round() -> None:
    rig = make_rig()
    rig.guardian("alpha", sign_in=False)
    rig.adult("ada", sign_in=False)
    browser = anonymous(rig)
    assert browser.client.post("/api/self/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN}).status_code == 401
    assert browser.client.post("/api/session", json={"proof": "ada"}, headers={"Origin": ORIGIN}).status_code == 401


def test_a_minor_signs_in_with_the_invitation_of_their_guardian_once() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    learner = guardian.learner_ids[0]
    code = guardian.post(f"/api/learners/{learner}/invitation").json()["invitation"]
    assert code["expires_in_s"] == 15 * 60 and len(code["code"]) == 8
    other = anonymous(rig)
    assert other.client.post("/api/self/session/invitation", json={"code": "WRONGCOD"}, headers={"Origin": ORIGIN}).status_code == 401
    minor = rig.minor(guardian, learner)
    assert minor.get("/api/me").json()["role"] == "minor"
    again = anonymous(rig).client.post("/api/self/session/invitation", json={"code": code["code"]}, headers={"Origin": ORIGIN})
    assert again.status_code == 401  # a code works once


def test_signing_out_ends_the_session_of_either_kind() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian("alpha"), rig.adult("ada")
    for who in (guardian, adult):
        assert who.get("/api/me").status_code == 200
        assert who.delete("/api/session").json() == {"signed_out": True}
        assert who.get("/api/me").status_code == 401


def test_who_am_i_says_the_role_and_the_options_of_that_role() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=2), rig.adult()
    mine = guardian.get("/api/me").json()
    assert mine["role"] == "guardian" and mine["learner_ids"] == guardian.learner_ids and mine["csrf_token"] == guardian.csrf
    assert mine["options"]["limit_minutes"] == {"min": 10, "max": 60, "default": 20, "step": 5}
    assert mine["options"]["scopes"] == ["audio", "core", "research"] and mine["options"]["purge_days"] == 7
    assert mine["options"]["ai_notice_version"] == rig.texts.current_version()
    theirs = adult.get("/api/me").json()
    assert theirs["role"] == "adult" and theirs["learner_id"] == adult.learner_id
    assert theirs["options"]["limit_minutes"] == {"min": 10, "max": 240, "default": 60, "step": 5}
    minor = rig.minor(guardian)
    assert minor.get("/api/me").json()["role"] == "minor" and "limit_minutes" not in minor.get("/api/me").json()["options"]


def test_no_session_is_no_answer_for_every_route_that_needs_one() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    learner = guardian.learner_ids[0]
    nobody = anonymous(rig)
    for path in ("/api/me", "/api/learners", f"/api/learners/{learner}", f"/api/learners/{learner}/consent", f"/api/learners/{learner}/progress",
                 "/api/self", "/api/self/consent", "/api/self/progress"):
        response = nobody.get(path)
        assert response.status_code == 401 and response.json() == {"error": "unauthenticated"}, path


def test_the_texts_are_public_drafts_because_the_declarations_are_read_before_there_is_a_session() -> None:
    body = anonymous(make_rig()).get("/api/texts").json()
    assert body["draft"] is True and "under_13_refusal" in body["texts"] and body["texts"]["ai_notice"]["draft"] is True


# --- enrolment -----------------------------------------------------------------------------------------------------------------


def test_an_adult_enrols_and_is_signed_in_to_the_account_that_is_theirs(caplog: pytest.LogCaptureFixture) -> None:
    rig = make_rig()
    browser = anonymous(rig)
    with caplog.at_level(logging.DEBUG):
        response = browser.client.post("/api/enrol/adult", json=ADULT_BODY, headers={"Origin": ORIGIN})
    assert response.status_code == 201 and has_a_session(browser)
    body = response.json()
    assert body["role"] == "adult" and body["csrf_token"] and body["learner"]["profile"] == {
        "nickname": "Quill", "band": "adult", "jurisdiction": "US", "time_zone": "America/Los_Angeles",
        "contact": {"channel": "email", "address": "quill@synthetic.example"}}
    browser.csrf = body["csrf_token"]
    assert browser.get("/api/self").json()["profile"]["nickname"] == "Quill"
    assert all("Quill" not in record.getMessage() and "synthetic.example" not in record.getMessage() for record in rig.records)


def test_a_guardian_enrols_with_the_first_minor_and_is_signed_in() -> None:
    rig = make_rig()
    browser = anonymous(rig)
    response = browser.client.post("/api/enrol/household", json=HOUSEHOLD_BODY, headers={"Origin": ORIGIN})
    assert response.status_code == 201 and has_a_session(browser) and response.json()["role"] == "guardian"
    browser.csrf = response.json()["csrf_token"]
    (learner_id,) = response.json()["learner_ids"]
    learner = browser.get(f"/api/learners/{learner_id}").json()
    assert learner["profile"] == {"nickname": "Wren", "band": "minor", "jurisdiction": "GB", "time_zone": "Europe/London"}  # no contact


@pytest.mark.parametrize(("change", "status", "detail"), [
    ({"age_band": "under-13"}, 422, "age_under_13"),
    ({"age_band": "teen"}, 422, "age_band_not_supported"),
    ({"age_band": "minor"}, 422, "guardian_required"),
    ({"jurisdiction": "DE"}, 409, "not_open_yet"),
    ({"jurisdiction": "usa"}, 422, "jurisdiction_invalid"),
    ({"time_zone": "Mars/Olympus"}, 422, "time_zone_invalid"),
])
def test_a_declaration_that_is_refused_stores_nothing_and_logs_nothing(change: dict[str, Any], status: int, detail: str,
                                                                        caplog: pytest.LogCaptureFixture) -> None:
    rig = make_rig()
    browser = anonymous(rig)
    with caplog.at_level(logging.DEBUG):
        response = browser.client.post("/api/enrol/adult", json={**ADULT_BODY, **change}, headers={"Origin": ORIGIN})
    assert response.status_code == status and response.json() == {"error": "invalid_request" if status == 422 else "refused", "detail": detail}
    assert not has_a_session(browser) and nothing_stored(rig)
    assert all("Quill" not in record.getMessage() and "synthetic.example" not in record.getMessage() for record in rig.records + caplog.records)


def test_a_refused_household_enrolment_keeps_not_even_the_guardians_contact() -> None:
    rig = make_rig()
    for change in ({"age_band": "under-13"}, {"jurisdiction": "DE"}, {"age_band": "adult"}):
        response = anonymous(rig).client.post("/api/enrol/household", json={**HOUSEHOLD_BODY, **change}, headers={"Origin": ORIGIN})
        assert response.status_code in (409, 422), response.text
    assert nothing_stored(rig)


def test_a_deployment_whose_configuration_admits_nothing_enrols_nobody() -> None:
    rig = make_rig(config=PortalConfig(profile="test", allowed_origins=frozenset({ORIGIN}), enrolment=CLOSED))
    for path, body in (("/api/enrol/adult", ADULT_BODY), ("/api/enrol/household", HOUSEHOLD_BODY)):
        response = anonymous(rig).client.post(path, json=body, headers={"Origin": ORIGIN})
        assert response.status_code == 409 and response.json() == {"error": "refused", "detail": "not_open_yet"}
    assert nothing_stored(rig)


@pytest.mark.parametrize("extra", [{"birth_date": "2010-01-01"}, {"surname": "Synthetic"}, {"school": "Nowhere High"}, {"age": 17},
                                   {"interests": ["music"]}])
def test_a_body_with_a_field_that_the_specification_does_not_allow_is_refused_without_echo(extra: dict[str, Any]) -> None:
    rig = make_rig()
    response = anonymous(rig).client.post("/api/enrol/adult", json={**ADULT_BODY, **extra}, headers={"Origin": ORIGIN})
    assert response.status_code == 422 and response.json() == {"error": "invalid_request"}
    assert all(str(value) not in response.text for value in extra.values()) and nothing_stored(rig)


@pytest.mark.parametrize("change", [{"age_band": 18}, {"age_band": None}, {"nickname": "a@b.example"}, {"nickname": ""}, {"channel": ""},
                                    {"contact": "x"}, {"time_zone": ["UTC"]}])
def test_a_body_of_the_wrong_type_or_shape_is_refused_and_stores_nothing(change: dict[str, Any]) -> None:
    rig = make_rig()
    response = anonymous(rig).client.post("/api/enrol/adult", json={**ADULT_BODY, **change}, headers={"Origin": ORIGIN})
    assert response.status_code == 422 and response.json()["error"] == "invalid_request" and nothing_stored(rig)


def test_enrolment_asks_for_the_origin_but_not_for_a_csrf_token() -> None:
    rig = make_rig()
    assert anonymous(rig).client.post("/api/enrol/adult", json=ADULT_BODY).status_code == 403  # no origin
    assert anonymous(rig).client.post("/api/enrol/adult", json=ADULT_BODY, headers={"Origin": "https://evil.example.test"}).status_code == 403
    assert anonymous(rig).client.post("/api/enrol/adult", json=ADULT_BODY, headers={"Origin": ORIGIN}).status_code == 201


# --- a guardian's minors ---------------------------------------------------------------------------------------------------------


def test_a_guardian_lists_reads_adds_and_changes_their_minors() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    (first,) = guardian.learner_ids
    listed = guardian.get("/api/learners").json()["learners"]
    assert [item["learner_id"] for item in listed] == [first] and listed[0]["profile"]["band"] == "minor"
    added = guardian.post("/api/learners", {"age_band": "minor", "jurisdiction": "US", "time_zone": "Asia/Tokyo", "nickname": "Pip"})
    assert added.status_code == 201 and added.json()["profile"] == {"nickname": "Pip", "band": "minor", "jurisdiction": "US",
                                                                     "time_zone": "Asia/Tokyo"}
    second = added.json()["learner_id"]
    assert [item["learner_id"] for item in guardian.get("/api/learners").json()["learners"]] == sorted([first, second])
    changed = guardian.patch(f"/api/learners/{second}", {"nickname": "Pippin", "time_zone": "Europe/London"})
    assert changed.status_code == 200 and changed.json()["profile"]["nickname"] == "Pippin"
    assert guardian.get(f"/api/learners/{second}").json()["profile"]["time_zone"] == "Europe/London"
    assert guardian.get(f"/api/learners/{second}").json()["consent"] == {"status": "none", "scopes": [], "reconsent_needed": False}


@pytest.mark.parametrize(("body", "status", "detail"), [
    ({"age_band": "adult", "jurisdiction": "US", "nickname": "Pip"}, 422, "not_a_minor"),
    ({"age_band": "under-13", "jurisdiction": "US", "nickname": "Pip"}, 422, "age_under_13"),
    ({"age_band": "minor", "jurisdiction": "DE", "nickname": "Pip"}, 409, "not_open_yet"),
    ({"age_band": "minor", "jurisdiction": "US", "nickname": "Pip", "time_zone": "Mars/Olympus"}, 422, "time_zone_invalid"),
])
def test_a_guardian_cannot_add_what_enrolment_refuses(body: dict[str, Any], status: int, detail: str) -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=0)
    response = guardian.post("/api/learners", body)
    assert response.status_code == status and response.json()["detail"] == detail
    assert guardian.get("/api/learners").json() == {"learners": []}


def test_a_guardian_changes_nothing_that_is_fixed_and_nothing_at_all_is_not_a_change() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    (learner,) = guardian.learner_ids
    for body in ({"band": "adult"}, {"jurisdiction": "GB"}, {"interests": ["music"]}, {"channel": "sms", "contact": "x@y.example"}):
        assert guardian.patch(f"/api/learners/{learner}", body).status_code == 422  # the band and the jurisdiction are fixed (FAM-D36)
    assert guardian.patch(f"/api/learners/{learner}", {}).json() == {"error": "invalid_request", "detail": "nothing_to_change"}
    assert guardian.patch(f"/api/learners/{learner}", {"time_zone": "Mars/Olympus"}).json()["detail"] == "time_zone_invalid"
    assert guardian.patch(f"/api/learners/{learner}", {"nickname": "a@b.example"}).json()["detail"] == "nickname_invalid"
    assert guardian.get(f"/api/learners/{learner}").json()["profile"]["band"] == "minor"


# --- a learner's own screen --------------------------------------------------------------------------------------------------------


def test_an_adult_reads_and_changes_their_own_profile_and_contact() -> None:
    rig = make_rig()
    adult = rig.adult()
    own = adult.get("/api/self").json()
    assert own["role"] == "adult" and own["profile"]["band"] == "adult" and own["profile"]["contact"]["channel"] == "email"
    changed = adult.patch("/api/self", {"nickname": "Ada L", "time_zone": "America/Los_Angeles", "channel": "sms", "contact": "+10000000009"})
    assert changed.status_code == 200 and changed.json()["profile"]["contact"] == {"channel": "sms", "address": "+10000000009"}
    assert changed.json()["profile"]["time_zone"] == "America/Los_Angeles" and changed.json()["profile"]["nickname"] == "Ada L"
    assert adult.patch("/api/self", {}).json()["detail"] == "nothing_to_change"
    assert adult.patch("/api/self", {"channel": "sms"}).json()["detail"] == "contact_invalid"  # both parts of a contact, or neither
    assert adult.patch("/api/self", {"band": "minor"}).status_code == 422


def test_a_minors_own_screen_shows_their_nickname_and_nothing_that_is_the_guardians() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    minor = rig.minor(guardian)
    assert minor.get("/api/self").json() == {"learner_id": minor.learner_id, "role": "minor",
                                             "profile": {"nickname": "learner0", "band": "minor"}}
    assert minor.get("/api/self/progress").status_code == 200  # their progress is theirs to read
    assert minor.get("/api/texts").json()["texts"]["ai_notice"]  # and the AI notice
    assert minor.patch("/api/self", {"nickname": "x"}).status_code == 403


@pytest.mark.parametrize(("method", "path", "body"), [
    ("get", "/api/self/consent", None),
    ("post", "/api/self/consent", {"scopes": ["core"], "accepted_disclosure": [], "ai_notice_version": "v"}),
    ("put", "/api/self/consent", {"scopes": ["core"], "accepted_disclosure": [], "ai_notice_version": "v"}),
    ("delete", "/api/self/consent", None),
    ("put", "/api/self/limit", {"minutes": 30}),
    ("post", "/api/self/safety/acknowledgement", {"cause": "event-b"}),
    ("post", "/api/self/deletion", None),
    ("post", "/api/self/deletion/confirm", {"challenge": "x", "typed": "learner0"}),
])
def test_a_minors_own_scope_is_read_only_whatever_it_is_asked_to_do(method: str, path: str, body: Any) -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    minor = rig.minor(guardian)
    response = getattr(minor, method)(path, *([] if body is None else [body]))
    assert response.status_code == 403 and response.json() == {"error": "refused", "detail": "not_allowed"}
    assert guardian.get(f"/api/learners/{guardian.learner_ids[0]}").json()["consent"]["status"] == "none"


# --- the account holder's consent --------------------------------------------------------------------------------------------------


def test_a_guardian_reads_the_offer_and_grants_updates_and_withdraws_consent() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    (learner,) = guardian.learner_ids
    prefix = f"/api/learners/{learner}"
    offer = guardian.get(f"{prefix}/consent").json()
    assert offer["consent"]["status"] == "none" and offer["offer"]["ai_notice_version"] == rig.texts.current_version()
    shown = offer["offer"]["processors"]
    assert {"entry_hash", "processor", "legal_entity", "region", "purpose", "data_categories", "retention", "scopes"} <= set(shown[0])
    assert {p["entry_hash"] for p in shown} == SHOWN  # every processor of the redefined product that `core` needs, each with its retention
    assert all(p["retention"].startswith("draft:") for p in shown)
    assert guardian.post(f"{prefix}/consent", consent_body(guardian, prefix)).status_code == 201
    assert guardian.get(f"{prefix}/consent").json()["consent"]["scopes"] == ["core"]
    assert guardian.put(f"{prefix}/consent", consent_body(guardian, prefix, ("core", "audio"))).json()["consent"]["scopes"] == ["audio", "core"]
    assert guardian.delete(f"{prefix}/consent").json()["consent"]["status"] == "revoked"
    records = rig.world.records(learner)
    assert [r.kind for r in records] == ["granted", "updated", "revoked"] and {r.party_kind for r in records} == {"guardian"}


def test_a_consent_that_was_not_asked_for_properly_is_refused_with_a_plain_state() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    (learner,) = guardian.learner_ids
    prefix = f"/api/learners/{learner}"
    assert guardian.post(f"{prefix}/consent", consent_body(guardian, prefix, ai_notice_version="ai-notice-old")).json()["detail"] == "notice_changed"
    assert guardian.post(f"{prefix}/consent", consent_body(guardian, prefix, ("core", "research"), research_assent=False)).json()["detail"] == (
        "research_assent_required")
    refused = guardian.post(f"{prefix}/consent", consent_body(guardian, prefix, ("core", "vision")))
    assert refused.status_code == 422 and refused.json()["detail"] == "scope_not_offered"
    assert guardian.post(f"{prefix}/consent", consent_body(guardian, prefix, evidence="")).json()["detail"] == "not_verified"
    assert rig.world.records(learner) == ()


def test_an_adults_own_consent_is_recorded_against_their_authenticated_session_and_not_against_what_the_client_says() -> None:
    rig = make_rig()
    adult = rig.adult()
    body = consent_body(adult, "/api/self", ("core", "research"), evidence="forged-evidence-ref", research_assent=False)
    granted = adult.post("/api/self/consent", body)
    assert granted.status_code == 201, granted.text  # an adult's research consent is their own: no separate assent is asked for
    (record,) = rig.world.records(adult.learner_id)
    assert record.party_kind == "self" and record.party_id == adult.learner_id and record.scopes == frozenset({"core", "research"})
    assert rig.world.gate(adult.learner_id).vpc_ref.startswith("vpc-self-") and "forged" not in rig.world.gate(adult.learner_id).vpc_ref


def test_an_adults_consent_needs_a_live_session_and_a_signed_out_cookie_does_not_consent() -> None:
    rig = make_rig()
    adult = rig.adult()
    body = consent_body(adult, "/api/self")
    stale = {name: adult.client.cookies.get(name) or "" for name in (SESSION_COOKIE, CSRF_COOKIE)}
    adult.delete("/api/session")
    for name, value in stale.items():
        adult.client.cookies.set(name, value, path="/")  # the cookies of a session that was signed out are replayed
    assert adult.post("/api/self/consent", body).status_code == 401
    assert rig.world.records(adult.learner_id) == ()


def test_an_adult_withdraws_their_own_consent_and_a_guardian_cannot_consent_for_an_adult() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    assert adult.post("/api/self/consent", consent_body(adult, "/api/self")).status_code == 201
    assert adult.delete("/api/self/consent").json()["consent"]["status"] == "revoked"
    assert guardian.post(f"/api/learners/{adult.learner_id}/consent", {"scopes": ["core"], "accepted_disclosure": [], "ai_notice_version": "v"}
                         ).status_code == 404  # the adult is nobody's learner but their own


# --- the limit, the safety notice, deletion and progress ---------------------------------------------------------------------------


def test_the_limit_is_set_within_the_bounds_of_the_learners_band() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    (learner,) = guardian.learner_ids
    assert guardian.put(f"/api/learners/{learner}/limit", {"minutes": 30}).json()["limit"]["minutes"] == 30
    assert adult.put("/api/self/limit", {"minutes": 90}).json()["limit"]["minutes"] == 90  # an adult's bounds are wider than a minor's
    for who, path, minutes in ((guardian, f"/api/learners/{learner}/limit", 61), (guardian, f"/api/learners/{learner}/limit", 9),
                               (adult, "/api/self/limit", 241), (adult, "/api/self/limit", 0)):
        refused = who.put(path, {"minutes": minutes})
        assert refused.status_code == 422 and refused.json() == {"error": "invalid_request", "detail": "limit_out_of_range"}
    assert guardian.put(f"/api/learners/{learner}/limit", {"minutes": "30"}).status_code == 422  # a "30" is not a number of minutes
    assert guardian.get(f"/api/learners/{learner}").json()["limit"]["minutes"] == 30


def test_the_account_holder_acknowledges_a_safety_notice_and_a_cause_that_is_not_pending_is_a_plain_refusal() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    (learner,) = guardian.learner_ids
    for blocked in (learner, adult.learner_id):
        rig.world.command(blocked, SetSafetyBlock("event-1"))
    assert guardian.get(f"/api/learners/{learner}").json()["safety"] == {"pending": ["event-1"]}
    assert guardian.post(f"/api/learners/{learner}/safety/acknowledgement", {"cause": "event-2"}).json() == {
        "error": "refused", "detail": "no_such_notice"}
    assert guardian.post(f"/api/learners/{learner}/safety/acknowledgement", {"cause": "event-1"}).json() == {"safety": {"pending_count": 0}}
    assert adult.post("/api/self/safety/acknowledgement", {"cause": "event-1"}).json() == {"safety": {"pending_count": 0}}
    assert guardian.post(f"/api/learners/{learner}/safety/acknowledgement", {"cause": "not a valid id!"}).status_code == 422


@pytest.mark.parametrize("who", ["guardian", "adult"])
def test_a_deletion_is_asked_for_and_then_confirmed_by_typing_the_nickname(who: str) -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    browser, prefix, nickname = (guardian, f"/api/learners/{guardian.learner_ids[0]}", "learner0") if who == "guardian" else (adult, "/api/self", "adult0")
    challenge = browser.post(f"{prefix}/deletion").json()["deletion"]
    assert challenge["expires_in_s"] == 600 and challenge["purge_within_days"] == 7
    wrong = browser.post(f"{prefix}/deletion/confirm", {"challenge": challenge["challenge"], "typed": "someone else"})
    assert wrong.status_code == 409 and wrong.json()["detail"] == "confirmation_mismatch"
    forged = browser.post(f"{prefix}/deletion/confirm", {"challenge": "x.y", "typed": nickname})
    assert forged.status_code == 409 and forged.json()["detail"] == "confirmation_expired"
    rig.world.clock.advance(601)
    late = browser.post(f"{prefix}/deletion/confirm", {"challenge": challenge["challenge"], "typed": nickname})
    assert late.status_code == 409 and late.json()["detail"] == "confirmation_expired"
    fresh = browser.post(f"{prefix}/deletion").json()["deletion"]["challenge"]
    done = browser.post(f"{prefix}/deletion/confirm", {"challenge": fresh, "typed": f"  {nickname.upper()} "})  # the case and the margins do not matter
    assert done.status_code == 200 and done.json() == {"deletion": {"state": "requested", "purge_within_days": 7}}
    assert browser.post(f"{prefix}/deletion").json() == {"error": "refused", "detail": "consent_deleted"}


def test_a_deletion_challenge_belongs_to_the_person_and_the_learner_it_was_made_for() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=2)
    first, second = guardian.learner_ids
    challenge = guardian.post(f"/api/learners/{first}/deletion").json()["deletion"]["challenge"]
    assert guardian.post(f"/api/learners/{second}/deletion/confirm", {"challenge": challenge, "typed": "learner1"}).status_code == 409
    assert guardian.get(f"/api/learners/{second}").json()["consent"]["status"] != "deleted"


def test_a_guardians_report_names_the_learner_and_an_adults_own_does_not() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    (learner,) = guardian.learner_ids
    rig.progress.set(learner, **week_of_progress())
    rig.progress.set(adult.learner_id, **week_of_progress())
    report = guardian.get(f"/api/learners/{learner}/progress").json()
    assert report["met"] == [{"concept": "bravery", "day": "2027-01-18"}, {"concept": "calm", "day": "2027-01-19"}]
    assert report["articulated"] == [{"concept": "bravery", "day": "2027-01-18"}] and report["understood"] == ["bravery"]
    assert (report["sessions_completed"], report["active_minutes"], report["complete"]) == (2, 21, True)
    assert "learner0" in report["text"]
    own = adult.get("/api/self/progress").json()
    assert own["met"] == report["met"] and "adult0" not in own["text"]
    rig.world.command(learner, SetSafetyBlock("event-1"))  # a report is not held back by a notice, but a deleted learner has none
    assert guardian.delete(f"/api/learners/{learner}/consent").status_code in (200, 409)


def test_a_report_of_a_learner_whose_deletion_was_asked_for_is_not_made() -> None:
    rig = make_rig()
    adult = rig.adult()
    challenge = adult.post("/api/self/deletion").json()["deletion"]["challenge"]
    assert adult.post("/api/self/deletion/confirm", {"challenge": challenge, "typed": "adult0"}).status_code == 200
    assert adult.get("/api/self/progress").json() == {"error": "refused", "detail": "consent_deleted"}


def test_a_concept_without_a_label_is_left_out_and_the_report_says_that_it_is_not_complete() -> None:
    rig = make_rig()
    adult = rig.adult()
    fields = week_of_progress()
    rig.progress.set(adult.learner_id, **{**fields, "understood": ("concept-unlabelled",)})
    report = adult.get("/api/self/progress").json()
    assert report["understood"] == [] and report["complete"] is False
    assert "concept-unlabelled" not in str(report)  # an opaque id is never shown to a reader


# --- lessons: the portal starts none, a guardian may stop a minor's ---------------------------------------------------------------


def test_the_portal_has_no_route_that_starts_a_lesson() -> None:
    rig = make_rig()
    guardian, adult = rig.guardian(learners=1), rig.adult()
    (learner,) = guardian.learner_ids
    rig.granted(guardian, learner)
    assert guardian.post(f"/api/learners/{learner}/lesson").status_code == 405
    assert adult.post("/api/self/lesson").status_code == 404 and adult.delete("/api/self/lesson").status_code == 404
    assert rig.tutoring.started == []


def test_a_guardian_stops_a_minors_running_lesson_and_only_that() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1)
    (learner,) = guardian.learner_ids
    assert guardian.delete(f"/api/learners/{learner}/lesson").json() == {"error": "refused", "detail": "no_lesson_running"}
    rig.granted(guardian, learner)
    session = rig.tutoring.start(learner)
    assert isinstance(session, str) and guardian.get(f"/api/learners/{learner}").json()["lesson"] == {"running": True}
    assert guardian.delete(f"/api/learners/{learner}/lesson").json() == {"lesson": {"running": False}}
    assert rig.tutoring.closed == [(learner, session, "GuardianStopped")]
    assert guardian.get(f"/api/learners/{learner}").json()["lesson"] == {"running": False}


def test_a_tutoring_service_that_is_down_is_a_503_and_never_an_escape() -> None:
    rig = make_rig()
    guardian = rig.guardian(learners=1, raise_server_exceptions=False)
    (learner,) = guardian.learner_ids
    rig.granted(guardian, learner)
    rig.tutoring.start(learner)
    rig.tutoring.fail = True
    response = guardian.delete(f"/api/learners/{learner}/lesson")
    assert response.status_code == 503 and response.json() == {"error": "lessons_unavailable"}


# --- invitations ------------------------------------------------------------------------------------------------------------------


def test_a_guardian_invites_only_a_minor_of_their_own_household() -> None:
    rig = make_rig()
    mine, theirs = rig.guardian("alpha", learners=1), rig.guardian("beta", learners=1)
    adult = rig.adult()
    assert mine.post(f"/api/learners/{theirs.learner_ids[0]}/invitation").status_code == 404
    assert mine.post(f"/api/learners/{adult.learner_id}/invitation").status_code == 404
    assert mine.post("/api/learners/unknown-learner/invitation").status_code == 404
    assert mine.post(f"/api/learners/{mine.learner_ids[0]}/invitation").status_code == 200
