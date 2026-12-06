"""One account's data never reaches another's through the portal, by any route (specs/009-platform PLT-P2 S5, specs/004-family FAM-D19,
FAM-D35, FAM-D38): a guardian of household A can read or change nothing of household B or of an adult, and gets the answer that an
unknown learner gets; an adult's session is the adult's own and names nobody else; a cookie of one kind of person is nothing to the
other; a minor's own screen only reads. No response and no log line holds a nickname, a contact or an identifier except where a route
returns the learner's own profile to their account holder.

The routes are taken from the application itself, and a route that this file does not know fails the first test: a new route cannot be
added without saying how it is kept from another account."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.family.adapters.http_portal_security import SESSION_COOKIE
from socratic_ai_tutor.family.contracts import PARTY_GUARDIAN, PARTY_SELF, TOPIC_SAFETY_ACK
from socratic_ai_tutor.family.domain.learner_gate import SetSafetyBlock
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.unit.family.portal_support import (
    A_NICKNAMES,
    B_NICKNAMES,
    C_NICKNAME,
    CONTACT_DOMAIN,
    D_NICKNAME,
    SKIP_IN_MUTATION_RUNS,
    Browser,
    Population,
    consent_body,
    population,
    week_of_progress,
)

pytestmark = SKIP_IN_MUTATION_RUNS

Body = Callable[[Population], Any]

# Every route that works on one learner of a household, with the body that would be valid for the learner's own guardian (household B's
# second minor, whose gate has no lesson): the only reason for a refusal is then whose learner it is.
LEARNER_ROUTES: dict[tuple[str, str], Body] = {
    ("GET", "/api/learners/{learner_id}"): lambda pop: None,
    ("PATCH", "/api/learners/{learner_id}"): lambda pop: {"nickname": "Hacked"},
    ("POST", "/api/learners/{learner_id}/invitation"): lambda pop: None,
    ("DELETE", "/api/learners/{learner_id}/lesson"): lambda pop: None,
    ("GET", "/api/learners/{learner_id}/consent"): lambda pop: None,
    ("POST", "/api/learners/{learner_id}/consent"): lambda pop: consent_body(pop.b, f"/api/learners/{pop.b_learners[1]}"),
    ("PUT", "/api/learners/{learner_id}/consent"): lambda pop: consent_body(pop.b, f"/api/learners/{pop.b_learners[1]}"),
    ("DELETE", "/api/learners/{learner_id}/consent"): lambda pop: None,
    ("PUT", "/api/learners/{learner_id}/limit"): lambda pop: {"minutes": 15},
    ("POST", "/api/learners/{learner_id}/safety/acknowledgement"): lambda pop: {"cause": "event-b"},
    ("POST", "/api/learners/{learner_id}/deletion"): lambda pop: None,
    ("POST", "/api/learners/{learner_id}/deletion/confirm"): lambda pop: {"challenge": pop.b_challenge, "typed": B_NICKNAMES[0]},
    ("GET", "/api/learners/{learner_id}/progress"): lambda pop: None,
}
# Every route of a learner's own session: it takes no learner id from the request, the scope is the session's.
SELF_ROUTES: dict[tuple[str, str], Body] = {
    ("GET", "/api/self"): lambda pop: None,
    ("PATCH", "/api/self"): lambda pop: {"nickname": "Qxc-renamed", "time_zone": "Europe/London"},
    ("GET", "/api/self/consent"): lambda pop: None,
    ("POST", "/api/self/consent"): lambda pop: consent_body(pop.c, "/api/self"),
    ("PUT", "/api/self/consent"): lambda pop: consent_body(pop.c, "/api/self"),
    ("DELETE", "/api/self/consent"): lambda pop: None,
    ("PUT", "/api/self/limit"): lambda pop: {"minutes": 90},
    ("POST", "/api/self/safety/acknowledgement"): lambda pop: {"cause": "event-c"},
    ("POST", "/api/self/deletion"): lambda pop: None,
    ("POST", "/api/self/deletion/confirm"): lambda pop: {"challenge": pop.c.post("/api/self/deletion").json()["deletion"]["challenge"],
                                                         "typed": C_NICKNAME},
    ("GET", "/api/self/progress"): lambda pop: None,
}
# A guardian's own household (they take no learner id from the request), the sessions and the enrolment, and the one that is public.
HOUSEHOLD_ROUTES = {("GET", "/api/learners"), ("POST", "/api/learners")}
SESSION_ROUTES = {("GET", "/api/me"), ("GET", "/api/texts"), ("GET", "/api/session/options"), ("POST", "/api/session"),
                  ("DELETE", "/api/session"), ("POST", "/api/self/session"), ("POST", "/api/self/session/invitation"),
                  ("POST", "/api/enrol/adult"), ("POST", "/api/enrol/household")}
PUBLIC_ROUTES = {("GET", "/healthz")}
UNKNOWN = "learner-nobody-has"
APP_ROLE = "socratic_ai_tutor_app"


def api_routes(routes: Any) -> Iterator[APIRoute]:
    """The routes of an application, whether this version of FastAPI keeps an included router's routes in the application's own list or
    behind a router object of its own."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from api_routes(route.original_router.routes)


