"""A fake of the LiveKit SDK's surface that the gateway's room wrapper uses, and the room that it runs in (006-voice T107b, VOX-D22, VOX-D26).

The wrapper (`voice/adapters/transport_livekit.py`) takes the SDK as two injected modules, `rtc` and `api`. `FakeSdk` is both: `FakeSdk.rtc` has
the names and the signatures of the parts of `livekit.rtc` that the wrapper calls (`Room`, `AudioSource`, `AudioFrame`, `AudioStream`,
`LocalAudioTrack`, `TrackPublishOptions`, `TrackSource`, `TrackKind`, `ParticipantTrackPermission`, `RoomOptions`) and `FakeSdk.api` those of
`livekit.api` (`AccessToken`, `VideoGrants`, `LiveKitAPI`, `CreateRoomRequest`, `DeleteRoomRequest`, `RoomParticipantIdentity`).
`tests/unit/voice/test_livekit_surface.py` compares both with the installed SDK's signatures when the optional group is installed, so that
the fake cannot drift from what it stands for.

`FakeServer` is the server and the learners' browsers: one per room, it decides who may subscribe to which track (as the server does from the
gateway's track permissions), delivers data to the destination it names, reports events to the gateway's room as the SDK does (synchronously,
from its own handler list), and keeps what each participant received. The tokens are not signed: `AccessToken.to_jwt` returns the claims as JSON,
which `FakeServer.claims` reads back. No network, no real voice: the audio is synthetic.

`LiveKitAdapter` is the contract test's `Adapter` for the transport: a gateway hub of fakes behind `LiveKitRoom`, learners that join through the
fake server, and strangers (participants whose token could do more).
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.voice.adapters.livekit_tokens import LiveKitConfig, grant_metadata
from socratic_ai_tutor.voice.adapters.speech_processors import LIVEKIT_ENTRY, guard_for
from socratic_ai_tutor.voice.adapters.transport_livekit import DATA_TOPIC, LiveKitRoom, LiveKitRoomOptions
from tests.integration.voice.gateway_rig import TOKENS, Rig, make_rig

MICROPHONE, CAMERA = 2, 1  # `livekit.protocol.models.TrackSource`
CONFIG = LiveKitConfig("wss://livekit.test", "synthetic-key", "synthetic-secret")


def permit_source(*, entry: object = LIVEKIT_ENTRY, consent: bool = True) -> Any:
    """A `PermitSource` over the family's own `GateToken`: it permits the platform's entry for the purpose `lesson` while `consent` holds."""
    token = GateToken(consent, frozenset({"core"}), 1, frozenset({LIVEKIT_ENTRY.hash}))

    class Source:
        def __init__(self) -> None:
            self.blocks = 0

        @asynccontextmanager
        async def permit(self) -> Any:
            self.blocks += 1
            yield token

    return Source()


# --- the SDK's classes -----------------------------------------------------------------------------------------------------------


@dataclass
class AudioFrame:
    data: bytes
    sample_rate: int
    num_channels: int
    samples_per_channel: int


@dataclass
class RoomOptions:
    auto_subscribe: bool = True
    dynacast: bool = False


@dataclass
class TrackPublishOptions:
    source: int = 0


@dataclass
class ParticipantTrackPermission:
    participant_identity: str = ""
    allow_all: bool = False
    allowed_track_sids: list[str] = field(default_factory=list)


@dataclass
class DataPacket:
    data: bytes
    kind: int
    participant: Any
    topic: str | None = None


@dataclass
class AudioFrameEvent:
    frame: AudioFrame


class AudioSource:
    """The gateway's source: what is captured goes to the server, which hands it to whoever may hear the track."""

    def __init__(self, sample_rate: int, num_channels: int, queue_size_ms: int = 1000, loop: Any = None) -> None:
        self.sample_rate, self.num_channels, self.queue_size_ms = sample_rate, num_channels, queue_size_ms
        self.frames: list[AudioFrame] = []
        self.cleared = 0
        self.closed = False
        self.sink: Callable[[AudioSource, AudioFrame], None] | None = None  # set when the track is published

    async def capture_frame(self, frame: AudioFrame) -> None:
        if self.closed:
            return
        self.frames.append(frame)
        if self.sink is not None:
            self.sink(self, frame)
        await asyncio.sleep(0)

    def clear_queue(self) -> None:
        self.cleared += 1

    async def aclose(self) -> None:
        self.closed = True


class LocalAudioTrack:
    def __init__(self, name: str, source: AudioSource) -> None:
        self.name, self.source = name, source

    @staticmethod
    def create_audio_track(name: str, source: AudioSource) -> LocalAudioTrack:
        return LocalAudioTrack(name, source)


