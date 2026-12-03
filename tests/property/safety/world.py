"""The world an action of a property test runs in: the real guard, pre-approval and purge services over in-memory repositories,
seeded from a state that satisfies J, with the ghost records the oracles need kept outside the code under test."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.ports import StoreError, Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, VerdictPurger
from socratic_ai_tutor.safety.contracts import Allow, ApprovalRef, GuardContext
from socratic_ai_tutor.safety.domain.categories import Direction, VerdictKind
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, Verdict
from socratic_ai_tutor.shared.childdata import Transcript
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

from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryNotifications  # noqa: E402
from socratic_ai_tutor.safety.application.incidents import AcknowledgementConsumer, IncidentConsumer, IncidentService  # noqa: E402
from socratic_ai_tutor.safety.application.notifier import EscalationCommit, Notifier  # noqa: E402
from socratic_ai_tutor.safety.application.ports import NoticeTarget  # noqa: E402
from socratic_ai_tutor.safety.contracts import Escalation  # noqa: E402
from socratic_ai_tutor.safety.domain.categories import EscalationCategory  # noqa: E402
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome  # noqa: E402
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
