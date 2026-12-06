"""A loopback client for the gateway side of the voice tier (006-voice T108; FR-VOX-8, SC-VOX-7, SC-VOX-8; GS-ASR-05, GS-ASR-06, GS-STOP-01).

`007`'s voice tier (T3) plays a persona's synthetic adult voice through the gateway with thinking pauses, interruptions and noise. This is the
gateway's half of that rig, with nothing of `007` in it: a `Script` of steps (speech as PCM from whatever voice renders it, pauses, room
noise, typed messages, Stop, the talk button), a `LoopbackClient` that plays a script through any transport's `Learner`
(`tests/contract/voice/transport_harness.py`) at the speed of the loop and counts time in the learner's own audio, and a `Run` that
records what the gateway did, in the order it did it, so that what the criteria say can be measured from the outside:

- SC-VOX-7, `Run.window_violations`: the tutor never starts speaking sooner than the silence window after the last sound the learner made,
  and so never speaks into a thinking pause; `Run.voice_answers` counts the contributions, which is how a pause that splits an answer shows;
- SC-VOX-8, `Run.interruption_violations`: nothing reaches the tutoring service while the tutor's turn is open (a typed message, Stop and
  speech stop the stream first), and no tutor audio reaches the learner after the learner was told the tutor had stopped;
- FR-VOX-8, `Run.final_latencies_ms` and `Run.first_audio_latencies_ms`: the gateway's two stages of `001`'s latency budget, counted from the
  endpointer's decision (the last frame fed) to the final transcript on the internal channel, and from a speak message to the first audio.

The synthetic voices are `007`'s (EVL-Q3): a script is made of any PCM, and `script_from_text` renders `[pause Ns]` markers around whatever
voice it is given. The tests of this module use a tone for a voice. No real voice, no real learner.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import statistics
import struct
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from tests.contract.voice.transport_harness import STOP, Learner, typed
from tests.integration.voice.gateway_rig import LoopbackTutoring, frames

FRAME_MS = 20
LOUD_RMS = 500.0  # the development detector's threshold: a sound at least this loud counts as speech to the gateway, whatever it is


# --- scripts --------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Say:
    """The learner speaks: PCM16 at 16 kHz mono, from whatever voice renders it."""

    pcm: bytes


@dataclass(frozen=True)
class Pause:
    """The learner is silent for `ms`: the room is quiet."""

    ms: int


@dataclass(frozen=True)
class Noise:
    """The room, for `ms`, at `level` (the peak amplitude): a hiss is far below the detector's threshold and a door slam far above it."""

    ms: int
    level: int = 200
    seed: int = 1


@dataclass(frozen=True)
class Type:
    text: str
    pasted: bool = False


@dataclass(frozen=True)
class PressStop:
    """The Stop control."""


@dataclass(frozen=True)
class Hold:
    """The talk button is held while `pcm` plays, then released."""

    pcm: bytes


@dataclass(frozen=True)
class WaitFor:
    """Until the learner has been told `state` (`speaking`: the tutor started; `listening`: it has finished, or was stopped), and, if `audio` is
    more than 0, until that many frames of the tutor's voice have reached the learner in this turn."""

    state: str
    audio: int = 0
    timeout_s: float = 3.0


Step = Say | Pause | Noise | Type | PressStop | Hold | WaitFor

PAUSE_MARKER = re.compile(r"\[pause (\d+(?:\.\d+)?)s\]")


def script_from_text(text: str, voice: Callable[[str], bytes]) -> list[Step]:
    """`I think it [pause 3s] follows` becomes speech, a pause of 3000 ms and speech, the voice being `007`'s renderer or a stand-in."""
    steps: list[Step] = []
    position = 0
    for marker in PAUSE_MARKER.finditer(text):
        before = text[position:marker.start()].strip()
        if before:
            steps.append(Say(voice(before)))
        steps.append(Pause(round(float(marker.group(1)) * 1000)))
        position = marker.end()
    rest = text[position:].strip()
    if rest:
        steps.append(Say(voice(rest)))
    return steps


def noise(ms: int, level: int, seed: int = 1) -> bytes:
    """Deterministic room noise: uniform samples between -level and +level."""
    generator = random.Random(seed)
    return b"".join(struct.pack("<h", generator.randint(-level, level)) for _ in range(ms * 16))


# --- what a run records -------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Event:
    seq: int
    audio_ms: int  # how much audio the learner had sent when this was seen: the learner's own clock
    wall_s: float
    kind: str  # input: sound, typed, stop, button (detail down or up); output: state, caption, tutor_audio, closed, delivery, speak_sent
    detail: Any = None


