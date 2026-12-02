"""`RoomConnection`: the pure state machine of one class room's voice (006-voice VOX-D22; invariants VOX-I1 (room clauses), VOX-I3
(room audio), VOX-I4, VOX-I5, VOX-I6).

One connection per class room, beside `VoiceConnection` (which is unchanged): many inbound tracks, one outbound voice. Each input
returns the next state and the effects the application layer must perform, in order. Nothing here does I/O, reads a clock or draws a
random id: every input that depends on time carries `at`, whole milliseconds on one monotonic clock, and the caller passes the
utterance id it generated, so the model is a function of its inputs (the property tests rely on it).

The guards test the facts the invariants are about (is a stream recorded, is a teacher speaking, is the track subscribed) and never
infer one fact from another. The attribution of an utterance is assigned in `finalize` and nowhere else, from the segment's own
evidence, and is written once.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from .attribution import Attribution, Diarization, Known, Reason, Source, Unattributed, is_unit_interval
from .connection import Transcript
from .echo import EchoScore, Interval, Window, overlap_with_windows, text_match
from .speech import SpeakMessage, UnverifiedSpeech, VerifiedSpeech

BYTES_PER_MS = 32  # 16 kHz, 16-bit mono PCM


class RoomMode(Enum):
    CONNECTING = "connecting"
    LIVE = "live"
    CLOSED = "closed"


class TrackKind(Enum):
    OWN = "own"  # one participant's own device: the platform tags it with that participant (A4)
    SHARED = "shared"  # one microphone for several children: no owner
    TEACHER = "teacher"  # activity only: never recognized, never retained
    LUMI = "lumi"  # Lumi's own outbound track: never subscribed (VOX-I6)


YIELD_CAUSES = frozenset({"teacher", "child_spoke", "eligibility", "safety", "crash"})
CLOSE_REASONS = frozenset({"ended", "error", "facilitator_lost"})


@dataclass(frozen=True)
class RoomConfig:
    """The numbers of the room: all configuration, set by the benchmark (VOX-Q11); the safe defaults are the proposed values."""

    c_track: float = 0.90  # the ceiling of an own-device track's confidence: a track is a household, not a person
    c_anchor: float = 0.85  # the ceiling of a binding made from an invitation's answer
    lead_ms: int = 250  # L: audio sent and not yet played never exceeds this (VOX-I5 S3)
    tail_ms: int = 400  # T_tail: how long Lumi's output may still return after a stream's end
    echo_eps: float = 0.30  # ε
    text_theta: float = 0.60  # θ
    barge_ms: int = 300  # an eligible child's speech sustained this long yields Lumi, when the plan says so
    recent_lines: int = 5  # how many of Lumi's last lines the text match keeps

    def __post_init__(self) -> None:
        for name in ("c_track", "c_anchor", "echo_eps", "text_theta"):
            if not is_unit_interval(getattr(self, name)):
                raise ValueError(f"{name} lies in [0, 1]")
        for name in ("lead_ms", "tail_ms", "barge_ms", "recent_lines"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} is a positive whole number")


@dataclass(frozen=True)
class RosterEntry:
    """One participant as `011` reports it. `device` is the shared track the participant sits at (⊥ for an own device)."""

    participant: str
    role: str  # child or teacher
    eligible: bool
    device: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.participant, str) or not self.participant.strip():
            raise ValueError("a participant is a non-empty string")
        if self.role not in ("child", "teacher"):
            raise ValueError("a role is child or teacher")
        if not isinstance(self.eligible, bool):
            raise ValueError("eligible is a boolean")
        if self.device is not None and (not isinstance(self.device, str) or not self.device.strip()):
            raise ValueError("a device is a track id or nothing")


@dataclass(frozen=True)
class Track:
    track_id: str
    kind: TrackKind
    owner: str | None  # an own track has exactly one owner (VOX-I4 S5), every other kind none
    subscribed: bool = False
    speaking_since: int | None = None  # the voice detector's state: ⊥ is silent
    held: bool = False  # speech that began inside an echo window: no floor event, no yield until its score is known (VOX-I6 S5)
    announced: bool = False  # a `started` floor event was sent for the speech under way


@dataclass(frozen=True)
class Stream:
    """Lumi's one outbound speech."""

    stream_id: int
    speech: VerifiedSpeech
    started_at: int
    sent_ms: int = 0  # audio sent to the sink
    played_ms: int = 0  # the part of it that has played, as of the last input