class RemoteAudioTrack:
    """A learner's microphone as the gateway receives it: frames that the server pushes."""

    kind = 1  # TrackKind.KIND_AUDIO

    def __init__(self) -> None:
        self.queue: asyncio.Queue[AudioFrame | None] = asyncio.Queue()


class AudioStream:
    def __init__(self, track: RemoteAudioTrack, loop: Any = None, capacity: int = 0, sample_rate: int = 48000, num_channels: int = 1,
                 frame_size_ms: int | None = None, noise_cancellation: Any = None, auto_close_noise_cancellation: bool = True, **kwargs: Any) -> None:
        self.track, self.sample_rate, self.num_channels, self.frame_size_ms = track, sample_rate, num_channels, frame_size_ms
        self.closed = False

    def __aiter__(self) -> AudioStream:
        return self

    async def __anext__(self) -> AudioFrameEvent:
        frame = await self.track.queue.get()
        if frame is None or self.closed:
            raise StopAsyncIteration
        return AudioFrameEvent(frame)

    async def aclose(self) -> None:
        self.closed = True
        self.track.queue.put_nowait(None)


@dataclass
class Publication:
    """A track's publication: the learner's microphone (remote) or a tutor track (local)."""

    source: int
    sid: str
    track: Any = None
    subscribed: bool = False
    on_subscribe: Callable[[Publication], None] | None = None

    def set_subscribed(self, subscribed: bool) -> None:
        self.subscribed = subscribed
        if subscribed and self.on_subscribe is not None:
            self.on_subscribe(self)


@dataclass
class Permissions:
    can_publish: bool = True
    can_publish_sources: list[int] = field(default_factory=lambda: [MICROPHONE])
    can_publish_data: bool = True
    hidden: bool = False
    recorder: bool = False
    agent: bool = False
    can_update_metadata: bool = False
    can_subscribe_metrics: bool = False
    can_manage_agent_session: bool = False


class RemoteParticipant:
    def __init__(self, identity: str, permissions: Permissions, metadata: str) -> None:
        self.identity, self.permissions, self.metadata = identity, permissions, metadata
        self.track_publications: dict[str, Publication] = {}


class LocalParticipant:
    def __init__(self, server: FakeServer, identity: str) -> None:
        self._server, self.identity = server, identity
        self.published: dict[str, LocalAudioTrack] = {}
        self.permission_calls: list[dict[str, Any]] = []
        self.data_calls: list[dict[str, Any]] = []
        self._sids = itertools.count(1)

    async def publish_data(self, payload: bytes | str, *, reliable: bool = True, destination_identities: list[str] = [], topic: str = "") -> None:  # noqa: B006
        data = payload.encode("utf-8") if isinstance(payload, str) else payload
        self.data_calls.append({"data": data, "to": list(destination_identities), "topic": topic, "reliable": reliable})
        await self._server.deliver_data(data, list(destination_identities), topic)

    async def publish_track(self, track: LocalAudioTrack, options: TrackPublishOptions = TrackPublishOptions()) -> Publication:  # noqa: B008
        sid = f"TR_{next(self._sids)}"
        self.published[sid] = track
        track.source.sink = lambda source, frame, sid=sid: self._server.deliver_audio(sid, frame)
        return Publication(options.source, sid, track)

    async def unpublish_track(self, track_sid: str) -> None:
        track = self.published.pop(track_sid)
        track.source.sink = None

    async def set_track_subscription_permissions(self, *, allow_all_participants: bool, participant_permissions: list[ParticipantTrackPermission] | None = None) -> None:
        self.permission_calls.append({"all": allow_all_participants, "permissions": list(participant_permissions or [])})
        self._server.subscription = (allow_all_participants, list(participant_permissions or []))


