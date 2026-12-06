"""The wire fixtures that the Python gateway and the TypeScript talk screen are both tested against (006-voice T035, T103).

The talk screen (`web/`) speaks contracts/voice-protocol.md from the client's side: it encodes `hello`, `talk_button`, `text` and
`stop`, decodes `state`, `caption` and `closed`, and sends and receives 16 kHz mono PCM16 little-endian audio (the `display` message of the
earlier design is gone). Two codecs in two languages agree only if they are tested against the same bytes, so this module derives the
bytes from the Python codecs (`socratic_ai_tutor.voice.application.protocol` and `gateway`) and writes them to
`tests/fixtures/voice/web_protocol.json`:

    python -m tests.integration.voice.web_protocol_fixtures          # rewrite the file
    python -m tests.integration.voice.web_protocol_fixtures --check  # exit 1 when the file is out of date

`test_web_protocol_fixtures.py` fails when the committed file differs from what this module builds (so a change to the
Python codecs forces the fixtures, and with them the TypeScript tests, to move), and `web/tests/protocol/*.test.ts` reads
the file. Every value is synthetic: tokens, ids and texts are invented, no audio is a voice, nothing is a learner's.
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
    """What a client must make of one text frame from the gateway, derived from the Python codec's own rules.

    The gateway's codec encodes `state`, `caption` and `closed` (`encode_tablet`) and decodes client messages, so the oracle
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
    if kind == "caption":
        speaker, caption_id, words = body.get("speaker"), body.get("id"), body.get("text")
        if not (isinstance(speaker, str) and speaker in codec._SPEAKERS):
            return None, "invalid_field"
        if not (isinstance(caption_id, str) and codec._ID.fullmatch(caption_id)):
            return None, "invalid_field"
        if not (isinstance(words, str) and 0 < len(words) <= codec.MAX_TEXT_CHARS):
            return None, "invalid_field"
        if speaker == "learner":  # a learner's caption says how the words came: spoken or typed
            modality = body.get("modality")
            if modality not in ("voice", "typed"):
                return None, "invalid_field"
        elif "modality" in body:  # the tutor's says nothing
            return None, "invalid_field"
        else:
            modality = None
        return {"type": "caption", "speaker": speaker, "id": caption_id, "text": words, "modality": modality}, None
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
    for name, speaker, caption_id, words, modality in (
        ("caption_tutor", "tutor", "event-1", "What would count as a counterexample?", None),
        ("caption_learner_spoken", "learner", "utt-1", "I think the conclusion does not follow.", "voice"),
        ("caption_learner_typed", "learner", "utt-2", "Both premises are true, so it must be valid.", "typed"),
        ("caption_with_quotes_a_backslash_and_a_newline", "tutor", "a.b_c-D9:1", 'You said "no"\\ and then\nstopped.', None),
        ("caption_with_accents_and_an_emoji", "learner", "x" * 100, "caf\u00e9 naïve \u2615 \U0001F600", "typed"),
        ("caption_of_one_character", "tutor", "e", "?", None),
        ("caption_of_2000_characters", "tutor", "event-2000", "x" * codec.MAX_TEXT_CHARS, None),
    ):
        text = codec.encode_tablet(codec.CaptionMessage(speaker, caption_id, words, modality))
        valid.append(_valid(name, text=text, note="the exact text of encode_tablet"))
    for reason in ("ended", "error", "fenced"):
        text = codec.encode_tablet(codec.ClosedMessage(reason))
        valid.append(_valid(f"closed_{reason}", text=text, note="the exact text of encode_tablet"))
    valid += [
        _valid("state_with_spaces", text='{ "type" : "state" , "state" : "listening" }'),
        _valid("state_with_a_unicode_escape_in_the_type", text='{"type":"stat\\u0065","state":"thinking"}'),
        _valid("state_with_an_extra_field", text='{"type":"state","state":"speaking","extra":{"a":[1,2,{"b":null}]}}',
               note="unknown fields are ignored"),
        _valid("caption_with_an_extra_field", text='{"type":"caption","speaker":"tutor","id":"e-9","text":"Go on.","extra":[1,{"a":null}]}'),
        _valid("caption_with_the_fields_in_another_order", text='{"text":"Go on.","modality":"voice","id":"u-9","speaker":"learner","type":"caption"}'),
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
        _invalid("the_display_message_of_the_earlier_design", text='{"type":"display","picture_asset_id":null}',
                 note="pictures are gone: a screen that receives one treats it as a protocol error"),
        _invalid("the_languages_message_of_the_earlier_design", text='{"type":"languages_detected","languages":["en"]}'),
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
        _invalid("a_caption_without_a_speaker", text='{"type":"caption","id":"e-1","text":"Go on."}'),
        _invalid("a_caption_of_another_speaker", text='{"type":"caption","speaker":"narrator","id":"e-1","text":"Go on."}'),
        _invalid("the_speaker_is_case_sensitive", text='{"type":"caption","speaker":"Tutor","id":"e-1","text":"Go on."}'),
        _invalid("a_speaker_that_is_a_number", text='{"type":"caption","speaker":1,"id":"e-1","text":"Go on."}'),
        _invalid("a_caption_without_an_id", text='{"type":"caption","speaker":"tutor","text":"Go on."}'),
        _invalid("an_id_with_a_space", text='{"type":"caption","speaker":"tutor","id":"a b","text":"Go on."}'),
        _invalid("an_empty_id", text='{"type":"caption","speaker":"tutor","id":"","text":"Go on."}'),
        _invalid("an_id_with_a_slash", text='{"type":"caption","speaker":"tutor","id":"a/b","text":"Go on."}'),
        _invalid("an_id_with_a_non_ascii_letter", text='{"type":"caption","speaker":"tutor","id":"caf\u00e9","text":"Go on."}'),
        _invalid("an_id_with_a_trailing_newline", text='{"type":"caption","speaker":"tutor","id":"a\\n","text":"Go on."}'),
        _invalid("an_id_of_101_characters", text=json.dumps({"type": "caption", "speaker": "tutor", "id": "x" * 101, "text": "Go on."})),
        _invalid("an_id_that_is_a_number", text='{"type":"caption","speaker":"tutor","id":5,"text":"Go on."}'),
        _invalid("a_caption_without_text", text='{"type":"caption","speaker":"tutor","id":"e-1"}'),
        _invalid("a_caption_with_empty_text", text='{"type":"caption","speaker":"tutor","id":"e-1","text":""}'),
        _invalid("a_caption_whose_text_is_a_number", text='{"type":"caption","speaker":"tutor","id":"e-1","text":7}'),
        _invalid("a_caption_whose_text_is_null", text='{"type":"caption","speaker":"tutor","id":"e-1","text":null}'),
        _invalid("a_caption_of_2001_characters", text=json.dumps({"type": "caption", "speaker": "tutor", "id": "e-1", "text": "x" * (codec.MAX_TEXT_CHARS + 1)})),
        _invalid("a_learner_caption_without_a_modality", text='{"type":"caption","speaker":"learner","id":"u-1","text":"Go on."}'),
        _invalid("a_learner_caption_with_a_null_modality", text='{"type":"caption","speaker":"learner","id":"u-1","text":"Go on.","modality":null}'),
        _invalid("a_learner_caption_of_a_control", text='{"type":"caption","speaker":"learner","id":"u-1","text":"Go on.","modality":"control"}'),
        _invalid("the_modality_is_case_sensitive", text='{"type":"caption","speaker":"learner","id":"u-1","text":"Go on.","modality":"Voice"}'),
        _invalid("a_tutor_caption_with_a_modality", text='{"type":"caption","speaker":"tutor","id":"e-1","text":"Go on.","modality":"voice"}'),
        _invalid("a_tutor_caption_with_a_null_modality", text='{"type":"caption","speaker":"tutor","id":"e-1","text":"Go on.","modality":null}'),
    ]
    return {"valid": valid, "invalid": invalid}


