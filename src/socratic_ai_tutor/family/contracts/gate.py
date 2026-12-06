"""The learner gate as other contexts see it (specs/004-family FAM-D3, FAM-D9; specs/001-tutoring contracts/ports.md).

A `GateToken` is what a writer of learner data gets from the gate inside its own transaction: the consent status, the
scopes, the consent epoch and the disclosure as they were when the token was read, under the gate's share lock. It is
bound to that transaction and invalid after it (FAM-P1 S2), and it says whether a processor may receive data
(`permits`, FAM-P2). `GateToken`, `AudioGate`, `ProcessorEntry` and `ProcessorPermit` keep the names and the fields that
`006-voice` stands in for until it imports these.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from .processors import LESSON, ProcessorEntry, entry_hash, scope_for

# The learner's declared age band, as the strings other contexts record and read (FAM-D34, FAM-D36): `001` writes it in
# `SessionStarted` and passes it to the guards as the audience. An empty band is "not known": a consumer treats it as a minor.
BAND_MINOR = "minor"  # declared 13 to 17: a guardian is the account holder
BAND_ADULT = "adult"  # declared 18 and over: the learner is the account holder
BANDS = frozenset({BAND_MINOR, BAND_ADULT})

# Why the gate refuses, as a stable code (what callers and tests match); the domain's rejection codes are a subset.
REFUSAL_CODES = frozenset({
    "consent-not-granted",  # never given, revoked or deleted
    "core-scope-missing",
    "safety-block",  # the account holder has not acknowledged an incident
    "lease-held",  # another lesson of this learner is active or paused
    "no-minutes-left",  # under three minutes left of today's limit
    "not-lease-holder",
    "epoch-changed",  # consent changed since the lesson started
    "unknown-learner",
    "invalid-request",  # a malformed session id, budget or cause: a defect of the caller, answered and not raised
    "token-unbound",  # a token that was not read in a transaction
    "token-expired",  # a token used after its transaction ended
    "token-foreign",  # a token read in another transaction than the one that writes
    "wrong-learner",
    "scope-missing",
    "party-not-allowed",  # a command from a party that is not the account holder: a guardian for an adult, the learner for a minor
})


class Tx(Protocol):
    """A database transaction as the platform's unit of work hands it out: the gate's rows are locked and written in it."""

    @property
    def tx_id(self) -> str: ...

    @property
    def is_open(self) -> bool: ...


@dataclass(frozen=True)
class GateRefusal:
    """The gate said no. `code` is one of `REFUSAL_CODES`; it never holds a learner's words or a guardian's contact."""

    code: str
    detail: str = ""


class GateRefused(Exception):
    """A repository's guard raised this because a token did not satisfy it (carries the typed refusal)."""

    def __init__(self, refusal: GateRefusal) -> None:
        super().__init__(refusal.code)
        self.refusal = refusal


