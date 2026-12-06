"""What the safety context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

The guard port and its verdicts (`guard`), pre-approval, the safe response with its resources and verdict purge
(`preapproval`), the deterministic redaction rules (`redaction`), the escalation topic of `001` (`escalation`) and the permit a
call that sends a learner's words out of the service carries (`permit`). Specs: `specs/005-safety/contracts/guard-port.md`.
"""

from __future__ import annotations

from .escalation import TOPIC, BlockRefused, Escalation, EscalationRecording, decode_escalation
from .guard import (
    ASSET_KINDS,
    Allow,
    AllowRedacted,
    ApprovedAsset,
    Audience,
    Block,
    Direction,
    Escalate,
    EscalationCategory,
    Guard,
    GuardContext,
    InputVerdict,
    OutputVerdict,
    RedactedText,
    Redirect,
    RedirectReason,
    Transcript,
    Turn,
    VerdictKind,
    VerdictRef,
)
from .permit import ContentOnlyPermit, ProcessorEntry, ProcessorPermit, permitted
from .policy import FallbackVerdicts, RevokedPolicies
from .preapproval import (
    ApprovalRef,
    Preapproval,
    PreapprovalRefusal,
    PreapprovalRefused,
    PreapprovedLine,
    Resource,
    SafeResponseSource,
    VerdictPurge,
)
from .redaction import DeterministicRedaction, Redaction, default_redaction, redact_text

__all__ = [
    "ASSET_KINDS",
    "TOPIC",
    "Allow",
    "AllowRedacted",
    "ApprovalRef",
    "ApprovedAsset",
    "Audience",
    "Block",
    "BlockRefused",
    "ContentOnlyPermit",
    "DeterministicRedaction",
    "Direction",
    "Escalate",
    "Escalation",
    "EscalationCategory",
    "EscalationRecording",
    "FallbackVerdicts",
    "Guard",
    "GuardContext",
    "InputVerdict",
    "OutputVerdict",
    "Preapproval",
    "PreapprovalRefusal",
    "PreapprovalRefused",
    "PreapprovedLine",
    "ProcessorEntry",
    "ProcessorPermit",
    "RedactedText",
    "Redaction",
    "Redirect",
    "RedirectReason",
    "Resource",
    "RevokedPolicies",
    "SafeResponseSource",
    "Transcript",
    "Turn",
    "VerdictKind",
    "VerdictPurge",
    "VerdictRef",
    "decode_escalation",
    "default_redaction",
    "permitted",
    "redact_text",
]
