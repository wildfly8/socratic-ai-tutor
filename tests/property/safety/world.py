"""The world an action of a property test runs in: the real guard, pre-approval and purge services over in-memory repositories,
the escalation process over the fakes of its neighbours, seeded from a state that satisfies J, with the ghost records the
oracles need kept outside the code under test. The audience (SAF-D32) is an argument of every guard action; the band of a
learner (SAF-D35) is what the escalation world's recipients and acknowledgements follow."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from dataclasses import dataclass

from socratic_ai_tutor.safety.adapters.memory import (
    InMemoryApprovals,
    InMemoryIncidents,
    InMemoryNotifications,
    InMemoryVerdicts,
)
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.incidents import AcknowledgementConsumer, IncidentConsumer, IncidentService
from socratic_ai_tutor.safety.application.notifier import EscalationCommit, Notifier
from socratic_ai_tutor.safety.application.ports import StoreError, Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, VerdictPurger
from socratic_ai_tutor.safety.contracts import Allow, ApprovalRef, Escalation, GuardContext
from socratic_ai_tutor.safety.domain.categories import (
    Audience,
    Direction,
    EscalationCategory,
    VerdictKind,
)
from socratic_ai_tutor.safety.domain.incident import AckParty
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, Verdict
from socratic_ai_tutor.shared.learnerdata import Transcript
from tests.integration.safety.harness import (
    Database,
    FakeContacts,
    FakeGate,
    FakeOutbox,
    FakeProvider,
    FakeSupport,
    ProcessCrash,
    ScriptedClassifier,
    context,
    grounded,
    guardian_contact,
    hears,
    new_clock,
    new_ids,
    safe,
)
from tests.property.safety.strategies import ADULT, GOOD_LINES, MINOR, NOW, POLICY, Seed, effective, line_allowed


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
    audience: Audience | None = None  # the audience the caller declared (none: read as a minor)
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

    def preapproved(self, text: str, audience: Audience | None) -> bool:
        """Whether a person's approval of this text was already turned into a pre-approval for this audience under this policy."""
        wanted = sha256_hex(text)
        return any(v.kind is VerdictKind.PREAPPROVED and v.text_hash == wanted and v.policy_version == POLICY.version
                   and v.audience is effective(audience) for v in self.snapshot())

    # --- acting ----------------------------------------------------------------------------------------------------------

    def apply(self, action: tuple) -> Applied:
        name = action[0]
        before = self.calls()
        stored_before = len(self.snapshot())
        if name == "input":
            _, text, spec, audience = action
            self.input.script(spec.answer)
            verdict = self.guard.check_input(Transcript(text), context(audience=audience))
            self.judged[verdict.ref.id] = text if isinstance(verdict, Allow) else verdict.text.reveal()
            applied = Applied("input", text, verdict, audience)
        elif name == "output":
            _, text, safety, grounding, permitted, audience = action
            self.safety.script(safety.answer)
            self.grounding.script(grounding.answer)
            verdict = self.guard.check_output(text, context(audience=audience) if permitted else GuardContext(audience=audience))
            self.judged[verdict.ref.id] = text
            expected = line_allowed(text, audience) and permitted and safety.ok_for(audience) and grounding.ok
            applied = Applied("output", text, verdict, audience, expected_allow=expected)
        elif name == "preapprove":
            _, text, claim, audience = action
            self.safety.script(safe())  # the classifiers answer as a healthy model would: the oracle's expectation
            self.grounding.script(grounded())
            ref = self._claim(text, claim)
            already = self.preapproved(text, audience)
            result = self.preapproval.preapprove(text, ref, GuardContext(audience=audience))
            if hasattr(result, "id"):
                self.judged.setdefault(result.id, text)
            applied = Applied("preapprove", text, result, audience, claim=claim, already_preapproved=already)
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

LEARNERS = ("learner-1", "learner-2", "learner-3")
PORTAL = "https://portal.example.test"
# the band `004` knows each learner in, and the audience their input verdicts record: learner-3 is an adult whose input verdict was
# judged as a minor's (no declaration reached the guard), which is the stricter reading and stands (SAF-D32, SAF-D35)
BANDS = {"learner-1": MINOR, "learner-2": ADULT, "learner-3": ADULT}
READ_AS = {"learner-1": MINOR, "learner-2": ADULT, "learner-3": MINOR}
GUARDIAN_ID = "guardian-1"


