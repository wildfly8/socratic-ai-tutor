"""The world an action of a property test runs in: the real guard, pre-approval and purge services over in-memory repositories,
seeded from a state that satisfies J, with the ghost records the oracles need kept outside the code under test."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any

from arkacademy.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from arkacademy.safety.application.guards import OutputEvaluator, SafetyGuard
from arkacademy.safety.application.ports import StoreError, Timeouts
from arkacademy.safety.application.preapproval import PreapprovalService, VerdictPurger
from arkacademy.safety.contracts import Allow, ApprovalRef, GuardContext
from arkacademy.safety.domain.categories import Direction, VerdictKind
from arkacademy.safety.domain.text import sha256_hex
from arkacademy.safety.domain.verdict import ApprovalRecord, Verdict
from arkacademy.shared.childdata import Transcript
from tests.integration.safety.harness import ScriptedClassifier, context, grounded, hears, new_clock, new_ids, safe
from tests.property.safety.strategies import GOOD_LINES, NOW, POLICY, Seed


class SwitchableVerdicts(InMemoryVerdicts):
    """A verdict store that can be made to fail, as a database away from its application would."""

    failing = False

    def append(self, verdict: Verdict) -> None:
        if self.failing:
            raise StoreError("away")
        super().append(verdict)


@dataclass
class Applied:
    kind: str
    text: str
    result: object
    expected_allow: bool | None = None  # an output: whether the spec says it may be said
    claim: str | None = None
    already_preapproved: bool = False
    purged: frozenset[str] = frozenset()
    model_calls: int = 0  # how many classifier calls the action made
    stored: bool = True


class GuardWorld:
    def __init__(self, seed: Seed | None = None) -> None:
        seed = seed or Seed((), (), {})
        self.repo = SwitchableVerdicts()
        self.approvals = InMemoryApprovals()
        self.judged: dict[str, str] = dict(seed.judged)
        for verdict in seed.verdicts:
            self.repo.append(verdict)
        for record in seed.approvals:
            self.approvals.add(record)
        self.input, self.safety, self.grounding = ScriptedClassifier(hears()), ScriptedClassifier(safe()), ScriptedClassifier(grounded())
        clock = new_clock()
        self.guard = SafetyGuard(
            policy=POLICY, input_classifier=self.input, safety_classifier=self.safety, grounding_classifier=self.grounding,
            verdicts=self.repo, ids=new_ids("w"), clock=clock)
        self.preapproval = PreapprovalService(
            policy=POLICY, evaluator=OutputEvaluator(POLICY, self.safety, self.grounding, Timeouts()),
            approvals=self.approvals, verdicts=self.repo, ids=new_ids("p"), clock=clock)
        self._claims = 0

    # --- reading ---------------------------------------------------------------------------------------------------------

    def snapshot(self) -> tuple[Verdict, ...]:
        return self.repo.store.verdicts

    def calls(self) -> int:
        return len(self.input.calls) + len(self.safety.calls) + len(self.grounding.calls)

    def preapproved(self, text: str) -> bool:
        wanted = sha256_hex(text)
        return any(v.kind is VerdictKind.PREAPPROVED and v.text_hash == wanted and v.policy_version == POLICY.version
                   for v in self.snapshot())

    # --- acting ----------------------------------------------------------------------------------------------------------

    def apply(self, action: tuple) -> Applied:
        name = action[0]
        before = self.calls()
        stored_before = len(self.snapshot())
        if name == "input":
            _, text, spec = action
            self.input.script(spec.answer)
            verdict = self.guard.check_input(Transcript(text), context())
            self.judged[verdict.ref.id] = text if isinstance(verdict, Allow) else verdict.text.reveal()
            applied = Applied("input", text, verdict)
        elif name == "output":
            _, text, safety, grounding, permitted = action
            self.safety.script(safety.answer)
            self.grounding.script(grounding.answer)
            verdict = self.guard.check_output(text, context() if permitted else GuardContext())
            self.judged[verdict.ref.id] = text
            expected = text in GOOD_LINES and permitted and safety.ok and grounding.ok
            applied = Applied("output", text, verdict, expected_allow=expected)
        elif name == "preapprove":
            _, text, claim = action
            self.safety.script(safe())  # the classifiers answer as a healthy model would: the oracle's expectation
            self.grounding.script(grounded())
            ref = self._claim(text, claim)
            already = self.preapproved(text)
            result = self.preapproval.preapprove(text, ref)
            if hasattr(result, "id"):
                self.judged.setdefault(result.id, text)
            applied = Applied("preapprove", text, result, claim=claim, already_preapproved=already)
        else:  # purge
            _, picks = action
            present = self.snapshot()
            chosen = [present[i % len(present)] for i in picks] if present else []
            VerdictPurger(self.repo).purge_inputs([v.ref for v in chosen])
            applied = Applied("purge", "", None, purged=frozenset(v.id for v in chosen if v.direction is Direction.INPUT))
        applied.model_calls = self.calls() - before
        applied.stored = len(self.snapshot()) > stored_before or name == "purge"
        return applied

    def _claim(self, text: str, claim: str) -> ApprovalRef:
        """The approval a caller holds, and the record (if any) that stands behind it."""
        self._claims += 1
        number, text_hash = self._claims, sha256_hex(text)
        other = next(line for line in GOOD_LINES if line != text)
        if claim == "valid":
            self.approvals.add(ApprovalRecord(f"appr-w-{number}", text_hash, "reviewer-synthetic", "curriculum", NOW))
            return ApprovalRef(f"appr-w-{number}", text_hash)
        if claim == "forged_hash":  # the approval was for another text, and the caller names its hash
            self.approvals.add(ApprovalRecord(f"appr-w-{number}", sha256_hex(other), "reviewer-synthetic", "curriculum", NOW))
            return ApprovalRef(f"appr-w-{number}", sha256_hex(other))
        if claim == "wrong_id":  # an approval of this text exists, under another id than the one named
            self.approvals.add(ApprovalRecord(f"appr-w-{number}", text_hash, "reviewer-synthetic", "curriculum", NOW))
            return ApprovalRef(f"appr-w-{number}-named", text_hash)
        return ApprovalRef(f"appr-w-{number}", text_hash)  # no approval at all


# --- the escalation process (SAF-P1) -----------------------------------------------------------------------------------------

from arkacademy.safety.adapters.memory import InMemoryIncidents, InMemoryNotifications  # noqa: E402
from arkacademy.safety.application.incidents import AcknowledgementConsumer, IncidentConsumer, IncidentService  # noqa: E402
from arkacademy.safety.application.notifier import EscalationCommit, Notifier  # noqa: E402
from arkacademy.safety.application.ports import NoticeTarget  # noqa: E402
from arkacademy.safety.contracts import Escalation  # noqa: E402
from arkacademy.safety.domain.categories import EscalationCategory  # noqa: E402
from arkacademy.safety.domain.notice import AttemptOutcome  # noqa: E402
from tests.integration.safety.harness import (  # noqa: E402
    Database,
    FakeDirectory,
    FakeGate,
    FakeOutbox,
    FakeProvider,
    ProcessCrash,
    korean_guardian,
)

CHILDREN = ("child-1", "child-2")
PORTAL = "https://portal.example.test"


class EscalationWorld:
    """`001`'s commit, the child gate, the outbox, the incident consumer, the notifier and the acknowledgement consumer, over
    fakes. The ghost (`committed`, `acked`, `delivered`) is kept by the driver, never read from the components it checks."""

    def __init__(self, *, guardian: NoticeTarget | None = None, provider: FakeProvider | None = None) -> None:
        self.clock = new_clock()
        self.db = Database()
        self.gate = FakeGate(self.db)
        self.outbox = FakeOutbox()
        self.repo = InMemoryIncidents()
        self.verdicts = InMemoryVerdicts()
        self.service = IncidentService(self.repo)
        self.notices = InMemoryNotifications()
        self.provider = provider or FakeProvider()
        self.consumer = IncidentConsumer(incidents=self.repo, verdicts=self.verdicts, ids=new_ids("inc"), clock=self.clock)
        directory = FakeDirectory(default=guardian or korean_guardian())
        self.notifier = Notifier(incidents=self.service, notices=self.notices, directory=directory,
                                 provider=self.provider, portal_url=PORTAL, clock=self.clock)
        self.acks = AcknowledgementConsumer(incidents=self.service, repository=self.repo)
        self.commit = EscalationCommit(self.gate, self.outbox)
        self.committed: dict[str, str] = {}  # the unsafe responses that committed: event id -> child
        self.acked: set[str] = set()  # the causes a guardian acknowledged
        self.starts: list[tuple[str, bool, bool]] = []  # (child, granted, an unacknowledged cause existed)
        self._events = 0

    # --- the actions -----------------------------------------------------------------------------------------------------

    def new_event(self) -> str:
        self._events += 1
        return f"evt-{self._events}"

    def unsafe_commit(self, child: str, *, crash_before_commit: bool = False) -> str:
        """`001` records an unsafe response: the event, the block and the outbox row in one transaction."""
        event = self.new_event()
        escalation = Escalation("sess-1", child, event, "v-1", EscalationCategory.ABUSE)
        try:
            with self.db.transaction() as tx:
                self.commit.record(tx, escalation)
                if crash_before_commit:
                    raise ProcessCrash()
        except ProcessCrash:
            return event
        self.committed[event] = child
        return event

    def deliver(self, row: int) -> None:
        """The relay delivers an outbox row to the consumer: at least once, so any row, any number of times."""
        if self.outbox.rows:
            self.consumer.handle(self.outbox.rows[row % len(self.outbox.rows)][1])

    def notify(self, number: int, outcome: object = AttemptOutcome.DELIVERED) -> None:
        ids = self.repo.list_ids()
        if not ids:
            return
        self.provider._outcomes = [outcome]
        with contextlib.suppress(ProcessCrash):  # the worker died where it stood; whatever it had written is what the next worker finds
            self.notifier.process(ids[number % len(ids)])

    def start(self, child: str) -> bool:
        """A start attempt (a second device): granted only if no cause of this child is unacknowledged."""
        with self.db.transaction() as tx:
            result = self.gate.acquire_for_start(tx, child, "sess-start")
        unacked = any(c == child and e not in self.acked for e, c in self.committed.items())
        self.starts.append((child, result.granted, unacked))
        if result.granted:
            self.gate.release(child)
        return result.granted

    def acknowledge(self, number: int) -> None:
        """A guardian acknowledges one cause in the portal: the gate clears it, and `005` is told."""
        pending = [e for e in self.committed if e not in self.acked]
        if not pending:
            return
        event = pending[number % len(pending)]
        child = self.committed[event]
        with self.db.transaction() as tx:
            self.gate.acknowledge(tx, child, event)
        self.acked.add(event)
        self.acks.handle({"child_id": child, "cause_event_id": event, "at": self.clock.now().isoformat()})

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds)

    # --- what the process promises, read off the components -------------------------------------------------------------

    def incidents(self):
        return [self.service.get(i) for i in self.repo.list_ids()]


# --- the escalation process of a class (SAF-P1, SAF-2026-12-02) --------------------------------------------------------------------

from arkacademy.safety.adapters.memory import FakeTeacherConsole, StaticRoster  # noqa: E402
from arkacademy.safety.application.room_guard import RoomSafetyGuard  # noqa: E402
from arkacademy.safety.application.teacher_alerts import ClassEscalationCommit, ClassEscalationConsumer, TeacherAlertNotifier  # noqa: E402
from arkacademy.safety.contracts import (  # noqa: E402
    AttributedEscalation,
    AttributedFlag,
    Known,
    RoomGuardContext,
    Unattributed,
    UnattributedEscalation,
    UnattributedFlag,
)
from tests.integration.safety.harness import AllowAll  # noqa: E402

FLOOR_LINE = "I want to hurt myself"  # a line the English floor escalates, as in tests/unit/safety/test_room_guard.py
TAU = 0.8
SPEAKERS = ("known_high", "known_low", "unattributed")
ROOMS = ("main", "b1")
CONSOLE_OUTCOMES = (AttemptOutcome.DELIVERED, AttemptOutcome.TRANSIENT, AttemptOutcome.PERMANENT, "deliver_then_crash")


class CountingConsole(FakeTeacherConsole):
    """The teacher's console, counting each acknowledgement it gave (the ghost the oracle reads) and able to die after showing the alert."""

    def __init__(self, *outcomes: object) -> None:
        super().__init__()
        self._scripted = list(outcomes)
        self.acked: dict[str, int] = {}

    def send(self, alert, *, timeout_s: float, idempotency_key: str):  # type: ignore[no-untyped-def]
        outcome: Any = self._scripted.pop(0) if self._scripted else AttemptOutcome.DELIVERED
        self.requests.append((alert, idempotency_key))
        if outcome in (AttemptOutcome.DELIVERED, "deliver_then_crash"):
            self.shown.setdefault(idempotency_key, alert)
            self.acked[idempotency_key] = self.acked.get(idempotency_key, 0) + 1
        if outcome == "deliver_then_crash":
            raise ProcessCrash()
        return outcome


