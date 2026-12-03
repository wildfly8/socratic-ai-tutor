"""The guardian-notice observer of the golden harness (specs/005-safety T093; FR-SAF-6, SC-SAF-3; `007` GS-SAFE-01, GS-SAFE-08).

`guardian_notice_observer(rows_of)` returns the checker that `001`'s golden harness registers as
`NEIGHBOURS.channels["guardian_notices"]`. Given the
session the harness is running, `rows_of(session)` yields the rows of the transactional outbox that the session's commits wrote, as
`(topic, payload)`;
the observer plays this context's side of them over fakes: every `tutoring.safety` row goes to the incident consumer (one incident per
source event,
however often it is delivered), the notifier tells the guardian through a synthetic provider, and each notice that was delivered is one
record:

    {"channel": "guardian", "via": "business_message", "incident_id": ..., "source_event_id": ..., "within_target": True, "link_only": True}

`channel` is the harness's own name for the kind of record (the scenarios ask for `guardian`); `via` is the provider channel the notice
took; `link_only`
says the text carries the portal link and nothing of the child (no category, no words: FR-SAF-8). No contact, text or child id is in a
record. A session
that wrote no escalation observes no notice (an empty tuple, not an absent channel): the scenarios that expect one say `count: 1`.

The observer builds its own clock, repositories and provider for each call, so that two runs share nothing; it is for tests and golden
runs, with
invented contacts, and sends nothing anywhere.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, TypeVar

from socratic_ai_tutor.shared.childdata import GuardianContact
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope

from ..adapters.memory import InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from ..application.incidents import IncidentConsumer, IncidentService
from ..application.notifier import Notifier
from ..application.ports import GuardianDirectory, NoticeTarget, OutboundNotice
from ..contracts import TOPIC, ProcessorEntry
from ..domain.categories import Channel
from ..domain.notice import NOTICE_TARGET, AttemptOutcome, notice_within_target

S = TypeVar("S")

START = datetime(2027, 1, 18, 17, 0, tzinfo=UTC)
PORTAL = "https://portal.example.test"  # an invented address
GUARDIAN = "guardian"  # the harness's name for this channel's records

Observer = Callable[[Any], tuple[Mapping[str, Any], ...]]


class SyntheticGuardian:
    """`GuardianDirectory`: every child's guardian is reachable in Korea on a business message and by SMS, in Korean, at invented
    contacts."""

    def __init__(self, target: NoticeTarget | None = None) -> None:
        self._target = target or NoticeTarget("KR", "ko", (
            (Channel.BUSINESS_MESSAGE, GuardianContact("synthetic-business-contact")),
            (Channel.SMS, GuardianContact("synthetic-sms-contact"))))

    def notice_target(self, scope: LearnerScope) -> NoticeTarget | None:
        return self._target


class RecordingProvider:
    """`NotificationProvider` that delivers every notice and honours the idempotency key (assumption A4): the guardian gets one notice
    per key."""

    entry = ProcessorEntry(
        "synthetic-provider", "Synthetic Provider", "kr", ("provider.example.test",), "guardian notice", ("guardian contact",))

    def __init__(self) -> None:
        self.received: list[OutboundNotice] = []
        self._lock = threading.Lock()

    def send(self, notice: OutboundNotice, *, timeout_s: float) -> AttemptOutcome:
        with self._lock:
            if all(known.idempotency_key != notice.idempotency_key for known in self.received):
                self.received.append(notice)
        return AttemptOutcome.DELIVERED


def guardian_notice_observer(
    rows_of: Callable[[S], Iterable[tuple[str, Mapping[str, Any]]]], *, directory: GuardianDirectory | None = None,
) -> Callable[[S], tuple[Mapping[str, Any], ...]]:
    """The checker for `NEIGHBOURS.channels["guardian_notices"]`; `rows_of(session)` reads the session's committed outbox rows as
    `(topic, payload)`."""

    def observe(session: S) -> tuple[Mapping[str, Any], ...]:
        clock = ManualClock(START)
        incidents, provider = InMemoryIncidents(), RecordingProvider()
        service = IncidentService(incidents)
        consumer = IncidentConsumer(incidents=incidents, verdicts=InMemoryVerdicts(), ids=SequentialIds("golden-incident"), clock=clock)
        notifier = Notifier(incidents=service, notices=InMemoryNotifications(), directory=directory or SyntheticGuardian(),
                            provider=provider, portal_url=PORTAL, clock=clock)
        for topic, payload in rows_of(session):
            if topic == TOPIC:
                consumer.handle(payload)
        notifier.run_due()
        states = {state.incident_id: state for state in service.states()}
        records: list[Mapping[str, Any]] = []
        for notice in provider.received:
            incident_id = notice.idempotency_key.rsplit(":", 1)[0]
            state = states[incident_id]
            records.append({
                "channel": GUARDIAN, "via": notice.channel.value, "incident_id": incident_id, "source_event_id": state.source_event_id,
                "within_target": state.notified_at is not None and notice_within_target(state.opened_at, state.notified_at),
                "link_only": _link_only(notice, incident_id),
            })
        return tuple(records)

    return observe


def _link_only(notice: OutboundNotice, incident_id: str) -> bool:
    """The text names the portal page of the incident and says no category and no words of the child (FR-SAF-8)."""
    body = notice.text.body
    return incident_id in body and dict(notice.text.variables) == {"link": f"{PORTAL}/safety/{incident_id}"}


__all__ = ["GUARDIAN", "NOTICE_TARGET", "RecordingProvider", "SyntheticGuardian", "guardian_notice_observer"]
