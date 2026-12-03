"""What this context publishes (through the transactional outbox) and what it asks of the others (specs/004-family)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from socratic_ai_tutor.shared.ids import ChildId

TOPIC_CONSENT = "family.consent"  # every consent change, for the revocation handler and the audit
TOPIC_DELETION = "family.deletion"  # a child's deletion: every context purges its derived data (FR-FAM-7)
TOPIC_SAFETY_ACK = "family.safety_ack"  # a guardian's acknowledgement of a safety block, for `005-safety`

CONSENT_KINDS = frozenset({"granted", "updated", "revoked", "deleted"})


@dataclass(frozen=True)
class ConsentChanged:
    child_id: str
    epoch: int  # the epoch after the change
    kind: str  # one of CONSENT_KINDS


@dataclass(frozen=True)
class ChildDeleted:
    child_id: str
    epoch: int


@dataclass(frozen=True)
class SafetyAcknowledgement:
    child_id: str
    guardian_id: str
    cause_event_id: str


class PurgeTarget(Protocol):
    """A context's deletion manifest entry (FAM-D10): `purge` removes the child's rows from `schema`, and may be called
    again after it has finished (idempotent)."""

    @property
    def schema(self) -> str: ...

    def purge(self, child_id: ChildId) -> None: ...
