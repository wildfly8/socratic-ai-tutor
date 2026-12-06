"""What this context publishes (through the transactional outbox) and what it asks of the others (specs/004-family)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from socratic_ai_tutor.shared.ids import LearnerId

TOPIC_CONSENT = "family.consent"  # every consent change, for the revocation handler and the audit
TOPIC_DELETION = "family.deletion"  # a learner's deletion: every context purges its derived data (FR-FAM-7)
TOPIC_SAFETY_ACK = "family.safety_ack"  # the account holder's acknowledgement of a safety block, for `005-safety`

CONSENT_KINDS = frozenset({"granted", "updated", "revoked", "deleted"})


@dataclass(frozen=True)
class ConsentChanged:
    learner_id: str
    epoch: int  # the epoch after the change
    kind: str  # one of CONSENT_KINDS


@dataclass(frozen=True)
class LearnerDeleted:
    learner_id: str
    epoch: int


PARTY_GUARDIAN = "guardian"  # a minor's block is acknowledged by a guardian
PARTY_SELF = "self"  # an adult's block is acknowledged by the learner
PARTY_KINDS = frozenset({PARTY_GUARDIAN, PARTY_SELF})


@dataclass(frozen=True)
class SafetyAcknowledgement:
    """The account holder acknowledged the block that this cause set: `party_kind` and `party_id` name who (a guardian's id, or the
    learner's own id for `self`; FAM-D7, FAM-D35)."""

    learner_id: str
    party_id: str
    cause_event_id: str
    party_kind: str = PARTY_GUARDIAN

    def __post_init__(self) -> None:
        if self.party_kind not in PARTY_KINDS:
            raise ValueError("a party is a guardian or the learner themselves")

    @property
    def guardian_id(self) -> str:
        """The guardian who acknowledged, as before FAM-2026-12-03 b; empty when the learner did."""
        return self.party_id if self.party_kind == PARTY_GUARDIAN else ""


class PurgeTarget(Protocol):
    """A context's deletion manifest entry (FAM-D10): `purge` removes the learner's rows from `schema`, and may be called
    again after it has finished (idempotent)."""

    @property
    def schema(self) -> str: ...

    def purge(self, learner_id: LearnerId) -> None: ...