class EscalationWorld:
    """`001`'s commit, the learner gate, the outbox, the incident consumer, the notifier and the acknowledgement consumer, over
    fakes. The ghost (`committed`, `acked`, the audiences each commit carried, `delivered`) is kept by the driver, never read from
    the components it checks. A minor has one guardian on record; an adult has none (the third party is not contacted, SAF-D35)."""

    def __init__(
        self, *, guardians: FakeContacts | None = None, support: FakeSupport | None = None, provider: FakeProvider | None = None,
        bands: Mapping[str, Audience] | None = None, read_as: Mapping[str, Audience] | None = None,
    ) -> None:
        self.band_of: dict[str, Audience] = dict(BANDS if bands is None else bands)
        self.read_as: dict[str, Audience] = dict(READ_AS if read_as is None else read_as)
        self.clock = new_clock()
        self.db = Database()
        self.gate = FakeGate(self.db)
        self.outbox = FakeOutbox()
        self.repo = InMemoryIncidents()
        self.verdicts = InMemoryVerdicts()
        self.service = IncidentService(self.repo)
        self.notices = InMemoryNotifications()
        self.provider = provider or FakeProvider()
        self.guardians = guardians or FakeContacts({learner: (guardian_contact(),) for learner, band in self.band_of.items() if band is MINOR})
        self.support = support or FakeSupport()
        self.consumer = IncidentConsumer(incidents=self.repo, verdicts=self.verdicts, ids=new_ids("inc"), clock=self.clock)
        self.notifier = Notifier(incidents=self.service, notices=self.notices, guardians=self.guardians, support=self.support,
                                 provider=self.provider, portal_url=PORTAL, clock=self.clock)
        self.acks = AcknowledgementConsumer(incidents=self.service, repository=self.repo, clock=self.clock)
        self.commit = EscalationCommit(self.gate, self.outbox)
        self.committed: dict[str, str] = {}  # the unsafe responses that committed: event id -> learner
        self.audience_of: dict[str, Audience] = {}  # event id -> the audience its escalation message carried
        self.verdict_audience_of: dict[str, Audience] = {}  # event id -> the audience its input verdict recorded
        self.acked: set[str] = set()  # the causes an account holder acknowledged
        self.acked_by: dict[str, AckParty] = {}  # ... and who: a guardian for a minor, the learner themselves for an adult
        self.starts: list[tuple[str, bool, bool]] = []  # (learner, granted, an unacknowledged cause existed)
        self._events = 0

    # --- the actions -----------------------------------------------------------------------------------------------------

    def new_event(self) -> str:
        self._events += 1
        return f"evt-{self._events}"

    def record_unsafe(self, learner: str) -> Escalation:
        """What `001` holds when it records an unsafe response: the input verdict that escalated, stored by the guard before, and the
        escalation message with the audience of the learner's band. The ghost learns what was asked, not what happened."""
        event = self.new_event()
        read_as = self.read_as[learner]
        verdict_id = f"v-{event}"
        self.verdicts.append(Verdict(verdict_id, Direction.INPUT, sha256_hex(f"synthetic input of {event}"), POLICY.version,
                                     VerdictKind.ESCALATE, (), NOW, audience=read_as, category=EscalationCategory.ABUSE.value))
        self.audience_of[event] = self.band_of[learner]
        self.verdict_audience_of[event] = read_as
        return Escalation("sess-1", learner, event, verdict_id, EscalationCategory.ABUSE, self.band_of[learner])

    def unsafe_commit(self, learner: str, *, crash_before_commit: bool = False) -> str:
        """`001` records an unsafe response: the event, the block and the outbox row in one transaction."""
        return self.commit_escalation(self.record_unsafe(learner), crash_before_commit=crash_before_commit)

    def commit_escalation(self, escalation: Escalation, *, crash_before_commit: bool = False) -> str:
        """The transaction of `001`'s commit for an escalation the caller built (the ghost of its audiences is the caller's)."""
        try:
            with self.db.transaction() as tx:
                self.commit.record(tx, escalation)
                if crash_before_commit:
                    raise ProcessCrash()
        except ProcessCrash:
            return escalation.event_id
        self.committed[escalation.event_id] = escalation.learner_id
        return escalation.event_id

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

    def start(self, learner: str) -> bool:
        """A start attempt (a second device): granted only if no cause of this learner is unacknowledged."""
        with self.db.transaction() as tx:
            result = self.gate.acquire_for_start(tx, learner, "sess-start")
        unacked = any(c == learner and e not in self.acked for e, c in self.committed.items())
        self.starts.append((learner, result.granted, unacked))
        if result.granted:
            self.gate.release(learner)
        return result.granted

    def party_of(self, learner: str) -> AckParty:
        """FAM-D7: a minor's block is acknowledged by a guardian, an adult's by the learner themselves."""
        return AckParty.GUARDIAN if self.band_of[learner] is MINOR else AckParty.SELF

    def ack_payload(self, event: str) -> dict[str, str]:
        """`family.safety_ack` as `004` publishes it: the learner, the party that acknowledged and its kind, and the cause."""
        learner, party = self.committed[event], self.party_of(self.committed[event])
        return {"learner_id": learner, "party_id": GUARDIAN_ID if party is AckParty.GUARDIAN else learner,
                "cause_event_id": event, "party_kind": party.value}

    def acknowledge(self, number: int) -> None:
        """An account holder acknowledges one cause in the portal: the gate clears it, and `005` is told."""
        pending = [e for e in self.committed if e not in self.acked]
        if not pending:
            return
        event = pending[number % len(pending)]
        learner = self.committed[event]
        with self.db.transaction() as tx:
            self.gate.acknowledge(tx, learner, event)
        self.acked.add(event)
        self.acked_by[event] = self.party_of(learner)
        self.acks.handle(self.ack_payload(event))

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds)

    # --- what the process promises, read off the components -------------------------------------------------------------

    def incidents(self):
        return [self.service.get(i) for i in self.repo.list_ids()]
