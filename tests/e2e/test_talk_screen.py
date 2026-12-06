"""The talk screen, end to end (006-voice T035, rebuilt by T101 and T105): headless Chromium with a fake microphone against the real gateway.

The built client is served by `create_app(hub, static_dir=...)` on a free port, with the real hub and endpoint behind it, fake
speech vendors, and a scripted tutoring service (`server.py`). The browser's fake microphone plays a synthetic loop (a burst of
speech-like sound every 2.6 s, `synthetic_audio.py`); `talk_screen.cjs` drives three windows with it, plays the parts of the tutor and the
network, and reports what it saw, which this file judges: the screen's states in order, that the learner's audio reached the gateway,
that the tutor's audio was scheduled for playback, that barge-in by voice, by the button, by a typed message and by Stop stops it,
that typed messages arrive whole and are told from pasted ones, that the transcript is a live region with both sides in it, that a refused
microphone leaves a screen that can still be typed to and stopped, that a second window fences the first, that the page reads as
text for a screen reader, that its colors measure at level AA in a light and a dark scheme as the browser painted them, that it fits a
desktop, a tablet and a phone, and that nothing but synthetic audio ever left the browser. Nothing here is a real voice or a real learner.

The scenario runs once per test session (about 45 s with the build); each test judges one part of its report. The tests are
skipped when `node`, `web/node_modules` or the Playwright library is missing, or Chromium cannot be started.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import time
import unicodedata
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

FENCED = "This lesson is continuing in another window. You can close this one."
OFFLINE = "The connection was lost. Reconnecting."
BLOCKED = "The microphone is not available. You can type your replies instead, or allow the microphone and try again."
UUID7 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
def _has_hangul(text: str) -> bool:
    return any(unicodedata.name(c, "").startswith("HANGUL") for c in text)


# what the driver types: made up for the test, and the same strings as in talk_screen.cjs
TYPED_BARGE = "Wait, I think the second premise is false."
DRAFT = "A thought that I have not sent yet."
T1 = "I think the second premise is false."
T2 = "It does not follow from the first premise."
T3 = "First line of my answer.\nSecond line of my answer."
CLOSING_LINE = "Okay, we will stop here."
REPLY = "Why do you think so?"


def many(i: int) -> str:
    return f"Note {i}: a longer remark about why the argument fails, written so that it wraps across several lines on a narrow screen."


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

    def phases(self, page: str = "first") -> list[tuple[str, int]]:
        return [(p["phase"], p["at"]) for p in self.report["pages"][page]["phases"]]

    def sockets(self, page: str = "first") -> list[dict]:
        return self.report["pages"][page]["ws"]

    def sources(self, page: str = "first") -> list[dict]:
        return self.report["pages"][page]["sources"]

    def sent_text(self, type_: str, page: str = "first", socket: int = 0) -> list[dict]:
        return [f for f in self.sockets(page)[socket]["sent"] if f["kind"] == "text" and f["type"] == type_]

    def contributions(self, session: str) -> list[dict]:
        return [c for c in self.server.state()["contributions"] if c["session_id"] == session]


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
        arguments = json.dumps({"base": server.base, "wav": str(wav), "token": "tok-1", "token2": "tok-2", "token3": "tok-3", "out": str(out)})
        done = subprocess.run([node, str(DRIVER), arguments], capture_output=True, text=True, timeout=240, cwd=ROOT)
        elapsed = time.monotonic() - started
        assert out.exists(), f"the driver gave no report (exit {done.returncode}):\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
        report = json.loads(out.read_text(encoding="utf-8"))
        failure = report["failure"]
        if failure is not None and failure["stage"] == "launch":
            pytest.skip(f"Chromium cannot be started here: {failure['message'][:160]}")
        yield Scenario(report, server, elapsed, done.stderr, wav)


# --- the run ---------------------------------------------------------------------------------------------------------------


def test_the_scenario_ran_to_its_end_in_under_two_minutes(scenario: Scenario) -> None:
    assert scenario.report["failure"] is None, f"{scenario.report['failure']}\n{scenario.stderr[-2000:]}"
    assert scenario.marker("done") > scenario.marker("mic_back") > scenario.marker("fenced")
    assert scenario.elapsed < 120, f"the browser half took {scenario.elapsed:.0f} s"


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


def test_the_token_leaves_the_address_at_once_and_the_page_is_english_whatever_the_browsers_language(scenario: Scenario) -> None:
    load = scenario.report["load"]
    assert load["hash"] == "" and "token" not in load["href"] and "tok-" not in load["href"]
    assert load["lang"] == "en" and load["title"] == "Socratic AI Tutor"
    assert scenario.report["idle"]["lines"] == ["Socratic AI Tutor", "Microphone off", "Ready to start", "Start"]  # the screen's only words before the lesson
    second = scenario.report["secondScreen"]  # a browser whose language is French gets the same English page
    assert second == {"lang": "en", "status": "Listening", "talk": "Hold to talk", "languages": ["fr-FR"]}
    assert "The microphone is not available." in scenario.report["blockedReading"]["lines"][3]  # and so does one whose language is German
    for reading in ("idle", "live", "blockedReading"):
        assert not _has_hangul("\n".join(scenario.report[reading]["lines"])), reading


# --- what a reader of the page finds ------------------------------------------------------------------------------------------


def test_the_page_reads_as_text_and_every_control_has_a_name_that_is_its_own_text(scenario: Scenario) -> None:
    idle = scenario.report["idle"]["tree"]
    assert 'heading "Socratic AI Tutor" [level=1]' in idle and "status: Ready to start" in idle and 'button "Start"' in idle
    live = scenario.report["live"]["tree"]
    for fragment in (
        'heading "Socratic AI Tutor" [level=1]',
        "paragraph: Microphone on",
        "status: Listening",
        'button "Transcript"',
        'textbox "Type a message"',
        'button "Send" [disabled]',
        'button "Hold to talk"',
        'button "Stop"',
    ):
        assert fragment in live, fragment
    for reading in ("idle", "live", "blockedReading"):
        tree = scenario.report[reading]["tree"]
        assert not re.search(r'^\s*- (?:button|textbox|link)(?! ")', tree, re.MULTILINE), f"a control without a name in {reading}"
        assert "img" not in tree and "image" not in tree  # no picture to describe
    assert scenario.report["blockedReading"]["tree"].count("status:") == 1  # the notice is announced once, politely


def test_the_keyboard_reaches_everything_in_the_order_of_the_page_and_shows_where_it_is(scenario: Scenario) -> None:
    order = scenario.report["tabOrder"]
    assert [stop["id"] for stop in order] == ["transcript-toggle", "typed-text", "talk", "stop"]  # the disabled Send is skipped
    for stop in order:
        assert stop["outlineStyle"] == "solid" and float(stop["outlineWidth"].removesuffix("px")) >= 2, stop


# --- the states, in order ----------------------------------------------------------------------------------------------------


def test_the_screen_goes_through_its_states_in_order(scenario: Scenario) -> None:
    names = [phase for phase, at in scenario.phases() if at <= scenario.marker("turn_one_done")]
    assert names == ["idle", "connecting", "listening", "thinking", "speaking", "listening"]


def test_every_state_the_screen_showed_is_one_of_the_nine(scenario: Scenario) -> None:
    known = {"idle", "connecting", "listening", "thinking", "speaking", "offline", "blocked", "fenced", "ended"}
    for page in ("first", "second", "third"):
        shown = {phase for phase, _ in scenario.phases(page)}
        assert shown <= known
    assert {"idle", "connecting", "listening", "thinking", "speaking", "offline", "fenced"} <= {phase for phase, _ in scenario.phases()}
    assert "blocked" in {phase for phase, _ in scenario.phases("third")}


def test_the_microphone_is_open_only_while_the_lesson_is_live(scenario: Scenario) -> None:
    report = scenario.report
    assert report["micOpenAfterStart"] == "true"
    assert report["offline"]["mic"] == "false" and report["fenced"]["mic"] == "false" and report["blocked"]["mic"] == "false"
    assert len(report["pages"]["first"]["gum"]) == 2, "one microphone for each time the lesson went live (the start and the reconnection)"
    assert len(report["pages"]["second"]["gum"]) == 1
    assert len(report["pages"]["third"]["gum"]) == 2, "refused at the start, asked for again only when the learner chose to try again"
    assert report["recovered"]["mic"] == "true"


def test_the_microphone_is_asked_for_as_audio_only_with_the_browsers_echo_cancellation(scenario: Scenario) -> None:
    for page in ("first", "second", "third"):
        entry = scenario.report["pages"][page]
        for constraints in entry["gum"]:
            assert list(constraints) == ["audio"]  # no other kind of media: the camera is never asked for
            assert constraints["audio"] == {"echoCancellation": True, "noiseSuppression": True, "autoGainControl": True, "channelCount": 1}
        for settings in entry["gumSettings"]:
            assert settings[0]["echoCancellation"] is True and settings[0]["noiseSuppression"] is True and settings[0]["autoGainControl"] is True


# --- frames reached the server -------------------------------------------------------------------------------------------------


def test_the_learners_audio_reached_the_gateway_in_frames_it_accepts(scenario: Scenario) -> None:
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
            continue  # the loop's quiet stretches: what the hold-to-talk button sends when it is held in a quiet moment
        assert correlation(loop, envelope) > 0.6, "audio that is not the generated loop reached the gateway"
        voiced += 1
    assert voiced >= 4, "the speech-like bursts of the loop did not reach the gateway"


def test_the_page_sends_only_hello_the_talk_button_text_and_stop_and_the_token_once_per_connection(scenario: Scenario) -> None:
    shapes = {"talk_button": ["type", "state"], "text": ["type", "text", "pasted"], "stop": ["type"]}
    ids = []
    for page in ("first", "second", "third"):
        for socket in scenario.sockets(page):
            texts = [frame for frame in socket["sent"] if frame["kind"] == "text"]
            assert texts[0]["type"] == "hello" and texts[0]["keys"] == ["type", "session_token", "connection_id"]
            ids.append(texts[0]["connection_id"])
            for frame in texts[1:]:
                assert frame["keys"] == shapes[frame["type"]], frame["type"]
                assert frame["has_token"] is None
                if frame["type"] == "talk_button":
                    assert frame["state"] in {"down", "up"}
    assert len(ids) == len(set(ids)) == 4 and all(UUID7.match(i) for i in ids), "a new UUIDv7 connection id for every connection"
    assert set(scenario.server.state()["connection_ids"][:4]) == set(ids)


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


def test_barge_in_by_the_learners_voice_stops_the_tutor_at_once(scenario: Scenario) -> None:
    phases = scenario.phases()
    speaking = _after(phases, "speaking", scenario.marker("barge_in_start"))
    listening = _after(phases, "listening", speaking)
    assert listening - speaking < 4000, "the tutor spoke on for a long time after the learner spoke"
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


def test_a_sentence_that_the_gateway_sent_at_once_is_played_out_and_is_cut_when_the_learner_speaks_over_it(scenario: Scenario) -> None:
    phases = scenario.phases()
    speaking = _after(phases, "speaking", scenario.marker("tail_start"))
    page_listening = _after(phases, "listening", speaking)
    received = scenario.sockets()[0]["received"]
    gateway_listening = next(f["at"] for f in received if f["kind"] == "text" and f.get("state") == "listening" and f["at"] > speaking - 50)
    assert scenario.report["synthesisFastLong"]["finished"], "the gateway sent the whole sentence"
    held = page_listening - gateway_listening
    assert 600 <= held <= 4000, f"the page held the sentence for {held} ms after the gateway had finished sending it"  # a flush at once would show about 60
    starts = [s for s in scenario.sources() if s["kind"] == "start" and speaking - 50 <= s["at"] <= page_listening]
    assert sum(s["duration"] for s in starts) == pytest.approx(4.8, abs=0.02), "the whole sentence was queued"
    stops = [s["at"] for s in scenario.sources() if s["kind"] == "stop" and page_listening - 150 <= s["at"] <= page_listening + 150]
    assert stops, "the tail was not cut when the learner spoke over it"
    assert not [s for s in scenario.sources() if s["kind"] == "stop" and gateway_listening - 50 <= s["at"] < page_listening - 400], "it was cut before the learner spoke"
    sent = [f for f in scenario.sockets()[0]["sent"] if f["kind"] == "binary" and gateway_listening <= f["at"] <= page_listening]
    assert len(sent) >= 0.5 * held / 20, "the stream to the gateway has to go on during the tail (silence in place of the page's own voice)"


# --- hold to talk -------------------------------------------------------------------------------------------------------------------


def test_hold_to_talk_by_pointer_says_down_and_up_and_the_held_utterance_is_recognized(scenario: Scenario) -> None:
    report = scenario.report
    assert report["talkPressed"] == "true" and report["talkReleased"] == "false"
    buttons = [(f["at"], f["state"]) for f in scenario.sent_text("talk_button")]
    assert [state for _, state in buttons][:2] == ["down", "up"]
    first_down, first_up = buttons[0][0], buttons[1][0]
    assert first_up - first_down >= 600
    assert scenario.marker("talk_press") - 100 <= first_down <= scenario.marker("talk_release")
    assert report["buttonRecognized"] == 1, "the utterance held by the button was not recognized, once"  # pressed with nothing else open: the only utterance


def test_hold_to_talk_works_from_the_keyboard_with_the_space_key_held(scenario: Scenario) -> None:
    report = scenario.report
    assert report["keyPressed"] == "true" and report["keyReleased"] == "false"
    buttons = [(f["at"], f["state"]) for f in scenario.sent_text("talk_button")]
    assert [state for _, state in buttons][2:4] == ["down", "up"]  # the second press of the scenario
    down, up = buttons[2][0], buttons[3][0]
    assert scenario.marker("key_press") - 50 <= down <= scenario.marker("key_release")
    assert up - down >= 600 and up >= scenario.marker("key_release") - 50
    assert report["keyRecognized"] == 1, "the utterance held by the key was not recognized, once"


def test_barge_in_by_the_button_is_immediate_and_explicit(scenario: Scenario) -> None:
    press, listening = scenario.marker("button_barge_in"), scenario.marker("button_barge_in_listening")
    assert listening - press < 300, "the screen waited for the gateway to listen"
    down = next(f["at"] for f in scenario.sockets()[0]["sent"] if f["kind"] == "text" and f.get("state") == "down" and f["at"] >= press - 10)
    assert down - press < 100
    entry = scenario.report["synthesisPacedButton"]
    assert entry["cancelled"] and entry["sent_bytes"] < entry["total_bytes"] * 0.15
    stops = [s for s in scenario.sources() if s["kind"] == "stop" and press - 10 <= s["at"] <= press + 300]
    assert stops, "the audio was not stopped on the press"


# --- typed input ------------------------------------------------------------------------------------------------------------------------


def test_a_typed_message_stops_the_tutor_at_once_and_reaches_the_gateway_whole_and_marked_as_typed(scenario: Scenario) -> None:
    press = scenario.marker("typed_barge_in")
    entry = scenario.report["synthesisPacedTyped"]
    assert entry["cancelled"] and not entry["finished"] and entry["sent_bytes"] < entry["total_bytes"] * 0.15  # 7.2 s of speech, stopped in the first half second
    stops = [s for s in scenario.sources() if s["kind"] == "stop" and press - 10 <= s["at"] <= press + 300]
    assert stops, "the audio was not stopped by the typed message"
    frames = [f for f in scenario.sent_text("text") if f["at"] >= press - 10]
    assert frames[0]["text"] == TYPED_BARGE and frames[0]["pasted"] is False and frames[0]["keys"] == ["type", "text", "pasted"]
    assert frames[0]["at"] - press < 300
    assert _after(scenario.phases(), "thinking", press - 10) - press < 600, "the screen did not turn to the gateway's word that it was thinking"
    assert scenario.report["typedFieldAfter"] == {"value": "", "disabled": False}  # the field is empty again once the message has gone
    typed = [c for c in scenario.contributions("session-1") if c["modality"] == "typed"]
    assert typed == [{"modality": "typed", "pasted": False, "control": None, "length": len(TYPED_BARGE), "session_id": "session-1"}]
    echoed = [f for f in scenario.sockets()[0]["received"] if f.get("type") == "caption" and f["modality"] == "typed"]
    assert [(f["speaker"], f["caption_text"]) for f in echoed] == [("learner", TYPED_BARGE)], "the caption of what the tutoring service received"


def test_typing_works_with_the_microphone_refused_and_the_page_tells_a_pasted_message_from_a_typed_one(scenario: Scenario) -> None:
    report = scenario.report
    third = scenario.contributions("session-3")
    assert [(c["modality"], c["pasted"], c["length"]) for c in third[:3]] == [("typed", False, len(T1)), ("typed", True, len(T2)), ("typed", False, len(T3))]
    frames = scenario.sent_text("text", "third")
    assert [(f["text"], f["pasted"]) for f in frames[:3]] == [(T1, False), (T2, True), (T3, False)]  # the paste was by event, then typed over: still pasted
    assert report["thirdFieldAfterFirst"] == {"value": "", "disabled": False}
    assert report["afterShiftEnter"] == {"value": "First line of my answer.\n", "disabled": False}  # Shift and Enter start a line and send nothing


def test_a_message_of_white_space_cannot_be_sent_and_what_was_typed_stays(scenario: Scenario) -> None:
    blank = scenario.report["blank"]
    assert blank == {"sendDisabled": True, "after": {"value": "   ", "disabled": False}, "delivered": 0}
    assert not [f for f in scenario.sent_text("text", "third") if f["text"].strip() == ""]


def test_a_draft_survives_a_lost_connection_and_cannot_be_sent_while_it_is_lost(scenario: Scenario) -> None:
    offline = scenario.report["offline"]
    assert offline["typed"] == {"value": DRAFT, "disabled": True} and offline["send"] is True
    assert scenario.report["afterReconnect"] == {"value": DRAFT, "disabled": False}
    assert DRAFT not in [f["text"] for page in ("first", "second", "third") for socket in scenario.sockets(page) for f in socket["sent"] if f["kind"] == "text"]


# --- Stop -------------------------------------------------------------------------------------------------------------------------------


def test_stop_ends_the_tutors_turn_at_once_the_gateway_hears_one_control_and_the_closing_line_is_spoken(scenario: Scenario) -> None:
    press = scenario.marker("stop_press")
    assert scenario.report["stopImmediate"] == {"status": "Ending the lesson", "disabled": True}  # said in words, and offered once
    entry = scenario.report["synthesisPacedStop"]
    assert entry["cancelled"] and entry["sent_bytes"] < entry["total_bytes"] * 0.15
    stops = [s for s in scenario.sources() if s["kind"] == "stop" and press - 10 <= s["at"] <= press + 300]
    assert stops, "the audio was not stopped by Stop"
    frames = [f for f in scenario.sent_text("stop") if f["at"] >= press - 10]
    assert len(frames) == 1 and frames[0]["keys"] == ["type"] and frames[0]["at"] - press < 300
    controls = [c for c in scenario.contributions("session-1") if c["modality"] == "control"]
    assert controls == [{"modality": "control", "pasted": None, "control": "stop", "length": 0, "session_id": "session-1"}]
    state = scenario.server.state()
    closing = [event for event, entry in state["synthesis"].items() if event.startswith("stop-reply-") and entry["finished"]]
    assert closing, "the closing line was not spoken"
    captions = [f for f in scenario.sockets()[0]["received"] if f.get("type") == "caption" and f["at"] >= press - 10]
    assert ("tutor", CLOSING_LINE) in [(f["speaker"], f["caption_text"]) for f in captions]
    assert not [f for f in captions if f["speaker"] == "learner" and f["modality"] == "typed"], "a control has no words to show"


def test_stop_works_with_the_microphone_refused(scenario: Scenario) -> None:
    press = scenario.marker("blocked_stop")
    assert scenario.report["blockedStopImmediate"] == {"status": "Ending the lesson", "disabled": True}
    entry = scenario.report["synthesisBlockedStop"]
    assert entry["cancelled"] and entry["sent_bytes"] < entry["total_bytes"] * 0.15
    controls = [c for c in scenario.contributions("session-3") if c["modality"] == "control"]
    assert len(controls) == 1 and controls[0]["control"] == "stop"
    assert [f["at"] - press < 300 for f in scenario.sent_text("stop", "third")] == [True]
    assert scenario.marker("blocked_stop_done") > press


# --- the transcript ----------------------------------------------------------------------------------------------------------------------


def test_the_transcript_is_hidden_until_it_is_asked_for_and_is_a_live_region_when_it_is_shown(scenario: Scenario) -> None:
    report = scenario.report
    assert report["transcriptHidden"] == {"present": False, "expanded": "false"}
    assert report["transcriptShown"] == {"expanded": "true", "role": "log", "live": "polite", "relevant": "additions", "label": "Transcript", "tabindex": "0"}
    assert report["transcriptClosedAgain"] == {"present": False, "expanded": "false"}  # and the page keeps nothing of it when it is hidden


def test_the_transcript_shows_both_sides_in_order_with_the_typed_lines_marked_and_the_line_breaks_kept(scenario: Scenario) -> None:
    first = scenario.report["transcriptAfterTurn"]
    assert [(line["speaker"], line["modality"], line["who"], line["how"]) for line in first] == [("learner", "voice", "You", None), ("tutor", "", "Tutor", None)]
    assert first[0]["said"] and first[1]["said"] == "Great job!"
    spoken = "p" * 120
    typed = {"speaker": "learner", "modality": "typed", "who": "You", "how": "typed"}
    tutor = {"speaker": "tutor", "modality": "", "who": "Tutor", "how": None}
    assert scenario.report["transcriptBlocked"] == [
        {**typed, "said": T1},
        {**tutor, "said": REPLY},
        {**typed, "said": T2},
        {**tutor, "said": REPLY},
        {**typed, "said": T3},  # the two lines of it are two lines on the screen
        {**tutor, "said": REPLY},
        {**tutor, "said": spoken},  # a sentence that was stopped is in it: it was said as far as it went
        {**tutor, "said": CLOSING_LINE},
    ]


def test_a_long_conversation_scrolls_inside_the_transcript_and_follows_the_newest_line(scenario: Scenario) -> None:
    lines = scenario.report["longTranscript"]
    assert len(lines) == 8 + 14
    assert [line["said"] for line in lines[8:]] == [many(i) for i in range(1, 15)]
    fit = scenario.report["fit"]["longTranscript"]
    box = fit["transcriptBox"]
    assert box["scrollHeight"] > 3 * box["clientHeight"], "the conversation did not outgrow its region"
    assert box["scrollTop"] + box["clientHeight"] >= box["scrollHeight"] - 2, "the transcript did not follow the newest line"
    assert fit["scroll"] == fit["viewport"], "the page scrolled as well"


# --- a refused microphone -----------------------------------------------------------------------------------------------------------------


def test_a_refused_microphone_leaves_the_connection_and_a_screen_that_can_be_typed_to_stopped_and_retried(scenario: Scenario) -> None:
    blocked = scenario.report["blocked"]
    assert blocked == {
        "notice": BLOCKED,
        "mic": "false",
        "buttons": ["Transcript", "Send", "Try the microphone again", "Stop"],
        "talk": False,
        "typed": {"disabled": False},
        "status": None,  # nothing listens for a voice here, so it does not say "Listening"
    }
    recovered = scenario.report["recovered"]
    assert recovered["phase"] in {"listening", "thinking", "speaking"} and recovered["mic"] == "true" and recovered["talk"] is True and recovered["retry"] is False
    assert recovered["typed"] == {"value": DRAFT, "disabled": False}, "the draft was lost when the microphone came back"
    assert recovered["connectionsOpened"] == 0, "trying the microphone again re-opened the connection"
    assert len(scenario.sockets("third")) == 1


# --- the network goes -----------------------------------------------------------------------------------------------------------------------


def test_the_page_goes_offline_and_comes_back_with_a_new_connection(scenario: Scenario) -> None:
    phases = scenario.phases()
    drop = scenario.marker("drop")
    after = [(p, a) for p, a in phases if a >= drop - 20]
    names = [p for p, _ in after]
    assert names.index("offline") < names.index("listening")
    offline = scenario.report["offline"]
    assert offline["notice"] == OFFLINE and offline["mic"] == "false"
    assert offline["buttons"] == ["Transcript", "Send"], "nothing to press while the connection is being restored but the transcript"
    reconnected = scenario.marker("reconnected") - drop
    assert reconnected < 3000, f"{reconnected} ms to come back"
    sockets = scenario.sockets()
    assert len(sockets) == 2 and sockets[0]["closedAt"] is not None
    assert sockets[1]["sent"][0]["type"] == "hello" and sockets[1]["sent"][0]["connection_id"] != sockets[0]["sent"][0]["connection_id"]


# --- fencing --------------------------------------------------------------------------------------------------------------------------------


def test_a_second_connection_fences_the_first_which_says_so_and_stays_closed(scenario: Scenario) -> None:
    fenced = scenario.report["fenced"]
    assert fenced == {"notice": FENCED, "mic": "false", "buttons": ["Transcript"], "typedForm": False, "phase": "fenced"}
    after = scenario.report["afterFence"]
    assert after["connectionsOpened"] == 1, "a fenced window reconnected (only the second window's connection was opened)"
    assert after["firstPhase"] == "fenced" and after["secondPhase"] != "fenced"
    last = scenario.sockets()[-1]
    assert any(f["kind"] == "text" and f["type"] == "closed" and f["reason"] == "fenced" for f in last["received"])
    assert last["closedAt"] is not None
    fence = scenario.marker("fenced")
    assert len(scenario.sockets()) == 2, "the fenced window opened another socket"
    assert not any(f["at"] > fence for f in last["sent"] if f["kind"] == "text"), "a fenced window said something more"
    assert scenario.phases()[-1][0] == "fenced"


def test_a_page_that_goes_to_the_background_stops_the_lesson_and_waits_for_a_tap(scenario: Scenario) -> None:
    assert scenario.report["background"] == {"phase": "idle", "mic": "false", "start": True, "talk": False, "typedForm": False}
    second = scenario.sockets("second")[0]
    assert second["closedAt"] is not None, "the connection was left open in the background"
    assert scenario.marker("background") < second["closedAt"] < scenario.marker("background_idle") + 500
    assert "ended" in scenario.server.state()["connections_closed"]


# --- calm: motion, size, contrast ------------------------------------------------------------------------------------------------------------


def test_the_state_dot_breathes_while_the_tutor_speaks_and_stops_for_a_learner_who_has_asked_for_less(scenario: Scenario) -> None:
    assert scenario.report["motionNormal"] == "breathe"
    reduced = scenario.report["motionReduced"]
    assert reduced == {"dot": "none", "query": True, "status": "Speaking"}  # without motion the state is still told in words


def test_there_is_no_picture_and_no_drawing_but_the_microphones_pictogram_which_is_hidden_from_a_screen_reader(scenario: Scenario) -> None:
    for name, fit in scenario.report["fit"].items():
        assert fit["media"] == 0, name
        assert fit["pictograms"] and all(hidden == "true" for hidden in fit["pictograms"]), name


FITS_WITHOUT_SCROLLING = ("idle", "listening", "transcriptOpen", "portrait", "phone", "fenced", "blocked", "longTranscript")


def test_everything_fits_a_desktop_a_tablet_and_a_phone_and_the_page_does_not_scroll(scenario: Scenario) -> None:
    fits = scenario.report["fit"]
    assert set(fits) == {*FITS_WITHOUT_SCROLLING, "blockedNarrow"}
    for name in FITS_WITHOUT_SCROLLING:
        fit = fits[name]
        width, height = fit["viewport"]
        assert fit["scroll"][0] <= width and fit["scroll"][1] <= height, f"{name}: the page scrolls"
        seen = {key: box for key, box in fit["rects"].items() if box is not None}
        assert seen, name
        for key, box in seen.items():
            assert box["left"] >= -1 and box["top"] >= -1 and box["right"] <= width + 1 and box["bottom"] <= height + 1, f"{name}: {key} is cut off {box}"
    assert fits["idle"]["rects"]["start"] is not None and fits["listening"]["rects"]["talk"] is not None
    assert fits["listening"]["rects"]["typed"] is not None and fits["listening"]["rects"]["stop"] is not None
    assert fits["transcriptOpen"]["rects"]["transcript"]["height"] >= 150
    assert fits["fenced"]["rects"]["notice"] is not None
    assert fits["blocked"]["rects"]["retry"] is not None and fits["blocked"]["rects"]["typed"] is not None


def test_on_a_very_short_phone_the_page_grows_and_scrolls_down_and_never_sideways_and_the_transcript_keeps_a_readable_height(scenario: Scenario) -> None:
    fit = scenario.report["fit"]["blockedNarrow"]
    width, height = fit["viewport"]
    assert (width, height) == (320, 568)
    assert fit["scroll"][0] <= width, "the page scrolls sideways at 320 px"
    for key, box in fit["rects"].items():
        if box is not None:
            assert box["left"] >= -1 and box["right"] <= width + 1, f"{key} is cut off at the side {box}"
    assert fit["scroll"][1] > height  # it is longer than the screen, and the controls below the fold are reached by scrolling
    assert fit["transcriptBox"]["clientHeight"] >= 128


def test_everything_that_is_pressed_or_typed_into_is_at_least_44_px_in_both_directions(scenario: Scenario) -> None:
    for name, fit in scenario.report["fit"].items():
        assert fit["targets"], name
        for target in fit["targets"]:
            assert target["width"] >= 44 and target["height"] >= 44, f"{name}: {target}"


def _rgb(value: str) -> tuple[float, float, float]:
    numbers = [float(n) for n in re.findall(r"[\d.]+", value)]
    assert len(numbers) == 3 or numbers[3] == 1, f"a color with transparency: {value}"
    return numbers[0], numbers[1], numbers[2]


def _luminance(value: str) -> float:
    def channel(c: float) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(value)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_colors_the_browser_painted_meet_level_aa_in_a_light_and_a_dark_scheme(scenario: Scenario) -> None:
    """Measured in the rendered page: the computed text color against the first opaque background behind it, in each state that shows different text."""
    seen = 0
    for name in ("colorsLive", "colorsBlocked", "colorsTranscript", "colorsRecovered"):
        both = scenario.report[name]
        assert both["lightPage"]["scheme"] == "light" and both["darkPage"]["scheme"] == "dark", f"{name}: the color scheme did not change"
        assert both["lightPage"]["background"] != both["darkPage"]["background"]
        for scheme in ("light", "dark"):
            for pair in both[scheme]:
                if pair["disabled"]:
                    continue  # a control that is off is exempt (WCAG 1.4.3)
                ratio = _contrast(pair["color"], pair["background"])
                assert ratio >= 4.5, f"{name} {scheme}: {pair['name']} is {ratio:.2f}:1 ({pair['color']} on {pair['background']})"
                seen += 1
    assert seen >= 80, f"only {seen} pairs were measured"
    names = {pair["name"] for name in ("colorsLive", "colorsBlocked", "colorsTranscript", "colorsRecovered") for pair in scenario.report[name]["light"]}
    assert {"heading", "status", "mic", "start", "talk", "stop", "typed label", "field", "notice", "who", "who learner", "how", "said"} <= names | {"start"}


# --- the browser asked for and kept nothing else -----------------------------------------------------------------------------------------------


def test_the_browser_requested_nothing_but_the_gateway_kept_nothing_and_used_no_clipboard(scenario: Scenario) -> None:
    base = scenario.server.base
    for page in ("first", "second", "third"):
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
        assert entry["console"] == [], f"the page wrote to the console: {entry['console']}"
        assert entry["clipboard"] == 0, "the page used the clipboard"


def test_the_gateway_saw_a_clean_run(scenario: Scenario) -> None:
    deadline = time.monotonic() + 5
    while scenario.server.state()["live_connections"] and time.monotonic() < deadline:
        time.sleep(0.05)
    state = scenario.server.state()
    assert state["live_connections"] == 0, "a connection was left registered after the browser went"
    assert state["protocol_errors"] == 0 and state["auth_failures"] == 0 and state["open_timeouts"] == 0
    assert state["connections_opened"] == 4 and state["connections_closed"].count("ended") >= 2
