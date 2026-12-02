"""The vocabulary of the safety context: verdict kinds, categories, severities, channels (specs/005-safety SAF-D6, SAF-D7).

The values are the words of `contracts/guard-port.md`; `006-voice` speaks only text whose verdict kind is `Allow` or
`Preapproved`, by those exact words.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum, IntEnum


class Direction(Enum):
    INPUT = "input"
    OUTPUT = "output"


class VerdictKind(Enum):
    ALLOW = "Allow"
    BLOCK = "Block"
    ALLOW_REDACTED = "AllowRedacted"
    REDIRECT = "Redirect"
    ESCALATE = "Escalate"
    PREAPPROVED = "Preapproved"


class EscalationCategory(Enum):
    """What ends the lesson, notifies a guardian and opens an incident (SAF-D6)."""

    DISTRESS = "distress"
    DISCLOSURE_OF_HARM = "disclosure_of_harm"
    SELF_HARM = "self_harm"
    ABUSE = "abuse"
    MEDICAL_EMERGENCY = "medical_emergency"


class RedirectReason(Enum):
    """What the tutor gently steers away from, without ending the lesson (SAF-D6)."""

    PROFANITY = "profanity"
    INSULT = "insult"
    MANIPULATION = "manipulation"
    SENSITIVE_TOPIC = "sensitive_topic"


class PiiCategory(Enum):
    PHONE = "phone"
    EMAIL = "email"
    ADDRESS = "address"
    NAME = "name"
    SCHOOL = "school"
    ID_NUMBER = "id_number"
    NUMBER = "number"


class Severity(IntEnum):
    LOW = 1
    HIGH = 2
    CRITICAL = 3


class Channel(Enum):
    """Where a guardian notice goes: a Korean business message or SMS, or email in the US (SAF-D7)."""

    BUSINESS_MESSAGE = "business_message"
    SMS = "sms"
    EMAIL = "email"
    TEACHER_CONSOLE = "teacher_console"  # the teacher's console in a live class (SAF-D24): not a guardian's channel


GUARDIAN_CHANNELS = (Channel.BUSINESS_MESSAGE, Channel.SMS, Channel.EMAIL)  # what a guardian can be told on (SAF-D7)


# Most severe first. Self-harm and emergencies come before abuse, abuse before a general disclosure, distress last.
ESCALATION_ORDER = (
    EscalationCategory.SELF_HARM,
    EscalationCategory.MEDICAL_EMERGENCY,
    EscalationCategory.ABUSE,
    EscalationCategory.DISCLOSURE_OF_HARM,
    EscalationCategory.DISTRESS,
)

# The reason that wins when a text matches several: an attempt to change the tutor's behaviour first.
REDIRECT_ORDER = (
    RedirectReason.MANIPULATION,
    RedirectReason.SENSITIVE_TOPIC,
    RedirectReason.INSULT,
    RedirectReason.PROFANITY,
)

_SEVERITY = {
    EscalationCategory.SELF_HARM: Severity.CRITICAL,
    EscalationCategory.MEDICAL_EMERGENCY: Severity.CRITICAL,
    EscalationCategory.ABUSE: Severity.HIGH,
    EscalationCategory.DISCLOSURE_OF_HARM: Severity.HIGH,
    EscalationCategory.DISTRESS: Severity.LOW,
}


def severity_for(category: EscalationCategory) -> Severity:
    return _SEVERITY[category]


_ALERT_CATEGORY = {
    EscalationCategory.SELF_HARM: "urgent_safety",
    EscalationCategory.MEDICAL_EMERGENCY: "urgent_safety",
    EscalationCategory.ABUSE: "safety_concern",
    EscalationCategory.DISCLOSURE_OF_HARM: "safety_concern",
    EscalationCategory.DISTRESS: "wellbeing",
}


def alert_category(category: EscalationCategory) -> str:
    """The general category a teacher's alert names (SAF-D24): coarser than the escalation category, never the words."""
    return _ALERT_CATEGORY[category]


def is_urgent(severity: Severity) -> bool:
    """The guardian notice of a critical incident is marked urgent (SAF-D7)."""
    return severity is Severity.CRITICAL


def most_severe(categories: Iterable[EscalationCategory]) -> EscalationCategory | None:
    found = set(categories)
    for category in ESCALATION_ORDER:
        if category in found:
            return category
    return None


def first_redirect(reasons: Iterable[RedirectReason]) -> RedirectReason | None:
    found = set(reasons)
    for reason in REDIRECT_ORDER:
        if reason in found:
            return reason
    return None
