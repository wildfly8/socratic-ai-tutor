"""A live class's multi-writer protocol over the real gate service (004-family FAM-2026-12-02; invariants FAM-P1 (a'), (b'), S1, S4
and FAM-P2 S6).

`ClassWorld` is one class with several children, each with a gate of their own and a class lease, and the writers of `011`'s class
store around them: a writer takes the class token of every child its row names in one transaction of its own (`class_tokens`: the
share locks in ascending child id order), writes through a store that asks every token (A3), and commits; a guardian's change on
one child holds that child's gate row `FOR UPDATE` until it commits; the revocation handler removes the changed child from the
class through the real outbox and a `ClassParticipation` that releases the lease and writes only the removal (S4), and the class goes
on for everyone else. Locks never block here: a transaction that would wait gets `LockTimeout` at once and the operation reports
"blocked". The ghost record is what the oracle reads: each child's committed changes with their commit sequence, every committed
row with its tokens, and the order in which each transaction took the gates' share locks. Synthetic data only.

`TrackWorld` is the shared-tablet side (FAM-P2 S6): a room track whose holders are some children, sent to a recording fake processor
under the tokens of every holder.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise

from arkacademy.family.adapters.locks import LockTimeout
from arkacademy.family.application.revocation import OutboxRelay, RevocationHandler
from arkacademy.family.contracts import (
    CLASS_PURPOSES,
    TOPIC_CONSENT,
    TOPIC_DELETION,
    ConsentChanged,
    GateGrant,
    GateRefusal,
    GateRefused,
    GateToken,
    ProcessorEntry,
    ProcessorGuard,
    ProcessorNotPermitted,
    RegistryRow,
    scope_for,
)
from arkacademy.family.domain.child_gate import (
    ChildGate,
    Consent,
    GrantConsent,
    Lease,
    LeaseKind,
    LedgerDay,
    RequestDeletion,
    RevokeConsent,
    UpdateConsent,
)
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import LearnerScope
from tests.fixtures.family.world import SHOWN, World
from tests.property.family.protocol import GateChange

CLASS = "class-session-synthetic-1"
CHILDREN = ("child-a", "child-b", "child-c")
DAY = date(2027, 1, 18)
BOTH = frozenset({"core", "group_session"})

ADMIN = {
    "revoke": lambda: RevokeConsent(),
    "delete": lambda: RequestDeletion(),
    "regrant": lambda: GrantConsent(BOTH, "vpc-synthetic-2", SHOWN, frozenset()),
    "drop-group": lambda: UpdateConsent(frozenset({"core"}), SHOWN, frozenset()),
    "keep-group": lambda: UpdateConsent(BOTH | {"audio"}, SHOWN, frozenset()),
}
KIND = {"revoke": "revoked", "delete": "deleted", "regrant": "granted", "drop-group": "updated", "keep-group": "updated"}


@dataclass(frozen=True)
class Row:
    """A committed row of the class store: the children it names, the token each was written under, and the commit."""

    kind: str  # "row" or "removal"
    children: tuple[str, ...]
    seq: int
    tokens: tuple[tuple[str, int, str | None, str], ...]  # (child, token epoch, token tx id, own tx id)
    joined: tuple[tuple[str, int], ...]  # (child, epoch at join)
    exempt: bool


class ClassStore:
    """The fake of `011`'s class store: a row that names children needs a token of every one of them from its own transaction,
    for that child, with consent, the `group_session` scope and the epoch the child joined under (A3, S1, S2)."""

    def __init__(self) -> None:
        self.rows: list[Row] = []

    def write(self, tx, children: tuple[str, ...], tokens: tuple[GateToken, ...], joined: dict[str, int], *,
              exempt: bool = False) -> None:
        if not exempt:
            assert len(tokens) == len(children)
            for token, child in zip(tokens, children, strict=True):
                token.require(tx=tx, child_id=child, scope="group_session", epoch=joined[child])
        held = tuple((t.child_id or "", t.consent_epoch, None if t.tx is None else t.tx.tx_id, tx.tx_id) for t in tokens)
        epochs = tuple(sorted(joined.items()))
        kind = "removal" if exempt else "row"
        tx.after_commit(lambda seq: self.rows.append(Row(kind, children, seq, held, epochs, exempt)))


@dataclass
class ClassWriter:
    tx: object
    children: tuple[str, ...]
    tokens: tuple[GateToken, ...]
    joined: dict[str, int]
    wrote: bool = False


class _Participation:
    """`011`'s `ClassParticipation.remove` as the revocation handler calls it: the child leaves the floor and the roster, the
    lease is released through the gate, and the only row written is the removal that names the child (S4). The class goes on."""

    def __init__(self, cw: ClassWorld) -> None:
        self._cw = cw

    def remove(self, child_id: str, class_session_id: str, reason: str) -> None:
        cw = self._cw
        with cw.world.db.begin(0, scope=LearnerScope(child_id)) as tx:
            cw.world.gates.release(tx, child_id, class_session_id, 0)
            cw.store.write(tx, (child_id,), (), {child_id: cw.joined.get(child_id, -1)}, exempt=True)
        cw.removed.add(child_id)
        cw.joined.pop(child_id, None)


class _EndsNoClass:
    """`001`'s lesson closer, which a class never needs: ending a session is ending a lesson, and a change of one child's consent
    removes that child from the class and never ends the class (b'). Reaching it for a class lease is a defect."""

    def end_session(self, child_id: str, session_id: str, reason: str) -> None:
        raise AssertionError("(b'): a change of one child's consent ended the class's session")


class ClassWorld:
    def __init__(self, gates: dict[str, ChildGate] | None = None, rows: tuple[RegistryRow, ...] | None = ()) -> None:
        self.world = World(rows=rows)
        self.store = ClassStore()
        self.changes: dict[str, list[GateChange]] = {}
        self.joined: dict[str, int] = {}  # the epoch each child in the class joined under (`011` keeps it)
        self.removed: set[str] = set()
        self.writers: dict[int, ClassWriter] = {}
        self.admin: tuple[str, object, str] | None = None
        self.ended: list[GateToken] = []
        self.lock_orders: dict[str, list[str]] = {}
        real = self.world.gate_rows.read_shared

        def spy(tx, child_id):
            self.lock_orders.setdefault(tx.tx_id, []).append(child_id)
            return real(tx, child_id)

        self.world.gate_rows.read_shared = spy  # type: ignore[method-assign]
        handler = RevocationHandler(self.world.db, self.world.gate_rows, _EndsNoClass(), _Participation(self))
        self.relay = OutboxRelay(self.world.outbox, {TOPIC_CONSENT: [handler.handle], TOPIC_DELETION: [handler.handle]})
        for child, gate in (gates or {c: self.fresh_gate(c) for c in CHILDREN[:2]}).items():
            self.world.put(gate)
            self.changes[child] = [GateChange(0, "initial", gate.consent.value, gate.epoch, gate.scopes, gate.disclosure)]
            if gate.lease is not None and gate.lease.kind is LeaseKind.CLASS:
                self.joined[child] = gate.lease.consent_epoch
                if gate.lease.consent_epoch < gate.epoch:  # the change that outdated it announced itself
                    with self.world.db.begin() as tx:
                        self.world.outbox.add(tx, TOPIC_CONSENT, ConsentChanged(child, gate.epoch, "updated"))

    @staticmethod
    def fresh_gate(child: str, *, epoch: int = 1, joined: bool = True, scopes: frozenset[str] = BOTH) -> ChildGate:
        lease = Lease(CLASS, DAY, 2700, epoch, LeaseKind.CLASS) if joined else None
        ledger = (LedgerDay(DAY, None, 0, 3600, 0),) if joined else ()
        return ChildGate(child, Consent.GRANTED, scopes, "vpc-synthetic-1", SHOWN, epoch, frozenset(), lease, ledger, 1200, 3600, ())

    def committed(self, child: str) -> ChildGate:
        return self.world.gate(child)

    # --- the writers of the class store ------------------------------------------------------------------------------------

    def begin_writer(self, slot: int, children: tuple[str, ...]) -> str:
        if slot in self.writers:
            return "busy"
        named = tuple(sorted(c for c in set(children) if c in self.changes))
        if not named:
            return "idle"
        tx = self.world.db.begin(0, scope=LearnerScope(named[0]))
        joins = {c: self.joined.get(c, -1) for c in named}
        try:
            outcome = self.world.gates.class_tokens(tx, CLASS, joins)
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, GateRefusal):
            tx.rollback()
            return "refused"
        self.writers[slot] = ClassWriter(tx, named, outcome, joins)
        return "ok"

    def write(self, slot: int) -> str:
        writer = self.writers.get(slot)
        if writer is None:
            return "idle"
        try:
            self.store.write(writer.tx, writer.children, writer.tokens, writer.joined)
        except GateRefused:
            self.crash_writer(slot)
            return "refused"
        writer.wrote = True
        return "ok"

    def commit_writer(self, slot: int) -> str:
        writer = self.writers.pop(slot, None)
        if writer is None:
            return "idle"
        writer.tx.commit()
        self.ended.extend(writer.tokens)
        return "ok"

    def crash_writer(self, slot: int) -> str:
        writer = self.writers.pop(slot, None)
        if writer is None:
            return "idle"
        writer.tx.rollback()
        self.ended.extend(writer.tokens)
        return "ok"

    def stale_write(self, child: str) -> str:
        """A writer that kept a token of one child from an earlier transaction and tries it in a new one (FAM-P1's CTI for classes)."""
        mine = [t for t in self.ended if t.child_id == child]
        if not mine:
            return "none"
        tx = self.world.db.begin(0, scope=LearnerScope(child))
        try:
            self.store.write(tx, (child,), (mine[-1],), {child: self.joined.get(child, 0)})
        except GateRefused:
            tx.rollback()
            return "refused"
        tx.commit()
        return "accepted"

    # --- the guardians' changes, the joins and the relay ---------------------------------------------------------------------

    def begin_admin(self, child: str, what: str) -> str:
        if self.admin is not None or child not in self.changes:
            return "busy"
        tx = self.world.db.begin(0, scope=LearnerScope(child))
        try:
            outcome = self.world.gates.apply(tx, child, ADMIN[what]())
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, Rejection):
            tx.rollback()
            return "rejected"
        tx.after_commit(lambda seq: self.changes[child].append(
            GateChange(seq, KIND[what], outcome.consent.value, outcome.epoch, outcome.scopes, outcome.disclosure)))
        self.admin = (child, tx, what)
        return "ok"

    def commit_admin(self) -> str:
        if self.admin is None:
            return "idle"
        self.admin[1].commit()
        self.admin = None
        return "ok"

    def rollback_admin(self) -> str:
        if self.admin is None:
            return "idle"
        self.admin[1].rollback()
        self.admin = None
        return "ok"

    def join(self, child: str) -> str:
        if child not in self.changes:
            return "idle"
        tx = self.world.db.begin(0, scope=LearnerScope(child))
        try:
            outcome = self.world.gates.acquire_class_lease(tx, child, CLASS, 2700)
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, GateRefusal):
            tx.rollback()
            return "refused"
        assert isinstance(outcome, GateGrant)
        tx.commit()
        self.joined[child] = outcome.consent_epoch
        self.removed.discard(child)
        return "ok"

    def pump(self) -> int:
        return self.relay.pump()

    def run(self, op: tuple) -> str | int:
        name, *args = op
        return getattr(self, name)(*args)

    def settle(self) -> None:
        for slot in list(self.writers):
            self.commit_writer(slot)
        self.commit_admin()
        for _ in range(10):
            if not self.world.outbox.pending():
                break
            self.pump()


