"""The learner gate's use cases: the co-transactions of FAM-D3, the tokens every learner-data write takes, and the one place
a gate row is changed (specs/004-family FR-FAM-3, FR-FAM-4; invariants FAM-P1, FAM-P2).

Every method runs inside the caller's transaction (`tx`), takes the gate row's lock for it (`FOR SHARE` to read, `FOR
UPDATE` to change) and holds it until that transaction ends; nothing is cached between transactions, because a token read
once and used later is how a revoked learner gets a write (FAM-P1's counterexample to induction, S1 and S2).

The gate is handed the learner's local day and never reads a clock (FAM-D37): this service computes it from the time zone
the learner declared, read from their own profile in the same transaction (UTC when there is none), and from the clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from socratic_ai_tutor.family.application.identity import learner_scope
from socratic_ai_tutor.family.application.ports import Database, GateRows, HouseholdRows, Outbox, UnknownChild
from socratic_ai_tutor.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    AudioGate,
    ChildDeleted,
    ConsentChanged,
    GateGrant,
    GateRefusal,
    GateToken,
    SafetyAcknowledgement,
    Tx,
)
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.child_gate import (
    DEFAULT_LIMITS,
    AcquireLease,
    ChildGate,
    Command,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DeletionRequested,
    Event,
    LimitPolicy,
    Party,
    ReleaseLease,
    SafetyAcknowledged,
    SetDailyLimit,
    SetSafetyBlock,
    check_for_commit,
    handle,
)
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

_CONSENT_KINDS = {ConsentGranted: "granted", ConsentUpdated: "updated", ConsentRevoked: "revoked",
                  DeletionRequested: "deleted"}


def local_day(now: datetime, time_zone: str | None) -> date:
    """The learner's calendar day at `now` in their declared IANA zone; the UTC day when there is none (FAM-D37).

    A zone that the host's time-zone database does not know is read as UTC: the name was checked when the learner declared it
    (`enrolment.py`), so this is the day of a host with a database that lacks a zone, and a start is not refused for it."""
    if now.tzinfo is None:
        raise ValueError("a clock reads a time with its zone")
    if time_zone is not None:
        try:
            return now.astimezone(ZoneInfo(time_zone)).date()
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    return now.astimezone(UTC).date()


class GateService:
    def __init__(self, db: Database, rows: GateRows, outbox: Outbox, clock: Clock,
                 households: HouseholdRows | None = None, limits: LimitPolicy = DEFAULT_LIMITS) -> None:
        self._db = db
        self._rows = rows
        self._outbox = outbox
        self._clock = clock
        self._households = households  # where the learner's declared time zone is read; none: every day is the UTC day
        self._limits = limits

    def local_day(self, tx: Tx, child_id: str) -> date:
        """The learner's local day now, from their declared time zone (read in `tx`, which holds their scope) and the clock."""
        profile = None if self._households is None else self._households.profile_of(tx, child_id)
        return local_day(self._clock.now(), None if profile is None else profile.time_zone.reveal())

    def band_of(self, tx: Tx, child_id: str) -> AgeBand | None:
        """The learner's declared band, read without a lock: for a service that refuses early the party of the wrong kind. The
        aggregate decides again under its lock, so this is never a decision. None for a learner without a gate."""
        gate = self._rows.peek(tx, child_id)
        return None if gate is None else gate.band

    # --- the co-transactions (the caller's transaction) -------------------------------------------------------------

    def acquire_for_start(self, tx: Tx, child_id: str, session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        day = self.local_day(tx, child_id)
        try:
            command = AcquireLease(session_id, reserve_s, day)
        except ValueError:
            return GateRefusal("invalid-request")
        try:
            outcome = self.apply(tx, child_id, command)
        except UnknownChild:
            return GateRefusal("unknown-child")
        if isinstance(outcome, Rejection):
            return GateRefusal(outcome.code)
        gate = outcome
        lease = gate.lease
        assert lease is not None  # `AcquireLease` that was accepted leaves the lease
        return GateGrant(lease.session_id, lease.day, lease.reserved_s, gate.epoch, self._token(tx, gate), gate.band.value)

    def check_for_commit(self, tx: Tx, child_id: str, session_id: str,
                         consent_epoch_at_start: int) -> GateToken | GateRefusal:
        gate = self._rows.read_shared(tx, child_id)
        if gate is None:
            return GateRefusal("unknown-child")
        refusal = check_for_commit(gate, session_id, consent_epoch_at_start)
        if refusal is not None:
            return GateRefusal(refusal.code)
        return self._token(tx, gate)

    def set_safety_block(self, tx: Tx, child_id: str, cause_event_id: str) -> GateRefusal | None:
        try:
            command = SetSafetyBlock(cause_event_id)
        except ValueError:
            return GateRefusal("invalid-request")
        try:
            self.apply(tx, child_id, command)  # a deleted child's refusal changes nothing: no lesson starts
        except UnknownChild:
            return GateRefusal("unknown-child")
        return None

    def release(self, tx: Tx, child_id: str, session_id: str, used_s: int) -> GateRefusal | None:
        try:
            command = ReleaseLease(session_id, used_s)
        except ValueError:
            return GateRefusal("invalid-request")
        try:
            outcome = self.apply(tx, child_id, command)
        except UnknownChild:
            return GateRefusal("unknown-child")
        return GateRefusal(outcome.code) if isinstance(outcome, Rejection) else None

    def token(self, tx: Tx, child_id: str) -> GateToken:
        """`FOR SHARE`: the token of every other child-data write. A child without a gate gets a token that permits nothing."""
        gate = self._rows.read_shared(tx, child_id)
        if gate is None:
            return GateToken(False, frozenset(), 0, frozenset(), child_id, tx, Consent.NONE.value)
        return self._token(tx, gate)

    def set_daily_limit(self, tx: Tx, child_id: str, by: Party, limit_s: int) -> ChildGate | Rejection:
        """The account holder's daily limit (FAM-D6), within the band's bounds; `today` is the learner's local day, so that today's
        own limit is captured before the setting changes (FR-FAM-5). Raises `UnknownChild` for a learner without a gate."""
        return self.apply(tx, child_id, SetDailyLimit(by, limit_s, self.local_day(tx, child_id), self._limits))

    # --- tokens in a transaction of their own -----------------------------------------------------------------------

    @contextmanager
    def transaction(self, child_id: str, lock_timeout_s: float | None = None) -> Iterator[GateToken]:
        """A transaction holding the gate's share lock for the length of the block: for a writer that has nothing else to
        commit with the check (`006-voice`'s audio store). The token is valid only inside the block. It runs in the child's
        scope: the share lock is taken on that child's row and on no other's."""
        with self._db.begin(lock_timeout_s, scope=learner_scope(child_id)) as tx:
            yield self.token(tx, child_id)

    def audio_gate(self, child_id: str) -> AudioGate:
        return BoundGate(self, child_id)

    # --- the one place a gate row changes ---------------------------------------------------------------------------

    def apply(self, tx: Tx, child_id: str, command: Command) -> ChildGate | Rejection:
        """Locks the gate `FOR UPDATE`, decides, writes the new row and the outbox rows in `tx`. The lock stays until `tx`
        ends, whether or not the command was accepted. Raises `UnknownChild` for a child without a gate."""
        gate = self._rows.read_exclusive(tx, child_id)
        if gate is None:
            raise UnknownChild("the child has no gate")
        outcome = handle(gate, command)
        if isinstance(outcome, Rejection):
            return outcome
        updated, events = outcome
        if events:
            self._rows.write(tx, updated)
            self._publish(tx, updated, events)
        return updated

    def _publish(self, tx: Tx, gate: ChildGate, events: tuple[Event, ...]) -> None:
        for event in events:
            kind = _CONSENT_KINDS.get(type(event))
            if kind is not None:
                self._outbox.add(tx, TOPIC_CONSENT, ConsentChanged(gate.child_id, gate.epoch, kind))
            if isinstance(event, DeletionRequested):
                self._outbox.add(tx, TOPIC_DELETION, ChildDeleted(gate.child_id, gate.epoch))
            if isinstance(event, SafetyAcknowledged):
                self._outbox.add(tx, TOPIC_SAFETY_ACK,
                                 SafetyAcknowledgement(gate.child_id, event.party_id, event.cause, event.party.value))

    @staticmethod
    def _token(tx: Tx, gate: ChildGate) -> GateToken:
        granted = gate.consent is Consent.GRANTED
        return GateToken(granted, gate.scopes if granted else frozenset(), gate.epoch,
                         gate.disclosure if granted else frozenset(), gate.child_id, tx, gate.consent.value, gate.band.value)


class BoundGate:
    """`AudioGate` for one child (the port `006-voice` uses): `transaction()` yields a token read under the share lock."""

    def __init__(self, service: GateService, child_id: str) -> None:
        self._service = service
        self._child_id = child_id

    def transaction(self) -> AbstractContextManager[GateToken]:
        return self._service.transaction(self._child_id)
