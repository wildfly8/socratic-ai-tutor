"""The gateway's room on the self-hosted LiveKit server: `PlatformRoom` over the Python rtc SDK (006-voice VOX-D22, VOX-D26, T107b, T112).

`transport_platform.RoomBridge` keeps the rules of a platform transport (who is admitted as a learner, one learner per connection, a
room bound to one session, the learner's messages in order, the fence by removal). This module is the wrapper that gives it a real room:
the gateway joins the session's room as a participant of its own, audio only, and turns the SDK's events into the bridge's calls and the
bridge's sends into the SDK's. The SDK (`livekit.rtc` and `livekit.api`) is injected, so that every rule below is tested with a fake of
its surface (`tests/fakes_livekit.py`, and the contract test of every `ClientTransport` adapter,
`tests/contract/voice/test_client_transport.py`, runs through it); the real packages are imported only here and in `livekit_tokens`, and
only when none is injected.

What the wrapper keeps:

- **Joins as a participant, audio only, after a permit.** `LiveKitRoom.open` asks the learner's gate for a permit (VOX-D20) for the
  platform's registry entry before it connects, joins with the gateway's own token (`LiveKitTokenIssuer.gateway_token`: the microphone
  and data, no powers over the room), and subscribes to nothing automatically: only the microphone of a participant that the bridge
  admitted as a learner is subscribed to. No camera is ever subscribed to or published (010's tripwire scans `web/`; here no video track
  is created).
- **Never reports its own participant.** The SDK reports remote participants only, and an event that names the gateway's own identity is
  dropped as well.
- **Claims are read from the signed token, not from the participant.** The room tells the other participants a participant's permissions
  (the sources it may publish, whether it is hidden, a recorder or an agent) and its metadata, which the product's backend signed into
  the token (`grant_metadata`: the token's life, its room and session, its role); `RoomGrant` is built from those, and a participant
  with no valid metadata gets no life and is refused.
- **In order.** The SDK calls its handlers as it likes; every event goes into one queue that a single task drains, in the order it came,
  and the data and audio of a learner are handed to the bridge by tasks started in that order (the bridge's own per-learner lock keeps
  them in order), so that a message sent right after the join is not counted as a stranger's.
- **Whole 10 ms frames** (`FrameChunker`): what the SDK delivers is re-chunked into whole frames of 160 samples before the bridge sees
  it (any number of them, at most 100 together), and what the gateway sends (the synthesizer's chunks, any length) into whole frames
  before it is captured; the tail of an utterance that is not a whole frame is padded with silence after `tail_flush_s` without more
  audio.
- **The tutor's voice is for one learner.** Each admitted learner gets a track of its own and the room's track permissions say that only
  that learner may subscribe to it; nobody may subscribe to anything until a permission is given. The queue of a track is
  `audio_queue_ms` long (250 ms), so that sending the synthesizer's chunks is paced at about real time and the audio that is still to be
  heard when a stream is cut is short; and `interrupt_audio` clears it (a barge-in).
- **Data before removal.** A message that was handed to the platform is given `remove_grace_s` to reach the participant, and every send
  that is in flight is waited for, before the participant is removed through the server API (the fence message must arrive: a learner
  never told that it was fenced reconnects and fences the other window). The SDK's `publish_data` returns when the data is handed to the
  data channel, not when it is delivered, which is why the grace exists; an acknowledged message (an RPC to the client) would replace it
  and needs the client's side.
- **Recording, egress and observability off.** The room is made without an egress configuration and without agent dispatch
  (`livekit_tokens`), no token carries a recorder, hidden or observability grant, and nothing here starts an egress. The server's
  configuration (`infra/`, T112) is the other half.
- **Typed, quiet failures.** What the wrapper raises into the platform's callbacks is collected in `errors` (counted, not logged: no
  learner's words are in it).

Not verified against a real server: nothing in this repository runs a LiveKit server. Everything above is tested against a fake of the
SDK's documented surface, and `tests/unit/voice/test_livekit_surface.py` compares that fake with the installed SDK's signatures when the
optional group is installed.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.family.contracts import ProcessorGuard

from ..application.gateway import GatewayHub
from ..application.ports import PermitSource, SpeechUnavailable
from ..domain.audio import SAMPLE_RATE
from .livekit_tokens import LiveKitConfig, LiveKitTokenIssuer, import_livekit_api, parse_grant_metadata, room_name_for
from .model_pin import EngineNotInstalled
from .speech_processors import authorize
from .transport_platform import MAX_GRANT_TTL_S, RoomBridge, RoomGrant

DATA_TOPIC = "voice"  # the topic of the client's protocol messages and of the gateway's: the room's data channel is this protocol's alone
FRAME_SAMPLES = SAMPLE_RATE // 100  # 10 ms
FRAME_BYTES = FRAME_SAMPLES * 2
MAX_CHUNK_FRAMES = 100  # the hub takes at most a second of audio at once (`MAX_AUDIO_FRAME_BYTES`)
ALL_SOURCES = frozenset({"camera", "microphone", "other"})  # a token that lists no sources may publish every kind of track
_SOURCE_NAMES = {1: "camera", 2: "microphone"}  # the platform's TrackSource, by value; any other value is "unknown-<n>": not a learner's
MICROPHONE = "microphone"
MAX_ERRORS = 50
EVENTS = (
    "participant_connected",
    "participant_disconnected",
    "data_received",
    "track_published",
    "track_subscribed",
    "track_unsubscribed",
    "disconnected",
)  # the SDK's events that the wrapper listens to


def _import_rtc() -> Any:
    try:
        from livekit import rtc
    except ImportError as missing:
        raise EngineNotInstalled("livekit is not installed (the optional group voice-speech)") from missing
    return rtc


def _little_endian(data: bytes) -> bytes:
    """PCM16 as the protocol carries it (little-endian) from the SDK's native samples, and back."""
    if sys.byteorder == "little":
        return data
    swapped = bytearray(data)
    swapped[0::2], swapped[1::2] = data[1::2], data[0::2]
    return bytes(swapped)


