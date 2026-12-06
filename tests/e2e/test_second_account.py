"""A second account on the same browser finds nothing of the first (specs/009-platform PLT-P2 A9, T102): headless Chromium against the real portal.

The web client keeps no learner data in the browser's storage, and the credential is a cookie that the server sets and clears (`HttpOnly`,
`__Host-`, `SameSite=Strict`). `tests/architecture/test_web_storage.py` reads the sources for the doors to the browser's storage; this test looks at what
the browser keeps after real sessions, which is what the invariant is about and what a name put together at run time would escape.

`second_account.cjs` drives one browser context and one page. The first account (the portal server's `canary` household, whose learner has a canary
nickname) signs in, opens its pages and signs out; the second account (`alpha`, an empty household) signs in on the same page, looks for what the first
had, by the screens and by the API, and signs out; a fresh page of the same context is opened. At every step the driver reports what each door to the
browser's storage holds (local and session storage, `document.cookie`, IndexedDB, the Cache API, service workers, the origin's private file system, the
history's state, the window's name) and the cookie jar's names and flags. This file judges it.

The measurement is checked first, against two stand-in pages: one that keeps nothing and one that writes to every door. A measurement that cannot see
what a leaky page keeps would pass every real scenario.

The portal server (`portal_server.py`, `004`'s) and its personas are what the scenario runs on: `canary` has one learner, `alpha` has none. The tests are
skipped when `node`, `web/node_modules` or the Playwright library is missing, or Chromium cannot be started; a portal that does not import is a failure,
not a skip. Nothing here is a real person: the households are synthetic.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DRIVER = Path(__file__).with_name("second_account.cjs")

SESSION_COOKIES = {"__Host-ark_portal_session", "__Host-ark_portal_csrf"}
NOTHING = {"local": 0, "session": 0, "cookie": "", "databases": 0, "caches": 0, "workers": 0, "files": 0, "historyState": None, "windowName": ""}
FIRST, SECOND = "canary", "alpha"  # the portal server's personas: a household with one learner, and an empty one

CLEAN_PAGE = "<!doctype html><meta charset=utf-8><title>clean</title><p>nothing is kept here</p><script>window.__done = true;</script>"
LEAKY_PAGE = """<!doctype html><meta charset=utf-8><title>leaky</title><p>this page writes to every door</p>
<script>
(async () => {
  try {
    localStorage.setItem('k', 'v');
    sessionStorage.setItem('k', 'v');
    document.cookie = 'k=v; path=/';
    window.name = 'kept';
    history.replaceState({ k: 'v' }, '');
    await new Promise((resolve, reject) => {
      const request = indexedDB.open('leaky', 1);
      request.onsuccess = () => { request.result.close(); resolve(); };
      request.onerror = () => reject(request.error);
    });
    await caches.open('leaky');
    const root = await navigator.storage.getDirectory();
    await root.getFileHandle('leaky.txt', { create: true });
    await navigator.serviceWorker.register('/sw.js');
  } catch (error) {
    window.__error = String(error);
  }
  window.__done = true;
})();
</script>"""
WORKER = "self.addEventListener('install', () => {});"
STAND_IN = {"/clean": ("text/html", CLEAN_PAGE), "/leaky": ("text/html", LEAKY_PAGE), "/sw.js": ("text/javascript", WORKER)}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        found = STAND_IN.get(self.path)
        if found is None:
            self.send_error(404)
            return
        kind, text = found
        data = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def stand_in() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _skip_unless_ready() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    if not (WEB / "node_modules").is_dir():
        pytest.skip("web/node_modules is missing: run `npm ci` in web/")
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, text=True, timeout=60)
    if probe.returncode != 0:
        pytest.skip("the Playwright library cannot be required from node (a global install, NODE_PATH)")
    return node


def run_driver(node: str, work: Path, **arguments: object) -> dict[str, Any]:
    out = work / f"report-{arguments['mode']}.json"
    done = subprocess.run([node, str(DRIVER), json.dumps({**arguments, "out": str(out)})], capture_output=True, text=True, timeout=150, cwd=ROOT)
    assert out.exists(), f"the driver gave no report (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
    report: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    failure = report["failure"]
    if failure is not None and failure["stage"] == "launch":
        pytest.skip(f"Chromium cannot be started here: {failure['message'][:160]}")
    if failure is not None:  # what the steps before it saw, without the page texts: a session that outlived its sign-out shows here
        last = list(report["steps"].items())[-3:]
        seen = {name: {key: value for key, value in step.items() if key not in ("text", "kept")} for name, step in last}
        pytest.fail(f"{failure}\nthe last steps: {json.dumps(seen)[:1500]}\ncookies: {json.dumps(report['cookies'])[:600]}\n{done.stderr[-1200:]}")
    return report


def keeps_nothing(kept: dict[str, Any]) -> bool:
    """Every door holds what it holds in a fresh browser (a door that this browser does not have, -1, holds nothing either)."""
    return all(kept[door] in (nothing, -1) for door, nothing in NOTHING.items())


# --- the measurement --------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def detector(stand_in: str, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    node = _skip_unless_ready()
    return run_driver(node, tmp_path_factory.mktemp("detector"), mode="detector", base=stand_in, paths=["/clean", "/leaky"])["pages"]


def test_the_measurement_finds_nothing_on_a_page_that_keeps_nothing(detector: dict[str, Any]) -> None:
    page = detector["/clean"]
    assert page["error"] is None and page["kept"] == NOTHING
    assert page["cookies"] == [] and page["persisted"] == {"cookies": [], "origins": []}


def test_the_measurement_sees_every_door_that_a_leaky_page_writes_to(detector: dict[str, Any]) -> None:
    page = detector["/leaky"]
    assert page["error"] is None, page["error"]
    kept = page["kept"]
    assert kept["local"] == 1 and kept["session"] == 1
    assert "k=v" in kept["cookie"]
    assert kept["databases"] >= 1 and kept["caches"] >= 1 and kept["workers"] >= 1 and kept["files"] >= 1
    assert kept["historyState"] == {"k": "v"} and kept["windowName"] == "kept"
    assert not keeps_nothing(kept)
    assert [cookie["name"] for cookie in page["cookies"]] == ["k"]
    assert page["persisted"]["cookies"] == ["k"]
    origin = page["persisted"]["origins"][0]
    assert origin["local"] == 1 and origin["indexedDB"] >= 1  # what the browser would write to disk: the export sees it too


def test_each_door_is_seen_by_itself(detector: dict[str, Any]) -> None:
    """Every door that the leaky page uses is non-empty and none is reported as missing (-1): none is measured by accident."""
    kept = detector["/leaky"]["kept"]
    assert all(kept[door] != -1 for door in NOTHING), {door: value for door, value in kept.items() if value == -1}
    assert len({door for door, nothing in NOTHING.items() if kept[door] != nothing}) == len(NOTHING)


# --- the second account ------------------------------------------------------------------------------------------------------------


@dataclass
class Scenario:
    report: dict[str, Any]
    nickname: str
    learner: str

    @property
    def steps(self) -> dict[str, Any]:
        return self.report["steps"]


@pytest.fixture(scope="module")
def scenario(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Scenario]:
    node = _skip_unless_ready()
    # the portal's own server: one that does not import is a failure here, not a skip
    from tests.e2e.portal_server import CANARY_NICKNAME, build

    work = tmp_path_factory.mktemp("second-account")
    dist = work / "client"
    built = subprocess.run([str(WEB / "node_modules" / ".bin" / "vite"), "build", "--outDir", str(dist), "--emptyOutDir"],
                           cwd=WEB, capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stdout + built.stderr  # outside web/dist: the build of the test is not left behind
    with build(dist) as server:
        report = run_driver(node, work, mode="portal", base=server.base, canaryLearner=server.canary_learner, first=FIRST, second=SECOND)
        yield Scenario(report, CANARY_NICKNAME, server.canary_learner)


def test_the_scenario_ran_to_its_end_without_a_script_error(scenario: Scenario) -> None:
    assert scenario.report["done"] is True and scenario.report["failure"] is None
    assert scenario.report["pageErrors"] == []


def test_the_first_account_saw_its_own_data_so_that_what_follows_is_not_vacuous(scenario: Scenario) -> None:
    steps = scenario.steps
    assert scenario.nickname in steps["firstHome"]["text"] and steps["firstHome"]["hasCard"] is True
    assert steps["firstLearner"]["isLearnerPage"] is True and scenario.nickname in steps["firstLearner"]["text"]
    assert steps["firstApi"]["me"]["status"] == 200
    assert steps["firstApi"]["learner"]["status"] == 200 and scenario.nickname in steps["firstApi"]["learner"]["body"]


def test_the_browser_keeps_nothing_in_any_door_at_any_step_signed_in_or_out(scenario: Scenario) -> None:
    steps = scenario.steps
    for step in ("firstHome", "firstLearner", "afterSignOut", "secondHome", "secondOpensFirstLearner", "afterSecondSignOut", "fresh"):
        assert keeps_nothing(steps[step]["kept"]), (step, steps[step]["kept"])
    assert keeps_nothing({**NOTHING, **steps["firstHome"]["kept"]}) and steps["firstHome"]["kept"]["cookie"] == ""  # the credential is not script's to read


def test_the_credential_is_a_cookie_that_the_server_sets_and_clears(scenario: Scenario) -> None:
    cookies = scenario.report["cookies"]
    for account in ("first", "second"):
        assert {cookie["name"] for cookie in cookies[account]} == SESSION_COOKIES, account
        for cookie in cookies[account]:
            assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict" and cookie["path"] == "/", (account, cookie["name"])
    assert cookies["afterSignOut"] == [] and cookies["afterSecondSignOut"] == []  # the server cleared them at each sign-out
    assert scenario.report["cookiesChanged"] == dict.fromkeys(SESSION_COOKIES, True)  # the second account's session is a new one, not the first's


def test_after_the_first_account_signs_out_the_browser_holds_no_session_and_no_page_of_it(scenario: Scenario) -> None:
    steps = scenario.steps
    for step in ("afterSignOut", "afterBack", "afterReload"):
        assert scenario.nickname.lower() not in steps[step]["text"].lower(), step
    assert steps["afterBack"]["signedOut"] is True and steps["afterReload"]["signedOut"] is True  # the back button and a reload show the sign-in
    api = steps["afterSignOut"]["api"]
    assert {name: answer["status"] for name, answer in api.items()} == {"me": 401, "learner": 401, "learners": 401}
    assert all(scenario.nickname not in answer["body"] for answer in api.values())
    persisted = scenario.report["state"]["afterFirst"]
    assert persisted["cookies"] == [] and all(origin["local"] == 0 and origin["indexedDB"] == 0 for origin in persisted["origins"])


def test_a_second_account_on_the_same_browser_finds_nothing_of_the_first(scenario: Scenario) -> None:
    steps = scenario.steps
    home = steps["secondHome"]
    assert home["noLearners"] is True and home["hasFirstCard"] is False
    for step in ("secondHome", "secondOpensFirstLearner", "afterSecondSignOut"):
        assert scenario.nickname.lower() not in steps[step]["text"].lower(), step
    opened = steps["secondOpensFirstLearner"]  # the first account's learner page, by its address
    assert opened["isLearnerPage"] is False and opened["loadFailed"] is True and opened["status"] in (403, 404)
    api = steps["secondApi"]
    assert api["me"]["status"] == 200 and api["learner"]["status"] in (403, 404)
    assert all(scenario.nickname not in answer["body"] and scenario.learner not in answer["body"] for answer in api.values())


def test_a_fresh_page_of_the_same_browser_after_both_have_signed_out_is_signed_out_and_empty(scenario: Scenario) -> None:
    fresh = scenario.steps["fresh"]
    assert fresh["signedOut"] is True and scenario.nickname.lower() not in fresh["text"].lower()
    assert {name: answer["status"] for name, answer in fresh["api"].items()} == {"learners": 401, "learner": 401}
    persisted = scenario.report["state"]["afterSecond"]
    assert persisted["cookies"] == [] and all(origin["local"] == 0 and origin["indexedDB"] == 0 for origin in persisted["origins"])
