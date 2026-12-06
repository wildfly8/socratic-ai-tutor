"""The notification and the escalation's co-transaction (specs/005-safety FR-SAF-6, SAF-D7, SAF-D10, SAF-D35; SAF-P1).

`EscalationCommit` is the part of `001`'s commit of an unsafe response that belongs to this context: the learner gate's safety
block and the outbox row, written in the caller's transaction, so that no lesson can start between the unsafe response and
the incident (S1, S4). A gate that refuses the block (`GateRefusal`) fails the commit with `BlockRefused`, and nothing is written.
`Notifier` tells the recipient the incident was opened with, in English and in general terms (no transcript, no category), five
attempts over fifteen minutes, and when the budget is spent marks the incident `NotifyFailed`, which puts it first in the
reviewer's queue. The recipient follows the learner's band, fixed when the incident opened (SAF-D35): a minor's guardian, from
`004`'s `NoticeContacts`; for an adult support's alert, from the roster, and no third party is asked or told. A recipient that
cannot be found fails the notice at once. A crash anywhere repeats an attempt, never skips one: the claim on an attempt lapses,
and the provider is asked with one idempotency key per incident and channel (assumption A4).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from socratic_ai_tutor.family.contracts import NoticeContacts, Tx
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.learnerdata import GuardianContact

from ..contracts import TOPIC, BlockRefused, Escalation
from ..domain.categories import Channel, RecipientKind, is_urgent
from ..domain.incident import IncidentStatus, MarkNotified, MarkNotifyFailed
from ..domain.notice import (
    AttemptOutcome,
    NoticeStatus,
    begin_attempt,
    build_link,
    finish_attempt,
    new_notice,
    render_notice,
    select_channel,
)
from .incidents import IncidentService
from .ports import (
    DEFAULT_TIMEOUTS,
    NotificationProvider,
    NotificationRepository,
    OutboundNotice,
    Outbox,
    SafetyBlocks,
    SupportRoster,
    Timeouts,
)

_PROBE_INCIDENT = "probe"  # any valid incident id: a link is built once at start, to check the address


class EscalationCommit:
    """`contracts.EscalationRecording`: called by `001` inside the transaction that appends `ResponseRecorded(Unsafe)`."""

    def __init__(self, gate: SafetyBlocks, outbox: Outbox) -> None:
        self._gate = gate
        self._outbox = outbox

    def record(self, tx: Tx, escalation: Escalation) -> None:
        refusal = self._gate.set_safety_block(tx, escalation.learner_id, escalation.event_id)  # S1: with the event, not after it
        if refusal is not None:  # the gate answers with a value; a block that was not set must not commit with its event
            raise BlockRefused(refusal.code)
        self._outbox.add(tx, TOPIC, escalation.to_payload())  # S4: the row commits with the event


class NotifyStep(Enum):
    SKIPPED = "skipped"  # no such incident, or it is no longer waiting for a notice
    NOTIFIED = "notified"
    FAILED = "failed"  # the budget is spent or the provider refuses this contact: the reviewer is told instead
    RETRY = "retry"  # an attempt failed; the next is scheduled
    WAITING = "waiting"  # the next attempt is not due, or another worker holds it
    RACED = "raced"  # another worker took the attempt first


@dataclass(frozen=True)
class NotifyResult:
    step: NotifyStep
    incident_id: str


def _channel(name: str) -> Channel | None:
    """A channel this context can send on, from the name `004` stores for a guardian; none for a name it does not know."""
    try:
        return Channel(name)
    except ValueError:
        return None


class Notifier:
    def __init__(
        self, *, incidents: IncidentService, notices: NotificationRepository, guardians: NoticeContacts, support: SupportRoster,
        provider: NotificationProvider, portal_url: str, clock: Clock, timeouts: Timeouts = DEFAULT_TIMEOUTS,
    ) -> None:
        for kind in RecipientKind:  # the portal address is an https URL: fail at start, not at the first incident
            build_link(portal_url, _PROBE_INCIDENT, kind)
        self._incidents = incidents
        self._notices = notices
        self._guardians = guardians
        self._support = support
        self._provider = provider
        self._portal_url = portal_url
        self._clock = clock
        self._timeouts = timeouts

    def run_due(self) -> list[NotifyResult]:
        """One pass over every incident still waiting for its notice (a scheduler calls this every few seconds)."""
        waiting = [s.incident_id for s in self._incidents.states() if s.status is IncidentStatus.OPEN]
        return [self.process(incident_id) for incident_id in waiting]

    def process(self, incident_id: str) -> NotifyResult:
        state = self._incidents.get(incident_id)
        if state is None or state.status is not IncidentStatus.OPEN:
            return NotifyResult(NotifyStep.SKIPPED, incident_id)
        kind = state.recipient_kind  # fixed when the incident opened, from the learner's band (SAF-D35)
        contacts = self._contacts(kind, state.learner_id)
        if not contacts:
            return self._fail(incident_id, "no_contact")  # a recipient that cannot be found: the reviewer is told at once
        channel = select_channel(candidate for candidate, _ in contacts if candidate is not None)
        if channel is None:
            return self._fail(incident_id, "no_channel")
        now = self._clock.now()
        # the schedule counts from the first attempt, not from the incident: a notifier that starts late does not fire
        # every retry at once
        notice = self._notices.ensure(new_notice(incident_id, channel, kind, max(state.opened_at, now)))
        if notice.status is NoticeStatus.SENT:  # sent, but the incident was not told (a crash between the two): repair
            return self._mark_notified(incident_id, channel, notice.sent_at)
        if notice.status is NoticeStatus.FAILED:
            return self._fail(incident_id, notice.failure)
        claimed = begin_attempt(notice, now)
        if claimed is None:
            return NotifyResult(NotifyStep.WAITING, incident_id)
        if not self._notices.replace(notice, claimed):
            return NotifyResult(NotifyStep.RACED, incident_id)
        contact = next(contact for candidate, contact in contacts if candidate is channel)  # one notice per channel: the first contact
        text = render_notice(kind, is_urgent(state.severity), build_link(self._portal_url, incident_id, kind), channel)
        outcome = self._send(OutboundNotice(kind, channel, contact, text, f"{incident_id}:{channel.value}"))
        finished = finish_attempt(claimed, outcome, self._clock.now())
        self._notices.replace(claimed, finished)
        if finished.status is NoticeStatus.SENT:
            return self._mark_notified(incident_id, channel, finished.sent_at)
        if finished.status is NoticeStatus.FAILED:
            return self._fail(incident_id, finished.failure)
        return NotifyResult(NotifyStep.RETRY, incident_id)

    def _contacts(self, kind: RecipientKind, learner_id: str) -> tuple[tuple[Channel | None, GuardianContact], ...]:
        """Who is on record for this kind, and on which channel (none for a channel name this context cannot send on): a minor's
        guardians as `004` publishes them, or support's roster. The other kind is never asked (SAF-D35)."""
        if kind is RecipientKind.SUPPORT:
            return tuple((entry.channel, entry.contact) for entry in self._support.contacts())
        return tuple((_channel(recipient.channel), recipient.contact) for recipient in self._guardians.contacts_for(LearnerId(learner_id)))

    def _send(self, notice: OutboundNotice) -> AttemptOutcome:
        try:
            return self._provider.send(notice, timeout_s=self._timeouts.notification)
        except Exception:  # noqa: BLE001  (a typed failure at the boundary: an error is a transient failure, the attempt repeats)
            return AttemptOutcome.TRANSIENT

    def _mark_notified(self, incident_id: str, channel: Channel, at: datetime | None) -> NotifyResult:
        # a sent notice names the time it was sent; one that does not (a state no run reaches) is repaired at the time it is found
        self._incidents.execute(incident_id, MarkNotified(channel, at if at is not None else self._clock.now()))
        return NotifyResult(NotifyStep.NOTIFIED, incident_id)

    def _fail(self, incident_id: str, reason: str | None) -> NotifyResult:
        self._incidents.execute(incident_id, MarkNotifyFailed(reason or "unknown", self._clock.now()))
        return NotifyResult(NotifyStep.FAILED, incident_id)
