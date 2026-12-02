"""contracts/room-protocol.md: the codecs are total and never quote their input, the attribution has one shape, and no words travel for
an unattributed utterance or for a floor event (006-voice T060, VOX-D23, FAC-I6)."""

from __future__ import annotations

import contextlib
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from arkacademy.voice.application.protocol import ProtocolError
from arkacademy.voice.application.room_protocol import (
    Heartbeat,
    RoomInvite,
    RoomOpen,
    RoomSpeak,
    RoomYield,
    Subscriptions,
    attribution_from_wire,
    attribution_to_wire,
    decode_runner,
    encode_message,
    floor_event_message,
    speech_observed_message,
)
from arkacademy.voice.domain.attribution import Known, Reason, Source, Unattributed
from arkacademy.voice.domain.room import FloorEvent, ObserveSpeech, RosterEntry
from tests.property.voice.strategies import sha256_hex

ROSTER = [{"participant": "ann", "role": "child", "eligible": True}, {"participant": "cho", "role": "child", "eligible": False, "device": "dev-1"}]


def frame(kind: str, **fields) -> str:
    return json.dumps({"type": kind, **fields})


def test_room_open_and_subscriptions_decode_the_roster_exactly() -> None:
    opened = decode_runner(frame("room_open", class_id="c1", room_id="r1", epoch=3, tau=0.8, roster=ROSTER, yield_to_children=True))
    assert opened == RoomOpen("c1", "r1", 3, 0.8, (RosterEntry("ann", "child", True), RosterEntry("cho", "child", False, "dev-1")), True)
    assert decode_runner(frame("subscriptions", roster=ROSTER[:1])) == Subscriptions((RosterEntry("ann", "child", True),))
    assert decode_runner(frame("subscriptions", roster=[])) == Subscriptions(())
    assert decode_runner(frame("room_open", class_id="c1", room_id="r1", epoch=0, tau=1, roster=[], yield_to_children=False)).tau == 1.0


def test_speak_yield_invite_and_heartbeat_decode() -> None:
    text = "Brave!"
    speak = decode_runner(frame("speak", room_id="r1", event_id="e1", text=text, verdict={"text_hash": sha256_hex(text), "policy_version": "p1", "kind": "Allow"}))
    assert speak == RoomSpeak("r1", speak.message) and speak.message.event_id == "e1" and speak.message.text_hash == sha256_hex(text)
    assert speak.message.kind == "Allow" and speak.message.policy_version == "p1" and speak.message.session_id == "r1"
    for cause in ("teacher", "child_spoke", "eligibility", "safety", "crash"):
        assert decode_runner(frame("yield", room_id="r1", cause=cause)) == RoomYield("r1", cause)
    assert decode_runner(frame("invite", room_id="r1", track_id="dev-1", participant="cho", from_ms=100, until_ms=900)) == RoomInvite("r1", "dev-1", "cho", 100, 900)
    assert decode_runner(frame("heartbeat", room_connection_id="rc1", epoch=2)) == Heartbeat("rc1", 2)


@pytest.mark.parametrize("raw", [
    "", "{", "[]", "null", "3", '{"type": 3}', '{"no": "type"}', '{"type": "nope"}', '{"type": "yield", "type": "yield"}', '{"type": NaN}',
    "x" * 70_000, "[" * 5000,
    frame("room_open", class_id="c1", room_id="r1", epoch=-1, tau=0.8, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=True, tau=0.8, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=1, tau=0, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=1, tau=1.5, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=1, tau=True, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=1, tau=0.8, roster=[], yield_to_children="yes"),
    frame("room_open", class_id="bad id!", room_id="r1", epoch=1, tau=0.8, roster=[], yield_to_children=False),
    frame("room_open", class_id="c1", room_id="r1", epoch=2**31, tau=0.8, roster=[], yield_to_children=False),
    frame("subscriptions", roster="ann"),
    frame("subscriptions", roster=[3]),
    frame("subscriptions", roster=[{"participant": "ann", "role": "parent", "eligible": True}]),
    frame("subscriptions", roster=[{"participant": "ann", "role": "child", "eligible": "yes"}]),
    frame("subscriptions", roster=[{"participant": "ann", "role": "child", "eligible": True, "device": 5}]),
    frame("subscriptions", roster=[{"participant": "ann", "role": "child", "eligible": True}] * 2),
    frame("subscriptions", roster=[{"participant": f"p{i}", "role": "child", "eligible": True} for i in range(65)]),
    frame("yield", room_id="r1", cause="whim"),
    frame("yield", room_id="r1"),
    frame("invite", room_id="r1", track_id="t", participant="p", from_ms=5, until_ms=5),
    frame("invite", room_id="r1", track_id="t", participant="p", from_ms=-1, until_ms=5),
    frame("invite", room_id="r1", track_id="t", participant="p", from_ms=True, until_ms=5),
    frame("invite", room_id="r1", track_id="t", participant="p", from_ms=1.5, until_ms=5),
    frame("heartbeat", room_connection_id="rc1", epoch="1"),
    frame("speak", room_id="r1", event_id="e1", text="x" * 2001, verdict={"text_hash": "a" * 64, "policy_version": "p", "kind": "Allow"}),
    frame("speak", room_id="r1", event_id="e1", text="x", verdict="nope"),
    frame("speak", room_id="r1", event_id="e1", text="x", verdict={"text_hash": "", "policy_version": "p", "kind": "Allow"}),
])
def test_a_frame_that_is_not_a_message_is_a_protocol_error_that_never_quotes_it(raw: str) -> None:
    with pytest.raises(ProtocolError) as caught:
        decode_runner(raw)
    assert len(str(caught.value)) < 60 and "bad id" not in str(caught.value) and "whim" not in str(caught.value)


