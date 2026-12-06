"""The FastAPI endpoint of the gateway (006-voice VOX-D8, VOX-D15): a real WebSocket protocol in front of the hub.

Starlette's test client runs the application in its own event loop, so the tutoring service's messages reach the hub through
the client's portal, as they would arrive from the internal channel's reader task.
"""

from __future__ import annotations

import json
import time
from functools import partial

import anyio
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from socratic_ai_tutor.voice.adapters.fastapi_gateway import create_app
from tests.integration.voice.gateway_rig import WINDOW_MS, frames, make_rig, quiet, tone

HELLO = json.dumps({"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"})


def wait_for(predicate, timeout_s: float = 20.0) -> None:  # polls every 5 ms and returns when true; the limit only bounds a failure, so a loaded machine (parallel mutation runs) cannot fail it
    deadline = time.monotonic() + timeout_s
    while not predicate():
        assert time.monotonic() < deadline, "the condition did not become true in time"
        time.sleep(0.005)


def test_the_health_check_says_ok_and_nothing_else() -> None:
    with TestClient(create_app(make_rig().hub)) as client:
        response = client.get("/healthz")
        assert response.status_code == 200 and response.json() == {"status": "ok"}


def test_a_client_talks_to_the_gateway_over_a_websocket() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client:
        with client.websocket_connect("/voice") as tablet:
            tablet.send_text(HELLO)
            assert tablet.receive_json() == {"type": "state", "state": "listening"}

            client.portal.call(rig.tutoring.speak, "session-1", "What would count as a counterexample?")
            assert tablet.receive_json() == {"type": "caption", "speaker": "tutor", "id": "e-1", "text": "What would count as a counterexample?"}
            assert tablet.receive_json() == {"type": "state", "state": "speaking"}
            assert [tablet.receive_bytes() for _ in range(8)] == [b"\x01\x00" * 160] * 8
            assert tablet.receive_json() == {"type": "state", "state": "listening"}

            for chunk in frames(quiet(400) + tone(400) + quiet(WINDOW_MS)):
                tablet.send_bytes(chunk)
            wait_for(lambda: rig.tutoring.of_type("transcript_final"))
            assert tablet.receive_json() == {"type": "caption", "speaker": "learner", "id": "utt-1", "text": "Brave.", "modality": "voice"}
            assert tablet.receive_json() == {"type": "state", "state": "thinking"}
            assert rig.tutoring.of_type("transcript_final")[0]["text"] == "Brave."
        wait_for(lambda: rig.tutoring.of_type("connection_closed"))  # the client went away
        assert rig.tutoring.of_type("connection_closed")[0]["reason"] == "ended"


def test_a_typed_message_and_stop_travel_over_the_websocket_and_the_message_is_shown_back() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client, client.websocket_connect("/voice") as tablet:
        tablet.send_text(HELLO)
        assert tablet.receive_json() == {"type": "state", "state": "listening"}
        tablet.send_text(json.dumps({"type": "text", "text": "I think the second premise is false.", "pasted": False}))
        assert tablet.receive_json() == {
            "type": "caption", "speaker": "learner", "id": "utt-1", "text": "I think the second premise is false.", "modality": "typed",
        }
        assert tablet.receive_json() == {"type": "state", "state": "thinking"}
        wait_for(lambda: rig.tutoring.of_type("transcript_final"))
        client.portal.call(rig.tutoring.ack_all)  # contributions are delivered in order: the next goes out when this one is acknowledged
        tablet.send_text(json.dumps({"type": "stop"}))
        wait_for(lambda: {d["modality"] for d in rig.tutoring.of_type("transcript_final")} == {"typed", "control"})
        deliveries = {d["modality"]: d for d in rig.tutoring.of_type("transcript_final")}
        assert deliveries["typed"]["text"] == "I think the second premise is false." and deliveries["typed"]["pasted"] is False
        assert deliveries["control"]["control"] == "stop" and deliveries["control"]["text"] == ""


def test_a_bad_frame_ends_the_connection_with_reason_error_and_the_socket_closes() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client, client.websocket_connect("/voice") as tablet:
        tablet.send_text(HELLO)
        assert tablet.receive_json() == {"type": "state", "state": "listening"}
        tablet.send_text("garbage")
        assert tablet.receive_json() == {"type": "closed", "reason": "error"}
        with pytest.raises(WebSocketDisconnect):
            tablet.receive_text()
    assert rig.hub.protocol_errors == 1 and rig.hub._connections == {}


def test_a_fence_from_the_tutoring_service_closes_the_clients_socket() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client, client.websocket_connect("/voice") as tablet:
        tablet.send_text(HELLO)
        assert tablet.receive_json() == {"type": "state", "state": "listening"}
        client.portal.call(partial(rig.tutoring.say, type="fence", session_id="session-1", epoch=2))
        assert tablet.receive_json() == {"type": "closed", "reason": "fenced"}
        with pytest.raises(WebSocketDisconnect):
            tablet.receive_text()
    assert rig.tutoring.of_type("connection_closed") == []  # a fenced connection says nothing


def test_a_tablet_that_never_says_hello_gets_no_state_and_no_audio_is_recognized() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client, client.websocket_connect("/voice") as tablet:
        for chunk in frames(tone(400) + quiet(1200)):
            tablet.send_bytes(chunk)
        tablet.send_text(json.dumps({"type": "talk_button", "state": "down"}))
    assert rig.recognizer.received == [] and rig.tutoring.sent == []


def test_a_close_that_is_cancelled_midway_still_ends_the_connection_and_tells_the_tutoring_service() -> None:
    """The handler is cancelled in the same breath as the tablet's disconnect arrives: Starlette's test client does exactly this
    when its `with` block ends (about one run in eight lost the close, left a closed connection registered and never told the
    tutoring service), and a server that is shutting down does it too. The cleanup of a connection runs to its end."""
    rig = make_rig()
    app = create_app(rig.hub)
    sent: list[dict] = []
    scope_dict = {"type": "websocket", "path": "/voice", "raw_path": b"/voice", "root_path": "", "scheme": "ws", "query_string": b"",
                  "headers": [], "server": ("test", 80), "client": ("test", 1), "subprotocols": [], "asgi": {"version": "3.0"}}

    async def run() -> None:
        script: list[dict] = [{"type": "websocket.connect"}, {"type": "websocket.receive", "text": HELLO}]
        with anyio.CancelScope() as handler:
            async def receive() -> dict:
                if script:
                    return script.pop(0)
                while not any(m.get("text") == json.dumps({"type": "state", "state": "listening"}, separators=(",", ":")) for m in sent):
                    await anyio.sleep(0.001)
                handler.cancel()  # cancelled while the disconnect is delivered
                return {"type": "websocket.disconnect", "code": 1000}

            async def send(message: dict) -> None:
                await anyio.sleep(0)  # a real suspension point: where a cancellation is delivered
                sent.append(message)

            await app(scope_dict, receive, send)

    anyio.run(run)
    assert [m["reason"] for m in rig.tutoring.of_type("connection_closed")] == ["ended"]
    assert rig.hub._connections == {}
