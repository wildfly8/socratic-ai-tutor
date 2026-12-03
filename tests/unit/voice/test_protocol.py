"""The wire codecs of contracts/voice-protocol.md: total decoders, exact encodings, nothing echoed (006-voice, VOX-2026-11-28 b)."""

from __future__ import annotations

import json
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.application.protocol import (
    MAX_FRAME_CHARS,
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
from socratic_ai_tutor.voice.domain.connection import Transcript
from socratic_ai_tutor.voice.domain.speech import SpeakMessage

HASH = "a" * 64


def dumps(**fields: object) -> str:
    return json.dumps(fields)


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


# --- tablet -> gateway -----------------------------------------------------------------------------------------------


def test_a_hello_and_the_talk_button_decode() -> None:
    assert decode_tablet(dumps(type="hello", session_token="tok.en-1", connection_id="0192-conn")) == Hello(
        "tok.en-1", "0192-conn"
    )
    assert decode_tablet(dumps(type="talk_button", state="down")) == TalkButton(down=True)
    assert decode_tablet(dumps(type="talk_button", state="up")) == TalkButton(down=False)


def test_a_hello_never_shows_the_token_in_its_repr() -> None:
    assert "secret-token" not in repr(Hello("secret-token", "conn-1")) and "conn-1" in repr(Hello("secret-token", "conn-1"))


TABLET_BAD = [
    ("not json at all", "the frame is not JSON"),
    ("[1, 2]", "the frame is not a JSON object"),
    ("\"hello\"", "the frame is not a JSON object"),
    ("{}", "the message has no type"),
    (dumps(type=5), "the message has no type"),
    (dumps(type="HELLO"), "unknown message type"),
    (dumps(type="state", state="listening"), "unknown message type"),  # a gateway message sent by a tablet
    (dumps(type="hello", connection_id="c"), "invalid field: session_token"),
    (dumps(type="hello", session_token="", connection_id="c"), "invalid field: session_token"),
    (dumps(type="hello", session_token="t" * 2049, connection_id="c"), "invalid field: session_token"),
    (dumps(type="hello", session_token=7, connection_id="c"), "invalid field: session_token"),
    (dumps(type="hello", session_token="t", connection_id=""), "invalid field: connection_id"),
    (dumps(type="hello", session_token="t", connection_id="has space"), "invalid field: connection_id"),
    (dumps(type="hello", session_token="t", connection_id="c" * 101), "invalid field: connection_id"),
    (dumps(type="talk_button", state="pressed"), "invalid field: state"),
    (dumps(type="talk_button"), "invalid field: state"),
    ('{"type": "talk_button", "state": "up", "state": "down"}', "the frame repeats a field"),
    ('{"type": "talk_button", "state": NaN}', "the frame is not JSON"),
    ("x" * (MAX_FRAME_CHARS + 1), "the frame is too large"),
    ("[" * 5000 + "]" * 5000, "the frame is not a JSON object"),
]


@pytest.mark.parametrize(("raw", "reason"), TABLET_BAD)
def test_a_tablet_frame_that_does_not_decode_says_why_without_echoing_it(raw: str, reason: str) -> None:
    with pytest.raises(ProtocolError, match=exactly(reason)):
        decode_tablet(raw)


def test_a_frame_of_exactly_the_largest_size_is_not_too_large() -> None:
    padded = dumps(type="talk_button", state="up")
    padded = padded + " " * (MAX_FRAME_CHARS - len(padded))
    assert decode_tablet(padded) == TalkButton(down=False)
    with pytest.raises(ProtocolError, match=exactly("the frame is too large")):
        decode_tablet(padded + " ")


def test_binary_frames_are_not_text() -> None:
    with pytest.raises(ProtocolError, match=exactly("the frame is not text")):
        decode_tablet(b"\x00\x01")  # type: ignore[arg-type]


# --- gateway -> tablet -----------------------------------------------------------------------------------------------


def test_what_the_tablet_receives() -> None:
    assert json.loads(encode_tablet(StateMessage("speaking"))) == {"type": "state", "state": "speaking"}
    assert json.loads(encode_tablet(DisplayMessage("pic-brave"))) == {"type": "display", "picture_asset_id": "pic-brave"}
    assert json.loads(encode_tablet(DisplayMessage(None))) == {"type": "display", "picture_asset_id": None}
    assert json.loads(encode_tablet(ClosedMessage("fenced"))) == {"type": "closed", "reason": "fenced"}


@pytest.mark.parametrize("build", [lambda: StateMessage("dancing"), lambda: ClosedMessage("bored"), lambda: DisplayMessage("a b")])
def test_an_invalid_tablet_message_cannot_be_built(build) -> None:
    with pytest.raises(ValueError):
        build()


# --- tutoring -> gateway ---------------------------------------------------------------------------------------------

SPEAK = dict(
    type="speak", session_id="s-1", event_id="e-1", text="Brave! Can you say brave?",
    verdict=dict(text_hash=HASH, policy_version="pol-3", kind="Allow"),
)


def test_every_message_the_tutoring_service_sends_decodes() -> None:
    assert decode_tutoring(dumps(type="opened", connection_id="c-1", epoch=4)) == Opened("c-1", 4)
    assert decode_tutoring(dumps(type="ack", utterance_id="utt-1")) == Ack("utt-1")
    assert decode_tutoring(json.dumps(SPEAK)) == Speak(SpeakMessage("s-1", "e-1", "Brave! Can you say brave?", HASH, "pol-3", "Allow"))
    assert decode_tutoring(dumps(type="keyterms", session_id="s-1", terms=["brave", " brain ", "brave"])) == Keyterms(
        "s-1", ("brave", "brain")
    )
    assert decode_tutoring(dumps(type="fence", session_id="s-1", epoch=0)) == Fence("s-1", 0)
    assert decode_tutoring(dumps(type="display", session_id="s-1", picture_asset_id="pic-1")) == DisplayCommand("s-1", "pic-1")
    assert decode_tutoring(dumps(type="display", session_id="s-1", picture_asset_id=None)) == DisplayCommand("s-1", None)


def test_the_text_of_a_speak_message_may_be_korean_and_is_bounded() -> None:
    assert decode_tutoring(json.dumps({**SPEAK, "text": "잘했어요!"})).message.text == "잘했어요!"
    assert decode_tutoring(json.dumps({**SPEAK, "text": "x" * 2000})).message.text == "x" * 2000
    with pytest.raises(ProtocolError, match=exactly("invalid field: text")):
        decode_tutoring(json.dumps({**SPEAK, "text": "x" * 2001}))


def test_a_speak_message_never_shows_its_text_in_its_repr() -> None:
    assert "Brave" not in repr(decode_tutoring(json.dumps(SPEAK)))


TUTORING_BAD = [
    (dumps(type="opened", connection_id="c-1", epoch=-1), "invalid field: epoch"),
    (dumps(type="opened", connection_id="c-1", epoch=True), "invalid field: epoch"),
    (dumps(type="opened", connection_id="c-1", epoch=1.5), "invalid field: epoch"),
    (dumps(type="opened", connection_id="c-1", epoch=2**31), "invalid field: epoch"),
    (dumps(type="opened", connection_id="c-1"), "invalid field: epoch"),
    (dumps(type="opened", epoch=1), "invalid field: connection_id"),
    (dumps(type="ack"), "invalid field: utterance_id"),
    (dumps(type="ack", utterance_id=""), "invalid field: utterance_id"),
    (json.dumps({**SPEAK, "session_id": ""}), "invalid field: session_id"),
    (json.dumps({**SPEAK, "event_id": "a b"}), "invalid field: event_id"),
    (json.dumps({**SPEAK, "text": 5}), "invalid field: text"),
    (json.dumps({k: v for k, v in SPEAK.items() if k != "verdict"}), "invalid field: verdict"),
    (json.dumps({**SPEAK, "verdict": "Allow"}), "invalid field: verdict"),
    (json.dumps({**SPEAK, "verdict": {**SPEAK["verdict"], "text_hash": ""}}), "invalid field: text_hash"),
    (json.dumps({**SPEAK, "verdict": {**SPEAK["verdict"], "text_hash": "h" * 129}}), "invalid field: text_hash"),
    (json.dumps({**SPEAK, "verdict": {**SPEAK["verdict"], "policy_version": "a b"}}), "invalid field: policy_version"),
    (json.dumps({**SPEAK, "verdict": {**SPEAK["verdict"], "kind": "k" * 33}}), "invalid field: kind"),
    (dumps(type="keyterms", session_id="s-1", terms="brave"), "invalid field: terms"),
    (dumps(type="keyterms", session_id="s-1", terms=["brave", ""]), "invalid field: terms"),
    (dumps(type="keyterms", session_id="s-1", terms=[f"t{i}" for i in range(51)]), "invalid field: terms"),
    (dumps(type="keyterms", session_id="s-1"), "invalid field: terms"),
    (dumps(type="fence", session_id="s-1"), "invalid field: epoch"),
    (dumps(type="display", session_id="s-1", picture_asset_id="a b"), "invalid field: picture_asset_id"),
    (dumps(type="display", session_id="s-1", picture_asset_id=5), "invalid field: picture_asset_id"),
    (dumps(type="display", session_id="s-1"), "invalid field: picture_asset_id"),
    (dumps(type="transcript_final"), "unknown message type"),  # a gateway message sent by the tutoring service
    (dumps(type="hello", session_token="t", connection_id="c"), "unknown message type"),
]


@pytest.mark.parametrize(("raw", "reason"), TUTORING_BAD)
def test_a_tutoring_message_that_does_not_decode_says_why_without_echoing_it(raw: str, reason: str) -> None:
    with pytest.raises(ProtocolError, match=exactly(reason)):
        decode_tutoring(raw)


def test_the_largest_valid_field_values_decode() -> None:
    long_id = "i" * 100
    assert decode_tutoring(dumps(type="ack", utterance_id=long_id)) == Ack(long_id)
    assert decode_tutoring(dumps(type="opened", connection_id="c", epoch=2**31 - 1)) == Opened("c", 2**31 - 1)
    fifty = [f"t{i}" for i in range(50)]
    assert len(decode_tutoring(dumps(type="keyterms", session_id="s", terms=fifty)).terms) == 50
    assert decode_tutoring(json.dumps({**SPEAK, "verdict": {**SPEAK["verdict"], "text_hash": "h" * 128, "kind": "k" * 32}}))


# --- gateway -> tutoring ---------------------------------------------------------------------------------------------


def test_what_the_tutoring_service_receives() -> None:
    assert json.loads(encode_tutoring(ConnectionOpened("s-1", "c-1"))) == {
        "type": "connection_opened", "session_id": "s-1", "connection_id": "c-1",
    }
    assert json.loads(encode_tutoring(ConnectionClosed("s-1", "c-1", "ended"))) == {
        "type": "connection_closed", "session_id": "s-1", "connection_id": "c-1", "reason": "ended",
    }
    transcript = Transcript("용감한", (("용감한", 0.9), ("brave", 0.4)), 0.9, ("ko", "en"), 12.5)
    wire = encode_tutoring(TranscriptFinal("s-1", "c-1", 3, "utt-1", transcript))
    assert "용감한" in wire  # not escaped to \uXXXX: the tutoring service reads UTF-8
    assert json.loads(wire) == {
        "type": "transcript_final", "session_id": "s-1", "connection_id": "c-1", "epoch": 3, "utterance_id": "utt-1",
        "text": "용감한", "hypotheses": [{"text": "용감한", "confidence": 0.9}, {"text": "brave", "confidence": 0.4}],
        "asr_confidence": 0.9, "languages_detected": ["ko", "en"], "at": 12.5,
    }


def test_a_transcript_message_never_shows_the_words_in_its_repr() -> None:
    transcript = Transcript("xylophone", (("xylophone", 0.9),), 0.9, ("en",), 1.0)
    assert "xylophone" not in repr(TranscriptFinal("s-1", "c-1", 3, "utt-1", transcript))


@pytest.mark.parametrize(
    "build",
    [
        lambda: ConnectionOpened("", "c"),
        lambda: ConnectionOpened("s", "a b"),
        lambda: ConnectionClosed("s", "c", "bored"),
        lambda: TranscriptFinal("s", "c", -1, "u", Transcript("a", (("a", 0.5),), 0.5, ("en",), 0.0)),
        lambda: TranscriptFinal("s", "c", True, "u", Transcript("a", (("a", 0.5),), 0.5, ("en",), 0.0)),
        lambda: TranscriptFinal("s", "c", 1, "", Transcript("a", (("a", 0.5),), 0.5, ("en",), 0.0)),
    ],
)
def test_an_invalid_tutoring_message_cannot_be_built(build) -> None:
    with pytest.raises(ValueError):
        build()


# --- property: the decoders are total --------------------------------------------------------------------------------

json_values = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**40), 2**40) | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=12),
    lambda children: st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=5),
    max_leaves=12,
)
shaped_objects = st.dictionaries(
    st.sampled_from(["type", "session_token", "connection_id", "state", "session_id", "epoch", "utterance_id", "event_id",
                     "text", "verdict", "terms", "picture_asset_id", "reason"]),
    json_values | st.sampled_from(["hello", "talk_button", "opened", "ack", "speak", "keyterms", "fence", "display", "down"]),
    max_size=6,
)


