"""The learner's side of a transport, for the contract test that every `ClientTransport` adapter passes (006-voice T106, VOX-D22).

An adapter carries one learner's control messages and audio to the gateway's `TabletConnection` and the gateway's messages and audio
back. What the contract test needs of an adapter is therefore the learner's end of it: join, say things, hear things, go away, and, where
the transport has other participants, speak as one of them. `Adapter` is that, and `Learner` is one learner's connection through it.

`WebSocketAdapter` drives the real FastAPI endpoint (`adapters/fastapi_gateway.py`) at the ASGI level, in the test's own event loop with no thread and no network: the
application's routing, accept, receive loop and cleanup are the production code, and the harness plays the server that calls them
(the part uvicorn plays). The platform adapter's harness is `tests/fakes_platform.py`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from socratic_ai_tutor.voice.adapters.fastapi_gateway import create_app
from tests.fakes_livekit import livekit_adapter
from tests.fakes_platform import platform_adapter
from tests.integration.voice.gateway_rig import Rig, eventually, make_rig


class Learner(Protocol):
    """One learner's connection, as the learner's client sees it: what it was told, and what it can say."""

    texts: list[dict[str, Any]]  # the control messages the gateway sent, decoded, in order
    audio: list[bytes]  # the audio frames the gateway sent, in order
    arrivals: list[str]  # "text" or "audio" for each of them, in the order the gateway sent them: the two lists in one
    closed: bool  # the gateway has closed this connection

    async def send_text(self, text: str) -> None: ...

    async def send_audio(self, data: bytes) -> None: ...

    async def leave(self) -> None:
        """The learner goes away: the socket closes, the participant leaves the room."""

    def break_link(self) -> None:
        """From now on whatever the gateway sends to this learner fails, and the learner has not (yet) been told."""


class Adapter(Protocol):
    """A transport under test, with a gateway hub of fakes behind it."""

    name: str
    rig: Rig
    has_strangers: bool  # whether the transport has participants other than the learner (a room does, a socket does not)
    # (optional) rechunks_audio: True when the transport itself makes whole 10 ms frames of what its platform delivers, so that the client cannot send
    # audio that is not whole frames
    errors: list[BaseException]  # what was raised into the transport's callers: the gateway never raises into a transport

    async def join(self, token: str) -> Learner:
        """A learner's client connects. No message has been sent yet: `hello` is the learner's to say."""

    async def stranger_sends(self, learner: Learner, text: str) -> None:
        """A participant who is not the learner sends a control message into the learner's connection (only if `has_strangers`)."""


AdapterFactory = Callable[..., Adapter]


STOP = json.dumps({"type": "stop"})
ERROR = {"type": "closed", "reason": "error"}


def typed(text: str, *, pasted: bool = False) -> str:
    return json.dumps({"type": "text", "text": text, "pasted": pasted})


def finals(adapter: Adapter) -> list[dict[str, Any]]:
    return adapter.rig.tutoring.of_type("transcript_final")


async def settle() -> None:
    """Time in which something that should not happen would have happened."""
    await asyncio.sleep(0.06)


async def open_learner(adapter: Adapter, token: str = "tok-1", connection_id: str = "conn-1") -> Learner:
    """A learner joins and says hello; the first state the gateway sends is what opens the connection (voice-protocol.md)."""
    learner = await adapter.join(token)
    await hello(learner, token, connection_id)
    await eventually(lambda: states(learner) == ["listening"])
    return learner


def states(learner: Learner) -> list[str]:
    return [m["state"] for m in learner.texts if m["type"] == "state"]


def captions(learner: Learner) -> list[tuple[str, str, str, str | None]]:
    return [(m["speaker"], m["id"], m["text"], m.get("modality")) for m in learner.texts if m["type"] == "caption"]


async def hello(learner: Learner, token: str, connection_id: str) -> None:
    await learner.send_text(json.dumps({"type": "hello", "session_token": token, "connection_id": connection_id}))


# --- the WebSocket adapter, at the ASGI level ----------------------------------------------------------------------------------


