"""The child gate's use cases: the co-transactions of FAM-D3, the tokens every child-data write takes, and the one place
a gate row is changed (specs/004-family FR-FAM-3, FR-FAM-4; invariants FAM-P1, FAM-P2).

Every method runs inside the caller's transaction (`tx`), takes the gate row's lock for it (`FOR SHARE` to read, `FOR
UPDATE` to change) and holds it until that transaction ends; nothing is cached between transactions, because a token read
once and used later is how a revoked child gets a write (FAM-P1's counterexample to induction, S1 and S2).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from datetime import date, datetime, timedelta

from arkacademy.family.application.identity import learner_scope
from arkacademy.family.application.ports import ChangesScope, Database, GateRows, Outbox, UnknownChild
from arkacademy.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    AudioGate,
    ChildDeleted,
    ClassEligibility,
    ConsentChanged,
    GateGrant,
    GateRefusal,
    GateToken,
    MultiAudioGate,
    SafetyAcknowledgement,
    Tx,
)
from arkacademy.family.contracts.classes import ELIGIBLE
from arkacademy.family.domain.child_gate import (
    CORE,
    GROUP_SESSION,
    MIN_CLASS_START_S,
    AcquireLease,
    ChildGate,
    Command,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DeletionRequested,
    Event,
    LeaseKind,
    ReleaseLease,
    SafetyAcknowledged,
    SetSafetyBlock,
    check_for_class,
    check_for_commit,
    handle,
)
from arkacademy.shared.clock import Clock
from arkacademy.shared.result import Rejection

KOREA_UTC_OFFSET = timedelta(hours=9)  # the pilot is Korea only (FAM-Q2); Korea keeps no daylight saving time

_CONSENT_KINDS = {ConsentGranted: "granted", ConsentUpdated: "updated", ConsentRevoked: "revoked",
                  DeletionRequested: "deleted"}


def local_day(now: datetime, utc_offset: timedelta) -> date:
    """The family's calendar day at `now` (a UTC time)."""
    return (now + utc_offset).date()


