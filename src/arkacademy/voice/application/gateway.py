"""The voice gateway's core: the hub of tablet connections and what each one does (006-voice VOX-D15, T039).

`GatewayHub` owns the connections of one gateway process and routes the tutoring service's messages to them. The internal channel is one authenticated WebSocket per session (VOX-D8), so
the hub asks `tutoring_for(session_id)` for the link to use; the messages carry their session, so routing needs no more.
`TabletConnection` is one tablet: it authenticates the `hello`, waits for the epoch `001` assigns, cuts the child's audio
into utterances with the voice activity detector and the `Endpointer` (keeping a short pre-roll so that the first
syllable is not lost), drives a `ConnectionRunner`, and answers retries until `001` acknowledges. Nothing here knows
a web framework, a speech vendor or a socket: they arrive through ports (Pipecat, FastAPI and Silero are adapters).
Counters hold counts only, never a token, a transcript or audio (constitution VIII). The composition root gives the hub, for each
session, the `PermitSource` of the child's gate (`permit_for(session_id)`, VOX-D20) and the audio sink of its connection.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from ..domain.audio import SAMPLE_RATE
from ..domain.connection import VoiceConnection
from ..domain.endpointer import Endpointer, EndpointerConfig, SpeechEnded, SpeechStarted
from ..domain.speech import ENGLISH
from .ports import (
    AudioSink,
    AuthFailed,
    PermitSource,
    Recognizer,
    SessionVerifier,
    Synthesizer,
    TabletTransport,
    TutoringLink,
    Vad,
)
from .protocol import (
    Ack,
    ClosedMessage,
    ConnectionClosed,
    ConnectionOpened,
    DisplayCommand,
    DisplayMessage,
    Fence,
    Hello,
    Keyterms,
    Opened,
    ProtocolError,
    Speak,
    StateMessage,
    TalkButton,
    TranscriptFinal,
    decode_tablet,
    decode_tutoring,
    encode_tablet,
    encode_tutoring,
)
from .runner import ConnectionRunner

BYTES_PER_MS = SAMPLE_RATE * 2 // 1000  # 32
FRAME_BYTES = 10 * BYTES_PER_MS  # the unit of the tablet's audio frames: 10 ms
MAX_AUDIO_FRAME_BYTES = 100 * FRAME_BYTES  # one second


@dataclass(frozen=True)
class GatewayConfig:
    endpointer: EndpointerConfig = EndpointerConfig()
    preroll_ms: int = 300  # audio kept from before the detector fired, so that the first syllable is not lost
    open_timeout_s: float = 5.0  # how long to wait for `001` to answer `connection_opened`
    retry_interval_s: float = 1.0  # between deliveries of an unacknowledged transcript
    language: str = ENGLISH

    def __post_init__(self) -> None:
        if isinstance(self.preroll_ms, bool) or not isinstance(self.preroll_ms, int) or self.preroll_ms < 0:
            raise ValueError("preroll_ms is a non-negative whole number of milliseconds")
        if not (self.open_timeout_s > 0 and self.retry_interval_s > 0):
            raise ValueError("timeouts are positive")


class Phase(Enum):
    AWAITING_HELLO = "awaiting_hello"
    OPENING = "opening"
    OPEN = "open"
    CLOSED = "closed"


class _HubChannel:
    """The `TutoringChannel` of every runner: encodes a delivery and remembers which connection made it."""

    def __init__(self, hub: GatewayHub) -> None:
        self._hub = hub

    async def send_transcript(self, *, session_id, connection_id, epoch, utterance_id, transcript) -> None:
        self._hub._owners[utterance_id] = connection_id
        message = TranscriptFinal(session_id, connection_id, epoch, utterance_id, transcript)
        await self._hub._tutoring_for(session_id).send(encode_tutoring(message))


class GatewayHub:
    def __init__(
        self,
        *,
        verifier: SessionVerifier,
        tutoring_for: Callable[[str], TutoringLink],
        recognizer: Recognizer,
        synthesizer: Synthesizer,
        permit_for: Callable[[str], PermitSource],
        audio_for: Callable[[str, str], AudioSink],
        new_utterance_id: Callable[[], str],
        redact: Callable[[str], str],
        clock: Callable[[], float],
        new_vad: Callable[[], Vad],
        config: GatewayConfig = GatewayConfig(),
    ) -> None:
        self._verifier, self._tutoring_for = verifier, tutoring_for
        self._recognizer, self._synthesizer = recognizer, synthesizer
        self._permit_for, self._audio_for = permit_for, audio_for
        self._new_utterance_id, self._redact, self._clock, self._new_vad = new_utterance_id, redact, clock, new_vad
        self.config = config
        self._connections: dict[str, TabletConnection] = {}
        self._owners: dict[str, str] = {}  # utterance id -> the connection that delivered it, until acknowledged
        self.channel = _HubChannel(self)
        # counts only
        self.protocol_errors = 0
        self.auth_failures = 0
        self.open_timeouts = 0
        self.unroutable = 0

    def connect(self, transport: TabletTransport) -> TabletConnection:
        """A tablet's WebSocket opened; its first frame must be `hello`."""
        return TabletConnection(self, transport)

    # --- registry ----------------------------------------------------------------------------------------------

    def _register(self, connection: TabletConnection) -> bool:
        if connection.connection_id in self._connections:
            return False
        self._connections[connection.connection_id] = connection
        return True

    def _unregister(self, connection: TabletConnection) -> None:
        if self._connections.get(connection.connection_id) is connection:
            del self._connections[connection.connection_id]
        for utterance_id in [u for u, c in self._owners.items() if c == connection.connection_id]:
            del self._owners[utterance_id]

    def _current(self, session_id: str) -> TabletConnection | None:
        """The session's open connection with the highest epoch: the one the child is using now."""
        best: TabletConnection | None = None
        for connection in self._connections.values():
            if connection.session_id == session_id and connection.phase is Phase.OPEN:
                if best is None or connection.epoch > best.epoch:
                    best = connection
        return best

    # --- the tutoring service ------------------------------------------------------------------------------------

    async def on_tutoring_text(self, raw: str) -> None:
        """One text frame from the internal channel. A frame that is not a message of the contract is counted, not echoed."""
        try:
            message = decode_tutoring(raw)
        except ProtocolError:
            self.protocol_errors += 1
            return
        if isinstance(message, Opened):
            connection = self._connections.get(message.connection_id)
            if connection is None or not connection._resolve_opened(message.epoch):
                self.unroutable += 1
        elif isinstance(message, Ack):
            owner = self._connections.get(self._owners.pop(message.utterance_id, ""))
            if owner is None or owner.runner is None:
                self.unroutable += 1
            else:
                await owner.runner.on_ack(message.utterance_id)
        elif isinstance(message, Fence):
            for connection in [c for c in self._connections.values() if c.session_id == message.session_id]:
                await connection._fence(message.epoch)
        elif isinstance(message, (Speak, Keyterms, DisplayCommand)):
            await self._to_current(message)

    async def _to_current(self, message: Speak | Keyterms | DisplayCommand) -> None:
        session_id = message.message.session_id if isinstance(message, Speak) else message.session_id
        connection = self._current(session_id)
        if connection is None:
            self.unroutable += 1
        elif isinstance(message, Speak):
            await connection.runner.on_speak(message.message)
        elif isinstance(message, Keyterms):
            await connection.runner.on_keyterms(message.terms)
        else:
            await connection._send_text(encode_tablet(DisplayMessage(message.picture_asset_id)))


