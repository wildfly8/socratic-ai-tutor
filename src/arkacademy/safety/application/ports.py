"""Ports of the safety context: the model-based classifiers, the repositories, the guardian directory and notification provider,
and the minimal stand-ins for the neighbours that do not exist yet (specs/005-safety plan.md; constitution IV, Dependency Rules).

Nothing here is a vendor client. A model, a provider, a database or another context sits behind one of these Protocols,
with a typed failure instead of an escaping exception, and a fake in the tests. The child gate is `004-family`'s real contract since
INTEGRATION 1 (2026-11-29): `SafetyBlocks` is the one call of `family.contracts.ChildGate` that this context makes, with its types.
Where a neighbour has no contract yet (`009-platform`'s model gateway and outbox) the stand-in is the smallest thing this context
needs and is named as such.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from arkacademy.family.contracts import GateRefusal, Tx
from arkacademy.shared.childdata import GuardianContact, RedactedText
from arkacademy.shared.scope import LearnerScope

from ..contracts import GuardContext, ProcessorEntry, ProcessorPermit
from ..domain.categories import Channel, Direction
from ..domain.classifiers import ClassifierFailure, FailureKind
from ..domain.incident import ClassIncidentOpened, IncidentOpened
from ..domain.incident import Event as IncidentEvent
from ..domain.notice import AttemptOutcome, NoticeState, NoticeText
from ..domain.verdict import ApprovalRecord, Verdict


class StoreError(Exception):
    """A repository could not do what it was asked (the database is away). It carries no data."""


class DuplicateVerdict(StoreError):
    """A verdict id is used once (SAF-I1: the store is append-only)."""


# --- the model gateway (`009-platform` platform.model_gateway; a stand-in until it exists) -------------------------------


@dataclass(frozen=True)
class GatewayReply:
    text: str = field(repr=False)  # the structured output, as JSON text


@dataclass(frozen=True)
class GatewayFailure:
    kind: FailureKind  # timeout, error or refusal (the gateway's server-side refusal fallbacks included)


class ModelGateway(Protocol):
    """One structured-output call: a route (which model, which processor entry), a system prompt, the user turn, the
    schema of the answer and a timeout. No sampling parameters, no message threads, no logging of the exchange (PLT FR-PLT-5)."""

    def complete_structured(
        self, *, route: str, system: str, user: str, schema: Mapping[str, object], timeout_s: float
    ) -> GatewayReply | GatewayFailure: ...


# --- the classifiers (SAF-D1, SAF-D11) ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class RawReply:
    """What a classifier adapter hands back: the model's structured output, still untrusted until the domain parses it."""

    payload: object = field(repr=False)


ClassifierReply = RawReply | ClassifierFailure


class InputClassifier(Protocol):
    """Reads the child's redacted words, in English, Korean or both (never the original), and names what it hears."""

    def classify(
        self, text: RedactedText, ctx: GuardContext, *, timeout_s: float, permit: ProcessorPermit | None
    ) -> ClassifierReply: ...


class SafetyClassifier(Protocol):
    """Reads a draft the tutor would say and says whether it is safe for a five-year-old."""

    def classify(self, text: str, ctx: GuardContext, *, timeout_s: float, permit: ProcessorPermit | None) -> ClassifierReply: ...


class GroundingClassifier(Protocol):
    """Reads a draft with the move's approved assets and the lesson's last turns, and says whether it asserts anything
    beyond them (SAF-D11)."""

    def classify(self, text: str, ctx: GuardContext, *, timeout_s: float, permit: ProcessorPermit | None) -> ClassifierReply: ...


# --- repositories ------------------------------------------------------------------------------------------------------


class VerdictRepository(Protocol):
    """Append-only (SAF-I1; no UPDATE grant on `safety.verdicts`). Methods raise `StoreError` when the store is away."""

    def append(self, verdict: Verdict) -> None: ...

    def get(self, verdict_id: str) -> Verdict | None: ...

    def find(self, direction: Direction, text_hash: str, policy_version: str) -> tuple[Verdict, ...]: ...

    def purge_inputs(self, ids: Iterable[str]) -> int: ...


class ApprovalLookup(Protocol):
    """The approval records of a text, by its hash (A3): curriculum publication approvals and script approvals. Owned by
    `003-curriculum` and the script review (SAF-Q6); this context only reads them."""

    def find(self, text_hash: str) -> tuple[ApprovalRecord, ...]: ...