class Room:
    """`livekit.rtc.Room`: events to registered callbacks, one connection to one room's server."""

    sdk: FakeSdk  # set by `FakeSdk` on the class it hands out

    def __init__(self, loop: Any = None) -> None:
        self._handlers: dict[str, list[Callable[..., None]]] = {}
        self.server: FakeServer | None = None
        self.local_participant: LocalParticipant = None  # type: ignore[assignment]
        self.disconnected = False
        self.connect_options: Any = None

    @property
    def name(self) -> str:
        return self.server.name if self.server else ""

    @property
    def remote_participants(self) -> dict[str, RemoteParticipant]:
        return {} if self.server is None else {i: p.remote for i, p in self.server.people.items()}

    def on(self, event: str, callback: Callable[..., None] | None = None) -> Callable[..., Any]:
        self._handlers.setdefault(event, []).append(callback)  # type: ignore[arg-type]
        return callback  # type: ignore[return-value]

    def emit(self, event: str, *args: Any) -> None:
        for handler in list(self._handlers.get(event, ())):
            handler(*args)

    async def connect(self, url: str, token: str, options: RoomOptions = RoomOptions()) -> None:  # noqa: B008
        claims = FakeServer.claims(token)
        server = self.sdk.server(claims["video"]["room"])
        if not claims["video"].get("roomJoin"):
            raise ConnectionError("the token does not let this participant join")
        server.gateway_room, self.server, self.connect_options = self, server, (url, options)
        self.local_participant = LocalParticipant(server, claims["sub"])
        server.gateway_identity = claims["sub"]
        server.gateway_claims = claims

    async def disconnect(self) -> None:
        self.disconnected = True


# --- the server and the learners -----------------------------------------------------------------------------------------------


@dataclass
class Person:
    """A participant of the room, as the server and the participant's own client know it."""

    remote: RemoteParticipant
    texts: list[dict[str, Any]] = field(default_factory=list)
    raw: list[tuple[bytes, str]] = field(default_factory=list)
    audio: list[bytes] = field(default_factory=list)
    arrivals: list[str] = field(default_factory=list)
    mic: Publication | None = None
    removed: bool = False
    broken: bool = False


