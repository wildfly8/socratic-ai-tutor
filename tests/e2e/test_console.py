"""The teacher console, end to end (specs/011-facilitation T071, T072; specs/009-platform PLT-D27): headless Chromium, on a laptop and on a tablet, in
Korean and in English, against the real console API of `009` (its guards, its routes, its scope check, its idempotency) over a scripted class of synthetic
children.

The built client is served by `console_server.py` on a free port. `console.cjs` signs in as the development operator, opens a class, watches the floor and
Lumi's state follow the room, gives every command by mouse and by keyboard, opens a breakout, takes a hand-back, a safety hold and a lost breakout, loses
Lumi and the stream, is sent a message it cannot read, ends the class and makes the requests of a forger, and reports what it saw, which this file judges:
what each screen said (against the message catalog, never against strings written twice), what was disabled until it should not be, how big each control
was, what the browser sent, saw and kept, what the server applied, and that nothing but counts was logged. Nothing here is a real teacher or a real child.

The scenario runs once per test session (about 40 s with the build); each test judges one part of its report. The tests are skipped when `node`,
`web/node_modules` or the Playwright library is missing, or Chromium cannot be started.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from tests.e2e.console_server import CANARY, CHILDREN, ConsoleServer, build

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DRIVER = Path(__file__).with_name("console.cjs")
MESSAGES = WEB / "src" / "console" / "i18n" / "messages.ts"

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'; object-src 'none'")
DEVICE_APIS = [a + b for a, b in (("get", "UserMedia"), ("media", "Devices"), ("enumerate", "Devices"), ("get", "DisplayMedia"), ("Image", "Capture"),
                                  ("geo", "location"), ("Media", "Recorder"), ("Speech", "Recognition"), ("Audio", "Context"))]
LOG_LINE = re.compile(r"^console\.request method=[A-Z]+ route=\S+ status=\d{3} ms=\d+$")
FLOWS = {"ko-laptop": ("ko", (1280, 800)), "en-tablet": ("en", (820, 1180)), "en-laptop": ("en", (1280, 800)), "ko-tablet": ("ko", (1180, 820))}
NICKNAMES = [nickname for _id, nickname in CHILDREN]


def catalog(language: str) -> dict[str, str]:
    """The console's own message catalog, read from the file that the screens use: what a screen says is judged against it, not against a copy."""
    source = MESSAGES.read_text(encoding="utf-8")
    start = "export const ko = {" if language == "ko" else "export const en: Catalog = {"
    block = source[source.index(start):]
    block = block[:block.index("\n}")]
    found = {key: text.replace("\\'", "'") for key, text in re.findall(r"^  (\w+): '((?:[^'\\]|\\.)*)',$", block, re.MULTILINE)}
    assert len(found) > 150, "the catalog could not be read"
    return found


def say(language: str, key: str, **values: object) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), catalog(language)[key])


@dataclass
class Scenario:
    report: dict
    server: ConsoleServer
    elapsed: float
    stderr: str
    dist: Path
    logs: list[str]
    shots: list[str]

    def flow(self, name: str) -> dict:
        return self.report["flows"][name]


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


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@pytest.fixture(scope="module")
def scenario(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Scenario]:
    node = _skip_unless_ready()
    work = tmp_path_factory.mktemp("console")
    dist = work / "client"
    built = subprocess.run([str(WEB / "node_modules" / ".bin" / "vite"), "build", "--outDir", str(dist), "--emptyOutDir"],
                           cwd=WEB, capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stdout + built.stderr  # outside web/dist: the build of the test is not left behind
    handler = _Lines()
    logger = logging.getLogger("arkacademy.console")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        with build(dist) as server:
            started = time.monotonic()
            out = work / "report.json"
            arguments = json.dumps({"base": server.base, "canary": CANARY, "out": str(out), "shots": str(work / "shots")})
            done = subprocess.run([node, str(DRIVER), arguments], capture_output=True, text=True, timeout=240, cwd=ROOT)
            elapsed = time.monotonic() - started
            assert out.exists(), f"the driver gave no report (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
            report = json.loads(out.read_text(encoding="utf-8"))
            failure = report["failure"]
            if failure is not None and failure["stage"] == "launch":
                pytest.skip(f"Chromium cannot be started here: {failure['message'][:160]}")
            yield Scenario(report, server, elapsed, done.stderr, dist, handler.lines, report["shots"])
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)


