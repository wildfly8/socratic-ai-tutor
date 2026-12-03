"""The wire fixtures that the Python gateway and the TypeScript talk screen are both tested against (006-voice T035).

The talk screen (`web/`) speaks contracts/voice-protocol.md from the tablet's side: it encodes `hello` and `talk_button`,
decodes `state`, `display` and `closed`, and sends and receives 16 kHz mono PCM16 little-endian audio. Two codecs in two
languages agree only if they are tested against the same bytes, so this module derives the bytes from the Python codecs
(`socratic_ai_tutor.voice.application.protocol` and `gateway`) and writes them to `tests/fixtures/voice/web_protocol.json`:

    python -m tests.integration.voice.web_protocol_fixtures          # rewrite the file
    python -m tests.integration.voice.web_protocol_fixtures --check  # exit 1 when the file is out of date

`test_web_protocol_fixtures.py` fails when the committed file differs from what this module builds (so a change to the
Python codecs forces the fixtures, and with them the TypeScript tests, to move), and `web/tests/protocol/*.test.ts` reads
the file. Every value is synthetic: tokens, ids and asset ids are invented, no audio is a voice, nothing is a child's.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

from socratic_ai_tutor.shared.ids import Uuid7Generator
from socratic_ai_tutor.voice.application import protocol as codec
from socratic_ai_tutor.voice.application.gateway import FRAME_BYTES, MAX_AUDIO_FRAME_BYTES

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "voice" / "web_protocol.json"

# The error codes of the TypeScript decoder, by the phrase of the Python decoder that says the same thing.
CODE_OF_PHRASE = {
    "the frame is not text": "not_text",
    "the frame is too large": "too_large",
    "the frame is not JSON": "not_json",
    "the frame is not a JSON object": "not_object",
    "the message has no type": "no_type",
    "the frame repeats a field": "repeated_field",
    "unknown message type": "unknown_type",
}


def expand(frame: dict[str, Any]) -> str:
    """The text of a fixture frame: given outright, a template padded with one character to a total length, or a nesting."""
    if "text" in frame:
        return frame["text"]
    recipe = frame["recipe"]
    if "nest" in recipe:  # `[` repeated n times, then `]` repeated n times
        opening, closing, depth = recipe["nest"]
        return opening * depth + closing * depth
    template = recipe["template"]
    padding = recipe["total_chars"] - len(template.replace("{PAD}", ""))
    return template.replace("{PAD}", recipe["pad_char"] * padding)


def judge_gateway_frame(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """What a tablet must make of one text frame from the gateway, derived from the Python codec's own rules.

    The gateway's codec encodes `state`, `display` and `closed` (`encode_tablet`) and decodes tablet messages, so the oracle
    reads a frame with the shared structural parser (`_parse`: size, JSON, one object, a `type`, no repeated field) and then
    holds each field to the sets and patterns the encoder's dataclasses use. Returns (message, None) or (None, error code).
    """
    try:
        kind, body = codec._parse(text)
    except codec.ProtocolError as refusal:
        phrase = str(refusal)
        return None, CODE_OF_PHRASE[phrase]
    if kind == "state":
        state = body.get("state")
        if isinstance(state, str) and state in codec._STATES:
            return {"type": "state", "state": state}, None
        return None, "invalid_field"
    if kind == "display":
        if "picture_asset_id" not in body:
            return None, "invalid_field"
        asset = body["picture_asset_id"]
        if asset is None or (isinstance(asset, str) and codec._ASSET.fullmatch(asset)):
            return {"type": "display", "picture_asset_id": asset}, None
        return None, "invalid_field"
    if kind == "closed":
        reason = body.get("reason")
        if isinstance(reason, str) and reason in codec._CLOSE_REASONS:
            return {"type": "closed", "reason": reason}, None
        return None, "invalid_field"
    return None, "unknown_type"


def _valid(name: str, *, text: str | None = None, recipe: dict[str, Any] | None = None, note: str = "") -> dict[str, Any]:
    frame: dict[str, Any] = {"name": name}
    frame.update({"text": text} if text is not None else {"recipe": recipe})
    message, error = judge_gateway_frame(expand(frame))
    assert error is None and message is not None, f"fixture {name} is not valid for the Python codec"
    frame["message"] = message
    if note:
        frame["note"] = note
    return frame


def _invalid(name: str, *, text: str | None = None, recipe: dict[str, Any] | None = None, note: str = "") -> dict[str, Any]:
    frame: dict[str, Any] = {"name": name}
    frame.update({"text": text} if text is not None else {"recipe": recipe})
    message, error = judge_gateway_frame(expand(frame))
    assert message is None and error is not None, f"fixture {name} is valid for the Python codec"
    frame["error"] = error
    if note:
        frame["note"] = note
    return frame


def gateway_to_tablet() -> dict[str, list[dict[str, Any]]]:
    valid: list[dict[str, Any]] = []
    for state in ("listening", "thinking", "speaking"):
        text = codec.encode_tablet(codec.StateMessage(state))
        valid.append(_valid(f"state_{state}", text=text, note="the exact text of encode_tablet"))
    for index, asset in enumerate((None, "apple-1", "a.b_c-D9", "x" * 100)):
        text = codec.encode_tablet(codec.DisplayMessage(asset))
        valid.append(_valid(f"display_{index}", text=text, note="the exact text of encode_tablet"))
    for reason in ("ended", "error", "fenced"):
        text = codec.encode_tablet(codec.ClosedMessage(reason))
        valid.append(_valid(f"closed_{reason}", text=text, note="the exact text of encode_tablet"))
    valid += [
        _valid("state_with_spaces", text='{ "type" : "state" , "state" : "listening" }'),
        _valid("state_with_a_unicode_escape_in_the_type", text='{"type":"stat\\u0065","state":"thinking"}'),
        _valid("state_with_an_extra_field", text='{"type":"state","state":"speaking","extra":{"a":[1,2,{"b":null}]}}',
               note="unknown fields are ignored"),
        _valid("display_with_an_extra_field", text='{"type":"display","picture_asset_id":"card-9","note":"x"}'),
        _valid("state_at_the_size_limit",
               recipe={"template": '{"type":"state","state":"listening","pad":"{PAD}"}', "pad_char": "x",
                       "total_chars": codec.MAX_FRAME_CHARS}),
    ]
    invalid = [
        _invalid("empty", text=""),
        _invalid("plain_text", text="not json"),
        _invalid("trailing_data", text='{"type":"state","state":"listening"} {}'),
        _invalid("single_quotes", text="{'type':'state','state':'listening'}"),
        _invalid("byte_order_mark", text='﻿{"type":"state","state":"listening"}'),
        _invalid("nan", text='{"type":"state","state":NaN}'),
        _invalid("infinity", text='{"type":"state","state":Infinity}'),
        _invalid("an_array", text='["state","listening"]'),
        _invalid("null", text="null"),
        _invalid("a_number", text="42"),
        _invalid("a_string", text='"state"'),
        _invalid("deeply_nested", recipe={"nest": ["[", "]", 20_000]}),
        _invalid("no_type", text="{}"),
        _invalid("a_type_that_is_not_a_string", text='{"type":7,"state":"listening"}'),
        _invalid("a_repeated_field", text='{"type":"state","state":"listening","state":"speaking"}'),
        _invalid("a_repeated_field_in_a_nested_object", text='{"type":"state","state":"listening","x":{"a":1,"a":2}}'),
        _invalid("a_repeated_field_spelled_with_an_escape", text='{"type":"state","state":"listening","\\u0074ype":"x"}'),
        _invalid("over_the_size_limit",
                 recipe={"template": '{"type":"state","state":"listening","pad":"{PAD}"}', "pad_char": "x",
                         "total_chars": codec.MAX_FRAME_CHARS + 1}),
        _invalid("an_unknown_type", text='{"type":"audio_out"}'),
        _invalid("a_type_of_the_other_direction", text='{"type":"hello","session_token":"t","connection_id":"c"}'),
        _invalid("the_type_is_case_sensitive", text='{"type":"STATE","state":"listening"}'),
        _invalid("a_state_that_does_not_exist", text='{"type":"state","state":"dancing"}'),
        _invalid("the_state_is_case_sensitive", text='{"type":"state","state":"Listening"}'),
        _invalid("a_state_missing", text='{"type":"state"}'),
        _invalid("a_state_that_is_not_a_string", text='{"type":"state","state":1}'),
        _invalid("a_state_that_is_a_list", text='{"type":"state","state":["listening"]}'),
        _invalid("a_state_that_is_null", text='{"type":"state","state":null}'),
        _invalid("a_reason_that_does_not_exist", text='{"type":"closed","reason":"oops"}'),
        _invalid("a_reason_missing", text='{"type":"closed"}'),
        _invalid("a_reason_that_is_a_number", text='{"type":"closed","reason":3}'),
        _invalid("a_display_without_its_field", text='{"type":"display"}', note="an absent field is a defect, not a request to clear"),
        _invalid("an_asset_id_with_a_space", text='{"type":"display","picture_asset_id":"a b"}'),
        _invalid("an_empty_asset_id", text='{"type":"display","picture_asset_id":""}'),
        _invalid("an_asset_id_with_a_slash", text='{"type":"display","picture_asset_id":"a/b"}'),
        _invalid("an_asset_id_with_a_colon", text='{"type":"display","picture_asset_id":"a:b"}'),
        _invalid("an_asset_id_with_a_non_ascii_letter", text='{"type":"display","picture_asset_id":"café"}'),
        _invalid("an_asset_id_with_a_trailing_newline", text='{"type":"display","picture_asset_id":"a\\n"}'),
        _invalid("an_asset_id_of_101_characters", text=json.dumps({"type": "display", "picture_asset_id": "x" * 101})),
        _invalid("an_asset_id_that_is_a_number", text='{"type":"display","picture_asset_id":5}'),
    ]
    return {"valid": valid, "invalid": invalid}


def tablet_to_gateway() -> list[dict[str, Any]]:
    """What the tablet sends, as the text the TypeScript encoder must produce; the Python decoder must accept it."""
    frames: list[dict[str, Any]] = []

    def hello(name: str, token: str, connection_id: str) -> None:
        text = json.dumps({"type": "hello", "session_token": token, "connection_id": connection_id}, ensure_ascii=False, separators=(",", ":"))
        decoded = codec.decode_tablet(text)
        assert isinstance(decoded, codec.Hello) and decoded.session_token == token and decoded.connection_id == connection_id
        frames.append({"name": name, "kind": "hello", "session_token": token, "connection_id": connection_id, "text": text})

    ids = Uuid7Generator(now_ms=lambda: 1_764_000_000_000, random_bytes=lambda n: bytes((index * 37 + 11) % 256 for index in range(n)))
    hello("hello", "synthetic-token-1", ids.new())
    hello("hello_with_quotes_and_a_backslash", 'syn"thetic\\token', ids.new())
    hello("hello_with_korean_and_an_emoji", "토큰-😀-1", ids.new())
    hello("hello_with_control_characters", "a\tb\nc\u0001d", ids.new())
    hello("hello_with_a_token_of_2048_characters", "t" * codec.MAX_TOKEN_CHARS, ids.new())
    hello("hello_with_a_connection_id_of_100_characters", "synthetic-token-2", "c" * 100)
    for down in (True, False):
        state = "down" if down else "up"
        text = json.dumps({"type": "talk_button", "state": state}, separators=(",", ":"))
        decoded = codec.decode_tablet(text)
        assert isinstance(decoded, codec.TalkButton) and decoded.down is down
        frames.append({"name": f"talk_button_{state}", "kind": "talk_button", "down": down, "text": text})
    return frames


def tablet_hello_refusals() -> list[dict[str, Any]]:
    """Inputs that the tablet's encoder must refuse because the gateway would close the connection."""
    good_id = "0192f0a0-0000-7000-8000-000000000001"
    cases = [
        ("an_empty_token", "", good_id),
        ("a_token_of_2049_characters", "t" * (codec.MAX_TOKEN_CHARS + 1), good_id),
        ("an_empty_connection_id", "s" * 17, ""),
        ("a_connection_id_of_101_characters", "s" * 17, "c" * 101),
        ("a_connection_id_with_a_space", "s" * 17, "conn 1"),
        ("a_connection_id_with_a_slash", "s" * 17, "conn/1"),
    ]
    refusals = []
    for name, token, connection_id in cases:
        text = json.dumps({"type": "hello", "session_token": token, "connection_id": connection_id}, ensure_ascii=False, separators=(",", ":"))
        try:
            codec.decode_tablet(text)
        except codec.ProtocolError:
            pass
        else:  # pragma: no cover - the fixture would be wrong
            raise AssertionError(f"{name} is accepted by the Python decoder")
        refusals.append({"name": name, "session_token_chars": len(token), "session_token_char": token[:1], "connection_id": connection_id})  # the token is that character, repeated
    return refusals


