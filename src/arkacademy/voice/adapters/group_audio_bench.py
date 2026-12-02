# ruff: noqa: E501  (the fixture and report tables read better on one line)
"""The group-audio benchmark harness (006-voice FR-VOX-10, VOX-D27, T092): an offline runner that replays a class through the room runner and
reports attribution, echo leakage and floor latency as capability benchmarks (`007` EVL-I6). It is not part of any child's path.

The inputs are fixtures: a synthetic class is a script (who speaks on which track, when, saying what; Lumi's lines; a teacher's onsets; how
Lumi's voice returns through a microphone) with the truth of every utterance, and its audio is synthesized from tones, one frequency per
speaker. **Real recordings are owner-only** (consent, VOX-Q4): no recording is read or written here, and a fixture carries no child's voice,
name or words. The configuration under test is a `Diarizer` (the port, VOX-D27); the report is deterministic for a fixture and a
configuration, and `evaluate` says whether it passes the proposed thresholds of SC-VOX-7 to SC-VOX-9 (a configuration that does not pass is
not used for a real class).

    python -m arkacademy.voice.adapters.group_audio_bench build SEED > fixture.json
    python -m arkacademy.voice.adapters.group_audio_bench run fixture.json [--diarizer goertzel|confused|none]
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import sys
from array import array
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..application.room_ports import DiarizationFailure, Diarizer
from ..application.room_runner import RoomRunner
from ..domain.attribution import Cluster, Diarization
from ..domain.connection import Transcript
from ..domain.room import RoomConnection, RosterEntry
from ..domain.speech import SpeakMessage
from .energy_vad import EnergyVad
from .room_fake import (
    BYTES_PER_MS,
    SAMPLE_RATE,
    EnvelopeEchoReference,
    FakeConference,
    FakeRoomVoice,
    RecordingLink,
    mix,
    silence,
    tone,
)

FIXTURE_VERSION = 1
UTTERANCE_MS = 500
SILENCE_MS = 1300  # what ends an utterance (the endpointer's 1200 ms and a margin)
VOICE_AMPLITUDE = 8000
TAU = 0.8
THRESHOLDS = {  # SC-VOX-7 to SC-VOX-9 (proposed, VOX-Q11)
    "known_wrong_share_max": 0.01,
    "wrong_of_all_share_max": 0.005,
    "echo_leak_share_max": 0.005,
    "yield_p95_ms_max": 400,
    "yield_worst_ms_max": 600,
}


def build_synthetic_class(seed: int) -> dict[str, Any]:
    """A deterministic class: children on their own devices, two children sharing a microphone, a teacher, Lumi's lines and a room
    whose microphone returns Lumi's voice. The truth of every utterance is in the script."""
    rng = random.Random(seed)
    own = ["ann", "ben", "eli"]
    shared = ["cho", "dae"]
    voices = {name: 150 + 37 * index + rng.randint(0, 10) for index, name in enumerate([*own, *shared])}
    roster = [{"participant": p, "role": "child", "eligible": True, "device": None} for p in own]
    roster += [{"participant": p, "role": "child", "eligible": True, "device": "dev-1"} for p in shared]
    roster.append({"participant": "teacher-1", "role": "teacher", "eligible": True, "device": None})
    tracks = [{"track_id": f"trk-{p}", "kind": "audio", "identity": p} for p in own]
    tracks += [{"track_id": "trk-dev", "kind": "audio", "identity": "dev-1"}, {"track_id": "trk-teacher", "kind": "audio", "identity": "teacher-1"},
               {"track_id": "trk-lumi", "kind": "audio", "identity": "lumi"}]
    script: list[dict[str, Any]] = []
    t = 0
    for round_number in range(4):
        for name in own:
            script.append({"op": "speak", "at": t, "track": f"trk-{name}", "speakers": [name], "words": f"word{round_number}{name}"})
            t += UTTERANCE_MS + SILENCE_MS
        script.append({"op": "invite", "at": t, "track": "dev-1", "participant": shared[round_number % 2], "until": t + 6000})
        for speaker in (shared[round_number % 2], shared[round_number % 2], shared[1 - round_number % 2]):
            script.append({"op": "speak", "at": t + 100, "track": "trk-dev", "speakers": [speaker], "words": f"shared{round_number}{speaker}"})
            t += UTTERANCE_MS + SILENCE_MS + 100
        script.append({"op": "speak", "at": t, "track": "trk-dev", "speakers": shared, "words": f"both{round_number}"})
        t += UTTERANCE_MS + SILENCE_MS
        script.append({"op": "lumi", "at": t, "text": f"Can you say brave and tell me about number {round_number} please"})
        t += 3200
        script.append({"op": "teacher", "at": t + rng.randint(300, 1500), "duration": 600})
        t += 4800
    return {
        "version": FIXTURE_VERSION, "seed": seed, "tau": TAU, "roster": roster, "voices": voices, "tracks": tracks, "script": script,
        "echo": {"track": "trk-dev", "gain": 0.3, "delay_ms": 40},
    }


