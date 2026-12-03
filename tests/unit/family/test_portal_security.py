"""What the parent portal's HTTP layer guarantees before any route runs: the headers of every response, the cross-site rules of every
state-changing request, the size of a body, the cookies, and an answer that never echoes what was sent (specs/004-family FAM-D21;
constitution I and VIII). The expected values are written out here as literals, so that a changed constant fails a test."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from socratic_ai_tutor.family.adapters.http_portal_security import CSRF_COOKIE, CSRF_HEADER, MAX_BODY_BYTES, SESSION_COOKIE
from tests.unit.family.portal_support import ORIGIN, OTHER_ORIGIN, SKIP_IN_MUTATION_RUNS, Guardian, PortalRig, make_rig

pytestmark = SKIP_IN_MUTATION_RUNS

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'; object-src 'none'")
HEADERS = {
    "content-security-policy": CSP,
    "permissions-policy": "microphone=(), camera=(), geolocation=()",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "strict-transport-security": "max-age=63072000; includeSubDomains",
}


@pytest.fixture()
def site(tmp_path: Path) -> Path:
    """A built portal, as far as the server can tell: its document, a hashed asset, an icon, and the talk screen's own page."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "portal.html").write_text('<!doctype html><html lang="ko"><title>t</title><div id="root"></div>', encoding="utf-8")
    (tmp_path / "index.html").write_text("<!doctype html><title>talk</title>", encoding="utf-8")
    (tmp_path / "assets" / "portal-abc123.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def rig(site: Path) -> Iterator[PortalRig]:
    yield make_rig(static_dir=site)


def browser(rig: PortalRig, persona: str = "alpha") -> Guardian:
    return rig.guardian(persona, children=1)


# --- the headers of every response ----------------------------------------------------------------------------------------------


def test_every_response_carries_the_policy_headers_whatever_it_is(rig: PortalRig) -> None:
    g = browser(rig)
    cid = g.child_ids[0]
    answers = [
        g.get("/healthz"),
        g.get("/api/me"),  # 200
        g.get("/api/children"),
        g.get("/api/children/unknown-child"),  # 404
        g.get("/api/nothing-here"),  # 404, no such route
        g.client.put("/api/me", headers=g.headers()),  # 405
        g.post("/api/children", json={"nickname": ""}),  # 422
        g.client.post("/api/children", json={}, headers={"Origin": OTHER_ORIGIN}),  # 403
        rig.guardian("beta", sign_in=False).get("/api/me"),  # 401
        g.get(f"/api/children/{cid}/progress?lang=xx"),  # 422
        g.get("/"),  # the document
        g.get("/portal.html"),
        g.get("/assets/portal-abc123.js"),
        g.get("/favicon.svg"),
        g.get("/no-such-file.js"),  # 404 from the files
        g.get("/index.html"),  # the talk screen's page is not this site's
    ]
    assert {a.status_code for a in answers} >= {200, 401, 403, 404, 405, 422}
    for answer in answers:
        for name, value in HEADERS.items():
            assert answer.headers.get(name) == value, (answer.request.method, answer.request.url.path, answer.status_code, name)


def test_every_response_is_never_stored_except_the_hashed_assets(rig: PortalRig) -> None:
    g = browser(rig)
    for path in ("/", "/portal.html", "/api/me", "/api/children", "/healthz", "/favicon.svg", "/nothing"):
        assert g.get(path).headers["cache-control"] == "no-store", path
    asset = g.get("/assets/portal-abc123.js")
    assert asset.status_code == 200 and asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    for name, value in HEADERS.items():  # the asset is cached for a year and is still served under the same policy
        assert asset.headers[name] == value


def test_the_policy_allows_no_inline_script_no_inline_style_no_eval_and_only_this_origin_to_connect() -> None:
    assert "unsafe-inline" not in CSP and "unsafe-eval" not in CSP and "data:" not in CSP and "*" not in CSP
    directives = dict(part.split(" ", 1) for part in CSP.split("; "))
    assert directives["default-src"] == "'none'" and directives["connect-src"] == "'self'" and directives["script-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'" and directives["form-action"] == "'none'" and directives["base-uri"] == "'none'"


def test_the_served_document_has_no_inline_script_and_the_site_serves_no_other_page(rig: PortalRig, site: Path) -> None:
    g = browser(rig)
    for path in ("/", "/portal.html"):
        document = g.get(path)
        assert document.status_code == 200 and document.text == (site / "portal.html").read_text(encoding="utf-8")
    for path in ("/index.html", "/other.html", "/assets/../index.html"):
        refused = g.get(path)
        assert refused.status_code == 404 and refused.json() == {"error": "not_found"}


def test_the_files_are_served_from_the_build_and_nowhere_else(rig: PortalRig, site: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("not for the portal", encoding="utf-8")
    g = browser(rig)
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt", "/assets/%2e%2e/%2e%2e/secret.txt"):
        assert "not for the portal" not in g.get(path).text, path
    assert g.get("/assets/").status_code == 404  # no listing


# --- cross-site requests: the origin, the fetch metadata, the content type and the token -----------------------------------------


STATE_CHANGING = [("post", "/api/children"), ("put", "/api/children/x/limit"), ("patch", "/api/children/x"), ("delete", "/api/session")]


@pytest.mark.parametrize(("method", "path"), STATE_CHANGING)
def test_a_state_changing_request_without_an_origin_is_refused_before_any_route_runs(rig: PortalRig, method: str, path: str) -> None:
    g = browser(rig)
    refused = getattr(g.client, method)(path, headers={CSRF_HEADER: g.csrf})
    assert refused.status_code == 403 and refused.json() == {"error": "forbidden_origin"}


@pytest.mark.parametrize("origin", [
    OTHER_ORIGIN, "null", "", "http://portal.example.test", "https://portal.example.test.evil.test", "https://evil.test/https://portal.example.test",
    "https://portal.example.test/", "https://PORTAL.example.test", "https://portal.example.test:8443", "https://portal.example.test ",
])
def test_only_the_origin_on_the_list_may_change_anything(rig: PortalRig, origin: str) -> None:
    g = browser(rig)
    refused = g.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Origin": origin, CSRF_HEADER: g.csrf})
    assert refused.status_code == 403 and refused.json() == {"error": "forbidden_origin"}


@pytest.mark.parametrize("site_of_request", ["cross-site", "same-site", "weird", ""])
def test_a_browser_that_says_the_request_came_from_another_site_is_believed(rig: PortalRig, site_of_request: str) -> None:
    g = browser(rig)
    refused = g.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Sec-Fetch-Site": site_of_request})
    assert refused.status_code == 403 and refused.json() == {"error": "forbidden_origin"}


@pytest.mark.parametrize("site_of_request", ["same-origin", "none"])
def test_a_request_the_browser_says_is_from_this_site_or_typed_by_the_person_passes_the_origin_rule(rig: PortalRig, site_of_request: str) -> None:
    g = browser(rig)
    allowed = g.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Sec-Fetch-Site": site_of_request})
    assert allowed.status_code == 201


def test_a_state_changing_request_needs_the_token_in_the_header_and_in_the_cookie_and_the_two_alike(rig: PortalRig) -> None:
    g = browser(rig)
    body = {"nickname": "x", "age_band": 5}
    refused = {"error": "csrf"}
    assert g.client.post("/api/children", json=body, headers={"Origin": ORIGIN}).json() == refused  # no header
    assert g.client.post("/api/children", json=body, headers={"Origin": ORIGIN, CSRF_HEADER: ""}).json() == refused
    assert g.client.post("/api/children", json=body, headers={"Origin": ORIGIN, CSRF_HEADER: g.csrf + "x"}).json() == refused
    assert g.client.post("/api/children", json=body, headers={"Origin": ORIGIN, CSRF_HEADER: "A" * len(g.csrf)}).json() == refused
    g.client.cookies.delete(CSRF_COOKIE)  # the header alone is not enough
    answer = g.client.post("/api/children", json=body, headers={"Origin": ORIGIN, CSRF_HEADER: g.csrf})
    assert answer.status_code == 403 and answer.json() == refused


def test_the_cookie_alone_is_not_enough_and_a_cookie_that_the_header_does_not_repeat_is_refused(rig: PortalRig) -> None:
    g = browser(rig)
    valid = g.csrf
    g.client.cookies.set(CSRF_COOKIE, "forged-by-a-sibling-site", domain="portal.example.test")
    answer = g.client.post("/api/children", json={"nickname": "x", "age_band": 5},
                           headers={"Origin": ORIGIN, CSRF_HEADER: "forged-by-a-sibling-site"})
    assert answer.status_code == 403 and answer.json() == {"error": "csrf"}  # equal in both places, and not the one made for this session
    planted = g.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Origin": ORIGIN, CSRF_HEADER: valid})
    assert planted.status_code == 403 and planted.json() == {"error": "csrf"}  # the right token in the header, a planted one in the cookie


def test_the_token_of_one_session_is_not_the_token_of_another(rig: PortalRig) -> None:
    first, second = browser(rig, "alpha"), browser(rig, "beta")
    assert first.csrf != second.csrf
    answer = first.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Origin": ORIGIN, CSRF_HEADER: second.csrf})
    assert answer.status_code == 403 and answer.json() == {"error": "csrf"}
    first.client.cookies.set(CSRF_COOKIE, second.csrf, domain="portal.example.test")  # even when the cookie is planted to match the header
    answer = first.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Origin": ORIGIN, CSRF_HEADER: second.csrf})
    assert answer.status_code == 403 and answer.json() == {"error": "csrf"}


def test_two_sign_ins_of_the_same_guardian_are_two_sessions_with_two_tokens(rig: PortalRig) -> None:
    first = browser(rig)
    second = Guardian(rig.app, "alpha", first.scope).sign_in()  # the same guardian on another device
    assert second.csrf != first.csrf
    assert first.client.cookies.get(SESSION_COOKIE) != second.client.cookies.get(SESSION_COOKIE)
    first.delete("/api/session")  # signing out of one device leaves the other's session alone
    assert first.get("/api/me").status_code == 401 and second.get("/api/me").status_code == 200


def test_a_request_without_a_session_is_not_authenticated_even_with_a_correct_token_for_nothing(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    answer = g.client.post("/api/children", json={}, headers={"Origin": ORIGIN, CSRF_HEADER: "x"})
    assert answer.status_code == 403 and answer.json() == {"error": "csrf"}  # the guards come first: no route, no service, no scope


def test_reads_need_no_token_and_no_origin(rig: PortalRig) -> None:
    g = browser(rig)
    assert g.client.get("/api/me").status_code == 200  # no header at all
    assert g.client.get("/api/children", headers={"Origin": OTHER_ORIGIN}).status_code == 200  # a read changes nothing


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x",
                                          "application/xml", "text/json", "application/jsonx", ""])
def test_a_body_that_is_not_json_is_refused(rig: PortalRig, content_type: str) -> None:
    g = browser(rig)
    headers = g.headers({"Content-Type": content_type} if content_type else None)
    refused = g.client.post("/api/children", content=b'{"nickname": "x", "age_band": 5}', headers=headers)
    assert refused.status_code == 415 and refused.json() == {"error": "unsupported_media_type"}


@pytest.mark.parametrize("content_type", ["application/json", "application/json; charset=utf-8", "Application/JSON", "application/json;charset=UTF-8"])
def test_json_in_any_of_its_usual_spellings_is_accepted(rig: PortalRig, content_type: str) -> None:
    g = browser(rig)
    answer = g.client.post("/api/children", content=b'{"nickname": "x", "age_band": 5}', headers=g.headers({"Content-Type": content_type}))
    assert answer.status_code == 201


def test_a_request_without_a_body_needs_no_content_type(rig: PortalRig) -> None:
    g = browser(rig)
    assert g.post(f"/api/children/{g.child_ids[0]}/deletion").status_code == 200  # a POST with no body at all
    assert g.client.delete("/api/session", headers=g.headers()).status_code == 200


def test_the_sign_in_needs_the_origin_and_json_but_no_token_since_there_is_no_session_yet(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    assert g.client.post("/api/session", json={"proof": "alpha"}).status_code == 403  # no origin
    assert g.client.post("/api/session", json={"proof": "alpha"}, headers={"Origin": OTHER_ORIGIN}).status_code == 403
    assert g.client.post("/api/session", content=b'{"proof": "alpha"}', headers={"Origin": ORIGIN, "Content-Type": "text/plain"}).status_code == 415
    assert g.client.post("/api/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN}).status_code == 200


def test_the_other_state_changing_routes_do_not_share_the_sign_ins_exemption(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    assert g.client.post("/api/session/", json={"proof": "alpha"}, headers={"Origin": ORIGIN}).status_code == 403  # not the exempt path
    assert g.client.delete("/api/session", headers={"Origin": ORIGIN}).status_code == 403
    assert g.client.put("/api/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN}).status_code == 403


def test_a_preflight_from_another_site_gets_no_permission_to_read_anything(rig: PortalRig) -> None:
    g = browser(rig)
    answer = g.client.options("/api/children", headers={"Origin": OTHER_ORIGIN, "Access-Control-Request-Method": "POST"})
    assert answer.status_code in (403, 405)
    assert not any(name.startswith("access-control-") for name in answer.headers)
    cross = g.client.get("/api/children", headers={"Origin": OTHER_ORIGIN})
    assert "access-control-allow-origin" not in cross.headers


def test_without_a_list_of_origins_the_origin_that_the_request_came_to_is_the_one_allowed_in_development(site: Path) -> None:
    from socratic_ai_tutor.family.adapters.http_portal import PortalConfig

    rig = make_rig(config=PortalConfig(profile="development"), static_dir=site)
    g = rig.guardian("alpha", children=0)
    assert g.post("/api/children", json={"nickname": "x", "age_band": 5}).status_code == 201  # the helper sends Origin = ORIGIN
    refused = g.client.post("/api/children", json={"nickname": "x", "age_band": 5}, headers={"Origin": OTHER_ORIGIN, CSRF_HEADER: g.csrf})
    assert refused.status_code == 403


# --- the size of a body ---------------------------------------------------------------------------------------------------------------


def padded(size: int) -> bytes:
    base = b'{"proof": "alpha"}'
    return base + b" " * (size - len(base))


def test_a_body_of_the_limit_is_read_and_one_byte_more_is_refused(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    headers = {"Origin": ORIGIN, "Content-Type": "application/json"}
    assert MAX_BODY_BYTES == 8 * 1024
    assert g.client.post("/api/session", content=padded(MAX_BODY_BYTES), headers=headers).status_code == 200
    refused = g.client.post("/api/session", content=padded(MAX_BODY_BYTES + 1), headers=headers)
    assert refused.status_code == 413 and refused.json() == {"error": "payload_too_large"}


def test_a_body_that_arrives_in_pieces_is_cut_off_at_the_limit_too(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)

    def pieces(total: int) -> Iterator[bytes]:
        sent = 0
        while sent < total:
            yield b" " * min(1000, total - sent)
            sent += 1000

    headers = {"Origin": ORIGIN, "Content-Type": "application/json"}
    refused = g.client.post("/api/session", content=pieces(100_000), headers=headers)  # chunked: no length is declared
    assert refused.status_code == 413 and refused.json() == {"error": "payload_too_large"}
    assert g.client.post("/api/session", content=padded(MAX_BODY_BYTES), headers=headers).status_code == 200  # and the next request is fine


def test_a_body_that_declares_more_than_it_may_is_refused_before_it_is_read(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    refused = g.client.post("/api/session", content=b"{}", headers={"Origin": ORIGIN, "Content-Type": "application/json",
                                                                  "Content-Length": str(10**9)})
    assert refused.status_code == 413 and refused.json() == {"error": "payload_too_large"}


def test_a_length_that_is_not_a_number_is_a_bad_request_and_nothing_more(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    refused = g.client.post("/api/session", content=b"{}", headers={"Origin": ORIGIN, "Content-Type": "application/json",
                                                                  "Content-Length": "many"})
    assert refused.status_code == 400 and refused.json() == {"error": "invalid_request"}


# --- the cookies ---------------------------------------------------------------------------------------------------------------------


def cookie_headers(response) -> dict[str, str]:
    return {line.split("=", 1)[0]: line for line in response.headers.get_list("set-cookie")}


def test_the_session_and_the_token_are_set_as_host_cookies_that_script_cannot_read_and_other_sites_cannot_send(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    answer = g.client.post("/api/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN})
    cookies = cookie_headers(answer)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE} and SESSION_COOKIE.startswith("__Host-") and CSRF_COOKIE.startswith("__Host-")
    for name, line in cookies.items():
        attributes = {part.strip().lower() for part in line.split(";")[1:]}
        assert {"httponly", "secure", "samesite=strict", "path=/"} <= attributes, name
        assert not any(a.startswith("domain=") for a in attributes), name  # a `__Host-` cookie has no domain
    assert "max-age=28800" in {part.strip().lower() for part in cookies[SESSION_COOKIE].split(";")}  # eight hours
    assert answer.json()["csrf_token"] == cookies[CSRF_COOKIE].split("=", 1)[1].split(";")[0]


def test_the_page_reads_the_token_from_the_body_and_the_cookie_value_is_never_a_session(rig: PortalRig) -> None:
    g = rig.guardian("alpha", sign_in=False)
    answer = g.client.post("/api/session", json={"proof": "alpha"}, headers={"Origin": ORIGIN})
    session_value = answer.cookies[SESSION_COOKIE]
    assert answer.json()["csrf_token"] != session_value and session_value not in answer.text
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", answer.json()["csrf_token"])  # a keyed hash, not the session


def test_me_hands_the_same_token_again_so_that_a_reload_finds_its_way_back(rig: PortalRig) -> None:
    g = browser(rig)
    assert g.get("/api/me").json()["csrf_token"] == g.csrf


def test_signing_out_ends_the_session_for_good_and_removes_both_cookies(rig: PortalRig) -> None:
    g = browser(rig)
    session = g.client.cookies.get(SESSION_COOKIE)
    answer = g.delete("/api/session")
    assert answer.status_code == 200 and answer.json() == {"signed_out": True}
    cookies = cookie_headers(answer)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}
    for line in cookies.values():
        assert re.search(r'max-age=0|expires=', line, re.IGNORECASE) and "Secure" in line and "Path=/" in line
    g.client.cookies.set(SESSION_COOKIE, session, domain="portal.example.test")  # a copy of the cookie that someone kept
    assert g.get("/api/me").status_code == 401


# --- answers that echo nothing ------------------------------------------------------------------------------------------------------


ECHO = "Zq7-echo-canary"


def test_nothing_that_was_sent_comes_back_in_an_error(rig: PortalRig) -> None:
    g = browser(rig)
    cid = g.child_ids[0]
    answers = [
        g.post("/api/children", json={"nickname": ECHO * 20, "age_band": 5}),  # too long
        g.post("/api/children", json={"nickname": ECHO, "age_band": "five"}),
        g.post("/api/children", json={"nickname": ECHO, "age_band": 5, ECHO: ECHO}),  # a field that does not exist
        g.post("/api/children", json={"nickname": ECHO, "age_band": 5, "interests": [ECHO]}),
        g.post("/api/children", content=ECHO.encode(), headers={"Content-Type": "application/json"}),  # not JSON
        g.post("/api/children", json=[ECHO]),
        g.put(f"/api/children/{cid}/limit", json={"minutes": ECHO}),
        g.put(f"/api/children/{cid}/limit", json={"minutes": 10**9}),
        g.get(f"/api/children/{ECHO}"),
        g.get(f"/api/children/{cid}/progress?lang={ECHO}"),
        g.get(f"/{ECHO}"),
        g.get(f"/api/{ECHO}"),
        g.client.post("/api/session", json={"proof": ECHO}, headers={"Origin": ORIGIN}),
        g.client.post("/api/children", json={"nickname": ECHO}, headers={"Origin": ECHO}),
        g.client.post("/api/children", json={"nickname": ECHO}, headers={"Origin": ORIGIN, CSRF_HEADER: ECHO}),
        g.post(f"/api/children/{cid}/consent", json={"scopes": [ECHO], "accepted_disclosure": [ECHO], "ai_notice_version": ECHO}),
        g.post(f"/api/children/{cid}/safety/acknowledgement", json={"cause": ECHO}),
        g.post(f"/api/children/{cid}/deletion/confirm", json={"challenge": ECHO, "typed": ECHO}),
    ]
    assert len({a.status_code for a in answers}) > 3
    for answer in answers:
        assert ECHO not in answer.text and "Zq7" not in answer.text and "echo-canary" not in answer.text, (answer.request.url.path, answer.text)
        assert "Zq7" not in str(dict(answer.headers))
        body = answer.json()
        assert set(body) <= {"error", "detail"} or answer.status_code == 200, body  # a closed shape


def test_an_error_is_a_code_and_at_most_a_detail_from_a_closed_set(rig: PortalRig) -> None:
    g = browser(rig)
    details = set()
    for body in ({"nickname": ""}, {"nickname": "a", "age_band": 9}, {"nickname": "a", "age_band": 5, "interests": ["x"]},
                 {"nickname": "a", "age_band": 5, "interests": "animals"}, {"age_band": 5}, {"nickname": "a" * 41, "age_band": 5}):
        answer = g.post("/api/children", json=body)
        assert answer.status_code == 422 and answer.json()["error"] == "invalid_request"
        details.add(answer.json().get("detail"))
    assert details <= {None, "nickname_invalid", "age_band_invalid", "age_band_not_supported", "interests_invalid", "interest_not_offered"}
    assert details - {None}  # and the screen is told which field to look at, by the name of a field that the body declares


def test_an_unexpected_failure_is_a_plain_500_that_names_nothing(site: Path) -> None:
    class Exploding:
        async def labels(self, item_ids):
            raise RuntimeError(ECHO)

    rig = make_rig(static_dir=site, wrap=lambda services: replace(services, labels=Exploding()))
    g = rig.guardian("alpha", children=1, raise_server_exceptions=False)
    answer = g.get(f"/api/children/{g.child_ids[0]}/progress")
    assert answer.status_code == 500 and answer.json() == {"error": "server_error"}
    assert ECHO not in answer.text and "Traceback" not in answer.text
    assert all(ECHO not in record.getMessage() and not record.exc_info for record in rig.records)
    assert [r.getMessage() for r in rig.records if "unhandled" in r.getMessage()] == ["portal.unhandled type=RuntimeError"]
    assert rig.app.state.metrics.unhandled == 1
    assert rig.app.state.metrics.count("GET", "/api/children/{child_id}/progress", 500) == 1
