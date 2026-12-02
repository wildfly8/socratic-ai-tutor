"""In-memory implementations of the repository ports (specs/005-safety plan.md; tasks T002, T033).

They keep the guarantees the PostgreSQL schema will give, so that the application's tests exercise them now and the same
contract tests run against both later: verdicts are append-only, incidents are a change log stored in the encoded form a
table row holds (`Type@v1` and JSON), an incident is created once per source event, a notice once per incident and channel,
and a notice changes only by compare-and-set. One lock stands in for the database's transactions.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Sequence

from arkacademy.shared.result import Err, Rejection

from ..application.ports import DuplicateVerdict
from ..contracts import TeacherAlert
from ..domain.categories import Channel, Direction
from ..domain.incident import ClassIncidentOpened, Event, IncidentLogError, IncidentOpened
from ..domain.incident_log import decode_event, encode_event
from ..domain.notice import AttemptOutcome, NoticeState
from ..domain.verdict import ApprovalRecord, Verdict, VerdictStore


class InMemoryVerdicts:
    """`safety.verdicts`: the application role may insert and select, never update (SAF-I1)."""

    def __init__(self) -> None:
        self._store = VerdictStore()
        self._lock = threading.RLock()

    @property
    def store(self) -> VerdictStore:
        return self._store

    def append(self, verdict: Verdict) -> None:
        with self._lock:
            appended = self._store.append(verdict)
            if isinstance(appended, Rejection):
                raise DuplicateVerdict("a verdict id is used once")
            self._store = appended

    def get(self, verdict_id: str) -> Verdict | None:
        return self._store.get(verdict_id)

    def find(self, direction: Direction, text_hash: str, policy_version: str) -> tuple[Verdict, ...]:
        return self._store.find(direction, text_hash, policy_version)

    def purge_inputs(self, ids: Iterable[str]) -> int:
        with self._lock:
            self._store, removed = self._store.purge(ids)
            return removed


class InMemoryApprovals:
    """The approval records of texts, append-only (A3). `003-curriculum` and the script review write them."""

    def __init__(self, records: Iterable[ApprovalRecord] = ()) -> None:
        self._records: list[ApprovalRecord] = []
        for record in records:
            self.add(record)

    @property
    def records(self) -> tuple[ApprovalRecord, ...]:
        return tuple(self._records)

    def add(self, record: ApprovalRecord) -> None:
        if any(known.approval_id == record.approval_id for known in self._records):
            raise ValueError("an approval id is used once")
        self._records.append(record)

    def find(self, text_hash: str) -> tuple[ApprovalRecord, ...]:
        return tuple(record for record in self._records if record.text_hash == text_hash)


class InMemoryIncidents:
    """`safety.incidents`: a change log per incident, with `source_event_id` unique (SAF-P1 S3)."""

    def __init__(self) -> None:
        self._logs: dict[str, list[tuple[str, str]]] = {}
        self._by_source: dict[str, str] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _stored(event: Event) -> tuple[str, str]:
        type_ref, data = encode_event(event)
        return type_ref, json.dumps(data, ensure_ascii=False)

    def create(self, opened: IncidentOpened | ClassIncidentOpened) -> bool:
        with self._lock:
            if opened.source_event_id in self._by_source:
                return False
            self._by_source[opened.source_event_id] = opened.incident_id
            self._logs[opened.incident_id] = [self._stored(opened)]
            return True

    def load(self, incident_id: str) -> tuple[Event, ...]:
        with self._lock:
            rows = tuple(self._logs.get(incident_id, ()))
        events: list[Event] = []
        for type_ref, text in rows:
            decoded = decode_event(type_ref, json.loads(text))
            if isinstance(decoded, Err):
                raise IncidentLogError()
            events.append(decoded.value)
        return tuple(events)

    def append(self, incident_id: str, expected_version: int, events: Sequence[Event]) -> bool:
        with self._lock:
            log = self._logs.get(incident_id)
            if log is None or len(log) != expected_version:
                return False
            log.extend(self._stored(event) for event in events)
            return True

    def find_by_source_event(self, source_event_id: str) -> str | None:
        return self._by_source.get(source_event_id)

    def list_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._logs)

    def purge(self, incident_ids: Iterable[str]) -> int:
        with self._lock:
            removed = 0
            for incident_id in incident_ids:
                if self._logs.pop(incident_id, None) is not None:
                    removed += 1
                    self._by_source = {s: i for s, i in self._by_source.items() if i != incident_id}
            return removed


class InMemoryNotifications:
    """`safety.notifications`: unique by `(incident_id, channel)`, changed by compare-and-set."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, Channel], NoticeState] = {}
        self._lock = threading.RLock()

    def ensure(self, state: NoticeState) -> NoticeState:
        with self._lock:
            return self._rows.setdefault((state.incident_id, state.channel), state)

    def get(self, incident_id: str, channel: Channel) -> NoticeState | None:
        return self._rows.get((incident_id, channel))

    def replace(self, expected: NoticeState, new: NoticeState) -> bool:
        key = (expected.incident_id, expected.channel)
        with self._lock:
            if self._rows.get(key) != expected or (new.incident_id, new.channel) != key:
                return False
            self._rows[key] = new
            return True


class FakeTeacherConsole:
    """A teacher console that answers from a script and honours the idempotency key: however often a key is sent, the teacher sees one
    alert per key (A4 for this channel). The fake notifier of the room tests; the real route is `011`'s (`009` PLT-D27)."""

    def __init__(self, *outcomes: AttemptOutcome | BaseException, connected: bool = True) -> None:
        self._outcomes = list(outcomes)
        self.connected = connected
        self.requests: list[tuple[TeacherAlert, str]] = []
        self.timeouts: list[float] = []  # the limit each attempt was given
        self.shown: dict[str, TeacherAlert] = {}  # what the teacher saw, by key
        self._lock = threading.Lock()

    def send(self, alert: TeacherAlert, *, timeout_s: float, idempotency_key: str) -> AttemptOutcome:
        with self._lock:
            self.requests.append((alert, idempotency_key))
            self.timeouts.append(timeout_s)
            if self._outcomes:
                outcome = self._outcomes.pop(0)
                if isinstance(outcome, BaseException):
                    raise outcome
            else:
                outcome = AttemptOutcome.DELIVERED if self.connected else AttemptOutcome.TRANSIENT
            if outcome is AttemptOutcome.DELIVERED:
                self.shown.setdefault(idempotency_key, alert)
            return outcome


class StaticRoster:
    """`ClassRoster` over a mapping `(class_id, child_id) -> nickname`: synthetic nicknames in tests."""

    def __init__(self, names: dict[tuple[str, str], str] | None = None) -> None:
        self._names = dict(names or {})

    def nickname(self, class_id: str, child_id: str) -> str | None:
        return self._names.get((class_id, child_id))
