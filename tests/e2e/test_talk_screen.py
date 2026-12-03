"""The talk screen, end to end (006-voice T035): headless Chromium with a fake microphone against the real gateway.

The built client is served by `create_app(hub, static_dir=...)` on a free port, with the real hub and endpoint behind it, fake
speech vendors, and a scripted tutoring service (`server.py`). The browser's fake microphone plays a synthetic loop (a burst of
speech-like sound every 2.6 s, `synthetic_audio.py`); `talk_screen.cjs` drives the page with it, plays the parts of the tutor and the
network, and reports what it saw, which this file judges: the screen's states in order, that the child's audio reached the
gateway, that the tutor's audio was scheduled for playback, that barge-in stops it, that a second connection fences the first,
and that nothing but synthetic audio ever left the browser. Nothing here is a real voice or a real child.

The scenario runs once per test session (about 15 s with the build); each test judges one part of its report. The tests are
skipped when `node`, `web/node_modules` or the Playwright library is missing, or Chromium cannot be started.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from tests.e2e.server import E2EServer, build
from tests.e2e.synthetic_audio import correlation, envelope_of, loop_envelope, write_wav

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DRIVER = Path(__file__).with_name("talk_screen.cjs")

KOREAN_FENCED = "이 수업은 다른 태블릿에서 계속되고 있어요"
KOREAN_OFFLINE = "연결이 끊어졌어요. 다시 연결하고 있어요"
UUID7 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


@dataclass
class Scenario:
    report: dict
    server: E2EServer
    elapsed: float
    stderr: str
    wav: Path

    # --- reading the report ---------------------------------------------------------------------------------------------

    def marker(self, name: str) -> int:
        return next(m["at"] for m in self.report["markers"] if m["name"] == name)

    def phases(self, page: str = "tablet") -> list[tuple[str, int]]:
        return [(p["phase"], p["at"]) for p in self.report["pages"][page]["phases"]]

    def sockets(self, page: str = "tablet") -> list[dict]:
        return self.report["pages"][page]["ws"]

    def sources(self, page: str = "tablet") -> list[dict]:
        return self.report["pages"][page]["sources"]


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


@pytest.fixture(scope="module")
def scenario(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Scenario]:
    node = _skip_unless_ready()
    work = tmp_path_factory.mktemp("talk-screen")
    dist = work / "client"
    built = subprocess.run(
        [str(WEB / "node_modules" / ".bin" / "vite"), "build", "--outDir", str(dist), "--emptyOutDir"],
        cwd=WEB, capture_output=True, text=True, timeout=180,
    )
    assert built.returncode == 0, built.stdout + built.stderr  # outside web/dist: the build of the test is not left behind
    wav = write_wav(work / "microphone.wav")
    with build(dist) as server:
        started = time.monotonic()
        out = work / "report.json"
        arguments = json.dumps({"base": server.base, "wav": str(wav), "token": "tok-1", "token2": "tok-2", "out": str(out)})
        done = subprocess.run([node, str(DRIVER), arguments], capture_output=True, text=True, timeout=150, cwd=ROOT)
        elapsed = time.monotonic() - started
        assert out.exists(), f"the driver gave no report (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
        report = json.loads(out.read_text(encoding="utf-8"))
        failure = report["failure"]
        if failure is not None and failure["stage"] == "launch":
            pytest.skip(f"Chromium cannot be started here: {failure['message'][:160]}")
        yield Scenario(report, server, elapsed, done.stderr, wav)


# --- the run ---------------------------------------------------------------------------------------------------------------


def test_the_scenario_ran_to_its_end_in_under_a_minute(scenario: Scenario) -> None:
    assert scenario.report["failure"] is None, f"{scenario.report['failure']}\n{scenario.stderr[-2000:]}"
    assert scenario.marker("done") > scenario.marker("fenced")
    assert scenario.elapsed < 60, f"the browser half took {scenario.elapsed:.0f} s"


def test_the_page_is_served_with_the_headers_of_its_promises(scenario: Scenario) -> None:
    index = httpx.get(scenario.server.base + "/")
    assert index.status_code == 200
    assert index.headers["content-security-policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; worker-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'"
    )
    assert index.headers["permissions-policy"] == "microphone=(self), camera=()"
    assert index.headers["cache-control"] == "no-store"
    scripts = re.findall(r"<script\b[^>]*>", index.text)
    assert scripts and all("src=" in tag and 'type="module"' in tag for tag in scripts), "an inline script in the built page"
    assert "<style" not in index.text and " style=" not in index.text and " onclick=" not in index.text
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', index.text)
    assert assets, "the built page names no assets"
    for path in assets:
        asset = httpx.get(scenario.server.base + path)
        assert asset.status_code == 200 and asset.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_the_token_leaves_the_address_at_once_and_the_page_speaks_korean_first(scenario: Scenario) -> None:
    load = scenario.report["load"]
    assert load["hash"] == "" and "token" not in load["href"] and "tok-" not in load["href"]
    assert load["lang"] == "ko" and load["title"] == "Socratic AI Tutor"
    assert load["text"].strip() == "시작할 준비가 됐어요"  # the screen's only words before the lesson: a status line for the grown-up
    second = scenario.report["secondScreen"]  # a browser whose language is English gets the English catalog
    assert second["lang"] == "en" and second["status"] == "Listening" and second["talk"] == "Hold to talk"


# --- the states, in order ----------------------------------------------------------------------------------------------------


def test_the_screen_goes_through_its_states_in_order(scenario: Scenario) -> None:
    names = [phase for phase, at in scenario.phases() if at <= scenario.marker("turn_one_done")]
    assert names == ["idle", "connecting", "listening", "thinking", "speaking", "listening"]


def test_every_state_the_screen_showed_is_one_of_the_nine(scenario: Scenario) -> None:
    known = {"idle", "connecting", "listening", "thinking", "speaking", "offline", "blocked", "fenced", "ended"}
    for page in ("tablet", "second"):
        shown = {phase for phase, _ in scenario.phases(page)}
        assert shown <= known
    assert {"idle", "connecting", "listening", "thinking", "speaking", "offline", "fenced"} <= {phase for phase, _ in scenario.phases()}


def test_the_microphone_is_open_only_while_the_lesson_is_live(scenario: Scenario) -> None:
    report = scenario.report
    assert report["micOpenAfterStart"] == "true"
    assert report["offline"]["mic"] == "false" and report["fenced"]["mic"] == "false"
    tablet = report["pages"]["tablet"]
    assert len(tablet["gum"]) == 2, "one microphone for each time the lesson went live (the start and the reconnection)"
    assert len(report["pages"]["second"]["gum"]) == 1


def test_the_microphone_is_asked_for_as_audio_only_with_the_browsers_echo_cancellation(scenario: Scenario) -> None:
    for page in ("tablet", "second"):
        entry = scenario.report["pages"][page]
        for constraints in entry["gum"]:
            assert list(constraints) == ["audio"]  # no other kind of media: the camera is never asked for
            assert constraints["audio"] == {"echoCancellation": True, "noiseSuppression": True, "autoGainControl": True, "channelCount": 1}
        for settings in entry["gumSettings"]:
            assert settings[0]["echoCancellation"] is True and settings[0]["noiseSuppression"] is True and settings[0]["autoGainControl"] is True


# --- frames reached the server -------------------------------------------------------------------------------------------------


def test_the_childs_audio_reached_the_gateway_in_frames_it_accepts(scenario: Scenario) -> None:
    first = scenario.sockets()[0]
    assert first["sent"][0]["type"] == "hello" and first["sent"][0]["has_token"] is True  # hello opens every connection
    binary = [frame for frame in first["sent"] if frame["kind"] == "binary"]
    assert len(binary) > 300
    assert {frame["bytes"] for frame in binary} == {640}  # 20 ms of 16 kHz PCM16, a whole number of the gateway's 10 ms
    span_s = (binary[-1]["at"] - binary[0]["at"]) / 1000
    assert 0.7 * span_s * 50 <= len(binary) <= 1.3 * span_s * 50, "the microphone's frames come at 50 a second, without gaps"
    state = scenario.server.state()
    assert state["recognitions"] >= 5 and state["recognition_sample_rates"] == [16_000]
    assert state["protocol_errors"] == 0 and state["auth_failures"] == 0 and state["open_timeouts"] == 0


def test_the_fake_microphone_is_the_only_source_and_every_utterance_is_a_window_of_the_synthetic_loop(scenario: Scenario) -> None:
    flags = scenario.report["chromiumArgs"]
    assert "--use-fake-device-for-media-stream" in flags and "--use-fake-ui-for-media-stream" in flags
    assert f"--use-file-for-fake-audio-capture={scenario.wav}" in flags
    loop = loop_envelope()
    heard = scenario.server.rig.recognizer.received
    assert len(heard) >= 5
    voiced = 0
    for pcm in heard:
        assert len(pcm) % 2 == 0 and len(pcm) <= 60 * 16_000 * 2
        envelope = envelope_of(pcm)
        if max(envelope) == 0:
            continue  # the loop's quiet stretches: what the tap-to-talk button sends when it is held in a quiet moment
        assert correlation(loop, envelope) > 0.6, "audio that is not the generated loop reached the gateway"
        voiced += 1
    assert voiced >= 4, "the speech-like bursts of the loop did not reach the gateway"


def test_nothing_but_hello_and_the_talk_button_was_said_in_text_and_the_token_was_said_once_per_connection(scenario: Scenario) -> None:
    ids = []
    for page in ("tablet", "second"):
        for socket in scenario.sockets(page):
            texts = [frame for frame in socket["sent"] if frame["kind"] == "text"]
            assert texts[0]["type"] == "hello" and texts[0]["keys"] == ["type", "session_token", "connection_id"]
            ids.append(texts[0]["connection_id"])
            for frame in texts[1:]:
                assert frame["type"] == "talk_button" and frame["keys"] == ["type", "state"] and frame["state"] in {"down", "up"}
                assert frame["has_token"] is None
    assert len(ids) == len(set(ids)) == 3 and all(UUID7.match(i) for i in ids), "a new UUIDv7 connection id for every connection"
    assert scenario.server.state()["connection_ids"][:3] == [ids[0], ids[1], ids[2]]


# --- the tutor's audio ------------------------------------------------------------------------------------------------------


def test_the_tutors_audio_was_scheduled_for_playback_whole_and_back_to_back(scenario: Scenario) -> None:
    window = (scenario.marker("turn_one"), scenario.marker("turn_one_done"))
    starts = [s for s in scenario.sources() if s["kind"] == "start" and window[0] <= s["at"] <= window[1]]
    assert len(starts) >= 10
    # the answer is 600 ms of tone; the synthesizer cut it into chunks of irregular sizes, many ending mid-sample: all of it was scheduled
    assert sum(s["duration"] for s in starts) == pytest.approx(0.6, abs=0.01)
    for before, after in itertools.pairwise(starts):
        assert after["when"] >= before["when"] + before["duration"] - 0.001, "two chunks overlap"
        assert after["when"] - (before["when"] + before["duration"]) < 0.1, "a gap in the tutor's voice"
    assert all(s["when"] >= s["now"] for s in starts)
    assert not [s for s in scenario.sources() if s["kind"] == "stop" and window[0] <= s["at"] <= window[1]], "the sentence was cut"


def test_the_screen_speaks_for_as_long_as_the_answer_lasts_and_not_much_longer(scenario: Scenario) -> None:
    phases = scenario.phases()
    speaking = next(at for phase, at in phases if phase == "speaking")
    listening = next(at for phase, at in phases if phase == "listening" and at > speaking)
    assert 500 <= listening - speaking <= 2000  # 600 ms of speech, the lead before the first chunk, the tail


# --- barge-in ------------------------------------------------------------------------------------------------------------------


def _after(phases: list[tuple[str, int]], name: str, since: int, default: float | None = None) -> float:
    found = next((at for phase, at in phases if phase == name and at > since), default)
    assert found is not None, f"the screen never showed {name} after {since}"
    return found


def test_barge_in_by_the_childs_voice_stops_the_tutor_at_once(scenario: Scenario) -> None:
    phases = scenario.phases()
    speaking = _after(phases, "speaking", scenario.marker("barge_in_start"))
    listening = _after(phases, "listening", speaking)
    assert listening - speaking < 4000, "the tutor spoke on for a long time after the child spoke"
    entry = scenario.report["synthesisPacedLong"]
    assert entry["cancelled"] and not entry["finished"] and entry["sent_bytes"] < entry["total_bytes"] * 0.6  # 7.2 s of speech, stopped early
    gateway_listening = next(f["at"] for f in scenario.sockets()[0]["received"] if f["kind"] == "text" and f.get("state") == "listening" and f["at"] > speaking)
    assert abs(listening - gateway_listening) < 150, "the screen did not follow the gateway's word at once"
    stops = [s["at"] for s in scenario.sources() if s["kind"] == "stop" and gateway_listening - 100 <= s["at"] <= gateway_listening + 150]
    assert stops, "the tutor's queued audio was not stopped"
    next_speaking = _after(phases, "speaking", listening, default=float("inf"))
    starts_after = [s for s in scenario.sources() if s["kind"] == "start" and gateway_listening + 150 < s["at"] < next_speaking]
    assert not starts_after, "audio of the stopped sentence was played after the barge-in"
    sent_while_speaking = [f for f in scenario.sockets()[0]["sent"] if f["kind"] == "binary" and speaking <= f["at"] <= listening]
    assert len(sent_while_speaking) >= 0.6 * (listening - speaking) / 20, "the microphone went quiet while the tutor spoke: the gateway could not hear a barge-in"


def test_a_sentence_that_the_gateway_sent_at_once_is_played_out_and_is_cut_when_the_child_speaks_over_it(scenario: Scenario) -> None:
    phases = scenario.phases()
    speaking = _after(phases, "speaking", scenario.marker("tail_start"))
    page_listening = _after(phases, "listening", speaking)
    received = scenario.sockets()[0]["received"]
    gateway_listening = next(f["at"] for f in received if f["kind"] == "text" and f.get("state") == "listening" and f["at"] > speaking - 50)
    assert scenario.report["synthesisFastLong"]["finished"], "the gateway sent the whole sentence"
    held = page_listening - gateway_listening
    assert 600 <= held <= 4000, f"the tablet held the sentence for {held} ms after the gateway had finished sending it"  # a flush at once would show about 60
    starts = [s for s in scenario.sources() if s["kind"] == "start" and speaking - 50 <= s["at"] <= page_listening]
    assert sum(s["duration"] for s in starts) == pytest.approx(4.8, abs=0.02), "the whole sentence was queued"
    stops = [s["at"] for s in scenario.sources() if s["kind"] == "stop" and page_listening - 150 <= s["at"] <= page_listening + 150]
    assert stops, "the tail was not cut when the child spoke over it"
    assert not [s for s in scenario.sources() if s["kind"] == "stop" and gateway_listening - 50 <= s["at"] < page_listening - 400], "it was cut before the child spoke"
    sent = [f for f in scenario.sockets()[0]["sent"] if f["kind"] == "binary" and gateway_listening <= f["at"] <= page_listening]
    assert len(sent) >= 0.5 * held / 20, "the stream to the gateway has to go on during the tail (silence in place of the tablet's own voice)"


# --- tap to talk -----------------------------------------------------------------------------------------------------------------


def test_tap_to_talk_says_down_and_up_and_the_held_utterance_is_recognized(scenario: Scenario) -> None:
    report = scenario.report
    assert report["talkPressed"] == "true" and report["talkReleased"] == "false"
    buttons = [(f["at"], f["state"]) for f in scenario.sockets()[0]["sent"] if f["kind"] == "text" and f["type"] == "talk_button"]
    assert [state for _, state in buttons][:2] == ["down", "up"]
    first_down, first_up = buttons[0][0], buttons[1][0]
    assert first_up - first_down >= 600
    assert scenario.marker("talk_press") - 100 <= first_down <= scenario.marker("talk_release")
    thinking = _after(scenario.phases(), "thinking", scenario.marker("talk_press"))
    assert thinking - first_up < 2000, "the utterance held by the button was not recognized"


def test_barge_in_by_the_button_is_immediate_and_explicit(scenario: Scenario) -> None:
    press, listening = scenario.marker("button_barge_in"), scenario.marker("button_barge_in_listening")
    assert listening - press < 300, "the screen waited for the gateway to listen"
    down = next(f["at"] for f in scenario.sockets()[0]["sent"] if f["kind"] == "text" and f.get("state") == "down" and f["at"] >= press - 10)
    assert down - press < 100
    entry = scenario.report["synthesisPacedButton"]
    assert entry["cancelled"] and entry["sent_bytes"] < entry["total_bytes"] * 0.15
    stops = [s for s in scenario.sources() if s["kind"] == "stop" and press - 10 <= s["at"] <= press + 300]
    assert stops, "the audio was not stopped on the press"


# --- the picture card -------------------------------------------------------------------------------------------------------------


def test_the_picture_card_shows_the_picture_with_no_caption_and_goes_when_cleared(scenario: Scenario) -> None:
    report = scenario.report
    shown = report["picture"]
    assert (shown["src"], shown["alt"], shown["text"], shown["label"]) == ("/pictures/apple-1", "", "", "그림 카드")  # no caption, no word
    assert report["pictureLoaded"] == {"complete": True, "width": 64, "height": 64}
    assert report["pictureMissing"] == {"empty": True, "images": 0}  # a picture that cannot be loaded leaves an empty frame
    requested = [r["url"] for r in scenario.report["pages"]["tablet"]["requests"] if "/pictures/" in r["url"]]
    assert requested == [f"{scenario.server.base}/pictures/apple-1", f"{scenario.server.base}/pictures/missing-1"]


# --- the network goes -----------------------------------------------------------------------------------------------------------------


def test_the_tablet_goes_offline_and_comes_back_with_a_new_connection(scenario: Scenario) -> None:
    phases = scenario.phases()
    drop = scenario.marker("drop")
    after = [(p, a) for p, a in phases if a >= drop - 20]
    names = [p for p, _ in after]
    assert names.index("offline") < names.index("listening")
    offline = scenario.report["offline"]
    assert offline["notice"] == KOREAN_OFFLINE and offline["mic"] == "false" and offline["buttons"] == 0
    reconnected = scenario.marker("reconnected") - drop
    assert reconnected < 3000, f"{reconnected} ms to come back"
    sockets = scenario.sockets()
    assert len(sockets) == 2 and sockets[0]["closedAt"] is not None
    assert sockets[1]["sent"][0]["type"] == "hello" and sockets[1]["sent"][0]["connection_id"] != sockets[0]["sent"][0]["connection_id"]


# --- fencing --------------------------------------------------------------------------------------------------------------------------


def test_a_second_connection_fences_the_first_which_says_so_and_stays_closed(scenario: Scenario) -> None:
    fenced = scenario.report["fenced"]
    assert fenced == {"notice": KOREAN_FENCED, "mic": "false", "buttons": 0, "phase": "fenced"}
    after = scenario.report["afterFence"]
    assert after["connectionsOpened"] == 1, "a fenced tablet reconnected (only the second tablet's connection was opened)"
    assert after["firstPhase"] == "fenced" and after["secondPhase"] != "fenced"
    last = scenario.sockets()[-1]
    assert any(f["kind"] == "text" and f["type"] == "closed" and f["reason"] == "fenced" for f in last["received"])
    assert last["closedAt"] is not None
    fence = scenario.marker("fenced")
    assert len(scenario.sockets()) == 2, "the fenced tablet opened another socket"
    assert not any(f["at"] > fence for f in last["sent"] if f["kind"] == "text"), "a fenced tablet said something more"
    assert scenario.phases()[-1][0] == "fenced"


def test_a_page_that_goes_to_the_background_stops_the_lesson_and_waits_for_a_tap(scenario: Scenario) -> None:
    assert scenario.report["background"] == {"phase": "idle", "mic": "false", "start": True, "talk": False}
    second = scenario.sockets("second")[0]
    assert second["closedAt"] is not None, "the connection was left open in the background"
    assert scenario.marker("background") < second["closedAt"] < scenario.marker("background_idle") + 500
    assert "ended" in scenario.server.state()["connections_closed"]


# --- motion and touch --------------------------------------------------------------------------------------------------------------------


def test_the_character_moves_and_stops_moving_for_a_child_who_has_asked_for_less(scenario: Scenario) -> None:
    assert scenario.report["motionNormal"] == "talk"
    reduced = scenario.report["motionReduced"]
    assert reduced["query"] is True and reduced["mouth"] == "none" and reduced["body"] == "none"
    assert reduced["mouthShown"] == "block", "without motion the pose still says speaking: the mouth is open"


def test_the_buttons_are_at_least_96_px_in_both_orientations(scenario: Scenario) -> None:
    report = scenario.report
    for name in ("startRect", "talkRectLandscape", "talkRectPortrait"):
        assert report[name]["width"] >= 96 and report[name]["height"] >= 96, name


def test_everything_fits_on_the_screen_in_every_state_and_orientation_and_nothing_scrolls(scenario: Scenario) -> None:
    fits = scenario.report["fit"]
    assert set(fits) == {"idle", "listening", "portrait", "portraitPicture", "landscapePicture", "fenced"}
    for name, fit in fits.items():
        width, height = fit["viewport"]
        assert fit["scroll"][0] <= width and fit["scroll"][1] <= height, f"{name}: the page scrolls"
        seen = {key: box for key, box in fit["rects"].items() if box is not None}
        assert seen, name
        for key, box in seen.items():
            assert box["left"] >= -1 and box["top"] >= -1 and box["right"] <= width + 1 and box["bottom"] <= height + 1, f"{name}: {key} is cut off {box}"
    assert fits["idle"]["rects"]["start"] is not None and fits["listening"]["rects"]["talk"] is not None
    assert fits["portraitPicture"]["rects"]["picture"] is not None and fits["landscapePicture"]["rects"]["picture"] is not None
    assert fits["fenced"]["rects"]["notice"] is not None
    for name in ("listening", "portrait", "portraitPicture", "landscapePicture"):  # the character stays big enough to be the star of the screen
        assert fits[name]["rects"]["character"]["height"] >= 220, name


# --- the browser asked for and kept nothing else -------------------------------------------------------------------------------------------


def test_the_browser_requested_nothing_but_the_gateway_and_kept_nothing(scenario: Scenario) -> None:
    base = scenario.server.base
    for page in ("tablet", "second"):
        entry = scenario.report["pages"][page]
        assert entry["requests"], "no request was seen: the check would pass vacuously"
        for request in entry["requests"]:
            assert request["url"].startswith(base + "/"), f"a request left for {request['url'].split('/')[2]}"
            assert request["method"] == "GET"
        for socket in entry["ws"]:
            assert socket["url"] == base.replace("http://", "ws://") + "/voice"
        assert entry["storage"] == {"local": 0, "session": 0, "cookie": "", "databases": 0, "caches": 0}, page
        assert entry["violations"] == [], "the page broke its own policy"
        assert entry["errors"] == []
        for message in entry["console"]:
            assert message["url"].endswith("/pictures/missing-1"), f"the page wrote to the console: {message}"  # the browser's own note on the picture that was missing on purpose
    assert scenario.report["pages"]["second"]["console"] == []


def test_the_gateway_saw_a_clean_run(scenario: Scenario) -> None:
    deadline = time.monotonic() + 5
    while scenario.server.state()["live_connections"] and time.monotonic() < deadline:
        time.sleep(0.05)
    state = scenario.server.state()
    assert state["live_connections"] == 0, "a connection was left registered after the browser went"
    assert state["protocol_errors"] == 0 and state["auth_failures"] == 0 and state["open_timeouts"] == 0
    assert state["connections_opened"] == 3 and state["connections_closed"].count("ended") >= 2