class FrameChunker:
    """Re-chunks PCM16 of any length into whole 10 ms frames of 16 kHz mono (320 bytes), at most `MAX_CHUNK_FRAMES` to a chunk, and keeps
    the rest."""

    def __init__(self) -> None:
        self._rest = bytearray()

    @property
    def pending(self) -> int:
        """Bytes held back: less than a frame."""
        return len(self._rest)

    def push(self, data: bytes) -> list[bytes]:
        self._rest += data
        whole = len(self._rest) // FRAME_BYTES * FRAME_BYTES
        step = MAX_CHUNK_FRAMES * FRAME_BYTES
        chunks = [bytes(self._rest[at:min(whole, at + step)]) for at in range(0, whole, step)]
        del self._rest[:whole]
        return chunks

    def take_padded(self) -> bytes | None:
        """What is held back, padded with silence to a whole frame (a whole frame of an utterance's end), or None when nothing is."""
        if not self._rest:
            return None
        frame = bytes(self._rest) + b"\x00" * (FRAME_BYTES - len(self._rest))
        self._rest.clear()
        return frame

    def reset(self) -> None:
        self._rest.clear()


@dataclass(frozen=True)
class LiveKitRoomOptions:
    audio_queue_ms: int = 250
    tail_flush_s: float = 0.05
    remove_grace_s: float = 0.3
    max_grant_ttl_s: float = MAX_GRANT_TTL_S
    connect_timeout_s: float = 10.0

    def __post_init__(self) -> None:
        positive = self.tail_flush_s > 0 and self.connect_timeout_s > 0 and self.max_grant_ttl_s > 0
        if self.audio_queue_ms < 20 or self.remove_grace_s < 0 or not positive:
            raise ValueError("the queue holds at least 20 ms, and the waits are not negative (the tail's and the timeout positive)")


@dataclass
class _Voice:
    """The tutor's track for one learner."""

    source: Any
    track: Any
    sid: str
    chunker: FrameChunker
    lock: asyncio.Lock
    tail: asyncio.TimerHandle | None = None


_Event = tuple[str, tuple[Any, ...]]