@dataclass(frozen=True)
class Binding:
    """A session-local link from a diarizer's anonymous cluster to a participant: in memory, dropped at close, no voiceprint (VOX-D24)."""

    track_id: str
    cluster_id: str
    participant: str
    confidence: float


@dataclass(frozen=True)
class Invitation:
    """`011` invited `participant` to answer on a shared track from `from_ms` until `until_ms`: what anchors a binding."""

    track_id: str
    participant: str
    from_ms: int
    until_ms: int


@dataclass(frozen=True)
class Segment:
    """One finished stretch of speech on one track, with the evidence for it."""

    track_id: str
    start_ms: int
    end_ms: int
    transcript: Transcript
    second_voice: float = 0.0  # the probability that another voice is on an own-device track
    diarization: Diarization | None = None  # a shared track's clusters; ⊥ when the diarizer was not available
    echo_scores: tuple[EchoScore, ...] = ()  # the reference scores of the overlap with the echo windows, interval by interval

    def __post_init__(self) -> None:
        if not (_is_ms(self.start_ms, 0) and _is_ms(self.end_ms, 0) and self.start_ms < self.end_ms):
            raise ValueError("a segment starts before it ends, in whole milliseconds")
        if not is_unit_interval(self.second_voice):
            raise ValueError("second_voice lies in [0, 1]")

    def __repr__(self) -> str:  # a child's words stay out of logs
        return f"Segment(track={self.track_id!r}, ms={self.end_ms - self.start_ms})"


@dataclass(frozen=True)
class Heard:
    """What was recorded when an utterance was finalized. Written once (VOX-I4 S1)."""

    attribution: Attribution
    tau: float
    track_id: str
    overlap_ms: int
    duration_ms: int


@dataclass(frozen=True)
class PendingSpeech:
    utterance_id: str
    attribution: Attribution
    tau: float
    kind: str  # child when known, unknown otherwise
    duration_ms: int
    text: str | None  # only for a `Known` utterance (FAC-I6)
    at: int


# --- effects ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SetSubscriptions:
    subscribe: tuple[str, ...]
    unsubscribe: tuple[str, ...]


@dataclass(frozen=True)
class StartOutput:
    stream_id: int
    speech: VerifiedSpeech


@dataclass(frozen=True)
class SendChunk:
    stream_id: int
    pcm: bytes


@dataclass(frozen=True)
class StopOutput:
    stream_id: int
    event_id: str
    cause: str  # one of YIELD_CAUSES, or closed


@dataclass(frozen=True)
class SpeechEnded:
    event_id: str
    outcome: str  # completed, yielded, or refused: teacher_speaking


@dataclass(frozen=True)
class FloorEvent:
    track_id: str
    owner: str | None
    track_kind: str  # child or teacher
    event: str  # started, ended or overlap
    at: int


@dataclass(frozen=True)
class ObserveSpeech:
    utterance_id: str
    epoch: int
    attribution: Attribution
    tau: float
    kind: str
    duration_ms: int
    text: str | None
    at: int


@dataclass(frozen=True)
class EchoDropped:
    track_id: str


@dataclass(frozen=True)
class WriteAudio:
    track_id: str
    holders: tuple[str, ...]  # every child whose voice the segment may carry, in ascending order (VOX-I3 S3)


@dataclass(frozen=True)
class CloseRoom:
    reason: str  # fenced, ended, facilitator_lost or error


@dataclass(frozen=True)
class Refused:
    command: str
    reason: str


Effect = (
    SetSubscriptions | StartOutput | SendChunk | StopOutput | SpeechEnded | FloorEvent | ObserveSpeech | EchoDropped | WriteAudio
    | CloseRoom | Refused
)
Step = tuple["RoomConnection", tuple[Effect, ...]]


