"""What the parent portal asks of the family services, what they do not offer yet, and the plain states it shows (specs/004-family).

The portal calls the services of `family.application` as they are: `HouseholdService`, `ConsentService`, `SafetyAckService`.
Three things a guardian's screens need are not offered by them, and this module says so in code (a Protocol each, the missing
service method named) instead of reaching into the context's storage from a route:

- `GateView.state_of`: a guardian's read of one child's gate (consent status and scopes, the day's limit and minutes, whether a
  lesson holds the lease, the safety blocks awaiting an acknowledgement). A guardian's own scope sees no gate row (FAM-D18), so
  the read is made in the child's scope after the guardian's cover of the child is checked.
- `DailyLimits.set_daily_limit`: the `SetDailyLimit` command exists in the gate and no use case issues it; since FAM-2026-12-02 the
  same for `set_class_limit` (`SetClassLimit`, the class minutes of FAM-D28).
- `LessonStarter.start`: `001-tutoring`'s start of a lesson, which acquires the gate in its own co-transaction (FAM-D3). Stopping
  one is `LessonCloser.end_session` of the family ports, with the reason `GuardianStopped` (`001`'s `EndReason`, FR-TUT-12). `001`
  implements both; the tests and the development server use a scripted stub.

`GuardianGateAccess` implements the first two over the public parts of the context (`GateService.apply`, `GateRows.peek`, the
`Database` that opens a transaction in a scope): the code a `family.application` service would hold once it exists. Nothing here
decides anything that the gate does not.

Every refusal that reaches a guardian is a plain state from a closed set (`PLAIN_STATES`), never the gate's internal code.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from types import MappingProxyType
from typing import Protocol

from arkacademy.curriculum.contracts import WordLabels
from arkacademy.family.application.consent import ConsentService
from arkacademy.family.application.gate_service import KOREA_UTC_OFFSET, GateService, local_day
from arkacademy.family.application.household_service import HouseholdService
from arkacademy.family.application.ports import Database, GateRows, LessonCloser, UnknownChild
from arkacademy.family.application.refusal import Refused
from arkacademy.family.application.safety_ack import SafetyAckService
from arkacademy.family.contracts import GateRefusal, ProcessorRegistry
from arkacademy.family.domain.child_gate import Consent, LeaseKind, SetClassLimit, SetDailyLimit
from arkacademy.progress.contracts import GuardianReports
from arkacademy.shared.clock import Clock
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope, ScopeError

# Codes that mean "no such child for you": a child of another household, an unknown child and a child already purged are one answer.
NOT_FOUND_CODES = frozenset({"not-your-child", "unknown-child", "not-a-guardian-of-this-child", "unknown-guardian"})

# The internal refusal codes (the gate's, the consent flow's, the household's) and the plain states a guardian is shown for them.
PLAIN_STATES: Mapping[str, str] = MappingProxyType({
    # the gate's refusals of a lesson start (FAM-I3, FAM-I2)
    "consent-not-granted": "consent_needed",
    "core-scope-missing": "consent_needed",
    "safety-block": "safety_notice_pending",
    "lease-held": "lesson_running",
    "no-minutes-left": "daily_limit_reached",
    "not-lease-holder": "no_lesson_running",
    # the class gate (FAM-2026-12-02): shown when a guardian's own action meets it, never a teacher's reason
    "group-scope-missing": "class_consent_needed",
    "no-class-minutes-left": "class_limit_reached",
    # the consent flow
    "scope-not-offered": "scope_not_offered",
    "ai-notice-not-shown": "notice_changed",
    "research-assent-required": "research_assent_required",
    "not-verified": "not_verified",
    "consent-deleted": "consent_deleted",
    "consent-already-granted": "consent_already_granted",
    "core-scope-required": "core_scope_required",
    "disclosure-incomplete": "disclosure_changed",
    # profiles, limits and notices
    "age-band-not-supported": "age_band_not_supported",
    "interest-not-offered": "interest_not_offered",
    "limit-out-of-range": "limit_out_of_range",
    "no-such-block": "no_such_notice",
    "invalid-request": "invalid_request",
})
UNAVAILABLE = "unavailable"  # an internal code that is not in the table: the guardian is told the service cannot do it now

# The plain states that mean the request itself was wrong (HTTP 422); the others mean the state of the world refuses it (HTTP 409).
INVALID_STATES = frozenset({"invalid_request", "age_band_not_supported", "interest_not_offered", "limit_out_of_range",
                            "scope_not_offered"})


def plain_state(code: str) -> str:
    return PLAIN_STATES.get(code, UNAVAILABLE)


# --- what the family services do not offer yet ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ChildState:
    """What a guardian's screens show of one child's gate. Seconds are the gate's; the portal rounds them down for people."""

    child_id: str
    consent: str  # none, granted, revoked or deleted
    scopes: tuple[str, ...]
    epoch: int
    reconsent_missing: int  # registry entries that the scopes need and the guardian has not accepted (FAM-D11)
    limit_setting_s: int  # the guardian's setting: applies from the next local day (FR-FAM-5)
    today_limit_s: int
    used_s: int
    remaining_s: int
    lesson_session: str | None  # the lesson that holds the lease, active or paused: never shown, only used to stop it
    safety_causes: tuple[str, ...]  # blocks that wait for a guardian's acknowledgement
    # the class extension (FAM-2026-12-02, FAM-D28): the class minutes beside the lesson minutes, and whether the child is in a class
    class_limit_setting_s: int = 0
    today_class_limit_s: int = 0
    class_used_s: int = 0
    class_remaining_s: int = 0
    in_class: bool = False  # a class lease is held: shown as "in a class now", never which class