class LiveKitRoom:
    """`PlatformRoom` for one session's room. Built with `LiveKitRoom.open`."""

    def __init__(
        self,
        *,
        session_id: str,
        hub: GatewayHub,
        config: LiveKitConfig,
        issuer: LiveKitTokenIssuer,
        rtc: Any,
        api: Any,
        options: LiveKitRoomOptions = LiveKitRoomOptions(),
        identity: str | None = None,
    ) -> None:
        self.name = room_name_for(session_id)
        self.session_id = session_id
        self.identity = identity or f"gateway-{session_id}"
        self._config, self._issuer, self._rtc, self._api, self._options = config, issuer, rtc, api, options
        self._room: Any = None
        self._client: Any = None
        self.bridge = RoomBridge(self, hub, max_grant_ttl_s=options.max_grant_ttl_s)
        self.errors: deque[BaseException] = deque(maxlen=MAX_ERRORS)
        self._events: asyncio.Queue[_Event | None] = asyncio.Queue()
        self._pump_task: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._voices: dict[str, _Voice] = {}
        self._voice_locks: dict[str, asyncio.Lock] = {}
        self._data_locks: dict[str, asyncio.Lock] = {}
        self._data_sent: set[str] = set()
        self._readers: dict[str, asyncio.Task[None]] = {}
        self._closed = False
        self._busy = False  # the pump is handling an event

    # --- opening ---------------------------------------------------------------------------------------------------------------

    @classmethod
    async def open(
        cls,
        *,
        session_id: str,
        hub: GatewayHub,
        config: LiveKitConfig,
        permits: PermitSource,
        guard: ProcessorGuard,
        rtc: Any = None,
        api: Any = None,
        options: LiveKitRoomOptions = LiveKitRoomOptions(),
        identity: str | None = None,
    ) -> LiveKitRoom:
        """Join the session's room. The learner's gate gives the permit for this call (VOX-D20): `ProcessorNotPermitted` or
        `GateUnavailable` when it does not, and then nothing was connected."""
        sdk_rtc = rtc if rtc is not None else _import_rtc()
        sdk_api = api if api is not None else import_livekit_api()
        issuer = LiveKitTokenIssuer(config, permits, guard=guard, api=sdk_api, ttl_s=min(options.max_grant_ttl_s, 600.0))
        room = cls(
            session_id=session_id, hub=hub, config=config, issuer=issuer, rtc=sdk_rtc, api=sdk_api, options=options, identity=identity
        )
        async with permits.permit() as permit:
            authorize(guard, permit)
            await room._join()
        return room

    async def _join(self) -> None:
        rtc = self._rtc
        self._client = self._api.LiveKitAPI(self._config.http_url, self._config.api_key, self._config.api_secret)
        try:
            await self._issuer.ensure_room(self.session_id)
            token = self._issuer.gateway_token(self.session_id, self.identity)
            self._room = rtc.Room()
            for event in EVENTS:
                self._room.on(event, self._handler(event))
            self._pump_task = asyncio.get_running_loop().create_task(self._pump())
            try:
                await asyncio.wait_for(
                    self._room.connect(self._config.url, token, options=rtc.RoomOptions(auto_subscribe=False, dynacast=False)),
                    self._options.connect_timeout_s,
                )
            except Exception as failure:
                raise SpeechUnavailable("the audio platform could not be joined", retryable=True) from failure
            # nobody may subscribe to the gateway's tracks until a permission is given, for one track and one learner at a time
            await self._room.local_participant.set_track_subscription_permissions(allow_all_participants=False, participant_permissions=[])
            for participant in list(self._room.remote_participants.values()):
                self._queue("participant_connected", participant)
                for publication in list(participant.track_publications.values()):
                    self._queue("track_published", publication, participant)
        except BaseException:
            await self._abandon()
            raise

    async def _abandon(self) -> None:
        self._closed = True
        if self._pump_task is not None:
            self._pump_task.cancel()
        if self._room is not None:
            with contextlib.suppress(Exception):
                await self._room.disconnect()
        if self._client is not None:
            with contextlib.suppress(Exception):
                await self._client.aclose()

    # --- the platform's events: one queue, drained in order --------------------------------------------------------------------

    def _handler(self, event: str) -> Callable[..., None]:
        def handle(*args: Any) -> None:
            self._queue(event, *args)

        return handle

    def _queue(self, event: str, *args: Any) -> None:
        if not self._closed:
            self._events.put_nowait((event, args))

    async def _pump(self) -> None:
        while True:
            item = await self._events.get()
            if item is None:
                return
            event, args = item
            self._busy = True
            try:
                await self._dispatch(event, args)
            except Exception as failure:  # noqa: BLE001  (an event that could not be handled: counted, and the next is handled)
                self.errors.append(failure)
            finally:
                self._busy = False

    async def _dispatch(self, event: str, args: tuple[Any, ...]) -> None:
        if event == "participant_connected":
            (participant,) = args
            if participant.identity != self.identity:
                await self.bridge.on_participant_joined(self._grant(participant))
        elif event == "participant_disconnected":
            (participant,) = args
            if participant.identity != self.identity:
                self._cancel_reader(participant.identity)
                self._spawn(self._forget(participant.identity))
                await self.bridge.on_participant_left(participant.identity)
        elif event == "data_received":
            (packet,) = args
            sender = packet.participant
            if sender is None or sender.identity == self.identity or packet.topic != DATA_TOPIC:
                self.bridge.drop_foreign()  # the server's API, or a channel that is not the client's protocol
            else:
                self._spawn(self.bridge.on_data(sender.identity, bytes(packet.data)))
        elif event == "track_published":
            publication, participant = args
            if participant.identity != self.identity and self._is_microphone(publication) and self.bridge.admitted(participant.identity):
                publication.set_subscribed(True)
        elif event == "track_subscribed":
            track, publication, participant = args
            identity = participant.identity
            if identity != self.identity and self._is_microphone(publication) and self.bridge.admitted(identity):
                self._cancel_reader(identity)
                self._readers[identity] = self._spawn(self._read_audio(identity, track))
        elif event == "track_unsubscribed":
            _track, _publication, participant = args
            self._cancel_reader(participant.identity)
        elif event == "disconnected":
            await self.bridge.on_room_closed()

    def _is_microphone(self, publication: Any) -> bool:
        return bool(publication.source == self._rtc.TrackSource.SOURCE_MICROPHONE)

    def _grant(self, participant: Any) -> RoomGrant:
        """The claims of a participant as the room reports them (see the module's note): refused unless they are exactly a learner's."""
        permission = participant.permissions
        if getattr(permission, "can_publish", False):
            listed = {_SOURCE_NAMES.get(int(source), f"unknown-{int(source)}") for source in getattr(permission, "can_publish_sources", ())}
            sources = frozenset(listed) if listed else ALL_SOURCES  # an empty list is every source
        else:
            sources = frozenset()
        privileged = any(
            bool(getattr(permission, name, False))
            for name in ("hidden", "recorder", "agent", "can_update_metadata", "can_subscribe_metrics", "can_manage_agent_session")
        )
        claims = parse_grant_metadata(participant.metadata)
        if claims is None or claims.role != "learner" or claims.session_id != self.session_id:
            return RoomGrant(identity=participant.identity, room="", publish_sources=sources, privileged=True, ttl_s=0.0)
        return RoomGrant(
            identity=participant.identity, room=claims.room, publish_sources=sources, privileged=privileged, ttl_s=claims.ttl_s
        )

    # --- from the learner's participant ----------------------------------------------------------------------------------------

    async def _read_audio(self, identity: str, track: Any) -> None:
        rtc = self._rtc
        stream = rtc.AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1, frame_size_ms=10)
        chunker = FrameChunker()
        try:
            async for event in stream:
                frame = event.frame
                if frame.sample_rate != SAMPLE_RATE or frame.num_channels != 1:
                    self.bridge.drop_foreign()
                    continue
                for chunk in chunker.push(_little_endian(bytes(frame.data))):
                    await self.bridge.on_audio(identity, chunk)
        finally:
            with contextlib.suppress(Exception):
                await stream.aclose()

    def _cancel_reader(self, identity: str) -> None:
        reader = self._readers.pop(identity, None)
        if reader is not None:
            reader.cancel()

    # --- PlatformRoom: what the bridge asks of the platform --------------------------------------------------------------------

    async def send_data(self, identity: str, data: bytes) -> None:
        async with self._lock(self._data_locks, identity):
            await self._room.local_participant.publish_data(data, reliable=True, destination_identities=[identity], topic=DATA_TOPIC)
            self._data_sent.add(identity)

    async def send_audio(self, identity: str, pcm: bytes) -> None:
        voice = await self._voice(identity)
        async with voice.lock:
            if voice.tail is not None:
                voice.tail.cancel()
                voice.tail = None
            for chunk in voice.chunker.push(pcm):
                for at in range(0, len(chunk), FRAME_BYTES):
                    await self._capture(voice, chunk[at:at + FRAME_BYTES])
            if voice.chunker.pending:
                voice.tail = asyncio.get_running_loop().call_later(self._options.tail_flush_s, self._flush_tail, identity)

    async def _capture(self, voice: _Voice, frame: bytes) -> None:
        await voice.source.capture_frame(self._rtc.AudioFrame(_little_endian(frame), SAMPLE_RATE, 1, FRAME_SAMPLES))

    def _flush_tail(self, identity: str) -> None:
        voice = self._voices.get(identity)
        if voice is not None and not self._closed:
            self._spawn(self._pad_tail(voice))

    async def _pad_tail(self, voice: _Voice) -> None:
        async with voice.lock:
            voice.tail = None
            frame = voice.chunker.take_padded()
            if frame is not None:
                await self._capture(voice, frame)

    async def interrupt_audio(self, identity: str) -> None:
        """Cut the tutor's voice for this learner now: what was queued and not yet played is dropped (a barge-in)."""
        voice = self._voices.get(identity)
        if voice is not None:
            if voice.tail is not None:
                voice.tail.cancel()
                voice.tail = None
            voice.chunker.reset()
            voice.source.clear_queue()

    async def remove(self, identity: str) -> None:
        """Flush what was sent to the participant, then remove it through the server API."""
        async with self._lock(self._data_locks, identity):  # every send that is in flight has been handed to the platform
            if identity in self._data_sent:
                await asyncio.sleep(self._options.remove_grace_s)  # and the platform is given time to deliver it
        self._cancel_reader(identity)
        await self._forget(identity)
        try:
            await self._client.room.remove_participant(self._api.RoomParticipantIdentity(room=self.name, identity=identity))
        except Exception as failure:
            raise OSError("the audio platform could not remove the participant") from failure

    # --- the tutor's track for a learner ---------------------------------------------------------------------------------------

    async def _voice(self, identity: str) -> _Voice:
        async with self._lock(self._voice_locks, identity):
            voice = self._voices.get(identity)
            if voice is not None:
                return voice
            rtc = self._rtc
            local = self._room.local_participant
            source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=self._options.audio_queue_ms)
            track = rtc.LocalAudioTrack.create_audio_track(f"tutor-{identity}", source)
            publication = await local.publish_track(track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
            voice = _Voice(source, track, str(publication.sid), FrameChunker(), asyncio.Lock())
            self._voices[identity] = voice
            await self._permit_tracks()
            return voice

    async def _permit_tracks(self) -> None:
        """Each learner may subscribe to its own tutor track and to no other: the permissions are rewritten whole, from the tracks that
        exist."""
        rtc = self._rtc
        permissions = [
            rtc.ParticipantTrackPermission(participant_identity=identity, allow_all=False, allowed_track_sids=[voice.sid])
            for identity, voice in self._voices.items()
        ]
        await self._room.local_participant.set_track_subscription_permissions(
            allow_all_participants=False, participant_permissions=permissions
        )

    async def _forget(self, identity: str) -> None:
        voice = self._voices.pop(identity, None)
        self._data_sent.discard(identity)
        if voice is None:
            return
        if voice.tail is not None:
            voice.tail.cancel()
        with contextlib.suppress(Exception):
            await self._room.local_participant.unpublish_track(voice.sid)
            await voice.source.aclose()
            await self._permit_tracks()

    @staticmethod
    def _lock(locks: dict[str, asyncio.Lock], identity: str) -> asyncio.Lock:
        return locks.setdefault(identity, asyncio.Lock())

    # --- tasks and closing -----------------------------------------------------------------------------------------------------

    def _spawn(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (failure := task.exception()) is not None:
            self.errors.append(failure)

    async def drain(self, timeout_s: float = 2.0) -> None:
        """Wait until the events that came in have been handled (shutdown, and the tests)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while loop.time() < deadline:
            readers = set(self._readers.values())
            if self._events.empty() and not self._busy and all(task.done() or task in readers for task in self._tasks):
                return
            await asyncio.sleep(0.002)

    async def close(self, *, delete_room: bool = True) -> None:
        """Leave the room (and, as the product's backend does at the end of a session, delete it: nobody is left in it)."""
        if self._closed:
            return
        await self.bridge.on_room_closed()
        self._closed = True
        self._events.put_nowait(None)
        for identity in list(self._readers):
            self._cancel_reader(identity)
        for identity in list(self._voices):
            await self._forget(identity)
        with contextlib.suppress(Exception):
            await self._room.disconnect()
        if delete_room:
            with contextlib.suppress(Exception):
                await self._client.room.delete_room(self._api.DeleteRoomRequest(room=self.name))
        with contextlib.suppress(Exception):
            await self._client.aclose()
        for task in list(self._tasks):
            task.cancel()
        if self._pump_task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._pump_task

