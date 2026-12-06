"""Multi-writer protocol models over the real gate service (004-family T011; invariants FAM-P1 and FAM-P2).

`ProtocolWorld` is one learner's gate with the writers of every context around it: a writer takes a token in a transaction of
its own, writes through a repository that asks the token (A3), and commits; the account holder's change (a revocation, a deletion, a
grant, an update) holds the gate row `FOR UPDATE` until it commits; the revocation handler closes the lessons that are open
through the real outbox. Locks never block here: a transaction that would wait gets `LockTimeout` at once and the operation
reports "blocked", so that Hypothesis explores every interleaving instead of threads racing. The ghost record is what the
oracles read: the gate's committed changes with their commit sequence, and every committed write with its token.

`ProcessorWorld` is the same gate with outbound adapters built for one registry entry each and a recording processor behind
every adapter that checks, at the moment it receives data, that the transfer was permitted (FAM-P2). Synthetic data only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.application.revocation import OutboxRelay, RevocationHandler
from socratic_ai_tutor.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    ConsentChanged,
    EndpointMismatch,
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
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import (
    Consent,
    GrantConsent,
    LearnerGate,
    Party,
    RequestDeletion,
    RevokeConsent,
    UpdateConsent,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.fixtures.family.world import LEARNER, MODEL, NOTIFICATION, SHOWN, SPEECH, TRANSPORT, World

KIND_SCOPES = {"lesson": "core", "evidence": "core", "audio": "audio", "enrollment": "research", "closing": "core"}
DAY = date(2027, 1, 18)


@dataclass(frozen=True)
class Write:
    """A committed write of learner data, as the store saw it: who wrote, under which token, in which commit."""

    kind: str
    scope: str
    seq: int
    token_epoch: int
    token_tx: str | None
    own_tx: str
    epoch_at_start: int | None
    exempt: bool


class LearnerDataStore:
    """The fake of every context's learner-data repository: a write needs a token that its own transaction read, for this
    learner, with consent and the scope the write needs (A3, S1, S2). A lesson's repository trusts `check_for_commit` for the
    epoch the lesson started under: the store only records it, and the oracle reads it back."""

    def __init__(self) -> None:
        self.writes: list[Write] = []

    def write(self, tx, learner: str, kind: str, token: GateToken | None, *, epoch_at_start: int | None = None,
              exempt: bool = False) -> None:
        scope = KIND_SCOPES[kind]
        if not exempt:
            assert token is not None
            token.require(tx=tx, learner_id=learner, scope=scope)
        token_tx = None if token is None or token.tx is None else token.tx.tx_id
        token_epoch = -1 if token is None else token.consent_epoch
        tx.after_commit(lambda seq: self.writes.append(
            Write(kind, scope, seq, token_epoch, token_tx, tx.tx_id, epoch_at_start, exempt)))


@dataclass(frozen=True)
class GateChange:
    seq: int
    kind: str  # initial, granted, updated, revoked or deleted
    consent: str
    epoch: int
    scopes: frozenset[str]
    disclosure: frozenset[str] = frozenset()


@dataclass
class Writer:
    tx: object
    token: GateToken
    kind: str
    epoch_at_start: int | None = None
    wrote: bool = False


class ClosingCloser:
    """`001`'s close co-transaction as the revocation handler asks for it: the lease is released through the gate and the
    only thing written is the closing (S4). Raises `LockTimeout` while a writer holds the gate, so the relay retries."""

    def __init__(self, pw: ProtocolWorld) -> None:
        self._pw = pw

    def end_session(self, learner_id: str, session_id: str, reason: str) -> None:
        with self._pw.world.db.begin(0) as tx:
            self._pw.world.gates.release(tx, learner_id, session_id, 0)
            self._pw.store.write(tx, learner_id, "closing", None, exempt=True)


# The account holder's changes of consent (a guardian's for a minor's gate, the learner's own for an adult's), given the party that acts.
ADMIN_COMMANDS = {
    "revoke": lambda by: RevokeConsent(),
    "delete": lambda by: RequestDeletion(),
    "grant": lambda by: GrantConsent(frozenset({"core"}), "vpc-synthetic-2", SHOWN, frozenset(), by),
    "grant-audio": lambda by: GrantConsent(frozenset({"core", "audio"}), "vpc-synthetic-2", SHOWN, frozenset(), by),
    "update": lambda by: UpdateConsent(frozenset({"core", "audio"}), SHOWN, frozenset(), by),
    "update-core": lambda by: UpdateConsent(frozenset({"core"}), SHOWN, frozenset(), by),
}
KINDS_OF_CHANGE = {"revoke": "revoked", "delete": "deleted", "grant": "granted", "grant-audio": "granted",
                   "update": "updated", "update-core": "updated"}


class ProtocolWorld:
    def __init__(self, gate: LearnerGate | None = None, rows: tuple[RegistryRow, ...] | None = None,
                 band: AgeBand = AgeBand.MINOR) -> None:
        self.world = World(rows=rows)
        self.store = LearnerDataStore()
        self.changes: list[GateChange] = []
        self.writers: dict[int, Writer] = {}
        self.admin: tuple[object, str] | None = None
        self.ended: list[GateToken] = []
        handler = RevocationHandler(self.world.db, self.world.gate_rows, ClosingCloser(self))
        self.relay = OutboxRelay(self.world.outbox, {TOPIC_CONSENT: [handler.handle], TOPIC_DELETION: [handler.handle]})
        if gate is None:
            gate = LearnerGate.new(LEARNER, band)
            self.world.new_learner(LEARNER, band)
        else:
            self.world.put(gate)
        self.changes.append(GateChange(0, "initial", gate.consent.value, gate.epoch, gate.scopes, gate.disclosure))
        if gate.lease is not None and gate.lease.consent_epoch < gate.epoch:  # the change that outdated it announced itself (S: outbox)
            with self.world.db.begin() as tx:
                self.world.outbox.add(tx, TOPIC_CONSENT, ConsentChanged(LEARNER, gate.epoch, "updated"))

    @property
    def key(self) -> str:
        return f"gate:{LEARNER}"

    @property
    def account_holder(self) -> Party:
        """The party that holds the account of this learner's gate: a guardian of a minor, the learner themselves for an adult."""
        return self.world.holder(LEARNER)

    def committed(self) -> LearnerGate:
        return self.world.gate()

    # --- the writers ------------------------------------------------------------------------------------------------------

    def begin_writer(self, slot: int, kind: str) -> str:
        if slot in self.writers:
            return "busy"
        tx = self.world.db.begin(0)
        try:
            epoch_at_start = None
            if kind == "lesson":
                lease = self.committed().lease
                if lease is None:
                    tx.rollback()
                    return "no-lesson"
                outcome = self.world.gates.check_for_commit(tx, LEARNER, lease.session_id, lease.consent_epoch)
                if isinstance(outcome, GateRefusal):
                    tx.rollback()
                    return "refused"
                token, epoch_at_start = outcome, lease.consent_epoch
            else:
                token = self.world.gates.token(tx, LEARNER)
        except LockTimeout:
            tx.rollback()
            return "blocked"
        self.writers[slot] = Writer(tx, token, kind, epoch_at_start)
        return "ok"

    def write(self, slot: int) -> str:
        writer = self.writers.get(slot)
        if writer is None:
            return "idle"
        try:
            self.store.write(writer.tx, LEARNER, writer.kind, writer.token, epoch_at_start=writer.epoch_at_start)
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
        self.ended.append(writer.token)
        return "ok"

    def crash_writer(self, slot: int) -> str:
        writer = self.writers.pop(slot, None)
        if writer is None:
            return "idle"
        writer.tx.rollback()
        self.ended.append(writer.token)
        return "ok"

    def stale_write(self, kind: str) -> str:
        """A writer that kept a token from an earlier transaction and tries it in a new one (the CTI of FAM-P1)."""
        if not self.ended:
            return "none"
        stale = self.ended[-1]
        tx = self.world.db.begin(0)
        try:
            self.store.write(tx, LEARNER, kind, stale)
        except GateRefused:
            tx.rollback()
            return "refused"
        tx.commit()
        return "accepted"

    # --- the account holder's changes and the lessons -----------------------------------------------------------------------------

    def begin_admin(self, what: str) -> str:
        if self.admin is not None:
            return "busy"
        party = self.account_holder
        tx = self.world.db.begin(0)
        try:
            outcome = self.world.gates.apply(tx, LEARNER, ADMIN_COMMANDS[what](party))
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, Rejection):
            tx.rollback()
            return "rejected"
        tx.after_commit(lambda seq: self.changes.append(
            GateChange(seq, KINDS_OF_CHANGE[what], outcome.consent.value, outcome.epoch, outcome.scopes,
                       outcome.disclosure)))
        self.admin = (tx, what)
        return "ok"

    def commit_admin(self) -> str:
        if self.admin is None:
            return "idle"
        self.admin[0].commit()
        self.admin = None
        return "ok"

    def rollback_admin(self) -> str:
        if self.admin is None:
            return "idle"
        self.admin[0].rollback()
        self.admin = None
        return "ok"

    def start_lesson(self, session: str) -> str:
        tx = self.world.db.begin(0)
        try:
            outcome = self.world.gates.acquire_for_start(tx, LEARNER, session, 720)
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, GateRefusal):
            tx.rollback()
            return "refused"
        assert isinstance(outcome, GateGrant)
        tx.commit()
        return "ok"

    def pump(self) -> int:
        return self.relay.pump()

    def run(self, op: tuple) -> str | int:
        name, *args = op
        return getattr(self, name)(*args)

    def settle(self) -> None:
        """Everything in flight ends, and the relay runs until it has nothing to deliver (weak fairness of the relay)."""
        for slot in list(self.writers):
            self.commit_writer(slot)
        self.commit_admin()
        for _ in range(10):
            if not self.world.outbox.pending():
                break
            self.pump()