def application_routes(pop: Population) -> set[tuple[str, str]]:
    return {(method, route.path) for route in api_routes(pop.rig.app.routes) for method in route.methods if method not in ("HEAD", "OPTIONS")}


def call(who: Browser, method: str, path: str, body: object = None):
    headers = who.headers()
    if body is None:
        return who.client.request(method, path, headers=headers)
    return who.client.request(method, path, json=body, headers=headers)


def at(template: str, learner_id: str) -> str:
    return template.replace("{learner_id}", learner_id)


def watched(pop: Population, who: str) -> list[str]:
    """The learners that the person `who` (a, b, c or d) must not be able to touch: every learner of every other account."""
    everyone = {"a": pop.a_learners, "b": pop.b_learners, "c": [pop.c.learner_id], "d": [pop.d.learner_id]}
    return [learner_id for key, ids in everyone.items() if key != who for learner_id in ids]


def snapshot(pop: Population, who: str, *, reads: bool = True) -> dict[str, Any]:
    """Everything of the other accounts that a request could change, read through the services under their own scopes."""
    world, rig = pop.rig.world, pop.rig
    others = watched(pop, who)
    return {
        "gates": [world.gate(cid) for cid in others],
        "records": [world.records(cid) for cid in others],
        "profiles": [rig.profile(cid) for cid in others],
        "outbox": [row for row in world.outbox.pending() if getattr(row.payload, "learner_id", None) in others or not hasattr(row.payload, "learner_id")],
        "reconsent": [world.reconsent_request(cid) for cid in others],
        "purge": [world.purge_job(cid) for cid in others],
        "lessons": (list(rig.tutoring.started), list(rig.tutoring.closed)),
        "reports_read": rig.progress.calls if reads else None,
        "verifications": list(world.verifier.requests),
    }


def identities_so_far(pop: Population) -> int:
    """How many transactions the database has recorded (only the in-memory reference records them: PostgreSQL enforces instead)."""
    return len(getattr(pop.rig.world.db, "identities", ()))


def scopes_opened(pop: Population, since: int) -> list[tuple[Any, str]]:
    """The identities of the transactions begun since `since` (read before a snapshot, which begins some of its own)."""
    return list(getattr(pop.rig.world.db, "identities", ())[since:])


def assert_only_household_a_was_touched(pop: Population, opened: list[tuple[Any, str]]) -> None:
    """Every transaction that the portal opened for guardian A named A's guardian id or one of A's learners, as the application's role."""
    for scope, role in opened:
        assert role == APP_ROLE  # the portal never reads across learners: the cross-learner roles are the jobs'
        if isinstance(scope, GuardianScope):
            assert scope.guardian_id == pop.a.scope.guardian_id and scope.learner_ids <= set(pop.a_learners)
        else:
            assert isinstance(scope, LearnerScope) and scope.learner_id in pop.a_learners


def assert_only_the_learner_was_touched(opened: list[tuple[Any, str]], learner_id: str) -> None:
    """Every transaction that the portal opened for a learner's own session named that learner and nobody else."""
    for scope, role in opened:
        assert role == APP_ROLE
        assert isinstance(scope, LearnerScope) and scope.learner_id == learner_id


def canaries_of_others(pop: Population, who: str) -> list[str]:
    """What identifies another account: the nicknames, the contacts, the guardian's id and the learners' ids."""
    canaries: dict[str, list[str]] = {
        "a": [*A_NICKNAMES, "alpha" + CONTACT_DOMAIN, pop.a.scope.guardian_id, *pop.a_learners],
        "b": [*B_NICKNAMES, "beta" + CONTACT_DOMAIN, pop.b.scope.guardian_id, *pop.b_learners, "lesson-1"],
        "c": [C_NICKNAME, "gamma" + CONTACT_DOMAIN, pop.c.learner_id],
        "d": [D_NICKNAME, "delta" + CONTACT_DOMAIN, pop.d.learner_id],
    }
    return [canary for key, found in canaries.items() if key != who for canary in found]


# --- the routes are the ones this file knows ----------------------------------------------------------------------------------------------


def test_every_route_of_the_application_is_classified_here_so_that_a_new_one_cannot_escape_the_isolation_tests() -> None:
    pop = population()
    classes = [set(LEARNER_ROUTES), set(SELF_ROUTES), HOUSEHOLD_ROUTES, SESSION_ROUTES, PUBLIC_ROUTES]
    assert application_routes(pop) == set().union(*classes)
    assert sum(len(found) for found in classes) == len(set().union(*classes))  # each route in one class only


def test_no_route_starts_a_lesson_and_no_route_takes_a_learner_id_anywhere_but_the_path_of_a_guardians_learner() -> None:
    pop = population()
    assert not any(path.endswith("/lesson") and method != "DELETE" for method, path in application_routes(pop))  # FAM-D38: a learner starts theirs
    for _method, template in LEARNER_ROUTES:
        assert template.count("{learner_id}") == 1 and template.startswith("/api/learners/{learner_id}")
    assert not any("{" in template for _method, template in SELF_ROUTES)  # a learner's own session names no id


