"""What the safety context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

The guard port and its verdicts (`guard`), pre-approval, safe-response scripts and verdict purge (`preapproval`), the
deterministic redaction rules (`redaction`), the escalation topic of `001` (`escalation`) and the permit a call that sends
a child's words out of the service carries (`permit`). Specs: `specs/005-safety/contracts/guard-port.md`.
"""

from __future__ import annotations

from .class_escalation import (
    CLASS_TOPIC,
    AttributedFlag,
    BreakoutAckLost,
    ClassEscalationRecording,
    ClassFlag,
    UnattributedFlag,
    decode_class_escalation,
)
from .escalation import TOPIC, BlockRefused, Escalation, EscalationRecording, decode_escalation
from .guard import (
    Allow,
    AllowRedacted,
    ApprovedAsset,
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
from .permit import ContentOnlyPermit, ProcessorEntry, ProcessorPermit
from .preapproval import (
    ApprovalRef,
    GroupSafeResponseSource,
    Preapproval,
    PreapprovalRefusal,
    PreapprovalRefused,
    PreapprovedLine,
    SafeResponseSource,
    VerdictPurge,
)
from .redaction import DeterministicRedaction, Redaction, default_redaction, redact_text
from .room import AllPermits, Attribution, Known, RoomGuardContext, Unattributed
from .room_guard import AttributedEscalation, RoomGuard, RoomInputVerdict, UnattributedEscalation
from .teacher_alert import ClassRoster, TeacherAlert, TeacherConsole
from .template import template_context

__all__ = [
    "CLASS_TOPIC",
    "TOPIC",
    "AllPermits",
    "Allow",
    "AllowRedacted",
    "ApprovalRef",
    "ApprovedAsset",
    "AttributedEscalation",
    "AttributedFlag",
    "Attribution",
    "Block",
    "BlockRefused",
    "BreakoutAckLost",
    "ClassEscalationRecording",
    "ClassFlag",
    "ClassRoster",
    "ContentOnlyPermit",
    "DeterministicRedaction",
    "Direction",
    "Escalate",
    "Escalation",
    "EscalationCategory",
    "EscalationRecording",
    "GroupSafeResponseSource",
    "Guard",
    "GuardContext",
    "InputVerdict",
    "Known",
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
    "RoomGuard",
    "RoomGuardContext",
    "RoomInputVerdict",
    "SafeResponseSource",
    "TeacherAlert",
    "TeacherConsole",
    "Transcript",
    "Turn",
    "Unattributed",
    "UnattributedEscalation",
    "UnattributedFlag",
    "VerdictKind",
    "VerdictPurge",
    "VerdictRef",
    "decode_class_escalation",
    "decode_escalation",
    "default_redaction",
    "redact_text",
    "template_context",
]
