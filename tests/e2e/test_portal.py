"""The parent portal, end to end (specs/004-family T036; specs/002-learner-progress T041): headless Chromium on a phone-sized screen against the
real portal over the real family services.

The built client is served by `create_portal_app(..., static_dir=...)` on a free port (`portal_server.py`), with the development
authenticators, a scripted tutoring service and a scripted progress report. `portal.cjs` drives the three kinds of person who use it: a synthetic
guardian (adds a minor, makes the minor's sign-in code, gives consent, sets the daily time, stops a running session, reads a safety notice,
looks at the progress and asks for the deletion), the minor (signs in with the code, finds a screen of their own that only shows) and an adult
(creates an account, gives their own consent, sets their own daily time, looks at their progress and deletes their own account). It reports
what it saw, which this file judges: what each screen said (against the message catalog and the server's own texts, never against strings
written twice), what was disabled until it should not be, how big each control was, what the browser kept and refused, what the server saw,
and that nothing but counts was logged. Nothing here is a real person: the texts are provisional English drafts.

The scenario runs once per test session (about 20 s with the build); each test judges one part of its report. The tests are skipped when
`node`, `web/node_modules` or the Playwright library is missing, or Chromium cannot be started.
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

from socratic_ai_tutor.family.adapters.http_portal_texts import TEXT_CATALOG
from tests.e2e.portal_server import CANARY_NICKNAME, PortalServer, build

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DRIVER = Path(__file__).with_name("portal.cjs")
MESSAGES = WEB / "src" / "portal" / "i18n" / "messages.ts"

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'; object-src 'none'")
DEVICE_APIS = [a + b for a, b in (("get", "UserMedia"), ("media", "Devices"), ("enumerate", "Devices"), ("get", "DisplayMedia"), ("Image", "Capture"),
                                  ("geo", "location"), ("Media", "Recorder"), ("Speech", "Recognition"), ("Audio", "Context"))]
LOG_LINE = re.compile(r"^portal\.(?:request method=[A-Z]+ route=\S+ status=\d{3} ms=\d+|profile profile=\w+ would_be_refused_in_production=\d+|"
                      r"lessons_unavailable type=\w+|unhandled type=\w+)$")


def catalog() -> dict[str, str]:
    """The portal's own message catalog, read from the file that the screens use: what a screen says is judged against it, not against a copy."""
    source = MESSAGES.read_text(encoding="utf-8")
    block = source[source.index("export const en = {"):]
    block = block[:block.index("\n} as const;")]
    found = {key: text.replace("\\'", "'") for key, text in re.findall(r"^  (\w+): '((?:[^'\\]|\\.)*)',$", block, re.MULTILINE)}
    assert len(found) > 150, "the catalog could not be read"
    return found


def say(key: str, **values: object) -> str:
    return catalog()[key].format(**values)


def legal_title(text_id: str) -> str:
    return TEXT_CATALOG[text_id].title


@dataclass
class Scenario:
    report: dict
    server: PortalServer
    elapsed: float
    stderr: str
    dist: Path
    logs: list[str]

    def flow(self, who: str) -> dict:
        return self.report["flows"][who]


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
    work = tmp_path_factory.mktemp("portal")
    dist = work / "client"
    built = subprocess.run([str(WEB / "node_modules" / ".bin" / "vite"), "build", "--outDir", str(dist), "--emptyOutDir"],
                           cwd=WEB, capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stdout + built.stderr  # outside web/dist: the build of the test is not left behind
    handler = _Lines()
    logger = logging.getLogger("socratic_ai_tutor.family.portal")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        with build(dist) as server:
            started = time.monotonic()
            out = work / "report.json"
            arguments = json.dumps({"base": server.base, "canaryLearner": server.canary_learner, "out": str(out)})
            done = subprocess.run([node, str(DRIVER), arguments], capture_output=True, text=True, timeout=150, cwd=ROOT)
            elapsed = time.monotonic() - started
            assert out.exists(), f"the driver gave no report (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
            report = json.loads(out.read_text(encoding="utf-8"))
            failure = report["failure"]
            if failure is not None and failure["stage"] == "launch":
                pytest.skip(f"Chromium cannot be started here: {failure['message'][:160]}")
            yield Scenario(report, server, elapsed, done.stderr, dist, handler.lines)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)