NAMES = list(FLOWS)


# --- the run -----------------------------------------------------------------------------------------------------------------


def test_the_scenario_ran_to_its_end_in_under_two_minutes(scenario: Scenario) -> None:
    assert scenario.report["failure"] is None, f"{scenario.report['failure']}\n{scenario.stderr[-2000:]}"
    assert scenario.report.get("done") is True and set(scenario.report["flows"]) == set(NAMES)
    assert scenario.elapsed < 120, f"the browser half took {scenario.elapsed:.0f} s"
    assert len(scenario.shots) >= 4 * 6


# --- what the server serves and how -----------------------------------------------------------------------------------------------


def test_the_page_and_the_api_answer_with_the_headers_of_their_promises(scenario: Scenario) -> None:
    for name in NAMES:
        flow = scenario.flow(name)
        headers = flow["document"]["headers"]
        assert flow["document"]["status"] == 200 and flow["document"]["url"].endswith("/console.html")
        views = [headers, flow["apiHeaders"]["me"], flow["apiHeaders"]["view"]]  # the page, an API answer and the stream, as the browser received them
        for seen in views:
            assert seen["content-security-policy"] == CSP
            assert seen["permissions-policy"] == "microphone=(), camera=(), geolocation=()"
            assert seen["x-content-type-options"] == "nosniff" and seen["referrer-policy"] == "no-referrer"
            assert seen["cache-control"] == "no-store" and seen["cross-origin-opener-policy"] == "same-origin"
            assert seen["strict-transport-security"].startswith("max-age=")
        assert flow["apiHeaders"]["view"]["content-type"].startswith("text/event-stream") and flow["apiHeaders"]["viewStatus"] == 200
        assert flow["apiHeaders"]["meBody"] == {"operator_id": "T-1", "classes": ["class-1", "class-2"]}  # nothing of a child, a household or a contact
    page = httpx.get(scenario.server.base + "/console.html")
    assert page.status_code == 200 and page.headers["content-security-policy"] == CSP
    scripts = re.findall(r"<script\b[^>]*>", page.text)
    assert scripts and all("src=" in tag and 'type="module"' in tag for tag in scripts), "an inline script in the built page"
    assert "<style" not in page.text and " style=" not in page.text and " onclick=" not in page.text
    assert re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text)


def test_the_site_serves_the_console_and_not_the_other_pages(scenario: Scenario) -> None:
    for path in ("/index.html", "/portal.html", "/other.html", "/../etc/passwd"):
        refused = httpx.get(scenario.server.base + path)
        assert refused.status_code == 404 and refused.json() == {"error": "not_found"}
    assert httpx.get(scenario.server.base + "/api/nothing-here").json() == {"error": "not_found"}
    assert httpx.get(scenario.server.base + "/api/me").status_code == 401  # no session, no answer


def test_the_built_console_holds_no_code_that_asks_the_browser_for_a_device(scenario: Scenario) -> None:
    page = (scenario.dist / "console.html").read_text(encoding="utf-8")
    names = re.findall(r'(?:src|href)="/(assets/[^"]+)"', page)
    assert any(name.endswith(".js") for name in names) and any(name.endswith(".css") for name in names)
    for name in names:
        built = (scenario.dist / name).read_text(encoding="utf-8")
        for api in DEVICE_APIS:
            assert api not in built, (name, api)
        assert "EventSource" not in built and "localStorage" not in built and "sessionStorage" not in built


