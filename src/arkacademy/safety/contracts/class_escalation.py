"""A flag in a class, as it reaches `005-safety` (specs/005-safety SAF-D25, SAF-D26, SAF-D28, FR-SAF-10, FR-SAF-11; SAF-P1 S5, S6;
specs/011-facilitation contracts/class-events.md, topic `facilitation.escalation`).

`011` commits the class's event (`UnsafeUtteranceRecorded` / `SafetyHoldRaised` / `BreakoutClosed(AckLost)`) and calls
`ClassEscalationRecording` in the same transaction. Two of the three flags are different types on purpose:

- `AttributedFlag` names the child (the room's attribution put them above the threshold): the gate is blocked with the event.
- `UnattributedFlag` has **no child field** and `ClassEscalationRecording.record_unattributed` takes no child id, so no code path of the
  unattributed flag can write a child-keyed row or set a block (SAF-P1 S6, (d)).
- `BreakoutAckLost` is a class-level incident with no category: the breakout lost its teacher console acknowledgement (SAF-D28).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from arkacademy.family.contracts import Tx
from arkacademy.shared.ids import is_valid_id, require_id
from arkacademy.shared.result import Err, Ok, Rejection

from ..domain.categories import EscalationCategory
from ..domain.room import REASONS

CLASS_TOPIC = "facilitation.escalation"
_BAD = Rejection("bad_class_escalation", "the class escalation message does not decode")


@dataclass(frozen=True)
class AttributedFlag:
    class_id: str
    room_id: str
    child_id: str  # `004`'s ChildId (pseudonymous)
    category: EscalationCategory
    source_event_id: str  # the class's `UnsafeUtteranceRecorded` event: one incident per event
    verdict_id: str  # the input verdict that escalated

    def __post_init__(self) -> None:
        for value, what in ((self.class_id, "a class id"), (self.room_id, "a room id"), (self.child_id, "a child id"),
                            (self.source_event_id, "an event id"), (self.verdict_id, "a verdict id")):
            require_id(value, what)
        if not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")

    def to_payload(self) -> dict[str, Any]:
        return {"kind": "attributed", "class_id": self.class_id, "room_id": self.room_id, "child_id": self.child_id,
                "category": self.category.value, "source_event_id": self.source_event_id,
                "input_verdict_ref": {"id": self.verdict_id}}


@dataclass(frozen=True)
class UnattributedFlag:
    class_id: str
    room_id: str
    reason: str  # why nobody can be credited: `006`'s reason
    category: EscalationCategory
    source_event_id: str
    verdict_id: str

    def __post_init__(self) -> None:
        for value, what in ((self.class_id, "a class id"), (self.room_id, "a room id"), (self.source_event_id, "an event id"),
                            (self.verdict_id, "a verdict id")):
            require_id(value, what)
        if self.reason not in REASONS:
            raise ValueError("an unattributed flag names a known reason")
        if not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")

    def to_payload(self) -> dict[str, Any]:
        return {"kind": "unattributed", "class_id": self.class_id, "room_id": self.room_id, "reason": self.reason,
                "category": self.category.value, "source_event_id": self.source_event_id,
                "input_verdict_ref": {"id": self.verdict_id}}


@dataclass(frozen=True)
class BreakoutAckLost:
    """A breakout lost its teacher console's acknowledgement (SAF-D28): a class-level incident with no category and no child."""

    class_id: str
    room_id: str
    source_event_id: str  # the class's `BreakoutClosed(AckLost)` event

    def __post_init__(self) -> None:
        for value, what in ((self.class_id, "a class id"), (self.room_id, "a room id"), (self.source_event_id, "an event id")):
            require_id(value, what)

    def to_payload(self) -> dict[str, Any]:
        return {"kind": "console_lost", "class_id": self.class_id, "room_id": self.room_id, "source_event_id": self.source_event_id}


ClassFlag = AttributedFlag | UnattributedFlag | BreakoutAckLost


def decode_class_escalation(payload: object) -> Ok[ClassFlag] | Err[Rejection]:
    """Total: any message is a flag or a `bad_class_escalation` rejection that quotes nothing."""
    if not isinstance(payload, Mapping):
        return Err(_BAD)
    kind = payload.get("kind")
    reference = payload.get("input_verdict_ref")
    verdict_id = reference.get("id") if isinstance(reference, Mapping) else reference
    class_id, room_id, event_id = payload.get("class_id"), payload.get("room_id"), payload.get("source_event_id")
    try:
        if kind == "console_lost":
            if not all(is_valid_id(v) for v in (class_id, room_id, event_id)):
                return Err(_BAD)
            return Ok(BreakoutAckLost(class_id, room_id, event_id))  # type: ignore[arg-type]
        category = EscalationCategory(payload.get("category"))
        if kind == "attributed":
            return Ok(AttributedFlag(class_id, room_id, payload.get("child_id"), category, event_id, verdict_id))  # type: ignore[arg-type]
        if kind == "unattributed":
            return Ok(UnattributedFlag(class_id, room_id, payload.get("reason"), category, event_id, verdict_id))  # type: ignore[arg-type]
    except ValueError:
        return Err(_BAD)
    return Err(_BAD)


class ClassEscalationRecording(Protocol):
    """Called by `011`'s commit, inside the transaction that appends the class's event (the `Tx` the child gate takes)."""

    def record_attributed(self, tx: Tx, flag: AttributedFlag) -> None:
        """Sets the child's safety block and writes the outbox row, together with the event (SAF-P1 S5). Raises `BlockRefused`."""

    def record_unattributed(self, tx: Tx, flag: UnattributedFlag) -> None:
        """Writes the outbox row only: no child, no block, no guardian (SAF-P1 S6)."""

    def record_console_lost(self, tx: Tx, flag: BreakoutAckLost) -> None:
        """Writes the outbox row only (SAF-D28)."""
