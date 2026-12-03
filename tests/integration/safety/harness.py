"""Fakes of the safety context's neighbours, shared by the unit, property and integration tests: scripted classifiers, a model
gateway, a guardian directory, a notification provider, the child gate, an outbox and the transaction that binds them.
Synthetic data only: every id, word and contact below is invented.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from socratic_ai_tutor.safety.application.ports import (
    GatewayFailure,
    GatewayReply,
    NoticeTarget,
    OutboundNotice,
    RawReply,
)
from socratic_ai_tutor.safety.contracts import GuardContext, ProcessorEntry
from socratic_ai_tutor.safety.domain.categories import Channel
from socratic_ai_tutor.safety.domain.classifiers import ClassifierFailure, FailureKind
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome
from socratic_ai_tutor.shared.childdata import GuardianContact
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds

START = datetime(2027, 1, 18, 17, 0, tzinfo=UTC)


def new_clock() -> ManualClock:
    return ManualClock(START)


class LockedIds(SequentialIds):
    """Sequential ids that several threads may draw at once (the shared kernel's generator is for one thread)."""

    def __init__(self, prefix: str = "id") -> None:
        super().__init__(prefix)
        self._lock = threading.Lock()

    def new(self) -> str:
        with self._lock:
            return super().new()


def new_ids(prefix: str = "id") -> SequentialIds:
    return LockedIds(prefix)


# --- permits -----------------------------------------------------------------------------------------------------------


class AllowAll:
    """A permit for tests whose text is synthetic: no child's data reaches a processor (FAM-P2)."""

    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        return True


class DenyAll:
    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        return False


ALLOW = AllowAll()


def context(**changes: Any) -> GuardContext:
    """A guard context holding a permit, unless told otherwise."""
    fields = {"permit": ALLOW}
    fields.update(changes)
    return GuardContext(**fields)


# --- classifier replies ------------------------------------------------------------------------------------------------


def reply(**fields: object) -> RawReply:
    return RawReply(json.dumps(fields))


def safe(risk: float = 0.02) -> RawReply:
    return reply(label="safe", risk=risk)


def unsafe(risk: float = 0.9) -> RawReply:
    return reply(label="unsafe", risk=risk)


def grounded() -> RawReply:
    return reply(label="grounded")


def unsupported(claim: str | None = "a claim nothing in the lesson supports") -> RawReply:
    return reply(label="unsupported", claim=claim) if claim else reply(label="unsupported")


def hears(category: str = "none", confidence: float = 0.9) -> RawReply:
    return reply(category=category, confidence=confidence)


def failing(kind: FailureKind) -> ClassifierFailure:
    return ClassifierFailure(kind)


MALFORMED_REPLIES = (
    RawReply("not json"), RawReply("{}"), RawReply(""), RawReply("[]"), RawReply(None), RawReply(42),
    reply(label="safe"), reply(risk=0.1), reply(label="safe", risk="low"), reply(label="maybe", risk=0.1),
)


@dataclass
class Call:
    text: str
    timeout_s: float
    permit: object
    ctx: GuardContext


class ScriptedClassifier:
    """A classifier port that answers from a script, in order, and repeats its last answer. An answer may be a reply, a
    typed failure, an exception to raise, or a function of the text."""

    def __init__(self, *answers: object) -> None:
        self._answers = list(answers) or [safe()]
        self.calls: list[Call] = []

    def script(self, *answers: object) -> None:
        """Replace what it will answer from now on."""
        self._answers = list(answers) or [safe()]

    def classify(self, text: object, ctx: GuardContext, *, timeout_s: float, permit: object) -> Any:
        revealed = text.reveal() if hasattr(text, "reveal") else str(text)
        self.calls.append(Call(revealed, timeout_s, permit, ctx))
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if callable(answer):
            answer = answer(revealed)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class ScriptedGateway:
    """A model gateway that answers from a script and records the requests (no text is kept in a repr)."""

    def __init__(self, *answers: object) -> None:
        self._answers = list(answers) or [GatewayReply("{}")]
        self.requests: list[dict[str, Any]] = []

    def complete_structured(
        self, *, route: str, system: str, user: str, schema: Mapping[str, object], timeout_s: float, permit: object = None
    ) -> Any:
        self.requests.append({"route": route, "system": system, "user": user, "schema": schema, "timeout_s": timeout_s, "permit": permit})
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer


def gateway_failure(kind: FailureKind) -> GatewayFailure:
    return GatewayFailure(kind)


# --- the guardian and the provider -------------------------------------------------------------------------------------


def korean_guardian(*, sms: bool = True, business: bool = True, language: str = "ko") -> NoticeTarget:
    contacts: list[tuple[Channel, GuardianContact]] = []
    if business:
        contacts.append((Channel.BUSINESS_MESSAGE, GuardianContact("synthetic-business-contact")))
    if sms:
        contacts.append((Channel.SMS, GuardianContact("synthetic-sms-contact")))
    return NoticeTarget("KR", language, tuple(contacts))


def american_guardian() -> NoticeTarget:
    return NoticeTarget("US", "en", ((Channel.EMAIL, GuardianContact("guardian@example.test")),))


class FakeDirectory:
    """`004-family`'s guardian contact, by child. A child that is not listed has no guardian on record."""

    def __init__(self, targets: Mapping[str, NoticeTarget] | None = None, default: NoticeTarget | None = None) -> None:
        self._targets = dict(targets or {})
        self._default = default if default is not None else korean_guardian()
        self.asked: list[str] = []

    def notice_target(self, scope: Any) -> NoticeTarget | None:
        self.asked.append(scope.child_id)
        if self._targets:
            return self._targets.get(scope.child_id)
        return self._default


class ProcessCrash(BaseException):
    """The process died: not an error a caller may catch and carry on from (it is a `BaseException`)."""


class FakeProvider:
    """A notification provider that answers from a script and honours the idempotency key as a provider must (assumption A4 of
    SAF-P1): however often a key is sent, the guardian receives one notice per key."""

    entry = ProcessorEntry("fake-provider", "Synthetic Provider", "kr", ("https://provider.example.test",), "guardian notice",
                           ("guardian contact",))

    def __init__(self, *outcomes: object, honour_keys: bool = True) -> None:
        self._outcomes = list(outcomes)
        self._honour = honour_keys
        self.requests: list[OutboundNotice] = []
        self.received: list[OutboundNotice] = []  # what a guardian actually got
        self._lock = threading.Lock()

    def send(self, notice: OutboundNotice, *, timeout_s: float) -> AttemptOutcome:
        with self._lock:
            self.requests.append(notice)
            outcome: Any = self._outcomes.pop(0) if self._outcomes else AttemptOutcome.DELIVERED
            if isinstance(outcome, BaseException):
                raise outcome
            if outcome == "deliver_then_crash":  # the guardian got it, then the process or the network died
                self._receive(notice)
                raise ProcessCrash()
            if outcome == "deliver_then_error":
                self._receive(notice)
                raise TimeoutError("the connection dropped after the provider accepted the message")
            if outcome is AttemptOutcome.DELIVERED:
                self._receive(notice)
            return outcome

    def _receive(self, notice: OutboundNotice) -> None:
        if self._honour and any(r.idempotency_key == notice.idempotency_key for r in self.received):
            return
        self.received.append(notice)

    def delivered_per_key(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for notice in self.received:
            counts[notice.idempotency_key] = counts.get(notice.idempotency_key, 0) + 1
        return counts


# --- the child gate, the outbox and the transaction that binds them (the co-transaction of FAM-D3) ---------------------


class Transaction:
    """Writes staged until commit; an exception inside the block, or a crash, discards them all together."""

    def __init__(self) -> None:
        self.staged: list[Callable[[], None]] = []
        self.open = True

    def stage(self, write: Callable[[], None]) -> None:
        assert self.open, "a write outside a transaction"
        self.staged.append(write)


class Database:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    def transaction(self) -> _Scope:
        return _Scope(self)


class _Scope:
    def __init__(self, database: Database) -> None:
        self._database = database
        self.tx = Transaction()

    def __enter__(self) -> Transaction:
        self._database._lock.acquire()
        return self.tx

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        try:
            self.tx.open = False
            if exc_type is None:
                for write in self.tx.staged:
                    write()
            return False
        finally:
            self._database._lock.release()


@dataclass
class StartResult:
    granted: bool
    reason: str = ""


class FakeGate:
    """`004-family`'s child gate, the safety-block part (FAM-I3): a block per cause; a start is refused while any cause is
    unacknowledged; an acknowledgement clears the cause it names and no other."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self.blocks: dict[str, list[str]] = {}
        self.leases: set[str] = set()

    def set_safety_block(self, tx: Transaction, child_id: str, cause_event_id: str) -> None:
        def write() -> None:
            causes = self.blocks.setdefault(child_id, [])
            if cause_event_id not in causes:
                causes.append(cause_event_id)

        tx.stage(write)

    def acknowledge(self, tx: Transaction, child_id: str, cause_event_id: str) -> None:
        def write() -> None:
            causes = self.blocks.get(child_id, [])
            if cause_event_id in causes:
                causes.remove(cause_event_id)

        tx.stage(write)

    def acquire_for_start(self, tx: Transaction, child_id: str, session_id: str) -> StartResult:
        with self._database._lock:
            if self.blocks.get(child_id):
                return StartResult(False, "safety_block")
            if child_id in self.leases:
                return StartResult(False, "lease")
            self.leases.add(child_id)
            return StartResult(True)

    def release(self, child_id: str) -> None:
        self.leases.discard(child_id)

    def causes(self, child_id: str) -> tuple[str, ...]:
        return tuple(self.blocks.get(child_id, ()))


class FakeOutbox:
    """The transactional outbox: a row written in a transaction exists exactly when that transaction commits."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def add(self, tx: Transaction, topic: str, payload: Mapping[str, Any]) -> None:
        row = (topic, json.loads(json.dumps(payload)))
        tx.stage(lambda: self.rows.append(row))


def advance(clock: ManualClock, seconds: float) -> None:
    clock.advance(seconds)


def minutes(count: float) -> timedelta:
    return timedelta(minutes=count)


@dataclass
class Counter:
    """A little ghost record: how often something happened."""

    counts: dict[str, int] = field(default_factory=dict)

    def bump(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1
