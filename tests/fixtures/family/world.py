"""A family world for the tests: the in-memory database, the services over it, the fakes of what is outside, a manual clock.
Synthetic data only: invented ids, nicknames and contacts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from arkacademy.family.adapters.memory import MemoryProcessorRegistry, MemoryStorage
from arkacademy.family.application.consent import ConsentPolicy, ConsentRequest, ConsentService
from arkacademy.family.application.entitlement import EntitlementService
from arkacademy.family.application.gate_service import GateService
from arkacademy.family.application.household_service import HouseholdService
from arkacademy.family.application.identity import PURGE_ROLE
from arkacademy.family.application.ports import ConsentRecord, NotVerified, PurgeJob, ReconsentRequest, VerificationRequest, Verified
from arkacademy.family.application.purge import PurgeService
from arkacademy.family.application.reconsent import ReconsentService
from arkacademy.family.application.revocation import OutboxRelay, RevocationHandler
from arkacademy.family.application.safety_ack import SafetyAckService
from arkacademy.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, Entitlement, ProcessorEntry, RegistryRow
from arkacademy.family.domain.child_gate import ChildGate, GrantConsent
from arkacademy.shared.childdata import GuardianContact, Interests, Nickname
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope, LearnerScope

CHILD = "child-synthetic-1"
OTHER_CHILD = "child-synthetic-2"
START = datetime(2027, 1, 18, 0, 0, tzinfo=timezone.utc)  # 09:00 on 2027-01-18 in Korea

AZURE = ProcessorEntry("Azure AI Speech", "Microsoft", "koreacentral",
                       ("koreacentral.stt.speech.microsoft.com", "koreacentral.tts.speech.microsoft.com"),
                       "recognition of the child's spoken answers; synthesis of the tutor's verified utterances",
                       ("child speech audio", "transcripts", "tutor utterance text"))
AZURE_MOVED = ProcessorEntry("Azure AI Speech", "Microsoft", "japaneast",
                             ("japaneast.stt.speech.microsoft.com", "japaneast.tts.speech.microsoft.com"),
                             AZURE.purpose, AZURE.data_categories)
CLAUDE = ProcessorEntry("Claude API", "Anthropic", "us", ("api.anthropic.com",), "the tutor's words and the child's answers",
                        ("transcripts", "lesson context"))
VISION = ProcessorEntry("Vision partner", "Nuance Lab", "kr", ("vision.synthetic.example",), "observations of camera frames",
                        ("downscaled frames",))
SHOWN = frozenset({AZURE.hash, CLAUDE.hash})  # what a guardian is shown for `core`


def registry_rows() -> tuple[RegistryRow, ...]:
    return (RegistryRow(AZURE, frozenset({"core"})), RegistryRow(CLAUDE, frozenset({"core"})),
            RegistryRow(VISION, frozenset({"vision"})))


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


class FixedNotices:
    def __init__(self, version: str = "ai-notice-v1") -> None:
        self.version = version

    def current_version(self) -> str:
        return self.version


class RecordingNotifier:
    def __init__(self) -> None:
        self.asked: list[tuple[str, frozenset[str]]] = []
        self.fail = False

    def ask_to_reconsent(self, child_id: str, missing: frozenset[str]) -> None:
        if self.fail:
            raise ConnectionError("the channel is down")
        self.asked.append((child_id, missing))


class RecordingCloser:
    """`001`'s `EndSession(ConsentRevoked)`: its close co-transaction releases the lease through the gate."""

    def __init__(self, world: World) -> None:
        self._world = world
        self.calls: list[tuple[str, str, str]] = []
        self.fail_times = 0

    def end_session(self, child_id: str, session_id: str, reason: str) -> None:
        self.calls.append((child_id, session_id, reason))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("the tutoring service is down")
        with self._world.db.begin(scope=LearnerScope(child_id)) as tx:
            self._world.gates.release(tx, child_id, session_id, 0)


class RecordingParticipation:
    """`011`'s `ClassParticipation.remove` (FAM-D29): the child leaves the floor and the roster and the class lease is released
    through the gate; the class goes on, so nothing else happens. Idempotent."""

    def __init__(self, world: World) -> None:
        self._world = world
        self.calls: list[tuple[str, str, str]] = []
        self.fail_times = 0

    def remove(self, child_id: str, class_session_id: str, reason: str) -> None:
        self.calls.append((child_id, class_session_id, reason))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("the class service is down")
        with self._world.db.begin(scope=LearnerScope(child_id)) as tx:
            self._world.gates.release(tx, child_id, class_session_id, 0)


@dataclass
class RecordingTarget:
    schema: str
    purged: list[str] = field(default_factory=list)
    fail_times: int = 0

    def purge(self, child_id: str) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("the schema is not reachable")
        self.purged.append(child_id)