# --- a guardian of another household, or an adult -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), sorted(LEARNER_ROUTES))
@pytest.mark.parametrize("which", [0, 1, 2])
def test_a_guardian_gets_the_answer_for_an_unknown_learner_for_the_minors_of_another_household_and_for_an_adult_by_any_route_and_changes_nothing(
        method: str, template: str, which: int) -> None:
    pop = population()
    target = [*pop.b_learners, pop.d.learner_id][which]
    body = LEARNER_ROUTES[(method, template)](pop)  # made by B's own guardian, before anything is measured
    before, opened = snapshot(pop, "a"), identities_so_far(pop)
    stranger = call(pop.a, method, at(template, target), body)
    nobody = call(pop.a, method, at(template, UNKNOWN), body)
    assert (stranger.status_code, stranger.json()) == (404, {"error": "not_found"})
    assert (stranger.status_code, stranger.json()) == (nobody.status_code, nobody.json())  # not a 403: that would say the learner exists
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "a") == before
    assert_only_household_a_was_touched(pop, used)
    for canary in canaries_of_others(pop, "a"):
        assert canary not in stranger.text and canary not in str(dict(stranger.headers)), canary


@pytest.mark.parametrize(("method", "template"), sorted(LEARNER_ROUTES))
def test_the_same_request_by_the_learners_own_guardian_is_not_a_refusal_of_this_kind(method: str, template: str) -> None:
    """The control: the bodies are valid, so a 404 above is about whose learner it is and not about the request."""
    pop = population()
    answer = call(pop.b, method, at(template, pop.b_learners[1]), LEARNER_ROUTES[(method, template)](pop))
    assert answer.status_code not in (401, 403, 404) and answer.status_code < 500, (method, template, answer.text)


def test_an_id_that_is_not_the_shape_of_an_id_is_not_found_either_and_nothing_is_read() -> None:
    pop = population()
    reads = pop.rig.progress.calls
    for bad in ("a b", "x" * 101, "é", "..", "a/b", "%2e%2e"):
        answer = pop.a.get(f"/api/learners/{bad}/progress")
        assert answer.status_code == 404 and answer.json() == {"error": "not_found"}
    assert pop.rig.progress.calls == reads


def test_the_progress_of_another_learner_is_never_even_asked_for() -> None:
    pop = population()
    reads = pop.rig.progress.calls
    assert pop.a.get(f"/api/learners/{pop.b_learners[0]}/progress").status_code == 404
    assert pop.a.get(f"/api/learners/{pop.d.learner_id}/progress").status_code == 404
    assert pop.rig.progress.calls == reads  # the scope refused it before the report service was called


def test_an_invitation_is_made_for_a_guardians_own_minor_and_for_no_other_learner() -> None:
    pop = population()
    mine = pop.b.post(f"/api/learners/{pop.b_learners[1]}/invitation")
    assert mine.status_code == 200 and set(mine.json()["invitation"]) == {"code", "expires_in_s"}
    for target in (pop.b_learners[0], pop.d.learner_id, UNKNOWN):
        answer = pop.a.post(f"/api/learners/{target}/invitation")
        assert (answer.status_code, answer.json()) == (404, {"error": "not_found"}) and "code" not in answer.text
    stranger = pop.rig.minor(pop.b, pop.b_learners[1])  # the code works for the learner it was made for
    assert stranger.get("/api/self").json()["profile"]["nickname"] == B_NICKNAMES[1]


def test_whatever_is_sent_the_answer_for_a_learner_of_another_account_is_the_answer_for_an_unknown_one_and_nothing_of_it_changes() -> None:
    pop = population()
    keys = sorted(LEARNER_ROUTES)
    targets = [*pop.b_learners, pop.d.learner_id]
    leaves = st.none() | st.booleans() | st.integers(min_value=-10**12, max_value=10**12) | st.text(max_size=30)
    bodies = st.recursive(leaves, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=12), inner, max_size=4), max_leaves=10)
    valid = st.sampled_from([LEARNER_ROUTES[key](pop) for key in keys])  # what B's own guardian could send, made before anything is measured
    before = snapshot(pop, "a")
    opened = identities_so_far(pop)

    @given(key=st.sampled_from(keys), target=st.sampled_from(targets), body=st.one_of(bodies, valid))
    @settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    def check(key: tuple[str, str], target: str, body: Any) -> None:
        method, template = key
        stranger = call(pop.a, method, at(template, target), body)
        control = call(pop.a, method, at(template, UNKNOWN), body)
        assert (stranger.status_code, stranger.json()) == (control.status_code, control.json())
        assert stranger.status_code in (404, 422)
        assert "Qxb" not in stranger.text and "Qxd" not in stranger.text and pop.b.scope.guardian_id not in stranger.text

    check()
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "a") == before
    assert_only_household_a_was_touched(pop, used)


