"""`RoomRunner`: performs a `RoomConnection`'s effects over the ports (006-voice VOX-D22, FR-VOX-13 to FR-VOX-19).

It feeds each subscribed track's audio to its own voice detector and endpointer, assembles each segment with its evidence (the
recognizer's transcript, the second-voice probability or the diarizer's clusters, the echo reference's scores over exactly the overlap
with Lumi's echo windows), hands it to the state machine, and carries out what the state machine decides: subscriptions, the paced
outbound voice, the stop on a yield, and the messages to `011`'s runner. It decides nothing about attribution, floor or echo.

It is synchronous and driven by calls (`on_event`, `pump`, the commands of the runner's channel), so a test runs a whole class with no
sockets and no clock but the one it passes in. There is no video type here: a track that the platform does not describe as audio is
counted and ignored (FAC-P3).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from ..domain.attribution import Diarization
from ..domain.echo import EchoScore
from ..domain.endpointer import Endpointer, EndpointerConfig, SpeechEnded, SpeechStarted
from ..domain.room import (
    BYTES_PER_MS,
    CloseRoom,
    EchoDropped,
    Effect,
    FloorEvent,
    ObserveSpeech,
    Refused,
    RoomConnection,
    RosterEntry,
    Segment,
    SendChunk,
    SetSubscriptions,
    StartOutput,
    StopOutput,
    TrackKind,
)
from ..domain.room import (
    SpeechEnded as OutputEnded,
)
from ..domain.speech import SpeakMessage
from .ports import Vad
from .room_ports import (
    AUDIO,
    AudioFrame,
    DiarizationFailure,
    Diarizer,
    EchoReference,
    RoomLink,
    RoomRecognizer,
    RoomTransport,
    RoomVoice,
    SecondVoiceCheck,
    TrackDescription,
    TrackEnded,
    TrackPublished,
    TrackSubscription,
    TransportEvent,
)
from .room_protocol import floor_event_message, speech_observed_message

FRAME_BYTES = 10 * BYTES_PER_MS  # the frames of a track are whole tens of milliseconds


@dataclass(frozen=True)
class RoomRunnerConfig:
    chunk_ms: int = 20  # the pacer's chunk: at most the lead
    preroll_ms: int = 300  # audio kept from before the endpointer decided that speech had started
    heartbeat_timeout_ms: int = 15_000  # R: no heartbeat from the facilitation runner for this long closes the room (FAC-P4)
    sustain_every_ms: int = 50  # how often a speaking child's running echo score is asked for while it matters
    lumi_identity: str = "lumi"  # the identity Lumi's own track is published under
    endpointer: EndpointerConfig = field(default_factory=EndpointerConfig)

    def __post_init__(self) -> None:
        for name in ("chunk_ms", "preroll_ms", "heartbeat_timeout_ms", "sustain_every_ms"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} is a positive whole number of milliseconds")


@dataclass
class _TrackAudio:
    """One track's own voice detector and endpointer, and the audio of the speech under way."""

    vad: Vad
    endpointer: Endpointer
    preroll: deque[tuple[int, bytes]] = field(default_factory=deque)
    frames: list[bytes] = field(default_factory=list)
    started_at: int | None = None
    sustained_at: int = -1  # when the running score was last asked for


