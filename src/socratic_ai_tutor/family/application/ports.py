"""Ports of the family context to its storage and to the people and services outside it (specs/004-family plan.md).

Repositories are ports: the in-memory implementations (`adapters/memory.py`) are the reference, and the PostgreSQL ones
must satisfy the same tests (FAM-D3's co-transactions and FAM-P1's linearizable gate rest on the row-lock semantics of
`GateRows`). Anything that needs a person, a vendor or a key is a port with a fake in the tests: the guardian
verification of a minor's consent and the record of an adult's own consent (FAM-D5), the notices to the account holder, the
lessons that a revocation must close.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import Entitlement, Tx
from socratic_ai_tutor.family.domain.household import Household, LearnerProfile
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope


class UnknownLearner(Exception):
    """A gate was asked for a learner that has no gate row: a defect of the caller, never a state of the world."""


class UnitOfWork(Tx, Protocol):
    """A database transaction. The gate's rows are locked in it (`GateRows`) and everything written in it commits together."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def after_commit(self, callback: Callable[[int], None]) -> None:
        """Runs `callback(commit_sequence)` once the transaction has committed, in commit order."""

    def __enter__(self) -> UnitOfWork: ...

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        """Commit when the block ended normally, roll back when it raised."""


class Database(Protocol):
    def begin(self, lock_timeout_s: float | None = None, *, scope: LearnerScope | GuardianScope | None = None,
              role: str | None = None) -> UnitOfWork:
        """A new transaction. Waiting for a row lock longer than `lock_timeout_s` raises `LockTimeout` (None: for ever).

        It runs as `role` (the application's, `socratic_ai_tutor_app`, when None; `identity.py` names the others) in `scope`: what the
        database lets it see and change is that learner's rows, or that guardian's household (FAM-D18). A transaction with no
        scope sees no learner's row. The scope is the transaction's and never a row's or a payload's."""


