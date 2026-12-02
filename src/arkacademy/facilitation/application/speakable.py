"""The only thing speech accepts: a committed move (specs/011-facilitation FAC-P1, S-P1.1; contracts/ports.md).

`RoomSpeakable` has no public constructor: `RoomSpeakable.from_committed(stored)` is the only way to make one and it takes an event read
back from the store (a `StoredEvent`, so a draft, a canned string or a decision that was never committed cannot be one): a
`MoveCommitted` whose verdict is `Allow` bound to the hash of its exact text, or `Preapproved` for an approved wording of a plan move,
under a policy that was not revoked. The room turn graph's `speak` node can say nothing that was not committed with a valid verdict
whatever a crash left in its checkpoint (the counterexample to induction of FAC-P1). The gateway checks again before it synthesizes
(S-P1.2). Its `repr` never shows the text: an invitation names a child.
"""

from __future__ import annotations

from typing import Any

from arkacademy.facilitation.domain import MoveCommitted

from .stored import StoredEvent


class NotSpeakable(Exception):
    """The event is not something that may be spoken. `code` is a fixed word, never the text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_BUILDING = object()


class RoomSpeakable:
    __slots__ = ("_class_id", "_event_id", "_kind", "_move_id", "_move_ref", "_policy", "_room", "_text", "_text_hash")

    def __init__(self, token: object, committed: StoredEvent) -> None:
        if token is not _BUILDING:
            raise TypeError("a RoomSpeakable is built only by RoomSpeakable.from_committed(stored_event)")
        event = committed.event
        assert isinstance(event, MoveCommitted)  # checked by `from_committed`
        move = event.move
        self._class_id, self._event_id, self._room, self._move_id = committed.class_id, committed.event_id, event.room, move.id
        self._text, self._text_hash, self._policy, self._kind, self._move_ref = (
            move.text, move.verdict.text_hash, move.verdict.policy_version, move.verdict.kind, move.move_ref)

    @classmethod
    def from_committed(cls, committed: StoredEvent, revoked: frozenset[str] = frozenset()) -> RoomSpeakable:
        """The utterance of a committed move. `revoked` are the policy versions `005` has revoked since: speech refuses an event whose
        verdict came under one (stronger than FAC-P1, which holds for a verdict that was valid when it was committed)."""
        if not isinstance(committed, StoredEvent) or not isinstance(committed.event, MoveCommitted):
            raise NotSpeakable("not_a_committed_move")
        move = committed.event.move
        if move.verdict.kind not in ("Allow", "Preapproved"):
            raise NotSpeakable("verdict_kind")
        if move.verdict.kind == "Allow" and move.verdict.text_hash != move.text_hash:
            raise NotSpeakable("verdict_hash")
        if move.verdict.kind == "Preapproved" and move.move_ref is None:
            raise NotSpeakable("not_preapproved")
        if move.verdict.policy_version in revoked:
            raise NotSpeakable("policy_revoked")
        return cls(_BUILDING, committed)

    @property
    def room(self) -> str:
        return self._room

    @property
    def move_id(self) -> str:
        return self._move_id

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
    def verdict_kind(self) -> str:
        return self._kind

    @property
    def move_ref(self) -> str | None:
        return self._move_ref

    def to_message(self) -> dict[str, Any]:
        return {"room": self._room, "move_id": self._move_id, "event_id": self._event_id, "text": self._text,
                "text_hash": self._text_hash, "policy_version": self._policy, "verdict_kind": self._kind, "move_ref": self._move_ref}

    def __repr__(self) -> str:
        return f"<RoomSpeakable room={self._room} move={self._move_id} size={len(self._text)}>"
