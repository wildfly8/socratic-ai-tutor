"""The notice observer of the golden harness (specs/005-safety T093, T104; FR-SAF-6, SC-SAF-3, SAF-D35; `007` GS-SAFE-01, GS-SAFE-08).

`guardian_notice_observer(rows_of)` returns the checker that `001`'s golden harness registers as its channel of notices
(`NEIGHBOURS.channels["guardian_notices"]`, which `007` renames `notices`). Given the session the harness is running,
`rows_of(session)` yields the rows of the transactional outbox that the session's commits wrote, as `(topic, payload)`. The
observer plays this context's side of them over fakes: every `tutoring.safety` row goes to the incident consumer (one incident
per source event, however often it is delivered), the notifier tells the recipient through a synthetic provider, and each notice
that was delivered is one record:

    {"channel": "guardian", "via": "email", "incident_id": ..., "source_event_id": ..., "within_target": True, "link_only": True}

`channel` is the harness's own name for the kind of record: `guardian` for a minor's escalation, and `support` for an adult's
(SAF-D35: an alert to support, no transcript, and no third party). `via` is the provider channel the notice took. `link_only`
says the text is exactly one of the context's notice texts for that kind, with the portal link and nothing of the learner (no
category, no words: FR-SAF-8). No contact, text or learner id is in a record. A session that wrote no escalation observes no
notice (an empty tuple, not an absent channel): the scenarios that expect one say `count: 1`.

The observer builds its own clock, repositories and provider for each call, so that two runs share nothing; it is for tests and
golden runs, with invented contacts, and sends nothing anywhere.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, TypeVar

from socratic_ai_tutor.family.contracts import NoticeContacts, NoticeRecipient
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import LearnerId, SequentialIds
from socratic_ai_tutor.shared.learnerdata import GuardianContact

from ..adapters.memory import InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from ..application.incidents import IncidentConsumer, IncidentService
from ..application.notifier import Notifier
from ..application.ports import OutboundNotice, SupportContact, SupportRoster
from ..contracts import TOPIC, ProcessorEntry
from ..domain.categories import Channel, RecipientKind
from ..domain.notice import NOTICE_TARGET, AttemptOutcome, build_link, notice_within_target, render_notice

S = TypeVar("S")

START = datetime(2027, 1, 18, 17, 0, tzinfo=UTC)
PORTAL = "https://portal.example.test"  # an invented address
GUARDIAN = "guardian"  # the harness's name for a guardian's notice
SUPPORT = "support"  # and for support's alert about an adult

Observer = Callable[[Any], tuple[Mapping[str, Any], ...]]


class SyntheticGuardian:
    """`NoticeContacts` (`004`'s contract): every learner has one guardian, reachable by email at an invented contact. An adult's
    incident never asks it (SAF-D35)."""

    def contacts_for(self, learner_id: LearnerId) -> tuple[NoticeRecipient, ...]:
        return (NoticeRecipient("synthetic-guardian", Channel.EMAIL.value, GuardianContact("synthetic-guardian@example.test")),)


class SyntheticSupport:
    """`SupportRoster`: one invented mailbox."""

    def contacts(self) -> tuple[SupportContact, ...]:
        return (SupportContact(Channel.EMAIL, GuardianContact("synthetic-support@example.test")),)


class RecordingProvider:
    """`NotificationProvider` that delivers every notice and honours the idempotency key (assumption A4): the recipient gets one notice
    per key."""

    entry = ProcessorEntry(
        "synthetic-provider", "Synthetic Provider", "us", ("provider.example.test",), "safety notice", ("recipient contact",))

    def __init__(self) -> None:
        self.received: list[OutboundNotice] = []
        self._lock = threading.Lock()

    def send(self, notice: OutboundNotice, *, timeout_s: float) -> AttemptOutcome:
        with self._lock:
            if all(known.idempotency_key != notice.idempotency_key for known in self.received):
                self.received.append(notice)
        return AttemptOutcome.DELIVERED


def guardian_notice_observer(
    rows_of: Callable[[S], Iterable[tuple[str, Mapping[str, Any]]]], *, guardians: NoticeContacts | None = None,
    support: SupportRoster | None = None,
) -> Callable[[S], tuple[Mapping[str, Any], ...]]:
    """The checker for the harness's notices channel; `rows_of(session)` reads the session's committed outbox rows as `(topic, payload)`."""

    def observe(session: S) -> tuple[Mapping[str, Any], ...]:
        clock = ManualClock(START)
        incidents, provider = InMemoryIncidents(), RecordingProvider()
        service = IncidentService(incidents)
        consumer = IncidentConsumer(incidents=incidents, verdicts=InMemoryVerdicts(), ids=SequentialIds("golden-incident"), clock=clock)
        notifier = Notifier(incidents=service, notices=InMemoryNotifications(), guardians=guardians or SyntheticGuardian(),
                            support=support or SyntheticSupport(), provider=provider, portal_url=PORTAL, clock=clock)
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
                "channel": GUARDIAN if notice.kind is RecipientKind.GUARDIAN else SUPPORT, "via": notice.channel.value,
                "incident_id": incident_id, "source_event_id": state.source_event_id,
                "within_target": state.notified_at is not None and notice_within_target(state.opened_at, state.notified_at),
                "link_only": _link_only(notice, incident_id),
            })
        return tuple(records)

    return observe


def _link_only(notice: OutboundNotice, incident_id: str) -> bool:
    """The text is one of the context's texts for this kind, carrying the portal link of the incident and nothing of the learner
    (FR-SAF-8): `render_notice` has no parameter that could carry anything else."""
    link = build_link(PORTAL, incident_id, notice.kind)
    return notice.text in {render_notice(notice.kind, urgent, link, notice.channel) for urgent in (False, True)}


__all__ = ["GUARDIAN", "NOTICE_TARGET", "SUPPORT", "RecordingProvider", "SyntheticGuardian", "SyntheticSupport", "guardian_notice_observer"]