class TabletConnection:
    """One tablet's WebSocket. Also the runner's `TabletPort`: it speaks the tablet's protocol."""

    def __init__(self, hub: GatewayHub, transport: TabletTransport) -> None:
        self._hub, self._transport = hub, transport
        self.phase = Phase.AWAITING_HELLO
        self.connection_id = ""
        self.session_id = ""
        self.runner: ConnectionRunner | None = None
        self._opened: asyncio.Future[int] | None = None
        self._pending_fence: int | None = None
        self._endpointer = Endpointer(hub.config.endpointer)
        self._vad: Vad | None = None
        self._preroll: deque[tuple[int, bytes]] = deque()
        self._preroll_ms = 0
        self._capturing = False
        self._retry: asyncio.Task[None] | None = None

    @property
    def epoch(self) -> int:
        return self.runner.connection.epoch if self.runner and self.runner.connection.epoch is not None else -1

    # --- from the tablet -----------------------------------------------------------------------------------------

    async def on_text(self, raw: str) -> None:
        if self.phase is Phase.CLOSED:
            return
        try:
            message = decode_tablet(raw)
        except ProtocolError:
            self._hub.protocol_errors += 1
            await self._abort()
            return
        if isinstance(message, Hello):
            await self._hello(message)
        elif self.phase is Phase.OPEN:
            await self._button(message)

    async def on_binary(self, data: bytes) -> None:
        """A frame of the child's audio. Before the connection is open it is dropped."""
        if self.phase is not Phase.OPEN:
            return
        if not data or len(data) % FRAME_BYTES or len(data) > MAX_AUDIO_FRAME_BYTES:
            self._hub.protocol_errors += 1
            await self._abort()
            return
        ms = len(data) // BYTES_PER_MS
        speech = self._vad.is_speech(data)
        tutor_speaking = self.runner.connection.tts is not None
        self._endpointer, events = self._endpointer.feed(ms, speech, tutor_speaking=tutor_speaking)
        await self._utterance_events(events, data, ms)

    async def on_close(self) -> None:
        """The tablet's socket closed."""
        if self.phase is Phase.CLOSED:
            return
        if self.runner is not None:
            await self.runner.on_disconnect("ended")
        if self.phase is not Phase.CLOSED:
            await self._finish("ended")

    # --- opening ---------------------------------------------------------------------------------------------------

    async def _hello(self, hello: Hello) -> None:
        hub = self._hub
        if self.phase is not Phase.AWAITING_HELLO:
            hub.protocol_errors += 1
            await self._abort()
            return
        try:
            session_id = hub._verifier.verify(hello.session_token)
        except AuthFailed:
            hub.auth_failures += 1
            await self._abort()
            return
        self.connection_id, self.session_id = hello.connection_id, session_id
        if not hub._register(self):
            hub.protocol_errors += 1
            self.connection_id = ""
            await self._abort()
            return
        self.phase = Phase.OPENING
        self._vad = hub._new_vad()
        self.runner = ConnectionRunner(
            VoiceConnection(self.connection_id, session_id),
            tablet=self,
            channel=hub.channel,
            recognizer=hub._recognizer,
            synthesizer=hub._synthesizer,
            permits=hub._permit_for(session_id),
            audio=hub._audio_for(session_id, self.connection_id),
            new_utterance_id=hub._new_utterance_id,
            redact=hub._redact,
            clock=hub._clock,
            language=hub.config.language,
        )
        self._opened = asyncio.get_running_loop().create_future()
        try:
            await hub._tutoring_for(session_id).send(encode_tutoring(ConnectionOpened(session_id, self.connection_id)))
            epoch = await asyncio.wait_for(self._opened, hub.config.open_timeout_s)
        except asyncio.TimeoutError:
            hub.open_timeouts += 1
            await self._abort()
            return
        except Exception:  # the internal channel is down
            await self._abort()
            return
        if self.phase is not Phase.OPENING:
            return  # closed while waiting
        await self.runner.on_opened(epoch)
        self.phase = Phase.OPEN
        self._retry = asyncio.create_task(self._retry_loop())
        if self._pending_fence is not None:  # a fence that arrived before the epoch is judged by it now
            await self.runner.on_fence(self._pending_fence)

    def _resolve_opened(self, epoch: int) -> bool:
        if self._opened is None or self._opened.done():
            return False
        self._opened.set_result(epoch)
        return True

    async def _fence(self, epoch: int) -> None:
        if self.phase is Phase.OPENING:
            self._pending_fence = max(epoch, self._pending_fence or 0)
        elif self.phase is Phase.OPEN:
            await self.runner.on_fence(epoch)

    # --- the child's audio -----------------------------------------------------------------------------------------

    async def _button(self, message: TalkButton) -> None:
        if message.down:
            self._endpointer, events = self._endpointer.button_down()
        else:
            self._endpointer, events = self._endpointer.button_up()
        await self._utterance_events(events, b"", 0)

    async def _utterance_events(self, events: tuple, chunk: bytes, ms: int) -> None:
        if any(isinstance(event, SpeechStarted) for event in events):
            await self.runner.on_vad_start()  # a barge-in when the tutor is speaking
            for _, earlier in self._preroll:
                await self.runner.on_audio_frame(earlier)
            self._preroll.clear()
            self._preroll_ms = 0
            self._capturing = True
        if chunk:
            if self._capturing:
                await self.runner.on_audio_frame(chunk)
            else:
                self._remember(ms, chunk)
        if any(isinstance(event, SpeechEnded) for event in events):
            self._capturing = False
            await self.runner.on_end_of_speech()

    def _remember(self, ms: int, chunk: bytes) -> None:
        self._preroll.append((ms, chunk))
        self._preroll_ms += ms
        while self._preroll and self._preroll_ms > self._hub.config.preroll_ms:
            dropped_ms, _ = self._preroll.popleft()
            self._preroll_ms -= dropped_ms

    async def _retry_loop(self) -> None:
        while self.phase is Phase.OPEN:
            await asyncio.sleep(self._hub.config.retry_interval_s)
            if self.phase is Phase.OPEN:
                await self.runner.retry_deliveries()

    # --- the runner's `TabletPort` -----------------------------------------------------------------------------------

    async def send_state(self, state: str) -> None:
        await self._send_text(encode_tablet(StateMessage(state)))

    async def send_audio(self, chunk: bytes) -> None:
        with contextlib.suppress(Exception):  # a socket that has gone is the tablet's disconnect, not a fault here
            await self._transport.send_bytes(chunk)

    async def close(self, reason: str) -> None:
        await self._finish(reason)

    async def _send_text(self, text: str) -> None:
        with contextlib.suppress(Exception):
            await self._transport.send_text(text)

    # --- closing ---------------------------------------------------------------------------------------------------

    async def _abort(self) -> None:
        """A protocol or authentication failure: end the connection with reason `error`."""
        if self.runner is not None and self.phase is not Phase.CLOSED:
            await self.runner.on_disconnect("error")
        if self.phase is not Phase.CLOSED:
            await self._finish("error")

    async def _finish(self, reason: str) -> None:
        if self.phase is Phase.CLOSED:
            return
        announced = self.phase in (Phase.OPENING, Phase.OPEN)
        self.phase = Phase.CLOSED
        if self._retry is not None:
            self._retry.cancel()  # not awaited: it may be waiting for the lock this call runs under
        try:
            await self._send_text(encode_tablet(ClosedMessage(reason)))
            with contextlib.suppress(Exception):
                await self._transport.close()
        finally:
            self._hub._unregister(self)  # even if this close is cancelled: a closed connection must not stay registered
        if announced and reason != "fenced":  # the newer connection owns the session
            with contextlib.suppress(Exception):
                await self._hub._tutoring_for(self.session_id).send(
                    encode_tutoring(ConnectionClosed(self.session_id, self.connection_id, reason))
                )
