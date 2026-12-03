"""The escalation: `001-tutoring`'s unsafe response, as it reaches `005-safety` (specs/005-safety FR-SAF-6, SAF-P1;
specs/001-tutoring contracts/session-events.md, topic `tutoring.safety`).

When `001` records `ResponseRecorded(Unsafe)` it commits, in one transaction (FAM-D3, TUT-D13): the event, the child gate's
safety block, and an outbox row with this payload. `EscalationRecording.record` is the part of that transaction that
belongs to this context: the block and the row, written in the caller's transaction, never in a later one (SAF-P1 S1, S4).
The consumer of the topic opens one incident per `event_id`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.shared.ids import is_valid_id, require_id
from socratic_ai_tutor.shared.result import Err, Ok, Rejection

from ..domain.categories import EscalationCategory

TOPIC = "tutoring.safety"
_BAD = Rejection("bad_escalation", "the escalation message does not decode")


@dataclass(frozen=True)
class Escalation:
    session_id: str
    learner_id: str  # `004-family`'s ChildId (pseudonymous)
    event_id: str  # the `ResponseRecorded(Unsafe)` event: one incident per event
    verdict_id: str  # the input verdict that escalated
    category: EscalationCategory

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")
        require_id(self.learner_id, "a learner id")
        require_id(self.event_id, "an event id")
        require_id(self.verdict_id, "a verdict id")
        if not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")

    def to_payload(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id, "learner_id": self.learner_id, "event_id": self.event_id,
            "input_verdict_ref": {"id": self.verdict_id}, "category": self.category.value,
        }


def decode_escalation(payload: object) -> Ok[Escalation] | Err[Rejection]:
    """Total: any message is an escalation or a `bad_escalation` rejection that quotes nothing."""
    if not isinstance(payload, Mapping):
        return Err(_BAD)
    reference = payload.get("input_verdict_ref")
    verdict_id = reference.get("id") if isinstance(reference, Mapping) else reference
    fields = (payload.get("session_id"), payload.get("learner_id"), payload.get("event_id"), verdict_id)
    if not all(is_valid_id(field) for field in fields):
        return Err(_BAD)
    category = payload.get("category")
    try:
        return Ok(Escalation(*fields, EscalationCategory(category)))  # type: ignore[arg-type]
    except ValueError:
        return Err(_BAD)


class BlockRefused(Exception):
    """The child gate refused the safety block (`family.contracts.GateRefusal`: `unknown-child` for a child that has no gate,
    `invalid-request` for a cause that is no id). The unsafe response must not commit without its block (SAF-P1 S1), so the recording
    fails in the caller's transaction, which rolls back, and no outbox row is written. `code` is the gate's, a fixed word."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EscalationRecording(Protocol):
    """Called by `001`'s commit, inside its transaction (the `Tx` the child gate takes), right after it appends the unsafe response's
    event. Raises `BlockRefused` when the gate will not set the block."""

    def record(self, tx: Tx, escalation: Escalation) -> None: ...