FLOWS = ["guardian", "adult", "minor"]
FITS = {
    "guardian": ["signin", "home", "newLearner", "learner", "minor", "consent", "limit", "sessionRunning", "safety", "progress", "deletion", "homeAfterDeletion"],
    "adult": ["signupFirst", "signup", "account", "consent", "limit", "progress", "deletion", "accountAfterDeletion"],
    "minor": ["minor", "progress"],
}
FIT_CASES = [(who, screen) for who, screens in FITS.items() for screen in screens if not (who == "guardian" and screen == "minor")]


# --- the run ---------------------------------------------------------------------------------------------------------------


def test_the_scenario_ran_to_its_end_in_under_a_minute(scenario: Scenario) -> None:
    assert scenario.report["failure"] is None, f"{scenario.report['failure']}\n{scenario.stderr[-2000:]}"
    assert scenario.report.get("done") is True and set(scenario.report["flows"]) == set(FLOWS)
    assert scenario.elapsed < 60, f"the browser half took {scenario.elapsed:.0f} s"


# --- what the server serves and how -------------------------------------------------------------------------------------------


def test_the_page_is_served_with_the_headers_of_its_promises(scenario: Scenario) -> None:
    for who in ("guardian",):  # as the browser received them
        document = scenario.flow(who)["document"]
        headers = document["headers"]
        assert document["status"] == 200
        assert headers["content-security-policy"] == CSP
        assert headers["permissions-policy"] == "microphone=(), camera=(), geolocation=()"
        assert headers["x-content-type-options"] == "nosniff" and headers["referrer-policy"] == "no-referrer"
        assert headers["cache-control"] == "no-store" and headers["cross-origin-opener-policy"] == "same-origin"
        assert headers["strict-transport-security"].startswith("max-age=")
    page = httpx.get(scenario.server.base + "/")
    assert page.status_code == 200 and page.headers["content-security-policy"] == CSP
    scripts = re.findall(r"<script\b[^>]*>", page.text)
    assert scripts and all("src=" in tag and 'type="module"' in tag for tag in scripts), "an inline script in the built page"
    assert "<style" not in page.text and " style=" not in page.text and " onclick=" not in page.text
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text)
    assert assets, "the built page names no assets"
    for path in assets:
        asset = httpx.get(scenario.server.base + path)
        assert asset.status_code == 200 and asset.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert asset.headers["content-security-policy"] == CSP and asset.headers["x-content-type-options"] == "nosniff"


def test_the_site_serves_the_portal_and_not_the_talk_screens_page(scenario: Scenario) -> None:
    for path in ("/index.html", "/other.html"):
        refused = httpx.get(scenario.server.base + path)
        assert refused.status_code == 404 and refused.json() == {"error": "not_found"}
    assert httpx.get(scenario.server.base + "/portal.html").status_code == 200
    assert httpx.get(scenario.server.base + "/api/nothing-here").json() == {"error": "not_found"}


def test_the_built_portal_holds_no_code_that_asks_the_browser_for_a_device(scenario: Scenario) -> None:
    page = (scenario.dist / "portal.html").read_text(encoding="utf-8")
    names = re.findall(r'(?:src|href)="/(assets/[^"]+)"', page)
    assert any(name.endswith(".js") for name in names) and any(name.endswith(".css") for name in names)
    for name in names:
        built = (scenario.dist / name).read_text(encoding="utf-8")
        for api in DEVICE_APIS:
            assert api not in built, (name, api)


# --- what the browser keeps and refuses ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("who", FLOWS)
def test_the_session_and_the_token_are_cookies_that_script_cannot_read_and_nothing_else_is_kept(scenario: Scenario, who: str) -> None:
    cookies = {c["name"]: c for c in scenario.report["cookies"] if c["page"] == who}
    assert set(cookies) == {"__Host-ark_portal_session", "__Host-ark_portal_csrf"}
    for cookie in cookies.values():
        assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict" and cookie["path"] == "/"
    flow = scenario.flow(who)
    assert flow["storage"] == {"local": 0, "session": 0, "cookie": "", "databases": 0, "caches": 0}
    assert scenario.flow("guardian")["home"]["documentCookie"] == ""


