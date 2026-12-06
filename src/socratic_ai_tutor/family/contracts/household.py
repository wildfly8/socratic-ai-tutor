"""The learner's profile, guardianship, notice contacts and entitlement as other contexts see them (specs/004-family;
`shared.scope`, `shared.learnerdata`; FAM-2026-12-03 b)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from socratic_ai_tutor.shared.ids import GuardianId, LearnerId
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

from .gate import BANDS, Tx

KIND_PILOT = "pilot"  # enrolled in the pilot (`008-outcomes`)
KIND_PAID = "paid"  # a paid continuation, billed outside the product (FAM-D13)
ENTITLEMENT_KINDS = frozenset({KIND_PILOT, KIND_PAID})


class ScopeIssuer(Protocol):
    """Issues the scopes that every learner-data repository call is made under (`009-platform` PLT-P2): who may touch whose
    data is decided here, where guardianship lives. The caller has authenticated the guardian or the learner's device."""

    def guardian_scope(self, guardian_id: GuardianId) -> GuardianScope:
        """The learners of the guardian's household; raises `ScopeError` for a guardian this context does not know."""

    def learner_scope(self, learner_id: LearnerId) -> LearnerScope:
        """The scope of one learner; raises `ScopeError` for a learner this context does not know."""


@dataclass(frozen=True)
class LearnerProfile:
    """What `001` and `002` read of a learner (FAM-D1, FAM-D37): a nickname, the declared band and jurisdiction and the time
    zone that gives the learner's local day. No birth date, no interests, no contact."""

    learner_id: str
    nickname: Nickname
    band: str  # one of `BANDS`
    jurisdiction: str  # an ISO 3166 country code, with an optional subdivision (declared, never verified)
    time_zone: str  # an IANA zone name

    def __post_init__(self) -> None:
        if self.band not in BANDS:
            raise ValueError("a band is minor or adult")


class LearnerProfiles(Protocol):
    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfile | None:
        """The learner's profile, read in the caller's transaction under the learner's scope (a transaction with no scope, or
        in another learner's, finds none). `001` records the band and the jurisdiction in `SessionStarted` at the start of a
        session; `002` reads the time zone for the local day of its two-days rule. None for a learner that is not known."""


@dataclass(frozen=True)
class NoticeRecipient:
    """Where a safety notice for a minor goes (`005-safety`): the guardian, the channel and the contact."""

    guardian_id: str
    channel: str  # the notification channel's name (SAF-Q4 decides which exist)
    contact: GuardianContact


GuardianContactRecord = NoticeRecipient  # the name it had before FAM-2026-12-03 b


class NoticeContacts(Protocol):
    def contacts_for(self, learner_id: LearnerId) -> tuple[NoticeRecipient, ...]:
        """A minor's guardians; empty for an adult until the owner decides whether an adult may name a contact (FAM-Q17), and
        empty for an unknown or deleted learner. Contacts never reach telemetry."""


GuardianContacts = NoticeContacts  # the name it had before FAM-2026-12-03 b


@dataclass(frozen=True)
class Entitlement:
    learner_id: str
    kind: str  # one of ENTITLEMENT_KINDS
    since: datetime


class EntitlementQuery(Protocol):
    def entitlement_of(self, learner_id: LearnerId) -> Entitlement | None: ...
