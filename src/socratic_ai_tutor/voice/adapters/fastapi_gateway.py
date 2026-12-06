"""The gateway's WebSocket endpoint (006-voice VOX-D8, VOX-D15): FastAPI in front of the `GatewayHub`.

One learner is one WebSocket on `/voice`: text frames are the learner's control messages, binary frames its audio
(contracts/voice-protocol.md). Everything the gateway decides is in the hub; this adapter only moves frames. Run it
behind TLS with a bounded frame size (`uvicorn --ws-max-size 65536`), because the hub bounds what a frame may mean but
the server decides what it reads.

The composition of a real hub (the speech vendors, the session verifier, the internal channel's links) is the platform's
(`009`); this module takes a hub.

The gateway also serves the built talk screen (`web/`, `006-voice` T035, VOX-D18) when it is given the build's directory.
The page keeps its promises through the headers it is served with: it may run only its own files and talk only to the
origin that served it (the one WebSocket to `/voice`), it may use the microphone and never the camera (the vision gate is
closed), and its index is never cached.
"""

from __future__ import annotations

import os
from pathlib import Path

import anyio
from fastapi import FastAPI, WebSocket
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocketClose, WebSocketDisconnect

from ..application.gateway import GatewayHub, Phase

CLEANUP_TIMEOUT_S = 5.0  # how long a connection's cleanup may take once its handler is cancelled or its learner is gone

# What the talk screen's document may do (VOX-D18). No inline script or style, no eval, no origin but its own: the
# worklet and the images are its own files, and `connect-src 'self'` is the WebSocket to this gateway.
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",
        "worker-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
        "object-src 'none'",
    )
)
PERMISSIONS_POLICY = "microphone=(self), camera=()"  # the camera is the owner's gate to open (specs/010-vision)
INDEX_CACHE_CONTROL = "no-store"
ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"  # the build names its assets by their content
OTHER_CACHE_CONTROL = "no-cache"


class _WebSocketTransport:
    """A learner's WebSocket as the hub's `ClientTransport` (the baseline transport, VOX-D22)."""

    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def send_text(self, text: str) -> None:
        await self._websocket.send_text(text)

    async def send_bytes(self, data: bytes) -> None:
        await self._websocket.send_bytes(data)

    async def close(self) -> None:
        await self._websocket.close()


class _ClientFiles(StaticFiles):
    """The built talk screen: files only, no listing, no link followed out of the directory, each with the headers of its kind."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # the page has one socket and `/voice` serves it: a mounted site must not turn others into errors
            await WebSocketClose()(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        headers = response.headers
        headers["X-Content-Type-Options"] = "nosniff"
        headers["Referrer-Policy"] = "no-referrer"
        if path in (".", "", "index.html"):  # the document: the policy, and never from a cache
            headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            headers["Permissions-Policy"] = PERMISSIONS_POLICY
            headers["Cache-Control"] = INDEX_CACHE_CONTROL
        elif path.startswith("assets/"):
            headers["Cache-Control"] = ASSET_CACHE_CONTROL
        else:
            headers["Cache-Control"] = OTHER_CACHE_CONTROL
        return response


def create_app(
    hub: GatewayHub,
    static_dir: str | os.PathLike[str] | None = None,
    *,
    cleanup_timeout_s: float = CLEANUP_TIMEOUT_S,
) -> FastAPI:
    app = FastAPI(title="Socratic AI Tutor voice gateway", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.websocket("/voice")
    async def voice(websocket: WebSocket) -> None:
        await websocket.accept()
        connection = hub.connect(_WebSocketTransport(websocket))
        try:
            while connection.phase is not Phase.CLOSED:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text") is not None:
                    await connection.on_text(message["text"])
                elif message.get("bytes") is not None:
                    await connection.on_binary(message["bytes"])
        except (WebSocketDisconnect, RuntimeError):  # the socket went away under us
            pass
        finally:
            # A handler can be cancelled right as the learner goes (a server shutting down; Starlette's test client). The
            # cleanup is what tells the tutoring service that the connection ended, so it is shielded from that
            # cancellation and bounded in time instead.
            with anyio.CancelScope(shield=True), anyio.move_on_after(cleanup_timeout_s):
                await connection.on_close()

    if static_dir is not None:  # mounted last: `/healthz` and `/voice` come first
        directory = Path(static_dir)
        if not directory.is_dir():
            raise ValueError("static_dir is not a directory")
        app.mount("/", _ClientFiles(directory=directory, html=True), name="client")

    return app