def tablet_to_gateway() -> list[dict[str, Any]]:
    """What the client sends, as the text the TypeScript encoder must produce; the Python decoder must accept it."""
    frames: list[dict[str, Any]] = []

    def hello(name: str, token: str, connection_id: str) -> None:
        text = json.dumps({"type": "hello", "session_token": token, "connection_id": connection_id}, ensure_ascii=False, separators=(",", ":"))
        decoded = codec.decode_tablet(text)
        assert isinstance(decoded, codec.Hello) and decoded.session_token == token and decoded.connection_id == connection_id
        frames.append({"name": name, "kind": "hello", "session_token": token, "connection_id": connection_id, "text": text})

    ids = Uuid7Generator(now_ms=lambda: 1_764_000_000_000, random_bytes=lambda n: bytes((index * 37 + 11) % 256 for index in range(n)))
    hello("hello", "synthetic-token-1", ids.new())
    hello("hello_with_quotes_and_a_backslash", 'syn"thetic\\token', ids.new())
    hello("hello_with_accents_and_an_emoji", "t\u00f6ken-\U0001F600-1", ids.new())
    hello("hello_with_control_characters", "a\tb\nc\u0001d", ids.new())
    hello("hello_with_a_token_of_2048_characters", "t" * codec.MAX_TOKEN_CHARS, ids.new())
    hello("hello_with_a_connection_id_of_100_characters", "synthetic-token-2", "c" * 100)
    for down in (True, False):
        state = "down" if down else "up"
        text = json.dumps({"type": "talk_button", "state": state}, separators=(",", ":"))
        decoded = codec.decode_tablet(text)
        assert isinstance(decoded, codec.TalkButton) and decoded.down is down
        frames.append({"name": f"talk_button_{state}", "kind": "talk_button", "down": down, "text": text})

    def typed(name: str, value: str, pasted: bool) -> None:
        text = json.dumps({"type": "text", "text": value, "pasted": pasted}, ensure_ascii=False, separators=(",", ":"))
        assert codec.decode_tablet(text) == codec.TextMessage(value, pasted)
        frames.append({"name": name, "kind": "text", "value": value, "pasted": pasted, "text": text})

    typed("text", "I think the second premise is false.", False)
    typed("text_pasted", "copied from my notes", True)
    typed("text_with_quotes_a_backslash_and_a_newline", 'she said "no"\\ and\nthen left', False)
    typed("text_with_accents_and_an_emoji", "caf\u00e9 na\u00efve \u2615 \U0001F600", False)
    typed("text_with_spaces_at_both_ends", "  keep my spaces  ", False)
    typed("text_with_control_characters", "a\tb\u0001c", True)
    typed("text_of_one_character", "?", False)
    typed("text_of_2000_characters", "x" * codec.MAX_TEXT_CHARS, False)
    typed("text_of_2000_emoji", "\U0001F600" * codec.MAX_TEXT_CHARS, False)  # 4000 UTF-16 units, 2000 characters: the gateway counts characters
    stop = '{"type":"stop"}'
    assert codec.decode_tablet(stop) == codec.StopMessage()
    frames.append({"name": "stop", "kind": "stop", "text": stop})
    return frames