# --- the oracle of FAM-P1 for classes ---------------------------------------------------------------------------------------


def state_before(cw: ClassWorld, child: str, seq: int) -> GateChange:
    return max((c for c in cw.changes[child] if c.seq < seq), key=lambda c: c.seq)


def check_class_p1(cw: ClassWorld) -> None:
    """J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 of FAM-P1 with its class extension, from the ghost record and the locks, never from the gate's
    own checks."""
    for row in cw.store.rows:
        if row.exempt:  # S4: the removal writes nothing but the removal, and names one child
            assert row.kind == "removal" and len(row.children) == 1 and row.tokens == ()
            continue
        assert row.children == tuple(sorted(row.children)) and len(set(row.children)) == len(row.children)
        assert [t[0] for t in row.tokens] == list(row.children), "S1: a row naming several children needs the token of each"
        joined = dict(row.joined)
        for child, token_epoch, token_tx, own_tx in row.tokens:
            assert token_tx == own_tx, "S1, S2: a write under a token that its own transaction did not read"
            state = state_before(cw, child, row.seq)
            assert state.consent == "granted", f"(a'): a class row naming {child} was committed after the consent was {state.consent}"
            assert "group_session" in state.scopes, "(a'): a class row after group_session was removed"
            assert token_epoch == state.epoch, "S1: the token is not the child's gate state at the commit"
            assert joined[child] == state.epoch, "S1: a child wrote under an epoch they did not join in"
    for order in cw.lock_orders.values():  # S1: the share locks of a row naming several children, in ascending order
        assert order == sorted(order), "S1: the locks were not taken in ascending child id order"
    for changes in cw.changes.values():  # S3: a revocation or deletion raises the epoch by one
        for earlier, later in pairwise(changes):
            if later.kind in ("revoked", "deleted"):
                assert later.epoch == earlier.epoch + 1
            assert later.seq > earlier.seq
    for token in cw.ended:  # S2
        assert not token.current
    for writer in cw.writers.values():
        assert all(t.current for t in writer.tokens) and writer.tx.is_open
    if cw.admin is not None:  # S3: the change holds that child's gate exclusively, so no writer holds it
        child, tx, _ = cw.admin
        assert cw.world.db.locks.holds(f"gate:{child}", tx.tx_id) == "exclusive"
        assert all(cw.world.db.locks.holds(f"gate:{child}", w.tx.tx_id) is None for w in cw.writers.values())