class FakeServer:
    def __init__(self, name: str) -> None:
        self.name = name
        self.people: dict[str, Person] = {}
        self.gone: dict[str, Person] = {}  # who was removed or left: what such a participant sent before the room heard of it still arrives
        self.gateway_room: Room | None = None
        self.gateway_identity = ""
        self.gateway_claims: dict[str, Any] = {}
        self.subscription: tuple[bool, list[ParticipantTrackPermission]] = (True, [])  # the server's default before the gateway says otherwise
        self.created: Any = None
        self.deleted = False
        self.removals: list[str] = []
        self.reports_removals = True  # whether the server tells the room that a participant it removed has left

    @staticmethod
    def claims(token: str) -> dict[str, Any]:
        assert token.startswith("fake-jwt:"), "a token this fake did not issue"
        return json.loads(token.removeprefix("fake-jwt:"))  # type: ignore[no-any-return]

    # -- the participants' side

    def join(self, identity: str, *, permissions: Permissions | None = None, metadata: str | None = None, mic: bool = True) -> Person:
        """A participant joins with the claims of its token (a learner's, unless given others); the room reports it, then its microphone."""
        remote = RemoteParticipant(
            identity,
            permissions or Permissions(),
            metadata if metadata is not None else grant_metadata(role="learner", room=self.name, session_id=self.name.removeprefix("session-"), ttl_s=600.0),
        )
        person = Person(remote)
        self.people[identity] = person
        room = self._room()
        room.emit("participant_connected", remote)
        if mic:
            publication = Publication(MICROPHONE, f"MIC_{identity}", RemoteAudioTrack(), on_subscribe=lambda p: self._subscribed(person, p))
            person.mic = publication
            remote.track_publications[publication.sid] = publication
            room.emit("track_published", publication, remote)
        return person

    def _subscribed(self, person: Person, publication: Publication) -> None:
        self._room().emit("track_subscribed", publication.track, publication, person.remote)

    def send_data(self, identity: str, data: bytes, *, topic: str = DATA_TOPIC) -> None:
        person = self.people.get(identity) or self.gone[identity]
        self._room().emit("data_received", DataPacket(data, 1, person.remote, topic))

    def send_audio(self, identity: str, pcm: bytes, *, frame_ms: int = 20) -> None:
        person = self.people.get(identity) or self.gone[identity]
        assert person.mic is not None
        step = frame_ms * 32
        for at in range(0, len(pcm), step):
            part = pcm[at:at + step]
            person.mic.track.queue.put_nowait(AudioFrame(part, 16_000, 1, len(part) // 2))

    def leave(self, identity: str) -> None:
        person = self.people.pop(identity, None)
        if person is not None:
            self.gone[identity] = person
            self._room().emit("participant_disconnected", person.remote)

    def remove(self, identity: str) -> None:
        person = self.people.pop(identity, None)
        if person is None:
            raise LookupError("no such participant")
        person.removed = True
        self.gone[identity] = person
        self.removals.append(identity)
        if self.reports_removals:
            self._room().emit("participant_disconnected", person.remote)

    # -- the gateway's side

    async def deliver_data(self, data: bytes, destinations: list[str], topic: str) -> None:
        for identity in destinations:
            person = self.people.get(identity)
            if person is None or person.broken:
                raise OSError("the participant cannot be reached")
            person.raw.append((data, topic))
            person.texts.append(json.loads(data.decode("utf-8")))
            person.arrivals.append("text")

    def deliver_audio(self, sid: str, frame: AudioFrame) -> None:
        for identity, person in self.people.items():
            if self._may_subscribe(identity, sid):
                person.audio.append(frame.data)
                person.arrivals.append("audio")

    def _may_subscribe(self, identity: str, sid: str) -> bool:
        everyone, permissions = self.subscription
        if everyone:
            return True
        return any(p.participant_identity == identity and (p.allow_all or sid in p.allowed_track_sids) for p in permissions)

    def _room(self) -> Room:
        assert self.gateway_room is not None, "the gateway has not joined this room"
        return self.gateway_room


class _RoomService:
    def __init__(self, sdk: FakeSdk) -> None:
        self._sdk = sdk

    async def create_room(self, create: Any) -> Any:
        if self._sdk.fail_create:
            raise OSError("the server cannot be reached")
        self._sdk.server(create.name).created = create
        return create

    async def remove_participant(self, remove: Any) -> Any:
        server = self._sdk.server(remove.room)
        if self._sdk.fail_remove:
            raise OSError("the server cannot be reached")
        server.remove(remove.identity)

    async def delete_room(self, delete: Any) -> Any:
        self._sdk.server(delete.room).deleted = True


@dataclass
class RoomParticipantIdentity:
    room: str = ""
    identity: str = ""


@dataclass
class CreateRoomRequest:
    name: str = ""
    room_preset: str = ""
    empty_timeout: int = 0
    departure_timeout: int = 0
    max_participants: int = 0
    node_id: str = ""
    metadata: str = ""
    egress: Any = None
    agents: Any = None


@dataclass
class DeleteRoomRequest:
    room: str = ""


@dataclass
class VideoGrants:
    room_create: bool | None = None
    room_list: bool | None = None
    room_record: bool | None = None
    room_admin: bool | None = None
    room_join: bool | None = None
    room: str = ""
    destination_room: str | None = None
    can_publish: bool = True
    can_subscribe: bool = True
    can_publish_data: bool = True
    can_publish_sources: list[str] | None = None
    can_update_own_metadata: bool | None = None
    ingress_admin: bool | None = None
    hidden: bool | None = None
    recorder: bool | None = None
    agent: bool | None = None
    can_manage_agent_session: bool | None = None
    can_subscribe_metrics: bool | None = None


class AccessToken:
    def __init__(self, api_key: str | None = None, api_secret: str | None = None) -> None:
        self._claims: dict[str, Any] = {"iss": api_key, "video": {}}
        self.secret = api_secret

    def with_identity(self, identity: str) -> AccessToken:
        self._claims["sub"] = identity
        return self

    def with_ttl(self, ttl: timedelta) -> AccessToken:
        self._claims["ttl"] = ttl.total_seconds()
        return self

    def with_grants(self, grants: VideoGrants) -> AccessToken:
        self._claims["video"] = {_camel(k): v for k, v in dataclasses.asdict(grants).items() if v is not None}
        return self

    def with_metadata(self, metadata: str) -> AccessToken:
        self._claims["metadata"] = metadata
        return self

    def to_jwt(self) -> str:
        return "fake-jwt:" + json.dumps(self._claims, sort_keys=True)


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class LiveKitAPI:
    sdk: FakeSdk

    def __init__(self, url: str | None = None, api_key: str | None = None, api_secret: str | None = None, *, token: str | None = None,
                 token_provider: Any = None, timeout: Any = None, session: Any = None, failover: bool = True) -> None:
        self.url, self.closed = url, False
        self.room = _RoomService(self.sdk)

    async def aclose(self) -> None:
        self.closed = True


class FakeSdk:
    """The two modules, and the servers of the rooms that were made."""

    def __init__(self) -> None:
        self.servers: dict[str, FakeServer] = {}
        self.fail_create = False
        self.fail_remove = False
        sdk = self
        room_class = type("Room", (Room,), {"sdk": sdk})
        api_class = type("LiveKitAPI", (LiveKitAPI,), {"sdk": sdk})
        self.rtc = SimpleNamespace(
            Room=room_class,
            RoomOptions=RoomOptions,
            AudioSource=AudioSource,
            AudioFrame=AudioFrame,
            AudioStream=AudioStream,
            LocalAudioTrack=LocalAudioTrack,
            TrackPublishOptions=TrackPublishOptions,
            TrackSource=SimpleNamespace(SOURCE_UNKNOWN=0, SOURCE_CAMERA=CAMERA, SOURCE_MICROPHONE=MICROPHONE),
            TrackKind=SimpleNamespace(KIND_AUDIO=1),
            ParticipantTrackPermission=ParticipantTrackPermission,
        )
        self.api = SimpleNamespace(
            AccessToken=AccessToken,
            VideoGrants=VideoGrants,
            LiveKitAPI=api_class,
            CreateRoomRequest=CreateRoomRequest,
            DeleteRoomRequest=DeleteRoomRequest,
            RoomParticipantIdentity=RoomParticipantIdentity,
        )

    def server(self, room: str) -> FakeServer:
        return self.servers.setdefault(room, FakeServer(room))


# --- the contract test's adapter -----------------------------------------------------------------------------------------------


@dataclass
class LiveKitLearner:
    """One learner's window: a participant of the fake server, speaking through the room's data channel and its microphone."""

    room: LiveKitRoom
    server: FakeServer
    person: Person
    identity: str

    @property
    def texts(self) -> list[dict[str, Any]]:
        return self.person.texts

    @property
    def audio(self) -> list[bytes]:
        return self.person.audio

    @property
    def arrivals(self) -> list[str]:
        return self.person.arrivals

    @property
    def closed(self) -> bool:
        return self.person.removed

    async def send_text(self, text: str) -> None:
        self.server.send_data(self.identity, text.encode("utf-8"))
        await asyncio.sleep(0)

    async def send_data(self, data: bytes) -> None:
        self.server.send_data(self.identity, data)
        await asyncio.sleep(0)

    async def send_audio(self, data: bytes) -> None:
        self.server.send_audio(self.identity, data)
        await asyncio.sleep(0)

    async def leave(self) -> None:
        self.server.leave(self.identity)
        await self.room.drain()

    def break_link(self) -> None:
        self.person.broken = True


@dataclass
class LiveKitAdapter:
    """The LiveKit transport under test (the contract test's `Adapter`), with a gateway hub of fakes behind it."""

    rig: Rig
    sdk: FakeSdk = field(default_factory=FakeSdk)
    name: str = "livekit"
    has_strangers: bool = True
    rechunks_audio: bool = True  # the wrapper makes whole 10 ms frames of whatever the SDK delivers
    rooms: dict[str, LiveKitRoom] = field(default_factory=dict)
    options: LiveKitRoomOptions = field(default_factory=lambda: LiveKitRoomOptions(remove_grace_s=0.0, tail_flush_s=0.01))
    _numbers: Any = field(default_factory=lambda: itertools.count(1))
    _pending: dict[str, asyncio.Future[LiveKitRoom]] = field(default_factory=dict)

    @property
    def errors(self) -> list[BaseException]:
        return [error for room in self.rooms.values() for error in room.errors]

    async def room_of(self, session_id: str) -> LiveKitRoom:
        if session_id not in self.rooms:
            self.rooms[session_id] = await LiveKitRoom.open(
                session_id=session_id,
                hub=self.rig.hub,
                config=CONFIG,
                permits=permit_source(),
                guard=guard_for(LIVEKIT_ENTRY, endpoints=LIVEKIT_ENTRY.endpoints, region=LIVEKIT_ENTRY.region),
                rtc=self.sdk.rtc,
                api=self.sdk.api,
                options=self.options,
            )
        return self.rooms[session_id]

    async def join(self, token: str) -> LiveKitLearner:
        room = await self.room_of(TOKENS[token])
        server = self.sdk.server(room.name)
        identity = f"learner-{next(self._numbers)}"
        person = server.join(identity)
        await room.drain()
        return LiveKitLearner(room, server, person, identity)

    async def stranger_sends(self, learner: LiveKitLearner, text: str) -> None:
        """A participant whose token is not a learner's (it may publish the camera too) joins the learner's room and sends a message; its removal
        has not taken effect yet when the message arrives."""
        stranger = f"stranger-{next(self._numbers)}"
        server = learner.server
        server.join(stranger, permissions=Permissions(can_publish_sources=[MICROPHONE, CAMERA]))
        server.send_data(stranger, text.encode("utf-8"))
        await asyncio.sleep(0)
        await learner.room.drain()


def livekit_adapter(*, options: LiveKitRoomOptions | None = None, **rig_options: Any) -> LiveKitAdapter:
    """The LiveKit wrapper over a rig of fakes; `rig_options` are `make_rig`'s (tutoring, config, synthesizer, words, clock)."""
    adapter = LiveKitAdapter(make_rig(**rig_options))
    if options is not None:
        adapter.options = options
    return adapter