class RoomRunner:
    def __init__(
        self,
        room: RoomConnection,
        *,
        transport: RoomTransport,
        link: RoomLink,
        vad_factory: Callable[[], Vad],
        recognizer: RoomRecognizer,
        voice: RoomVoice,
        new_id: Callable[[], str],
        diarizer: Diarizer | None = None,
        echo_reference: EchoReference | None = None,
        second_voice: SecondVoiceCheck | None = None,
        config: RoomRunnerConfig = RoomRunnerConfig(),
    ) -> None:
        self.room = room
        self._transport, self._link, self._vad_factory = transport, link, vad_factory
        self._recognizer, self._voice, self._new_id = recognizer, voice, new_id
        self._diarizer, self._echo, self._second_voice = diarizer, echo_reference, second_voice
        self._config = config
        self._descriptions: dict[str, TrackDescription] = {}  # the platform's track id to what it said the track is
        self._platform_id: dict[str, str] = {}  # our track id to the platform's
        self._audio: dict[str, _TrackAudio] = {}
        self._pcm = b""  # the rendered speech of the stream under way, and how much of it was sent
        self._sent = 0
        self._outbound: list[tuple[int, bytes]] = []  # (when it plays, what it is): the exact PCM that went to the room (VOX-I6 A5)
        self._last_heartbeat: int | None = None
        self.ignored_tracks = 0  # tracks that were not audio, never subscribed (FAC-P3)
        self.refusals = 0
        self.unrecognized = 0
        self.bad_frames = 0

    # --- the runner's commands (contracts/room-protocol.md) ----------------------------------------------------------

    def open(self, epoch: int, tau: float, roster: tuple[RosterEntry, ...], *, yield_to_children: bool, at: int) -> None:
        self.room, effects = self.room.opened(epoch, tau, roster, yield_to_children=yield_to_children)
        self._last_heartbeat = at
        self._link.room_opened(self.room.room_connection_id, epoch)
        self._apply(effects, at)

    def subscriptions(self, roster: tuple[RosterEntry, ...], at: int) -> None:
        self._step(self.room.subscribe(roster), at)

    def invite(self, track_id: str, participant: str, from_ms: int, until_ms: int, at: int) -> None:
        self._step(self.room.invite(track_id, participant, from_ms, until_ms), at)

    def speak(self, message: SpeakMessage, at: int) -> None:
        self._step(self.room.speak(message, at), at)
        self.pump(at)

    def yield_now(self, cause: str, at: int) -> None:
        self._step(self.room.yield_(cause, at), at)

    def heartbeat(self, at: int) -> None:
        self._last_heartbeat = at

    def check_deadman(self, at: int) -> None:
        """No heartbeat for `R`: the facilitator is lost and the room closes, which silences Lumi (FAC-P4)."""
        if self._last_heartbeat is not None and at - self._last_heartbeat >= self._config.heartbeat_timeout_ms:
            self._step(self.room.disconnect("facilitator_lost"), at)

    def fence(self, epoch: int, at: int) -> None:
        self._step(self.room.fence(epoch), at)

    def close(self, reason: str, at: int) -> None:
        self._step(self.room.disconnect(reason), at)

    def ack(self, utterance_id: str, at: int) -> None:
        self._step(self.room.ack(utterance_id), at)
        self.redeliver(at)

    def redeliver(self, at: int) -> None:
        self._step(self.room.deliver(), at)

    # --- the platform's events --------------------------------------------------------------------------------------

    def on_event(self, event: TransportEvent) -> None:
        if isinstance(event, TrackPublished):
            self._published(event.description)
        elif isinstance(event, TrackEnded):
            self._ended(event.track_id)
        elif isinstance(event, AudioFrame):
            self._frame(event)

    def _published(self, description: TrackDescription) -> None:
        if description.kind != AUDIO:
            self.ignored_tracks += 1  # nothing but audio is ever subscribed or kept (FAC-P3)
            return
        kind, track_id, owner = self._classify(description)
        self._descriptions[description.track_id] = description
        self._platform_id[track_id] = description.track_id
        step = self.room.track_started(track_id, kind, owner)
        self._step(step, 0)
        if self.room.track(track_id) is not None:
            self._audio[track_id] = _TrackAudio(self._vad_factory(), Endpointer(self._config.endpointer))

    def _classify(self, description: TrackDescription) -> tuple[TrackKind, str, str | None]:
        """Which kind of track the room connection takes this to be, from the roster (A4: the identity is the platform's tag)."""
        identity = description.identity
        if identity == self._config.lumi_identity:
            return TrackKind.LUMI, description.track_id, None
        if any(e.participant == identity and e.role == "teacher" for e in self.room.roster):
            return TrackKind.TEACHER, description.track_id, None
        if any(e.device == identity for e in self.room.roster):
            return TrackKind.SHARED, identity, None  # a shared device's track is named by the device's identity
        return TrackKind.OWN, description.track_id, identity

    def _ended(self, platform_id: str) -> None:
        track_id = next((ours for ours, theirs in self._platform_id.items() if theirs == platform_id), None)
        if track_id is None:
            return
        self._step(self.room.track_ended(track_id), 0)  # the unsubscription still needs the platform's name for the track
        self._descriptions.pop(platform_id, None)
        self._platform_id.pop(track_id)
        self._audio.pop(track_id, None)

    # --- inbound audio: per-track endpointing and segments ----------------------------------------------------------------

    def _frame(self, frame: AudioFrame) -> None:
        if not frame.pcm16 or len(frame.pcm16) % FRAME_BYTES:
            self.bad_frames += 1  # a decoder is total: a frame that is not whole 10 ms is counted and dropped
            return
        track_id = next((ours for ours, theirs in self._platform_id.items() if theirs == frame.track_id), None)
        track = None if track_id is None else self.room.track(track_id)
        if track_id is None or track is None or not track.subscribed or track_id not in self._audio:
            return  # a frame of a track that is not subscribed is dropped at the edge (VOX-I4 S6)
        state = self._audio[track_id]
        ms = len(frame.pcm16) // BYTES_PER_MS
        was_speaking = state.endpointer.in_speech
        state.endpointer, events = state.endpointer.feed(
            ms, state.vad.is_speech(frame.pcm16), tutor_speaking=self.room.out is not None and track.kind is not TrackKind.TEACHER,
        )
        if not was_speaking and not any(isinstance(e, SpeechStarted) for e in events):
            state.preroll.append((frame.at, frame.pcm16))
            while sum(len(p) for _, p in state.preroll) > self._config.preroll_ms * BYTES_PER_MS:
                state.preroll.popleft()
            return
        for event in events:
            if isinstance(event, SpeechStarted):
                state.preroll.append((frame.at, frame.pcm16))
                state.started_at = state.preroll[0][0]
                state.sustained_at = -1
                state.frames = [p for _, p in state.preroll]
                state.preroll.clear()
                self._step(self.room.vad_on(track_id, state.started_at), frame.at)
                return
            if isinstance(event, SpeechEnded):
                state.frames.append(frame.pcm16)
                self._ended_speech(track_id, state, frame.at + ms)
                return
        state.frames.append(frame.pcm16)
        self._sustain(track_id, state, frame.at + ms)

    def _sustain(self, track_id: str, state: _TrackAudio, now: int) -> None:
        track = self.room.track(track_id)
        if track is None or track.speaking_since is None or track.kind is TrackKind.TEACHER:
            return
        if not (track.held or (self.room.yield_to_children and self.room.out is not None)):
            return
        since = track.speaking_since
        if now - since < self.room.config.barge_ms or now - state.sustained_at < self._config.sustain_every_ms:
            return
        state.sustained_at = now
        score = None
        if self.room.echo_overlap(since, now):
            score = self._score(since, now, b"".join(state.frames), since, now) if self._echo is not None else None
        self._step(self.room.sustain(track_id, now, score), now)

    def _ended_speech(self, track_id: str, state: _TrackAudio, end: int) -> None:
        start = end if state.started_at is None else state.started_at
        state.started_at = None
        pcm, state.frames = b"".join(state.frames), []
        track = self.room.track(track_id)
        self._step(self.room.vad_off(track_id, end), end)
        if track is None or track.kind is TrackKind.TEACHER or end <= start:
            return  # a teacher's track is activity only: nothing is recognized or kept (VOX-D28)
        holders = self.room.holders_of(track_id)
        transcript = self._recognizer.recognize(track_id, pcm, holders)
        if transcript is None:
            self.unrecognized += 1
            return
        second = 0.0
        diarization: Diarization | None = None
        if track.kind is TrackKind.OWN and self._second_voice is not None:
            second = self._second_voice.probability(track_id, pcm)
        if track.kind is TrackKind.SHARED and self._diarizer is not None:
            answer = self._diarizer.segment(track_id, pcm)
            diarization = None if isinstance(answer, DiarizationFailure) else answer
        scores = tuple(EchoScore(lo, hi, self._score(lo, hi, pcm, start, end)) for lo, hi in self.room.echo_overlap(start, end)) \
            if self._echo is not None else ()
        segment = Segment(track_id, start, end, transcript, second, diarization, scores)
        self._step(self.room.finalize(segment, self._new_id(), end), end)
        self.redeliver(end)

    def _score(self, lo: int, hi: int, pcm: bytes, start: int, end: int) -> float:
        assert self._echo is not None
        window = pcm[(lo - start) * BYTES_PER_MS:(hi - start) * BYTES_PER_MS] if pcm else b""
        return self._echo.score(window, self._outbound_between(lo, hi), (lo, hi))

    def _outbound_between(self, lo: int, hi: int) -> bytes:
        return b"".join(pcm for played, pcm in self._outbound if played < hi and played + len(pcm) // BYTES_PER_MS > lo)

    # --- the outbound voice: pacing ----------------------------------------------------------------------------------

    def pump(self, at: int) -> None:
        """Send as much of the stream as the lead allows, and end it when it has all played. Called as time passes."""
        self._step(self.room.tick(at), at)
        out = self.room.out
        step = self._config.chunk_ms * BYTES_PER_MS
        while out is not None and self._sent < len(self._pcm):
            chunk = self._pcm[self._sent:self._sent + step]
            self._outbound.append((out.started_at + out.sent_ms, chunk))
            room, effects = self.room.chunk(out.stream_id, chunk, at)
            self.room = room
            if not any(isinstance(e, SendChunk) for e in effects):
                self._outbound.pop()  # beyond the lead: not sent, so not logged; the next pump tries again
                break
            self._sent += len(chunk)
            self._apply(effects, at)
            out = self.room.out
        if out is not None and self._sent >= len(self._pcm) and out.played_ms >= out.sent_ms:
            self._step(self.room.tts_done(out.stream_id, at), at)

    # --- effects ------------------------------------------------------------------------------------------------------

    def _step(self, step: tuple[RoomConnection, tuple[Effect, ...]], at: int) -> None:
        self.room = step[0]
        self._apply(step[1], at)

    def _apply(self, effects: tuple[Effect, ...], at: int) -> None:
        for effect in effects:
            if isinstance(effect, SetSubscriptions):
                self._subscriptions(effect)
            elif isinstance(effect, StartOutput):
                self._pcm, self._sent = self._voice.render(effect.speech), 0
            elif isinstance(effect, SendChunk):
                self._transport.publish_audio(str(effect.stream_id), effect.pcm)
            elif isinstance(effect, StopOutput):
                self._pcm, self._sent = b"", 0
            elif isinstance(effect, OutputEnded):
                self._link.speech_ended(self.room.room_id, effect.event_id, effect.outcome)
            elif isinstance(effect, FloorEvent):
                self._link.floor_event(floor_event_message(self.room.room_id, effect))
            elif isinstance(effect, ObserveSpeech):
                self._link.speech_observed(speech_observed_message(self.room.room_id, effect))
            elif isinstance(effect, CloseRoom):
                self._link.room_closed(self.room.room_connection_id, effect.reason)
            elif isinstance(effect, Refused):
                self.refusals += 1
            elif isinstance(effect, EchoDropped):
                pass  # counted by the state machine; it is no utterance, no floor event and no yield (VOX-I6 S4)

    def _subscriptions(self, effect: SetSubscriptions) -> None:
        for track_id in effect.subscribe:
            description = self._descriptions[self._platform_id[track_id]]  # only audio tracks were ever registered (FAC-P3)
            self._transport.subscribe(TrackSubscription.of(description))
        for track_id in effect.unsubscribe:
            self._transport.unsubscribe(self._platform_id[track_id])