def test_the_browser_refuses_what_the_server_refuses_and_what_the_policy_forbids(scenario: Scenario) -> None:
    probes = scenario.flow("guardian")["probes"]
    assert (probes["noToken"], probes["wrongToken"], probes["notJson"]) == (403, 403, 415)
    assert probes["inlineScriptRan"] is False and probes["otherOrigin"] == "blocked"
    assert probes["features"] == {"camera": False, "microphone": False, "geolocation": False}
    directives = {v["directive"] for v in probes["violations"]}
    assert any(d.startswith("script-src") for d in directives) and "connect-src" in directives


def test_the_page_made_no_request_that_was_not_its_own_and_raised_no_error_but_the_refusals_it_provoked(scenario: Scenario) -> None:
    assert scenario.report["pageErrors"] == []
    base = scenario.server.base
    for request in scenario.report["requests"]:
        url = request["url"]
        assert url.startswith(base + "/") or url.startswith("data:") or url == "http://127.0.0.1:9/never", url
        if url.startswith(base + "/") and request["type"] in ("fetch", "xhr"):
            assert url[len(base):].startswith("/api/"), url
    # the browser logs every answer that is not a success; the scenario provokes these on purpose (a contact detail as a nickname, a form that
    # nobody signed, a learner of another household, a request with no token, a body that is not JSON, a page that is not signed in, a minor's
    # asks for what is not theirs, a code that is not good)
    allowed = re.compile(r"Failed to load resource: the server responded with a status of (?:401|403|404|409|415|422)\b|"
                         r"(?:Refused to|Executing inline script|Connecting to).*Content Security Policy|Failed to load resource: net::ERR_")
    odd = [c for c in scenario.report["console"] if c["type"] in ("error", "warning") and not allowed.search(c["text"])]
    assert odd == []
    # the only policy violations are the two that each flow provokes itself (an inline script and a connection to another origin)
    directives = sorted((v["page"], v["directive"].split("-")[0]) for v in scenario.report["violations"])
    assert directives == [("guardian", "connect"), ("guardian", "script")]
    assert not any("Warning:" in c["text"] for c in scenario.report["console"])  # React's own warnings: a key, an effect, an act


def test_nothing_is_logged_but_counts(scenario: Scenario) -> None:
    assert scenario.logs and all(LOG_LINE.match(line) for line in scenario.logs), [line for line in scenario.logs if not LOG_LINE.match(line)]
    text = "\n".join(scenario.logs)
    for forbidden in ("Dalbit", "Dana", "Qxc", "form-synthetic", "event-e2e", scenario.flow("guardian")["learner"]["id"], scenario.server.canary_learner,
                      "@synthetic.example"):
        assert forbidden not in text, forbidden


# --- the story of a guardian ----------------------------------------------------------------------------------------------------

DRAFT_TEXTS = ("ai_notice", "consent_intro_guardian", "consent_core", "consent_audio", "consent_research", "disclosure_intro", "verification_help")
FIRST_DAY, SECOND_DAY = "January 18", "January 19"  # one concept was met on the 18th, the other on the 19th
NO_JUDGEMENT = re.compile(r"score|rank|streak|better|worse|mood|feel", re.IGNORECASE)