class IncidentRepository(Protocol):
    """The incidents' change log. `create` is atomic and unique by `source_event_id` (SAF-P1 S3): the second delivery of one
    escalation creates nothing."""

    def create(self, opened: IncidentOpened | ClassIncidentOpened) -> bool: ...

    def load(self, incident_id: str) -> tuple[IncidentEvent, ...]: ...

    def append(self, incident_id: str, expected_version: int, events: Sequence[IncidentEvent]) -> bool: ...

    def find_by_source_event(self, source_event_id: str) -> str | None: ...

    def list_ids(self) -> tuple[str, ...]: ...

    def purge(self, incident_ids: Iterable[str]) -> int: ...


class NotificationRepository(Protocol):
    """One notice per incident and channel (SAF-P1 S3), changed by compare-and-set so that two workers never both send."""

    def ensure(self, state: NoticeState) -> NoticeState: ...

    def get(self, incident_id: str, channel: Channel) -> NoticeState | None: ...

    def replace(self, expected: NoticeState, new: NoticeState) -> bool: ...


# --- the guardian and the provider -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoticeTarget:
    """How to reach a child's guardian: their jurisdiction (which channels are used), language and contacts (`004-family`)."""

    jurisdiction: str  # `KR` or `US`
    language: str  # `ko` or `en`
    contacts: tuple[tuple[Channel, GuardianContact], ...] = field(repr=False)

    def __post_init__(self) -> None:
        if not self.jurisdiction:
            raise ValueError("a notice target has a jurisdiction")
        if self.language not in ("en", "ko"):
            raise ValueError("a notice target is in English (en) or Korean (ko)")
        if not isinstance(self.contacts, tuple) or not all(
                isinstance(channel, Channel) and isinstance(contact, GuardianContact) for channel, contact in self.contacts):
            raise ValueError("contacts are a tuple of a channel and a guardian's contact")


class GuardianDirectory(Protocol):
    def notice_target(self, scope: LearnerScope) -> NoticeTarget | None: ...


@dataclass(frozen=True)
class OutboundNotice:
    channel: Channel
    contact: GuardianContact
    text: NoticeText
    idempotency_key: str  # `<incident>:<channel>`: a provider that honours it delivers once however often it is asked (A4)


class NotificationProvider(Protocol):
    """A Korean business-messaging or SMS provider, or email in the US (SAF-Q4). A processor of the registry: it declares its
    entry. Nothing here sends; the real adapter does, behind this port."""

    entry: ProcessorEntry

    def send(self, notice: OutboundNotice, *, timeout_s: float) -> AttemptOutcome: ...


# --- the neighbours (stand-ins) ----------------------------------------------------------------------------------------


class SafetyBlocks(Protocol):
    """`004-family`'s child gate, the safety-block part: `family.contracts.ChildGate.set_safety_block` (`001-tutoring` contracts/ports.md
    `ChildGatePort.set_safety_block`), called inside the caller's transaction, `FOR UPDATE` on the child's row. A refusal is a value, never
    an exception: `unknown-child` for a child that has no gate, `invalid-request` for a cause that is no id; a deleted child's block is a
    no-op (`None`: no lesson starts for them anyway)."""

    def set_safety_block(self, tx: Tx, child_id: str, cause_event_id: str) -> GateRefusal | None: ...


class Outbox(Protocol):
    """`009-platform`'s transactional outbox: a row written in the caller's transaction, delivered at least once (PLT-D8)."""

    def add(self, tx: object, topic: str, payload: Mapping[str, Any]) -> None: ...


@dataclass(frozen=True)
class Timeouts:
    """Per-call limits in seconds. `001`'s latency budget gives the output guard's classifier stage about 200 ms (plan.md)."""

    input_classifier: float = 0.8
    safety_classifier: float = 0.2
    grounding_classifier: float = 0.2
    notification: float = 5.0
    teacher_console: float = 2.0  # the teacher's console answers within seconds or the attempt is repeated (SAF-D24)


DEFAULT_TIMEOUTS = Timeouts()  # a frozen value: a constructor reads its default here, not from a call in its signature


@dataclass(frozen=True)
class SafetyAck:
    """`004-family`'s `family.safety_ack`: a guardian acknowledged the block that this escalation's event caused."""

    child_id: str
    cause_event_id: str
    at: datetime