@dataclass(frozen=True)
class RoomConnection:
    room_connection_id: str
    class_id: str
    room_id: str
    config: RoomConfig = RoomConfig()
    epoch: int | None = None
    tau: float | None = None  # frozen at `opened` (VOX-I4 S4)
    yield_to_children: bool = False  # frozen at `opened`
    mode: RoomMode = RoomMode.CONNECTING
    roster: tuple[RosterEntry, ...] = ()
    tracks: tuple[Track, ...] = ()
    bindings: tuple[Binding, ...] = ()
    invitations: tuple[Invitation, ...] = ()
    out: Stream | None = None
    speech_queue: tuple[VerifiedSpeech, ...] = ()
    out_windows: tuple[Window, ...] = ()  # one per stream started: first chunk to end plus T_tail (VOX-I6 S2)
    next_stream_id: int = 1
    recent_lines: tuple[str, ...] = ()
    last_yield: tuple[str, int] | None = None  # (cause, at) of the last stop; cleared when a stream starts (yieldReq)
    finalized: frozenset[str] = frozenset()
    heard: tuple[tuple[str, Heard], ...] = ()
    pending: tuple[PendingSpeech, ...] = ()
    echo_dropped: int = 0
    fenced: bool = False

    # --- lifecycle -----------------------------------------------------------------------------------------------

    def opened(self, epoch: int, tau: float, roster: tuple[RosterEntry, ...], *, yield_to_children: bool = False) -> Step:
        """The runner opened the room under `epoch`. `tau` and the plan's yield rule are frozen here; a later `opened` changes none."""
        _require_epoch(epoch)
        if not is_unit_interval(tau) or tau == 0.0:
            raise ValueError("tau lies in (0, 1]")
        _require_roster(roster)
        if self.mode is not RoomMode.CONNECTING or self.epoch is not None:
            return self, ()
        live = replace(self, epoch=epoch, tau=float(tau), yield_to_children=yield_to_children, mode=RoomMode.LIVE, roster=roster)
        return live, ()

    def fence(self, epoch: int) -> Step:
        """A smaller epoch than the runner's is closed for good; one with no epoch yet is too."""
        _require_epoch(epoch)
        if self.mode is RoomMode.CLOSED:
            return self, ()
        if self.epoch is not None and self.epoch >= epoch:
            return self, ()
        return self._close("fenced", fenced=True)

    def disconnect(self, reason: str = "ended") -> Step:
        if reason not in CLOSE_REASONS:
            raise ValueError("reason is 'ended', 'error' or 'facilitator_lost'")
        if self.mode is RoomMode.CLOSED:
            return self, ()
        return self._close(reason, fenced=False)

    def _close(self, reason: str, *, fenced: bool) -> Step:
        effects: list[Effect] = []
        if self.out is not None:
            effects.append(StopOutput(self.out.stream_id, self.out.speech.event_id, "closed"))
        effects.append(CloseRoom(reason))
        end = None if self.out is None else self._stream_end(self.out, self.out.started_at)
        closed = replace(
            self, mode=RoomMode.CLOSED, out=None, speech_queue=(), bindings=(), invitations=(), tracks=(),
            out_windows=self._closed_windows(end), fenced=self.fenced or fenced,
        )
        return closed, tuple(effects)

    # --- tracks and subscriptions (VOX-I4 S5, S6; VOX-I6 S1) ------------------------------------------------------

    def subscribe(self, roster: tuple[RosterEntry, ...]) -> Step:
        """The runner's exact roster: a track is subscribed iff its participant (or every child at its device) is eligible."""
        _require_roster(roster)
        if self.mode is not RoomMode.LIVE:
            return self, (Refused("subscribe", "the room is not live"),)
        return self._resubscribed(replace(self, roster=roster))

    def track_started(self, track_id: str, kind: TrackKind, owner: str | None = None) -> Step:
        _require_id(track_id)
        if not isinstance(kind, TrackKind):
            raise ValueError("kind is a TrackKind")
        if self.mode is not RoomMode.LIVE:
            return self, (Refused("track_started", "the room is not live"),)
        if self.track(track_id) is not None:
            return self, (Refused("track_started", "the track exists"),)
        if kind is TrackKind.OWN and not (isinstance(owner, str) and owner.strip()):
            return self, (Refused("track_started", "an own track has one owner"),)
        track = Track(track_id, kind, owner if kind is TrackKind.OWN else None)
        return self._resubscribed(replace(self, tracks=(*self.tracks, track)))

    def track_ended(self, track_id: str) -> Step:
        track = self.track(track_id)
        if track is None or self.mode is not RoomMode.LIVE:
            return self, ()
        effects: tuple[Effect, ...] = (SetSubscriptions((), (track_id,)),) if track.subscribed else ()
        ended = replace(
            self,
            tracks=tuple(t for t in self.tracks if t.track_id != track_id),
            bindings=tuple(b for b in self.bindings if b.track_id != track_id),
            invitations=tuple(i for i in self.invitations if i.track_id != track_id),
        )
        return ended, effects

    def _resubscribed(self, state: RoomConnection) -> Step:
        tracks = tuple(replace(t, subscribed=_subscribable(t, state.roster)) for t in state.tracks)
        # a track that is no longer subscribed is silent, holds no invitation, and its speech is forgotten
        tracks = tuple(t if t.subscribed else replace(t, speaking_since=None, held=False, announced=False) for t in tracks)
        live = {t.track_id for t in tracks if t.subscribed}
        # a binding or an invitation survives only for a child who is still seated at that live device (and so eligible, S6)
        updated = replace(
            state,
            tracks=tracks,
            bindings=tuple(b for b in state.bindings if b.track_id in live and b.participant in state._holders(b.track_id)),
            invitations=tuple(i for i in state.invitations if i.track_id in live and i.participant in state._holders(i.track_id)),
        )
        was = {t.track_id: t.subscribed for t in self.tracks}
        added = tuple(t.track_id for t in tracks if t.subscribed and not was.get(t.track_id, False))
        dropped = tuple(t.track_id for t in tracks if was.get(t.track_id, False) and not t.subscribed)
        effects: tuple[Effect, ...] = (SetSubscriptions(added, dropped),) if added or dropped else ()
        return updated, effects

    # --- the floor: voice activity (VOX-I5, VOX-I6) ---------------------------------------------------------------

    def vad_on(self, track_id: str, at: int) -> Step:
        """A track's voice detector heard speech start. A teacher's onset stops Lumi in this same step (VOX-I5)."""
        _require_ms(at)
        track = self.track(track_id)
        if track is None or not track.subscribed or self.mode is not RoomMode.LIVE:
            return self, (Refused("vad_on", "no subscribed track"),)
        if track.speaking_since is not None:
            return self, ()
        others = any(t.speaking_since is not None and not t.held for t in self.tracks)
        if track.kind is TrackKind.TEACHER:
            speaking = replace(track, speaking_since=at, announced=True)
            state, effects = self._with_track(speaking)._stop("teacher", at)
            events: tuple[Effect, ...] = (FloorEvent(track_id, None, "teacher", "started", at),)
            if others:
                events += (FloorEvent(track_id, None, "teacher", "overlap", at),)
            return state, events + effects
        held = bool(overlap_with_windows(at, at + 1, self.out_windows))
        speaking = replace(track, speaking_since=at, held=held, announced=not held)
        floor: tuple[Effect, ...] = ()
        if not held:
            floor = (FloorEvent(track_id, track.owner, "child", "started", at),)
            if others:
                floor += (FloorEvent(track_id, track.owner, "child", "overlap", at),)
        return self._with_track(speaking), floor

    def vad_off(self, track_id: str, at: int) -> Step:
        _require_ms(at)
        track = self.track(track_id)
        if track is None or not track.subscribed or track.speaking_since is None or self.mode is not RoomMode.LIVE:
            return self, ()
        kind = "teacher" if track.kind is TrackKind.TEACHER else "child"
        silent = replace(track, speaking_since=None, held=False, announced=False)
        ended: tuple[Effect, ...] = (FloorEvent(track_id, track.owner, kind, "ended", at),) if track.announced else ()
        return self._with_track(silent), ended  # a dropped echo emits nothing (VOX-I6 S4)

    def sustain(self, track_id: str, at: int, echo_score: float | None = None) -> Step:
        """A child's speech has lasted a while. If any of it lies in an echo window it counts only with a reference score below ε
        over the elapsed part (VOX-I6 S5); then it is announced, and, when the plan says Lumi yields to children and the speech has
        lasted `barge_ms`, Lumi yields (cause `child_spoke`)."""
        _require_ms(at)
        if echo_score is not None and not is_unit_interval(echo_score):
            raise ValueError("a score lies in [0, 1]")
        track = self.track(track_id)
        if (
            track is None or not track.subscribed or track.speaking_since is None or self.mode is not RoomMode.LIVE
            or track.kind not in (TrackKind.OWN, TrackKind.SHARED)
        ):
            return self, (Refused("sustain", "no child speaking on a subscribed track"),)
        since = track.speaking_since
        if at <= since:
            return self, ()
        if overlap_with_windows(since, at, self.out_windows) and (echo_score is None or echo_score >= self.config.echo_eps):
            return self, ()  # held: an echo until a score says otherwise
        state: RoomConnection = self
        effects: tuple[Effect, ...] = ()
        if not track.announced:
            state = self._with_track(replace(track, held=False, announced=True))
            effects = (FloorEvent(track_id, track.owner, "child", "started", at),)
        if self.yield_to_children and self.out is not None and at - since >= self.config.barge_ms:
            state, stop = state._stop("child_spoke", at)
            effects += stop
        return state, effects

    # --- the outbound voice (VOX-I1 (a), (c); VOX-I5) --------------------------------------------------------------

    def speak(self, message: SpeakMessage, at: int) -> Step:
        """A committed utterance from the runner. Played only if its text matches its verdict hash, never while a teacher speaks,
        one stream at a time."""
        _require_ms(at)
        if self.mode is not RoomMode.LIVE:
            return self, (Refused("speak", "the room is not live"),)
        try:
            speech = VerifiedSpeech.verify(message)
        except UnverifiedSpeech as refusal:
            return self, (Refused("speak", str(refusal)),)
        if self._teacher_speaking():
            return self, (SpeechEnded(speech.event_id, "refused: teacher_speaking"), Refused("speak", "a teacher is speaking"))
        if self.out is None:
            return self._started(speech, at)
        return replace(self, speech_queue=(*self.speech_queue, speech)), ()

    def chunk(self, stream_id: int, pcm: bytes, at: int) -> Step:
        """The next paced chunk of the stream: accepted only for the current stream and only within the lead (VOX-I5 S2, S3)."""
        _require_ms(at)
        if not isinstance(pcm, bytes) or not pcm or len(pcm) % BYTES_PER_MS:
            raise ValueError("a chunk is whole milliseconds of 16 kHz 16-bit PCM")
        if self.out is None or self.out.stream_id != stream_id or self.mode is not RoomMode.LIVE:
            return self, (Refused("chunk", "stale stream"),)
        out = self._played(self.out, at)
        length = len(pcm) // BYTES_PER_MS
        if out.sent_ms - out.played_ms + length > self.config.lead_ms:
            return replace(self, out=out), (Refused("chunk", "beyond the lead"),)
        return replace(self, out=replace(out, sent_ms=out.sent_ms + length)), (SendChunk(stream_id, pcm),)

    def tick(self, at: int) -> Step:
        """Time passes: the part of the stream that has played grows."""
        _require_ms(at)
        if self.out is None:
            return self, ()
        return replace(self, out=self._played(self.out, at)), ()

    def tts_done(self, stream_id: int, at: int) -> Step:
        """The stream ended. The end of a stream that was already stopped is ignored."""
        _require_ms(at)
        if self.out is None or self.out.stream_id != stream_id or self.mode is not RoomMode.LIVE:
            return self, ()
        ended = SpeechEnded(self.out.speech.event_id, "completed")
        state = replace(self, out=None, out_windows=self._closed_windows(self._stream_end(self.out, at)))
        if state.speech_queue:
            following, rest = state.speech_queue[0], state.speech_queue[1:]
            state, started = replace(state, speech_queue=rest)._started(following, at)
            return state, (ended, *started)
        return state, (ended,)

    def yield_(self, cause: str, at: int) -> Step:
        """The runner (or a safety stop) says Lumi yields: stop, drop the queue, never resume."""
        _require_ms(at)
        if cause not in YIELD_CAUSES:
            raise ValueError("a yield has a known cause")
        if self.mode is not RoomMode.LIVE:
            return self, ()
        return self._stop(cause, at)

    def _stop(self, cause: str, at: int) -> Step:
        """The one stop: the stream, its queue and its remaining chunks go in this step, and the stream is not resumed."""
        effects: list[Effect] = []
        windows = self.out_windows
        if self.out is not None:
            effects += [StopOutput(self.out.stream_id, self.out.speech.event_id, cause),
                        SpeechEnded(self.out.speech.event_id, "yielded")]
            windows = self._closed_windows(self._stream_end(self.out, at))
        stopped = replace(self, out=None, speech_queue=(), out_windows=windows, last_yield=(cause, at))
        return stopped, tuple(effects)

    def _started(self, speech: VerifiedSpeech, at: int) -> Step:
        stream = Stream(self.next_stream_id, speech, at)
        lines = ((*self.recent_lines, speech.text))[-self.config.recent_lines:]
        started = replace(
            self, out=stream, next_stream_id=self.next_stream_id + 1, out_windows=(*self.out_windows, (at, None)),
            recent_lines=lines, last_yield=None,
        )
        return started, (StartOutput(stream.stream_id, speech),)

    def _played(self, out: Stream, at: int) -> Stream:
        return replace(out, played_ms=min(out.sent_ms, max(out.played_ms, at - out.started_at)))

    def _stream_end(self, out: Stream, at: int) -> int:
        """When a stopped stream's audio is really over: what was sent plays out (the lead), then the room's tail."""
        return max(at, out.started_at + out.sent_ms) + self.config.tail_ms

    def _closed_windows(self, end: int | None) -> tuple[Window, ...]:
        if end is None:
            return self.out_windows
        *earlier, (start, _) = self.out_windows
        return (*earlier, (start, end))

    def echo_overlap(self, start_ms: int, end_ms: int) -> tuple[Interval, ...]:
        """The parts of a segment that lie in Lumi's echo windows: what the `EchoReference` must score (VOX-I6 S3)."""
        return overlap_with_windows(start_ms, end_ms, self.out_windows)

    # --- invitation and finalization (VOX-I4, VOX-I6) --------------------------------------------------------------

    def invite(self, track_id: str, participant: str, from_ms: int, until_ms: int) -> Step:
        """`011` invited `participant` to answer on a shared track in this window: the only thing that can anchor a binding."""
        _require_id(participant)
        if not (_is_ms(from_ms, 0) and _is_ms(until_ms, 0) and from_ms < until_ms):
            raise ValueError("a response window starts before it ends")
        track = self.track(track_id)
        if track is None or not track.subscribed or track.kind is not TrackKind.SHARED or self.mode is not RoomMode.LIVE:
            return self, (Refused("invite", "no subscribed shared track"),)
        if participant not in self._holders(track_id):  # a subscribed track's holders are all eligible (VOX-I4 S6)
            return self, (Refused("invite", "not a child at that device"),)
        kept = tuple(i for i in self.invitations if i.track_id != track_id)
        return replace(self, invitations=(*kept, Invitation(track_id, participant, from_ms, until_ms))), ()

    def finalize(self, segment: Segment, utterance_id: str, at: int) -> Step:
        """A final transcript of a track. The attribution is assigned here, once, from the segment's own evidence; an echo is
        dropped and counted and credits no one."""
        _require_id(utterance_id)
        _require_ms(at)
        track = self.track(segment.track_id)
        if self.mode is not RoomMode.LIVE or self.tau is None or self.epoch is None:
            return self, (Refused("finalize", "the room is not live"),)
        if track is None or not track.subscribed:
            return self, (Refused("finalize", "no subscribed track"),)
        if track.kind not in (TrackKind.OWN, TrackKind.SHARED):
            return self, (Refused("finalize", "no speech from this track"),)
        if utterance_id in self.finalized:
            return self, (Refused("finalize", "utterance id already assigned"),)
        overlap = self.echo_overlap(segment.start_ms, segment.end_ms)
        if overlap and self._is_echo(segment, overlap):
            return replace(self, echo_dropped=self.echo_dropped + 1), (EchoDropped(track.track_id),)
        state: RoomConnection = self
        if track.kind is TrackKind.OWN:
            attribution = self._by_track(track, segment)
        else:
            state, attribution = self._by_diarization(track, segment)
        text = segment.transcript.text if isinstance(attribution, Known) else None
        duration = segment.end_ms - segment.start_ms
        record = Heard(attribution, self.tau, track.track_id, sum(hi - lo for lo, hi in overlap), duration)
        kind = "child" if isinstance(attribution, Known) else "unknown"
        pending = PendingSpeech(utterance_id, attribution, self.tau, kind, duration, text, at)
        done = replace(
            state, finalized=state.finalized | {utterance_id}, heard=(*state.heard, (utterance_id, record)),
            pending=(*state.pending, pending),
        )
        return done, ()

    def _is_echo(self, segment: Segment, overlap: tuple[Interval, ...]) -> bool:
        """A segment that overlaps an echo window is an echo unless the reference scored every overlapping stretch below ε and
        the words do not match Lumi's recent lines. A stretch that was not scored is not known to be clean."""
        scores = {(s.start, s.end): s.score for s in segment.echo_scores}
        worst = max(scores.get(part, 1.0) for part in overlap)
        if worst >= self.config.echo_eps:
            return True
        return text_match(segment.transcript.text, self.recent_lines) >= self.config.text_theta

    def _by_track(self, track: Track, segment: Segment) -> Attribution:
        assert track.owner is not None  # S5: an own track has its owner
        confidence = min(self.config.c_track, 1.0 - segment.second_voice)
        if confidence >= self._tau():
            return Known(track.owner, Source.TRACK, confidence)
        return Unattributed(Reason.LOW_CONFIDENCE)

    def _by_diarization(self, track: Track, segment: Segment) -> tuple[RoomConnection, Attribution]:
        diarization = segment.diarization
        if diarization is None:
            return self, Unattributed(Reason.MIXED_TRACK_UNBOUND)
        if diarization.overlap or len(diarization.clusters) > 1:
            return self, Unattributed(Reason.OVERLAP)
        if not diarization.clusters or diarization.clusters[0].cluster_id is None:
            return self, Unattributed(Reason.UNKNOWN_SPEAKER)
        cluster = diarization.clusters[0]
        assert cluster.cluster_id is not None
        invitation = self._anchor(track.track_id, segment)
        if invitation is not None:
            return self._bound(track, cluster.cluster_id, cluster.confidence, invitation)
        binding = self._binding(track.track_id, cluster.cluster_id)
        if binding is None:
            return self, Unattributed(Reason.MIXED_TRACK_UNBOUND)
        return self, self._known_by_diarization(binding.participant, min(cluster.confidence, binding.confidence))

    def _anchor(self, track_id: str, segment: Segment) -> Invitation | None:
        for invitation in self.invitations:
            if invitation.track_id == track_id and invitation.from_ms <= segment.start_ms < invitation.until_ms:
                return invitation
        return None

    def _bound(self, track: Track, cluster_id: str, diarizer: float, invitation: Invitation) -> tuple[RoomConnection, Attribution]:
        """An anchored observation: one cluster, no overlap, inside the response window of an invitation. It makes (or refreshes) the
        cluster's binding and uses the invitation once. A cluster already bound to someone else is unbound and credits nobody."""
        others = tuple(b for b in self.bindings if not (b.track_id == track.track_id and b.cluster_id == cluster_id))
        spent = tuple(i for i in self.invitations if i is not invitation)
        old = self._binding(track.track_id, cluster_id)
        if old is not None and old.participant != invitation.participant:
            return replace(self, bindings=others, invitations=spent), Unattributed(Reason.MIXED_TRACK_UNBOUND)
        confidence = min(diarizer, self.config.c_anchor)
        binding = Binding(track.track_id, cluster_id, invitation.participant, confidence)
        state = replace(self, bindings=(*others, binding), invitations=spent)
        return state, self._known_by_diarization(invitation.participant, min(diarizer, confidence))

    def _known_by_diarization(self, participant: str, confidence: float) -> Attribution:
        if confidence >= self._tau():
            return Known(participant, Source.DIARIZATION, confidence)
        return Unattributed(Reason.LOW_CONFIDENCE)

    def _binding(self, track_id: str, cluster_id: str) -> Binding | None:
        for binding in self.bindings:
            if binding.track_id == track_id and binding.cluster_id == cluster_id:
                return binding
        return None

    # --- delivery to the runner ------------------------------------------------------------------------------------

    def deliver(self) -> Step:
        """Send the oldest unacknowledged utterance with its own id and this connection's epoch; call again to retry."""
        if self.mode is RoomMode.CLOSED or self.fenced or self.epoch is None or not self.pending:
            return self, ()
        head = self.pending[0]
        sent = ObserveSpeech(head.utterance_id, self.epoch, head.attribution, head.tau, head.kind, head.duration_ms, head.text, head.at)
        return self, (sent,)

    def ack(self, utterance_id: str) -> Step:
        _require_id(utterance_id)
        return replace(self, pending=tuple(p for p in self.pending if p.utterance_id != utterance_id)), ()

    # --- room audio retention (VOX-I3) -------------------------------------------------------------------------------

    def write_audio(self, track_id: str) -> Step:
        """What a retained segment of this track needs: the children whose voice it may carry, from the roster and not from any
        attribution (an unattributed or overlapped segment still has holders). A teacher's track has no store."""
        holders = self.holders_of(track_id)
        if self.mode is not RoomMode.LIVE or not holders:
            return self, (Refused("write_audio", "no child holds this track"),)
        return self, (WriteAudio(track_id, holders),)

    # --- helpers ---------------------------------------------------------------------------------------------------

    def _tau(self) -> float:
        assert self.tau is not None
        return self.tau

    def track(self, track_id: str) -> Track | None:
        for track in self.tracks:
            if track.track_id == track_id:
                return track
        return None

    def _with_track(self, track: Track) -> RoomConnection:
        return replace(self, tracks=tuple(track if t.track_id == track.track_id else t for t in self.tracks))

    def _teacher_speaking(self) -> bool:
        return any(t.kind is TrackKind.TEACHER and t.speaking_since is not None for t in self.tracks)

    def holders_of(self, track_id: str) -> tuple[str, ...]:
        """The children whose voice a track may carry: the owner of an own track, the children seated at a shared device (from the
        roster, whatever their eligibility), nobody for a teacher's or Lumi's."""
        track = self.track(track_id)
        if track is None or track.kind not in (TrackKind.OWN, TrackKind.SHARED):
            return ()
        if track.kind is TrackKind.OWN:
            return () if track.owner is None else (track.owner,)
        return self._holders(track_id)

    def _holders(self, track_id: str) -> tuple[str, ...]:
        return tuple(sorted(e.participant for e in self.roster if e.role == "child" and e.device == track_id))