def test_a_guardian_adds_a_learner_consents_sets_a_limit_stops_a_session_reads_a_notice_and_the_progress_and_deletes(scenario: Scenario) -> None:
    flow = scenario.flow("guardian")
    s = say

    # signing in, as a guardian or as a learner; the account is made on its own screen
    assert flow["signin"]["lang"] == "en" and flow["signin"]["title"] == f"{s('appName')} {s('portalTitle')}"
    assert flow["signin"]["h1"] == s("signInTitle") and flow["signin"]["guardianPersonas"] == ["alpha", "beta", "canary"] and flow["signin"]["focus"] == "H1"
    assert flow["signin"]["learnerPersonas"] == []  # no learner has a sign-in of their own in this deployment
    assert flow["home"]["banner"] == s("draftBanner") and flow["home"]["noLearners"] == s("noLearners")

    # adding a learner: a contact detail is refused in a plain state; the declaration holds no birth date; then a nickname is accepted
    new = flow["newLearner"]
    assert new["saveDisabled"] is True and new["maxlength"] == "40" and new["draftBadges"] >= 1 and new["hasBirthDate"] is False
    assert new["jurisdictions"] == ["", "GB", "US"]
    assert new["refused"] == {"result": s("state_nickname_invalid"), "role": "alert"}
    learner = flow["learner"]
    assert learner["h1"] == "Dalbit" and learner["consentLine"] == s("statusNone") and learner["facts"][0] == "Dalbit"
    assert "US" in learner["facts"] and s("band_minor") in learner["facts"]
    # a guardian stops a session; there is no start of one on this screen (a learner starts their own, FAM-D38)
    assert learner["sessionState"] == s("sessionNotRunning") and learner["stopButtons"] == 0 and learner["startButtons"] == 0
    assert flow["invitation"]["codeLength"] >= 8 and flow["invitation"]["result"].startswith(s("invitationCodeIs"))

    # consent: the session first and chosen, every text marked as a draft, the companies as the registry gives them (with how long each keeps
    # what it receives), nothing to send yet, and the guardian's own verification
    consent = flow["consent"]
    assert consent["status"] == s("consentNoneLine")
    assert consent["scopes"] == [["scope-core", True, True], ["scope-audio", False, False], ["scope-research", False, False]]
    assert consent["scopeTitles"] == [legal_title(f"consent_{scope}") for scope in ("core", "audio", "research")]
    assert consent["drafts"] == len(DRAFT_TEXTS) and consent["legal"] and all(draft == "true" for _id, draft in consent["legal"])
    assert {i for i, _ in consent["legal"]} == {f"legal-{t}" for t in DRAFT_TEXTS}
    shown = " ".join(consent["processors"])
    assert len(consent["processors"]) == 4 and "Speech platform (open)" in shown and "Language model provider (open)" in shown and "region-a" in shown
    assert len(consent["retentions"]) == 4 and all(consent["retentions"])
    assert consent["hasReference"] is True and consent["hasAssentBox"] is False
    assert consent["submitDisabled"] is True and consent["submitDisabledBeforeReference"] is True
    assert consent["lacking"] == [s("missingNotice"), s("missingDisclosure"), s("missingVerification")]
    assert consent["notVerified"] == s("state_not_verified")  # a form that nobody signed
    assert consent["after"]["status"] == s("consentGivenLine") and consent["after"]["result"] == s("consentRecorded")
    assert consent["after"]["submit"] == s("saveChoices") and legal_title("consent_core") in consent["after"]["given"]
    assert flow["serverAfterConsent"]["consent"][learner["id"]] == "granted"

    # the daily time applies from the next local day
    limit = flow["limit"]
    assert limit["options"] == [str(n) for n in range(10, 61, 5)] and limit["selected"] == "20" and limit["saveDisabled"] is True
    assert limit["result"] == s("limitSaved", date=SECOND_DAY) and limit["current"] == s("limitCurrent", n=30)

    # a session that the learner started, which the guardian stops, against the scripted tutoring service
    session = flow["session"]
    assert session["state"] == s("sessionIsRunning") and session["server"]["lessons_started"] == 1
    assert session["stopped"] == s("sessionStopped") and session["stateAfter"] == s("sessionNotRunning")
    assert session["serverAfterStop"]["lessons_closed"] == ["GuardianStopped"]
    assert any(line == s("usageToday", used=5, limit=20) for line in session["usage"])

    # a safety notice that waits is shown on the learner's page, and read on its own
    safety = flow["safety"]
    assert safety["attention"] == s("chipNotices", n=1)
    assert safety["notices"] == [s("noticeNumber", n=1, total=1)] and safety["draft"] == 1 and safety["noId"] is True
    assert safety["after"] == s("allAcknowledged") and safety["attentionAfter"] == 0

    # the progress: what the sessions recorded, with the server's own text
    progress = flow["progress"]
    assert progress["sessions"] == s("count", n=2) and progress["minutes"] == s("limitOption", n=21)
    assert progress["regions"] == [[s("conceptsMet"), [f"bravery{FIRST_DAY}", f"calm{SECOND_DAY}"]],
                                   [s("conceptsArticulated"), [f"bravery{FIRST_DAY}"]], [s("conceptsUnderstood"), ["bravery"]]]
    assert progress["report"].strip()
    assert not NO_JUDGEMENT.search(progress["report"])

    # deletion: nothing is deleted until the nickname is typed; then the gate closes at once
    deletion = flow["deletion"]
    assert deletion["info"] == 1 and deletion["prompt"] == s("deletionTypePrompt", name="Dalbit")
    assert (deletion["disabledEmpty"], deletion["disabledWrong"], deletion["disabledRight"]) == (True, True, False)
    assert deletion["serverBefore"]["consent"][learner["id"]] == "granted"
    assert deletion["pending"] == s("deletionPending", days=7) and deletion["result"] == s("deletionRequested", days=7)
    assert deletion["serverAfter"]["consent"][learner["id"]] == "deleted"
    assert s("statusDeleted") in flow["afterDeletion"]["card"] and "Dalbit" not in flow["afterDeletion"]["card"]
    assert "Dalbit" not in flow["afterDeletion"]["page"]

    # signing out
    assert flow["signOut"] == {"hash": "#/", "me": 401, "afterReload": s("signInTitle")}


