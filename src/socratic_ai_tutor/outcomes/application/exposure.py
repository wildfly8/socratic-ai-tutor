"""The exposure index's consumer: `tutoring.lifecycle` into the ledger of which sessions taught a learner which claims (specs/008-outcomes
OUT-I4 A3, FR-OUT-5; T033, T103).

`001`'s lifecycle events arrive through the outbox relay at least once and in any order. `SessionStarted@v2` carries the session's
frozen plan (the claims of its inquiries, with the inquiry of each, and the claims its steps name) and the `held_out_refs` frozen into
it; `SessionClosed@v2` closes it (its reason, `LearnerStopped` among them, is not read here); a pause or a resume changes nothing (a
paused session is still open). A row of the withdrawn `@v1` schemas is `unknown_schema`: the claim language is `@v2`'s. The payload is
read as plain data, by the names of `001`'s published contract (`specs/001-tutoring/contracts/session-events.md`), and no other
context's code is imported. Claims are compared by inquiry id and claim id, whatever the version. Every delivery is handled in one
transaction that holds the learner's lock and reads the gate under its share lock: a learner who is not enrolled and active, or whose
consent no longer covers research, gets nothing written (FAM-P1; data minimization). The ledger has set semantics, so a redelivery or a
close that arrives before its start is harmless.

The ledger is a derived cache. The administration of a delayed item reads `001`'s own session index in its own transaction and that wins
(OUT-I4 S3), so a ledger that lags cannot hide a session. A decoder is total: a row gives a record or a typed drop that does not quote it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.enrollment import EnrollmentStatus
from socratic_ai_tutor.outcomes.domain.exposure import ApplyResult
from socratic_ai_tutor.shared.ids import is_valid_id

from .ports import LearnerGateReader, OutcomesUnitOfWork, consent_from_token

LIFECYCLE_TOPIC = "tutoring.lifecycle"
SESSION_STARTED = "SessionStarted@v2"
SESSION_CLOSED = "SessionClosed@v2"
IGNORED_SCHEMAS = frozenset({"SessionPaused@v2", "SessionResumed@v2"})

MALFORMED = "malformed"
UNKNOWN_TOPIC = "unknown_topic"
UNKNOWN_SCHEMA = "unknown_schema"
NOT_ENROLLED = "not_enrolled"
NOT_ACTIVE = "not_active"
NO_RESEARCH_CONSENT = "research_consent_missing"


@dataclass(frozen=True)
class LifecycleDelivery:
    """One outbox row of `tutoring.lifecycle` as the relay hands it over (session-events.md)."""

    topic: str
    event_id: str
    learner_id: str
    session_id: str
    schema: str
    at: datetime
    payload: Any = field(repr=False)


@dataclass(frozen=True)
class Started:
    claims: frozenset[ClaimKey]
    concealed: frozenset[ClaimKey]


@dataclass(frozen=True)
class Closed:
    pass


@dataclass(frozen=True)
class Dropped:
    reason: str


@dataclass(frozen=True)
class Ignored:
    pass


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and is_valid_id(value) else None


def _plan_claims(entries: object) -> frozenset[ClaimKey] | None:
    """The claims of `plan.claims[]`: each entry has a `claim_id` and its `inquiry` (`{inquiry_id, version}`); none if the list is not
    made of well-formed entries."""
    if not isinstance(entries, list):
        return None
    keys: set[ClaimKey] = set()
    for entry in entries:
        inquiry = entry.get("inquiry") if isinstance(entry, Mapping) else None
        inquiry_id = _id(inquiry.get("inquiry_id")) if isinstance(inquiry, Mapping) else None
        claim_id = _id(entry.get("claim_id")) if isinstance(entry, Mapping) else None
        if inquiry_id is None or claim_id is None:
            return None
        keys.add(ClaimKey(inquiry_id, claim_id))
    return frozenset(keys)


def _step_claims(entries: object) -> frozenset[ClaimKey] | None:
    """The claims that `plan.steps[]` name: each step has its `inquiry` and, unless it is a step about no claim, a `claim` id in it; a
    claim that only a step names is still exposure (counting too many claims postpones a delayed item, never hastens it)."""
    if not isinstance(entries, list):
        return None
    keys: set[ClaimKey] = set()
    for entry in entries:
        inquiry = entry.get("inquiry") if isinstance(entry, Mapping) else None
        inquiry_id = _id(inquiry.get("inquiry_id")) if isinstance(inquiry, Mapping) else None
        if inquiry_id is None or not isinstance(entry, Mapping):
            return None
        claim = entry.get("claim")
        if claim is None:
            continue
        claim_id = _id(claim)
        if claim_id is None:
            return None
        keys.add(ClaimKey(inquiry_id, claim_id))
    return frozenset(keys)


def _held_out(entries: object) -> frozenset[ClaimKey] | None:
    """The claims of `held_out_refs[]` (`{inquiry_id, version, claim_id}`); an absent list is a learner outside the pilot's confinement."""
    if not isinstance(entries, list):
        return None
    keys: set[ClaimKey] = set()
    for entry in entries:
        inquiry_id = _id(entry.get("inquiry_id")) if isinstance(entry, Mapping) else None
        claim_id = _id(entry.get("claim_id")) if isinstance(entry, Mapping) else None
        if inquiry_id is None or claim_id is None:
            return None
        keys.add(ClaimKey(inquiry_id, claim_id))
    return frozenset(keys)


