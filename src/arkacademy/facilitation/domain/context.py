"""What a realizer may be given: `room_context(s, room, kind, refs)` (specs/011-facilitation FAC-I5 S1, S2).

The context of a move is a function of the move's kind and its references and of nothing else: the plan items and the nicknames
the references name, the text of the utterances they name, the phase's position and the kinds (never the words) of the room's last
four moves. It reads no ledger, no evidence record, no hint level and no other child's word (FAC-I5, FAC-D6: a 45-minute class costs
the same per turn as the first minute). `decide(CommitMove)` recomputes its digest and compares it with the move's.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from arkacademy.shared.childdata import Nickname, RedactedText

from .plan import PhaseKind
from .state import ClassSession
from .values import MoveKind, NicknameRef, OwnUtterance, PlanItem, Ref


@dataclass(frozen=True)
class ContextView:
    """The whole of what a realizer receives for one move. The children's words and names are child data (their `repr` hides them)."""

    room: str
    kind: MoveKind
    phase_id: str
    phase_kind: PhaseKind
    position: int
    items: tuple[str, ...]
    nicknames: tuple[Nickname, ...] = field(repr=False)
    utterances: tuple[RedactedText, ...] = field(repr=False)
    recent: tuple[MoveKind, ...]

    def digest(self) -> str:
        return context_digest(self)


def room_context(s: ClassSession, room: str, kind: MoveKind, refs: tuple[Ref, ...]) -> ContextView:
    """The context of a move of `kind` in `room` that declares `refs`. References that name nobody the state knows are left out."""
    phase = s.phase
    r = s.rooms[room]
    nicknames: list[Nickname] = []
    utterances: list[RedactedText] = []
    items: list[str] = []
    for ref in refs:
        if isinstance(ref, PlanItem):
            items.append(ref.item_id)
        elif isinstance(ref, NicknameRef):
            member = s.participants.get(ref.participant)
            if member is not None:
                nicknames.append(member.nickname)
        elif isinstance(ref, OwnUtterance):
            heard = s.heard.get(ref.utterance)
            if heard is not None and heard.text is not None:
                utterances.append(heard.text)
    return ContextView(room, kind, phase.phase_id, phase.kind, s.cursor, tuple(items), tuple(nicknames), tuple(utterances),
                       r.recent[-4:])


def context_digest(view: ContextView) -> str:
    body = {
        "room": view.room, "kind": view.kind.value, "phase": view.phase_id, "phase_kind": view.phase_kind.value,
        "position": view.position, "items": list(view.items), "nicknames": [n.reveal() for n in view.nicknames],
        "utterances": [u.reveal() for u in view.utterances], "recent": [k.value for k in view.recent],
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
