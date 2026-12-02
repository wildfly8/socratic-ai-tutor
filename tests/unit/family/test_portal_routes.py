"""The routes of the parent portal, one user story at a time, over the real family services on the in-memory storage
(specs/004-family user stories 1 to 7, FR-FAM-1 to FR-FAM-9; specs/002-learner-progress FR-LRN-6, FR-LRN-7; FAM-D19 to FAM-D26).

Every answer a guardian can get is a state that the screens can word: a plain state from a closed set, never the gate's internal
code. Synthetic guardians, children and nicknames only."""

from __future__ import annotations

import unicodedata
from datetime import date

import pytest

from arkacademy.family.adapters.http_portal_models import NICKNAME_MAX, clean_nickname
from arkacademy.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, TOPIC_SAFETY_ACK, ChildDeleted, ConsentChanged, SafetyAcknowledgement
from arkacademy.family.domain.child_gate import Consent, ReleaseLease, SetSafetyBlock
from tests.fixtures.family.world import AZURE, AZURE_MOVED, SHOWN
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS, Guardian, PortalRig, consent_body, make_rig, week_of_progress

pytestmark = SKIP_IN_MUTATION_RUNS

NOTICE_DRAFT = "ai-notice-draft-"


def child_view(child_id: str, *, nickname: str = "kid0", age_band: int = 5, interests: tuple[str, ...] = ("animals",),
               consent: str = "none", scopes: tuple[str, ...] = (), reconsent: bool = False, limit: int = 20, today: int = 20,
               used: int = 0, remaining: int = 20, running: bool = False, pending: tuple[str, ...] = (),
               in_class: bool = False, class_limit: int = 60, class_used: int = 0) -> dict:
    return {
        "child_id": child_id,
        "profile": {"nickname": nickname, "age_band": age_band, "interests": list(interests)},
        "consent": {"status": consent, "scopes": list(scopes), "reconsent_needed": reconsent},
        "limit": {"minutes": limit, "today_minutes": today, "used_minutes": used, "remaining_minutes": remaining},
        "lesson": {"running": running},
        "group": {"in_class": in_class, "limit": {"minutes": class_limit, "today_minutes": class_limit, "used_minutes": class_used,
                                                  "remaining_minutes": class_limit - class_used}},
        "safety": {"pending": list(pending)},
    }


@pytest.fixture()
def rig() -> PortalRig:
    return make_rig()


@pytest.fixture()
def alpha(rig: PortalRig) -> Guardian:
    return rig.guardian("alpha", children=1)


def consented(rig: PortalRig, g: Guardian, scopes: frozenset[str] = frozenset({"core"})) -> str:
    cid = g.child_ids[0]
    rig.granted(g, cid, scopes)
    return cid


# --- the session and the account ---------------------------------------------------------------------------------------------------