# --- an adult's own session: it names nobody ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), sorted(SELF_ROUTES))
def test_an_adults_own_routes_act_on_the_adult_and_touch_nothing_of_any_other_account(method: str, template: str) -> None:
    pop = population()
    body = SELF_ROUTES[(method, template)](pop)
    before, opened = snapshot(pop, "c", reads=False), identities_so_far(pop)
    answer = call(pop.c, method, template, body)
    assert answer.status_code not in (401, 403, 404) and answer.status_code < 500, (method, template, answer.text)  # the control: a valid request
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "c", reads=False) == before
    assert_only_the_learner_was_touched(used, pop.c.learner_id)
    for canary in canaries_of_others(pop, "c"):
        assert canary not in answer.text and canary not in str(dict(answer.headers)), canary


@pytest.mark.parametrize(("method", "template"), sorted(key for key in SELF_ROUTES if key[0] in ("POST", "PUT", "PATCH") and not key[1].endswith("/deletion")))
@pytest.mark.parametrize("claim", ["learner_id", "guardian_id", "party", "by", "scope"])
def test_a_body_that_names_another_learner_or_party_is_refused_and_nothing_changes(method: str, template: str, claim: str) -> None:
    pop = population()
    body = SELF_ROUTES[(method, template)](pop)  # the routes that take a body: the others take nothing from it
    before, opened = snapshot(pop, "c", reads=False), identities_so_far(pop)
    forged = {**body, claim: pop.d.learner_id}
    answer = call(pop.c, method, template, forged)
    used = scopes_opened(pop, opened)
    assert (answer.status_code, answer.json()["error"]) == (422, "invalid_request")  # closed bodies: no field says who acts (FAM-D35)
    assert snapshot(pop, "c", reads=False) == before and pop.d.learner_id not in answer.text
    assert_only_the_learner_was_touched(used, pop.c.learner_id)


@pytest.mark.parametrize("path", ["/api/self", "/api/self/progress", "/api/self/consent"])
def test_a_query_that_names_another_learner_changes_nothing_about_whose_data_is_read(path: str) -> None:
    pop = population()
    answer = pop.c.get(f"{path}?learner_id={pop.d.learner_id}")
    assert answer.status_code == 200 and D_NICKNAME not in answer.text and pop.d.learner_id not in answer.text
    if path == "/api/self":
        assert answer.json()["profile"]["nickname"] == C_NICKNAME


def test_whatever_is_sent_by_an_adult_to_their_own_routes_touches_nothing_of_another_account() -> None:
    pop = population()
    keys = sorted(key for key in SELF_ROUTES if key != ("POST", "/api/self/deletion/confirm"))  # the adult stays: this is about the others
    leaves = st.none() | st.booleans() | st.integers(min_value=-10**12, max_value=10**12) | st.text(max_size=30)
    bodies = st.recursive(leaves, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=12), inner, max_size=4), max_leaves=10)
    named = st.builds(lambda d, g: {"learner_id": d, "guardian_id": g}, st.just(pop.d.learner_id), st.just(pop.b.scope.guardian_id))
    valid = st.sampled_from([SELF_ROUTES[key](pop) for key in keys])
    before, opened = snapshot(pop, "c", reads=False), identities_so_far(pop)

    @given(key=st.sampled_from(keys), body=st.one_of(bodies, valid, named))
    @settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    def check(key: tuple[str, str], body: Any) -> None:
        method, template = key
        answer = call(pop.c, method, template, body)
        assert answer.status_code < 500
        for canary in canaries_of_others(pop, "c"):
            assert canary not in answer.text, canary

    check()
    used = scopes_opened(pop, opened)
    assert snapshot(pop, "c", reads=False) == before
    assert_only_the_learner_was_touched(used, pop.c.learner_id)


def test_two_adults_see_their_own_account_and_their_own_report_and_nothing_of_each_other() -> None:
    pop = population()
    mine, theirs = pop.d.get("/api/self").json(), pop.c.get("/api/self").json()
    assert (mine["learner_id"], mine["profile"]["nickname"]) == (pop.d.learner_id, D_NICKNAME)
    assert (theirs["learner_id"], theirs["profile"]["nickname"]) == (pop.c.learner_id, C_NICKNAME)
    assert mine["consent"]["status"] == "granted" and theirs["consent"]["status"] == "none"
    assert pop.d.get("/api/self/progress").json()["sessions_completed"] == 2
    assert pop.c.get("/api/self/progress").json()["sessions_completed"] == 0  # D's report is D's
    for answer, other in ((mine, C_NICKNAME), (theirs, D_NICKNAME)):
        assert other not in json.dumps(answer)


# --- a cookie of one kind of person is nothing to the other --------------------------------------------------------------------------------------


GUARDIAN_ONLY = [*sorted(LEARNER_ROUTES), *sorted(HOUSEHOLD_ROUTES)]


@pytest.mark.parametrize(("method", "template"), GUARDIAN_ONLY)
def test_a_learners_cookie_is_no_session_on_a_guardians_route_and_changes_nothing(method: str, template: str) -> None:
    pop = population()
    body = LEARNER_ROUTES[(method, template)](pop) if (method, template) in LEARNER_ROUTES else None
    before = snapshot(pop, "d")
    answer = call(pop.d, method, at(template, pop.b_learners[1]), body)
    assert (answer.status_code, answer.json()) == (401, {"error": "unauthenticated"})  # an adult has no household and no guardian route
    assert snapshot(pop, "d") == before


