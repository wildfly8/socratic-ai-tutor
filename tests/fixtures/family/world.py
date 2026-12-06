"""A family world for the tests: the in-memory database, the services over it, the fakes of what is outside, a manual clock.
Synthetic data only: invented ids, nicknames and contacts."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from socratic_ai_tutor.family.adapters.memory import MemoryProcessorRegistry, MemoryStorage
from socratic_ai_tutor.family.application.consent import ConsentPolicy, ConsentRequest, ConsentService
from socratic_ai_tutor.family.application.entitlement import EntitlementService
from socratic_ai_tutor.family.application.gate_service import GateService
from socratic_ai_tutor.family.application.household_service import HouseholdService
from socratic_ai_tutor.family.application.identity import PURGE_ROLE
from socratic_ai_tutor.family.application.ports import (
    ConsentRecord,
    NotVerified,
    PurgeJob,
    ReconsentRequest,
    SelfConsentRequest,
    VerificationRequest,
    Verified,
)
from socratic_ai_tutor.family.application.purge import PurgeService
from socratic_ai_tutor.family.application.reconsent import ReconsentService
from socratic_ai_tutor.family.application.revocation import OutboxRelay, RevocationHandler
from socratic_ai_tutor.family.application.safety_ack import SafetyAckService
from socratic_ai_tutor.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, Entitlement, ProcessorEntry, RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, Jurisdiction, LearnerProfile, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import GrantConsent, LearnerGate, Party, UpdateConsent
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

LEARNER = "learner-synthetic-1"
OTHER_LEARNER = "learner-synthetic-2"
WORLD_GUARDIAN = "guardian-synthetic-1"  # the guardian that `World.command` acts as for a minor's gate that no household built
DEFAULT_POLICY = ConsentPolicy()
START = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)  # 00:00 UTC on 2027-01-18: the 18th in UTC, 16:00 on the 17th in Los Angeles

# The processors of the redefined product (FAM-D11, FR-FAM-8), generic and synthetic: no vendor is named, no endpoint is real, and the retention
# words are drafts that stand for what the owner and counsel will publish (FAM-D8, FAM-Q3, T144).
MODEL = ProcessorEntry("Language model provider (open)", "Model Vendor Inc.", "region-a", ("model.synthetic.example",),
                       "the tutor's words, written by a language model and checked before the learner hears them",
                       ("redacted transcripts", "lesson context"), "draft: not kept after the request")
TRANSPORT = ProcessorEntry("Audio platform (hosted tier)", "Transport Vendor Inc.", "region-a", ("transport.synthetic.example",),
                           "carrying the audio of a lesson between the learner and the tutor", ("learner speech audio", "tutor speech audio"),
                           "draft: not kept after the lesson")
SPEECH = ProcessorEntry("Speech platform (open)", "Vendor Inc.", "region-a", ("speech.synthetic.example",),
                        "recognition of the learner's spoken answers; synthesis of the tutor's verified utterances",
                        ("learner speech audio", "transcripts", "tutor utterance text"),
                        "draft: not kept after the request")  # the vendor is an open decision (006 VOX-Q17)
SPEECH_MOVED = ProcessorEntry("Speech platform (open)", "Vendor Inc.", "region-b", ("speech-moved.synthetic.example",),
                              SPEECH.purpose, SPEECH.data_categories, SPEECH.retention)
NOTIFICATION = ProcessorEntry("Notification provider (open)", "Messaging Vendor Inc.", "region-a", ("notify.synthetic.example",),
                              "the safety notice to the account holder, and the request to consent again",
                              ("contact address", "notice text without the learner's words"), "draft: 30 days")
VISION = ProcessorEntry("Vision provider (gate closed)", "Vision Vendor Ltd", "region-c", ("vision.synthetic.example",),
                        "observations of camera frames, only where the vision gate is open", ("downscaled frames",),
                        "draft: frames are never kept")
CORE_ENTRIES = (MODEL, TRANSPORT, SPEECH, NOTIFICATION)
SHOWN = frozenset(entry.hash for entry in CORE_ENTRIES)  # what an account holder is shown for `core`


def registry_rows() -> tuple[RegistryRow, ...]:
    return (*(RegistryRow(entry, frozenset({"core"})) for entry in CORE_ENTRIES), RegistryRow(VISION, frozenset({"vision"})))


# --- fakes of what is outside ---------------------------------------------------------------------------------------------


class ScriptedVerifier:
    """The guardian verification (FAM-D5): it verifies a form it knows and refuses any other, and remembers what it was asked."""

    def __init__(self, known: dict[str, str] | None = None) -> None:
        self.known = {"form-synthetic-1": "vpc-synthetic-1", "form-synthetic-2": "vpc-synthetic-2"} if known is None else known
        self.requests: list[VerificationRequest] = []

    def verify(self, request: VerificationRequest) -> Verified | NotVerified:
        self.requests.append(request)
        if request.evidence_ref not in self.known:
            return NotVerified("unknown-form")
        return Verified(self.known[request.evidence_ref], "signed-form")


class ScriptedSelfVerifier:
    """The record of an adult learner's authenticated session (FAM-D5, FAM-D35): it verifies a session it knows, for the learner
    it belongs to, and refuses any other; it remembers what it was asked."""

    def __init__(self) -> None:
        self.known: dict[str, tuple[str, str]] = {}  # session reference -> (learner, the reference the gate keeps)
        self.requests: list[SelfConsentRequest] = []

    def open_session(self, learner_id: str) -> str:
        ref = f"session-synthetic-{len(self.known) + 1}"
        self.known[ref] = (learner_id, f"vpc-self-synthetic-{len(self.known) + 1}")
        return ref

    def verify(self, request: SelfConsentRequest) -> Verified | NotVerified:
        self.requests.append(request)
        known = self.known.get(request.session_ref)
        if known is None or known[0] != request.learner_id:
            return NotVerified("unknown-session")
        return Verified(known[1], "authenticated-session")


class FixedNotices:
    def __init__(self, version: str = "ai-notice-v1") -> None:
        self.version = version

    def current_version(self) -> str:
        return self.version


class RecordingNotifier:
    def __init__(self) -> None:
        self.asked: list[tuple[str, frozenset[str]]] = []
        self.fail = False

    def ask_to_reconsent(self, learner_id: str, missing: frozenset[str]) -> None:
        if self.fail:
            raise ConnectionError("the channel is down")
        self.asked.append((learner_id, missing))


class RecordingCloser:
    """`001`'s `EndSession(ConsentRevoked)`: its close co-transaction releases the lease through the gate."""

    def __init__(self, world: World) -> None:
        self._world = world
        self.calls: list[tuple[str, str, str]] = []
        self.fail_times = 0

    def end_session(self, learner_id: str, session_id: str, reason: str) -> None:
        self.calls.append((learner_id, session_id, reason))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("the tutoring service is down")
        with self._world.db.begin(scope=LearnerScope(learner_id)) as tx:
            self._world.gates.release(tx, learner_id, session_id, 0)


