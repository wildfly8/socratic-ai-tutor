"""The wire codecs of contracts/voice-protocol.md (006-voice, VOX-2026-11-28 b; the protocol of 2026-12-03, VOX-D24).

Control messages are JSON objects in text frames, audio is in binary frames. The decoders are total: every input yields
a message or a `ProtocolError`, whose text is one of a few fixed phrases and never quotes the input (a frame may hold a
bearer token or a learner's words). Strings and lists are bounded so that a frame cannot make the gateway allocate at will.
The client says `hello`, `talk_button`, `text` and `stop`; the gateway says `state`, `caption` and `closed`; the product has
no pictures, so there is no `display` message, and it speaks English, so a contribution names no language.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..domain.connection import Modality, Transcript
from ..domain.recognition import keyterms_of
from ..domain.speech import SpeakMessage

MAX_FRAME_CHARS = 65_536
MAX_TEXT_CHARS = 2000
MAX_TOKEN_CHARS = 2048
MAX_EPOCH = 2**31 - 1
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
_SPEAKERS = frozenset({"tutor", "learner"})
_STATES = frozenset({"listening", "thinking", "speaking"})
_CLOSE_REASONS = frozenset({"fenced", "ended", "error"})


class ProtocolError(Exception):
    """A frame that is not a message of the contract. The text is a fixed phrase, never the input."""


# --- messages --------------------------------------------------------------------------------------------------------


def _check_id(value: object, what: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{what} is a short identifier")
    return value


def _check_epoch(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_EPOCH:
        raise ValueError("an epoch is a non-negative integer")
    return value


@dataclass(frozen=True)
class Hello:  # tablet -> gateway
    session_token: str = field(repr=False)  # a bearer token: never in a log line
    connection_id: str


@dataclass(frozen=True)
class TalkButton:  # tablet -> gateway
    down: bool


@dataclass(frozen=True)
class StateMessage:  # gateway -> tablet
    state: str

    def __post_init__(self) -> None:
        if self.state not in _STATES:
            raise ValueError("a state is listening, thinking or speaking")


@dataclass(frozen=True)
class TextMessage:  # client -> gateway: one typed message, not keystrokes
    text: str = field(repr=False)  # the learner's words: never in a log line
    pasted: bool  # some of it was pasted: `001` reads it at band Low (TUT-D7)


@dataclass(frozen=True)
class StopMessage:  # client -> gateway: the Stop control
    pass


@dataclass(frozen=True)
class CaptionMessage:  # gateway -> client: the text of a tutor utterance or of a learner's contribution, for the learner's own screen
    speaker: str  # tutor or learner
    caption_id: str  # the tutor's event id, or the learner's utterance id
    text: str = field(repr=False)
    modality: str | None  # a learner's caption says voice or typed; a tutor's says nothing

    def __post_init__(self) -> None:
        if self.speaker not in _SPEAKERS:
            raise ValueError("a caption speaker is tutor or learner")
        _check_id(self.caption_id, "a caption id")
        if not isinstance(self.text, str) or not self.text or len(self.text) > MAX_TEXT_CHARS:
            raise ValueError(f"a caption has text of at most {MAX_TEXT_CHARS} characters")
        if self.modality not in (("voice", "typed") if self.speaker == "learner" else (None,)):
            raise ValueError("a learner's caption says voice or typed, a tutor's says nothing")


@dataclass(frozen=True)
class ClosedMessage:  # gateway -> tablet
    reason: str

    def __post_init__(self) -> None:
        if self.reason not in _CLOSE_REASONS:
            raise ValueError("a close reason is fenced, ended or error")


@dataclass(frozen=True)
class ConnectionOpened:  # gateway -> tutoring
    session_id: str
    connection_id: str

    def __post_init__(self) -> None:
        _check_id(self.session_id, "a session id")
        _check_id(self.connection_id, "a connection id")


@dataclass(frozen=True)
class TranscriptFinal:  # gateway -> tutoring
    session_id: str
    connection_id: str
    epoch: int
    utterance_id: str
    transcript: Transcript

    def __post_init__(self) -> None:
        _check_id(self.session_id, "a session id")
        _check_id(self.connection_id, "a connection id")
        _check_id(self.utterance_id, "an utterance id")
        _check_epoch(self.epoch)


@dataclass(frozen=True)
class ConnectionClosed:  # gateway -> tutoring
    session_id: str
    connection_id: str
    reason: str

    def __post_init__(self) -> None:
        _check_id(self.session_id, "a session id")
        _check_id(self.connection_id, "a connection id")
        if self.reason not in _CLOSE_REASONS:
            raise ValueError("a close reason is fenced, ended or error")


@dataclass(frozen=True)
class Opened:  # tutoring -> gateway
    connection_id: str
    epoch: int


@dataclass(frozen=True)
class Ack:  # tutoring -> gateway
    utterance_id: str


@dataclass(frozen=True)
class Speak:  # tutoring -> gateway
    message: SpeakMessage


@dataclass(frozen=True)
class Keyterms:  # tutoring -> gateway
    session_id: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class Fence:  # tutoring -> gateway
    session_id: str
    epoch: int


TabletInbound = Hello | TalkButton | TextMessage | StopMessage
TabletOutbound = StateMessage | CaptionMessage | ClosedMessage
TutoringInbound = Opened | Ack | Speak | Keyterms | Fence
TutoringOutbound = ConnectionOpened | TranscriptFinal | ConnectionClosed


# --- decoding --------------------------------------------------------------------------------------------------------


def _reject_constant(_name: str) -> Any:
    raise ProtocolError("the frame is not JSON")  # NaN and Infinity are not JSON


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ProtocolError("the frame repeats a field")
    return dict(pairs)


def _parse(raw: object) -> tuple[str, dict[str, Any]]:
    if not isinstance(raw, str):
        raise ProtocolError("the frame is not text")
    if len(raw) > MAX_FRAME_CHARS:
        raise ProtocolError("the frame is too large")
    try:
        value = json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_no_duplicates)
    except ProtocolError:
        raise
    except RecursionError:
        raise ProtocolError("the frame is not a JSON object") from None
    except ValueError:
        raise ProtocolError("the frame is not JSON") from None
    if not isinstance(value, dict):
        raise ProtocolError("the frame is not a JSON object")
    kind = value.get("type")
    if not isinstance(kind, str):
        raise ProtocolError("the message has no type")
    return kind, value


def _field(body: dict[str, Any], name: str, valid: Callable[[object], Any]) -> Any:
    try:
        return valid(body.get(name))
    except (ValueError, TypeError):
        raise ProtocolError(f"invalid field: {name}") from None


def _identifier(value: object) -> str:
    return _check_id(value, "")


def _bounded(limit: int) -> Callable[[object], str]:
    def check(value: object) -> str:
        if not isinstance(value, str) or not value or len(value) > limit:
            raise ValueError  # `_field` turns every failure into "invalid field: <name>"
        return value

    return check


def _bounded_text(limit: int) -> Callable[[object], str]:
    def check(value: object) -> str:
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError
        return value

    return check


def _typed_text(value: object) -> str:
    """A typed message: some text that is not only white space, in at most 2000 characters, that can be written as UTF-8."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT_CHARS:
        raise ValueError
    value.encode("utf-8")  # a lone surrogate could never be sent on to `001`: it would jam the connection's own deliveries
    return value