@dataclass
class AsgiLearner:
    """A client of the endpoint that speaks ASGI: what uvicorn does for a socket, done here."""

    app: Callable[[MutableMapping[str, Any], Callable[[], Awaitable[dict[str, Any]]], Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[None]]
    texts: list[dict[str, Any]] = field(default_factory=list)
    audio: list[bytes] = field(default_factory=list)
    arrivals: list[str] = field(default_factory=list)
    closed: bool = False
    accepted: bool = False
    errors: list[BaseException] = field(default_factory=list)
    _inbox: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    _broken: bool = False
    _task: asyncio.Task[None] | None = None

    async def open(self) -> AsgiLearner:
        scope: MutableMapping[str, Any] = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "path": "/voice",
            "raw_path": b"/voice",
            "root_path": "",
            "scheme": "ws",
            "query_string": b"",
            "headers": [(b"host", b"gateway.test")],
            "client": ("203.0.113.7", 50000),
            "server": ("gateway.test", 80),
            "subprotocols": [],
            "state": {},
            "extensions": {"websocket.http.response": {}},
        }
        self._task = asyncio.get_running_loop().create_task(self._run(scope))
        await self._inbox.put({"type": "websocket.connect"})
        for _ in range(500):
            if self.accepted:
                return self
            await asyncio.sleep(0.002)
        raise AssertionError("the endpoint did not accept the socket")

    async def _run(self, scope: MutableMapping[str, Any]) -> None:
        try:
            await self.app(scope, self._receive, self._send)
        except Exception as error:  # noqa: BLE001 - what a server would log: the application raised
            self.errors.append(error)
        finally:
            self.closed = True

    async def _receive(self) -> dict[str, Any]:
        return await self._inbox.get()

    async def _send(self, message: dict[str, Any]) -> None:
        kind = message["type"]
        if kind == "websocket.accept":
            self.accepted = True
        elif kind == "websocket.send":
            if self._broken:
                raise OSError("the link is down")
            if message.get("text") is not None:
                self.texts.append(json.loads(message["text"]))
                self.arrivals.append("text")
            elif message.get("bytes") is not None:
                self.audio.append(message["bytes"])
                self.arrivals.append("audio")
        elif kind == "websocket.close":
            self.closed = True
            await self._inbox.put({"type": "websocket.disconnect", "code": message.get("code", 1000)})  # a server tells the application that the socket is gone

    async def send_text(self, text: str) -> None:
        await self._inbox.put({"type": "websocket.receive", "text": text})
        await asyncio.sleep(0)

    async def send_audio(self, data: bytes) -> None:
        await self._inbox.put({"type": "websocket.receive", "bytes": data})
        await asyncio.sleep(0)

    async def leave(self) -> None:
        await self._inbox.put({"type": "websocket.disconnect", "code": 1001})
        if self._task is not None:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(self._task), timeout=2.0)  # the application's cleanup runs to its end
        self.closed = True

    def break_link(self) -> None:
        self._broken = True


@dataclass
class WebSocketAdapter:
    name: str
    rig: Rig
    app: Any
    has_strangers: bool = False
    errors: list[BaseException] = field(default_factory=list)

    async def join(self, token: str) -> Learner:
        return await AsgiLearner(self.app, errors=self.errors).open()

    async def stranger_sends(self, learner: Learner, text: str) -> None:
        raise NotImplementedError("a WebSocket has one participant: the socket is the learner's alone")


def websocket_adapter(**rig_options: Any) -> Adapter:
    """The WebSocket endpoint over a rig of fakes; `rig_options` are `make_rig`'s (tutoring, config, synthesizer, words, clock)."""
    rig = make_rig(**rig_options)
    return WebSocketAdapter("websocket", rig, create_app(rig.hub))


ADAPTERS: dict[str, AdapterFactory] = {
    "websocket": websocket_adapter,
    "platform": platform_adapter,
    "livekit": livekit_adapter,  # the real room wrapper over a fake of the SDK (T107b)
}  # every transport behind the port