def test_the_sign_in_screen_is_told_what_kind_of_sign_in_this_is_and_which_development_personas_exist(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    answer = g.get("/api/session/options")
    assert answer.status_code == 200 and answer.json() == {"kind": "development", "choices": ["alpha"]}
    assert g.scope.guardian_id not in answer.text  # labels, never ids


def test_a_proof_that_is_not_known_does_not_sign_in_and_says_nothing_about_why(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    for proof in ("beta", "ALPHA", "alpha "):
        answer = g.client.post("/api/session", json={"proof": proof}, headers={"Origin": "https://portal.example.test"})
        assert answer.status_code == 401 and answer.json() == {"error": "sign_in_failed"}
        assert "set-cookie" not in answer.headers
    assert g.get("/api/me").status_code == 401


@pytest.mark.parametrize("body", [{}, {"proof": ""}, {"proof": "a" * 101}, {"proof": 5}, {"proof": "alpha", "guardian_id": "id-2"}, []])
def test_a_sign_in_body_is_closed(rig: PortalRig, body: object) -> None:
    g = rig.guardian("alpha", sign_in=False)
    answer = g.client.post("/api/session", json=body, headers={"Origin": "https://portal.example.test"})
    assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"


def test_no_route_but_the_sign_in_and_its_options_answers_without_a_session(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    cid = rig.world.family()[1][0]
    for path in ("/api/me", "/api/texts", "/api/children", f"/api/children/{cid}", f"/api/children/{cid}/consent",
                 f"/api/children/{cid}/progress"):
        answer = g.get(path)
        assert answer.status_code == 401 and answer.json() == {"error": "unauthenticated"}, path
    assert g.get("/healthz").status_code == 200 and g.get("/api/session/options").status_code == 200


def test_a_session_ends_after_eight_hours(rig: PortalRig, alpha: Guardian) -> None:
    assert alpha.get("/api/me").status_code == 200
    rig.world.clock.advance(8 * 3600 - 1)
    assert alpha.get("/api/me").status_code == 200
    rig.world.clock.advance(1)
    assert alpha.get("/api/me").json() == {"error": "unauthenticated"}


def test_me_names_the_guardians_children_and_what_the_screens_may_offer_and_nothing_personal(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=2)
    body = g.get("/api/me").json()
    assert body["child_ids"] == sorted(g.child_ids) and len(body["child_ids"]) == 2
    assert body["options"] == {
        "scopes": ["audio", "core", "group_session", "research"],  # `vision` only where the gate of `010-vision` is open
        "interests": ["animals", "colors", "music", "numbers", "shapes", "sports", "stories", "vehicles"],
        "age_bands": [4, 5, 6],
        "limit_minutes": {"min": 10, "max": 60, "step": 5},
        "class_limit_minutes": {"min": 15, "max": 120, "step": 15},  # a marked proposal (FAM-Q12)
        "lesson_minutes": 12,
        "min_start_minutes": 3,
        "purge_days": 7,
        "ai_notice_version": rig.texts.current_version(),
    }
    assert set(body) == {"child_ids", "csrf_token", "options"}
    text = g.get("/api/me").text
    assert g.scope.guardian_id not in text and "guardian@synthetic.example" not in text and "kid0" not in text


def test_the_legal_texts_come_from_one_catalog_with_their_draft_marks(rig: PortalRig, alpha: Guardian) -> None:
    body = alpha.get("/api/texts").json()
    assert body == rig.texts.as_json()
    assert body["draft"] is True and body["ai_notice_version"].startswith(NOTICE_DRAFT)
    assert all(entry["draft"] is True for entry in body["texts"].values())
    assert {"ai_notice", "consent_intro", "consent_core", "consent_audio", "consent_research", "child_assent", "data_minimisation",
            "disclosure_intro", "form_reference_help", "revocation_info", "deletion_info", "safety_notice"} <= set(body["texts"])


# --- children: create, read, update (FR-FAM-1, FAM-D1, FAM-D25) ---------------------------------------------------------------------


def test_a_household_with_no_child_lists_none(rig: PortalRig) -> None:
    assert rig.guardian("alpha", children=0).get("/api/children").json() == {"children": []}


def test_children_are_listed_in_the_order_of_their_ids(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=3)
    assert [c["child_id"] for c in g.get("/api/children").json()["children"]] == sorted(g.child_ids)


def test_a_child_is_listed_with_exactly_what_the_screens_show_and_nothing_of_the_gate_that_they_should_not(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    assert alpha.get("/api/children").json() == {"children": [child_view(cid)]}
    assert alpha.get(f"/api/children/{cid}").json() == child_view(cid)
    text = alpha.get(f"/api/children/{cid}").text
    for hidden in ("epoch", "vpc", "ledger", "session", "disclosure", "entry_hash", "log"):
        assert hidden not in text


def test_a_child_is_created_from_a_nickname_an_age_band_and_interests_and_found_at_once(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=0)
    answer = g.post("/api/children", json={"nickname": "Bori", "age_band": 4, "interests": ["music", "colors"]})
    assert answer.status_code == 201
    created = answer.json()
    cid = created["child_id"]
    assert created == child_view(cid, nickname="Bori", age_band=4, interests=("music", "colors"))
    assert g.get("/api/me").json()["child_ids"] == [cid]
    assert g.get("/api/children").json() == {"children": [created]}
    assert rig.world.gate(cid).consent is Consent.NONE  # the gate exists and nothing is granted


def test_an_age_band_and_no_interests_is_a_whole_profile(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=0)
    created = g.post("/api/children", json={"nickname": "Bori", "age_band": 6}).json()
    assert created["profile"] == {"nickname": "Bori", "age_band": 6, "interests": []}


@pytest.mark.parametrize("extra", ["birth_date", "surname", "school", "photo", "address", "email", "phone", "guardian_id", "household_id",
                                   "child_id", "consent", "gate", "epoch", "location", "grade", "real_name"])
def test_a_profile_holds_nothing_but_a_nickname_an_age_band_and_interests(rig: PortalRig, extra: str) -> None:
    g = rig.guardian("alpha", children=0)
    answer = g.post("/api/children", json={"nickname": "Bori", "age_band": 5, extra: "x"})
    assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"
    assert g.get("/api/children").json() == {"children": []}  # nothing was stored
    cid = g.post("/api/children", json={"nickname": "Bori", "age_band": 5}).json()["child_id"]
    patched = g.patch(f"/api/children/{cid}", json={extra: "x"})
    assert patched.status_code == 422 and patched.json()["error"] == "invalid_request"


@pytest.mark.parametrize("age_band", [3, 7, 0, -1, 14, 10**9])
def test_an_age_band_outside_four_to_six_is_refused_by_name(rig: PortalRig, age_band: int) -> None:
    answer = rig.guardian("alpha", children=0).post("/api/children", json={"nickname": "Bori", "age_band": age_band})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "age_band_not_supported"}


@pytest.mark.parametrize("age_band", ["5", 5.0, True, None, [5], {"a": 5}])
def test_an_age_band_is_a_whole_number_and_nothing_else(rig: PortalRig, age_band: object) -> None:
    answer = rig.guardian("alpha", children=0).post("/api/children", json={"nickname": "Bori", "age_band": age_band})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "age_band_invalid"}


@pytest.mark.parametrize("nickname", [
    "", "   ", "a" * 41, "\n", "Bo\x00ri", "Bo‮ri", "Bo\ni", "\t", "bori@example.com", "010-1234-5678", "0101234567", "id 123456",
    "http://x.test", "https://x.test/a", "www.bori.test", "WWW.BORI.TEST", "Bori://x", 5, None, ["Bori"],
])
def test_a_nickname_is_a_short_name_and_not_a_contact_detail(rig: PortalRig, nickname: object) -> None:
    g = rig.guardian("alpha", children=0)
    answer = g.post("/api/children", json={"nickname": nickname, "age_band": 5})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "nickname_invalid"}
    assert g.get("/api/children").json() == {"children": []}


def test_the_portal_bounds_a_nickname_at_forty_characters_by_its_own_rule_and_not_by_the_one_of_the_layer_below() -> None:
    # The route test above cannot tell the two rules apart: the family's own `Nickname` refuses a 41st character too, with the same answer.
    assert NICKNAME_MAX == 40
    assert clean_nickname("a" * 40) == "a" * 40
    with pytest.raises(ValueError, match="one to forty"):
        clean_nickname("a" * 41)


@pytest.mark.parametrize("nickname", ["Bori", "보리", "별이 2", "Kid-7", "Max the 3rd", "a", "a" * 40, "토끼🐰", "12345", "o'neil", "Zoë"])
def test_a_nickname_that_is_a_name_is_kept_as_it_is(rig: PortalRig, nickname: str) -> None:
    g = rig.guardian("alpha", children=0)
    answer = g.post("/api/children", json={"nickname": nickname, "age_band": 5})
    assert answer.status_code == 201 and answer.json()["profile"]["nickname"] == unicodedata.normalize("NFC", nickname)


def test_a_nickname_is_trimmed_and_kept_in_one_normal_form(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=0)
    decomposed = unicodedata.normalize("NFD", "보리")  # what some keyboards produce
    created = g.post("/api/children", json={"nickname": f"  {decomposed}  ", "age_band": 5}).json()
    assert created["profile"]["nickname"] == unicodedata.normalize("NFC", "보리") and len(created["profile"]["nickname"]) == 2
    assert unicodedata.is_normalized("NFC", created["profile"]["nickname"])


@pytest.mark.parametrize("interests", [["fishing"], ["Animals"], ["animals", "fishing"], [""], [" "], ["animals"] * 21, "animals", [5], [None]])
def test_interests_come_from_the_fixed_list_only(rig: PortalRig, interests: object) -> None:
    g = rig.guardian("alpha", children=0)
    answer = g.post("/api/children", json={"nickname": "Bori", "age_band": 5, "interests": interests})
    assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"
    assert answer.json().get("detail") in ("interest_not_offered", "interests_invalid")
    assert g.get("/api/children").json() == {"children": []}


def test_an_interest_named_twice_is_kept_once(rig: PortalRig) -> None:
    created = rig.guardian("alpha", children=0).post(
        "/api/children", json={"nickname": "Bori", "age_band": 5, "interests": ["music", "animals", "music"]}).json()
    assert created["profile"]["interests"] == ["music", "animals"]


def test_a_child_is_read_by_the_guardian_and_an_id_that_is_nobodys_is_not_found(rig: PortalRig, alpha: Guardian) -> None:
    for child_id in ("nobody", "x" * 101, "a b", "id-999", "%00", "..", "child;drop"):
        answer = alpha.get(f"/api/children/{child_id}")
        assert answer.status_code == 404 and answer.json() == {"error": "not_found"}, child_id


def test_the_nickname_the_age_band_and_the_interests_can_each_be_changed_alone(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    assert alpha.patch(f"/api/children/{cid}", json={"nickname": "Dalbit"}).json() == child_view(cid, nickname="Dalbit")
    assert alpha.patch(f"/api/children/{cid}", json={"age_band": 6}).json() == child_view(cid, nickname="Dalbit", age_band=6)
    after = alpha.patch(f"/api/children/{cid}", json={"interests": ["music", "stories"]}).json()
    assert after == child_view(cid, nickname="Dalbit", age_band=6, interests=("music", "stories"))
    assert alpha.patch(f"/api/children/{cid}", json={"interests": []}).json()["profile"]["interests"] == []
    assert alpha.get(f"/api/children/{cid}").json()["profile"] == {"nickname": "Dalbit", "age_band": 6, "interests": []}


def test_a_change_that_changes_nothing_is_refused(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    for body in ({}, {"nickname": None}, {"age_band": None, "interests": None}):
        answer = alpha.patch(f"/api/children/{cid}", json=body)
        assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "nothing_to_change"}


@pytest.mark.parametrize("body", [{"nickname": ""}, {"nickname": "a@b.test"}, {"age_band": 9}, {"age_band": "5"}, {"interests": ["fishing"]},
                                  {"interests": "music"}])
def test_a_change_that_is_refused_leaves_the_child_as_it_was(rig: PortalRig, alpha: Guardian, body: dict) -> None:
    cid = alpha.child_ids[0]
    assert alpha.patch(f"/api/children/{cid}", json=body).status_code == 422
    assert alpha.get(f"/api/children/{cid}").json() == child_view(cid)


# --- consent (FR-FAM-2, FR-FAM-8, FR-FAM-9) ----------------------------------------------------------------------------------------


def test_the_consent_screen_is_offered_the_notice_version_the_scopes_and_every_processor_those_scopes_need(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.get(f"/api/children/{cid}/consent").json()
    assert answer["consent"] == {"status": "none", "scopes": [], "reconsent_needed": False}
    offer = answer["offer"]
    assert offer["ai_notice_version"] == rig.texts.current_version() and offer["scopes"] == ["audio", "core", "group_session", "research"]
    by_name = {p["processor"]: p for p in offer["processors"]}
    assert set(by_name) == {"Azure AI Speech", "Claude API"}  # the vision entry is not offered: its scope is not
    for name, entry in by_name.items():
        assert set(entry) == {"entry_hash", "processor", "legal_entity", "region", "purpose", "data_categories", "scopes"}, name
        assert entry["scopes"] == ["core"]
    azure = by_name["Azure AI Speech"]
    assert (azure["entry_hash"], azure["legal_entity"], azure["region"]) == (AZURE.hash, "Microsoft", "koreacentral")
    assert azure["purpose"] == AZURE.purpose and azure["data_categories"] == list(AZURE.data_categories)
    assert {p["entry_hash"] for p in offer["processors"]} == SHOWN
    assert "endpoint" not in alpha.get(f"/api/children/{cid}/consent").text and "speech.microsoft.com" not in alpha.get(f"/api/children/{cid}/consent").text


def test_consent_is_granted_with_the_disclosure_that_was_shown_and_a_form_that_is_known(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))
    assert answer.status_code == 201 and answer.json() == {"consent": {"status": "granted", "scopes": ["core"], "reconsent_needed": False}}
    gate = rig.world.gate(cid)
    assert gate.consent is Consent.GRANTED and gate.scopes == {"core"} and gate.disclosure == SHOWN and gate.vpc_ref == "vpc-synthetic-1"
    (record,) = rig.world.records(cid)
    assert (record.kind, record.guardian_id, record.notice_version, record.vpc_ref) == ("granted", alpha.scope.guardian_id, rig.texts.current_version(), "vpc-synthetic-1")
    assert rig.world.clock.now() == record.at and record.disclosure == SHOWN
    assert [m.payload for m in rig.world.outbox.pending() if m.topic == TOPIC_CONSENT] == [ConsentChanged(cid, 1, "granted")]
    assert alpha.get(f"/api/children/{cid}").json()["consent"] == {"status": "granted", "scopes": ["core"], "reconsent_needed": False}


def test_consent_with_the_optional_scopes_needs_the_childs_assent_for_research(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    refused = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, ("core", "research"), research_assent=False))
    assert refused.status_code == 409 and refused.json() == {"error": "refused", "detail": "research_assent_required"}
    assert rig.world.gate(cid).consent is Consent.NONE
    done = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, ("core", "audio", "research")))
    assert done.status_code == 201 and done.json()["consent"]["scopes"] == ["audio", "core", "research"]
    (record,) = rig.world.records(cid)
    assert record.research_assent is True and record.scopes == {"core", "audio", "research"}


