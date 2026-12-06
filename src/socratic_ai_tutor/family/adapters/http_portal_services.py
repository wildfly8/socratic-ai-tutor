"""What the portal asks of the family services, what they do not offer yet, and the plain states it shows (specs/004-family).

The portal calls the services of `family.application` as they are: `HouseholdService`, `ConsentService`, `SafetyAckService`, and
`EnrolmentService` (which the application builds over the household service and the configured policy). Two things the account
holder's screens need are not offered by them, and this module says so in code (a Protocol each, the missing service method named)
instead of reaching into the context's storage from a route:

- `GateView.state_of`: the account holder's read of one learner's gate (consent status and scopes, the day's limit and minutes,
  whether a lesson holds the lease, the safety blocks awaiting an acknowledgement). The party is a guardian that covers a minor or
  the learner themself, and the read is made in the learner's scope after that is checked: a guardian's own scope sees no gate row
  (FAM-D18).
- `DailyLimits.set_daily_limit` and `DailyLimits.bounds`: the limit the account holder sets within the band's bounds (FAM-D6).

`GateAccess` implements them over the public parts of the context (`GateService.set_daily_limit`, `GateRows.peek`, the `Database`
that opens a transaction in a scope). Nothing here decides anything that the gate does not. A lesson is started by the learner from
the talk screen (FAM-D38); the portal only stops one (`LessonCloser`, `GuardianStopped`, `001` FR-TUT-12).

Every refusal that reaches a person is a plain state from a closed set (`PLAIN_STATES`), never the internal code.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from types import MappingProxyType
from typing import Protocol

from socratic_ai_tutor.curriculum.contracts import ConceptLabels
from socratic_ai_tutor.family.application.consent import ConsentService
from socratic_ai_tutor.family.application.gate_service import GateService
from socratic_ai_tutor.family.application.household_service import HouseholdService
from socratic_ai_tutor.family.application.ports import Database, GateRows, LessonCloser, UnknownLearner
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.application.safety_ack import SafetyAckService
from socratic_ai_tutor.family.contracts import ProcessorRegistry
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import DEFAULT_LIMITS, Consent, LimitBounds, LimitPolicy, Party
from socratic_ai_tutor.progress.contracts import LearnerReports
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

# Codes that mean "no such learner for you": a learner of another household, an unknown learner and a learner already purged are one answer.
NOT_FOUND_CODES = frozenset({"not-your-learner", "unknown-learner", "not-a-guardian-of-this-learner", "unknown-guardian"})

# The internal refusal codes (the gate's, the consent flow's, the household's, enrolment's) and the plain states a person is shown for them.
PLAIN_STATES: Mapping[str, str] = MappingProxyType({
    # the gate's refusals (FAM-I3, FAM-I2)
    "consent-not-granted": "consent_needed",
    "core-scope-missing": "consent_needed",
    "safety-block": "safety_notice_pending",
    "lease-held": "lesson_running",
    "no-minutes-left": "daily_limit_reached",
    "not-lease-holder": "no_lesson_running",
    # the consent flow
    "scope-not-offered": "scope_not_offered",
    "ai-notice-not-shown": "notice_changed",
    "research-assent-required": "research_assent_required",
    "not-verified": "not_verified",
    "consent-deleted": "consent_deleted",
    "consent-already-granted": "consent_already_granted",
    "core-scope-required": "core_scope_required",
    "disclosure-incomplete": "disclosure_changed",
    # the party (FAM-D35)
    "party-not-allowed": "not_allowed",
    # enrolment (FAM-D34)
    "age-under-13": "age_under_13",
    "age-band-not-supported": "age_band_not_supported",
    "band-not-admitted": "not_open_yet",
    "jurisdiction-not-admitted": "not_open_yet",  # one answer for both: what is open is the deployment's, not the person's to probe
    "jurisdiction-invalid": "jurisdiction_invalid",
    "time-zone-invalid": "time_zone_invalid",
    "guardian-required": "guardian_required",
    "not-a-minor": "not_a_minor",
    # profiles, limits and notices
    "limit-out-of-range": "limit_out_of_range",
    "no-such-block": "no_such_notice",
    "invalid-request": "invalid_request",
})
UNAVAILABLE = "unavailable"  # an internal code that is not in the table: the person is told the service cannot do it now

# The plain states that mean the request itself was wrong (HTTP 422); `not_allowed` is a 403; the others mean the state of the world
# refuses it (HTTP 409).
INVALID_STATES = frozenset({"invalid_request", "age_under_13", "age_band_not_supported", "jurisdiction_invalid", "time_zone_invalid",
                            "limit_out_of_range", "scope_not_offered", "guardian_required", "not_a_minor"})
FORBIDDEN_STATES = frozenset({"not_allowed"})


def plain_state(code: str) -> str:
    return PLAIN_STATES.get(code, UNAVAILABLE)


# --- what the family services do not offer yet ----------------------------------------------------------------------------


@dataclass(frozen=True)
class LearnerState:
    """What the screens show of one learner's gate. Seconds are the gate's; the portal rounds them down for people."""

    learner_id: str
    band: str  # minor or adult
    consent: str  # none, granted, revoked or deleted
    scopes: tuple[str, ...]
    epoch: int
    reconsent_missing: int  # registry entries that the scopes need and the account holder has not accepted (FAM-D11)
    limit_setting_s: int  # the account holder's setting: applies from the next local day (FR-FAM-5)
    today_limit_s: int
    used_s: int
    remaining_s: int
    lesson_session: str | None  # the lesson that holds the lease, active or paused: never shown, only used to stop it
    safety_causes: tuple[str, ...]  # blocks that wait for the account holder's acknowledgement


class GateView(Protocol):
    def state_of(self, party: Party, learner_id: str) -> LearnerState | Refused:
        """`Refused` with a not-found code for a learner outside the party's scope and for an unknown learner alike."""