@pytest.mark.parametrize(("method", "template"), sorted(SELF_ROUTES))
def test_a_guardians_cookie_is_no_session_on_a_learners_own_route_and_changes_nothing(method: str, template: str) -> None:
    pop = population()
    body = SELF_ROUTES[(method, template)](pop)
    before = snapshot(pop, "a")
    answer = call(pop.a, method, template, body)
    assert (answer.status_code, answer.json()) == (401, {"error": "unauthenticated"})
    assert snapshot(pop, "a") == before


def test_a_cookie_is_good_only_on_the_routes_of_its_own_kind_wherever_it_is_carried() -> None:
    pop = population()
    guardian_cookie, learner_cookie = pop.a.client.cookies.get(SESSION_COOKIE), pop.c.client.cookies.get(SESSION_COOKIE)
    pop.c.client.cookies.set(SESSION_COOKIE, guardian_cookie, domain="portal.example.test")  # a guardian's cookie in an adult's browser
    assert pop.c.get("/api/self").status_code == 401 and pop.c.get("/api/self/progress").status_code == 401
    assert pop.c.get("/api/me").json()["role"] == "guardian" and C_NICKNAME not in pop.c.get("/api/me").text  # it is the guardian's session, still
    pop.a.client.cookies.set(SESSION_COOKIE, learner_cookie, domain="portal.example.test")  # an adult's cookie in a guardian's browser
    assert pop.a.get("/api/learners").status_code == 401 and pop.a.get(f"/api/learners/{pop.a_learners[0]}").status_code == 401
    assert pop.a.get("/api/me").json()["role"] == "adult" and pop.a.get("/api/me").json()["learner_id"] == pop.c.learner_id


# --- a minor's own screen only reads --------------------------------------------------------------------------------------------------------------


def test_a_minor_reads_their_own_nickname_and_progress_and_nothing_of_the_household() -> None:
    pop = population()
    first, second = pop.b_learners
    minor = pop.rig.minor(pop.b, first)
    me = minor.get("/api/self")
    assert me.status_code == 200 and me.json() == {"learner_id": first, "role": "minor", "profile": {"nickname": B_NICKNAMES[0], "band": "minor"}}
    progress = minor.get("/api/self/progress")
    assert progress.status_code == 200 and progress.json()["sessions_completed"] == 2
    for canary in (B_NICKNAMES[1], second, pop.b.scope.guardian_id, "beta" + CONTACT_DOMAIN, "event-b"):
        assert canary not in me.text + progress.text, canary
    account = minor.get("/api/me").json()
    assert account["role"] == "minor" and account["learner_id"] == first and "limit_minutes" not in account["options"]


@pytest.mark.parametrize(("method", "template"), sorted(key for key in SELF_ROUTES if key not in {("GET", "/api/self"), ("GET", "/api/self/progress")}))
def test_a_minors_own_session_is_refused_every_route_of_an_account_holder_and_changes_nothing(method: str, template: str) -> None:
    pop = population()
    minor = pop.rig.minor(pop.b, pop.b_learners[0])
    body = SELF_ROUTES[(method, template)](pop)
    before = {"gate": pop.rig.world.gate(pop.b_learners[0]), "records": pop.rig.world.records(pop.b_learners[0]),
              "profile": pop.rig.profile(pop.b_learners[0]), "outbox": pop.rig.world.outbox.pending()}
    answer = call(minor, method, template, body)
    assert (answer.status_code, answer.json()) == (403, {"error": "refused", "detail": "not_allowed"})  # FAM-D38: the guardian decides, the minor reads
    after = {"gate": pop.rig.world.gate(pop.b_learners[0]), "records": pop.rig.world.records(pop.b_learners[0]),
             "profile": pop.rig.profile(pop.b_learners[0]), "outbox": pop.rig.world.outbox.pending()}
    assert after == before


def test_a_minors_session_ends_a_lesson_by_no_route_the_guardian_stops_it_and_a_stranger_cannot() -> None:
    pop = population()
    first = pop.b_learners[0]  # the lesson of B's first minor is running
    minor = pop.rig.minor(pop.b, first)
    assert minor.delete(f"/api/learners/{first}/lesson").status_code == 401  # a learner's cookie is no guardian's
    assert pop.a.delete(f"/api/learners/{first}/lesson").status_code == 404
    assert pop.rig.tutoring.closed == []
    stopped = pop.b.delete(f"/api/learners/{first}/lesson")
    assert stopped.status_code == 200 and stopped.json() == {"lesson": {"running": False}}
    assert [reason for _, _, reason in pop.rig.tutoring.closed] == ["GuardianStopped"]


def test_there_is_no_route_that_starts_a_lesson_whoever_asks() -> None:
    pop = population()
    for who, path in ((pop.b, f"/api/learners/{pop.b_learners[1]}/lesson"), (pop.d, "/api/self/lesson"), (pop.c, "/api/self/lessons")):
        answer = who.post(path)
        assert answer.status_code in (404, 405)
    assert pop.rig.tutoring.started == [(pop.b_learners[0], "lesson-1")]  # only the one that the population itself started, as a learner would