# --- the oracle of FAM-P1 --------------------------------------------------------------------------------------------------


def gate_state_before(pw: ProtocolWorld, seq: int) -> GateChange:
    return max((c for c in pw.changes if c.seq < seq), key=lambda c: c.seq)


def check_p1(pw: ProtocolWorld) -> None:
    """J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 of FAM-P1, read from the ghost record and the locks, never from the gate's own checks."""
    for w in pw.store.writes:
        if w.exempt:
            assert w.kind == "closing", "S4: an exempt write that is not the closing of a lesson"
            continue
        assert w.token_tx == w.own_tx, "S1, S2: a write under a token that its own transaction did not read"
        state = gate_state_before(pw, w.seq)
        assert state.consent == "granted", f"P: a {w.kind} write was committed after the consent was {state.consent}"
        assert w.scope in state.scopes, "S1: a write without the scope it needs"
        assert w.token_epoch == state.epoch, "S1: the token is not the gate's state at the commit"
        if w.epoch_at_start is not None:
            assert w.epoch_at_start == state.epoch, "S1: a lesson wrote under an epoch it did not start in"
    for earlier, later in zip(pw.changes, pw.changes[1:], strict=False):  # S3: a revocation or deletion raises the epoch by one
        if later.kind in ("revoked", "deleted"):
            assert later.epoch == earlier.epoch + 1
        assert later.seq > earlier.seq
    for token in pw.ended:  # S2: a token is invalid once its transaction has ended
        assert not token.current
    for writer in pw.writers.values():
        assert writer.token.current and writer.tx.is_open
    if pw.admin is not None:  # S3: the change holds the gate exclusively, so no writer holds it
        tx = pw.admin[0]
        assert pw.world.db.locks.holds(pw.key, tx.tx_id) == "exclusive"
        assert all(pw.world.db.locks.holds(pw.key, w.tx.tx_id) is None for w in pw.writers.values())