@dataclass
class Run:
    window_ms: int  # the silence window the gateway was configured with
    events: list[Event] = field(default_factory=list)

    def add(self, kind: str, audio_ms: int, detail: Any = None, wall_s: float = 0.0) -> Event:
        event = Event(len(self.events), audio_ms, wall_s, kind, detail)
        self.events.append(event)
        return event

    def of(self, *kinds: str) -> list[Event]:
        return [e for e in self.events if e.kind in kinds]

    # SC-VOX-7: thinking pauses
    def voice_answers(self) -> list[Event]:
        """The spoken contributions that reached the tutoring service (each once, whatever the retries)."""
        return [e for e in self.of("delivery") if e.detail["modality"] == "voice"]

    def tutor_starts(self) -> list[Event]:
        return [e for e in self.of("state") if e.detail == "speaking"]

    def window_violations(self) -> list[str]:
        """The tutor started to speak sooner than the window after the last sound, while the last thing the learner did was to make a sound, or
        while the talk button was held. A typed message, Stop and the release of the button are answered at once, and a tutor that speaks
        first has no sound to wait for."""
        found: list[str] = []
        for start in self.tutor_starts():
            earlier = [e for e in self.events[: start.seq] if e.kind in ("sound", "typed", "stop", "button")]
            if not earlier:
                continue
            last = earlier[-1]
            if last.kind == "button" and last.detail == "down":
                found.append("the tutor spoke while the talk button was held")
            elif last.kind == "sound" and start.audio_ms - last.audio_ms < self.window_ms:
                found.append(f"the tutor spoke {start.audio_ms - last.audio_ms} ms after the last sound, inside the {self.window_ms} ms window")
        return found

    def decision_gaps_ms(self) -> list[int]:
        """For each spoken answer, the audio between the last sound and the moment the contribution reached the tutoring service."""
        gaps = []
        for answer in self.voice_answers():
            sounds = [e for e in self.events[: answer.seq] if e.kind == "sound"]
            gaps.append(answer.audio_ms - sounds[-1].audio_ms)
        return gaps

    # SC-VOX-8: interruptions
    def interruption_violations(self) -> list[str]:
        found: list[str] = []
        turn_open = False
        for event in self.events:
            if event.kind == "state":
                turn_open = event.detail == "speaking"
            elif event.kind == "tutor_audio" and not turn_open:
                found.append(f"tutor audio reached the learner after the learner was told the tutor had stopped (event {event.seq})")
            elif event.kind == "delivery" and turn_open:
                found.append(f"a {event.detail['modality']} contribution reached the tutoring service while the tutor's turn was open (event {event.seq})")
        return found

    # FR-VOX-8: the gateway's stages
    def final_latencies_ms(self) -> list[float]:
        return [e.detail["latency_s"] * 1000 for e in self.voice_answers()]

    def first_audio_latencies_ms(self) -> list[float]:
        latencies = []
        for sent in self.of("speak_sent"):
            first = next((e for e in self.events[sent.seq + 1:] if e.kind == "tutor_audio"), None)
            if first is not None:
                latencies.append((first.wall_s - sent.wall_s) * 1000)
        return latencies

    @staticmethod
    def p50(values: Sequence[float]) -> float:
        return statistics.median(values)


class LoopbackTutor:
    """The tutoring service of the rig: it acknowledges each contribution once and answers it with the next of its lines. (`001` is not in
    this rig; `007`'s T3 puts the real one, or its recorded replay, here.)"""

    def __init__(self, tutoring: LoopbackTutoring, session_id: str, lines: Sequence[str]) -> None:
        self.tutoring, self.session_id, self.lines = tutoring, session_id, list(lines)
        self.answered = 0
        self.client: LoopbackClient | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def contribution(self, message: dict[str, Any]) -> None:
        """A contribution arrived: answer it (after the delivery that carries it has returned, not inside it)."""
        task = asyncio.get_running_loop().create_task(self._answer(message["utterance_id"]))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _answer(self, utterance_id: str) -> None:
        await self.tutoring.say(type="ack", utterance_id=utterance_id)
        if self.answered < len(self.lines):
            line, self.answered = self.lines[self.answered], self.answered + 1
            if self.client is not None:
                self.client.note("speak_sent", line)
            await self.tutoring.speak(self.session_id, line, event=f"line-{self.answered}")