def _float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _pcm16_of_float(value: float) -> int:
    """The rule of the client's encoder: clamp to [-1, 1], scale by 32768 below zero and 32767 above, round half up."""
    if value != value:
        return 0
    clamped = max(-1.0, min(1.0, value))
    scaled = clamped * 32768 if clamped < 0 else clamped * 32767
    return math.floor(scaled + 0.5)


def pcm16() -> dict[str, Any]:
    vectors = []
    for name, samples in (
        ("silence", [0, 0, 0, 0]),
        ("extremes", [0, 1, -1, 32767, -32768, 256, -256, 12345, -12345]),
        ("little_endian", [0x0102, -2, 0x7F00, -0x0100]),
        ("a_ramp", list(range(-8, 8))),
    ):
        vectors.append({"name": name, "samples": samples, "hex": struct.pack(f"<{len(samples)}h", *samples).hex()})
    floats = [0.0, 0.5, -0.5, 1.0, -1.0, 1.5, -2.0, 0.25, -0.25, 1 / 32768, -1 / 32768, 0.5 / 32768, -0.5 / 32768,
              0.5 / 32767, 1.5 / 32767, 1.5 / 32768, -1.5 / 32768, 0.1, -0.1, 0.3, 0.999969482421875, -0.999969482421875,
              0.000030517578125, 3.0, -3.0, 0.7071067690849304]
    pairs = []
    for value in floats:
        exact = _float32(value)  # what a Float32Array holds, so that both languages start from the same number
        pairs.append({"float": exact, "int16": _pcm16_of_float(exact)})
    return {"vectors": vectors, "float_to_int16": pairs, "rule": "clamp to [-1, 1]; x < 0 ? x * 32768 : x * 32767; floor(v + 0.5); NaN is 0"}


