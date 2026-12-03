"""The exposure index's consumer: `tutoring.lifecycle` into the ledger of which lessons showed a child which words (specs/008-outcomes
OUT-I4 A3, FR-OUT-5; T033).

`001`'s lifecycle events arrive through the outbox relay at least once and in any order. `SessionStarted@v1` carries the lesson's
frozen plan (the words of its objectives and steps) and the `heldOut` refs frozen into it; `SessionClosed@v1` closes it; a pause or
a resume changes nothing (a paused lesson is still open). Every delivery is handled in one transaction that holds the child's lock
and reads the child gate under its share lock: a child who is not enrolled and active, or whose consent no longer covers research,
gets nothing written (FAM-P1; data minimization). The ledger has set semantics, so a redelivery or a close that arrives before its
start is harmless.

The ledger is a derived cache. The administration of a delayed item reads `001`'s own session index in its own transaction and that wins
(OUT-I4 S3), so a ledger that lags cannot hide a lesson. A decoder is total: a row gives a record or a typed drop that does not quote it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from socratic_ai_tutor.outcomes.domain.enrollment import EnrollmentStatus
from socratic_ai_tutor.outcomes.domain.exposure import ApplyResult
from socratic_ai_tutor.shared.ids import is_valid_id

from .ports import ChildGateReader, OutcomesUnitOfWork, consent_from_token

LIFECYCLE_TOPIC = "tutoring.lifecycle"
SESSION_STARTED = "SessionStarted@v1"
SESSION_CLOSED = "SessionClosed@v1"
IGNORED_SCHEMAS = frozenset({"SessionPaused@v1", "SessionResumed@v1"})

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
    words: frozenset[str]
    concealed: frozenset[str]


@dataclass(frozen=True)
class Closed:
    pass


@dataclass(frozen=True)
class Dropped:
    reason: str


@dataclass(frozen=True)
class Ignored:
    pass


def _ref_ids(entries: object, keys: tuple[str, ...], *, optional: bool) -> frozenset[str] | None:
    """The item ids that each entry names under one of `keys` (a reference `{item_id, version}`), or none if the list is not made of
    well-formed entries. With `optional`, an entry that names nothing (a story or a recap step) has no word."""
    if not isinstance(entries, list):
        return None
    ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            return None
        refs = [entry[key] for key in keys if entry.get(key) is not None]
        if not refs and not optional:
            return None
        for ref in refs:
            if not isinstance(ref, Mapping) or not is_valid_id(ref.get("item_id")):
                return None
            ids.add(ref["item_id"])
    return frozenset(ids)


def decode_lifecycle(delivery: LifecycleDelivery) -> Started | Closed | Dropped | Ignored:
    if delivery.schema in IGNORED_SCHEMAS:
        return Ignored()
    if delivery.schema == SESSION_CLOSED:
        return Closed()
    if delivery.schema != SESSION_STARTED:
        return Dropped(UNKNOWN_SCHEMA)
    payload = delivery.payload
    plan = payload.get("plan") if isinstance(payload, Mapping) else None
    if not isinstance(plan, Mapping):
        return Dropped(MALFORMED)
    objectives = _ref_ids(plan.get("objectives"), ("item_ref",), optional=False)
    # a step names its word as `objective` (001's encoder); `item_ref` is read too: a word counted twice is counted once, and a word that
    # only a step names is still exposure (counting too many words postpones a delayed item, never hastens it)
    steps = _ref_ids(plan.get("steps"), ("objective", "item_ref"), optional=True)  # a narrate or recap step names no word
    held_out = payload.get("held_out_refs", [])
    concealed = _ref_ids([{"item_ref": ref} for ref in held_out] if isinstance(held_out, list) else None, ("item_ref",), optional=False)
    if objectives is None or steps is None or concealed is None:
        return Dropped(MALFORMED)
    return Started(objectives | steps, concealed)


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
    def __init__(self, uow: OutcomesUnitOfWork, gate: ChildGateReader) -> None:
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
            await tx.lock_child(delivery.learner_id, exclusive=True)
            enrollment = await tx.enrollment_of(delivery.learner_id)
            if enrollment is None:
                return self._counted(DeliveryResult(Handled.DROPPED, NOT_ENROLLED))
            if enrollment.status is not EnrollmentStatus.ACTIVE:
                return self._counted(DeliveryResult(Handled.DROPPED, NOT_ACTIVE))
            if not consent_from_token(await self._gate.token(delivery.learner_id)).covers_research():
                return self._counted(DeliveryResult(Handled.DROPPED, NO_RESEARCH_CONSENT))
            ledger = await tx.ledger(delivery.learner_id)
            if isinstance(decoded, Started):
                ledger, applied = ledger.started(delivery.session_id, decoded.words, decoded.concealed, delivery.at)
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