def test_the_boundary_values_are_accepted() -> None:
    assert decode_runner(frame("room_open", class_id="c", room_id="r", epoch=2**31 - 1, tau=1, roster=[], yield_to_children=False)).epoch == 2**31 - 1
    assert decode_runner(frame("invite", room_id="r", track_id="t", participant="p", from_ms=0, until_ms=1)).from_ms == 0
    assert decode_runner(frame("subscriptions", roster=[{"participant": f"p{i}", "role": "child", "eligible": True} for i in range(64)])).roster[63].participant == "p63"
    assert decode_runner(frame("speak", room_id="r", event_id="e", text="x" * 2000, verdict={"text_hash": "a" * 64, "policy_version": "p", "kind": "Allow"})).message.text == "x" * 2000
    with pytest.raises(ProtocolError, match="^unknown message type$"):
        decode_runner(frame("hello"))
    with pytest.raises(ProtocolError, match="^invalid field: until_ms$"):
        decode_runner(frame("invite", room_id="r", track_id="t", participant="p", from_ms=9, until_ms=3))


@given(st.text(max_size=200) | st.binary(max_size=50).map(lambda b: b.decode("latin-1")))
def test_the_decoder_is_total_for_any_text(raw: str) -> None:
    with contextlib.suppress(ProtocolError):
        decode_runner(raw)


def test_the_attribution_has_the_one_shape_and_round_trips() -> None:
    known = Known("ann", Source.DIARIZATION, 0.85)
    assert attribution_to_wire(known) == {"known": {"participant": "ann", "source": "Diarization", "confidence": 0.85}}
    assert attribution_to_wire(Unattributed(Reason.OVERLAP)) == {"unattributed": {"reason": "Overlap"}}
    for attribution in (known, Known("ben", Source.TRACK, 1.0), *[Unattributed(r) for r in Reason]):
        assert attribution_from_wire(attribution_to_wire(attribution)) == attribution
    assert attribution_from_wire({"known": {"participant": "ann", "source": "Track", "confidence": 1}}) == Known("ann", Source.TRACK, 1.0)


@pytest.mark.parametrize("value", [
    None, 3, "known", [], {}, {"known": 3}, {"known": {}}, {"unattributed": {}}, {"unattributed": 3}, {"unattributed": {"reason": "Whim"}},
    {"known": {"participant": "ann", "source": "Track"}}, {"known": {"participant": "ann", "source": "Voiceprint", "confidence": 0.9}},
    {"known": {"participant": "ann", "source": "Track", "confidence": 1.5}}, {"known": {"participant": "ann", "source": "Track", "confidence": True}},
    {"known": {"participant": "a b", "source": "Track", "confidence": 0.9}},
    {"known": {"participant": "ann", "source": "Track", "confidence": 0.9, "extra": 1}}, {"unattributed": {"reason": "Overlap", "extra": 1}},
    {"known": {"participant": "ann", "source": "Track", "confidence": 0.9}, "unattributed": {"reason": "Overlap"}},
])
def test_a_value_that_is_not_an_attribution_is_refused_without_quoting_it(value: object) -> None:
    with pytest.raises(ProtocolError, match="^not an attribution$"):
        attribution_from_wire(value)


def test_no_words_travel_for_an_unattributed_utterance_or_a_floor_event() -> None:
    known = ObserveSpeech("u1", 2, Known("ann", Source.TRACK, 0.9), 0.8, "child", 600, "brave", 1234)
    message = speech_observed_message("r1", known)
    assert message == {
        "type": "speech_observed", "room_id": "r1", "utterance_id": "u1", "epoch": 2, "attribution": attribution_to_wire(known.attribution),
        "tau": 0.8, "kind": "child", "duration_ms": 600, "at": 1234, "text": "brave",
    }
    unknown = ObserveSpeech("u2", 2, Unattributed(Reason.OVERLAP), 0.8, "unknown", 600, "secret words", 1234)  # even if text were present
    assert "text" not in speech_observed_message("r1", unknown)
    assert "text" not in speech_observed_message("r1", ObserveSpeech("u3", 2, Known("ann", Source.TRACK, 0.9), 0.8, "child", 600, None, 5))
    assert floor_event_message("r1", FloorEvent("t", "ann", "child", "started", 5)) == {
        "type": "floor_event", "room_id": "r1", "event": "started", "kind": "child", "at": 5, "track_owner": "ann"}
    assert floor_event_message("r1", FloorEvent("t", None, "teacher", "overlap", 5)) == {
        "type": "floor_event", "room_id": "r1", "event": "overlap", "kind": "teacher", "at": 5}
    assert encode_message({"type": "x", "a": "한", "b": 1}) == '{"type":"x","a":"한","b":1}'
    with pytest.raises(ValueError, match="Out of range float"):
        encode_message({"x": float("nan")})