def fixture_text(fixture: Mapping[str, Any]) -> str:
    return json.dumps(fixture, sort_keys=True, indent=1) + "\n"


def load_fixture(text: str) -> dict[str, Any]:
    """Total: a document that is not a version-1 fixture is a `ValueError` that does not quote it."""
    try:
        data = json.loads(text)
        if not (isinstance(data, dict) and data.get("version") == FIXTURE_VERSION):
            raise ValueError
        for key in ("roster", "voices", "tracks", "script", "echo"):
            if key not in data:
                raise ValueError
        for step in data["script"]:
            if step["op"] not in ("speak", "invite", "lumi", "teacher"):
                raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ValueError("not a group-audio fixture") from None
    return data


# --- diarizers under test ----------------------------------------------------------------------------------------------------------


def _voiced(pcm: bytes) -> bytes:
    """A quarter of a second from where the sound begins (the segment starts with pre-roll silence): enough to tell tones apart."""
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    first = next((i for i, v in enumerate(samples) if abs(v) > 1000), 0)
    return samples[first:first + SAMPLE_RATE // 4].tobytes()


def _goertzel_power(pcm: bytes, freq: float) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if not samples:
        return 0.0
    k = 2 * math.cos(2 * math.pi * freq / SAMPLE_RATE)
    s1 = s2 = 0.0
    for sample in samples:
        s1, s2 = sample + k * s1 - s2, s1
    return (s1 * s1 + s2 * s2 - k * s1 * s2) / (len(samples) ** 2)


class GoertzelDiarizer:
    """A toy diarizer for the synthetic voices: it knows each speaker's frequency (no model, no voiceprint of anyone) and reports a
    cluster for every frequency whose power is a fair share of the loudest. A stand-in for the real candidates behind the same port."""

    config_hash = "goertzel-0"

    def __init__(self, voices: Mapping[str, float], *, share: float = 0.25) -> None:
        self._voices, self._share = dict(voices), share

    def segment(self, track_id: str, pcm: bytes) -> Diarization | DiarizationFailure:
        powers = {name: _goertzel_power(_voiced(pcm), freq) for name, freq in self._voices.items()}
        loudest = max(powers.values(), default=0.0)
        if loudest <= 0:
            return Diarization(())
        present = [name for name, power in sorted(powers.items()) if power >= self._share * loudest]
        return Diarization(tuple(Cluster(f"c-{name}", 0.9) for name in present), overlap=len(present) > 1)


class ConfusedDiarizer:
    """A configuration that does badly on purpose: it reports one speaker's cluster as another's every `every`-th time. It exists to show
    that the harness catches a diarizer that credits the wrong child (SC-VOX-8)."""

    def __init__(self, base: Diarizer, *, every: int = 2) -> None:
        self._base, self._every, self._calls = base, every, 0
        self.config_hash = f"confused-{every}-" + base.config_hash

    def segment(self, track_id: str, pcm: bytes) -> Diarization | DiarizationFailure:
        answer = self._base.segment(track_id, pcm)
        self._calls += 1
        if isinstance(answer, DiarizationFailure) or self._calls % self._every or len(answer.clusters) != 1:
            return answer
        only = answer.clusters[0]
        swapped = "c-dae" if only.cluster_id == "c-cho" else "c-cho" if only.cluster_id == "c-dae" else only.cluster_id
        return Diarization((Cluster(swapped, only.confidence),), answer.overlap)


class ToneRecognizer:
    """Recognition for the synthetic class: it finds which voices are in a segment (the harness knows them) and gives the words the script
    has for that track and those speakers, in order. A segment with no known voice in it (Lumi's own returning) is 'hmm'."""

    def __init__(self, voices: Mapping[str, float], script: list[dict[str, Any]]) -> None:
        self._voices = dict(voices)
        self._words: dict[tuple[str, frozenset[str]], list[str]] = {}
        for step in script:
            if step["op"] == "speak":
                track = "dev-1" if step["track"] == "trk-dev" else step["track"]
                self._words.setdefault((track, frozenset(step["speakers"])), []).append(step["words"])

    def recognize(self, track_id: str, pcm16: bytes, holders: tuple[str, ...]) -> Transcript | None:
        body = _voiced(pcm16)
        powers = {name: _goertzel_power(body, freq) for name, freq in self._voices.items()}
        loudest = max(powers.values(), default=0.0)
        present = frozenset(n for n, p in powers.items() if loudest > 0 and p >= 0.25 * loudest and p > 1e5)
        queue = self._words.get((track_id, present))
        word = queue.pop(0) if queue else "hmm"
        return Transcript(word, ((word, 0.9),), 0.9, ("en",), 0.0)


# --- the run -----------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Report:
    metrics: dict[str, Any]

    def json(self) -> str:
        return json.dumps(self.metrics, sort_keys=True, indent=1)


def percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))]