# --- a guardian's own household -----------------------------------------------------------------------------------------------------------


def test_the_account_and_the_list_show_the_guardians_own_learners_and_no_ones_else() -> None:
    pop = population()
    me = pop.a.get("/api/me")
    listed = pop.a.get("/api/learners")
    assert me.json()["role"] == "guardian" and me.json()["learner_ids"] == pop.a_learners
    assert [c["learner_id"] for c in listed.json()["learners"]] == pop.a_learners
    assert sorted(c["profile"]["nickname"] for c in listed.json()["learners"]) == sorted(A_NICKNAMES)
    for canary in canaries_of_others(pop, "a"):
        assert canary not in me.text + listed.text, canary


def test_a_minor_created_by_one_guardian_is_in_that_household_and_in_no_other() -> None:
    pop = population()
    before = snapshot(pop, "a")
    made = pop.a.post("/api/learners", json={"nickname": "Qxa-three", "age_band": "minor", "jurisdiction": "US", "time_zone": "UTC"})
    assert made.status_code == 201
    created = made.json()["learner_id"]
    assert created in pop.a.get("/api/me").json()["learner_ids"] and created not in pop.b.get("/api/me").json()["learner_ids"]
    assert all("Qxa" not in c["profile"]["nickname"] for c in pop.b.get("/api/learners").json()["learners"])
    assert snapshot(pop, "a") == before


def test_each_account_holder_sees_the_state_of_their_own_learners_through_their_own_session() -> None:
    pop = population()
    first, second = pop.b_learners
    assert pop.b.get(f"/api/learners/{first}").json()["lesson"] == {"running": True}
    assert pop.b.get(f"/api/learners/{second}").json()["safety"] == {"pending": ["event-b"]}
    for learner in pop.a_learners:
        view = pop.a.get(f"/api/learners/{learner}").json()
        assert view["lesson"] == {"running": False} and view["safety"] == {"pending": []} and view["consent"]["status"] == "none"
    assert pop.d.get("/api/self").json()["consent"]["status"] == "granted" and pop.c.get("/api/self").json()["consent"]["status"] == "none"


def forged(token: str, key: str, subject: str) -> str:
    body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload[key] = subject
    renamed = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).rstrip(b"=").decode()
    return f"{renamed}.{signature}"


@pytest.mark.parametrize("path_of", [lambda pop: "/api/me", lambda pop: "/api/learners", lambda pop: "/api/texts",
                                     lambda pop: f"/api/learners/{pop.b_learners[0]}", lambda pop: f"/api/learners/{pop.b_learners[0]}/progress"])
def test_a_guardians_cookie_that_was_changed_to_name_another_guardian_is_no_session(path_of: Callable[[Population], str]) -> None:
    pop = population()
    pop.a.client.cookies.set(SESSION_COOKIE, forged(pop.a.client.cookies.get(SESSION_COOKIE), "g", pop.b.scope.guardian_id),
                             domain="portal.example.test")
    answer = pop.a.get(path_of(pop))
    if path_of(pop) == "/api/texts":
        assert answer.status_code == 200  # the texts are public
    else:
        assert answer.status_code == 401 and answer.json() == {"error": "unauthenticated"}
    changing = pop.a.post("/api/learners", json={"nickname": "x", "age_band": "minor", "jurisdiction": "US", "time_zone": "UTC"})
    assert changing.status_code == 403  # the token that goes with the session does not fit this cookie either


@pytest.mark.parametrize("path", ["/api/me", "/api/self", "/api/self/consent", "/api/self/progress"])
def test_a_learners_cookie_that_was_changed_to_name_another_learner_is_no_session(path: str) -> None:
    pop = population()
    pop.c.client.cookies.set(SESSION_COOKIE, forged(pop.c.client.cookies.get(SESSION_COOKIE), "l", pop.d.learner_id), domain="portal.example.test")
    answer = pop.c.get(path)
    assert answer.status_code == 401 and answer.json() == {"error": "unauthenticated"}
    assert D_NICKNAME not in answer.text


# --- no nickname, no contact and no identifier where it should not be ---------------------------------------------------------------------------