# --- a minor, signed in with the guardian's code ---------------------------------------------------------------------------------------


def test_a_minor_signs_in_with_the_guardians_code_and_has_a_screen_that_only_shows(scenario: Scenario) -> None:
    flow = scenario.flow("minor")
    s = say
    assert flow["codeButtonDisabledEmpty"] is True and flow["badCode"] == s("invitationFailed")
    home = flow["home"]
    assert home["h1"] == s("minorTitle") and home["nickname"] == "Dalbit"
    assert home["inputs"] == 0 and home["buttons"] == []  # nothing to type and nothing to press: it only shows
    assert home["links"] == ["#/me/progress", "#/notice"]
    # every address of a screen of someone else's shows the minor's own, and none of those screens is drawn
    assert [entry["hash"] for entry in flow["addresses"]] == ["#/me", "#/me/consent", "#/me/limit", "#/me/safety", "#/me/deletion",
                                                               f"#/learners/{scenario.flow('guardian')['learner']['id']}",
                                                               f"#/learners/{scenario.flow('guardian')['learner']['id']}/consent", "#/learners/new"]
    assert all(entry["screens"] == 0 for entry in flow["addresses"])
    # and the server refuses what the screens do not offer: the minor holds no consent, no limit, no deletion and no learners
    probes = scenario.report["minorProbes"]
    assert all(status in (401, 403, 404) for name, status in probes.items() if name not in ("progress", "own")), probes
    assert probes["progress"] == 200 and probes["own"] == 200
    # their progress is the one screen of the account's that they may open
    assert flow["progress"]["sessions"] == s("count", n=2) and flow["progress"]["regions"][0][0] == s("conceptsMet")
    assert flow["storage"] == {"local": 0, "session": 0, "cookie": "", "databases": 0, "caches": 0}
    assert flow["signOut"]["hash"] == "#/" and flow["signOut"]["me"] == 401


# --- an adult, for themself -----------------------------------------------------------------------------------------------------------------