@dataclass(frozen=True)
class LimitSet:
    setting_s: int
    applies_from: date  # the next local day


class DailyLimits(Protocol):
    def set_daily_limit(self, party: Party, learner_id: str, limit_s: int) -> LimitSet | Refused: ...

    def bounds(self, band: AgeBand) -> LimitBounds:
        """The limits that the gate accepts for a band: what a screen offers."""


@dataclass(frozen=True)
class PortalServices:
    """Everything the portal calls: the family services as they are, the two that they do not offer yet (above), `001`'s closer of a
    lesson, and what the progress and curriculum contexts publish for a learner's report."""

    household: HouseholdService
    consent: ConsentService
    safety_ack: SafetyAckService
    gates: GateView
    limits: DailyLimits
    closer: LessonCloser
    reports: LearnerReports
    labels: ConceptLabels


def _learner_scope(party: Party, learner_id: str) -> LearnerScope | Refused:
    """The learner's own scope when the party may act on this learner: a guardian that covers them, or the learner themself."""
    if isinstance(party, GuardianScope):
        try:
            return party.learner(learner_id)  # refuses a learner that is not this guardian's
        except ScopeError:
            return Refused("not-your-learner")
    return party if party.learner_id == learner_id else Refused("not-your-learner")


class GateAccess:
    """`GateView` and `DailyLimits` over the context's public parts."""

    def __init__(self, db: Database, rows: GateRows, gates: GateService, registry: ProcessorRegistry, clock: Clock,
                 limits: LimitPolicy = DEFAULT_LIMITS) -> None:
        self._db = db
        self._rows = rows
        self._gates = gates
        self._registry = registry
        self._clock = clock
        self._limits = limits

    def bounds(self, band: AgeBand) -> LimitBounds:
        return self._limits.of(band)

    def state_of(self, party: Party, learner_id: str) -> LearnerState | Refused:
        learner = _learner_scope(party, learner_id)
        if isinstance(learner, Refused):
            return learner
        with self._db.begin(scope=learner) as tx:  # the gate is the learner's: a guardian's own scope sees no gate row (FAM-D18)
            gate = self._rows.peek(tx, learner_id)  # a display, not a decision: no lock
            day = self._gates.local_day(tx, learner_id)
        if gate is None:
            return Refused("unknown-learner")
        granted = gate.consent is Consent.GRANTED
        missing = len(self._registry.required_for(gate.scopes) - gate.disclosure) if granted else 0
        return LearnerState(
            learner_id, gate.band.value, gate.consent.value, tuple(sorted(gate.scopes)), gate.epoch, missing, gate.limit_setting_s,
            gate.limit_s(day), gate.used_s(day), max(0, gate.remaining_s(day)),
            None if gate.lease is None else gate.lease.session_id, tuple(sorted(gate.blocks)))

    def set_daily_limit(self, party: Party, learner_id: str, limit_s: int) -> LimitSet | Refused:
        learner = _learner_scope(party, learner_id)
        if isinstance(learner, Refused):
            return learner
        with self._db.begin(scope=learner) as tx:
            try:
                outcome = self._gates.set_daily_limit(tx, learner_id, party, limit_s)  # the gate decides who may, and within what bounds
            except UnknownLearner:
                return Refused("unknown-learner")
            except ValueError:
                return Refused("invalid-request")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            day = self._gates.local_day(tx, learner_id)
        return LimitSet(outcome.limit_setting_s, day + timedelta(days=1))