# --- what the browser keeps and refuses ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_the_session_is_a_cookie_that_script_cannot_read_and_nothing_else_is_kept(scenario: Scenario, name: str) -> None:
    cookies = {c["name"]: c for c in scenario.report["cookies"] if c["page"] == name}
    assert set(cookies) == {"__Host-ark_console_session", "__Host-ark_console_csrf"}
    for cookie in cookies.values():
        assert cookie["secure"] and cookie["sameSite"] == "Strict" and cookie["path"] == "/"
    assert cookies["__Host-ark_console_session"]["httpOnly"] is True  # the one thing a forger would want
    assert cookies["__Host-ark_console_csrf"]["httpOnly"] is False  # the double-submit token, which the console's API lets the page read
    screen = scenario.flow(name)["screen"]
    assert screen["documentCookie"].startswith("__Host-ark_console_csrf=") and "session" not in screen["documentCookie"]
    assert screen["storage"] == {"local": 0, "session": 0, "databases": 0, "caches": 0}


@pytest.mark.parametrize("name", NAMES)
def test_a_forged_request_is_refused_and_applies_nothing(scenario: Scenario, name: str) -> None:
    probes = scenario.flow(name)["probes"]
    refused = {key: probes[key]["status"] for key in ("noToken", "wrongToken", "notJson", "noKey", "foreignClass", "foreignView", "unknownClass",
                                                      "unknownRoute", "tooBig", "badBody")}
    assert refused == {"noToken": 403, "wrongToken": 403, "notJson": 415, "noKey": 400, "foreignClass": 404, "foreignView": 404, "unknownClass": 404,
                       "unknownRoute": 404, "tooBig": 413, "badBody": 400}
    assert probes["getOnCommand"] == 405
    for key in ("noToken", "wrongToken", "notJson", "noKey", "foreignClass", "foreignView", "unknownClass", "unknownRoute", "tooBig", "badBody"):
        body = json.loads(probes[key]["body"])
        assert list(body) == ["error"] and re.fullmatch(r"[a-z_-]+", body["error"])  # a code from the closed list: no stack trace, no name
    # another teacher's class is answered exactly as a class that is not there
    assert probes["foreignClass"] == probes["unknownClass"] and probes["foreignView"]["body"] == probes["unknownClass"]["body"]
    assert probes["forgedApplied"] == 0
    assert probes["inlineScriptRan"] is False and probes["otherOrigin"] == "blocked"
    assert probes["features"] == {"camera": False, "microphone": False, "geolocation": False}
    directives = {v["directive"] for v in probes["violations"]}
    assert any(d.startswith("script-src") for d in directives) and "connect-src" in directives


@pytest.mark.parametrize("name", NAMES)
def test_a_command_with_a_known_key_is_applied_once(scenario: Scenario, name: str) -> None:
    flow = scenario.flow(name)
    assert flow["idempotent"] == [204, 204] and flow["idempotentApplied"] == 1


def test_the_page_made_no_request_that_was_not_its_own_and_raised_no_error_but_the_refusals_it_provoked(scenario: Scenario) -> None:
    assert scenario.report["pageErrors"] == []
    base = scenario.server.base
    for request in scenario.report["requests"]:
        url = request["url"]
        assert url.startswith(base + "/") or url.startswith("data:") or url == "http://127.0.0.1:9/never", url
        if url.startswith(base + "/") and request["type"] in ("fetch", "xhr"):
            assert url[len(base):].startswith("/api/"), url
    allowed = re.compile(r"Failed to load resource: the server responded with a status of (?:400|401|403|404|405|409|413|415)\b|"
                         r"(?:Refused to|Executing inline script|Connecting to).*Content Security Policy|Failed to load resource: net::ERR_")
    odd = [c for c in scenario.report["console"] if c["type"] in ("error", "warning") and not allowed.search(c["text"])]
    assert odd == []
    directives = sorted((v["page"], v["directive"].split("-")[0]) for v in scenario.report["violations"])
    assert directives == sorted((name, kind) for name in NAMES for kind in ("connect", "script"))
    assert not any("Warning:" in c["text"] for c in scenario.report["console"])  # React's own warnings: a key, an effect, an act


