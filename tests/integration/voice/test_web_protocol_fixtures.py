"""The talk screen and the gateway are tested against the same bytes (006-voice T035).

`tests/fixtures/voice/web_protocol.json` is built from the Python codecs by `web_protocol_fixtures.py`; the TypeScript tests
(`web/tests/protocol`) read it. This file keeps the two honest: the committed file must be what the codecs build today, and
what it says must hold of the real gateway, whose behaviour (not only its formulas) is checked here.
"""

from __future__ import annotations

import asyncio
import json
import struct

import pytest

from socratic_ai_tutor.voice.application import protocol as codec
from socratic_ai_tutor.voice.application.gateway import FRAME_BYTES, MAX_AUDIO_FRAME_BYTES, Phase
from tests.integration.voice import web_protocol_fixtures as builder
from tests.integration.voice.gateway_rig import make_rig

LOADED = json.loads(builder.FIXTURE_PATH.read_text(encoding="utf-8"))


def test_the_committed_fixtures_are_what_the_python_codecs_build_today() -> None:
    assert builder.FIXTURE_PATH.read_text(encoding="utf-8") == builder.render(), (
        "run `python -m tests.integration.voice.web_protocol_fixtures` and commit the file; the TypeScript tests read it"
    )


def test_the_fixture_file_is_plain_ascii_so_that_no_invisible_character_hides_in_it() -> None:
    text = builder.FIXTURE_PATH.read_text(encoding="utf-8")
    assert text.isascii()


def test_every_valid_frame_of_the_gateway_is_accepted_by_the_python_oracle_as_the_fixture_says() -> None:
    frames = LOADED["gateway_to_tablet"]["valid"]
    assert len(frames) >= 15
    for frame in frames:
        message, error = builder.judge_gateway_frame(builder.expand(frame))
        assert (message, error) == (frame["message"], None), frame["name"]


def test_every_invalid_frame_of_the_gateway_is_refused_by_the_python_oracle_with_the_fixture_s_code() -> None:
    frames = LOADED["gateway_to_tablet"]["invalid"]
    assert len(frames) >= 35
    for frame in frames:
        message, error = builder.judge_gateway_frame(builder.expand(frame))
        assert (message, error) == (None, frame["error"]), frame["name"]


def test_the_exact_texts_are_what_the_gateways_encoder_writes() -> None:
    for frame in LOADED["gateway_to_tablet"]["valid"]:
        if frame.get("note") != "the exact text of encode_tablet":
            continue
        message = frame["message"]
        if message["type"] == "state":
            built = codec.StateMessage(message["state"])
        elif message["type"] == "display":
            built = codec.DisplayMessage(message["picture_asset_id"])
        else:
            built = codec.ClosedMessage(message["reason"])
        assert codec.encode_tablet(built) == frame["text"], frame["name"]


def test_every_message_the_tablet_sends_is_decoded_by_the_gateway_into_what_the_fixture_says() -> None:
    for frame in LOADED["tablet_to_gateway"]:
        decoded = codec.decode_tablet(frame["text"])
        if frame["kind"] == "hello":
            assert decoded == codec.Hello(frame["session_token"], frame["connection_id"]), frame["name"]
        else:
            assert decoded == codec.TalkButton(down=frame["down"]), frame["name"]


def test_every_hello_the_tablet_must_refuse_to_send_is_refused_by_the_gateway() -> None:
    refusals = LOADED["tablet_hello_refusals"]
    assert len(refusals) >= 6
    for refusal in refusals:
        token = refusal["session_token_char"] * refusal["session_token_chars"]
        text = json.dumps({"type": "hello", "session_token": token, "connection_id": refusal["connection_id"]}, separators=(",", ":"))
        with pytest.raises(codec.ProtocolError):
            codec.decode_tablet(text)


def test_pcm16_is_packed_little_endian_as_the_fixture_says() -> None:
    for vector in LOADED["pcm16"]["vectors"]:
        samples = vector["samples"]
        assert struct.pack(f"<{len(samples)}h", *samples).hex() == vector["hex"], vector["name"]
        assert list(struct.unpack(f"<{len(samples)}h", bytes.fromhex(vector["hex"]))) == samples


def test_the_float_conversion_table_follows_its_rule_and_stays_inside_pcm16() -> None:
    pairs = LOADED["pcm16"]["float_to_int16"]
    assert len(pairs) >= 20
    for pair in pairs:
        assert builder._pcm16_of_float(pair["float"]) == pair["int16"]
        assert -32768 <= pair["int16"] <= 32767
        assert struct.unpack("<f", struct.pack("<f", pair["float"]))[0] == pair["float"]  # exact in float32: both languages start from one number


def test_the_constants_of_the_fixture_are_the_gateways_own() -> None:
    constants = LOADED["constants"]
    assert constants == {
        "sample_rate": 16_000,
        "frame_unit_bytes": FRAME_BYTES,
        "max_audio_frame_bytes": MAX_AUDIO_FRAME_BYTES,
        "max_frame_chars": codec.MAX_FRAME_CHARS,
        "max_token_chars": codec.MAX_TOKEN_CHARS,
    }
    assert FRAME_BYTES == 320 and MAX_AUDIO_FRAME_BYTES == 32_000


@pytest.mark.parametrize("verdict", LOADED["audio_frames"]["verdicts"], ids=lambda v: f"{v['bytes']}-bytes")
def test_the_real_gateway_accepts_exactly_the_audio_frame_sizes_the_fixture_lists(verdict: dict) -> None:
    """Not a formula: a frame of this size is pushed into a real hub, and the connection either goes on or is closed."""

    async def scenario() -> tuple[Phase, int]:
        rig = make_rig()
        connection, _socket = await rig.open_tablet()
        assert connection.phase is Phase.OPEN
        if verdict["bytes"] == 0:
            await connection.on_binary(b"")
        else:
            await connection.on_binary(bytes(verdict["bytes"]))
        return connection.phase, rig.hub.protocol_errors

    phase, errors = asyncio.run(scenario())
    assert (phase is Phase.OPEN, errors == 0) == (verdict["accepted"], verdict["accepted"])