@given(st.one_of(json_values.map(json.dumps), shaped_objects.map(json.dumps), st.text(max_size=200)))
def test_property_a_decoder_returns_a_message_or_a_protocol_error_and_nothing_else(raw: str) -> None:
    for decode in (decode_tablet, decode_tutoring):
        try:
            message = decode(raw)
        except ProtocolError as refusal:
            assert len(str(refusal)) < 80 and raw[:20] not in str(refusal) or len(raw) < 3
        else:
            assert message is not None


# --- what a direct construction says, and the exact bytes on the wire ----------------------------------------------------


def test_the_exact_text_frames_that_go_out() -> None:
    assert encode_tablet(StateMessage("speaking")) == '{"type":"state","state":"speaking"}'
    assert encode_tablet(DisplayMessage(None)) == '{"type":"display","picture_asset_id":null}'
    assert encode_tablet(ClosedMessage("error")) == '{"type":"closed","reason":"error"}'
    assert encode_tutoring(ConnectionOpened("s", "c")) == '{"type":"connection_opened","session_id":"s","connection_id":"c"}'
    assert encode_tutoring(ConnectionClosed("s", "c", "ended")) == (
        '{"type":"connection_closed","session_id":"s","connection_id":"c","reason":"ended"}'
    )


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (lambda: StateMessage("dancing"), "a state is listening, thinking or speaking"),
        (lambda: ClosedMessage("bored"), "a close reason is fenced, ended or error"),
        (lambda: ConnectionClosed("s", "c", "bored"), "a close reason is fenced, ended or error"),
        (lambda: DisplayMessage("a b"), "a picture asset id is a short identifier"),
        (lambda: ConnectionOpened("", "c"), "a session id is a short identifier"),
        (lambda: ConnectionOpened("s", "a b"), "a connection id is a short identifier"),
        (lambda: ConnectionClosed("", "c", "ended"), "a session id is a short identifier"),
        (lambda: ConnectionClosed("s", "", "ended"), "a connection id is a short identifier"),
        (lambda: TranscriptFinal("", "c", 1, "u", TRANSCRIPT), "a session id is a short identifier"),
        (lambda: TranscriptFinal("s", "", 1, "u", TRANSCRIPT), "a connection id is a short identifier"),
        (lambda: TranscriptFinal("s", "c", 1, "", TRANSCRIPT), "an utterance id is a short identifier"),
        (lambda: TranscriptFinal("s", "c", -1, "u", TRANSCRIPT), "an epoch is a non-negative integer"),
        (lambda: TranscriptFinal("s", "c", True, "u", TRANSCRIPT), "an epoch is a non-negative integer"),
        (lambda: TranscriptFinal("s", "c", 2**31, "u", TRANSCRIPT), "an epoch is a non-negative integer"),
    ],
)
def test_a_message_that_cannot_be_built_says_why(build, reason: str) -> None:
    with pytest.raises(ValueError, match=exactly(reason)):
        build()


TRANSCRIPT = Transcript("a", (("a", 0.5),), 0.5, ("en",), 0.0)


def test_a_very_deeply_nested_frame_is_a_protocol_error_not_a_crash() -> None:
    nested = "[" * 30_000 + "]" * 30_000
    assert len(nested) < MAX_FRAME_CHARS
    with pytest.raises(ProtocolError, match=exactly("the frame is not a JSON object")):
        decode_tablet(nested)
