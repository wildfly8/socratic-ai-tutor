"""The gateway's WebSocket endpoint (006-voice VOX-D8, VOX-D15): FastAPI in front of the `GatewayHub`.

One tablet is one WebSocket on `/voice`: text frames are the tablet's control messages, binary frames its audio
(contracts/voice-protocol.md). Everything the gateway decides is in the hub; this adapter only moves frames. Run it
behind TLS with a bounded frame size (`uvicorn --ws-max-size 65536`), because the hub bounds what a frame may mean but
the server decides what it reads.

The composition of a real hub (the speech vendors, the session verifier, the internal channel's links) is the platform's
(`009`); this module takes a hub.
"""

from __future__ import annotations

from fastapi import FastAPI, WebSocket
from starlette.websockets import WebSocketDisconnect

from ..application.gateway import GatewayHub, Phase


class _WebSocketTransport:
    """A tablet's WebSocket as the hub's `TabletTransport`."""

    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def send_text(self, text: str) -> None:
        await self._websocket.send_text(text)

    async def send_bytes(self, data: bytes) -> None:
        await self._websocket.send_bytes(data)

    async def close(self) -> None:
        await self._websocket.close()


def create_app(hub: GatewayHub) -> FastAPI:
    app = FastAPI(title="ArkAcademy voice gateway", docs_url=None, redoc_url=None, openapi_url=None)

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
            await connection.on_close()

    return app