def _boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError
    return value


def _one_of(*allowed: str) -> Callable[[object], str]:
    def check(value: object) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise ValueError
        return value

    return check


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError
    return value


def decode_tablet(raw: str) -> TabletInbound:
    kind, body = _parse(raw)
    if kind == "hello":
        return Hello(
            _field(body, "session_token", _bounded(MAX_TOKEN_CHARS)), _field(body, "connection_id", _identifier)
        )
    if kind == "talk_button":
        return TalkButton(down=_field(body, "state", _one_of("down", "up")) == "down")
    if kind == "text":
        return TextMessage(_field(body, "text", _typed_text), _field(body, "pasted", _boolean))
    if kind == "stop":
        return StopMessage()
    raise ProtocolError("unknown message type")


def decode_tutoring(raw: str) -> TutoringInbound:
    kind, body = _parse(raw)
    if kind == "opened":
        return Opened(_field(body, "connection_id", _identifier), _field(body, "epoch", _check_epoch))
    if kind == "ack":
        return Ack(_field(body, "utterance_id", _identifier))
    if kind == "speak":
        verdict = _field(body, "verdict", _object)
        return Speak(
            SpeakMessage(
                session_id=_field(body, "session_id", _identifier),
                event_id=_field(body, "event_id", _identifier),
                text=_field(body, "text", _bounded_text(MAX_TEXT_CHARS)),
                text_hash=_field(verdict, "text_hash", _bounded(128)),
                policy_version=_field(verdict, "policy_version", _identifier),
                kind=_field(verdict, "kind", _bounded(32)),
            )
        )
    if kind == "keyterms":
        return Keyterms(_field(body, "session_id", _identifier), _field(body, "terms", lambda v: keyterms_of(_list(v))))
    if kind == "fence":
        return Fence(_field(body, "session_id", _identifier), _field(body, "epoch", _check_epoch))
    raise ProtocolError("unknown message type")


def _list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError
    return value


# --- encoding --------------------------------------------------------------------------------------------------------


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def encode_tablet(message: TabletOutbound) -> str:
    if isinstance(message, StateMessage):
        return _dump({"type": "state", "state": message.state})
    if isinstance(message, CaptionMessage):
        caption: dict[str, Any] = {"type": "caption", "speaker": message.speaker, "id": message.caption_id, "text": message.text}
        if message.modality is not None:
            caption["modality"] = message.modality
        return _dump(caption)
    return _dump({"type": "closed", "reason": message.reason})


def encode_tutoring(message: TutoringOutbound) -> str:
    if isinstance(message, ConnectionOpened):
        return _dump({"type": "connection_opened", "session_id": message.session_id, "connection_id": message.connection_id})
    if isinstance(message, ConnectionClosed):
        return _dump({
            "type": "connection_closed", "session_id": message.session_id,
            "connection_id": message.connection_id, "reason": message.reason,
        })
    transcript = message.transcript
    body: dict[str, Any] = {
        "type": "transcript_final",
        "session_id": message.session_id,
        "connection_id": message.connection_id,
        "epoch": message.epoch,
        "utterance_id": message.utterance_id,
        "modality": transcript.modality.value,
        "text": transcript.text,
    }
    if transcript.modality is Modality.VOICE:
        body["hypotheses"] = [{"text": text, "confidence": confidence} for text, confidence in transcript.hypotheses]
        body["asr_confidence"] = transcript.asr_confidence
    elif transcript.modality is Modality.TYPED:
        body["pasted"] = transcript.pasted
    else:
        body["control"] = transcript.control
    body["at"] = transcript.at
    return _dump(body)