@pytest.mark.parametrize(("override", "status", "state"), [
    ({"ai_notice_version": "ai-notice-draft-000000000000"}, 409, "notice_changed"),
    ({"ai_notice_version": "x"}, 409, "notice_changed"),
    ({"accepted_disclosure": []}, 409, "disclosure_changed"),
    ({"accepted_disclosure": ["a" * 64]}, 409, "disclosure_changed"),
    ({"evidence_ref": "form-nobody-signed"}, 409, "not_verified"),
    ({"evidence_ref": ""}, 409, "not_verified"),
    ({"scopes": ["audio"]}, 409, "core_scope_required"),
    ({"scopes": []}, 409, "core_scope_required"),
    ({"scopes": ["core", "vision"]}, 422, "scope_not_offered"),
    ({"scopes": ["core", "everything"]}, 422, "scope_not_offered"),
    ({"accepted_disclosure": ["has space"]}, 422, "invalid_request"),
])
def test_consent_that_cannot_be_granted_says_why_in_a_plain_state_and_changes_nothing(
        rig: PortalRig, alpha: Guardian, override: dict, status: int, state: str) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, **override))
    assert (answer.status_code, answer.json()["error"], answer.json()["detail"]) == (status, "invalid_request" if status == 422 else "refused", state)
    assert rig.world.gate(cid).consent is Consent.NONE and rig.world.records(cid) == () and rig.world.outbox.pending() == ()