class World:
    """One database with every repository, service and fake, so that a test says what it is about and nothing else."""

    def __init__(self, *, start: datetime = START, rows: tuple[RegistryRow, ...] | None = None,
                 policy: ConsentPolicy = ConsentPolicy(), targets: tuple[RecordingTarget, ...] = (),
                 storage=None) -> None:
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
        self.gates = GateService(self.db, self.gate_rows, self.outbox, self.clock)
        self.ids = SequentialIds("id")
        self.verifier = ScriptedVerifier()
        self.notices = FixedNotices()
        self.notifier = RecordingNotifier()
        self.closer = RecordingCloser(self)
        self.participation = RecordingParticipation(self)
        self.targets = targets
        self.consent = ConsentService(self.db, self.gates, self.consents, self.reconsent_rows, self.verifier, self.registry,
                                      self.notices, self.clock, policy)
        self.household = HouseholdService(self.db, self.households, self.gate_rows, self.ids)
        self.safety_ack = SafetyAckService(self.db, self.gates)
        self.entitlements = EntitlementService(self.db, self.entitlement_rows, self.gate_rows, self.clock)
        self.reconsent = ReconsentService(self.db, self.gate_rows, self.registry, self.reconsent_rows, self.notifier, self.clock)
        self.purge = PurgeService(self.db, self.gates, self.households, self.purges, targets, self.clock)
        self.revocation = RevocationHandler(self.db, self.gate_rows, self.closer, self.participation)
        self.relay = OutboxRelay(self.outbox, {TOPIC_CONSENT: [self.revocation.handle],
                                               TOPIC_DELETION: [self.revocation.handle, self.purge.schedule]})

    def begin(self, lock_timeout_s: float | None = None, child_id: str = CHILD):
        """A transaction in the scope of one child (the default one): the scope of a lesson's co-transactions."""
        return self.db.begin(lock_timeout_s, scope=LearnerScope(child_id))

    # --- setting up gates, bypassing the use cases that are not what the test is about --------------------------------------

    def new_child(self, child_id: str = CHILD) -> str:
        with self.db.begin(0, scope=LearnerScope(child_id)) as tx:
            self.gate_rows.create(tx, ChildGate(child_id))
        return child_id

    def put(self, gate: ChildGate) -> ChildGate:
        """Writes a gate row as it is (a state the test wants), in a transaction of its own."""
        with self.db.begin(0, scope=LearnerScope(gate.child_id)) as tx:
            self.gate_rows.create(tx, ChildGate(gate.child_id))
            self.gate_rows.read_exclusive(tx, gate.child_id)
            self.gate_rows.write(tx, gate)
        return gate

    def command(self, child_id: str, command):
        with self.db.begin(0, scope=LearnerScope(child_id)) as tx:
            return self.gates.apply(tx, child_id, command)

    def granted_child(self, child_id: str = CHILD, scopes: frozenset[str] = frozenset({"core"}),
                      disclosure: frozenset[str] | None = None) -> str:
        self.new_child(child_id)
        shown = SHOWN if disclosure is None else disclosure
        outcome = self.command(child_id, GrantConsent(scopes, "vpc-synthetic-1", shown, frozenset()))
        assert not isinstance(outcome, Rejection), outcome
        return child_id

    def gate(self, child_id: str = CHILD) -> ChildGate:
        """The committed row, read outside any transaction."""
        with self.db.begin(0, scope=LearnerScope(child_id)) as tx:
            gate = self.gate_rows.peek(tx, child_id)
        assert gate is not None
        return gate

    # --- reads of the other tables, each in the scope of the child they are about ------------------------------------------

    def records(self, child_id: str = CHILD) -> tuple[ConsentRecord, ...]:
        with self.db.begin(scope=LearnerScope(child_id)) as tx:
            return self.consents.of_child(tx, child_id)

    def entitlement(self, child_id: str = CHILD) -> Entitlement | None:
        with self.db.begin(scope=LearnerScope(child_id)) as tx:
            return self.entitlement_rows.get(tx, child_id)

    def purge_job(self, child_id: str = CHILD) -> PurgeJob | None:
        with self.db.begin(scope=LearnerScope(child_id)) as tx:
            return self.purges.get(tx, child_id)

    def purge_jobs(self) -> tuple[PurgeJob, ...]:
        """Every child's job, as the purge's role reads them."""
        with self.db.begin(role=PURGE_ROLE) as tx:
            return self.purges.all(tx)

    def reconsent_request(self, child_id: str = CHILD) -> ReconsentRequest | None:
        with self.db.begin(scope=LearnerScope(child_id)) as tx:
            return self.reconsent_rows.get(tx, child_id)

    # --- a household the use cases built -------------------------------------------------------------------------------------

    def family(self, *, children: int = 1) -> tuple[GuardianScope, list[str]]:
        """A guardian with `children` children (through the services); returns the guardian's scope and the child ids."""
        household = self.household.create_household(GuardianContact("guardian@synthetic.example"), "sms")
        guardian_id = household.guardians[0].guardian_id
        for number in range(children):
            self.household.add_child(self.household.guardian_scope(guardian_id), Nickname(f"kid{number}"), 5,
                                     Interests(("animals",)))
        scope = self.household.guardian_scope(guardian_id)
        return scope, sorted(scope.child_ids)

    def request(self, scopes: frozenset[str] = frozenset({"core"}), *, disclosure: frozenset[str] | None = None,
                evidence: str = "form-synthetic-1", **more) -> ConsentRequest:
        shown = SHOWN if disclosure is None else disclosure
        return ConsentRequest(scopes, shown, self.notices.version, evidence, **more)
