"""Speak messages and the only speech a synthesizer accepts (006-voice FR-VOX-4, FR-VOX-9, VOX-I1; 001 TUT-P1).

`VerifiedSpeech` is the gateway-side form of `001-tutoring`'s `SpeakableUtterance`. The tutoring service sends a
committed utterance as a `speak` message (contracts/voice-protocol.md); the gateway turns it into `VerifiedSpeech` only
when the SHA-256 of the text equals the verdict's text hash (TUT-P1, S-P1.2), and the synthesis port accepts nothing
else. The tutor has one voice and speaks English (VOX-D12 withdrawn): the text carries no language, and the gateway does not
judge the words, only that they are the words a person approved.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass, field

SPEAKABLE_VERDICTS = frozenset({"Allow", "Preapproved"})
_SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")


class UnverifiedSpeech(Exception):
    """A speak message that must not be synthesized."""


@dataclass(frozen=True)
class SpeakMessage:
    """A `speak` message as received on the internal channel from `001-tutoring` (voice-protocol.md)."""

    session_id: str
    event_id: str
    text: str = field(repr=False)  # may greet the learner by name: never in a log line
    text_hash: str  # the verdict's text hash: lowercase hexadecimal SHA-256 of the UTF-8 text
    policy_version: str
    kind: str  # the verdict kind: Allow or Preapproved


class VerifiedSpeech:
    """A speak message whose text matches its verdict hash. Built only by `VerifiedSpeech.verify`."""

    __slots__ = ("_event_id", "_text")
    _event_id: str
    _text: str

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
        speech = object.__new__(cls)
        speech._event_id = message.event_id
        speech._text = text
        return speech

    @property
    def event_id(self) -> str:
        return self._event_id

    @property
    def text(self) -> str:
        return self._text

    def __repr__(self) -> str:  # never the text: it may hold a learner's name
        return f"VerifiedSpeech(event_id={self._event_id!r}, chars={len(self._text)})"