def test_nothing_is_logged_but_counts(scenario: Scenario) -> None:
    assert scenario.logs and all(LOG_LINE.match(line) for line in scenario.logs), [line for line in scenario.logs if not LOG_LINE.match(line)]
    text = "\n".join(scenario.logs)
    for forbidden in (*NICKNAMES, "Qxc", "synthetic", "class-1", "class-2", "class-3", "forged", "same-act", "T-1", "fake-session", "c-"):
        assert forbidden not in text, forbidden
    routes = {line.split("route=")[1].split()[0] for line in scenario.logs}
    assert "/api/classes/{class_id}/pause" in routes and "/api/classes/{class_id}/view" in routes and "unmatched" in routes


# --- the screens, in each language and on each device -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_no_session_is_said_in_words_and_asks_for_nothing(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    no_session = scenario.flow(name)["noSession"]
    assert no_session["me"] == 401 and no_session["view"] == 401
    assert say(language, "signedOutTitle") in no_session["text"] and say(language, "signedOutBody") in no_session["text"]


@pytest.mark.parametrize("name", NAMES)
def test_the_teacher_chooses_a_class_and_sees_the_roster_the_floor_and_lumi(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    flow, s = scenario.flow(name), lambda key, **values: say(language, key, **values)
    chooser = flow["chooser"]
    assert chooser["h1"] == s("chooseTitle") and chooser["classes"] == [s("classLabel", id="class-1"), s("classLabel", id="class-2")]
    assert chooser["focus"] == "H1" and chooser["title"] == f"{s('consoleTitle')} · {s('appName')}"
    assert s("draftBanner") in chooser["banner"] and s("draftBadge") in chooser["banner"]
    screen = flow["screen"]
    assert screen["lang"] == language and screen["hash"] == "#/classes/class-1"
    assert screen["pressed"] == [["ko", "true" if language == "ko" else "false"], ["en", "true" if language == "en" else "false"]]
    assert screen["status"] == s("status_Running") and screen["noAlerts"] == s("noAlerts") and screen["privacy"] == s("privacyNote")
    assert screen["phaseTime"] == s("phaseTime", elapsed="6:50", budget="10:00") and s("phaseLine", n=2, kind=s("phaseKind_Activity")) in screen["phase"]
    assert screen["remaining"] == s("remaining", time="24:40")
    main = screen["rooms"][0]
    assert main["id"] == "main" and main["mode"] == "Live" and main["modeText"] == s("mode_Live") and main["lumi"] == "listening"
    assert main["holder"] == "Child" and s("floor_Child", name="Ji-woo") in main["floor"] and main["members"] == NICKNAMES
    assert s("driftNone") in main["drift"] and main["ladder"] is None
    rows = {c["id"]: c for c in screen["children"]}
    assert [rows[c]["name"].replace(s("hasFloor"), "") for c in rows] == NICKNAMES and s("hasFloor") in rows["c1"]["name"]
    assert {c["status"] for c in rows.values()} == {"ready", "notEligible"} and rows["c5"]["status"] == "notEligible"
    assert (rows["c5"]["here"], rows["c5"]["eligible"]) == (s("yes"), s("no")) and rows["c1"]["room"] == s("roomMain")
    # the live regions are on the page before anything is said, empty
    assert screen["liveRegions"] == [["assertive", "alert", ""], ["polite", "status", ""]]


@pytest.mark.parametrize("name", NAMES)
def test_the_screen_follows_what_happens_in_the_room(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    world = scenario.flow(name)["world"]
    assert world["rooms"][0]["holder"] == "Child" and say(language, "floor_Child", name="Min-seo") in world["rooms"][0]["floor"]
    away = {c["id"]: c for c in world["children"]}["c2"]
    assert away["status"] == "away" and away["here"] == say(language, "no")


@pytest.mark.parametrize("name", NAMES)
def test_every_command_does_what_its_button_says_and_is_said_in_words(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    commands, s = scenario.flow(name)["commands"], lambda key, **values: say(language, key, **values)
    refused = commands["inviteDisabledChild"]
    assert refused["disabled"] is True and refused["title"] == s("why_child_not_invitable") and refused["described"]
    assert "console.invite" not in commands["afterRefusedClick"]  # a refused button, pressed, sends nothing
    assert commands["invite"]["result"] == s("done_invite") and commands["invite"]["polite"] == s("done_invite")
    assert s("floor_Child", name="Ji-woo") in commands["invite"]["floor"]
    paused = commands["pause"]
    assert paused["rooms"][0]["mode"] == "Paused" and paused["rooms"][0]["lumi"] == "held" and (paused["pauseDisabled"], paused["resumeDisabled"]) == (True, False)
    assert commands["resume"]["resumeDisabled"] is True
    assert commands["cue"]["ladder"] == s("ladderLine", rung=1, rungs=4) and s("drift_TeacherCue") in commands["cue"]["drift"]
    assert s("phaseLine", n=3, kind=s("phaseKind_Review")) in commands["skip"]["phase"]
    taken = commands["takeover"]
    assert taken["rooms"][0]["mode"] == "TakenOver" and taken["rooms"][0]["holder"] == "Teacher" and s("floor_Teacher") in taken["rooms"][0]["floor"]
    assert (taken["takeoverDisabled"], taken["releaseDisabled"]) == (True, False) and taken["why"] == s("why_already_taken")
    assert commands["release"]["rooms"][0]["mode"] == "Live" and commands["release"]["rooms"][0]["lumi"] == "listening"
    assert commands["ackSent"] >= 1  # the console acknowledged at once: a breakout opens only on a current acknowledgement


@pytest.mark.parametrize("name", NAMES)
def test_a_breakout_is_opened_with_the_children_chosen_and_the_roster_follows(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    breakout, s = scenario.flow(name)["breakout"], lambda key, **values: say(language, key, **values)
    assert breakout["openDisabledAtFirst"] is True and s("why_pick_children") in breakout["why"] and breakout["openDisabledAfterPick"] is False
    assert breakout["result"] == s("done_openBreakout")
    main, b1 = breakout["rooms"]
    assert (main["id"], b1["id"]) == ("main", "b1") and b1["members"] == ["Min-seo", "Ha-eun"] and "Min-seo" not in main["members"]
    rows = {c["id"]: c for c in breakout["children"]}
    assert rows["c2"]["room"] == s("roomBreakout", id="b1") and rows["c1"]["room"] == s("roomMain")


@pytest.mark.parametrize("name", NAMES)
def test_a_lost_breakout_and_a_safety_hold_are_loud_in_every_way_and_stay_until_acknowledged(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    flow, s = scenario.flow(name), lambda key, **values: say(language, key, **values)
    lost = flow["alertLost"]
    assert lost["assertive"] == s("announce_breakout_ack_lost")  # said at once, over what is being read
    assert [a["id"] for a in lost["alerts"]] == ["a-lost"] and lost["alerts"][0]["severity"] == "critical"
    assert s("alert_breakout_ack_lost", room=s("roomBreakout", id="b1")) in lost["alerts"][0]["text"] and s("alertHint_breakout_ack_lost") in lost["alerts"][0]["text"]
    assert lost["alerts"][0]["borderWidth"] >= 3 and lost["alerts"][0]["titleSize"] >= 20  # more than colour: a thick border and large words
    assert lost["title"] == f"{s('titleAlert', title=s('alert_breakout_ack_lost', room=s('roomBreakout', id='b1')))} · {s('consoleTitle')}"
    assert [r["id"] for r in lost["rooms"]] == ["main"] and "Min-seo" in lost["rooms"][0]["members"]  # the children are back in the main room
    safety = flow["alertSafety"]
    assert safety["assertive"] == s("announce_safety_hold")
    ids = [a["id"] for a in safety["beforeAck"]]
    assert ids[:3] == ["a-lost", "a-safe", "a-unknown"] and all(a["severity"] == "critical" for a in safety["beforeAck"])
    assert safety["rooms"][0]["mode"] == "SafetyHold" and safety["rooms"][0]["modeText"] == s("mode_SafetyHold") and safety["rooms"][0]["lumi"] == "held"
    assert safety["who"] == s("alertAbout", name="Ji-woo") and safety["unknownWho"] == [s("alertAbout", name="Ji-woo"), s("alertUnknownSpeaker")]
    assert safety["resumeDisabled"] is False  # a teacher resumes a held room
    for alert in safety["beforeAck"]:
        assert s("alertAt", time="오전 10:41:00" if language == "ko" else "10:41:00 AM", zone=s("pacificSuffix")) in alert["text"]  # Pacific time
    acked = flow["alertAcked"]
    assert acked["alerts"] == [] and acked["noAlerts"] == s("noAlerts") and acked["answered"] == 3
    assert acked["title"] == f"{s('consoleTitle')} · {s('appName')}"
    assert flow["alertAcked"]["server"]["console.ack"] >= 4  # three alerts, and the console's own
    hand = flow["handedBack"]
    assert hand["alerts"][0]["severity"] == "notice" and hand["alerts"][0]["borderWidth"] < 3 and hand["assertive"] == ""  # a hand-back does not raise its voice
    assert hand["rooms"][0]["mode"] == "HandedBack" and hand["rooms"][0]["lumi"] == "handed_back" and hand["resumeDisabled"] is False


@pytest.mark.parametrize("name", NAMES)
def test_when_lumi_leaves_the_room_the_console_says_so_and_every_command_stays(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    lost = scenario.flow(name)["lumiLost"]
    assert say(language, "facilitatorLostTitle") in lost["text"] and say(language, "facilitatorLostBody") in lost["text"]
    assert (lost["pauseDisabled"], lost["takeoverDisabled"], lost["inviteDisabled"]) == (False, False, False)


@pytest.mark.parametrize("name", NAMES)
def test_a_lost_stream_is_said_and_reopened_and_a_message_that_cannot_be_read_is_said_too(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    flow = scenario.flow(name)
    assert flow["dropped"]["text"] == say(language, "connLost", n=1) and flow["dropped"]["polite"] == say(language, "announce_stream_lost")
    assert flow["dropped"]["status"] == say(language, "status_Running")  # what it knew is kept, and said to be old
    assert flow["reopened"]["streams"] == 1 and flow["reopened"]["polite"] == say(language, "announce_stream_back")
    assert flow["garbage"]["text"] == say(language, "connUnreadable") and flow["garbage"]["status"] == say(language, "status_Running")


@pytest.mark.parametrize("name", NAMES)
def test_the_screen_never_shows_what_a_view_must_not_hold(scenario: Scenario, name: str) -> None:
    leak = scenario.flow(name)["leak"]
    for text in (leak["page"], leak["html"]):
        assert CANARY not in text and "synthetic.example" not in text and "guardian" not in text.lower() and "transcript" not in text.lower()
    assert scenario.server.backend.classes["class-1"].leak is False


@pytest.mark.parametrize("name", NAMES)
def test_the_whole_console_can_be_used_from_the_keyboard(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    keyboard = scenario.flow(name)["keyboard"]
    stops = keyboard["stops"]
    for required in ("lang-ko", "lang-en", "cmd-pause", "cmd-resume", "cmd-skip", "cmd-cue", "cmd-end", "takeover-main", "release-main", "invite-c1", "remove-c1",
                     "cmd-open-breakout"):
        assert required in stops or required.startswith("lang-"), f"{required} cannot be reached by Tab: {stops}"
    assert len(stops) >= keyboard["interactive"] and len(stops) == len(set(stops))  # every control is a stop: none is out of the order
    assert keyboard["skip"] == say(language, "skipToContent")
    assert keyboard["refused"] == {"focused": "cmd-start", "starts": 0}  # a refused command is in the order and does nothing
    assert keyboard["endFocus"] == "end-cancel" and keyboard["endCancelled"] is True  # the safe answer first
    assert keyboard["removeFocus"] == "remove-cancel" and say(language, "removeConfirmTitle", name="Do-yun") in keyboard["removeTitle"]
    assert "c4" not in keyboard["removed"] and len(keyboard["removed"]) == 4


@pytest.mark.parametrize("name", NAMES)
def test_the_class_ends_and_every_command_that_needs_a_class_is_refused_by_the_screen_and_the_class_that_is_not_theirs_is_not_found(scenario: Scenario, name: str) -> None:
    language = FLOWS[name][0]
    flow, s = scenario.flow(name), lambda key, **values: say(language, key, **values)
    ended = flow["ended"]
    assert ended["status"] == s("status_Ended") and s("endedReason_TeacherEnded") in ended["strip"] and ended["result"] == s("done_end")
    assert (ended["pauseDisabled"], ended["endDisabled"], ended["skipDisabled"], ended["inviteDisabled"]) == (True, True, True, True)
    assert ended["server"]["commands"]["console.end"] == 1
    assert s("classNotFound") in flow["notMine"]["text"] and "class-3" not in flow["notMine"]["body"]
    opened = flow["open"]
    assert opened["status"] == s("status_Open") and opened["phase"] == s("noPhase") and opened["startDisabled"] is False
    assert opened["pauseDisabled"] is True and opened["skipDisabled"] is True
    assert flow["started"]["status"] == s("status_Running") and s("phaseLine", n=1, kind=s("phaseKind_WarmUp")) in flow["started"]["phase"]
    assert flow["started"]["startDisabled"] is True


def test_the_server_applied_only_what_the_teacher_did_and_each_act_had_its_own_key(scenario: Scenario) -> None:
    for name in NAMES:
        ended = scenario.flow(name)["ended"]["server"]
        applied = ended["applied"]
        assert applied.count("console.end") == 1 and applied[-1] == "console.end"
        assert "console.start" not in applied  # the running class was not started again
        keys = ended["keys"]
        assert len(keys) == len(set(keys))  # a key is an act: none was reused (the repeated one of the idempotency probe is later)
        assert all(re.fullmatch(r"c-[0-9a-f-]{36}", key) or key == "same-act" for key in keys)  # `same-act`: the probe that sends one key twice


# --- the screens on a laptop and a tablet -------------------------------------------------------------------------------------------------


FITS = ["chooser", "class", "breakoutForm", "withBreakout", "alertLost", "alertsMany", "lumiLost", "endConfirm", "ended", "open"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("screen", FITS)
def test_every_screen_fits_the_device_and_every_control_can_be_touched(scenario: Scenario, name: str, screen: str) -> None:
    fit = scenario.flow(name)["fit"][screen]
    width, height = FLOWS[name][1]
    assert fit["viewport"] == [width, height]
    assert fit["scrollWidth"] <= width, f"{screen}: the page scrolls sideways"
    assert fit["outside"] == 0, f"{screen}: something is wider than the screen"
    assert fit["controls"] > 0 and fit["small"] == [], f"{screen}: controls under 44 px: {fit['small']}"
    assert fit["h1"] == 1 and fit["main"] == 1
    assert fit["unlabelled"] == [], f"{screen}: fields without a label"
