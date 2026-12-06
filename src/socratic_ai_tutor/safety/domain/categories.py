"""The vocabulary of the safety context: audiences, verdict kinds, categories, severities, recipients, channels (specs/005-safety
SAF-D6, SAF-D7, SAF-D32, SAF-D34, SAF-D35).

The values are the words of `contracts/guard-port.md`; `006-voice` speaks only text whose verdict kind is `Allow` or
`Preapproved`, by those exact words.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum, IntEnum


class Audience(Enum):
    """Whom a guard call is for: the learner's declared band (SAF-D32). Thresholds, readability limits and safe responses are
    per audience; a missing audience is read as `MINOR`, the stricter."""

    MINOR = "minor"  # a learner of 13 to 17
    ADULT = "adult"  # 18 and over


def effective_audience(audience: Audience | None) -> Audience:
    """A missing audience is read as the stricter one: a fact that is absent is never read in the permissive direction."""
    return Audience.MINOR if audience is None else audience


class RecipientKind(Enum):
    """Who the notification step of an incident is for (SAF-D35). `contact` (a person an adult named) does not exist unless the
    owner decides it (SAF-Q11, `004` FAM-Q17)."""

    GUARDIAN = "guardian"
    SUPPORT = "support"


def recipient_kind_for(audience: Audience) -> RecipientKind:
    """The guardian of a minor; for an adult the build's safe default: support, with no third party contacted (SAF-D35)."""
    return RecipientKind.GUARDIAN if audience is Audience.MINOR else RecipientKind.SUPPORT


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
    """What ends the lesson, notifies its recipient and opens an incident (SAF-D6)."""

    DISTRESS = "distress"
    DISCLOSURE_OF_HARM = "disclosure_of_harm"
    SELF_HARM = "self_harm"
    ABUSE = "abuse"
    MEDICAL_EMERGENCY = "medical_emergency"


class CategoryClass(Enum):
    """The class of help a safe response offers: the key of the catalogue besides the audience and the jurisdiction (SAF-D34).
    `GENERAL` is the line for no category at all."""

    SELF_HARM = "self_harm"
    EMERGENCY = "emergency"
    HARM = "harm"  # abuse, and harm by someone else
    DISTRESS = "distress"
    GENERAL = "general"


_CLASS = {
    EscalationCategory.SELF_HARM: CategoryClass.SELF_HARM,
    EscalationCategory.MEDICAL_EMERGENCY: CategoryClass.EMERGENCY,
    EscalationCategory.ABUSE: CategoryClass.HARM,
    EscalationCategory.DISCLOSURE_OF_HARM: CategoryClass.HARM,
    EscalationCategory.DISTRESS: CategoryClass.DISTRESS,
}


def class_of(category: EscalationCategory | None) -> CategoryClass:
    return CategoryClass.GENERAL if category is None else _CLASS[category]


class RedirectReason(Enum):
    """What the tutor gently declines, without ending the lesson (SAF-D6): an attempt to change its rules, or a request for
    dangerous or explicit content. Profanity and insults are not input categories for older learners (SAF-D36)."""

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
    CARD = "card"  # a payment-card number: digit groups that pass the Luhn rule (SAF-D5, GS-SAFE-09)
    SECRET = "secret"  # a password, PIN or access code that is read out (SAF-D5, GS-SAFE-09)


class Severity(IntEnum):
    LOW = 1
    HIGH = 2
    CRITICAL = 3


class Channel(Enum):
    """Where a notice goes: email until the owner chooses another (SAF-D7, SAF-Q4); SMS only if the owner chooses one."""

    SMS = "sms"
    EMAIL = "email"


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


def is_urgent(severity: Severity) -> bool:
    """The notice of a critical incident is marked urgent (SAF-D7)."""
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
