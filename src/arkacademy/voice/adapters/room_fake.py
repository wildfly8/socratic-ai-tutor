"""A fake conference and the fakes of the room's other ports (006-voice VOX-D22, VOX-D27, T055). In memory, scripted, synthetic.

`FakeConference` is a `RoomTransport` whose participants are scripted by the test: it publishes tracks of any kind the test says (an
audio-only adapter must ignore the others), delivers audio frames, records what is subscribed and what Lumi publishes, refuses the
chunks of a stale stream at its sink as a platform would, and can return Lumi's own output into a shared track at a gain and a delay.
The synthetic signals are tones and silence: no recording of a child exists here, and none may.
"""

from __future__ import annotations

import math
from array import array
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

from ..application.room_ports import (
    AUDIO,
    AudioFrame,
    DiarizationFailure,
    RoomCredential,
    RoomRef,
    TrackDescription,
    TrackEnded,
    TrackPublished,
    TrackSubscription,
    TransportEvent,
)
from ..domain.attribution import Diarization
from ..domain.connection import Transcript
from ..domain.echo import Interval

SAMPLE_RATE = 16_000
BYTES_PER_MS = 32


def tone(ms: int, *, freq: float = 220.0, amplitude: int = 8000, phase_ms: int = 0) -> bytes:
    """A synthetic voice: a sine tone of `ms` milliseconds. Different frequencies are different 'speakers'."""
    count = SAMPLE_RATE * ms // 1000
    offset = SAMPLE_RATE * phase_ms // 1000
    samples = array("h", (int(amplitude * math.sin(2 * math.pi * freq * (i + offset) / SAMPLE_RATE)) for i in range(count)))
    return samples.tobytes()


def silence(ms: int) -> bytes:
    return bytes(ms * BYTES_PER_MS)


