"""The guardian notification's decision logic (specs/005-safety FR-SAF-6, FR-SAF-8, SAF-D7, SAF-D10; SC-SAF-3).

A guardian is told within 5 minutes, on the guardian's channel and in the guardian's language, in general terms: no
transcript, no category, no name, a portal link, and never a conclusion about the child or the family (an incident is a
flag for human review). Sending is a port (`application/ports.py`, `NotificationProvider`); this module decides what to
say, on which channel, and when to try again. It sends nothing and holds nothing of the child.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from arkacademy.shared.ids import require_id

from .categories import Channel

RETRY_OFFSETS_S = (0, 60, 180, 420, 900)  # five attempts over 15 minutes, counted from the first due time (SAF-D10)
MAX_ATTEMPTS = len(RETRY_OFFSETS_S)
# the teacher's console is a real-time channel: five attempts over 30 seconds, then the reviewer is told (SAF-D24, SAF-P1 (c'))
TEACHER_RETRY_OFFSETS_S = (0, 2, 5, 15, 30)
NOTICE_TARGET = timedelta(minutes=5)  # SC-SAF-3: the guardian is told within 5 minutes
CLAIM_LEASE = timedelta(seconds=30)  # a worker's claim on an attempt; a crashed worker's lapses and the attempt is repeated

_PREFERENCE = {"KR": (Channel.BUSINESS_MESSAGE, Channel.SMS), "US": (Channel.EMAIL,)}


# --- the channel -------------------------------------------------------------------------------------------------------


def retry_offsets(channel: Channel) -> tuple[int, ...]:
    """When the attempts fall, in seconds from the first due time: a guardian's over 15 minutes, the console's over 30 seconds."""
    return TEACHER_RETRY_OFFSETS_S if channel is Channel.TEACHER_CONSOLE else RETRY_OFFSETS_S


def channel_preference(jurisdiction: str) -> tuple[Channel, ...]:
    """In Korea a business message or SMS; email in the US (SAF-D7). Another jurisdiction has none until it is decided."""
    return _PREFERENCE.get(jurisdiction, ())


def select_channel(jurisdiction: str, available: Iterable[Channel]) -> Channel | None:
    have = set(available)
    for channel in channel_preference(jurisdiction):
        if channel in have:
            return channel
    return None


# --- the text ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoticeText:
    subject: str | None  # only an email has one
    body: str
    template_key: str  # a business-message provider sends a registered template with these variables
    variables: tuple[tuple[str, str], ...]


# DRAFT texts: the Korean ones are for the reviewer who speaks Korean and the child-safety adviser to approve (SAF-D13)
_TEXTS = {
    ("en", False): (
        "Ark Academy Tutor: a safety review needs your attention",
        "Ark Academy Tutor: a safety review was opened after a lesson. This is not a conclusion about your child or your "
        "family. Please sign in to read more and confirm that you have seen it: {link}",
    ),
    ("en", True): (
        "URGENT: Ark Academy Tutor safety review",
        "URGENT, Ark Academy Tutor: something said in a lesson needs a grown-up's attention now. Please check on your "
        "child, then sign in for details: {link}",
    ),
    ("ko", False): (
        "[아크 아카데미 튜터] 안전 검토 안내",
        "[아크 아카데미 튜터] 수업 후 안전 검토가 시작되었습니다. 아이나 가정에 대한 판단이 아닙니다. 자세한 내용은 "
        "로그인 후 확인하시고, 확인하셨다는 표시를 남겨 주세요: {link}",
    ),
    ("ko", True): (
        "[긴급][아크 아카데미 튜터] 안전 검토 안내",
        "[긴급][아크 아카데미 튜터] 수업 중 바로 보호자의 확인이 필요한 말이 있었습니다. 지금 아이를 살펴봐 주세요. "
        "자세한 내용은 로그인 후 확인해 주세요: {link}",
    ),
}


def render_notice(language: str, urgent: bool, link: str, channel: Channel) -> NoticeText:
    """The notice: its link and nothing of the child. The signature has no parameter that could carry anything else."""
    if language not in ("en", "ko"):
        raise ValueError("a notice is in English (en) or Korean (ko)")
    subject, body = _TEXTS[(language, urgent)]
    return NoticeText(
        subject=subject if channel is Channel.EMAIL else None,
        body=body.replace("{link}", link),
        template_key="safety_notice_urgent" if urgent else "safety_notice",
        variables=(("link", link),),
    )


def build_link(portal_url: str, incident_id: str) -> str:
    """The portal page of an incident: the guardian signs in to read it (SAF-D7)."""
    if not portal_url.startswith("https://") or portal_url == "https://":
        raise ValueError("the portal address is an https URL")
    return f"{portal_url.rstrip('/')}/safety/{require_id(incident_id, 'an incident id')}"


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
    """One notice per incident and channel (SAF-P1 S3): its attempts, schedule and outcome."""

    incident_id: str
    channel: Channel
    first_due_at: datetime
    status: NoticeStatus = NoticeStatus.PENDING
    attempts: int = 0  # attempts that ended with an answer
    next_attempt_at: datetime | None = None
    in_flight_until: datetime | None = None
    sent_at: datetime | None = None
    failed_at: datetime | None = None
    failure: str | None = None


def new_notice(incident_id: str, channel: Channel, due_at: datetime) -> NoticeState:
    require_id(incident_id, "an incident id")
    if not isinstance(channel, Channel):
        raise ValueError("the channel is a Channel")
    if due_at.utcoffset() != timedelta(0):
        raise ValueError("a notice is due at a UTC time")
    return NoticeState(incident_id, channel, due_at, next_attempt_at=due_at)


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
    offsets = retry_offsets(state.channel)
    if outcome is AttemptOutcome.DELIVERED:
        return replace(state, status=NoticeStatus.SENT, attempts=attempts, sent_at=now, next_attempt_at=None, in_flight_until=None)
    if outcome is AttemptOutcome.PERMANENT or attempts >= len(offsets):
        return replace(
            state, status=NoticeStatus.FAILED, attempts=attempts, failed_at=now,
            failure="provider_refused" if outcome is AttemptOutcome.PERMANENT else "attempts_exhausted",
            next_attempt_at=None, in_flight_until=None)
    return replace(
        state, attempts=attempts, in_flight_until=None,
        next_attempt_at=state.first_due_at + timedelta(seconds=offsets[attempts]))


def notice_within_target(opened_at: datetime, sent_at: datetime) -> bool:
    """SC-SAF-3: the guardian was told within 5 minutes of the incident opening."""
    return sent_at - opened_at <= NOTICE_TARGET