def _subscribable(track: Track, roster: tuple[RosterEntry, ...]) -> bool:
    """VOX-I4 S6: the subscriptions are exactly the tracks of the eligible roster; the teacher's is for activity only."""
    if track.kind is TrackKind.TEACHER:
        return True
    if track.kind is TrackKind.OWN:
        return any(e.participant == track.owner and e.role == "child" and e.eligible for e in roster)
    if track.kind is TrackKind.SHARED:
        here = [e for e in roster if e.role == "child" and e.device == track.track_id]
        return bool(here) and all(e.eligible for e in here)
    return False  # Lumi's own track is never subscribed (VOX-I6 S1)


def _is_ms(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _require_ms(value: object) -> None:
    if not _is_ms(value, 0):
        raise ValueError("a time is a non-negative whole number of milliseconds")


def _require_epoch(epoch: object) -> None:
    if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 0:
        raise ValueError("an epoch is a non-negative integer")


def _require_id(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("an id is a non-empty string")


def _require_roster(roster: object) -> None:
    if not isinstance(roster, tuple) or not all(isinstance(e, RosterEntry) for e in roster):
        raise ValueError("a roster is a tuple of RosterEntry")
    if len({e.participant for e in roster}) != len(roster):
        raise ValueError("a participant appears once in a roster")