def decode_lifecycle(delivery: LifecycleDelivery) -> Started | Closed | Dropped | Ignored:
    if delivery.schema in IGNORED_SCHEMAS:
        return Ignored()
    if delivery.schema == SESSION_CLOSED:
        return Closed()
    if delivery.schema != SESSION_STARTED:
        return Dropped(UNKNOWN_SCHEMA)
    payload = delivery.payload
    plan = payload.get("plan") if isinstance(payload, Mapping) else None
    if not isinstance(plan, Mapping) or not isinstance(payload, Mapping):
        return Dropped(MALFORMED)
    claims = _plan_claims(plan.get("claims"))
    steps = _step_claims(plan.get("steps"))
    concealed = _held_out(payload.get("held_out_refs", []))
    if claims is None or steps is None or concealed is None:
        return Dropped(MALFORMED)
    return Started(claims | steps, concealed)


class Handled(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"
    DROPPED = "dropped"
    IGNORED = "ignored"


@dataclass(frozen=True)
class DeliveryResult:
    handled: Handled
    reason: str | None = None


_HANDLED = {ApplyResult.APPLIED: Handled.APPLIED, ApplyResult.DUPLICATE: Handled.DUPLICATE, ApplyResult.CONFLICT: Handled.CONFLICT}


class ExposureConsumer:
    def __init__(self, uow: OutcomesUnitOfWork, gate: LearnerGateReader) -> None:
        self._uow, self._gate = uow, gate
        self._counts: Counter[str] = Counter()

    @property
    def counts(self) -> dict[str, int]:
        """How many deliveries ended each way: counts, never content."""
        return dict(self._counts)

    async def handle(self, delivery: LifecycleDelivery) -> DeliveryResult:
        if delivery.topic != LIFECYCLE_TOPIC:
            return self._counted(DeliveryResult(Handled.DROPPED, UNKNOWN_TOPIC))
        if not (is_valid_id(delivery.learner_id) and is_valid_id(delivery.session_id)):
            return self._counted(DeliveryResult(Handled.DROPPED, MALFORMED))
        decoded = decode_lifecycle(delivery)
        if isinstance(decoded, Ignored):
            return self._counted(DeliveryResult(Handled.IGNORED))
        if isinstance(decoded, Dropped):
            return self._counted(DeliveryResult(Handled.DROPPED, decoded.reason))
        async with self._uow.begin() as tx:
            await tx.lock_learner(delivery.learner_id, exclusive=True)
            enrollment = await tx.enrollment_of(delivery.learner_id)
            if enrollment is None:
                return self._counted(DeliveryResult(Handled.DROPPED, NOT_ENROLLED))
            if enrollment.status is not EnrollmentStatus.ACTIVE:
                return self._counted(DeliveryResult(Handled.DROPPED, NOT_ACTIVE))
            if not consent_from_token(await self._gate.token(delivery.learner_id)).covers_research():
                return self._counted(DeliveryResult(Handled.DROPPED, NO_RESEARCH_CONSENT))
            ledger = await tx.ledger(delivery.learner_id)
            if isinstance(decoded, Started):
                ledger, applied = ledger.started(delivery.session_id, decoded.claims, decoded.concealed, delivery.at)
            else:
                ledger, applied = ledger.closed(delivery.session_id, delivery.at)
            if applied is ApplyResult.APPLIED:
                await tx.save_ledger(delivery.learner_id, ledger)
        return self._counted(DeliveryResult(_HANDLED[applied]))

    def _counted(self, result: DeliveryResult) -> DeliveryResult:
        self._counts[result.handled.value] += 1
        if result.reason is not None:
            self._counts[f"{result.handled.value}:{result.reason}"] += 1
        return result