def check_p1_liveness(pw: ProtocolWorld) -> None:
    """(b), once everything in flight has ended and the relay has run dry: no lesson that started under an older consent
    is still open, and none is open for a learner whose consent is not granted."""
    pw.settle()
    gate = pw.committed()
    if gate.lease is not None:
        assert gate.consent is Consent.GRANTED and gate.lease.consent_epoch == gate.epoch, "a lesson of a revoked consent is open"


# --- FAM-P2 --------------------------------------------------------------------------------------------------------------


@dataclass
class Delivery:
    entry: ProcessorEntry
    purpose: str
    endpoint: str
    region: str


class RecordingProcessor:
    """What an adapter really sends to: it knows its own endpoint and region, and on every delivery it checks against the
    gate (the committed row, read while the sender's share lock holds it) that the account holder accepted exactly this."""

    def __init__(self, pw: ProcessorWorld, endpoint: str, region: str) -> None:
        self.pw, self.endpoint, self.region = pw, endpoint, region
        self.deliveries: list[Delivery] = []

    def receive(self, entry: ProcessorEntry, purpose: str) -> str:
        gate = self.pw.world.gate()
        assert gate.consent is Consent.GRANTED, "P: data reached a processor while consent was not granted"
        scope = scope_for(purpose)
        assert scope is not None and scope in gate.scopes, "P: data reached a processor for a purpose without its scope"
        assert entry.hash in gate.disclosure, "P: data reached a processor the account holder did not accept"
        accepted = self.pw.accepted[entry.hash]
        assert accepted == entry, "S1: the entry that was accepted is not the entry of the adapter (edited in place)"
        assert self.endpoint in accepted.endpoints and self.region == accepted.region, \
            "P: the data went to an endpoint or a country that the accepted entry does not name"
        self.deliveries.append(Delivery(entry, purpose, self.endpoint, self.region))
        return "received"