class GateRows(Protocol):
    """The `learner_gate` table with PostgreSQL's row-lock semantics (A2): a read `FOR SHARE` waits for a writer and reads the
    committed row after it; a read `FOR UPDATE` waits for every other reader and writer; locks last until the transaction
    ends; a row is written only by the transaction that holds it `FOR UPDATE`."""

    def create(self, tx: Tx, gate: LearnerGate) -> bool:
        """Inserts the gate of a new learner; False (and nothing written) when the learner already has one."""

    def read_shared(self, tx: Tx, learner_id: str) -> LearnerGate | None: ...

    def read_exclusive(self, tx: Tx, learner_id: str) -> LearnerGate | None: ...

    def write(self, tx: Tx, gate: LearnerGate) -> None: ...

    def learner_ids(self, tx: Tx) -> tuple[str, ...]:
        """Every learner that has a gate (committed rows), in a stable order, without locking them."""

    def peek(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        """The committed row without a lock: for scans and audits, never for a decision."""

    def consent_of(self, tx: Tx, learner_id: str) -> Consent | None:
        """Only the consent status, without a lock and without the ledger and the log: what the notifier may read of a gate."""


@dataclass(frozen=True)
class OutboxRow:
    row_id: int
    topic: str
    payload: object


class Outbox(Protocol):
    def add(self, tx: Tx, topic: str, payload: object) -> None:
        """Written in the transaction of the change it announces (TUT-D13's pattern)."""

    def pending(self) -> tuple[OutboxRow, ...]: ...

    def done(self, row_id: int) -> None: ...


class HouseholdRows(Protocol):
    def get(self, tx: Tx, household_id: str) -> Household | None: ...

    def put(self, tx: Tx, household: Household) -> None: ...

    def of_guardian(self, tx: Tx, guardian_id: str) -> Household | None: ...

    def of_learner(self, tx: Tx, learner_id: str) -> Household | None: ...

    def has_learner(self, tx: Tx, learner_id: str) -> bool:
        """Whether a profile exists for the learner: all that a learner's own scope can ask (it sees no household)."""

    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfile | None:
        """The learner's own profile (their band, jurisdiction, time zone and, for an adult, their contact), which the learner's
        scope reads: it is the row that `LearnerProfiles` and the learner's local day come from (FAM-D37)."""

    def remove_learner(self, tx: Tx, learner_id: str) -> bool:
        """Deletes the learner's profile (the purge, in the learner's scope); False when there was none."""


@dataclass(frozen=True)
class ConsentRecord:
    """One consent change, kept as evidence (the `consent_records` table): who, when, on what evidence, accepting what. The
    party is the account holder that acted: `party_kind` is `guardian` (and `party_id` the guardian's id) or `self` (and `party_id`
    the learner's own id)."""

    learner_id: str
    epoch: int
    kind: str  # granted, updated, revoked or deleted
    party_kind: str
    party_id: str
    at: datetime
    scopes: frozenset[str]
    disclosure: frozenset[str]
    vpc_ref: str | None
    notice_version: str | None
    research_assent: bool


class ConsentRecords(Protocol):
    def append(self, tx: Tx, record: ConsentRecord) -> None: ...

    def of_learner(self, tx: Tx, learner_id: str) -> tuple[ConsentRecord, ...]: ...


# --- people and services outside -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class VerificationRequest:
    guardian_id: str
    learner_id: str
    evidence_ref: str  # the form the guardian signed (a signed consent form, for example)
    scopes: frozenset[str]


@dataclass(frozen=True)
class Verified:
    vpc_ref: str  # the verification record's reference: what the gate keeps (FAM-D5)
    method: str


@dataclass(frozen=True)
class NotVerified:
    reason: str  # a stable code; never the guardian's data


class GuardianVerifier(Protocol):
    """The anti-corruption layer to the verification of a minor's guardian (FAM-D5): the method is the one that the learner's
    jurisdiction accepts, chosen with the legal review (FAM-Q1), and the domain keeps only the `vpc_ref` it returns. Called
    outside any transaction."""

    def verify(self, request: VerificationRequest) -> Verified | NotVerified: ...


@dataclass(frozen=True)
class SelfConsentRequest:
    learner_id: str
    session_ref: str  # the reference of the authenticated session in which the adult learner consents (FAM-D35)
    scopes: frozenset[str]


class SelfConsentVerifier(Protocol):
    """What an adult's own consent is evidence of (FAM-D5): the record of an authenticated session of that learner, which the
    `LearnerAuthenticator` issued and which is still live. It answers `Verified` with the reference that the gate keeps, or
    `NotVerified` with a stable code. Called outside any transaction."""

    def verify(self, request: SelfConsentRequest) -> Verified | NotVerified: ...


class NoticeCatalog(Protocol):
    """The version of the AI notice that is current (FAM-D12). The texts are the owner's and counsel's (FAM-Q3); the
    consent flow only checks that the guardian was shown the current version."""

    def current_version(self) -> str: ...


class LessonCloser(Protocol):
    """`001-tutoring`'s `EndSession(ConsentRevoked)`: it ends the lesson and, in its close co-transaction, releases the
    lease through `LearnerGate.release`. Idempotent; raises when it cannot (the outbox then redelivers)."""

    def end_session(self, learner_id: str, session_id: str, reason: str) -> None: ...


class GuardianNotifier(Protocol):
    """Asks a learner's account holder (a minor's guardians, an adult themselves) for something in their portal; nothing here
    contacts anyone (AGENTS.md): the channel (SAF-Q4) is a port the owner connects."""

    def ask_to_reconsent(self, learner_id: str, missing: frozenset[str]) -> None: ...


@dataclass(frozen=True)
class PurgeJob:
    learner_id: str
    requested_at: datetime
    due_at: datetime
    done: tuple[tuple[str, datetime], ...] = ()  # (schema, when) of the purges that have finished
    completed_at: datetime | None = None


class PurgeJobs(Protocol):
    def put(self, tx: Tx, job: PurgeJob) -> None: ...

    def get(self, tx: Tx, learner_id: str) -> PurgeJob | None: ...

    def all(self, tx: Tx) -> tuple[PurgeJob, ...]:
        """Every learner's job: read by the purge's own role, across learners."""


class EntitlementRows(Protocol):
    def put(self, tx: Tx, entitlement: Entitlement) -> None: ...

    def get(self, tx: Tx, learner_id: str) -> Entitlement | None: ...


@dataclass(frozen=True)
class ReconsentRequest:
    learner_id: str
    missing: frozenset[str]  # the registry entries the guardian has not yet accepted
    asked_at: datetime


class ReconsentRequests(Protocol):
    def put(self, tx: Tx, request: ReconsentRequest) -> None: ...

    def delete(self, tx: Tx, learner_id: str) -> None: ...

    def get(self, tx: Tx, learner_id: str) -> ReconsentRequest | None: ...
