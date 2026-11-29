"""What the family context offers other contexts: the only module other contexts may import from it (constitution,
Dependency Rules). Types and Protocols; the implementations are in `application` and `adapters`."""

from arkacademy.shared.childdata import GuardianContact

from .events import (
    CONSENT_KINDS,
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    ChildDeleted,
    ConsentChanged,
    PurgeTarget,
    SafetyAcknowledgement,
)
from .gate import (
    REFUSAL_CODES,
    AudioGate,
    ChildGate,
    GateGrant,
    GateRefusal,
    GateRefused,
    GateToken,
    Tx,
)
from .household import (
    ENTITLEMENT_KINDS,
    KIND_PAID,
    KIND_PILOT,
    Entitlement,
    EntitlementQuery,
    GuardianContactRecord,
    GuardianContacts,
    ScopeIssuer,
)
from .processors import (
    AUDIO_REVIEW,
    GUARDIAN_NOTICE,
    LESSON,
    PURPOSE_SCOPES,
    RESEARCH,
    VISION,
    EndpointMismatch,
    ProcessorEntry,
    ProcessorGuard,
    ProcessorNotPermitted,
    ProcessorPermit,
    ProcessorRegistry,
    RegistryRow,
    entry_hash,
    scope_for,
    verify_startup,
)

__all__ = [
    "AUDIO_REVIEW", "AudioGate", "CONSENT_KINDS", "ChildDeleted", "ChildGate", "ConsentChanged", "ENTITLEMENT_KINDS",
    "EndpointMismatch", "Entitlement", "EntitlementQuery", "GUARDIAN_NOTICE", "GateGrant", "GateRefusal", "GateRefused",
    "GateToken", "GuardianContact", "GuardianContactRecord", "GuardianContacts", "KIND_PAID", "KIND_PILOT", "LESSON",
    "PURPOSE_SCOPES", "ProcessorEntry", "ProcessorGuard", "ProcessorNotPermitted", "ProcessorPermit", "ProcessorRegistry", "PurgeTarget", "RegistryRow", "entry_hash",
    "REFUSAL_CODES", "RESEARCH", "SafetyAcknowledgement", "ScopeIssuer", "TOPIC_CONSENT", "TOPIC_DELETION",
    "TOPIC_SAFETY_ACK", "Tx", "VISION", "scope_for", "verify_startup",
]