def mix(*signals: bytes, gains: tuple[float, ...] | None = None) -> bytes:
    """The sum of signals (padded with silence to the longest), clipped to 16 bits."""
    length = max((len(s) for s in signals), default=0) // 2
    gains = gains or (1.0,) * len(signals)
    out = array("h", bytes(length * 2))
    for signal, gain in zip(signals, gains, strict=True):
        samples = array("h")
        samples.frombytes(signal[: len(signal) // 2 * 2])
        for i, value in enumerate(samples):
            out[i] = max(-32768, min(32767, out[i] + int(value * gain)))
    return out.tobytes()


def envelope(pcm: bytes, frame_ms: int = 10) -> list[float]:
    """The root-mean-square level of each `frame_ms` of a signal."""
    step = frame_ms * BYTES_PER_MS
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    per = step // 2
    return [math.sqrt(math.sumprod(frame, frame) / per) for i in range(0, len(samples) - per + 1, per) for frame in (samples[i:i + per],)]


class FakeSession:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeConference:
    """A `RoomTransport` in memory. `clock` stamps what Lumi publishes; `sink_delay_ms` is the transport's delay."""

    def __init__(self, clock: Callable[[], int] = lambda: 0, *, sink_delay_ms: int = 0) -> None:
        self._clock, self.sink_delay_ms = clock, sink_delay_ms
        self._queue: deque[TransportEvent] = deque()
        self.kinds: dict[str, str] = {}  # every track the platform published, with the kind it said
        self.subscribed: set[str] = set()
        self.subscribed_wrong_kind: list[str] = []  # tracks subscribed whose kind was not audio: must stay empty
        self.joined: list[tuple[RoomRef, RoomCredential]] = []
        self.published: list[tuple[int, str, bytes]] = []  # (the time it was sent, stream id, audio)
        self.refused_stale: list[str] = []  # chunks of an older stream, refused at the sink
        self._newest_stream = ""
        self._origin: int | None = None  # when the first chunk plays
        self._timeline = bytearray()  # what Lumi plays from `_origin` on, back to back, as a speaker would

    def join(self, room: RoomRef, credential: RoomCredential) -> FakeSession:
        self.joined.append((room, credential))
        return FakeSession()

    def subscribe(self, track: TrackSubscription) -> None:
        self.subscribed.add(track.track_id)
        if self.kinds.get(track.track_id) != AUDIO:
            self.subscribed_wrong_kind.append(track.track_id)

    def unsubscribe(self, track_id: str) -> None:
        self.subscribed.discard(track_id)

    def publish_audio(self, stream_id: str, pcm: bytes) -> None:
        if self._newest_stream and int(stream_id) < int(self._newest_stream):
            self.refused_stale.append(stream_id)
            return
        self._newest_stream = stream_id
        now = self._clock()
        self.published.append((now, stream_id, pcm))
        arrives = now + self.sink_delay_ms
        if self._origin is None:
            self._origin = arrives
        late = (arrives - self._origin) * BYTES_PER_MS - len(self._timeline)
        if late > 0:  # the sink had nothing to play for a while: silence
            self._timeline.extend(bytes(late))
        self._timeline.extend(pcm)

    def events(self) -> Iterator[TransportEvent]:
        while self._queue:
            yield self._queue.popleft()

    # --- scripting ------------------------------------------------------------------------------------------------------

    def publish(self, track_id: str, kind: str, identity: str) -> None:
        self.kinds[track_id] = kind
        self._queue.append(TrackPublished(TrackDescription(track_id, kind, identity)))

    def end(self, track_id: str) -> None:
        self._queue.append(TrackEnded(track_id))

    def frame(self, track_id: str, pcm: bytes, at: int) -> None:
        """Audio the platform delivers for a track. A frame of a track that is not subscribed never arrives."""
        if track_id in self.subscribed:
            self._queue.append(AudioFrame(track_id, pcm, at))

    def speak_on(self, track_id: str, pcm: bytes, start: int, *, frame_ms: int = 10) -> int:
        """Deliver `pcm` as consecutive frames from `start`; returns the time after the last one."""
        step = frame_ms * BYTES_PER_MS
        for i in range(0, len(pcm), step):
            self.frame(track_id, pcm[i:i + step], start + i // BYTES_PER_MS)
        return start + len(pcm) // BYTES_PER_MS

    def lumi_audio(self, start_ms: int, length_ms: int) -> bytes:
        """What a microphone next to the speakers would hear of Lumi in `[start_ms, start_ms + length_ms)`: every chunk plays back to
        back, from its arrival plus the transport's delay."""
        size = length_ms * BYTES_PER_MS
        if self._origin is None:
            return bytes(size)
        begin = (start_ms - self._origin) * BYTES_PER_MS
        before = bytes(min(size, max(0, -begin)))
        body = bytes(self._timeline[max(0, begin):max(0, begin) + size - len(before)]) if begin < len(self._timeline) else b""
        return (before + body).ljust(size, b"\x00")

    def audible_until(self) -> int:
        """The sink's last audible sample of Lumi: when the audio it was given has all played."""
        return 0 if self._origin is None else self._origin + len(self._timeline) // BYTES_PER_MS


# --- the other ports' fakes --------------------------------------------------------------------------------------------------


@dataclass
class ScriptedDiarizer:
    """Answers each call from a script of `Diarization` values in order (a failure is a `DiarizationFailure`)."""

    answers: list[Diarization | DiarizationFailure]
    config_hash: str = "fake-diarizer-0"
    calls: int = 0

    def segment(self, track_id: str, pcm: bytes) -> Diarization | DiarizationFailure:
        self.calls += 1
        return self.answers.pop(0) if self.answers else DiarizationFailure("no script")


@dataclass
class FakeSecondVoice:
    """The second-voice probability, by track id (0 when not scripted)."""

    by_track: Mapping[str, float] = field(default_factory=dict)

    def probability(self, track_id: str, pcm: bytes) -> float:
        return self.by_track.get(track_id, 0.0)


class EnvelopeEchoReference:
    """A reference score from the exact PCM that was sent: how much of the segment's loudness the outbound audio explains. It looks for the
    lag (up to 200 ms) at which the segment's energy per 10 ms best follows the outbound's, fits `segment ≈ g × outbound + c`
    there, and scores the share of the segment's energy that `g × outbound` accounts for: about 1 for Lumi's voice coming back, near 0
    for a voice that is not in what was sent, and low for a child speaking over a faint return (their steady energy lands in `c`)."""

    def __init__(self, max_lag_frames: int = 20) -> None:
        self._max_lag = max_lag_frames

    def score(self, segment: bytes, outbound: bytes, overlap: Interval) -> float:
        y = [v * v for v in envelope(segment)]
        x = [v * v for v in envelope(outbound)]
        if len(y) < 3 or len(x) < 3 or sum(y) == 0:
            return 0.0
        best = (0.0, 0.0)  # (correlation, explained share)
        for lag in range(-self._max_lag, self._max_lag + 1):
            pairs = [(x[i + lag], y[i]) for i in range(len(y)) if 0 <= i + lag < len(x)]
            if len(pairs) < 3:
                continue
            xs, ys = [p for p, _ in pairs], [q for _, q in pairs]
            r = _correlation(xs, ys)
            if r > best[0]:
                mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
                var_x = sum((v - mean_x) ** 2 for v in xs)
                gain = sum((p - mean_x) * (q - mean_y) for p, q in pairs) / var_x if var_x else 0.0
                best = (r, max(0.0, gain) * sum(xs) / sum(ys))
        return max(0.0, min(1.0, best[1]))


def _correlation(x: list[float], y: list[float]) -> float:
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sx = math.sqrt(sum((v - mx) ** 2 for v in x))
    sy = math.sqrt(sum((v - my) ** 2 for v in y))
    if sx == 0 or sy == 0:
        return 0.0
    return sum((p - mx) * (q - my) for p, q in zip(x, y, strict=True)) / (sx * sy)


class ScriptedRecognizer:
    """Words by track, in order; `None` for a track that may carry a guest or a non-permitting child (the real one asks the tokens)."""

    def __init__(self, words: Mapping[str, list[str]] | None = None, *, refuse_holders: frozenset[str] = frozenset()) -> None:
        self._words = {k: list(v) for k, v in (words or {}).items()}
        self._refuse = refuse_holders
        self.received: list[tuple[str, int, tuple[str, ...]]] = []

    def recognize(self, track_id: str, pcm16: bytes, holders: tuple[str, ...]) -> Transcript | None:
        self.received.append((track_id, len(pcm16), holders))
        if self._refuse & set(holders):
            return None
        queue = self._words.get(track_id)
        if not queue:
            return None
        word = queue.pop(0)
        return Transcript(word, ((word, 0.9),), 0.9, ("en",), 0.0)


class FakeRoomVoice:
    """Renders any verified speech as a synthetic voice: a tone whose loudness changes every `ms_per_char` milliseconds with the text,
    so that it has an envelope that a reference can follow (synthetic, no vendor)."""

    def __init__(self, ms_per_char: int = 40) -> None:
        self._ms = ms_per_char

    def render(self, speech: object) -> bytes:
        text = getattr(speech, "text", "")
        parts = []
        for index, char in enumerate(text or "x"):
            level = 2500 + 1500 * ((ord(char) + 3 * index) % 5)
            parts.append(tone(self._ms, freq=330.0, amplitude=level))
        pcm = b"".join(parts)
        return pcm[: len(pcm) // (20 * BYTES_PER_MS) * 20 * BYTES_PER_MS] or pcm


@dataclass
class RecordingLink:
    """What the facilitation runner would receive."""

    opened: list[tuple[str, int]] = field(default_factory=list)
    observed: list[Mapping[str, object]] = field(default_factory=list)
    floor: list[Mapping[str, object]] = field(default_factory=list)
    ended: list[tuple[str, str, str]] = field(default_factory=list)
    closed: list[tuple[str, str]] = field(default_factory=list)
    on_observed: Callable[[Mapping[str, object]], None] | None = None  # what the runner does on receipt (an acknowledgement)

    def room_opened(self, room_connection_id: str, epoch: int) -> None:
        self.opened.append((room_connection_id, epoch))

    def speech_observed(self, message: Mapping[str, object]) -> None:
        self.observed.append(message)
        if self.on_observed is not None:
            self.on_observed(message)

    def floor_event(self, message: Mapping[str, object]) -> None:
        self.floor.append(message)

    def speech_ended(self, room_id: str, event_id: str, outcome: str) -> None:
        self.ended.append((room_id, event_id, outcome))

    def room_closed(self, room_connection_id: str, reason: str) -> None:
        self.closed.append((room_connection_id, reason))
