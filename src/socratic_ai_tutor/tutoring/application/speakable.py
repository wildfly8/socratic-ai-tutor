"""The only thing speech accepts: a committed utterance (specs/001-tutoring TUT-P1, S-P1.1, TUT-D5; contracts/ports.md).

`SpeakableUtterance` has no public constructor. `SpeakableUtterance.from_committed(stored)` is the only way to make one, and it takes
an event read back from the store (a `StoredEvent`, so a draft, a canned string or a decision that was never committed cannot be
one): a `MoveCommitted` whose verdict was `Allow` or `Preapproved`, bound to the hash of its exact text, under a guard policy that
was not revoked. The turn graph's `speak` node can therefore say nothing that was not committed with a valid verdict, whatever
a crash left in its checkpoint (the counterexample to induction of TUT-P1). The voice gateway checks the hash again before it
synthesizes (S-P1.2); an utterance converts to the gateway's `speak` message with `to_message`.

Its `repr` never shows the text: a tutor line may greet the learner by name.
"""

from __future__ import annotations

from typing import Any

from socratic_ai_tutor.tutoring.domain import MoveCommitted
from socratic_ai_tutor.tutoring.domain.values import SPEAKABLE_KINDS, text_hash

from .stored import StoredEvent


class NotSpeakable(Exception):
    """The event is not something that may be spoken. `code` is a fixed word, never the text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_BUILDING = object()


class SpeakableUtterance:
    __slots__ = ("_event_id", "_kind", "_policy_version", "_session_id", "_text", "_text_hash")

    def __init__(self, token: object, committed: StoredEvent) -> None:
        if token is not _BUILDING:
            raise TypeError("a SpeakableUtterance is built only by SpeakableUtterance.from_committed(stored_event)")
        event = committed.event
        assert isinstance(event, MoveCommitted)  # checked by `from_committed`
        self._session_id, self._event_id, self._text = committed.session_id, committed.event_id, event.text
        self._text_hash, self._policy_version, self._kind = event.verdict.text_hash, event.verdict.policy_version, event.verdict.kind

    @classmethod
    def from_committed(cls, committed: StoredEvent, revoked: frozenset[str] = frozenset()) -> SpeakableUtterance:
        """The utterance of a committed move. `revoked` are the guard policy versions `005-safety` has revoked since: speech refuses an
        event whose verdict came under one (stronger than TUT-P1, which holds for a verdict that was valid when it was committed)."""
        if not isinstance(committed, StoredEvent) or not isinstance(committed.event, MoveCommitted):
            raise NotSpeakable("not_a_committed_move")
        verdict = committed.event.verdict
        if verdict.kind not in SPEAKABLE_KINDS:
            raise NotSpeakable("verdict_kind")
        if verdict.text_hash != text_hash(committed.event.text):
            raise NotSpeakable("verdict_hash")
        if verdict.policy_version in revoked:
            raise NotSpeakable("policy_revoked")
        return cls(_BUILDING, committed)

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def event_id(self) -> str:
        return self._event_id

    @property
    def text(self) -> str:
        return self._text

    @property
    def text_hash(self) -> str:
        return self._text_hash

    @property
    def policy_version(self) -> str:
        return self._policy_version

    @property
    def kind(self) -> str:
        return self._kind

    def to_message(self) -> dict[str, Any]:
        """The `speak` message of `006-voice` (contracts/voice-protocol.md): the text and the verdict that clears it."""
        return {
            "session_id": self._session_id,
            "event_id": self._event_id,
            "text": self._text,
            "verdict": {"text_hash": self._text_hash, "policy_version": self._policy_version, "kind": self._kind},
        }

    def __repr__(self) -> str:
        return f"SpeakableUtterance(event_id={self._event_id!r}, chars={len(self._text)})"
