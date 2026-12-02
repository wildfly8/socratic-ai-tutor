"""The child gate as other contexts see it (specs/004-family FAM-D3, FAM-D9; specs/001-tutoring contracts/ports.md).

A `GateToken` is what a writer of child data gets from the gate inside its own transaction: the consent status, the
scopes, the consent epoch and the disclosure as they were when the token was read, under the gate's share lock. It is
bound to that transaction and invalid after it (FAM-P1 S2), and it says whether a processor may receive data
(`permits`, FAM-P2). `GateToken`, `AudioGate`, `ProcessorEntry` and `ProcessorPermit` keep the names and the fields that
`006-voice` stands in for until it imports these.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from .processors import LESSON, ProcessorEntry, entry_hash, permits_all, scope_for

# Why the gate refuses, as a stable code (what callers and tests match); the domain's rejection codes are a subset.
REFUSAL_CODES = frozenset({
    "consent-not-granted",  # never given, revoked or deleted
    "core-scope-missing",
    "safety-block",  # a guardian has not acknowledged an incident
    "lease-held",  # another lesson of this child is active or paused
    "no-minutes-left",  # under three minutes left of today's limit
    "not-lease-holder",
    "epoch-changed",  # consent changed since the lesson started
    "unknown-child",
    "invalid-request",  # a malformed session id, budget or cause: a defect of the caller, answered and not raised
    "token-unbound",  # a token that was not read in a transaction
    "token-expired",  # a token used after its transaction ended
    "token-foreign",  # a token read in another transaction than the one that writes
    "wrong-child",
    "scope-missing",
    "group-scope-missing",  # the class gate: the guardian has not granted `group_session` (FAM-D27)
    "no-class-minutes-left",  # under three minutes left of today's class limit (FAM-D28)
})


class Tx(Protocol):
    """A database transaction as the platform's unit of work hands it out: the gate's rows are locked and written in it."""

    @property
    def tx_id(self) -> str: ...

    @property
    def is_open(self) -> bool: ...


@dataclass(frozen=True)
class GateRefusal:
    """The gate said no. `code` is one of `REFUSAL_CODES`; it never holds a child's words or a guardian's contact."""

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
    child_id: str | None = None  # whose gate this was read from
    tx: Tx | None = field(default=None, compare=False, repr=False)  # the transaction that read it
    consent_status: str = ""  # none, granted, revoked or deleted: why a token that is not granted is not (`002` records it)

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

    @staticmethod
    def permits_all(entry: ProcessorEntry, purpose: str, tokens: Iterable[GateToken]) -> bool:
        """FAM-P2 S6: a track that may carry the voice of several children is sent only if there is at least one token and
        every one of them permits the entry for the purpose (the class purposes need `group_session`)."""
        return permits_all(entry, purpose, tokens)

    def refusal(self, *, tx: Tx | None = None, child_id: str | None = None, scope: str | None = None,
                epoch: int | None = None) -> GateRefusal | None:
        """What a repository asks before it writes, with its own transaction as `tx`: a token that this transaction read
        (S2: not another's, not one that has ended), for this child, with consent, the scope the write needs and, for a
        lesson's writes, the epoch the lesson started under (A3, S1)."""
        if self.tx is None:
            return GateRefusal("token-unbound")
        if not self.tx.is_open:
            return GateRefusal("token-expired")
        if tx is not None and self.tx is not tx:
            return GateRefusal("token-foreign")
        if not self.consent_granted:
            return GateRefusal("consent-not-granted")
        if child_id is not None and self.child_id != child_id:
            return GateRefusal("wrong-child")
        if scope is not None and scope not in self.scopes:
            return GateRefusal("scope-missing")
        if epoch is not None and self.consent_epoch != epoch:
            return GateRefusal("epoch-changed")
        return None

    def require(self, *, tx: Tx | None = None, child_id: str | None = None, scope: str | None = None,
                epoch: int | None = None) -> None:
        """`refusal`, raised as `GateRefused`: the guard of a repository method."""
        refusal = self.refusal(tx=tx, child_id=child_id, scope=scope, epoch=epoch)
        if refusal is not None:
            raise GateRefused(refusal)


@dataclass(frozen=True)
class GateGrant:
    """A lesson may start: the budget the gate reserved, the day it is charged to, the consent epoch it starts under
    (kept by `001` as `epochAtStart`) and a token for the start transaction's own writes."""

    session_id: str
    day: date
    budget_s: int
    consent_epoch: int
    token: GateToken


class ChildGate(Protocol):
    """The gate for `001-tutoring` and the other writers, always inside the caller's transaction (FAM-D3)."""

    def acquire_for_start(self, tx: Tx, child_id: str, session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        """Consent, no safety block, no active lease, minutes left; reserves the budget. Row lock: FOR UPDATE."""

    def check_for_commit(
        self, tx: Tx, child_id: str, session_id: str, consent_epoch_at_start: int
    ) -> GateToken | GateRefusal:
        """A lesson's commit: consent, `core`, the lease is this session's, the epoch is the one it started under.
        Row lock: FOR SHARE."""

    def set_safety_block(self, tx: Tx, child_id: str, cause_event_id: str) -> GateRefusal | None:
        """The unsafe-response co-transaction: no lesson starts until a guardian acknowledges. Row lock: FOR UPDATE."""

    def release(self, tx: Tx, child_id: str, session_id: str, used_s: int) -> GateRefusal | None:
        """The close co-transaction: the lease ends and the day is charged the smaller of `used_s` and the reservation.
        Accepted whatever the consent, so that a lesson ended by a revocation can close. Row lock: FOR UPDATE."""

    def token(self, tx: Tx, child_id: str) -> GateToken:
        """The token every other child-data write takes in its own transaction. Row lock: FOR SHARE."""

    # FAM-2026-12-02 (FAM-D28, FAM-D29): the class gate, for `011-facilitation` (and `006-voice` for class tracks)

    def acquire_class_lease(self, tx: Tx, child_id: str, class_session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        """Consent, `core` and `group_session`, no safety block, no lease of either kind, at least 180 s of today's class
        limit; reserves `min(reserve_s, classRemaining)` of the class pair. Row lock: FOR UPDATE."""

    def check_for_class(
        self, tx: Tx, child_id: str, class_session_id: str, consent_epoch_at_join: int
    ) -> GateToken | GateRefusal:
        """A class write that names this child: consent, `core`, `group_session`, the lease is this class session's, the
        epoch is the one the child joined under. Row lock: FOR SHARE."""


class MultiChildGate(Protocol):
    """The gate for a write that names several children (FAM-D29, FAM-P1 S1): `011`'s class rows and `006`'s room segments."""

    def class_tokens(
        self, tx: Tx, class_session_id: str, joins: Mapping[str, int]
    ) -> tuple[GateToken, ...] | GateRefusal:
        """The tokens of every child a class row names (`joins`: child id to the epoch it joined under), the share locks taken
        in ascending child id order in `tx` (FAM-P1 S1); the first refusal, if any, and the write must not be made."""

    def holder_tokens(self, tx: Tx, child_ids: Iterable[str]) -> tuple[GateToken, ...]:
        """One `token` for every holder, in ascending child id order, without duplicates (`006-voice` VOX-I3 for room audio)."""


class MultiAudioGate(Protocol):
    """A gate for the holders of one room segment, opening its own transaction: one token per holder (`006-voice`, VOX-I3)."""

    def transaction(self) -> AbstractContextManager[tuple[GateToken, ...]]:
        """A transaction holding every holder's share lock, taken in ascending child id order; the tokens come in that order.
        A revocation of one holder either commits before it or waits for it. Valid only inside the block."""


class AudioGate(Protocol):
    """A gate for one child that opens its own transaction (the shape `006-voice`'s audio store uses)."""

    def transaction(self) -> AbstractContextManager[GateToken]:
        """A transaction holding the child gate's share lock: a revocation, which takes the exclusive lock, either
        commits before it or waits for it (FAM-P1). The token is valid only inside the block."""
