"""The class gate's companions (specs/004-family FAM-D29; FAM-2026-12-02): what `011-facilitation` implements and what it reads.

`ClassParticipation` is implemented by `011`: the revocation handler calls it for a child whose class lease is older than a change
of consent, and the class goes on. `ClassRosterGate` is `011`'s read of one roster child, in that child's scope; the class lease is
what admits, this only says who may be offered a place. Types and Protocols only; no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol

from .gate import Tx

REMOVAL_REASON = "ConsentRevoked"  # the reason the revocation handler gives (a revocation, a deletion or any change of consent)

ELIGIBLE = "eligible"
ELIGIBILITY_REASONS = frozenset({
    ELIGIBLE,
    "consent-not-granted",
    "group-scope-missing",
    "safety-block",
    "no-class-minutes-left",
    "in-a-lesson",
    "in-another-class",
    "unknown-child",
})


@dataclass(frozen=True)
class ClassEligibility:
    """Whether a child may be offered a place in a class: `reason` is `eligible` or one of `ELIGIBILITY_REASONS`. The reason
    never holds a child's data (FAM-D31: the teacher's roster row shows only whether the child is eligible)."""

    eligible: bool
    reason: str


@dataclass(frozen=True)
class RosterRow:
    """What the teacher console shows of a child (FAM-D31, FR-FAM-15): the nickname, whether the child is present, whether Lumi
    may address the child, and whether the child has the floor. Nothing else: no household, no guardian's contact, no consent
    evidence, no ledger, no progress, and not why a child is not eligible (a reason would tell a teacher about a safety block or
    a guardian's choice)."""

    nickname: str
    present: bool
    eligible: bool
    has_floor: bool


def roster_row(nickname: str, present: bool, eligibility: ClassEligibility, has_floor: bool) -> RosterRow:
    """The row from the gate's eligibility read: the reason is dropped on purpose."""
    return RosterRow(nickname, present, eligibility.eligible, has_floor)


class ClassParticipation(Protocol):
    def remove(self, child_id: str, class_session_id: str, reason: str) -> None:
        """The child leaves the floor and the roster and their lease is released; the class goes on. Idempotent; raises when it
        cannot (the outbox then redelivers)."""


class ClassRosterGate(Protocol):
    def eligibility(self, tx: Tx, child_id: str, day: date, class_session_id: str | None = None) -> ClassEligibility:
        """Consent, `group_session`, no safety block, class minutes left, and the lease free (or this class's own)."""