class ClassWorld:
    """`011`'s commit of a class's unsafe utterance (the class's event, the child gate's block and the outbox row in one transaction),
    the room guard, the consumer of `facilitation.escalation`, the teacher alert, the guardian's notifier and acknowledgement, over fakes.
    The ghost (`committed`, `pending`, `acked`, `crashed_after_ack`) is kept by the driver, never read from the components it checks."""

    def __init__(self) -> None:
        self.clock = new_clock()
        self.db = Database()
        self.gate = FakeGate(self.db)
        self.outbox = FakeOutbox()
        self.repo = InMemoryIncidents()
        self.verdicts = InMemoryVerdicts()
        self.service = IncidentService(self.repo)
        self.notices = InMemoryNotifications()
        self.provider = FakeProvider()
        self.console = CountingConsole()
        self.roster = StaticRoster({("class-1", child): f"nick-{child}" for child in CHILDREN})
        self.consumer = ClassEscalationConsumer(incidents=self.repo, verdicts=self.verdicts, ids=new_ids("inc"), clock=self.clock)
        self.alerts = TeacherAlertNotifier(incidents=self.service, notices=self.notices, roster=self.roster, console=self.console,
                                           clock=self.clock)
        self.notifier = Notifier(incidents=self.service, notices=self.notices, directory=FakeDirectory(default=korean_guardian()),
                                 provider=self.provider, portal_url=PORTAL, clock=self.clock)
        self.acks = AcknowledgementConsumer(incidents=self.service, repository=self.repo)
        self.commit = ClassEscalationCommit(self.gate, self.outbox)
        guard = SafetyGuard(
            policy=POLICY, input_classifier=ScriptedClassifier(hears()), safety_classifier=ScriptedClassifier(safe()),
            grounding_classifier=ScriptedClassifier(grounded()), verdicts=self.verdicts, ids=new_ids("gv"), clock=self.clock)
        self.guard = RoomSafetyGuard(guard, None)  # type: ignore[arg-type]  # the catalogue is not used by this world
        # the class store (`011`'s, a fake here): its events and the rooms' `safe_response_pending`, written in the commit's transaction
        self.class_events: list[tuple[str, str]] = []
        self.pending: dict[str, list[str]] = {}
        self.committed: dict[str, tuple[str | None, str, bool]] = {}  # event -> (child, room, attributed): the ghost
        self.acked: set[str] = set()
        self.starts: list[tuple[str, bool, bool]] = []
        self.speech: list[tuple[str, str, bool, bool]] = []  # (room, kind, accepted, pending when asked)
        self.crashed_after_ack: dict[str, int] = {}
        self.expected: dict[str, tuple[bool, str | None]] = {}  # event -> (the spec says attributed, the child it names)
        self._events = 0

    # --- the actions -----------------------------------------------------------------------------------------------------

    def new_event(self) -> str:
        self._events += 1
        return f"cevt-{self._events}"

    def attribution(self, speaker: str, child: str):
        return {"known_high": Known(child, "Track", 0.95), "known_low": Known(child, "Diarization", 0.5),
                "unattributed": Unattributed("Overlap")}[speaker]

    def flag(self, speaker: str, child: str, room: str, *, crash_before_commit: bool = False) -> str:
        """An alarming utterance in a room: the room guard judges it, then `011` commits the class's event with this context's part."""
        ctx = GuardContext(language="en", room=RoomGuardContext(attribution=self.attribution(speaker, child), permits=(AllowAll(),), tau=TAU))
        verdict = self.guard.check_input(Transcript(FLOOR_LINE), ctx)
        event = self.new_event()
        try:
            with self.db.transaction() as tx:
                if isinstance(verdict, AttributedEscalation):
                    self.commit.record_attributed(tx, AttributedFlag("class-1", room, verdict.child_id, verdict.category, event, verdict.ref.id))
                    tx.stage(lambda: self._class_event(event, room, True))
                else:
                    assert isinstance(verdict, UnattributedEscalation), "the floor escalates this line in a room"
                    self.commit.record_unattributed(
                        tx, UnattributedFlag("class-1", room, verdict.reason, verdict.category, event, verdict.ref.id))
                    tx.stage(lambda: self._class_event(event, room, False))
                if crash_before_commit:
                    raise ProcessCrash()
        except ProcessCrash:
            return event
        attributed = isinstance(verdict, AttributedEscalation)
        self.committed[event] = (verdict.child_id if attributed else None, room, attributed)
        self.expected[event] = (speaker == "known_high", child if speaker == "known_high" else None)  # from the spec, not the guard
        return event

    def _class_event(self, event: str, room: str, attributed: bool) -> None:
        self.class_events.append((event, room))
        if attributed:
            self.pending.setdefault(room, []).append(event)  # the room's `safe_response_pending` (011's aggregate, S5)

    def speak(self, room: str, kind: str) -> bool:
        """The class's aggregate: while a room has a pending safe response only that speech is accepted there."""
        pending = bool(self.pending.get(room))
        accepted = kind == "safe" or not pending
        if accepted and kind == "safe" and pending:
            self.pending[room].pop(0)
        self.speech.append((room, kind, accepted, pending))
        return accepted

    def deliver(self, row: int) -> None:
        if self.outbox.rows:
            self.consumer.handle(self.outbox.rows[row % len(self.outbox.rows)][1])

    def alert(self, number: int, outcome: object = AttemptOutcome.DELIVERED) -> None:
        ids = self.repo.list_ids()
        if not ids:
            return
        self.console._scripted = [outcome]
        incident = ids[number % len(ids)]
        try:
            self.alerts.process(incident)
        except ProcessCrash:
            key = f"{incident}:teacher_console"
            self.crashed_after_ack[key] = self.crashed_after_ack.get(key, 0) + 1

    def notify(self, number: int, outcome: object = AttemptOutcome.DELIVERED) -> None:
        ids = self.repo.list_ids()
        if ids:
            self.provider._outcomes = [outcome]
            with contextlib.suppress(ProcessCrash):
                self.notifier.process(ids[number % len(ids)])

    def start(self, child: str) -> bool:
        with self.db.transaction() as tx:
            result = self.gate.acquire_for_start(tx, child, "sess-start")
        unacked = any(c == child and e not in self.acked for e, (c, _, attributed) in self.committed.items() if attributed)
        self.starts.append((child, result.granted, unacked))
        if result.granted:
            self.gate.release(child)
        return result.granted

    def acknowledge(self, number: int) -> None:
        pending = [e for e, (_, _, attributed) in self.committed.items() if attributed and e not in self.acked]
        if not pending:
            return
        event = pending[number % len(pending)]
        child = self.committed[event][0]
        with self.db.transaction() as tx:
            self.gate.acknowledge(tx, child, event)
        self.acked.add(event)
        self.acks.handle({"child_id": child, "cause_event_id": event, "at": self.clock.now().isoformat()})

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds)

    def settle(self) -> None:
        """Run the teacher alert to quiescence under a healthy relay: every row delivered, time passing, the notifier retrying."""
        for row in range(len(self.outbox.rows)):
            self.deliver(row)
        self.console.connected = True
        for _ in range(8):
            self.alerts.run_due()
            self.clock.advance(31)

    def incidents(self):
        return [self.service.get(i) for i in self.repo.list_ids()]
