"""One household's data never reaches another's through the portal, by any route (specs/009-platform PLT-P2 S5, specs/004-family FAM-D19):
a guardian of household A can read or change nothing of household B, and gets the answer that an unknown child gets; no response and no log
line holds a child's nickname or interests except where a route returns that child's own profile to their guardian.

The routes are taken from the application itself, and a route that this file does not know fails the first test: a new route cannot be
added without saying how it is kept from another household."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from arkacademy.family.adapters.http_portal_security import SESSION_COOKIE
from arkacademy.family.contracts import TOPIC_SAFETY_ACK
from arkacademy.family.domain.child_gate import SetSafetyBlock
from arkacademy.shared.scope import GuardianScope, LearnerScope
from tests.unit.family.portal_support import (
    A_NICKNAMES,
    B_NICKNAMES,
    CONTACT_DOMAIN,
    SKIP_IN_MUTATION_RUNS,
    Guardian,
    TwoHouseholds,
    consent_body,
    two_households,
    week_of_progress,
)

pytestmark = SKIP_IN_MUTATION_RUNS

Body = Callable[[TwoHouseholds], Any]

# Every route that works on one child of a household, with the body that would be valid for the child's own guardian: the only reason
# for a refusal is then whose child it is.
CHILD_ROUTES: dict[tuple[str, str], Body] = {
    ("GET", "/api/children/{child_id}"): lambda two: None,
    ("PATCH", "/api/children/{child_id}"): lambda two: {"nickname": "Hacked"},
    ("GET", "/api/children/{child_id}/consent"): lambda two: None,
    ("POST", "/api/children/{child_id}/consent"): lambda two: consent_body(two.b, two.b_children[1]),
    ("PUT", "/api/children/{child_id}/consent"): lambda two: consent_body(two.b, two.b_children[1]),
    ("DELETE", "/api/children/{child_id}/consent"): lambda two: None,
    ("PUT", "/api/children/{child_id}/limit"): lambda two: {"minutes": 15},
    ("PUT", "/api/children/{child_id}/class-limit"): lambda two: {"minutes": 30},
    ("POST", "/api/children/{child_id}/lesson"): lambda two: None,
    ("DELETE", "/api/children/{child_id}/lesson"): lambda two: None,
    ("POST", "/api/children/{child_id}/safety/acknowledgement"): lambda two: {"cause": "event-b"},
    ("POST", "/api/children/{child_id}/deletion"): lambda two: None,
    ("POST", "/api/children/{child_id}/deletion/confirm"): lambda two: {"challenge": two.b_challenge, "typed": B_NICKNAMES[0]},
    ("GET", "/api/children/{child_id}/progress"): lambda two: None,
}
# The routes of a guardian's own household (they take no child id from the request), the sign-in, and the one that is public.
HOUSEHOLD_ROUTES = {("GET", "/api/me"), ("GET", "/api/texts"), ("GET", "/api/children"), ("POST", "/api/children"),
                    ("GET", "/api/session/options"), ("POST", "/api/session"), ("DELETE", "/api/session")}
PUBLIC_ROUTES = {("GET", "/healthz")}
UNKNOWN = "child-nobody-has"


def api_routes(routes: Any) -> Iterator[APIRoute]:
    """The routes of an application, whether this version of FastAPI keeps an included router's routes in the application's own list or
    behind a router object of its own."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from api_routes(route.original_router.routes)


def application_routes(two: TwoHouseholds) -> set[tuple[str, str]]:
    return {(method, route.path) for route in api_routes(two.rig.app.routes) for method in route.methods if method not in ("HEAD", "OPTIONS")}


def call(guardian: Guardian, method: str, template: str, child_id: str, body: object):
    path = template.replace("{child_id}", child_id)
    headers = guardian.headers()
    if body is None:
        return guardian.client.request(method, path, headers=headers)
    return guardian.client.request(method, path, json=body, headers=headers)