@dataclass
class Adapter:
    name: str
    guard: ProcessorGuard
    processor: RecordingProcessor


VENDOR_REGIONS = ("region-a", "region-b", "region-c")


def speech_entry(region: str) -> ProcessorEntry:
    return ProcessorEntry("Speech platform (open)", "Vendor Inc.", region, (f"{region}.stt.example", f"{region}.tts.example"),
                          SPEECH.purpose, SPEECH.data_categories, SPEECH.retention)


class ProcessorWorld(ProtocolWorld):
    """Adapters for the speech vendor (in any region it has moved to), the model provider, the audio platform, the notification provider
    and the vision provider: the processors of the redefined product (FAM-D11)."""

    def __init__(self, gate: LearnerGate | None = None, band: AgeBand = AgeBand.MINOR) -> None:
        super().__init__(gate, rows=(), band=band)
        self.accepted: dict[str, ProcessorEntry] = {}
        self.adapters: dict[str, Adapter] = {}
        self.transfers = 0
        for entry, scopes in ((speech_entry("region-a"), {"core"}), (MODEL, {"core"}), (TRANSPORT, {"core"}), (NOTIFICATION, {"core"}),
                              (_vision_entry(), {"vision"})):
            self.world.registry.register(RegistryRow(entry, frozenset(scopes)))
        self.add_adapter("speech", speech_entry("region-a"))
        self.add_adapter("model", MODEL)
        self.add_adapter("transport", TRANSPORT)
        self.add_adapter("notice", NOTIFICATION)
        self.add_adapter("vision", _vision_entry())

    def add_adapter(self, name: str, entry: ProcessorEntry) -> Adapter:
        self.accepted.setdefault(entry.hash, entry)
        processor = RecordingProcessor(self, entry.endpoints[0], entry.region)
        adapter = Adapter(name, ProcessorGuard(entry, endpoints=(entry.endpoints[0],), region=entry.region), processor)
        self.adapters[name] = adapter
        return adapter

    def required(self) -> frozenset[str]:
        return self.world.registry.required_for(frozenset({"core"}))

    def transfer(self, name: str, purpose: str) -> str:
        adapter = self.adapters.get(name)
        if adapter is None:
            return "none"
        try:
            with self.world.db.begin(0) as tx:
                token = self.world.gates.token(tx, LEARNER)
                adapter.guard.call(token, purpose, lambda: adapter.processor.receive(adapter.guard.entry, purpose))
        except LockTimeout:
            return "blocked"
        except ProcessorNotPermitted:
            return "refused"
        self.transfers += 1
        return "sent"

    def vendor_moves(self, region: str) -> str:
        """The vendor starts processing in another region: a new entry, registered, and a second adapter for it (the process
        for the old entry may still be running)."""
        entry = speech_entry(region)
        self.world.registry.register(RegistryRow(entry, frozenset({"core"})))
        self.add_adapter(f"speech-{region}", entry)
        return "moved"

    def retire_old(self) -> str:
        self.world.registry.retire(speech_entry("region-a").hash)
        return "retired"

    def reconsent(self, with_audio: bool) -> str:
        """The account holder accepts exactly what the registry now requires for the scopes: a grant if there is no consent, an
        update if there is."""
        scopes = frozenset({"core", "audio"} if with_audio else {"core"})
        party = self.account_holder
        tx = self.world.db.begin(0)
        try:
            if self.committed().consent is Consent.GRANTED:
                command = UpdateConsent(scopes, self.required(), self.required(), party)
            else:
                command = GrantConsent(scopes, "vpc-synthetic-3", self.required(), self.required(), party)
            outcome = self.world.gates.apply(tx, LEARNER, command)
        except LockTimeout:
            tx.rollback()
            return "blocked"
        if isinstance(outcome, Rejection):
            tx.rollback()
            return "rejected"
        tx.after_commit(lambda seq: self.changes.append(GateChange(
            seq, "updated", outcome.consent.value, outcome.epoch, outcome.scopes, outcome.disclosure)))
        tx.commit()
        return "ok"

    def misconfigured(self, name: str) -> str:
        """An adapter configured for an endpoint that its entry does not name must not start."""
        adapter = self.adapters.get(name)
        if adapter is None:
            return "none"
        entry = adapter.guard.entry
        try:
            guard = ProcessorGuard(entry, endpoints=("elsewhere.example",), region=entry.region)
        except EndpointMismatch:
            return "stopped"
        rogue = Adapter("rogue", guard, RecordingProcessor(self, "elsewhere.example", entry.region))
        self.adapters["rogue"] = rogue
        return "started"


def _vision_entry() -> ProcessorEntry:
    from tests.fixtures.family.world import VISION

    return VISION


def check_p2(pw: ProcessorWorld) -> None:
    """J = P ∧ S1 ∧ S2 ∧ S4 ∧ S5, besides FAM-P1's. P itself is asserted by the recording processors at every delivery."""
    check_p1(pw)
    for adapter in pw.adapters.values():
        entry = adapter.guard.entry
        assert pw.accepted[entry.hash] == entry, "S1: an entry's hash names one content"
        assert adapter.processor.endpoint in entry.endpoints and adapter.processor.region == entry.region, \
            "S5: an adapter calls what its entry names"
    for earlier, later in zip(pw.changes, pw.changes[1:], strict=False):  # S2: the disclosure changes only with a consent event
        if later.disclosure != earlier.disclosure:
            assert later.epoch == earlier.epoch + 1, "S2: the disclosure changed without the epoch moving"
