"""The gateway serves the built talk screen (006-voice T035, VOX-D18): the files, and the headers that make the page keep
its promises. The page may talk only to its own origin, may use the microphone and never the camera, may run no script
it did not ship, and may be cached only where it holds nothing of the learner's.

The site under test is a small one built in a temporary directory; the real build is served by the end-to-end test
(`tests/e2e/test_talk_screen.py`).
"""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from socratic_ai_tutor.voice.adapters.fastapi_gateway import (
    CONTENT_SECURITY_POLICY,
    PERMISSIONS_POLICY,
    create_app,
)
from tests.integration.voice.gateway_rig import make_rig

HELLO = json.dumps({"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"})
INDEX = '<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body><div id="root"></div><script type="module" src="/assets/app-abc123.js"></script></body></html>'


@pytest.fixture()
def site(tmp_path: Path) -> Path:
    root = tmp_path / "site"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(INDEX, encoding="utf-8")
    (root / "assets" / "app-abc123.js").write_text("export const a = 1;\n", encoding="utf-8")
    (root / "assets" / "app-abc123.css").write_text("body{margin:0}\n", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the site", encoding="utf-8")
    return root


def client_for(site_dir: Path | None, **options: object) -> TestClient:
    return TestClient(create_app(make_rig().hub, site_dir, **options))  # type: ignore[arg-type]


def directives(policy: str) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        assert name not in parsed, f"{name} is given twice"
        parsed[name] = sources
    return parsed


# --- the page ------------------------------------------------------------------------------------------------------------


def test_the_index_is_served_at_the_root_and_at_its_own_name(site: Path) -> None:
    with client_for(site) as client:
        for path in ("/", "/index.html"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/html")
            assert response.text == INDEX


def test_the_index_is_never_cached_and_carries_the_policy_of_the_page(site: Path) -> None:
    with client_for(site) as client:
        headers = client.get("/").headers
    assert headers["cache-control"] == "no-store"
    assert headers["permissions-policy"] == "microphone=(self), camera=()"
    assert headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert PERMISSIONS_POLICY == "microphone=(self), camera=()"


def test_the_policy_lets_the_page_run_only_its_own_files_and_talk_only_to_its_own_origin() -> None:
    policy = directives(CONTENT_SECURITY_POLICY)
    assert policy["default-src"] == ["'none'"]
    assert policy["script-src"] == ["'self'"]  # no inline script, no eval, no other origin
    assert policy["style-src"] == ["'self'"]
    assert policy["img-src"] == ["'self'"]
    assert policy["connect-src"] == ["'self'"]  # the one WebSocket, to the gateway that served the page
    assert policy["worker-src"] == ["'self'"]  # the capture worklet is a file of the page
    assert policy["base-uri"] == ["'none'"]
    assert policy["form-action"] == ["'none'"]
    assert policy["frame-ancestors"] == ["'none'"]  # nobody frames the learner's screen
    assert policy["object-src"] == ["'none'"]
    for sources in policy.values():
        assert set(sources) <= {"'self'", "'none'"}, "an origin, a wildcard or an unsafe keyword has crept into the policy"
    for forbidden in ("unsafe-inline", "unsafe-eval", "unsafe-hashes", "data:", "blob:", "http:", "https:", "ws:", "wss:", "*"):
        assert forbidden not in CONTENT_SECURITY_POLICY


def test_the_policy_allows_the_microphone_to_the_page_and_the_camera_to_nobody() -> None:
    assert PERMISSIONS_POLICY == "microphone=(self), camera=()"
    assert "camera=(self)" not in PERMISSIONS_POLICY  # the vision gate is closed (specs/010-vision)


def test_a_conditional_request_gets_a_304_that_keeps_the_headers(site: Path) -> None:
    with client_for(site) as client:
        first = client.get("/")
        second = client.get("/", headers={"if-none-match": first.headers["etag"]})
    assert second.status_code == 304
    assert second.headers["cache-control"] == "no-store"
    assert second.headers["content-security-policy"] == CONTENT_SECURITY_POLICY


def test_head_is_answered_like_get_without_the_body(site: Path) -> None:
    with client_for(site) as client:
        response = client.head("/")
    assert response.status_code == 200 and response.content == b""
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY


# --- the other files ---------------------------------------------------------------------------------------------------------


def test_hashed_assets_are_cached_for_good_and_other_files_are_revalidated(site: Path) -> None:
    with client_for(site) as client:
        script = client.get("/assets/app-abc123.js")
        style = client.get("/assets/app-abc123.css")
        icon = client.get("/favicon.svg")
    assert script.status_code == style.status_code == icon.status_code == 200
    assert script.headers["content-type"].split(";")[0] in {"text/javascript", "application/javascript"}  # a module needs a JavaScript type
    assert style.headers["content-type"].startswith("text/css")
    assert icon.headers["content-type"].startswith("image/svg+xml")
    for hashed in (script, style):
        assert hashed.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert hashed.headers["x-content-type-options"] == "nosniff"
    assert icon.headers["cache-control"] == "no-cache"
    assert "content-security-policy" not in script.headers  # the policy belongs to the document


def test_nothing_else_is_served_and_nothing_is_listed(site: Path) -> None:
    with client_for(site) as client:
        for path in ("/nope", "/assets/", "/assets", "/assets/missing.js", "/index.htm", "/favicon.ico"):
            assert client.get(path).status_code in (404, 307), path
        assert "app-abc123" not in client.get("/assets/").text


def test_only_get_and_head_are_answered(site: Path) -> None:
    with client_for(site) as client:
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            assert client.request(method, "/").status_code == 405


def test_a_path_cannot_leave_the_site(site: Path) -> None:
    with client_for(site) as client:
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/..%2fsecret.txt", "/assets/%2e%2e/%2e%2e/secret.txt",
                     "/%2e%2e%2fsecret.txt", "http://testserver//secret.txt", "/assets/..%5c..%5csecret.txt"):  # the full URL keeps `//` a path, not a host
            response = client.get(path)
            assert response.status_code in (307, 400, 404), path
            assert "outside the site" not in response.text, path


@pytest.mark.skipif(os.name == "nt", reason="symbolic links")
def test_a_symbolic_link_is_not_followed_out_of_the_site(site: Path, tmp_path: Path) -> None:
    (site / "link.txt").symlink_to(tmp_path / "secret.txt")
    with client_for(site) as client:
        response = client.get("/link.txt")
    assert response.status_code == 404
    assert "outside the site" not in response.text


# --- the rest of the gateway is as it was --------------------------------------------------------------------------------------


def test_the_health_check_and_the_voice_endpoint_still_answer_with_the_site_mounted(site: Path) -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub, site)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert "content-security-policy" not in client.get("/healthz").headers
        with client.websocket_connect("/voice") as tablet:
            tablet.send_text(HELLO)
            assert tablet.receive_json() == {"type": "state", "state": "listening"}


def test_an_unknown_websocket_path_is_refused_with_or_without_the_site(site: Path) -> None:
    for directory in (None, site):
        with client_for(directory) as client, pytest.raises(WebSocketDisconnect), client.websocket_connect("/nope"):
            pass


def test_without_a_site_there_is_no_page(site: Path) -> None:
    with client_for(None) as client:
        response = client.get("/")
    assert response.status_code == 404
    assert "content-security-policy" not in response.headers


def test_a_site_that_is_not_a_directory_is_refused_when_the_app_is_made(tmp_path: Path) -> None:
    for missing in (tmp_path / "nowhere", tmp_path / "file.txt"):
        (tmp_path / "file.txt").write_text("x", encoding="utf-8")
        with pytest.raises(ValueError, match="^static_dir is not a directory$"):
            create_app(make_rig().hub, missing)


def test_the_site_and_the_cleanup_bound_are_both_options_of_the_app(site: Path) -> None:
    parameters = inspect.signature(create_app).parameters
    assert parameters["static_dir"].default is None
    assert parameters["static_dir"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert parameters["cleanup_timeout_s"].kind is inspect.Parameter.KEYWORD_ONLY
    with client_for(site, cleanup_timeout_s=1.0) as client:
        assert client.get("/").status_code == 200