def check_class_p1_liveness(cw: ClassWorld) -> None:
    """(b'): once everything in flight has ended and the relay has run dry, no child whose consent or class scope changed since
    they joined is still in the class, and a child whose consent did not change is still there (the class goes on)."""
    cw.settle()
    for child in cw.changes:
        gate = cw.committed(child)
        if gate.lease is None:
            continue
        assert gate.consent is Consent.GRANTED and "group_session" in gate.scopes and gate.lease.consent_epoch == gate.epoch, \
            "a child of a consent that changed is still in the class"
    for child, epoch in list(cw.joined.items()):
        gate = cw.committed(child)
        if gate.epoch == epoch and gate.consent is Consent.GRANTED:
            assert gate.lease is not None and gate.lease.session_id == CLASS, "an unaffected child was removed from the class"


# --- FAM-P2 S6: the tracks of a shared room ---------------------------------------------------------------------------------


CONFERENCE = ProcessorEntry("Conference platform", "Synthetic Conferencing Ltd", "kr", ("room.synthetic.example",),
                            "carrying a class's audio", ("class audio",))
RECOGNIZER = ProcessorEntry("Class speech", "Synthetic Speech Ltd", "kr", ("stt.class.synthetic.example",),
                            "recognition of a class track", ("class audio", "transcripts"))