def snapshot(two: TwoHouseholds) -> dict[str, Any]:
    """Everything of household B that a request could change, read through the services under B's own scopes."""
    world, rig = two.rig.world, two.rig
    return {
        "gates": [world.gate(cid) for cid in two.b_children],
        "records": [world.records(cid) for cid in two.b_children],
        "profiles": [world.household.child(two.b.scope, cid) for cid in two.b_children],
        "outbox": world.outbox.pending(),
        "reconsent": [world.reconsent_request(cid) for cid in two.b_children],
        "purge": [world.purge_job(cid) for cid in two.b_children],
        "lessons": (list(rig.tutoring.started), list(rig.tutoring.closed)),
        "reports_read": rig.progress.calls,
        "verifications": list(world.verifier.requests),
    }


def identities_so_far(two: TwoHouseholds) -> int:
    """How many transactions the database has recorded (only the in-memory reference records them: PostgreSQL enforces instead)."""
    return len(getattr(two.rig.world.db, "identities", ()))


def scopes_opened(two: TwoHouseholds, since: int) -> list[tuple[Any, str]]:
    """The identities of the transactions begun since `since` (read before a snapshot, which begins some of its own)."""
    return list(getattr(two.rig.world.db, "identities", ())[since:])


def assert_only_household_a_was_touched(two: TwoHouseholds, opened: list[tuple[Any, str]]) -> None:
    """Every transaction that the portal opened for guardian A named A's guardian id or one of A's children, as the application's role."""
    for scope, role in opened:
        assert role == "arkacademy_app"  # the portal never reads across children: the cross-child roles are the jobs'
        if isinstance(scope, GuardianScope):
            assert scope.guardian_id == two.a.scope.guardian_id and scope.child_ids <= set(two.a_children)
        else:
            assert isinstance(scope, LearnerScope) and scope.child_id in two.a_children


# --- the routes are the ones this file knows ----------------------------------------------------------------------------------------------


def test_every_route_of_the_application_is_classified_here_so_that_a_new_one_cannot_escape_the_isolation_tests() -> None:
    two = two_households()
    assert application_routes(two) == set(CHILD_ROUTES) | HOUSEHOLD_ROUTES | PUBLIC_ROUTES
    assert not set(CHILD_ROUTES) & HOUSEHOLD_ROUTES


def test_every_route_with_a_child_in_its_path_takes_it_from_the_path_template_that_this_file_uses() -> None:
    for _method, template in CHILD_ROUTES:
        assert template.count("{child_id}") == 1 and template.startswith("/api/children/{child_id}")


# --- a guardian of another household ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), sorted(CHILD_ROUTES))
@pytest.mark.parametrize("which", [0, 1])
def test_a_guardian_of_another_household_gets_the_answer_for_an_unknown_child_by_any_route_and_changes_nothing(method: str, template: str, which: int) -> None:
    two = two_households()
    body = CHILD_ROUTES[(method, template)](two)  # made by B's own guardian, before anything is measured
    before, opened = snapshot(two), identities_so_far(two)
    stranger = call(two.a, method, template, two.b_children[which], body)
    nobody = call(two.a, method, template, UNKNOWN, body)
    assert (stranger.status_code, stranger.json()) == (404, {"error": "not_found"})
    assert (stranger.status_code, stranger.json()) == (nobody.status_code, nobody.json())  # not a 403: that would say the child exists
    used = scopes_opened(two, opened)
    assert snapshot(two) == before
    assert_only_household_a_was_touched(two, used)
    for canary in (*B_NICKNAMES, "vehicles", "stories", "sports", two.b.scope.guardian_id, *two.b_children, "beta" + CONTACT_DOMAIN, "lesson-1"):
        assert canary not in stranger.text and canary not in str(dict(stranger.headers)), canary


@pytest.mark.parametrize(("method", "template"), sorted(CHILD_ROUTES))
def test_the_same_request_by_the_childs_own_guardian_is_not_a_refusal_of_this_kind(method: str, template: str) -> None:
    """The control: the bodies are valid, so a 404 above is about whose child it is and not about the request."""
    two = two_households()
    answer = call(two.b, method, template, two.b_children[1], CHILD_ROUTES[(method, template)](two))
    assert answer.status_code != 404, (method, template, answer.text)


