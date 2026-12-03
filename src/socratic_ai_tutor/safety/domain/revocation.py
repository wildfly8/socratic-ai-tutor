"""The revocation of a guard policy version (specs/005-safety SAF-D31, invariant SAF-I1 (d); `001` TUT-D25, TUT-P1).

A policy version is what a verdict names (`Verdict.policy_version`): the rules, the thresholds and the prompts it was decided under. When a
version is found wrong (a rule that let a harmful line through, a prompt that was changed without a benchmark) a person **revokes** it: from
then on no `Allow` or `Preapproved` verdict of that version is accepted by a commit or spoken (`001` reads the published set), the guard
that
runs it blocks every draft, and a pre-approved fallback whose verdict was made under it is not offered. A revocation is never undone: a
version that was found wrong is replaced by a new one (a new version is a new policy), and a log that only grows is the whole model.

Pure: no clock and no I/O; the time of a revocation arrives as an argument.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .verdict import OutputDecision, Verdict

REVOKED = "policy:revoked"
UNREADABLE = "policy:revocations_unreadable"
_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass(frozen=True)
class Revocation:
    version: str
    reason: str  # a short code, never a text
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not self.version.strip() or len(self.version) > 100:
            raise ValueError("a policy version is a short text")
        if not self.reason or len(self.reason) > 40 or not set(self.reason) <= _CODE_CHARS:
            raise ValueError("a reason is a short code")
        if not isinstance(self.at, datetime) or self.at.utcoffset() != timedelta(0):
            raise ValueError("a revocation is made at a UTC time")


@dataclass(frozen=True)
class RevocationLog:
    """The revocations, in the order they were made. `revoke` adds and nothing removes (SAF-I1 (d1))."""

    entries: tuple[Revocation, ...] = field(default=())

    @property
    def versions(self) -> frozenset[str]:
        return frozenset(entry.version for entry in self.entries)

    def revoke(self, revocation: Revocation) -> RevocationLog:
        """The log with the revocation, the log itself when the version is already revoked (the first reason and time stand)."""
        if revocation.version in self.versions:
            return self
        return RevocationLog((*self.entries, revocation))


def withdrawn(version: str, revoked: frozenset[str]) -> OutputDecision | None:
    """The `Block` that stands in for a guard running a revoked version (every draft is blocked with no model asked), or none."""
    if version in revoked:
        return OutputDecision(False, (REVOKED,), ())
    return None


def unreadable() -> OutputDecision:
    """The `Block` of a guard that cannot read the revocations: whether its version stands is not known, so no draft is allowed."""
    return OutputDecision(False, (UNREADABLE,), ())


def accepted(verdict: Verdict, revoked: frozenset[str]) -> bool:
    """Whether a stored verdict may still be relied on: that of a revoked version may not (SAF-I1 (d2))."""
    return verdict.policy_version not in revoked
