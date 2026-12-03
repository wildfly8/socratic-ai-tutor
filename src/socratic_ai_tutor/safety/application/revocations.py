"""The revocation of a guard policy version and the published reads of it (specs/005-safety SAF-D31, T091; invariant SAF-I1 (d); `001`
TUT-D25).

`PolicyRevocations` is `contracts.RevokedPolicies`: a person revokes a version (`revoke`, a short reason code) and everyone reads the set
(`revoked`).
`PreapprovedFallbacks` is `contracts.FallbackVerdicts`: the verdict that a curriculum fallback's reference names, only while it can still
be relied
on. Neither guesses: a store that is away raises from `revoked` (a commit that cannot read the set must not proceed) and gives `None` from
`verdict_for` (a fallback that cannot be verified is not approved).
"""

from __future__ import annotations

from socratic_ai_tutor.shared.clock import Clock

from ..contracts import VerdictRef
from ..domain.categories import Direction, VerdictKind
from ..domain.revocation import Revocation, accepted
from ..domain.text import sha256_hex
from .ports import RevocationRepository, VerdictRepository


class PolicyRevocations:
    """`contracts.RevokedPolicies`, and the one way a version is revoked."""

    def __init__(self, repository: RevocationRepository, clock: Clock) -> None:
        self._repository = repository
        self._clock = clock

    def revoke(self, version: str, reason: str) -> bool:
        """Revoke `version` (idempotent: the first reason and time stand); true when this call revoked it. A malformed version or reason
        raises
        `ValueError` and nothing is revoked."""
        return self._repository.add(Revocation(version, reason, self._clock.now()))

    def revoked(self) -> frozenset[str]:
        return frozenset(entry.version for entry in self._repository.all())


class PreapprovedFallbacks:
    """`contracts.FallbackVerdicts` over the verdict store and the revocations."""

    def __init__(self, verdicts: VerdictRepository, revocations: PolicyRevocations) -> None:
        self._verdicts = verdicts
        self._revocations = revocations

    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
        try:
            verdict = self._verdicts.get(verdict_ref)
            revoked = self._revocations.revoked()
        except Exception:  # noqa: BLE001  (a store that is away cannot vouch for a fallback: it is not approved, SAF-I2)
            return None
        if (verdict is None or verdict.kind is not VerdictKind.PREAPPROVED or verdict.direction is not Direction.OUTPUT
                or verdict.text_hash != sha256_hex(text) or not accepted(verdict, revoked)):
            return None
        return verdict.ref