def test_an_id_that_is_not_the_shape_of_an_id_is_not_found_either_and_nothing_is_read() -> None:
    two = two_households()
    reads = two.rig.progress.calls
    for bad in ("a b", "x" * 101, "é", "..", "a/b", "%2e%2e"):
        answer = two.a.get(f"/api/children/{bad}/progress")
        assert answer.status_code == 404 and answer.json() == {"error": "not_found"}
    assert two.rig.progress.calls == reads


def test_the_progress_of_another_households_child_is_never_even_asked_for() -> None:
    two = two_households()
    reads = two.rig.progress.calls
    assert two.a.get(f"/api/children/{two.b_children[0]}/progress?lang=en").status_code == 404
    assert two.rig.progress.calls == reads  # the scope refused it before the report service was called


def test_whatever_is_sent_the_answer_for_another_households_child_is_the_answer_for_an_unknown_one_and_nothing_of_it_changes() -> None:
    two = two_households()
    keys = sorted(CHILD_ROUTES)
    leaves = st.none() | st.booleans() | st.integers(min_value=-10**12, max_value=10**12) | st.text(max_size=30)
    bodies = st.recursive(leaves, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=12), inner, max_size=4), max_leaves=10)
    valid = st.sampled_from([CHILD_ROUTES[key](two) for key in keys])  # what B's own guardian could send, made before anything is measured
    before = snapshot(two)
    opened = identities_so_far(two)

    @given(key=st.sampled_from(keys), target=st.sampled_from(two.b_children), body=st.one_of(bodies, valid))
    @settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    def check(key: tuple[str, str], target: str, body: Any) -> None:
        method, template = key
        stranger = call(two.a, method, template, target, body)
        control = call(two.a, method, template, UNKNOWN, body)
        assert (stranger.status_code, stranger.json()) == (control.status_code, control.json())
        assert stranger.status_code in (404, 422)
        assert "Qxb" not in stranger.text and two.b.scope.guardian_id not in stranger.text

    check()
    used = scopes_opened(two, opened)
    assert snapshot(two) == before
    assert_only_household_a_was_touched(two, used)


# --- a guardian's own household -----------------------------------------------------------------------------------------------------------


def test_the_account_and_the_list_show_the_guardians_own_children_and_no_one_elses() -> None:
    two = two_households()
    me = two.a.get("/api/me")
    listed = two.a.get("/api/children")
    assert me.json()["child_ids"] == two.a_children
    assert [c["child_id"] for c in listed.json()["children"]] == two.a_children
    assert sorted(c["profile"]["nickname"] for c in listed.json()["children"]) == sorted(A_NICKNAMES)
    for foreign in (*B_NICKNAMES, *two.b_children, two.b.scope.guardian_id):
        assert foreign not in me.text + listed.text, foreign
    for interest in ("vehicles", "stories", "sports"):
        assert interest not in listed.text  # B's interests (the account's options list every interest that anyone may pick)


def test_a_child_created_by_one_guardian_is_in_that_household_and_in_no_other() -> None:
    two = two_households()
    before = snapshot(two)
    created = two.a.post("/api/children", json={"nickname": "Qxa-three", "age_band": 4}).json()["child_id"]
    assert created in two.a.get("/api/me").json()["child_ids"] and created not in two.b.get("/api/me").json()["child_ids"]
    assert all("Qxa" not in c["profile"]["nickname"] for c in two.b.get("/api/children").json()["children"])
    assert snapshot(two) == before


def test_each_guardian_sees_the_state_of_their_own_children_through_their_own_session() -> None:
    two = two_households()
    first, second = two.b_children
    assert two.b.get(f"/api/children/{first}").json()["lesson"] == {"running": True}
    assert two.b.get(f"/api/children/{second}").json()["safety"] == {"pending": ["event-b"]}
    for child in two.a_children:
        view = two.a.get(f"/api/children/{child}").json()
        assert view["lesson"] == {"running": False} and view["safety"] == {"pending": []} and view["consent"]["status"] == "none"