class GateService:
    def __init__(self, db: Database, rows: GateRows, outbox: Outbox, clock: Clock,
                 utc_offset: timedelta = KOREA_UTC_OFFSET) -> None:
        self._db = db
        self._rows = rows
        self._outbox = outbox
        self._clock = clock
        self._utc_offset = utc_offset

    # --- the co-transactions (the caller's transaction) -------------------------------------------------------------

    def acquire_for_start(self, tx: Tx, child_id: str, session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        return self._acquire(tx, child_id, session_id, reserve_s, LeaseKind.LESSON)

    def _acquire(self, tx: Tx, child_id: str, session_id: str, reserve_s: int, kind: LeaseKind) -> GateGrant | GateRefusal:
        day = local_day(self._clock.now(), self._utc_offset)
        try:
            command = AcquireLease(session_id, reserve_s, day, kind)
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
        return GateGrant(lease.session_id, lease.day, lease.reserved_s, gate.epoch, self._token(tx, gate))

    def acquire_class_lease(self, tx: Tx, child_id: str, class_session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        """FAM-D28: the same single slot as a lesson's lease, charged to the class minutes. `FOR UPDATE`."""
        return self._acquire(tx, child_id, class_session_id, reserve_s, LeaseKind.CLASS)

    def check_for_class(self, tx: Tx, child_id: str, class_session_id: str,
                        consent_epoch_at_join: int) -> GateToken | GateRefusal:
        """FAM-D29, FAM-P1: the class write's check for one child, under the share lock."""
        gate = self._rows.read_shared(tx, child_id)
        if gate is None:
            return GateRefusal("unknown-child")
        refusal = check_for_class(gate, class_session_id, consent_epoch_at_join)
        if refusal is not None:
            return GateRefusal(refusal.code)
        return self._token(tx, gate)

    def class_tokens(self, tx: Tx, class_session_id: str,
                     joins: Mapping[str, int]) -> tuple[GateToken, ...] | GateRefusal:
        """A class row that names several children is written under the token of every one of them. The share locks are taken
        in ascending child id order (so two such writers never wait for each other in a circle, and a revocation, which takes
        one exclusive lock, waits for or goes before all of them), and the first refusal stops the write."""
        tokens = []
        for child_id in sorted(joins):
            self._enter(tx, child_id)
            token = self.check_for_class(tx, child_id, class_session_id, joins[child_id])
            if isinstance(token, GateRefusal):
                return token
            tokens.append(token)
        return tuple(tokens)

    def holder_tokens(self, tx: Tx, child_ids: Iterable[str]) -> tuple[GateToken, ...]:
        """One token for every holder of a room segment (`006-voice` VOX-I3), in ascending child id order, once each."""
        tokens = []
        for child_id in sorted(set(child_ids)):
            self._enter(tx, child_id)
            tokens.append(self.token(tx, child_id))
        return tuple(tokens)

    def eligibility(self, tx: Tx, child_id: str, day: date, class_session_id: str | None = None) -> ClassEligibility:
        """`ClassRosterGate` (FAM-D29): a read, without a lock, of whether a roster child may be offered a place. The lease is
        what admits. A child's own lease on this class is the child's place."""
        gate = self._rows.peek(tx, child_id)
        if gate is None:
            return ClassEligibility(False, "unknown-child")
        if gate.consent is not Consent.GRANTED:
            return ClassEligibility(False, "consent-not-granted")
        if CORE not in gate.scopes or GROUP_SESSION not in gate.scopes:
            return ClassEligibility(False, "group-scope-missing")
        if gate.blocks:
            return ClassEligibility(False, "safety-block")
        lease = gate.lease
        if lease is not None:
            if lease.kind is LeaseKind.LESSON:
                return ClassEligibility(False, "in-a-lesson")
            if lease.session_id != class_session_id:
                return ClassEligibility(False, "in-another-class")
            return ClassEligibility(True, ELIGIBLE)
        if gate.class_remaining_s(day) < MIN_CLASS_START_S:
            return ClassEligibility(False, "no-class-minutes-left")
        return ClassEligibility(True, ELIGIBLE)

    def _enter(self, tx: Tx, child_id: str) -> None:
        """Moves a transaction that can to the scope of the next child whose gate it locks (the locks already taken stay)."""
        scope = learner_scope(child_id)
        if scope is not None and isinstance(tx, ChangesScope):
            tx.use_scope(scope)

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

    # --- tokens in a transaction of their own -----------------------------------------------------------------------

    @contextmanager
    def transaction(self, child_id: str, lock_timeout_s: float | None = None) -> Iterator[GateToken]:
        """A transaction holding the gate's share lock for the length of the block: for a writer that has nothing else to
        commit with the check (`006-voice`'s audio store). The token is valid only inside the block. It runs in the child's
        scope: the share lock is taken on that child's row and on no other's."""
        with self._db.begin(lock_timeout_s, scope=learner_scope(child_id)) as tx:
            yield self.token(tx, child_id)

    @contextmanager
    def holders_transaction(self, child_ids: Iterable[str],
                            lock_timeout_s: float | None = None) -> Iterator[tuple[GateToken, ...]]:
        """One transaction holding the share lock of every holder, taken in ascending child id order; the tokens come in that
        order and are valid only inside the block. It starts in the first holder's scope and moves to each next one's."""
        holders = sorted(set(child_ids))
        first = learner_scope(holders[0]) if holders else None
        with self._db.begin(lock_timeout_s, scope=first) as tx:
            yield self.holder_tokens(tx, holders)

    def audio_gate(self, child_id: str) -> AudioGate:
        return BoundGate(self, child_id)

    def class_audio_gate(self) -> ClassAudioGateService:
        """The multi-child variant of `audio_gate` that `006-voice` takes for room audio (`ClassAudioGate`)."""
        return ClassAudioGateService(self)

    def holders_gate(self, child_ids: Iterable[str]) -> MultiAudioGate:
        """`MultiAudioGate` for the holders of one room segment (VOX-I3: one token per holder)."""
        return BoundHolders(self, tuple(sorted(set(child_ids))))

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
                self._outbox.add(tx, TOPIC_SAFETY_ACK, SafetyAcknowledgement(gate.child_id, event.guardian_id, event.cause))

    @staticmethod
    def _token(tx: Tx, gate: ChildGate) -> GateToken:
        granted = gate.consent is Consent.GRANTED
        return GateToken(granted, gate.scopes if granted else frozenset(), gate.epoch,
                         gate.disclosure if granted else frozenset(), gate.child_id, tx, gate.consent.value)


class ClassAudioGateService:
    """`ClassAudioGate` as `006-voice` declares it (`voice.application.room_ports`): `transaction(child_ids)` is one transaction holding
    every named child's gate row share-locked in ascending id order and yielding one token per child (FAM-D29, FAM-D32, VOX-I3 for
    room audio).
    The shape is the voice port's; `holders_gate(ids)` is the same thing with the ids fixed."""

    def __init__(self, service: GateService) -> None:
        self._service = service

    def transaction(self, child_ids: Iterable[str]) -> AbstractContextManager[tuple[GateToken, ...]]:
        return self._service.holders_transaction(child_ids)


class BoundHolders:
    """`MultiAudioGate` for a fixed set of holders: `transaction()` yields one token per holder, in ascending id order."""

    def __init__(self, service: GateService, child_ids: tuple[str, ...]) -> None:
        self._service = service
        self._child_ids = child_ids

    def transaction(self) -> AbstractContextManager[tuple[GateToken, ...]]:
        return self._service.holders_transaction(self._child_ids)


class BoundGate:
    """`AudioGate` for one child (the port `006-voice` uses): `transaction()` yields a token read under the share lock."""

    def __init__(self, service: GateService, child_id: str) -> None:
        self._service = service
        self._child_id = child_id

    def transaction(self) -> AbstractContextManager[GateToken]:
        return self._service.transaction(self._child_id)