def audio_frames() -> dict[str, Any]:
    sizes = [0, 1, 2, 159, 160, 161, 318, 319, 320, 321, 322, 639, 640, 641, 960, 6_400, 31_999, 32_000, 32_001, 32_320, 64_000]
    return {
        "unit_bytes": FRAME_BYTES,
        "max_bytes": MAX_AUDIO_FRAME_BYTES,
        "verdicts": [{"bytes": size, "accepted": size > 0 and size % FRAME_BYTES == 0 and size <= MAX_AUDIO_FRAME_BYTES} for size in sizes],
    }


def build() -> dict[str, Any]:
    return {
        "about": "Generated by tests/integration/voice/web_protocol_fixtures.py from the Python codecs; do not edit by hand. Synthetic values only.",
        "constants": {
            "sample_rate": 16_000,
            "frame_unit_bytes": FRAME_BYTES,
            "max_audio_frame_bytes": MAX_AUDIO_FRAME_BYTES,
            "max_frame_chars": codec.MAX_FRAME_CHARS,
            "max_token_chars": codec.MAX_TOKEN_CHARS,
        },
        "gateway_to_tablet": gateway_to_tablet(),
        "tablet_to_gateway": tablet_to_gateway(),
        "tablet_hello_refusals": tablet_hello_refusals(),
        "pcm16": pcm16(),
        "audio_frames": audio_frames(),
    }


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=True) + "\n"  # ASCII only: a byte-order mark or an emoji stays visible


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        current = FIXTURE_PATH.read_text(encoding="utf-8") if FIXTURE_PATH.exists() else ""
        if current != text:
            print(f"{FIXTURE_PATH} is out of date: run python -m tests.integration.voice.web_protocol_fixtures", file=sys.stderr)
            return 1
        return 0
    FIXTURE_PATH.write_text(text, encoding="utf-8")
    print(f"wrote {FIXTURE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