@pytest.mark.parametrize("path_of", [lambda two: "/api/me", lambda two: "/api/children", lambda two: "/api/texts",
                                     lambda two: f"/api/children/{two.b_children[0]}", lambda two: f"/api/children/{two.b_children[0]}/progress"])
def test_a_session_whose_cookie_was_changed_to_name_another_guardian_is_no_session(path_of: Callable[[TwoHouseholds], str]) -> None:
    import base64

    two = two_households()
    token = two.a.client.cookies.get(SESSION_COOKIE)
    body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload["g"] = two.b.scope.guardian_id
    forged_body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).rstrip(b"=").decode()
    two.a.client.cookies.set(SESSION_COOKIE, f"{forged_body}.{signature}", domain="portal.example.test")
    answer = two.a.get(path_of(two))
    assert answer.status_code == 401 and answer.json() == {"error": "unauthenticated"}
    changing = two.a.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers=two.a.headers())
    assert changing.status_code == 403  # the token that goes with the session does not fit this cookie either


# --- no nickname, no interest and no contact where it should not be ----------------------------------------------------------------------------


def test_no_response_and_no_log_line_holds_a_nickname_or_interests_except_where_the_guardians_own_childs_profile_is_returned(
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    two = two_households()
    g = two.a
    first = two.a_children[0]
    two.rig.world.command(first, SetSafetyBlock("event-a"))
    names = (*A_NICKNAMES, "Qxa-renamed", "Qxa-three")  # the nicknames of the household: only a profile may carry them
    typed = ("Qxa-wrong", "Qxa-bad")  # what a guardian typed and was refused for: never answered back
    secrets_of_the_family = ("form-synthetic-1", "Qxa-form", "alpha" + CONTACT_DOMAIN, g.scope.guardian_id)  # nowhere
    interests = ("animals", "music", "colors", "numbers")
    seen: list[tuple[str, str, str]] = []  # (route, text, headers)

    def exchange(method: str, template: str, body: Any = None, child: str = first) -> None:
        answer = call(g, method, template, child, body)
        seen.append((f"{method} {template}", answer.text, str(dict(answer.headers))))
        assert answer.status_code < 500, (method, template, answer.text)

    exchange("GET", "/api/me")
    exchange("GET", "/api/texts")
    exchange("GET", "/api/children")
    exchange("GET", "/api/children/{child_id}")
    exchange("PATCH", "/api/children/{child_id}", {"nickname": "Qxa-renamed", "interests": ["music", "colors"]})
    exchange("POST", "/api/children", {"nickname": "Qxa-three", "age_band": 4, "interests": ["numbers"]})
    exchange("GET", "/api/children/{child_id}/consent")
    exchange("POST", "/api/children/{child_id}/consent", consent_body(g, first))
    exchange("PUT", "/api/children/{child_id}/consent", consent_body(g, first, ("core", "audio")))
    exchange("PUT", "/api/children/{child_id}/limit", {"minutes": 25})
    exchange("POST", "/api/children/{child_id}/safety/acknowledgement", {"cause": "event-a"})
    exchange("POST", "/api/children/{child_id}/lesson")
    exchange("POST", "/api/children/{child_id}/lesson")  # refused: one is running
    exchange("DELETE", "/api/children/{child_id}/lesson")
    exchange("DELETE", "/api/children/{child_id}/lesson")  # refused: none is running
    two.rig.progress.set(first, **week_of_progress(first))
    exchange("GET", "/api/children/{child_id}/progress")
    exchange("GET", "/api/children/{child_id}/progress")
    exchange("DELETE", "/api/children/{child_id}/consent")
    exchange("DELETE", "/api/children/{child_id}/consent")  # refused: none is granted
    exchange("POST", "/api/children/{child_id}/consent", consent_body(g, first, evidence="Qxa-form"))  # refused: not verified
    challenge = call(g, "POST", "/api/children/{child_id}/deletion", first, None).json()["deletion"]["challenge"]
    exchange("POST", "/api/children/{child_id}/deletion/confirm", {"challenge": challenge, "typed": "Qxa-wrong"})
    exchange("POST", "/api/children/{child_id}/deletion/confirm", {"challenge": challenge, "typed": "Qxa-renamed"})
    exchange("GET", "/api/children/{child_id}")  # after the deletion
    exchange("GET", "/api/children/{child_id}", child=UNKNOWN)
    exchange("POST", "/api/children", {"nickname": "Qxa-bad@x.test", "age_band": 4})  # refused: a contact detail
    exchange("DELETE", "/api/session")

    returns_the_profile = {"GET /api/children", "POST /api/children", "GET /api/children/{child_id}", "PATCH /api/children/{child_id}"}
    for route, text, headers in seen:
        for forbidden in (*names, *typed, *secrets_of_the_family):
            assert forbidden not in headers, (route, forbidden)
        for forbidden in (*typed, *secrets_of_the_family):
            assert forbidden not in text, (route, forbidden)
        if route not in returns_the_profile:
            assert not any(name in text for name in names), route
            if route not in ("GET /api/me", "GET /api/texts"):  # the account lists every interest that may be picked, and the texts name some
                assert not any(f'"{interest}"' in text for interest in interests), route
    assert any("Qxa-renamed" in text for route, text, _ in seen if route == "PATCH /api/children/{child_id}")  # and it is there where it should be
    assert any("Qxa-one" in text for route, text, _ in seen if route == "GET /api/children")
    assert any(f'"{interest}"' in text for route, text, _ in seen if route == "GET /api/children" for interest in interests)

    server_side = [r for r in (*two.rig.records, *caplog.records) if r.name.split(".")[0] not in ("httpx", "httpcore", "asyncio", "hypothesis")]
    lines = [r.getMessage() for r in server_side]
    assert any(line.startswith("portal.request ") for line in lines)
    for line in lines:
        for forbidden in (*names, *typed, *secrets_of_the_family, *two.a_children, *two.b_children, "Qxb", *interests, two.b.scope.guardian_id):
            assert forbidden not in line, (forbidden, line)
    assert all(record.exc_info is None for record in server_side)


def test_a_log_line_is_the_method_the_route_template_the_status_and_the_time_and_nothing_else() -> None:
    two = two_households()
    two.a.get(f"/api/children/{two.a_children[0]}?x=Qxa-query")
    two.a.post(f"/api/children/{two.b_children[0]}/lesson")
    two.rig.records.clear()
    two.a.get(f"/api/children/{two.a_children[0]}?x=Qxa-query")
    two.a.post(f"/api/children/{two.b_children[0]}/lesson")
    two.a.get("/api/does/not/exist")
    messages = [r.getMessage() for r in two.rig.records]
    assert [m.rsplit(" ms=", 1)[0] for m in messages] == [
        "portal.request method=GET route=/api/children/{child_id} status=200",
        "portal.request method=POST route=/api/children/{child_id}/lesson status=404",
        "portal.request method=GET route=unmatched status=404",
    ]
    assert all(m.rsplit(" ms=", 1)[1].isdigit() for m in messages)
    assert two.rig.app.state.metrics.count("GET", "/api/children/{child_id}", 200) == 2


def test_the_acknowledgement_that_a_guardian_gives_names_the_guardian_who_gave_it_and_no_other() -> None:
    two = two_households()
    second = two.b_children[1]
    assert two.a.post(f"/api/children/{second}/safety/acknowledgement", json={"cause": "event-b"}).status_code == 404
    assert [m for m in two.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK] == []
    assert two.b.post(f"/api/children/{second}/safety/acknowledgement", json={"cause": "event-b"}).status_code == 200
    (message,) = [m for m in two.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK]
    assert message.payload.guardian_id == two.b.scope.guardian_id