class LoopbackClient:
    """A learner who plays a script through a transport, as fast as the loop goes, and records what the gateway does."""

    def __init__(
        self,
        learner: Learner,
        tutoring: LoopbackTutoring,
        *,
        window_ms: int,
        tutor: LoopbackTutor | None = None,
        frame_interval_s: float = 0.001,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`frame_interval_s` is the wall time between two 20 ms frames: 0.02 plays in real time, the default plays twenty times faster, which keeps
        the gateway at most a frame behind the learner's clock (a gateway that is further behind makes the measured gaps longer than they were)."""
        self.learner, self.tutoring, self.tutor, self._clock = learner, tutoring, tutor, clock
        self._interval_s = frame_interval_s
        self.run = Run(window_ms)
        self._audio_ms = 0
        self._last_frame_wall = clock()
        self._texts = self._audio = self._arrived = 0
        self._delivered: set[str] = set()
        self._state = ""
        self._turn_audio = 0  # frames of the tutor's voice in the turn that is open
        if tutor is not None:
            tutor.client = self
        send = tutoring.send

        async def watched(text: str) -> None:
            self._observe()  # whatever reached the learner before this message left the gateway is noted first
            message = json.loads(text)
            if message["type"] == "transcript_final" and message["utterance_id"] not in self._delivered:
                self._delivered.add(message["utterance_id"])
                latency_s = self._clock() - self._last_frame_wall
                self.run.add("delivery", self._audio_ms, {**message, "latency_s": latency_s}, self._clock())
                if self.tutor is not None:
                    self.tutor.contribution(message)
            await send(text)

        tutoring.send = watched  # type: ignore[method-assign]

    # --- noting ------------------------------------------------------------------------------------------------------------------

    def note(self, kind: str, detail: Any = None) -> None:
        self._observe()
        self.run.add(kind, self._audio_ms, detail, self._clock())

    def _observe(self) -> None:
        """Note what the gateway has sent to the learner since the last look, in the order it sent it."""
        learner = self.learner
        for arrival in learner.arrivals[self._arrived:]:
            if arrival == "text":
                message = learner.texts[self._texts]
                self._texts += 1
                if message["type"] == "state":
                    self._state = message["state"]
                    self._turn_audio = 0
                self.run.add(message["type"], self._audio_ms, message["state"] if message["type"] == "state" else message, self._clock())
            else:
                self._audio += 1
                self._turn_audio += 1
                self.run.add("tutor_audio", self._audio_ms, None, self._clock())
        self._arrived = len(learner.arrivals)

    # --- playing -------------------------------------------------------------------------------------------------------------------

    async def play(self, steps: Sequence[Step]) -> Run:
        for step in steps:
            await self._step(step)
        await self._settle()
        return self.run

    async def _step(self, step: Step) -> None:
        if isinstance(step, Say):
            await self._feed(step.pcm, sound=True)
        elif isinstance(step, Pause):
            await self._feed(b"\x00\x00" * (step.ms * 16), sound=False)
        elif isinstance(step, Noise):
            pcm = noise(step.ms, step.level, step.seed)
            await self._feed(pcm, sound=step.level / 3**0.5 >= LOUD_RMS)  # uniform noise of peak p has a level of p / sqrt(3)
        elif isinstance(step, Type):
            self.note("typed", step.text)
            await self.learner.send_text(typed(step.text, pasted=step.pasted))
        elif isinstance(step, PressStop):
            self.note("stop")
            await self.learner.send_text(STOP)
        elif isinstance(step, Hold):
            self.note("button", "down")
            await self.learner.send_text(json.dumps({"type": "talk_button", "state": "down"}))
            await self._feed(step.pcm, sound=True)
            self.note("button", "up")
            await self.learner.send_text(json.dumps({"type": "talk_button", "state": "up"}))
        else:
            await self._wait(step)

    async def _feed(self, pcm: bytes, *, sound: bool) -> None:
        if sound:
            self.run.add("sound", self._audio_ms)  # a stretch of sound is noted where it begins and where it ends: the tutor may not start between
        for chunk in frames(pcm, FRAME_MS):
            self._audio_ms += len(chunk) // 32
            self._last_frame_wall = self._clock()
            await self.learner.send_audio(chunk)
            await asyncio.sleep(self._interval_s)
            self._observe()
        if sound:
            self.run.add("sound", self._audio_ms)

    async def _wait(self, step: WaitFor) -> None:
        deadline = time.monotonic() + step.timeout_s
        while True:
            self._observe()
            if self._state == step.state and self._turn_audio >= step.audio:
                return
            if time.monotonic() > deadline:
                raise AssertionError(f"the learner was never told {step.state!r}" + (f" with {step.audio} frames of voice" if step.audio else ""))
            await asyncio.sleep(0.002)

    async def _settle(self, quiet_for_s: float = 0.05) -> None:
        """Let whatever the gateway is still doing happen, and note it."""
        await asyncio.sleep(quiet_for_s)
        self._observe()
