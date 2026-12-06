"""`LearnerGate` (the learner gate): the per-learner row that every lesson start, lesson commit and learner-data write passes
(specs/004-family FAM-D3; invariants FAM-I1, FAM-I2, FAM-I3; the name is the code's until the rename of plan.md step 6).

Pure: `decide(gate, command)` returns the events a command produces or a `Rejection`, `evolve(gate, event)` folds one
event into the state, and `handle` does both. The state keeps its own `log` (the history variable FAM-I1 (c) is stated
over), so `state = fold(evolve, LearnerGate.new(learner, band), log)`. Nothing here reads a clock or draws an id: the caller
passes the learner's local day and the session id.

The gate has the learner's declared band, fixed at creation (FAM-I1 (e), A4). The commands that depend on who asks (consent, the
daily limit, the acknowledgement of a safety block) carry the party `by` that acts, and the aggregate states the rule: the party
must be of the kind that holds the account, a guardian of this learner for a minor and the learner themselves for an adult
(FAM-D35, FAM-I1 (b), FAM-I3 (c)). A command without a party, or from a party that stands in no relation to this learner, is
refused the same way as one from the wrong kind: `party-not-allowed`.

The guards test the facts they protect (a consent status, a scope, a lease slot, a set of blocks), never one fact
inferred from another, so a state that no run reaches cannot make a guard misfire.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from typing import Any

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

from .band import AgeBand, PartyKind, holder_of

CORE = "core"
AUDIO = "audio"
RESEARCH = "research"
VISION = "vision"
SCOPES = frozenset({CORE, AUDIO, RESEARCH, VISION})

MIN_START_S = 180  # a lesson needs at least 3 minutes left to start (FR-FAM-5, FAM-D6)
DEFAULT_DAILY_LIMIT_S = 20 * 60  # the setting a gate starts with when it is built without a policy


@dataclass(frozen=True)
class LimitBounds:
    """What one band's daily limit may be: the smallest and the largest setting and the one a new account starts with, in seconds."""

    minimum_s: int
    default_s: int
    maximum_s: int

    def __post_init__(self) -> None:
        for value in (self.minimum_s, self.default_s, self.maximum_s):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("a limit is a whole number of seconds, at least 1")
        if not self.minimum_s <= self.default_s <= self.maximum_s:
            raise ValueError("a limit's default lies between its bounds")


@dataclass(frozen=True)
class LimitPolicy:
    """The daily limits by band (FAM-D6). **Provisional** until the owner decides (FAM-Q13): configuration, handed to the aggregate
    as data, as the registry's requirement is: a minor's 20 minutes within 10 to 60, an adult's 60 within 10 to 240."""

    minor: LimitBounds = LimitBounds(10 * 60, 20 * 60, 60 * 60)
    adult: LimitBounds = LimitBounds(10 * 60, 60 * 60, 240 * 60)

    def of(self, band: AgeBand) -> LimitBounds:
        return self.minor if band is AgeBand.MINOR else self.adult


DEFAULT_LIMITS = LimitPolicy()  # the provisional bounds of FAM-D6, as a value to name where a default is wanted

Party = GuardianScope | LearnerScope  # who acts on a gate: a guardian that covers the learner, or the learner (FAM-D35)


class Consent(Enum):
    NONE = "none"
    GRANTED = "granted"
    REVOKED = "revoked"
    DELETED = "deleted"


# --- commands --------------------------------------------------------------------------------------------------------


def _scopes(value: object) -> frozenset[str]:
    if not isinstance(value, frozenset) or not value <= SCOPES:
        raise ValueError("scopes are a frozenset of consent scopes")
    return value


def _hashes(value: object, what: str) -> frozenset[str]:
    if not isinstance(value, frozenset):
        raise ValueError(f"{what} is a frozenset")
    for item in value:
        require_id(item, what)
    return value