def run_benchmark(fixture: Mapping[str, Any], diarizer: Diarizer | None, *, reference: bool = True) -> Report:
    voices: dict[str, float] = fixture["voices"]
    roster = tuple(RosterEntry(r["participant"], r["role"], r["eligible"], r["device"]) for r in fixture["roster"])
    clock = [0]
    conference = FakeConference(lambda: clock[0], sink_delay_ms=20)
    link = RecordingLink()
    speak_steps = [s for s in fixture["script"] if s["op"] == "speak"]
    runner = RoomRunner(
        RoomConnection("bench-room-connection", "bench-class", "bench-room"), transport=conference, link=link, vad_factory=EnergyVad,
        recognizer=ToneRecognizer(voices, fixture["script"]), voice=FakeRoomVoice(), new_id=_ids(), diarizer=diarizer, echo_reference=EnvelopeEchoReference() if reference else None,
    )
    link.on_observed = lambda message: runner.ack(str(message["utterance_id"]), clock[0])
    runner.open(1, float(fixture["tau"]), roster, yield_to_children=False, at=0)
    for track in fixture["tracks"]:
        conference.publish(track["track_id"], track["kind"], track["identity"])
    _drain(conference, runner)
    echo = fixture["echo"]
    audio_tracks = [t["track_id"] for t in fixture["tracks"] if t["identity"] != "lumi"]
    lumi_ms = 0
    yield_ms: list[int] = []
    teacher_voice = tone(1000, freq=90.0, amplitude=VOICE_AMPLITUDE)
    for step in fixture["script"]:
        clock[0] = max(clock[0], step["at"])
        if step["op"] == "invite":
            runner.invite(step["track"], step["participant"], step["at"], step["until"], clock[0])
        elif step["op"] == "speak":
            pcm = mix(*[tone(UTTERANCE_MS, freq=voices[s], amplitude=VOICE_AMPLITUDE) for s in step["speakers"]],
                      gains=tuple(1.0 / len(step["speakers"]) for _ in step["speakers"]))
            content = pcm + silence(SILENCE_MS)
            for other in audio_tracks:  # every track delivers frames all the time: silence where nobody speaks
                if other != step["track"]:
                    conference.speak_on(other, silence(len(content) // BYTES_PER_MS), clock[0])
            clock[0] = conference.speak_on(step["track"], content, clock[0])
            _drain(conference, runner)
        elif step["op"] == "lumi":
            lumi_ms += _lumi_round(runner, conference, clock, step, echo, audio_tracks)
        elif step["op"] == "teacher":
            yield_ms.append(_teacher_round(runner, conference, clock, step, echo, teacher_voice, audio_tracks))
    return Report(_metrics(fixture, speak_steps, link, runner, lumi_ms, yield_ms))


def _ids():
    counter = [0]

    def new_id() -> str:
        counter[0] += 1
        return f"bench-utt-{counter[0]}"

    return new_id


def _drain(conference: FakeConference, runner: RoomRunner) -> None:
    for event in conference.events():
        runner.on_event(event)


def _speak(runner: RoomRunner, clock: list[int], text: str, number: int) -> None:
    message = SpeakMessage("bench-session", f"bench-event-{number}", text, hashlib.sha256(text.encode()).hexdigest(), "bench-policy", "Allow")
    runner.speak(message, clock[0])


def _play(runner: RoomRunner, conference: FakeConference, clock: list[int], until: int, mic, audio_tracks: list[str]) -> None:
    t = clock[0]
    while t < until:
        clock[0] = t
        runner.pump(t)
        heard = mic(t)
        for track_id in audio_tracks:
            conference.frame(track_id, heard.get(track_id, silence(10)), t)
        _drain(conference, runner)
        t += 10
    clock[0] = until
    runner.pump(until)


def _returning_mic(conference: FakeConference, echo: Mapping[str, Any]):
    def mic(t: int) -> dict[str, bytes]:
        return {echo["track"]: mix(conference.lumi_audio(t - echo["delay_ms"], 10), gains=(echo["gain"],))}

    return mic


def _lumi_round(runner: RoomRunner, conference: FakeConference, clock: list[int], step: Mapping[str, Any], echo, audio_tracks) -> int:
    """Lumi says a line to the end while the microphone returns it; the seconds of Lumi's output are counted."""
    before = len(conference.published)
    _speak(runner, clock, step["text"], len(conference.published) + 1)
    _play(runner, conference, clock, clock[0] + 3000, _returning_mic(conference, echo), audio_tracks)
    _play(runner, conference, clock, clock[0] + 2400, _returning_mic(conference, echo), audio_tracks)  # the tail, and the silence that ends the segment
    return sum(len(p) // BYTES_PER_MS for _, _, p in conference.published[before:])


def _teacher_round(runner, conference, clock, step, echo, teacher_voice, audio_tracks) -> int:
    """Lumi starts a line, a teacher begins to speak at `at`: the time from her onset to the last audible sample of Lumi."""
    start = clock[0]
    _speak(runner, clock, "Can you say brave and tell me what the brave tiger did next please", 900 + start)
    onset = start + 400 + (step["at"] % 400)
    voice = teacher_voice

    def mic(t: int) -> dict[str, bytes]:
        mics = _returning_mic(conference, echo)(t)
        if onset <= t < onset + 1000:
            mics["trk-teacher"] = voice[(t - onset) * BYTES_PER_MS:(t - onset + 10) * BYTES_PER_MS]
        return mics

    _play(runner, conference, clock, onset + 1000, mic, audio_tracks)
    _play(runner, conference, clock, clock[0] + 2400, lambda t: {}, audio_tracks)
    return max(0, conference.audible_until() - onset)


def _metrics(fixture, speak_steps, link: RecordingLink, runner: RoomRunner, lumi_ms: int, yield_ms: list[int]) -> dict[str, Any]:
    truth = [set(s["speakers"]) for s in speak_steps]
    observed = [m for m in link.observed if True]
    known_total = known_wrong = unattributed = by_track = by_diarization = 0
    bins: dict[str, list[int]] = {}
    for message, speakers in zip(observed, truth, strict=False):
        attribution: dict[str, Any] = message["attribution"]  # type: ignore[assignment]
        if "known" in attribution:
            known_total += 1
            right = {attribution["known"]["participant"]} == speakers
            known_wrong += 0 if right else 1
            by_track += attribution["known"]["source"] == "Track"
            by_diarization += attribution["known"]["source"] == "Diarization"
            bucket = f"{int(attribution['known']['confidence'] * 10) / 10:.1f}"
            bins.setdefault(bucket, [0, 0])[0] += 1
            bins[bucket][1] += 1 if right else 0
        else:
            unattributed += 1
    total = len(truth)
    echo_delivered = max(0, len(observed) - total)  # an utterance that no speaker made is Lumi's voice delivered back
    return {
        "utterances": total, "delivered": len(observed), "lost": max(0, total - len(observed)), "known": known_total, "known_wrong": known_wrong,
        "known_wrong_share": known_wrong / known_total if known_total else 0.0, "wrong_of_all_share": known_wrong / total if total else 0.0,
        "unattributed": unattributed, "known_by_track": by_track, "known_by_diarization": by_diarization,
        "calibration": {bucket: {"n": n, "correct": ok} for bucket, (n, ok) in sorted(bins.items())},
        "lumi_ms": lumi_ms, "echo_delivered": echo_delivered, "echo_leak_share": echo_delivered * UTTERANCE_MS / lumi_ms if lumi_ms else 0.0,
        "echo_dropped": runner.room.echo_dropped, "yield_ms": yield_ms, "yield_p95_ms": percentile(yield_ms, 0.95), "yield_worst_ms": max(yield_ms, default=0),
        "diarizer": getattr(runner._diarizer, "config_hash", "none"), "reference": runner._echo is not None, "seed": fixture["seed"],
    }


def evaluate(report: Report, thresholds: Mapping[str, float] = THRESHOLDS) -> dict[str, bool]:
    """Whether the configuration passes each proposed threshold (SC-VOX-7 to SC-VOX-9). Any `False` means: not used for a real class."""
    m = report.metrics
    return {
        "known_wrong_share": m["known_wrong_share"] <= thresholds["known_wrong_share_max"],
        "wrong_of_all_share": m["wrong_of_all_share"] <= thresholds["wrong_of_all_share_max"],
        "echo_leak_share": m["echo_leak_share"] <= thresholds["echo_leak_share_max"],
        "yield_p95": m["yield_p95_ms"] <= thresholds["yield_p95_ms_max"],
        "yield_worst": m["yield_worst_ms"] <= thresholds["yield_worst_ms_max"],
    }


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "build" and argv[1].isdigit():
        sys.stdout.write(fixture_text(build_synthetic_class(int(argv[1]))))
        return 0
    if len(argv) >= 2 and argv[0] == "run":
        fixture = load_fixture(open(argv[1], encoding="utf-8").read())  # noqa: SIM115
        kind = argv[argv.index("--diarizer") + 1] if "--diarizer" in argv else "goertzel"
        goertzel = GoertzelDiarizer(fixture["voices"])
        options: dict[str, Diarizer | None] = {"goertzel": goertzel, "confused": ConfusedDiarizer(goertzel), "none": None}
        chosen = options[kind]
        report = run_benchmark(fixture, chosen, reference="--no-reference" not in argv)
        sys.stdout.write(report.json() + "\n" + json.dumps(evaluate(report), sort_keys=True) + "\n")
        return 0
    sys.stderr.write("usage: group_audio_bench build SEED | run FIXTURE [--diarizer goertzel|confused|none] [--no-reference]\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