def test_a_form_reference_that_is_not_known_is_not_verified_and_is_never_quoted(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, evidence="Zq7-form-canary"))
    assert answer.json() == {"error": "refused", "detail": "not_verified"} and "Zq7" not in answer.text
    assert rig.world.verifier.requests[-1].guardian_id == alpha.scope.guardian_id and rig.world.verifier.requests[-1].child_id == cid


def test_the_guardian_who_asks_is_the_one_the_verification_is_asked_about(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    body = consent_body(alpha, cid)
    body["guardian_id"] = "someone-else"  # a field that the body does not have
    assert alpha.post(f"/api/children/{cid}/consent", json=body).status_code == 422
    assert rig.world.verifier.requests == []


def test_consent_is_granted_once_and_a_deleted_child_has_none(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    again = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))
    assert again.status_code == 409 and again.json() == {"error": "refused", "detail": "consent_already_granted"}
    rig.consent.delete(alpha.scope, cid)
    gone = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))
    assert gone.status_code == 409 and gone.json() == {"error": "refused", "detail": "consent_deleted"}


def test_the_scopes_are_changed_and_the_epoch_moves(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    body = consent_body(alpha, cid, ("core", "audio"))
    answer = alpha.put(f"/api/children/{cid}/consent", json=body)
    assert answer.status_code == 200 and answer.json() == {"consent": {"status": "granted", "scopes": ["audio", "core"], "reconsent_needed": False}}
    assert rig.world.gate(cid).epoch == 2
    assert [r.kind for r in rig.world.records(cid)] == ["granted", "updated"]
    dropped = alpha.put(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, ("core",)))
    assert dropped.json()["consent"]["scopes"] == ["core"]


def test_the_scopes_of_a_child_without_consent_are_not_changed(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "consent_needed"}


def test_a_disclosure_that_changed_asks_for_consent_again_and_the_screen_can_give_it(rig: PortalRig, alpha: Guardian) -> None:
    from arkacademy.family.contracts import RegistryRow

    cid = consented(rig, alpha)
    rig.world.registry.register(RegistryRow(AZURE_MOVED, frozenset({"core"})))
    rig.world.registry.retire(AZURE.hash)
    state = alpha.get(f"/api/children/{cid}").json()
    assert state["consent"] == {"status": "granted", "scopes": ["core"], "reconsent_needed": True}
    refused = alpha.put(f"/api/children/{cid}/consent", json={**consent_body(alpha, cid), "accepted_disclosure": sorted(SHOWN)})
    assert refused.status_code == 409 and refused.json() == {"error": "refused", "detail": "disclosure_changed"}  # the old list is not enough
    offer = alpha.get(f"/api/children/{cid}/consent").json()["offer"]
    assert {p["region"] for p in offer["processors"]} == {"japaneast", "us"}  # the moved entry, in its new country
    answer = alpha.put(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))
    assert answer.status_code == 200 and answer.json()["consent"]["reconsent_needed"] is False


def test_consent_is_revoked_and_a_second_revocation_says_there_is_nothing_to_revoke(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha, frozenset({"core", "audio"}))
    answer = alpha.delete(f"/api/children/{cid}/consent")
    assert answer.status_code == 200 and answer.json() == {"consent": {"status": "revoked", "scopes": [], "reconsent_needed": False}}
    assert rig.world.gate(cid).consent is Consent.REVOKED
    assert [m.payload for m in rig.world.outbox.pending() if m.topic == TOPIC_CONSENT][-1] == ConsentChanged(cid, 2, "revoked")
    again = alpha.delete(f"/api/children/{cid}/consent")
    assert again.status_code == 409 and again.json() == {"error": "refused", "detail": "consent_needed"}


def test_consent_can_be_granted_again_after_a_revocation(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.delete(f"/api/children/{cid}/consent")
    assert alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid)).status_code == 201
    assert rig.world.gate(cid).consent is Consent.GRANTED


# --- the daily limit (FR-FAM-5) -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("minutes", [10, 15, 20, 25, 45, 60, 11, 59])
def test_a_limit_from_ten_to_sixty_minutes_is_kept_and_applies_from_the_next_local_day(rig: PortalRig, alpha: Guardian, minutes: int) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/limit", json={"minutes": minutes})
    assert answer.status_code == 200 and answer.json() == {"limit": {"minutes": minutes, "applies_from": "2027-01-19"}}  # it is 09:00 on the 18th in Korea
    view = alpha.get(f"/api/children/{cid}").json()
    assert view["limit"]["minutes"] == minutes and view["limit"]["today_minutes"] == 20 and view["limit"]["remaining_minutes"] == 20


