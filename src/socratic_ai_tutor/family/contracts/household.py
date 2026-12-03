"""Guardianship, contacts and entitlement as other contexts see them (specs/004-family; `shared.scope`, `shared.childdata`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from socratic_ai_tutor.shared.childdata import GuardianContact
from socratic_ai_tutor.shared.ids import ChildId, GuardianId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

KIND_PILOT = "pilot"  # enrolled in the pilot (`008-outcomes`)
KIND_PAID = "paid"  # a paid continuation, billed outside the product (FAM-D13)
ENTITLEMENT_KINDS = frozenset({KIND_PILOT, KIND_PAID})


class ScopeIssuer(Protocol):
    """Issues the scopes that every child-data repository call is made under (`009-platform` PLT-P2): who may touch whose
    data is decided here, where guardianship lives. The caller has authenticated the guardian or the child's device."""

    def guardian_scope(self, guardian_id: GuardianId) -> GuardianScope:
        """The children of the guardian's household; raises `ScopeError` for a guardian this context does not know."""

    def learner_scope(self, child_id: ChildId) -> LearnerScope:
        """The scope of one child; raises `ScopeError` for a child this context does not know."""


@dataclass(frozen=True)
class GuardianContactRecord:
    """Where a safety notice for a child goes (`005-safety`): the guardian, the channel and the contact."""

    guardian_id: str
    channel: str  # the notification channel's name (SAF-Q4 decides which exist)
    contact: GuardianContact


class GuardianContacts(Protocol):
    def contacts_for(self, child_id: ChildId) -> tuple[GuardianContactRecord, ...]:
        """The household's guardians, empty for an unknown or deleted child. Contacts never reach telemetry."""


@dataclass(frozen=True)
class Entitlement:
    child_id: str
    kind: str  # one of ENTITLEMENT_KINDS
    since: datetime


class EntitlementQuery(Protocol):
    def entitlement_of(self, child_id: ChildId) -> Entitlement | None: ...
