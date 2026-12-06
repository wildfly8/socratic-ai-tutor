"""The server of the end-to-end test of the talk screen: the real gateway (the hub, the endpoint, the static site with its
headers) with fake vendors and a scripted tutoring service, on a free port.

Run by `test_talk_screen.py` in a thread of the test process (so the test can read what the gateway saw); run by hand it
serves the built client for a browser on the same network, with synthetic speech only:

    python -m tests.e2e.server --static web/dist --port 8099      # then open http://127.0.0.1:8099/#token=tok-1

Test-only routes live under `/_e2e/`, outside the gateway app, which stays exactly what production serves.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route

from socratic_ai_tutor.family.contracts import ProcessorPermit
from socratic_ai_tutor.voice.adapters.fastapi_gateway import create_app
from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from socratic_ai_tutor.voice.contracts import MIN_END_SILENCE_MS
from socratic_ai_tutor.voice.domain.endpointer import EndpointerConfig
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.e2e.synthetic_audio import irregular_chunks, tone_pcm
from tests.integration.voice.gateway_rig import LoopbackTutoring, Rig, make_rig

SESSION = "session-1"  # the token "tok-1" and "tok-2" both belong to it: two windows of one lesson ("tok-3" is another learner's)
MS_PER_CHARACTER = 60  # how long the synthetic tutor "speaks" a text: 60 ms a character


class PacedSynthesizer:
    """Streams a soft tone for a text, in irregular chunks. An event id that starts with `fast` is sent as fast as the socket
    takes it (a vendor that streams faster than real time); any other is paced at real time (a vendor that streams as it speaks)."""

    def __init__(self) -> None:
        self.stats: dict[str, dict[str, object]] = {}

    async def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]:
        if not isinstance(speech, VerifiedSpeech):
            raise TypeError("the synthesizer accepts only VerifiedSpeech")
        pcm = tone_pcm(max(300, MS_PER_CHARACTER * len(speech.text)))
        chunks = irregular_chunks(pcm)
        entry: dict[str, object] = {"total_bytes": len(pcm), "sent_bytes": 0, "finished": False, "cancelled": False, "paced": not speech.event_id.startswith("fast")}
        self.stats[speech.event_id] = entry
        try:
            for chunk in chunks:
                if entry["paced"]:
                    await asyncio.sleep(len(chunk) / 32 / 1000)  # real time: 32 bytes a millisecond
                else:
                    await asyncio.sleep(0)
                entry["sent_bytes"] = int(entry["sent_bytes"]) + len(chunk)  # type: ignore[call-overload]
                yield chunk
            entry["finished"] = True
        except asyncio.CancelledError:
            entry["cancelled"] = True
            raise

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes:
        return b"".join([chunk async for chunk in self.stream(speech, permit=permit)])


@dataclass
class ScriptedTutor(LoopbackTutoring):
    """`001` as far as the talk screen can tell: it answers `connection_opened` with an epoch and fences older connections of
    the session, acknowledges every contribution, and, when told to, answers it. Whatever the learner's Stop, it answers that
    with a closing line (TUT-I9: stopping is always honoured). It remembers the shape of each contribution, never its content."""

    auto_reply: bool = False
    reply_text: str = "Great job. Say it again?"
    stop_reply_text: str = "Okay, we will stop here."
    replies: int = 0
    transcripts: list[int] = field(default_factory=list)  # counts only: the length of each contribution's text, once per utterance
    contributions: list[dict] = field(default_factory=list)  # the same, with how it was given: modality, pasted, control
    deliveries: int = 0  # every delivery, retries included
    _seen: set[str] = field(default_factory=set)

    async def send(self, text: str) -> None:
        message = json.loads(text)
        self.sent.append(message)
        if message["type"] == "connection_opened":
            epoch = self.epochs.get(message["session_id"], 0) + 1
            self.epochs[message["session_id"]] = epoch
            await self.say(type="opened", connection_id=message["connection_id"], epoch=epoch)
            await self.say(type="fence", session_id=message["session_id"], epoch=epoch)  # a newer epoch closes the older connections
        elif message["type"] == "transcript_final":
            self.deliveries += 1
            first = message["utterance_id"] not in self._seen  # `001` applies an utterance once, whatever the number of deliveries (TUT-D3)
            self._seen.add(message["utterance_id"])
            if first:
                self.transcripts.append(len(message["text"]))
                self.contributions.append(
                    {
                        "modality": message["modality"],
                        "pasted": message.get("pasted"),
                        "control": message.get("control"),
                        "length": len(message["text"]),
                        "session_id": message["session_id"],
                    }
                )
            asyncio.get_running_loop().create_task(self._answer(message, first))

    async def _answer(self, message: dict, first: bool) -> None:
        await asyncio.sleep(0.08)  # the acknowledgement travels on its own, later (the runner holds its lock while it delivers)
        await self.say(type="ack", utterance_id=message["utterance_id"])
        if not first:
            return
        if message["modality"] == "control":
            self.replies += 1
            await self.speak(message["session_id"], self.stop_reply_text, event=f"stop-reply-{self.replies}")
        elif self.auto_reply:
            self.replies += 1
            await self.speak(message["session_id"], self.reply_text, event=f"reply-{self.replies}")


@dataclass
class E2EServer:
    rig: Rig
    tutor: ScriptedTutor
    synthesizer: PacedSynthesizer
    app: Starlette
    static_dir: Path | None
    port: int = 0
    _server: uvicorn.Server | None = None
    _thread: threading.Thread | None = None

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def state(self) -> dict:
        """Counts, never content: what the gateway has seen."""
        hub = self.rig.hub
        sent = self.tutor.sent
        return {
            "connections_opened": sum(1 for m in sent if m["type"] == "connection_opened"),
            "connection_ids": [m["connection_id"] for m in sent if m["type"] == "connection_opened"],
            "connections_closed": [m["reason"] for m in sent if m["type"] == "connection_closed"],
            "transcripts": len(self.tutor.transcripts),
            "contributions": list(self.tutor.contributions),
            "deliveries": self.tutor.deliveries,
            "recognitions": len(self.rig.recognizer.received),
            "recognized_bytes": [len(pcm) for pcm in self.rig.recognizer.received],
            "recognition_sample_rates": sorted({call["sample_rate"] for call in self.rig.recognizer.calls}),
            "protocol_errors": hub.protocol_errors,
            "auth_failures": hub.auth_failures,
            "open_timeouts": hub.open_timeouts,
            "unroutable": hub.unroutable,
            "live_connections": len(hub._connections),
            "synthesis": self.synthesizer.stats,
        }

    # --- running ---------------------------------------------------------------------------------------------------------

    def start(self) -> E2EServer:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, log_level="warning", ws_max_size=65_536, lifespan="off")
        self._server = uvicorn.Server(config)
        server = self._server
        self._thread = threading.Thread(target=lambda: asyncio.run(server.serve(sockets=[sock])), daemon=True)
        self._thread.start()
        deadline = 100
        while not server.started and deadline > 0:
            threading.Event().wait(0.05)
            deadline -= 1
        if not server.started:
            raise RuntimeError("the end-to-end server did not start")
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=15)

    def __enter__(self) -> E2EServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def build(static_dir: Path | None) -> E2EServer:
    tutor = ScriptedTutor()
    synthesizer = PacedSynthesizer()
    config = GatewayConfig(
        # quicker than the provisional defaults (VOX-D14, VOX-D23), so that the test is short: the shortest window the gateway allows
        # (800 ms) and a start of 100 ms; the numbers themselves are tested elsewhere
        endpointer=EndpointerConfig(start_ms=100, barge_in_start_ms=200, end_silence_ms=MIN_END_SILENCE_MS),
        retry_interval_s=0.2,
        open_timeout_s=3.0,
    )
    words = tuple(["brave", "brain", "grave", "brace"] * 40)
    rig = make_rig(words=words, synthesizer=synthesizer, tutoring=tutor, config=config)  # type: ignore[arg-type]
    gateway = create_app(rig.hub, static_dir)

    async def speak(request: Request) -> Response:
        body = await request.json()
        await tutor.speak(body.get("session_id", SESSION), body["text"], event=body["event_id"])
        return JSONResponse({"ok": True})

    async def reply(request: Request) -> Response:
        body = await request.json()
        tutor.auto_reply = bool(body["on"])
        if "text" in body:
            tutor.reply_text = body["text"]
        return JSONResponse({"ok": True})

    async def drop(request: Request) -> Response:
        body = await request.json()
        connection = rig.hub._current(body.get("session_id", SESSION))
        if connection is not None:
            await connection._transport.close()  # the server closes the socket and says nothing: the page sees the network go
        return JSONResponse({"ok": connection is not None})

    async def state(_request: Request) -> Response:
        return JSONResponse(server.state())

    app = Starlette(
        routes=[
            Route("/_e2e/speak", speak, methods=["POST"]),
            Route("/_e2e/reply", reply, methods=["POST"]),
            Route("/_e2e/drop", drop, methods=["POST"]),
            Route("/_e2e/state", state),
            Mount("/", app=gateway),  # everything else is the gateway: `/voice`, `/healthz` and the built client
        ]
    )
    server = E2EServer(rig, tutor, synthesizer, app, static_dir)
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="the talk screen against the real gateway with synthetic vendors")
    parser.add_argument("--static", type=Path, required=True, help="the built client (web/dist)")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to reach it from another device on the same network")
    arguments = parser.parse_args()
    server = build(arguments.static)
    server.tutor.auto_reply = True
    print(f"the talk screen: http://{arguments.host}:{arguments.port}/#token=tok-1  (synthetic vendors; Ctrl-C stops it)")
    uvicorn.run(server.app, host=arguments.host, port=arguments.port, log_level="warning", ws_max_size=65_536, lifespan="off")


if __name__ == "__main__":
    main()