def test_the_limit_applies_the_next_day(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    alpha.put(f"/api/children/{cid}/limit", json={"minutes": 30})
    rig.world.clock.advance(24 * 3600)  # 09:00 on the 19th
    alpha.sign_in()  # the session of the day before has ended
    view = alpha.get(f"/api/children/{cid}").json()["limit"]
    assert (view["minutes"], view["today_minutes"], view["remaining_minutes"]) == (30, 30, 30)


@pytest.mark.parametrize("minutes", [0, 9, 61, -10, 10**9, -(10**9), 10**30])
def test_a_limit_outside_ten_to_sixty_is_refused_by_the_gate_and_said_in_a_plain_state(rig: PortalRig, alpha: Guardian, minutes: int) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/limit", json={"minutes": minutes})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "limit_out_of_range"}
    assert alpha.get(f"/api/children/{cid}").json()["limit"]["minutes"] == 20


@pytest.mark.parametrize("minutes", ["15", 15.5, True, None, [15], {"m": 15}])
def test_a_limit_is_a_whole_number_of_minutes(rig: PortalRig, alpha: Guardian, minutes: object) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/limit", json={"minutes": minutes})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "minutes_invalid"}


def test_a_limit_names_nothing_but_the_minutes(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    assert alpha.put(f"/api/children/{cid}/limit", json={"minutes": 15, "child_id": "id-9"}).status_code == 422
    assert alpha.put(f"/api/children/{cid}/limit", json={}).status_code == 422


def test_a_limit_of_a_deleted_child_is_not_set(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    rig.consent.delete(alpha.scope, cid)
    answer = alpha.put(f"/api/children/{cid}/limit", json={"minutes": 15})
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "consent_deleted"}


# --- starting and stopping a lesson (FR-FAM-4, FAM-I2, FAM-I3) -----------------------------------------------------------------------


def test_a_lesson_does_not_start_before_consent_and_the_guardian_is_told_so(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.post(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "lesson_not_started", "detail": "consent_needed"}
    assert rig.tutoring.started == []


def test_a_lesson_starts_with_the_budget_the_gate_reserved(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    answer = alpha.post(f"/api/children/{cid}/lesson")
    assert answer.status_code == 200 and answer.json() == {"lesson": {"running": True, "budget_minutes": 12}}
    assert rig.tutoring.started == [(cid, "lesson-1")]
    view = alpha.get(f"/api/children/{cid}").json()
    assert view["lesson"] == {"running": True} and view["limit"]["remaining_minutes"] == 8  # 20 minutes, 12 of them reserved
    assert "lesson-1" not in alpha.get(f"/api/children/{cid}").text  # the session is the tutoring service's, not the screen's


def test_a_second_lesson_does_not_start_while_one_is_running(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.post(f"/api/children/{cid}/lesson")
    answer = alpha.post(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "lesson_not_started", "detail": "lesson_running"}
    assert len(rig.tutoring.started) == 1


def test_a_lesson_is_stopped_by_the_guardian_and_the_time_is_charged(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.post(f"/api/children/{cid}/lesson")
    answer = alpha.delete(f"/api/children/{cid}/lesson")
    assert answer.status_code == 200 and answer.json() == {"lesson": {"running": False}}
    assert rig.tutoring.closed == [(cid, "lesson-1", "GuardianStopped")]  # `001`'s reason for a stop from the guardian's screen
    view = alpha.get(f"/api/children/{cid}").json()
    assert view["lesson"] == {"running": False} and view["limit"]["used_minutes"] == 5 and view["limit"]["remaining_minutes"] == 15


def test_there_is_nothing_to_stop_when_no_lesson_runs(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    answer = alpha.delete(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "no_lesson_running"}
    assert rig.tutoring.closed == []


def test_the_lesson_that_is_stopped_is_the_one_the_gate_says_runs_and_never_one_the_request_names(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.post(f"/api/children/{cid}/lesson")
    alpha.client.request("DELETE", f"/api/children/{cid}/lesson", json={"session_id": "lesson-9"}, headers=alpha.headers())
    assert rig.tutoring.closed == [(cid, "lesson-1", "GuardianStopped")]


def test_the_day_runs_out_and_a_lesson_gets_what_is_left(rig: PortalRig) -> None:
    rig = make_rig(tutoring_used_s=600)  # every lesson uses ten minutes of what it reserved
    g = rig.guardian("alpha", children=1)
    cid = consented(rig, g)
    assert g.post(f"/api/children/{cid}/lesson").json()["lesson"]["budget_minutes"] == 12
    g.delete(f"/api/children/{cid}/lesson")
    assert g.post(f"/api/children/{cid}/lesson").json() == {"lesson": {"running": True, "budget_minutes": 10}}  # 20 - 10 used
    g.delete(f"/api/children/{cid}/lesson")
    answer = g.post(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "lesson_not_started", "detail": "daily_limit_reached"}
    view = g.get(f"/api/children/{cid}").json()["limit"]
    assert (view["used_minutes"], view["remaining_minutes"]) == (20, 0)
    rig.world.clock.advance(24 * 3600)  # the next day
    g.sign_in()  # the session of the day before has ended
    assert g.post(f"/api/children/{cid}/lesson").status_code == 200


@pytest.mark.parametrize(("second_used_s", "starts", "left_minutes"), [(300, True, 3), (301, False, 2), (480, False, 0)])
def test_a_lesson_needs_three_minutes_left_of_the_day(rig: PortalRig, second_used_s: int, starts: bool, left_minutes: int) -> None:
    rig = make_rig(tutoring_used_s=12 * 60)  # the first lesson uses the whole of what it reserved: 8 minutes are left
    g = rig.guardian("alpha", children=1)
    cid = consented(rig, g)
    g.post(f"/api/children/{cid}/lesson")
    g.delete(f"/api/children/{cid}/lesson")
    assert g.get(f"/api/children/{cid}").json()["limit"]["remaining_minutes"] == 8
    g.post(f"/api/children/{cid}/lesson")  # reserves the 8 that are left
    rig.tutoring.used_s = second_used_s
    g.delete(f"/api/children/{cid}/lesson")
    assert g.get(f"/api/children/{cid}").json()["limit"]["remaining_minutes"] == left_minutes
    answer = g.post(f"/api/children/{cid}/lesson")
    if starts:
        assert answer.status_code == 200 and answer.json() == {"lesson": {"running": True, "budget_minutes": 3}}  # exactly the three that remain
    else:
        assert answer.status_code == 409 and answer.json() == {"error": "lesson_not_started", "detail": "daily_limit_reached"}


def test_a_safety_notice_that_waits_for_the_guardian_keeps_the_lesson_from_starting(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    rig.world.command(cid, SetSafetyBlock("event-1"))
    answer = alpha.post(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "lesson_not_started", "detail": "safety_notice_pending"}


def test_a_lesson_does_not_start_after_consent_was_revoked(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.delete(f"/api/children/{cid}/consent")
    assert alpha.post(f"/api/children/{cid}/lesson").json() == {"error": "lesson_not_started", "detail": "consent_needed"}


def test_the_tutoring_service_being_down_is_a_503_that_names_nothing_and_logs_a_count(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    rig.tutoring.fail = True
    for answer in (alpha.post(f"/api/children/{cid}/lesson"),):
        assert answer.status_code == 503 and answer.json() == {"error": "lessons_unavailable"}
    rig.tutoring.fail = False
    alpha.post(f"/api/children/{cid}/lesson")
    rig.tutoring.fail = True
    assert alpha.delete(f"/api/children/{cid}/lesson").json() == {"error": "lessons_unavailable"}
    messages = [r.getMessage() for r in rig.records if "lessons_unavailable" in r.getMessage()]
    assert messages == ["portal.lessons_unavailable type=ConnectionError"] * 2  # the type of the failure, not its message


def test_a_stop_of_a_lesson_that_ended_by_itself_is_not_an_error_of_the_portal(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    alpha.post(f"/api/children/{cid}/lesson")
    rig.world.command(cid, ReleaseLease("lesson-1", 60))
    answer = alpha.delete(f"/api/children/{cid}/lesson")
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "no_lesson_running"}


# --- the safety acknowledgement (FR-FAM-6, FAM-D7) ----------------------------------------------------------------------------------


def test_the_notices_that_wait_are_shown_and_acknowledging_one_lets_a_lesson_start(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    rig.world.command(cid, SetSafetyBlock("event-1"))
    rig.world.command(cid, SetSafetyBlock("event-2"))
    assert alpha.get(f"/api/children/{cid}").json()["safety"] == {"pending": ["event-1", "event-2"]}
    first = alpha.post(f"/api/children/{cid}/safety/acknowledgement", json={"cause": "event-1"})
    assert first.status_code == 200 and first.json() == {"safety": {"pending_count": 1}}
    assert alpha.post(f"/api/children/{cid}/lesson").json()["detail"] == "safety_notice_pending"  # one is left
    second = alpha.post(f"/api/children/{cid}/safety/acknowledgement", json={"cause": "event-2"})
    assert second.json() == {"safety": {"pending_count": 0}}
    assert alpha.post(f"/api/children/{cid}/lesson").status_code == 200
    topics = [m.payload for m in rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK]
    assert topics == [SafetyAcknowledgement(cid, alpha.scope.guardian_id, "event-1"), SafetyAcknowledgement(cid, alpha.scope.guardian_id, "event-2")]


def test_a_notice_that_does_not_exist_is_not_acknowledged(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    rig.world.command(cid, SetSafetyBlock("event-1"))
    answer = alpha.post(f"/api/children/{cid}/safety/acknowledgement", json={"cause": "event-2"})
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "no_such_notice"}
    assert alpha.get(f"/api/children/{cid}").json()["safety"] == {"pending": ["event-1"]}


@pytest.mark.parametrize("body", [{}, {"cause": ""}, {"cause": "has space"}, {"cause": "x" * 101}, {"cause": 5}, {"cause": "event-1", "guardian_id": "x"}])
def test_an_acknowledgement_names_a_notice_and_nothing_else(rig: PortalRig, alpha: Guardian, body: dict) -> None:
    cid = consented(rig, alpha)
    rig.world.command(cid, SetSafetyBlock("event-1"))
    answer = alpha.post(f"/api/children/{cid}/safety/acknowledgement", json=body)
    assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"
    assert alpha.get(f"/api/children/{cid}").json()["safety"] == {"pending": ["event-1"]}


# --- deletion (FR-FAM-7, FAM-D26) ------------------------------------------------------------------------------------------------


def challenge_of(g: Guardian, cid: str) -> str:
    answer = g.post(f"/api/children/{cid}/deletion")
    assert answer.status_code == 200
    return answer.json()["deletion"]["challenge"]


def test_asking_for_a_deletion_changes_nothing_and_hands_over_a_challenge(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    before = (rig.world.gate(cid), rig.world.outbox.pending(), rig.world.records(cid))
    answer = alpha.post(f"/api/children/{cid}/deletion")
    assert answer.status_code == 200
    deletion = answer.json()["deletion"]
    assert set(deletion) == {"challenge", "expires_in_s", "purge_within_days"} and deletion["expires_in_s"] == 600 and deletion["purge_within_days"] == 7
    assert (rig.world.gate(cid), rig.world.outbox.pending(), rig.world.records(cid)) == before
    assert cid not in deletion["challenge"] and alpha.scope.guardian_id not in deletion["challenge"]  # a keyed token, not the ids in the clear


def test_deletion_is_confirmed_by_typing_the_childs_nickname_and_then_the_gate_closes_at_once(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge_of(alpha, cid), "typed": "kid0"})
    assert answer.status_code == 200 and answer.json() == {"deletion": {"state": "requested", "purge_within_days": 7}}
    assert rig.world.gate(cid).consent is Consent.DELETED
    assert [m.payload for m in rig.world.outbox.pending() if m.topic == TOPIC_DELETION] == [ChildDeleted(cid, 2)]
    view = alpha.get(f"/api/children/{cid}").json()
    assert view["profile"] is None and view["consent"] == {"status": "deleted", "scopes": [], "reconsent_needed": False}
    assert "kid0" not in alpha.get(f"/api/children/{cid}").text and "kid0" not in alpha.get("/api/children").text


@pytest.mark.parametrize("typed", ["kid0", "KID0", "  kid0  ", "Kid0\n", "kid0\t"])
def test_the_typed_name_may_differ_in_case_and_margins(rig: PortalRig, alpha: Guardian, typed: str) -> None:
    cid = alpha.child_ids[0]
    assert alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge_of(alpha, cid), "typed": typed}).status_code == 200


def test_the_typed_name_may_be_in_another_unicode_form_than_the_stored_one(rig: PortalRig) -> None:
    g = rig.guardian("alpha", children=0)
    cid = g.post("/api/children", json={"nickname": unicodedata.normalize("NFC", "보리"), "age_band": 5}).json()["child_id"]
    typed = unicodedata.normalize("NFD", "보리")
    assert typed != "보리"
    assert g.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge_of(g, cid), "typed": typed}).status_code == 200


@pytest.mark.parametrize("typed", ["kid", "kid00", "kid1", "ki d0", "", "kid0 kid0", "delete", "DELETE", "yes", "0kid", "​kid0"])
def test_a_confirmation_that_does_not_name_the_child_changes_nothing(rig: PortalRig, alpha: Guardian, typed: str) -> None:
    cid = consented(rig, alpha)
    answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge_of(alpha, cid), "typed": typed or " "})
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "confirmation_mismatch"}
    assert rig.world.gate(cid).consent is Consent.GRANTED and rig.world.outbox.pending()[-1].topic == TOPIC_CONSENT


def test_a_challenge_ends_after_ten_minutes(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    challenge = challenge_of(alpha, cid)
    rig.world.clock.advance(599)
    assert alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "nope"}).json()["detail"] == "confirmation_mismatch"  # still valid
    rig.world.clock.advance(1)
    answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "kid0"})
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "confirmation_expired"}
    assert rig.world.gate(cid).consent is Consent.GRANTED


def nickname_of(g: Guardian, cid: str) -> str:
    return g.get(f"/api/children/{cid}").json()["profile"]["nickname"]


def test_a_challenge_is_for_one_guardian_and_one_child(rig: PortalRig) -> None:
    first = rig.guardian("alpha", children=2)
    second = rig.guardian("beta", children=1)
    a, b = first.child_ids
    mine = second.child_ids[0]
    challenge = challenge_of(first, a)
    expired = {"error": "refused", "detail": "confirmation_expired"}
    assert first.post(f"/api/children/{b}/deletion/confirm", json={"challenge": challenge, "typed": nickname_of(first, b)}).json() == expired
    assert second.post(f"/api/children/{mine}/deletion/confirm", json={"challenge": challenge, "typed": nickname_of(second, mine)}).json() == expired
    assert [rig.world.gate(c).consent for c in (a, b, mine)] == [Consent.NONE] * 3


def test_a_challenge_that_was_changed_or_made_up_is_the_same_as_one_that_ended(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    good = challenge_of(alpha, cid)
    body, signature = good.split(".")
    for bad in (body + "." + signature[::-1], body, "." + signature, good + ".x", "a.b", "x" * 512, "é.é", body + "." + "A" * len(signature)):
        answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": bad, "typed": "kid0"})
        assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "confirmation_expired"}, bad
    assert rig.world.gate(cid).consent is Consent.NONE


def test_a_challenge_of_another_run_of_the_server_means_nothing(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    other = make_rig(rig.world)  # the same world, a new process: a new key
    guardian = Guardian(other.app, "alpha", alpha.scope)
    other.auth.register("alpha", alpha.scope.guardian_id)
    guardian.sign_in()
    challenge = challenge_of(guardian, cid)
    answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "kid0"})
    assert answer.json() == {"error": "refused", "detail": "confirmation_expired"}