def _whole(value: object, what: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{what} is a whole number of seconds, at least {minimum}")
    return value


def _day(value: object) -> date:
    if type(value) is not date:
        raise ValueError("a day is a calendar date")
    return value


def _party(value: object) -> Party | None:
    if value is not None and not isinstance(value, (GuardianScope, LearnerScope)):
        raise ValueError("a party is a guardian scope or a learner scope")
    return value


@dataclass(frozen=True)
class GrantConsent:
    """The account holder's verified consent: `vpc_ref` is the evidence reference of the verification that succeeded (for a minor
    the guardian's, for an adult the learner's own consent in an authenticated session, FAM-D5); `required` is what the registry
    says the scopes need, which `disclosure` (the entry hashes the account holder accepted) must cover; `by` is the party that
    consents, which must be the kind that holds the account. A command with no party is refused."""

    scopes: frozenset[str]
    vpc_ref: str
    disclosure: frozenset[str]
    required: frozenset[str]
    by: Party | None = None

    def __post_init__(self) -> None:
        _scopes(self.scopes)
        require_id(self.vpc_ref, "a verification reference")
        _hashes(self.disclosure, "a disclosure")
        _hashes(self.required, "a requirement")
        _party(self.by)


@dataclass(frozen=True)
class UpdateConsent:
    """A scope change or a re-consent to a changed disclosure, by the account holder."""

    scopes: frozenset[str]
    disclosure: frozenset[str]
    required: frozenset[str]
    by: Party | None = None

    def __post_init__(self) -> None:
        _scopes(self.scopes)
        _hashes(self.disclosure, "a disclosure")
        _hashes(self.required, "a requirement")
        _party(self.by)


@dataclass(frozen=True)
class RevokeConsent:
    pass


@dataclass(frozen=True)
class RequestDeletion:
    pass


@dataclass(frozen=True)
class PurgeGate:
    """After the purge of every schema: the gate keeps its tombstone (consent `Deleted`, the epoch) and nothing else. The limit
    setting goes back to the band's default of the policy it is given."""

    policy: LimitPolicy = LimitPolicy()

    def __post_init__(self) -> None:
        if not isinstance(self.policy, LimitPolicy):
            raise ValueError("a purge is given a limit policy")


@dataclass(frozen=True)
class AcquireLease:
    session_id: str
    requested_s: int
    day: date  # the learner's local day at the start (FAM-D37)

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")
        _whole(self.requested_s, "the requested budget", 1)
        _day(self.day)


@dataclass(frozen=True)
class ReleaseLease:
    session_id: str
    used_s: int

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")
        _whole(self.used_s, "the time used", 0)


@dataclass(frozen=True)
class SetSafetyBlock:
    cause: str  # the id of the event that caused the block

    def __post_init__(self) -> None:
        require_id(self.cause, "a cause")


@dataclass(frozen=True)
class AcknowledgeSafety:
    by: Party  # the party that read the notice: a guardian of this learner for a minor, the learner for an adult (FAM-D7)
    cause: str

    def __post_init__(self) -> None:
        if not isinstance(self.by, (GuardianScope, LearnerScope)):
            raise ValueError("an acknowledgement carries a party")
        require_id(self.cause, "a cause")


@dataclass(frozen=True)
class SetDailyLimit:
    by: Party  # the account holder (FAM-D6)
    limit_s: int
    day: date  # today, so that today's own limit is captured before the setting changes (FR-FAM-5)
    policy: LimitPolicy = LimitPolicy()  # the bounds by band, as configuration (the aggregate picks its own band's)

    def __post_init__(self) -> None:
        if not isinstance(self.by, (GuardianScope, LearnerScope)):
            raise ValueError("a limit change carries a party")
        if isinstance(self.limit_s, bool) or not isinstance(self.limit_s, int):
            raise ValueError("a limit is a whole number of seconds")
        _day(self.day)
        if not isinstance(self.policy, LimitPolicy):
            raise ValueError("a limit change is given a limit policy")


Command = (
    GrantConsent | UpdateConsent | RevokeConsent | RequestDeletion | PurgeGate | AcquireLease | ReleaseLease
    | SetSafetyBlock | AcknowledgeSafety | SetDailyLimit
)


# --- events ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ConsentGranted:
    scopes: frozenset[str]
    vpc_ref: str
    disclosure: frozenset[str]
    party: PartyKind  # the kind of party whose consent this is: the gate's `basis` while it is granted


@dataclass(frozen=True)
class ConsentUpdated:
    scopes: frozenset[str]
    disclosure: frozenset[str]
    party: PartyKind


@dataclass(frozen=True)
class ConsentRevoked:
    pass


@dataclass(frozen=True)
class DeletionRequested:
    pass


@dataclass(frozen=True)
class GatePurged:
    limit_setting_s: int  # the band's default, which the limit setting goes back to


@dataclass(frozen=True)
class LeaseAcquired:
    session_id: str
    day: date
    reserved_s: int
    limit_s: int  # the day's limit, captured at its first ledger entry
    consent_epoch: int  # the epoch the lesson started under: `epochAtStart` of `check_for_commit`


@dataclass(frozen=True)
class LeaseReleased:
    session_id: str
    day: date
    charged_s: int  # min(used, reserved)


@dataclass(frozen=True)
class SafetyBlockSet:
    cause: str


@dataclass(frozen=True)
class SafetyAcknowledged:
    party: PartyKind
    party_id: str  # the guardian's id, or the learner's own id when the learner acknowledged
    cause: str


@dataclass(frozen=True)
class DailyLimitSet:
    party: PartyKind
    limit_s: int
    day: date
    captured_s: int | None  # the limit captured for `day` by this change (the old setting), None if `day` had its own


Event = (
    ConsentGranted | ConsentUpdated | ConsentRevoked | DeletionRequested | GatePurged | LeaseAcquired | LeaseReleased
    | SafetyBlockSet | SafetyAcknowledged | DailyLimitSet
)
CONSENT_EVENTS = (ConsentGranted, ConsentUpdated, ConsentRevoked, DeletionRequested)  # the ones that raise the epoch


# --- state -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Lease:
    session_id: str
    day: date
    reserved_s: int
    consent_epoch: int = 0  # the consent epoch the lesson started under (`epochAtStart`)


@dataclass(frozen=True)
class LedgerDay:
    day: date
    limit_s: int  # captured at the day's first ledger entry; never changes afterwards
    used_s: int


@dataclass(frozen=True)
class LearnerGate:
    learner_id: str
    band: AgeBand  # declared at enrolment and never changed (FAM-I1 (e)); a gate without a band is no J-state
    consent: Consent = Consent.NONE
    scopes: frozenset[str] = frozenset()
    vpc_ref: str | None = None
    disclosure: frozenset[str] = frozenset()
    epoch: int = 0
    blocks: frozenset[str] = frozenset()
    lease: Lease | None = None
    ledger: tuple[LedgerDay, ...] = ()
    limit_setting_s: int = DEFAULT_DAILY_LIMIT_S  # applies from the next local day
    basis: PartyKind | None = None  # whose consent is in force: the account holder's kind while `Granted`, none otherwise
    log: tuple[Event, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        if not isinstance(self.band, AgeBand):
            raise ValueError("a gate has an age band")
        if self.basis is not None and not isinstance(self.basis, PartyKind):
            raise ValueError("a basis is a kind of party or none")

    def __repr__(self) -> str:
        return (
            f"LearnerGate({self.learner_id!r}, {self.band.value}, {self.consent.value}, epoch={self.epoch}, "
            f"lease={self.lease is not None}, blocks={len(self.blocks)}, days={len(self.ledger)}, log={len(self.log)})"
        )

    @staticmethod
    def new(learner_id: str, band: AgeBand, policy: LimitPolicy = LimitPolicy()) -> LearnerGate:
        """The gate that enrolment creates (FAM-I1 init): no consent, epoch 0, an empty log and the band's default limit."""
        return LearnerGate(learner_id, band, limit_setting_s=policy.of(band).default_s)

    def entry(self, day: date) -> LedgerDay | None:
        return next((e for e in self.ledger if e.day == day), None)

    def limit_s(self, day: date) -> int:
        """`dayLimit(day)`: the captured limit, else the setting that would be captured."""
        entry = self.entry(day)
        return self.limit_setting_s if entry is None else entry.limit_s

    def used_s(self, day: date) -> int:
        entry = self.entry(day)
        return 0 if entry is None else entry.used_s

    def remaining_s(self, day: date) -> int:
        """`remaining(day) = dayLimit(day) − used(day) − (lease.reserved if lease.day = day)`."""
        reserved = self.lease.reserved_s if self.lease is not None and self.lease.day == day else 0
        return self.limit_s(day) - self.used_s(day) - reserved


# --- decide ----------------------------------------------------------------------------------------------------------


def _holder(gate: LearnerGate, by: Party | None) -> PartyKind | Rejection:
    """`kind(by)` for a party that is the gate's account holder; a refusal for any other (FAM-D35).

    A party stands in a relation to this learner or it does not: a guardian scope that covers the learner is a guardian, the
    learner's own scope is the learner, and anything else, no party included, is refused. Of the two kinds, only `holder(band)` is
    allowed: a guardian for a minor and the learner for an adult."""
    if isinstance(by, GuardianScope):
        kind = PartyKind.GUARDIAN
        if not by.covers(gate.learner_id):
            return Rejection("not-a-guardian-of-this-learner")
    elif isinstance(by, LearnerScope):
        kind = PartyKind.SELF
        if by.learner_id != gate.learner_id:
            return Rejection("wrong-learner")
    else:
        return Rejection("party-not-allowed")
    if kind is not holder_of(gate.band):
        return Rejection("party-not-allowed")
    return kind


def _grant(gate: LearnerGate, command: GrantConsent) -> tuple[Event, ...] | Rejection:
    kind = _holder(gate, command.by)
    if isinstance(kind, Rejection):
        return kind
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    if gate.consent is Consent.GRANTED:
        return Rejection("consent-already-granted")
    if CORE not in command.scopes:
        return Rejection("core-scope-required")
    if not command.required <= command.disclosure:
        return Rejection("disclosure-incomplete")
    return (ConsentGranted(command.scopes, command.vpc_ref, command.disclosure, kind),)


def _update(gate: LearnerGate, command: UpdateConsent) -> tuple[Event, ...] | Rejection:
    kind = _holder(gate, command.by)
    if isinstance(kind, Rejection):
        return kind
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    if CORE not in command.scopes:
        return Rejection("core-scope-required")
    if not command.required <= command.disclosure:
        return Rejection("disclosure-incomplete")
    return (ConsentUpdated(command.scopes, command.disclosure, kind),)


def _revoke(gate: LearnerGate, command: RevokeConsent) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    return (ConsentRevoked(),)


def _delete(gate: LearnerGate, command: RequestDeletion) -> tuple[Event, ...] | Rejection:
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    return (DeletionRequested(),)


def _purge(gate: LearnerGate, command: PurgeGate) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.DELETED:
        return Rejection("consent-not-deleted")
    return (GatePurged(command.policy.of(gate.band).default_s),)


def _acquire(gate: LearnerGate, command: AcquireLease) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    if CORE not in gate.scopes:
        return Rejection("core-scope-missing")
    if gate.blocks:
        return Rejection("safety-block")
    if gate.lease is not None:
        return Rejection("lease-held")
    remaining = gate.remaining_s(command.day)
    if remaining < MIN_START_S:
        return Rejection("no-minutes-left")
    reserved = min(command.requested_s, remaining)
    return (LeaseAcquired(command.session_id, command.day, reserved, gate.limit_s(command.day), gate.epoch),)


def _release(gate: LearnerGate, command: ReleaseLease) -> tuple[Event, ...] | Rejection:
    lease = gate.lease
    if lease is None or lease.session_id != command.session_id:
        return Rejection("not-lease-holder")
    return (LeaseReleased(command.session_id, lease.day, min(command.used_s, lease.reserved_s)),)


def _block(gate: LearnerGate, command: SetSafetyBlock) -> tuple[Event, ...] | Rejection:
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    if command.cause in gate.blocks:
        return ()
    return (SafetyBlockSet(command.cause),)


def _acknowledge(gate: LearnerGate, command: AcknowledgeSafety) -> tuple[Event, ...] | Rejection:
    kind = _holder(gate, command.by)
    if isinstance(kind, Rejection):
        return kind
    if command.cause not in gate.blocks:
        return Rejection("no-such-block")
    return (SafetyAcknowledged(kind, command.by.guardian_id if isinstance(command.by, GuardianScope) else gate.learner_id,
                               command.cause),)


def _limit(gate: LearnerGate, command: SetDailyLimit) -> tuple[Event, ...] | Rejection:
    kind = _holder(gate, command.by)
    if isinstance(kind, Rejection):
        return kind
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    bounds = command.policy.of(gate.band)
    if not bounds.minimum_s <= command.limit_s <= bounds.maximum_s:
        return Rejection("limit-out-of-range")
    captured = gate.limit_setting_s if gate.entry(command.day) is None else None
    return (DailyLimitSet(kind, command.limit_s, command.day, captured),)


_DECIDERS: dict[type, Callable[[LearnerGate, Any], tuple[Event, ...] | Rejection]] = {
    GrantConsent: _grant,
    UpdateConsent: _update,
    RevokeConsent: _revoke,
    RequestDeletion: _delete,
    PurgeGate: _purge,
    AcquireLease: _acquire,
    ReleaseLease: _release,
    SetSafetyBlock: _block,
    AcknowledgeSafety: _acknowledge,
    SetDailyLimit: _limit,
}


def decide(gate: LearnerGate, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command produces in this state, or the reason it is refused. Never raises for a business rule."""
    decider = _DECIDERS.get(type(command))
    if decider is None:
        raise TypeError("not a gate command")
    return decider(gate, command)


def check_for_commit(gate: LearnerGate, session_id: str, consent_epoch_at_start: int) -> Rejection | None:
    """The read a lesson's commit makes under the share lock (FAM-P1): consent, the `core` scope, the lease and the epoch."""
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    if CORE not in gate.scopes:
        return Rejection("core-scope-missing")
    if gate.lease is None or gate.lease.session_id != session_id:
        return Rejection("not-lease-holder")
    if gate.epoch != consent_epoch_at_start:
        return Rejection("epoch-changed")
    return None


# --- evolve ----------------------------------------------------------------------------------------------------------


def _with_day(ledger: tuple[LedgerDay, ...], day: date, limit_s: int) -> tuple[LedgerDay, ...]:
    if any(entry.day == day for entry in ledger):
        return ledger
    return tuple(sorted((*ledger, LedgerDay(day, limit_s, 0)), key=lambda entry: entry.day))


def _charge(ledger: tuple[LedgerDay, ...], day: date, seconds: int) -> tuple[LedgerDay, ...]:
    return tuple(replace(e, used_s=e.used_s + seconds) if e.day == day else e for e in ledger)


def _on_granted(gate: LearnerGate, event: ConsentGranted) -> LearnerGate:
    return replace(gate, consent=Consent.GRANTED, scopes=event.scopes, vpc_ref=event.vpc_ref,
                   disclosure=event.disclosure, basis=event.party, epoch=gate.epoch + 1)


def _on_updated(gate: LearnerGate, event: ConsentUpdated) -> LearnerGate:
    return replace(gate, scopes=event.scopes, disclosure=event.disclosure, epoch=gate.epoch + 1)


def _on_revoked(gate: LearnerGate, event: ConsentRevoked) -> LearnerGate:
    return replace(gate, consent=Consent.REVOKED, scopes=frozenset(), vpc_ref=None, disclosure=frozenset(),
                   basis=None, epoch=gate.epoch + 1)


def _on_deletion(gate: LearnerGate, event: DeletionRequested) -> LearnerGate:
    return replace(gate, consent=Consent.DELETED, scopes=frozenset(), vpc_ref=None, disclosure=frozenset(),
                   basis=None, epoch=gate.epoch + 1)


def _on_purged(gate: LearnerGate, event: GatePurged) -> LearnerGate:
    return replace(gate, blocks=frozenset(), lease=None, ledger=(), limit_setting_s=event.limit_setting_s)


def _on_acquired(gate: LearnerGate, event: LeaseAcquired) -> LearnerGate:
    return replace(gate, lease=Lease(event.session_id, event.day, event.reserved_s, event.consent_epoch),
                   ledger=_with_day(gate.ledger, event.day, event.limit_s))


def _on_released(gate: LearnerGate, event: LeaseReleased) -> LearnerGate:
    return replace(gate, lease=None, ledger=_charge(gate.ledger, event.day, event.charged_s))


def _on_block(gate: LearnerGate, event: SafetyBlockSet) -> LearnerGate:
    return replace(gate, blocks=gate.blocks | {event.cause})


def _on_acknowledged(gate: LearnerGate, event: SafetyAcknowledged) -> LearnerGate:
    return replace(gate, blocks=gate.blocks - {event.cause})


def _on_limit(gate: LearnerGate, event: DailyLimitSet) -> LearnerGate:
    ledger = gate.ledger if event.captured_s is None else _with_day(gate.ledger, event.day, event.captured_s)
    return replace(gate, limit_setting_s=event.limit_s, ledger=ledger)


_EVOLVERS: dict[type, Callable[[LearnerGate, Any], LearnerGate]] = {
    ConsentGranted: _on_granted,
    ConsentUpdated: _on_updated,
    ConsentRevoked: _on_revoked,
    DeletionRequested: _on_deletion,
    GatePurged: _on_purged,
    LeaseAcquired: _on_acquired,
    LeaseReleased: _on_released,
    SafetyBlockSet: _on_block,
    SafetyAcknowledged: _on_acknowledged,
    DailyLimitSet: _on_limit,
}


def evolve(gate: LearnerGate, event: Event) -> LearnerGate:
    """Fold one event into the state and the log."""
    evolver = _EVOLVERS.get(type(event))
    if evolver is None:
        raise TypeError("not a gate event")
    return replace(evolver(gate, event), log=(*gate.log, event))


def handle(gate: LearnerGate, command: Command) -> tuple[LearnerGate, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` for each event: the new state and the events, or the rejection."""
    outcome = decide(gate, command)
    if isinstance(outcome, Rejection):
        return outcome
    for event in outcome:
        gate = evolve(gate, event)
    return gate, outcome


def replay(learner_id: str, band: AgeBand, events: tuple[Event, ...], policy: LimitPolicy = LimitPolicy()) -> LearnerGate:
    """Rehydration (O4): the state is the fold of `evolve` over the log from the initial state."""
    gate = LearnerGate.new(learner_id, band, policy)
    for event in events:
        gate = evolve(gate, event)
    return gate