def test_no_response_and_no_log_line_holds_a_nickname_or_a_contact_except_where_the_account_holders_own_learners_profile_is_returned(
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    pop = population()
    g = pop.a
    first = pop.a_learners[0]
    pop.rig.world.command(first, SetSafetyBlock("event-a"))
    pop.rig.progress.set(first, **week_of_progress())
    names = (*A_NICKNAMES, "Qxa-renamed", "Qxa-three")  # the nicknames of the household: only a profile or the guardian's report may carry them
    typed = ("Qxa-wrong", "Qxa-bad")  # what a guardian typed and was refused for: never answered back
    secrets_of_the_family = ("form-synthetic-1", "Qxa-form", "alpha" + CONTACT_DOMAIN, g.scope.guardian_id)  # nowhere
    seen: list[tuple[str, str, str]] = []  # (route, text, headers)

    def exchange(method: str, template: str, body: Any = None, learner: str = first) -> None:
        answer = call(g, method, at(template, learner), body)
        seen.append((f"{method} {template}", answer.text, str(dict(answer.headers))))
        assert answer.status_code < 500, (method, template, answer.text)

    exchange("GET", "/api/me")
    exchange("GET", "/api/texts")
    exchange("GET", "/api/session/options")
    exchange("GET", "/api/learners")
    exchange("GET", "/api/learners/{learner_id}")
    exchange("PATCH", "/api/learners/{learner_id}", {"nickname": "Qxa-renamed", "time_zone": "America/Los_Angeles"})
    exchange("POST", "/api/learners", {"nickname": "Qxa-three", "age_band": "minor", "jurisdiction": "US", "time_zone": "UTC"})
    exchange("POST", "/api/learners/{learner_id}/invitation")
    exchange("GET", "/api/learners/{learner_id}/consent")
    exchange("POST", "/api/learners/{learner_id}/consent", consent_body(g, f"/api/learners/{first}"))
    exchange("PUT", "/api/learners/{learner_id}/consent", consent_body(g, f"/api/learners/{first}", ("core", "audio")))
    exchange("PUT", "/api/learners/{learner_id}/limit", {"minutes": 25})
    exchange("POST", "/api/learners/{learner_id}/safety/acknowledgement", {"cause": "event-a"})
    exchange("DELETE", "/api/learners/{learner_id}/lesson")  # refused: none is running
    exchange("GET", "/api/learners/{learner_id}/progress")
    exchange("DELETE", "/api/learners/{learner_id}/consent")
    exchange("DELETE", "/api/learners/{learner_id}/consent")  # refused: none is granted
    exchange("POST", "/api/learners/{learner_id}/consent", consent_body(g, f"/api/learners/{first}", evidence="Qxa-form"))  # refused: not verified
    challenge = call(g, "POST", f"/api/learners/{first}/deletion").json()["deletion"]["challenge"]
    exchange("POST", "/api/learners/{learner_id}/deletion/confirm", {"challenge": challenge, "typed": "Qxa-wrong"})
    exchange("POST", "/api/learners/{learner_id}/deletion/confirm", {"challenge": challenge, "typed": "Qxa-renamed"})
    exchange("GET", "/api/learners/{learner_id}")  # after the deletion
    exchange("GET", "/api/learners/{learner_id}", learner=UNKNOWN)
    exchange("POST", "/api/learners", {"nickname": "Qxa-bad@x.test", "age_band": "minor", "jurisdiction": "US", "time_zone": "UTC"})  # a contact detail
    exchange("DELETE", "/api/session")

    with_the_profile = {"GET /api/learners", "POST /api/learners", "GET /api/learners/{learner_id}", "PATCH /api/learners/{learner_id}",
                        "GET /api/learners/{learner_id}/progress"}  # the guardian's report is titled with the learner's name
    for route, text, headers in seen:
        for forbidden in (*names, *typed, *secrets_of_the_family):
            assert forbidden not in headers, (route, forbidden)
        for forbidden in (*typed, *secrets_of_the_family):
            assert forbidden not in text, (route, forbidden)
        if route not in with_the_profile:
            assert not any(name in text for name in names), route
    assert any("Qxa-renamed" in text for route, text, _ in seen if route == "PATCH /api/learners/{learner_id}")  # and it is there where it should be
    assert any("Qxa-one" in text for route, text, _ in seen if route == "GET /api/learners")
    for route, text, _ in seen:
        if route == "GET /api/learners/{learner_id}/progress":
            assert "Qxa-two" not in text  # the report names its own learner and not the sibling

    server_side = [r for r in (*pop.rig.records, *caplog.records) if r.name.startswith("socratic_ai_tutor")]  # the client's own log is the test's
    lines = [r.getMessage() for r in server_side]
    assert any(line.startswith("portal.request ") for line in lines)
    for line in lines:
        for forbidden in (*names, *typed, *secrets_of_the_family, *pop.a_learners, *pop.b_learners, "Qxb", "Qxc", "Qxd", pop.b.scope.guardian_id):
            assert forbidden not in line, (forbidden, line)
    assert all(record.exc_info is None for record in server_side)


def test_no_response_and_no_log_line_holds_an_adults_contact_or_another_adults_nickname(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    pop = population()
    c = pop.c
    seen: list[tuple[str, str, str]] = []

    def exchange(method: str, path: str, body: Any = None) -> None:
        answer = call(c, method, path, body)
        seen.append((f"{method} {path}", answer.text, str(dict(answer.headers))))
        assert answer.status_code < 500, (method, path, answer.text)

    exchange("GET", "/api/me")
    exchange("GET", "/api/self")
    exchange("PATCH", "/api/self", {"nickname": "Qxc-renamed", "channel": "email", "contact": "gamma-new" + CONTACT_DOMAIN})
    exchange("GET", "/api/self/consent")
    exchange("POST", "/api/self/consent", consent_body(c, "/api/self"))
    exchange("PUT", "/api/self/limit", {"minutes": 90})
    exchange("GET", "/api/self/progress")
    exchange("DELETE", "/api/self/consent")
    exchange("POST", "/api/self/consent", consent_body(c, "/api/self", evidence="Qxc-form"))
    challenge = call(c, "POST", "/api/self/deletion").json()["deletion"]["challenge"]
    exchange("POST", "/api/self/deletion/confirm", {"challenge": challenge, "typed": "Qxc-wrong"})
    exchange("DELETE", "/api/session")

    own = {"GET /api/self", "PATCH /api/self"}  # the adult's own profile, with their own contact, to the adult
    for route, text, headers in seen:
        for forbidden in (C_NICKNAME, "Qxc-renamed", "Qxc-wrong", "Qxc-form", "gamma" + CONTACT_DOMAIN, "gamma-new" + CONTACT_DOMAIN):
            assert forbidden not in headers, (route, forbidden)
        for forbidden in ("Qxc-wrong", "Qxc-form", *canaries_of_others(pop, "c")):
            assert forbidden not in text, (route, forbidden)
        if route not in own:
            assert not any(word in text for word in (C_NICKNAME, "Qxc-renamed", "gamma" + CONTACT_DOMAIN, "gamma-new" + CONTACT_DOMAIN)), route
    assert any("Qxc-renamed" in text and "gamma-new" + CONTACT_DOMAIN in text for route, text, _ in seen if route == "PATCH /api/self")

    server_side = [r for r in (*pop.rig.records, *caplog.records) if r.name.startswith("socratic_ai_tutor")]  # the client's own log is the test's
    for line in (r.getMessage() for r in server_side):
        for forbidden in (C_NICKNAME, "Qxc-renamed", "Qxc-wrong", "Qxc-form", "gamma" + CONTACT_DOMAIN, "gamma-new" + CONTACT_DOMAIN, pop.c.learner_id,
                          *canaries_of_others(pop, "c")):
            assert forbidden not in line, (forbidden, line)
    assert all(record.exc_info is None for record in server_side)


def test_a_log_line_is_the_method_the_route_template_the_status_and_the_time_and_nothing_else() -> None:
    pop = population()
    pop.a.get(f"/api/learners/{pop.a_learners[0]}?x=Qxa-query")
    pop.a.post(f"/api/learners/{pop.b_learners[0]}/invitation")
    pop.c.get("/api/self?x=Qxc-query")
    pop.rig.records.clear()
    pop.a.get(f"/api/learners/{pop.a_learners[0]}?x=Qxa-query")
    pop.a.post(f"/api/learners/{pop.b_learners[0]}/invitation")
    pop.c.get("/api/self?x=Qxc-query")
    pop.a.get("/api/does/not/exist")
    messages = [r.getMessage() for r in pop.rig.records]
    assert [m.rsplit(" ms=", 1)[0] for m in messages] == [
        "portal.request method=GET route=/api/learners/{learner_id} status=200",
        "portal.request method=POST route=/api/learners/{learner_id}/invitation status=404",
        "portal.request method=GET route=/api/self status=200",
        "portal.request method=GET route=unmatched status=404",
    ]
    assert all(m.rsplit(" ms=", 1)[1].isdigit() for m in messages)
    assert pop.rig.app.state.metrics.count("GET", "/api/learners/{learner_id}", 200) == 2
    assert pop.rig.app.state.metrics.count("GET", "/api/self", 200) == 2


# --- the acknowledgement names who gave it ---------------------------------------------------------------------------------------------------------


def test_the_acknowledgement_that_a_guardian_gives_names_the_guardian_who_gave_it_and_no_other() -> None:
    pop = population()
    second = pop.b_learners[1]
    assert pop.a.post(f"/api/learners/{second}/safety/acknowledgement", json={"cause": "event-b"}).status_code == 404
    assert [m for m in pop.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK] == []
    assert pop.b.post(f"/api/learners/{second}/safety/acknowledgement", json={"cause": "event-b"}).status_code == 200
    (message,) = [m for m in pop.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK]
    assert (message.payload.party_id, message.payload.party_kind, message.payload.learner_id) == (pop.b.scope.guardian_id, PARTY_GUARDIAN, second)
    assert message.payload.guardian_id == pop.b.scope.guardian_id


def test_the_acknowledgement_that_an_adult_gives_names_the_adult_as_the_party_and_nobody_else_can_give_it() -> None:
    pop = population()
    pop.rig.world.command(pop.d.learner_id, SetSafetyBlock("event-d"))
    assert pop.a.post(f"/api/learners/{pop.d.learner_id}/safety/acknowledgement", json={"cause": "event-d"}).status_code == 404
    assert pop.c.post("/api/self/safety/acknowledgement", json={"cause": "event-d"}).status_code in (404, 409, 422)  # C's own gate has no such block
    assert [m for m in pop.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK] == []
    assert pop.d.post("/api/self/safety/acknowledgement", json={"cause": "event-d"}).status_code == 200
    (message,) = [m for m in pop.rig.world.outbox.pending() if m.topic == TOPIC_SAFETY_ACK]
    assert (message.payload.party_id, message.payload.party_kind, message.payload.learner_id) == (pop.d.learner_id, PARTY_SELF, pop.d.learner_id)
    assert message.payload.guardian_id == ""  # no guardian acknowledged it