@pytest.mark.parametrize("body", [{}, {"challenge": "x"}, {"typed": "x"}, {"challenge": "", "typed": "x"}, {"challenge": "x", "typed": ""},
                                  {"challenge": "x", "typed": "x" * 101}, {"challenge": 1, "typed": "x"}, {"challenge": "x", "typed": "x", "child_id": "y"}])
def test_a_confirmation_is_a_challenge_and_a_typed_name_and_nothing_else(rig: PortalRig, alpha: Guardian, body: dict) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.post(f"/api/children/{cid}/deletion/confirm", json=body)
    assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"


def test_a_child_that_was_deleted_cannot_be_deleted_again_and_has_no_progress_limit_or_lesson(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    challenge = challenge_of(alpha, cid)
    assert alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "kid0"}).status_code == 200
    refused = {"error": "refused", "detail": "consent_deleted"}
    assert alpha.post(f"/api/children/{cid}/deletion").json() == refused
    assert alpha.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": challenge, "typed": "kid0"}).json() == refused  # the same challenge twice
    assert alpha.get(f"/api/children/{cid}/progress").json() == refused
    assert alpha.put(f"/api/children/{cid}/limit", json={"minutes": 15}).json() == refused
    assert alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid)).json() == refused
    assert alpha.post(f"/api/children/{cid}/lesson").json() == {"error": "lesson_not_started", "detail": "consent_needed"}