@dataclass
class RecordingTarget:
    schema: str
    purged: list[str] = field(default_factory=list)
    fail_times: int = 0

    def purge(self, learner_id: str) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("the schema is not reachable")
        self.purged.append(learner_id)


class World:
    """One database with every repository, service and fake, so that a test says what it is about and nothing else."""

    def __init__(self, *, start: datetime = START, rows: tuple[RegistryRow, ...] | None = None,
                 policy: ConsentPolicy = DEFAULT_POLICY, targets: tuple[RecordingTarget, ...] = (),
                 storage=None, expected: frozenset[str] | None = None) -> None:
        storage = MemoryStorage() if storage is None else storage  # the in-memory reference, or `PgStorage` over PostgreSQL
        self.storage = storage
        self.clock = ManualClock(start)
        self.db = storage.db
        self.gate_rows = storage.gate_rows
        self.outbox = storage.outbox
        self.households = storage.households
        self.consents = storage.consents
        self.purges = storage.purges
        self.entitlement_rows = storage.entitlements
        self.reconsent_rows = storage.reconsents
        self.registry = MemoryProcessorRegistry(registry_rows() if rows is None else rows)
        self.gates = GateService(self.db, self.gate_rows, self.outbox, self.clock, self.households)
        self.ids = SequentialIds("id")
        self.verifier = ScriptedVerifier()
        self.self_verifier = ScriptedSelfVerifier()
        self.notices = FixedNotices()
        self.notifier = RecordingNotifier()
        self.closer = RecordingCloser(self)
        self.targets = targets
        self.consent = ConsentService(self.db, self.gates, self.consents, self.reconsent_rows, self.verifier, self.registry,
                                      self.notices, self.clock, policy, self_verifier=self.self_verifier)
        self.household = HouseholdService(self.db, self.households, self.gate_rows, self.ids)
        self.safety_ack = SafetyAckService(self.db, self.gates)
        self.entitlements = EntitlementService(self.db, self.entitlement_rows, self.gate_rows, self.clock)
        self.reconsent = ReconsentService(self.db, self.gate_rows, self.registry, self.reconsent_rows, self.notifier, self.clock)
        # a world's job expects what it was given, unless the test says what the deployment must have (the default of the service is the manifest)
        self.purge = PurgeService(self.db, self.gates, self.households, self.purges, targets, self.clock,
                                  expected=frozenset(t.schema for t in targets) if expected is None else expected)
        self.revocation = RevocationHandler(self.db, self.gate_rows, self.closer)
        self.relay = OutboxRelay(self.outbox, {TOPIC_CONSENT: [self.revocation.handle],
                                               TOPIC_DELETION: [self.revocation.handle, self.purge.schedule]})

    def begin(self, lock_timeout_s: float | None = None, learner_id: str = LEARNER):
        """A transaction in the scope of one learner (the default one): the scope of a lesson's co-transactions."""
        return self.db.begin(lock_timeout_s, scope=LearnerScope(learner_id))

    # --- setting up gates, bypassing the use cases that are not what the test is about --------------------------------------

    def new_learner(self, learner_id: str = LEARNER, band: AgeBand = AgeBand.MINOR) -> str:
        """A learner's gate and nothing else (no household, so the learner's day is the UTC day), in the band the test wants."""
        with self.db.begin(0, scope=LearnerScope(learner_id)) as tx:
            self.gate_rows.create(tx, LearnerGate.new(learner_id, band))
        return learner_id

    def put(self, gate: LearnerGate) -> LearnerGate:
        """Writes a gate row as it is (a state the test wants), in a transaction of its own."""
        with self.db.begin(0, scope=LearnerScope(gate.learner_id)) as tx:
            self.gate_rows.create(tx, LearnerGate.new(gate.learner_id, gate.band))
            self.gate_rows.read_exclusive(tx, gate.learner_id)
            self.gate_rows.write(tx, gate)
        return gate

    def holder(self, learner_id: str = LEARNER) -> Party:
        """The account holder of a learner's gate, as a party: a guardian that covers a minor, the learner themselves for an adult."""
        with self.db.begin(0, scope=LearnerScope(learner_id)) as tx:
            return self._holder_in(tx, learner_id)

    def _holder_in(self, tx, learner_id: str) -> Party:
        gate = self.gate_rows.peek(tx, learner_id)
        assert gate is not None
        if gate.band is AgeBand.ADULT:
            return LearnerScope(learner_id)
        return GuardianScope(WORLD_GUARDIAN, frozenset({learner_id}))

    def command(self, learner_id: str, command):
        """Applies a command to a learner's gate in the learner's scope. A consent command that names no party is the account
        holder's (`holder`): the tests of the other contexts change the consent without caring who asks."""
        with self.db.begin(0, scope=LearnerScope(learner_id)) as tx:
            if isinstance(command, (GrantConsent, UpdateConsent)) and command.by is None:
                command = replace(command, by=self._holder_in(tx, learner_id))
            return self.gates.apply(tx, learner_id, command)

    def granted_learner(self, learner_id: str = LEARNER, scopes: frozenset[str] = frozenset({"core"}),
                      disclosure: frozenset[str] | None = None, band: AgeBand = AgeBand.MINOR) -> str:
        self.new_learner(learner_id, band)
        shown = SHOWN if disclosure is None else disclosure
        outcome = self.command(learner_id, GrantConsent(scopes, "vpc-synthetic-1", shown, frozenset()))
        assert not isinstance(outcome, Rejection), outcome
        return learner_id

    def gate(self, learner_id: str = LEARNER) -> LearnerGate:
        """The committed row, read outside any transaction."""
        with self.db.begin(0, scope=LearnerScope(learner_id)) as tx:
            gate = self.gate_rows.peek(tx, learner_id)
        assert gate is not None
        return gate

    # --- reads of the other tables, each in the scope of the learner they are about ------------------------------------------

    def records(self, learner_id: str = LEARNER) -> tuple[ConsentRecord, ...]:
        with self.db.begin(scope=LearnerScope(learner_id)) as tx:
            return self.consents.of_learner(tx, learner_id)

    def entitlement(self, learner_id: str = LEARNER) -> Entitlement | None:
        with self.db.begin(scope=LearnerScope(learner_id)) as tx:
            return self.entitlement_rows.get(tx, learner_id)

    def purge_job(self, learner_id: str = LEARNER) -> PurgeJob | None:
        with self.db.begin(scope=LearnerScope(learner_id)) as tx:
            return self.purges.get(tx, learner_id)

    def purge_jobs(self) -> tuple[PurgeJob, ...]:
        """Every learner's job, as the purge's role reads them."""
        with self.db.begin(role=PURGE_ROLE) as tx:
            return self.purges.all(tx)

    def reconsent_request(self, learner_id: str = LEARNER) -> ReconsentRequest | None:
        with self.db.begin(scope=LearnerScope(learner_id)) as tx:
            return self.reconsent_rows.get(tx, learner_id)

    # --- a household the use cases built -------------------------------------------------------------------------------------

    def family(self, *, learners: int = 1, time_zone: str = "UTC") -> tuple[GuardianScope, list[str]]:
        """A guardian with `learners` minors (through the services); returns the guardian's scope and the learner ids."""
        household = self.household.create_household(GuardianContact("guardian@synthetic.example"), "sms")
        guardian_id = household.guardians[0].guardian_id
        for number in range(learners):
            added = self.household.add_learner(self.household.guardian_scope(guardian_id), Nickname(f"learner{number}"),
                                             Jurisdiction("US"), TimeZone(time_zone))
            assert isinstance(added, LearnerProfile), added
        scope = self.household.guardian_scope(guardian_id)
        return scope, sorted(scope.learner_ids)

    def adult(self, *, time_zone: str = "UTC") -> LearnerScope:
        """An adult's account (through the services): the adult alone and no guardian; returns the learner's own scope."""
        opened = self.household.open_adult_account(Nickname("adult0"), Jurisdiction("US"), TimeZone(time_zone),
                                                   Contact("email", GuardianContact("adult@synthetic.example")))
        assert isinstance(opened, LearnerProfile), opened
        return LearnerScope(opened.learner_id)

    def request(self, scopes: frozenset[str] = frozenset({"core"}), *, disclosure: frozenset[str] | None = None,
                evidence: str = "form-synthetic-1", **more) -> ConsentRequest:
        shown = SHOWN if disclosure is None else disclosure
        return ConsentRequest(scopes, shown, self.notices.version, evidence, **more)