@dataclass
class TrackDelivery:
    entry: ProcessorEntry
    purpose: str
    holders: tuple[str, ...]


@dataclass
class RecordingClassProcessor:
    """What a class adapter really sends to: on every delivery it checks against the committed gate of every holder of the track
    that the guardian accepted exactly this entry for this class purpose (FAM-P2 P, S6)."""

    tw: TrackWorld
    deliveries: list[TrackDelivery] = field(default_factory=list)

    def receive(self, entry: ProcessorEntry, purpose: str, holders: tuple[str, ...]) -> str:
        assert holders, "S6: a track with no assignment was sent"
        assert purpose in CLASS_PURPOSES
        for child in holders:
            gate = self.tw.world.gate(child)
            assert gate.consent is Consent.GRANTED, "P: a child's data reached a processor while consent was not granted"
            scope = scope_for(purpose)
            assert scope is not None and scope in gate.scopes, "P: a class track reached a processor for a child without group_session"
            assert entry.hash in gate.disclosure, "P: a class track reached a processor that a holder's guardian did not accept"
        self.deliveries.append(TrackDelivery(entry, purpose, holders))
        return "received"


class TrackWorld:
    """Several children's gates, a conference adapter and a recognizer built for one entry each, and a recording processor behind
    each. `send(adapter, purpose, holders)` is what `006-voice` does for a room track: one token per holder, in one transaction,
    and the adapter sends only if `permits_all` holds (S6)."""

    def __init__(self, gates: dict[str, ChildGate]) -> None:
        self.world = World(rows=())
        self.sent = 0
        for gate in gates.values():
            self.world.put(gate)
        self.processor = RecordingClassProcessor(self)
        self.guards = {
            "conference": ProcessorGuard(CONFERENCE, endpoints=CONFERENCE.endpoints, region=CONFERENCE.region),
            "speech": ProcessorGuard(RECOGNIZER, endpoints=RECOGNIZER.endpoints, region=RECOGNIZER.region),
        }
        for entry in (CONFERENCE, RECOGNIZER):
            self.world.registry.register(RegistryRow(entry, frozenset({"group_session"})))

    def send(self, adapter: str, purpose: str, holders: tuple[str, ...]) -> str:
        guard = self.guards[adapter]
        try:
            with self.world.gates.holders_transaction(holders, 0) as tokens:
                guard.call_all(tokens, purpose, lambda: self.processor.receive(guard.entry, purpose, tuple(sorted(set(holders)))))
        except LockTimeout:
            return "blocked"
        except ProcessorNotPermitted:
            return "refused"
        self.sent += 1
        return "sent"

    def change(self, child: str, what: str) -> str:
        tx = self.world.db.begin(0, scope=LearnerScope(child))
        outcome = self.world.gates.apply(tx, child, ADMIN[what]())
        if isinstance(outcome, Rejection):
            tx.rollback()
            return "rejected"
        tx.commit()
        return "ok"


def disclosed_gate(child: str, *, group: bool = True, granted: bool = True, hashes: frozenset[str] | None = None,
                   epoch: int = 1) -> ChildGate:
    """A gate whose guardian accepted the two class entries (or `hashes`), with or without `group_session`."""
    shown = frozenset({CONFERENCE.hash, RECOGNIZER.hash}) if hashes is None else hashes
    scopes = BOTH if group else frozenset({"core"})
    if not granted:
        return ChildGate(child, Consent.REVOKED, frozenset(), None, frozenset(), epoch + 1)
    return ChildGate(child, Consent.GRANTED, scopes, "vpc-synthetic-1", shown, epoch)