# --- the progress view (FR-LRN-6, FR-LRN-7, LRN-I4) ------------------------------------------------------------------------------------


def test_progress_is_what_the_report_states_in_the_guardians_language(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    rig.progress.set(cid, cut_off=7, **week_of_progress(cid))
    english = alpha.get(f"/api/children/{cid}/progress?lang=en").json()
    assert english == {
        "language": "en", "cut_off": 7,
        "met": [{"word": "brave", "day": "2027-01-18"}, {"word": "calm", "day": "2027-01-19"}],
        "recalled": [{"word": "brave", "day": "2027-01-18"}],
        "mastered": ["brave"], "lessons_completed": 2, "active_minutes": 21, "complete": True,
        "text": "Your child's English progress\nWords met: 2\n- brave (2027-01-18)\n- calm (2027-01-19)\nWords recalled on their own: 1\n"
                "- brave (2027-01-18)\nWords mastered: 1\n- brave\nLessons completed: 2\nActive minutes: 21\nThis shows only what the lessons recorded.",
    }
    korean = alpha.get(f"/api/children/{cid}/progress").json()  # Korean is the default
    assert korean["language"] == "ko" and korean["text"].startswith("자녀의 영어 학습 현황\n만난 단어: 2개") and korean["met"] == english["met"]
    assert alpha.get(f"/api/children/{cid}/progress?lang=ko").json() == korean


def test_progress_has_no_score_no_comparison_no_feeling_and_no_streak(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    rig.progress.set(cid, **week_of_progress(cid))
    body = alpha.get(f"/api/children/{cid}/progress").json()
    assert set(body) == {"language", "cut_off", "met", "recalled", "mastered", "lessons_completed", "active_minutes", "complete", "text"}
    text = alpha.get(f"/api/children/{cid}/progress?lang=en").text.lower()
    for word in ("score", "rank", "streak", "percent", "average", "better", "worse", "behind", "ahead", "grade", "feel", "happy", "bored",
                 "frustrat", "attention", "effort", "proud", "great job"):
        assert word not in text, word


def test_progress_of_a_child_with_no_lesson_yet_says_so_in_the_reports_own_words(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    body = alpha.get(f"/api/children/{cid}/progress?lang=en").json()
    assert (body["met"], body["recalled"], body["mastered"], body["lessons_completed"], body["active_minutes"]) == ([], [], [], 0, 0)
    assert "Nothing has been recorded yet." in body["text"]


def test_a_word_without_a_label_is_left_out_and_no_text_is_made_for_it(rig: PortalRig, alpha: Guardian) -> None:
    from arkacademy.progress.contracts import DatedWord

    cid = alpha.child_ids[0]
    rig.progress.set(cid, met=(DatedWord("item-dog", date(2027, 1, 18)), DatedWord("item-unlabelled", date(2027, 1, 19))), mastered=("item-unlabelled",))
    body = alpha.get(f"/api/children/{cid}/progress?lang=en").json()
    assert body["met"] == [{"word": "dog", "day": "2027-01-18"}] and body["mastered"] == [] and body["complete"] is False and body["text"] is None
    assert "item-unlabelled" not in alpha.get(f"/api/children/{cid}/progress?lang=en").text  # an opaque id is never shown to a guardian


@pytest.mark.parametrize("lang", ["fr", "KO", "ko-KR", "", "en,ko", "%", "javascript:1"])
def test_the_language_is_korean_or_english(rig: PortalRig, alpha: Guardian, lang: str) -> None:
    answer = alpha.get(f"/api/children/{alpha.child_ids[0]}/progress", params={"lang": lang})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "language_invalid"}


def test_progress_is_still_shown_after_consent_was_withdrawn(rig: PortalRig, alpha: Guardian) -> None:
    cid = consented(rig, alpha)
    rig.progress.set(cid, **week_of_progress(cid))
    alpha.delete(f"/api/children/{cid}/consent")
    assert alpha.get(f"/api/children/{cid}/progress").status_code == 200


def test_the_report_service_is_asked_under_the_guardians_scope_and_for_one_child(rig: PortalRig) -> None:
    seen: list[tuple[str, str]] = []

    class Spy:
        def __init__(self, inner) -> None:
            self._inner = inner

        async def view(self, scope, child_id, period=None):
            seen.append((scope.guardian_id, child_id))
            return await self._inner.view(scope, child_id, period)

        async def text(self, scope, child_id, language, period=None, child_name=None):
            seen.append((scope.guardian_id, child_id))
            return await self._inner.text(scope, child_id, language, period, child_name)

    from dataclasses import replace

    spied = make_rig(wrap=lambda services: replace(services, reports=Spy(services.reports)))
    g = spied.guardian("alpha", children=2)
    g.get(f"/api/children/{g.child_ids[0]}/progress")
    assert {pair for pair in seen} == {(g.scope.guardian_id, g.child_ids[0])}


def test_the_childs_name_is_not_put_in_the_report_text(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    assert "kid0" not in alpha.get(f"/api/children/{cid}/progress?lang=en").text


# --- the class extension (FAM-2026-12-02: FAM-D27, FAM-D28; T104, T105) ----------------------------------------------------------------


GROUP = ("core", "group_session")


@pytest.mark.invariant("FAM-I1", "unit")
def test_the_group_session_scope_is_offered_with_its_draft_texts_and_chosen_only_by_the_guardian(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    texts = alpha.get("/api/texts").json()
    for text_id in ("consent_group_session", "classmate_notice", "class_disclosure_note"):
        assert texts["texts"][text_id]["draft"] is True  # the words are the owner's and counsel's (FAM-Q13)
        assert texts["texts"][text_id]["ko"]["paragraphs"] and texts["texts"][text_id]["en"]["paragraphs"]
    assert texts["draft"] is True
    assert "group_session" in alpha.get(f"/api/children/{cid}/consent").json()["offer"]["scopes"]
    answer = alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))  # core alone
    assert answer.status_code == 201 and answer.json()["consent"]["scopes"] == ["core"]  # never implied by core
    answer = alpha.put(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, GROUP))
    assert answer.status_code == 200 and answer.json()["consent"]["scopes"] == ["core", "group_session"]
    assert rig.world.gate(cid).scopes == frozenset(GROUP)
    answer = alpha.put(f"/api/children/{cid}/consent", json=consent_body(alpha, cid))  # the opt-out is a change of choice
    assert answer.json()["consent"]["scopes"] == ["core"] and rig.world.gate(cid).scopes == frozenset({"core"})


def test_a_child_in_a_class_is_shown_as_in_a_class_and_not_as_in_a_lesson_and_the_class_session_is_never_shown(
    rig: PortalRig, alpha: Guardian
) -> None:
    cid = alpha.child_ids[0]
    alpha.post(f"/api/children/{cid}/consent", json=consent_body(alpha, cid, GROUP))
    before = alpha.get(f"/api/children/{cid}").json()
    assert before["group"] == {"in_class": False, "limit": {"minutes": 60, "today_minutes": 60, "used_minutes": 0, "remaining_minutes": 60}}
    with rig.world.begin(child_id=cid) as tx:
        rig.world.gates.acquire_class_lease(tx, cid, "class-session-synthetic-1", 45 * 60)
    during = alpha.get(f"/api/children/{cid}").json()
    assert during["group"]["in_class"] is True and during["lesson"] == {"running": False}  # a class is not a lesson
    assert during["limit"]["used_minutes"] == 0 and during["limit"]["remaining_minutes"] == 20  # and charges no lesson minutes
    assert "class-session-synthetic-1" not in alpha.get(f"/api/children/{cid}").text
    stopped = alpha.delete(f"/api/children/{cid}/lesson")
    assert stopped.status_code == 409 and stopped.json() == {"error": "refused", "detail": "no_lesson_running"}  # nothing to stop
    with rig.world.begin(child_id=cid) as tx:
        rig.world.gates.release(tx, cid, "class-session-synthetic-1", 40 * 60)
    after = alpha.get(f"/api/children/{cid}").json()["group"]
    assert after == {"in_class": False, "limit": {"minutes": 60, "today_minutes": 60, "used_minutes": 40, "remaining_minutes": 20}}


@pytest.mark.parametrize("minutes", [15, 60, 120])
def test_a_class_limit_from_fifteen_to_a_hundred_and_twenty_minutes_applies_from_the_next_local_day(
    rig: PortalRig, alpha: Guardian, minutes: int
) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/class-limit", json={"minutes": minutes})
    assert answer.status_code == 200 and answer.json() == {"class_limit": {"minutes": minutes, "applies_from": "2027-01-19"}}
    view = alpha.get(f"/api/children/{cid}").json()
    assert view["group"]["limit"]["minutes"] == minutes and view["group"]["limit"]["today_minutes"] == 60
    assert view["limit"] == {"minutes": 20, "today_minutes": 20, "used_minutes": 0, "remaining_minutes": 20}  # the lesson limit is untouched
    rig.world.clock.advance(24 * 3600)
    alpha.sign_in()
    assert alpha.get(f"/api/children/{cid}").json()["group"]["limit"]["today_minutes"] == minutes


@pytest.mark.parametrize("minutes", [0, 14, 121, -15, 10**9])
def test_a_class_limit_outside_its_range_is_refused_in_a_plain_state(rig: PortalRig, alpha: Guardian, minutes: int) -> None:
    cid = alpha.child_ids[0]
    answer = alpha.put(f"/api/children/{cid}/class-limit", json={"minutes": minutes})
    assert answer.status_code == 422 and answer.json() == {"error": "invalid_request", "detail": "limit_out_of_range"}
    assert alpha.get(f"/api/children/{cid}").json()["group"]["limit"]["minutes"] == 60


def test_the_class_limit_names_only_the_minutes_and_is_a_whole_number_and_a_deleted_child_has_none(rig: PortalRig, alpha: Guardian) -> None:
    cid = alpha.child_ids[0]
    assert alpha.put(f"/api/children/{cid}/class-limit", json={"minutes": 30, "child_id": "id-9"}).status_code == 422
    assert alpha.put(f"/api/children/{cid}/class-limit", json={"minutes": "30"}).json() == {"error": "invalid_request", "detail": "minutes_invalid"}
    rig.consent.delete(alpha.scope, cid)
    answer = alpha.put(f"/api/children/{cid}/class-limit", json={"minutes": 30})
    assert answer.status_code == 409 and answer.json() == {"error": "refused", "detail": "consent_deleted"}