class GateView(Protocol):
    def state_of(self, scope: GuardianScope, child_id: str) -> ChildState | Refused:
        """`Refused` with a not-found code for a child outside the guardian's scope and for an unknown child alike."""


@dataclass(frozen=True)
class LimitSet:
    setting_s: int
    applies_from: date  # the next local day


class DailyLimits(Protocol):
    def set_daily_limit(self, scope: GuardianScope, child_id: str, limit_s: int) -> LimitSet | Refused: ...

    def set_class_limit(self, scope: GuardianScope, child_id: str, limit_s: int) -> LimitSet | Refused: ...


@dataclass(frozen=True)
class LessonStarted:
    session_id: str
    budget_s: int  # what the gate reserved: the lesson's time budget, capped by the day's remainder


class LessonStarter(Protocol):
    def start(self, child_id: str, reserve_s: int) -> LessonStarted | GateRefusal:
        """Start a lesson for the child: the gate decides (consent, no safety block, no lease, minutes left)."""


@dataclass(frozen=True)
class PortalServices:
    """Everything the portal calls: the family services as they are, the three that they do not offer yet (above), `001`'s
    closer of a lesson, and what the progress and curriculum contexts publish for the guardian's view."""

    household: HouseholdService
    consent: ConsentService
    safety_ack: SafetyAckService
    gates: GateView
    limits: DailyLimits
    lessons: LessonStarter
    closer: LessonCloser
    reports: GuardianReports
    labels: WordLabels


class GuardianGateAccess:
    """`GateView` and `DailyLimits` over the context's public parts."""

    def __init__(self, db: Database, rows: GateRows, gates: GateService, registry: ProcessorRegistry, clock: Clock,
                 utc_offset: timedelta = KOREA_UTC_OFFSET) -> None:
        self._db = db
        self._rows = rows
        self._gates = gates
        self._registry = registry
        self._clock = clock
        self._utc_offset = utc_offset

    def state_of(self, scope: GuardianScope, child_id: str) -> ChildState | Refused:
        try:
            learner = scope.learner(child_id)  # refuses a child that is not this guardian's
        except ScopeError:
            return Refused("not-your-child")
        with self._db.begin(scope=learner) as tx:  # the gate is the child's: a guardian's own scope sees no gate row (FAM-D18)
            gate = self._rows.peek(tx, child_id)  # a display, not a decision: no lock
        if gate is None:
            return Refused("unknown-child")
        day = local_day(self._clock.now(), self._utc_offset)
        granted = gate.consent is Consent.GRANTED
        missing = len(self._registry.required_for(gate.scopes) - gate.disclosure) if granted else 0
        return ChildState(
            child_id, gate.consent.value, tuple(sorted(gate.scopes)), gate.epoch, missing, gate.limit_setting_s,
            gate.limit_s(day), gate.used_s(day), max(0, gate.remaining_s(day)),
            None if gate.lease is None or gate.lease.kind is not LeaseKind.LESSON else gate.lease.session_id,
            tuple(sorted(gate.blocks)), gate.class_limit_setting_s, gate.class_limit_s(day), gate.class_used_s(day),
            max(0, gate.class_remaining_s(day)), gate.lease is not None and gate.lease.kind is LeaseKind.CLASS)

    def set_daily_limit(self, scope: GuardianScope, child_id: str, limit_s: int) -> LimitSet | Refused:
        return self._set_limit(scope, child_id, limit_s, SetDailyLimit)

    def set_class_limit(self, scope: GuardianScope, child_id: str, limit_s: int) -> LimitSet | Refused:
        """FAM-D28: the guardian's class minutes, from the next local day; a lesson's minutes are not touched."""
        return self._set_limit(scope, child_id, limit_s, SetClassLimit)

    def _set_limit(self, scope: GuardianScope, child_id: str, limit_s: int,
                   command_type: type[SetDailyLimit] | type[SetClassLimit]) -> LimitSet | Refused:
        try:
            learner = scope.learner(child_id)
        except ScopeError:
            return Refused("not-your-child")
        day = local_day(self._clock.now(), self._utc_offset)
        try:
            command = command_type(scope, limit_s, day)
        except ValueError:
            return Refused("invalid-request")
        with self._db.begin(scope=learner) as tx:
            try:
                outcome = self._gates.apply(tx, child_id, command)
            except UnknownChild:
                return Refused("unknown-child")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
        setting = outcome.limit_setting_s if command_type is SetDailyLimit else outcome.class_limit_setting_s
        return LimitSet(setting, day + timedelta(days=1))
