"""The FastAPI endpoint of the gateway (006-voice VOX-D8, VOX-D15): a real WebSocket protocol in front of the hub.

Starlette's test client runs the application in its own event loop, so the tutoring service's messages reach the hub through
the client's portal, as they would arrive from the internal channel's reader task.
"""

from __future__ import annotations

import json
import time
from functools import partial

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from arkacademy.voice.adapters.fastapi_gateway import create_app
from tests.integration.voice.gateway_rig import frames, make_rig, quiet, tone

HELLO = json.dumps({"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"})


def wait_for(predicate, timeout_s: float = 2.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        assert time.monotonic() < deadline, "the condition did not become true in time"
        time.sleep(0.005)


def test_the_health_check_says_ok_and_nothing_else() -> None:
    with TestClient(create_app(make_rig().hub)) as client:
        response = client.get("/healthz")
        assert response.status_code == 200 and response.json() == {"status": "ok"}


def test_a_tablet_talks_to_the_gateway_over_a_websocket() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client:
        with client.websocket_connect("/voice") as tablet:
            tablet.send_text(HELLO)
            assert tablet.receive_json() == {"type": "state", "state": "listening"}

            client.portal.call(rig.tutoring.speak, "session-1", "Can you say brave?")
            assert tablet.receive_json() == {"type": "state", "state": "speaking"}
            assert [tablet.receive_bytes() for _ in range(8)] == [b"\x01\x00" * 160] * 8
            assert tablet.receive_json() == {"type": "state", "state": "listening"}

            for chunk in frames(quiet(400) + tone(400) + quiet(1200)):
                tablet.send_bytes(chunk)
            wait_for(lambda: rig.tutoring.of_type("transcript_final"))
            assert tablet.receive_json() == {"type": "state", "state": "thinking"}
            assert rig.tutoring.of_type("transcript_final")[0]["text"] == "Brave."
        wait_for(lambda: rig.tutoring.of_type("connection_closed"))  # the tablet went away
        assert rig.tutoring.of_type("connection_closed")[0]["reason"] == "ended"


def test_a_bad_frame_ends_the_connection_with_reason_error_and_the_socket_closes() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client:
        with client.websocket_connect("/voice") as tablet:
            tablet.send_text(HELLO)
            assert tablet.receive_json() == {"type": "state", "state": "listening"}
            tablet.send_text("garbage")
            assert tablet.receive_json() == {"type": "closed", "reason": "error"}
            with pytest.raises(WebSocketDisconnect):
                tablet.receive_text()
    assert rig.hub.protocol_errors == 1 and rig.hub._connections == {}


def test_a_fence_from_the_tutoring_service_closes_the_tablets_socket() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client:
        with client.websocket_connect("/voice") as tablet:
            tablet.send_text(HELLO)
            assert tablet.receive_json() == {"type": "state", "state": "listening"}
            client.portal.call(partial(rig.tutoring.say, type="fence", session_id="session-1", epoch=2))
            assert tablet.receive_json() == {"type": "closed", "reason": "fenced"}
            with pytest.raises(WebSocketDisconnect):
                tablet.receive_text()
    assert rig.tutoring.of_type("connection_closed") == []  # a fenced connection says nothing


def test_a_tablet_that_never_says_hello_gets_no_state_and_no_audio_is_recognized() -> None:
    rig = make_rig()
    with TestClient(create_app(rig.hub)) as client:
        with client.websocket_connect("/voice") as tablet:
            for chunk in frames(tone(400) + quiet(1200)):
                tablet.send_bytes(chunk)
            tablet.send_text(json.dumps({"type": "talk_button", "state": "down"}))
    assert rig.recognizer.received == [] and rig.tutoring.sent == []
