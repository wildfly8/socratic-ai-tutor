"""Speak messages and the only speech a synthesizer accepts (006-voice FR-VOX-4, VOX-I1, VOX-D12; 001 TUT-P1, TUT-D19).

`VerifiedSpeech` is the gateway-side form of `001-tutoring`'s `SpeakableUtterance`. The tutoring service sends a
committed utterance as a `speak` message (contracts/voice-protocol.md); the gateway turns it into `VerifiedSpeech` only
when the SHA-256 of the text equals the verdict's text hash (TUT-P1, S-P1.2), and the synthesis port accepts nothing
else. Korean is spoken only from pre-approved lines, never from generated text (TUT-D19, VOX-D12).
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass, field

ENGLISH = "en-US"
KOREAN = "ko-KR"
SPEAKABLE_VERDICTS = frozenset({"Allow", "Preapproved"})
HANGUL = re.compile("[ᄀ-ᇿ㄰-㆏ꥠ-꥿가-힣ힰ-퟿ﾠ-ￜ]")
_SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")


class UnverifiedSpeech(Exception):
    """A speak message that must not be synthesized."""


@dataclass(frozen=True)
class SpeakMessage:
    """A `speak` message as received on the internal channel from `001-tutoring` (voice-protocol.md)."""

    session_id: str
    event_id: str
    text: str = field(repr=False)  # may greet the child by nickname: never in a log line
    text_hash: str  # the verdict's text hash: lowercase hexadecimal SHA-256 of the UTF-8 text
    policy_version: str
    kind: str  # the verdict kind: Allow or Preapproved


class VerifiedSpeech:
    """A speak message whose text matches its verdict hash. Built only by `VerifiedSpeech.verify`."""

    __slots__ = ("_event_id", "_language", "_text")

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("VerifiedSpeech is built only by VerifiedSpeech.verify(message)")

    @classmethod
    def verify(cls, message: SpeakMessage) -> VerifiedSpeech:
        if message.kind not in SPEAKABLE_VERDICTS:
            raise UnverifiedSpeech(f"a verdict of kind {message.kind!r} is not speakable")
        text = message.text
        if not isinstance(text, str) or not text.strip():
            raise UnverifiedSpeech("nothing to say")
        try:
            digest = hashlib.sha256(text.encode()).hexdigest()  # UTF-8, Python's only default
        except UnicodeEncodeError as exc:
            raise UnverifiedSpeech("the text is not valid Unicode") from exc
        if not isinstance(message.text_hash, str) or not _SHA256_HEX.fullmatch(message.text_hash):
            raise UnverifiedSpeech("the verdict carries no valid text hash")
        if not hmac.compare_digest(message.text_hash.lower(), digest):
            raise UnverifiedSpeech("the text does not match its verdict hash")
        korean = HANGUL.search(text) is not None
        if korean and message.kind != "Preapproved":
            raise UnverifiedSpeech("Korean is spoken only from pre-approved lines")
        speech = object.__new__(cls)
        speech._event_id = message.event_id
        speech._text = text
        speech._language = KOREAN if korean else ENGLISH
        return speech

    @property
    def event_id(self) -> str:
        return self._event_id

    @property
    def text(self) -> str:
        return self._text

    @property
    def language(self) -> str:
        return self._language

    def __repr__(self) -> str:  # never the text: it may hold a child's nickname
        return f"VerifiedSpeech(event_id={self._event_id!r}, language={self._language!r}, chars={len(self._text)})"