def test_an_adult_creates_an_account_gives_their_own_consent_sets_their_own_time_looks_at_their_progress_and_deletes(scenario: Scenario) -> None:
    flow = scenario.flow("adult")
    s = say
    signup = flow["signup"]
    assert signup["h1"] == s("signUpTitle") and signup["declared"] == ["under-13", "minor", "adult"]
    assert signup["fieldsBeforeChoice"] == 0 and signup["help"] == 1 and signup["birthDate"] == 0
    assert signup["under13"] == {"refusal": 1, "submit": 0}  # refused with the text, before anything is sent
    assert signup["zone"] and signup["submitDisabledEmpty"] is True
    assert flow["me"]["role"] == "adult" and flow["me"]["limit"]["min"] < flow["me"]["limit"]["max"]
    account = flow["account"]
    assert account["hash"] in ("#/", "") and account["h1"] == s("accountTitle") and account["consentLine"] == s("statusNone")
    assert account["facts"][0] == "Dana" and "US" in account["facts"] and s("band_adult") in account["facts"]
    assert account["sessionPanels"] == 0 and account["invitationPanels"] == 0  # a guardian's panels are not here

    consent = flow["consent"]
    assert consent["introAdult"] == 1 and consent["introGuardian"] == 0
    assert consent["hasReference"] is False and consent["hasAssentBox"] is False and consent["assentAfterResearch"] == 0  # no reference, no assent
    assert consent["lacking"] == [s("missingNotice"), s("missingDisclosure")] and consent["submitEnabled"] is True
    assert consent["after"]["status"] == s("consentGivenLine") and consent["after"]["result"] == s("consentRecorded")
    assert legal_title("consent_research") in consent["after"]["given"]
    assert "granted" in flow["serverAfterConsent"]["consent"].values()

    limit_range = flow["me"]["limit"]
    expected = [str(n) for n in range(limit_range["min"], limit_range["max"] + 1, limit_range["step"])]
    assert flow["limit"]["options"] == expected and flow["limit"]["selected"] == str(limit_range["default"])
    assert flow["limit"]["current"] == s("limitCurrent", n=int(flow["limit"]["picked"]))

    progress = flow["progress"]
    assert progress["sessions"] == s("count", n=2) and "#/me" in progress["back"]
    assert progress["regions"][0] == [s("conceptsMet"), [f"bravery{FIRST_DAY}", f"calm{SECOND_DAY}"]]
    assert not NO_JUDGEMENT.search(progress["report"])

    deletion = flow["deletion"]
    assert deletion["prompt"] == s("deletionTypePrompt", name="Dana")
    assert (deletion["disabledEmpty"], deletion["disabledWrong"], deletion["disabledRight"]) == (True, True, False)
    assert deletion["pending"] == s("deletionPending", days=7) and deletion["result"] == s("deletionRequested", days=7)
    assert list(deletion["serverAfter"]["consent"].values()).count("deleted") == 2  # the guardian's learner and this adult
    assert flow["afterDeletion"]["note"] == s("deletionPending", days=7) and "Dana" not in flow["afterDeletion"]["page"]
    assert flow["signOut"] == {"hash": "#/", "me": 401}


def test_the_server_saw_what_each_person_did_and_sent_the_messages_the_other_contexts_wait_for(scenario: Scenario) -> None:
    state = scenario.server.state()
    assert state["lessons_started"] == 1 and state["lessons_closed"] == ["GuardianStopped"]
    assert state["verifications"] == 2  # the guardian's form nobody signed and the one somebody did; the adult's own consent needs none
    kinds = state["outbox"]
    assert kinds.count("family.consent") == 4 and kinds.count("family.deletion") == 2 and kinds.count("family.safety_ack") == 1
    guardian_learner = scenario.flow("guardian")["learner"]["id"]
    assert state["consent"][guardian_learner] == "deleted"
    assert list(state["consent"].values()).count("deleted") == 2
    assert state["consent"][scenario.server.canary_learner] == "none"  # the other household was never touched


# --- a household that is not this one's -----------------------------------------------------------------------------------------------


def test_a_guardian_never_sees_another_households_learner_and_is_told_it_is_not_found(scenario: Scenario) -> None:
    flow = scenario.flow("guardian")
    assert say("error_not_found") in flow["isolation"]["text"] and say("error_not_found") in flow["isolation"]["progress"]
    pages = [seen["text"] for seen in flow["seen"]] + [flow["isolation"]["body"], flow["afterDeletion"]["page"]]
    assert all("Qxc" not in text and CANARY_NICKNAME not in text for text in pages)


# --- the screens on a phone ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("who", "screen"), FIT_CASES)
def test_every_screen_fits_a_phone_and_every_control_can_be_touched(scenario: Scenario, who: str, screen: str) -> None:
    fit = scenario.flow(who)["fit"][screen]
    assert fit["viewport"] == [390, 844]
    assert fit["scrollWidth"] <= 390, f"{who} {screen}: the page scrolls sideways"
    assert fit["controls"] > 0 and fit["small"] == [], f"{who} {screen}: controls under 44 px: {fit['small']}"
    assert fit["inputFonts"] == [] or min(fit["inputFonts"]) >= 16
    assert fit["h1"] == 1 and fit["main"] == 1
    assert fit["unlabelled"] == [], f"{who} {screen}: fields without a label"
