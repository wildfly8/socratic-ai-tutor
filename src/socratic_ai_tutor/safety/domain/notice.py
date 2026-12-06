"""The notification's decision logic (specs/005-safety FR-SAF-6, FR-SAF-8, SAF-D7, SAF-D10, SAF-D35; SC-SAF-3).

The recipient is told within 5 minutes, in English, in general terms: no transcript, no category, no name, a portal link,
and never a conclusion about the learner or the family (an incident is a flag for human review). The recipient is the guardian
of a minor, or support for an adult (SAF-D35); the channel is email until the owner chooses another (SAF-Q4). Sending is a port
(`application/ports.py`, `NotificationProvider`); this module decides what to say, on which channel, and when to try again. It
sends nothing and holds nothing of the learner.

The texts below are PROVISIONAL drafts: their wording is the owner's (SAF-Q11), with a learner-safety adviser.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id

from .categories import Channel, RecipientKind

RETRY_OFFSETS_S = (0, 60, 180, 420, 900)  # five attempts over 15 minutes, counted from the first due time (SAF-D10)
MAX_ATTEMPTS = len(RETRY_OFFSETS_S)
NOTICE_TARGET = timedelta(minutes=5)  # SC-SAF-3: the recipient is told within 5 minutes
CLAIM_LEASE = timedelta(seconds=30)  # a worker's claim on an attempt; a crashed worker's lapses and the attempt is repeated

_PREFERENCE = (Channel.EMAIL,)  # until the owner chooses another channel (SAF-Q4)


def _kind(value: object) -> RecipientKind:
    if not isinstance(value, RecipientKind):
        raise ValueError("the recipient kind is a RecipientKind")
    return value


# --- the channel -------------------------------------------------------------------------------------------------------


def channel_preference() -> tuple[Channel, ...]:
    """Email, for every recipient, until the owner chooses another channel (SAF-Q4, SAF-D7)."""
    return _PREFERENCE


def select_channel(available: Iterable[Channel]) -> Channel | None:
    have = set(available)
    for channel in channel_preference():
        if channel in have:
            return channel
    return None


# --- the text ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoticeText:
    subject: str | None  # only an email has one
    body: str


# PROVISIONAL drafts, in the owner's hands (SAF-Q11): general terms, no transcript, no category; the urgent marking is the only
# trace of the severity class (SAF-D7). The support alert names no learner and no family.
_TEXTS = {
    (RecipientKind.GUARDIAN, False): (
        "Socratic AI Tutor: a safety review needs your attention",
        "Socratic AI Tutor: a safety review was opened after a lesson. This is not a conclusion about the learner or your "
        "family. Please sign in to read more and confirm that you have seen it: {link}",
    ),
    (RecipientKind.GUARDIAN, True): (
        "URGENT: Socratic AI Tutor safety review",
        "URGENT, Socratic AI Tutor: something said in a lesson needs your attention now. Please check in with the learner, "
        "then sign in for details: {link}",
    ),
    (RecipientKind.SUPPORT, False): (
        "Socratic AI Tutor support: a safety incident needs review",
        "Socratic AI Tutor support: a safety incident was opened after a lesson and is waiting for a reviewer. This alert has "
        "no transcript. Sign in to the review queue: {link}",
    ),
    (RecipientKind.SUPPORT, True): (
        "URGENT: Socratic AI Tutor support, safety incident",
        "URGENT, Socratic AI Tutor support: a safety incident that needs a reviewer now was opened after a lesson. This alert "
        "has no transcript. Sign in to the review queue: {link}",
    ),
}


def render_notice(kind: RecipientKind, urgent: bool, link: str, channel: Channel) -> NoticeText:
    """The notice: its link and nothing of the learner. The signature has no parameter that could carry anything else."""
    subject, body = _TEXTS[(_kind(kind), urgent)]
    return NoticeText(subject=subject if channel is Channel.EMAIL else None, body=body.replace("{link}", link))


def build_link(portal_url: str, incident_id: str, kind: RecipientKind) -> str:
    """The portal page of an incident: a guardian signs in to the incident's page, support to the review queue (SAF-D7, SAF-D35)."""
    if not portal_url.startswith("https://") or portal_url == "https://":
        raise ValueError("the portal address is an https URL")
    page = "safety" if _kind(kind) is RecipientKind.GUARDIAN else "review"
    return f"{portal_url.rstrip('/')}/{page}/{require_id(incident_id, 'an incident id')}"


# --- the attempts ------------------------------------------------------------------------------------------------------


class NoticeStatus(Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class AttemptOutcome(Enum):
    DELIVERED = "delivered"
    TRANSIENT = "transient"  # a timeout or an error that may pass: try again
    PERMANENT = "permanent"  # the provider refuses this contact: do not try again


@dataclass(frozen=True)
class NoticeState:
    """One notice per incident and channel (SAF-P1 S3): who it is for, its attempts, schedule and outcome."""

    incident_id: str
    channel: Channel
    recipient_kind: RecipientKind
    first_due_at: datetime
    status: NoticeStatus = NoticeStatus.PENDING
    attempts: int = 0  # attempts that ended with an answer
    next_attempt_at: datetime | None = None
    in_flight_until: datetime | None = None
    sent_at: datetime | None = None
    failed_at: datetime | None = None
    failure: str | None = None


def new_notice(incident_id: str, channel: Channel, recipient_kind: RecipientKind, due_at: datetime) -> NoticeState:
    require_id(incident_id, "an incident id")
    if not isinstance(channel, Channel):
        raise ValueError("the channel is a Channel")
    _kind(recipient_kind)
    if due_at.utcoffset() != timedelta(0):
        raise ValueError("a notice is due at a UTC time")
    return NoticeState(incident_id, channel, recipient_kind, due_at, next_attempt_at=due_at)


def is_due(state: NoticeState, now: datetime) -> bool:
    return (
        state.status is NoticeStatus.PENDING
        and state.next_attempt_at is not None
        and state.next_attempt_at <= now
        and (state.in_flight_until is None or state.in_flight_until <= now)
    )


def begin_attempt(state: NoticeState, now: datetime) -> NoticeState | None:
    """Claim the attempt for a short lease, or none when it is not due or another worker holds it."""
    if not is_due(state, now):
        return None
    return replace(state, in_flight_until=now + CLAIM_LEASE)


def finish_attempt(state: NoticeState, outcome: AttemptOutcome, now: datetime) -> NoticeState:
    """The result of an attempt. A notice that is already sent or failed stays so: a late result changes nothing."""
    if state.status is not NoticeStatus.PENDING:
        return state
    attempts = state.attempts + 1
    if outcome is AttemptOutcome.DELIVERED:
        return replace(state, status=NoticeStatus.SENT, attempts=attempts, sent_at=now, next_attempt_at=None, in_flight_until=None)
    if outcome is AttemptOutcome.PERMANENT or attempts >= MAX_ATTEMPTS:
        return replace(
            state, status=NoticeStatus.FAILED, attempts=attempts, failed_at=now,
            failure="provider_refused" if outcome is AttemptOutcome.PERMANENT else "attempts_exhausted",
            next_attempt_at=None, in_flight_until=None)
    return replace(
        state, attempts=attempts, in_flight_until=None,
        next_attempt_at=state.first_due_at + timedelta(seconds=RETRY_OFFSETS_S[attempts]))


def notice_within_target(opened_at: datetime, sent_at: datetime) -> bool:
    """SC-SAF-3: the recipient was told within 5 minutes of the incident opening."""
    return sent_at - opened_at <= NOTICE_TARGET