@dataclass(frozen=True)
class GateToken:
    consent_granted: bool
    scopes: frozenset[str]
    consent_epoch: int
    disclosure: frozenset[str] = frozenset()  # the registry entry hashes the guardian accepted (FAM-D11)
    learner_id: str | None = None  # whose gate this was read from
    tx: Tx | None = field(default=None, compare=False, repr=False)  # the transaction that read it
    consent_status: str = ""  # none, granted, revoked or deleted: why a token that is not granted is not (`002` records it)
    band: str = ""  # the learner's declared band (`BANDS`), or "" for a learner without a gate: a consumer treats "" as a minor

    def __post_init__(self) -> None:
        if self.band != "" and self.band not in BANDS:
            raise ValueError("a band is minor, adult or not known")

    @property
    def bound(self) -> bool:
        return self.tx is not None

    @property
    def current(self) -> bool:
        """Whether the token may still be used: it was read in a transaction that has not ended (S2). A token that was
        made without a transaction (a test's stand-in) has nothing to expire."""
        return self.tx is None or self.tx.is_open

    def permits(self, entry: ProcessorEntry, purpose: str = LESSON) -> bool:
        """FAM-P2: consent is granted, the scope the purpose needs is among the scopes, and the exact entry (its content
        hash) is in the disclosure the guardian accepted. A token whose transaction has ended permits nothing."""
        scope = scope_for(purpose)
        return (
            self.current
            and self.consent_granted
            and scope is not None
            and scope in self.scopes
            and entry_hash(entry) in self.disclosure
        )

    def refusal(self, *, tx: Tx | None = None, learner_id: str | None = None, scope: str | None = None,
                epoch: int | None = None) -> GateRefusal | None:
        """What a repository asks before it writes, with its own transaction as `tx`: a token that this transaction read
        (S2: not another's, not one that has ended), for this learner, with consent, the scope the write needs and, for a
        lesson's writes, the epoch the lesson started under (A3, S1)."""
        if self.tx is None:
            return GateRefusal("token-unbound")
        if not self.tx.is_open:
            return GateRefusal("token-expired")
        if tx is not None and self.tx is not tx:
            return GateRefusal("token-foreign")
        if not self.consent_granted:
            return GateRefusal("consent-not-granted")
        if learner_id is not None and self.learner_id != learner_id:
            return GateRefusal("wrong-learner")
        if scope is not None and scope not in self.scopes:
            return GateRefusal("scope-missing")
        if epoch is not None and self.consent_epoch != epoch:
            return GateRefusal("epoch-changed")
        return None

    def require(self, *, tx: Tx | None = None, learner_id: str | None = None, scope: str | None = None,
                epoch: int | None = None) -> None:
        """`refusal`, raised as `GateRefused`: the guard of a repository method."""
        refusal = self.refusal(tx=tx, learner_id=learner_id, scope=scope, epoch=epoch)
        if refusal is not None:
            raise GateRefused(refusal)


@dataclass(frozen=True)
class GateGrant:
    """A lesson may start: the budget the gate reserved, the day it is charged to, the consent epoch it starts under
    (kept by `001` as `epochAtStart`), a token for the start transaction's own writes and the learner's declared band, which
    `001` records in `SessionStarted` and passes to the guards as the audience (FAM-2026-12-03 b)."""

    session_id: str
    day: date
    budget_s: int
    consent_epoch: int
    token: GateToken
    band: str = ""

    def __post_init__(self) -> None:
        if self.band != "" and self.band not in BANDS:
            raise ValueError("a band is minor, adult or not known")


class LearnerGate(Protocol):
    """The gate for `001-tutoring` and the other writers, always inside the caller's transaction (FAM-D3)."""

    def acquire_for_start(self, tx: Tx, learner_id: str, session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        """Consent, no safety block, no active lease, minutes left; reserves the budget. Row lock: FOR UPDATE."""

    def check_for_commit(
        self, tx: Tx, learner_id: str, session_id: str, consent_epoch_at_start: int
    ) -> GateToken | GateRefusal:
        """A lesson's commit: consent, `core`, the lease is this session's, the epoch is the one it started under.
        Row lock: FOR SHARE."""

    def set_safety_block(self, tx: Tx, learner_id: str, cause_event_id: str) -> GateRefusal | None:
        """The unsafe-response co-transaction: no lesson starts until a guardian acknowledges. Row lock: FOR UPDATE."""

    def release(self, tx: Tx, learner_id: str, session_id: str, used_s: int) -> GateRefusal | None:
        """The close co-transaction: the lease ends and the day is charged the smaller of `used_s` and the reservation.
        Accepted whatever the consent, so that a lesson ended by a revocation can close. Row lock: FOR UPDATE."""

    def token(self, tx: Tx, learner_id: str) -> GateToken:
        """The token every other learner-data write takes in its own transaction. Row lock: FOR SHARE."""


class AudioGate(Protocol):
    """A gate for one learner that opens its own transaction (the shape `006-voice`'s audio store uses)."""

    def transaction(self) -> AbstractContextManager[GateToken]:
        """A transaction holding the learner gate's share lock: a revocation, which takes the exclusive lock, either
        commits before it or waits for it (FAM-P1). The token is valid only inside the block."""