def tablet_hello_refusals() -> list[dict[str, Any]]:
    """Inputs that the client's encoder must refuse because the gateway would close the connection."""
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


def tablet_text_refusals() -> list[dict[str, Any]]:
    """Typed messages that the client's encoder must refuse to send, because the gateway would close the connection: it never sends
    one (a blank message is not a message, and the screen holds the bound)."""
    cases = [
        ("an_empty_text", ""),
        ("a_text_of_spaces", "   "),
        ("a_text_of_a_newline_and_a_tab", "\n\t"),
        ("a_text_of_an_ideographic_space", "\u3000"),
        ("a_text_of_a_no_break_space_and_an_em_space", "\u00a0\u2003"),
        ("a_text_of_a_file_separator", "\u001c"),  # Python's `str.strip()` removes U+001C to U+001F and U+0085; JavaScript's `trim()` does not
        ("a_text_of_a_unit_separator_and_a_next_line", "\u001f\u0085"),
        ("a_text_with_a_lone_surrogate", "a\ud800b"),  # it cannot be written as UTF-8
        ("a_text_with_a_lone_low_surrogate", "\udc00"),
        ("a_text_of_2001_characters", "x" * (codec.MAX_TEXT_CHARS + 1)),
        ("a_text_of_2001_emoji", "\U0001F600" * (codec.MAX_TEXT_CHARS + 1)),
    ]
    refusals = []
    for name, value in cases:
        text = json.dumps({"type": "text", "text": value, "pasted": False}, ensure_ascii=False, separators=(",", ":"))
        try:
            codec.decode_tablet(text)
        except codec.ProtocolError:
            pass
        else:  # pragma: no cover - the fixture would be wrong
            raise AssertionError(f"{name} is accepted by the Python decoder")
        refusals.append({"name": name, "value": value, "pasted": False})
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
            "max_text_chars": codec.MAX_TEXT_CHARS,
        },
        "gateway_to_tablet": gateway_to_tablet(),
        "tablet_to_gateway": tablet_to_gateway(),
        "tablet_hello_refusals": tablet_hello_refusals(),
        "tablet_text_refusals": tablet_text_refusals(),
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
