"""`ChildGate`: the per-child row that every lesson start, lesson commit and child-data write passes (specs/004-family
FAM-D3; invariants FAM-I1, FAM-I2, FAM-I3).

Pure: `decide(gate, command)` returns the events a command produces or a `Rejection`, `evolve(gate, event)` folds one
event into the state, and `handle` does both. The state keeps its own `log` (the history variable FAM-I1 (c) is stated
over), so `state = fold(evolve, ChildGate.new(child), log)`. Nothing here reads a clock or draws an id: the caller passes
the local day and the session id.

The guards test the facts they protect (a consent status, a scope, a lease slot, a set of blocks), never one fact
inferred from another, so a state that no run reaches cannot make a guard misfire.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope

CORE = "core"
AUDIO = "audio"
RESEARCH = "research"
VISION = "vision"
SCOPES = frozenset({CORE, AUDIO, RESEARCH, VISION})

MIN_START_S = 180  # a lesson needs at least 3 minutes left to start (FR-FAM-5, FAM-D6)
DEFAULT_DAILY_LIMIT_S = 20 * 60
MIN_DAILY_LIMIT_S = 10 * 60
MAX_DAILY_LIMIT_S = 60 * 60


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


@dataclass(frozen=True)
class GrantConsent:
    """Verified guardian consent: `vpc_ref` is the evidence reference of a verification that succeeded; `required` is
    what the registry says the scopes need, which `disclosure` (the entry hashes the guardian accepted) must cover."""

    scopes: frozenset[str]
    vpc_ref: str
    disclosure: frozenset[str]
    required: frozenset[str]

    def __post_init__(self) -> None:
        _scopes(self.scopes)
        require_id(self.vpc_ref, "a verification reference")
        _hashes(self.disclosure, "a disclosure")
        _hashes(self.required, "a requirement")


@dataclass(frozen=True)
class UpdateConsent:
    """A scope change or a re-consent to a changed disclosure."""

    scopes: frozenset[str]
    disclosure: frozenset[str]
    required: frozenset[str]

    def __post_init__(self) -> None:
        _scopes(self.scopes)
        _hashes(self.disclosure, "a disclosure")
        _hashes(self.required, "a requirement")


@dataclass(frozen=True)
class RevokeConsent:
    pass


@dataclass(frozen=True)
class RequestDeletion:
    pass


@dataclass(frozen=True)
class PurgeGate:
    """After the purge of every schema: the gate keeps its tombstone (consent `Deleted`, the epoch) and nothing else."""


@dataclass(frozen=True)
class AcquireLease:
    session_id: str
    requested_s: int
    day: date  # the family's local day at the start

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
    scope: GuardianScope  # proves the guardian is one of this child's guardians
    cause: str

    def __post_init__(self) -> None:
        if not isinstance(self.scope, GuardianScope):
            raise ValueError("an acknowledgement carries a guardian scope")
        require_id(self.cause, "a cause")


@dataclass(frozen=True)
class SetDailyLimit:
    scope: GuardianScope
    limit_s: int
    day: date  # today, so that today's own limit is captured before the setting changes (FR-FAM-5)

    def __post_init__(self) -> None:
        if not isinstance(self.scope, GuardianScope):
            raise ValueError("a limit change carries a guardian scope")
        if isinstance(self.limit_s, bool) or not isinstance(self.limit_s, int):
            raise ValueError("a limit is a whole number of seconds")
        _day(self.day)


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


@dataclass(frozen=True)
class ConsentUpdated:
    scopes: frozenset[str]
    disclosure: frozenset[str]


@dataclass(frozen=True)
class ConsentRevoked:
    pass


@dataclass(frozen=True)
class DeletionRequested:
    pass


@dataclass(frozen=True)
class GatePurged:
    pass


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
    guardian_id: str
    cause: str


@dataclass(frozen=True)
class DailyLimitSet:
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
class ChildGate:
    child_id: str
    consent: Consent = Consent.NONE
    scopes: frozenset[str] = frozenset()
    vpc_ref: str | None = None
    disclosure: frozenset[str] = frozenset()
    epoch: int = 0
    blocks: frozenset[str] = frozenset()
    lease: Lease | None = None
    ledger: tuple[LedgerDay, ...] = ()
    limit_setting_s: int = DEFAULT_DAILY_LIMIT_S  # applies from the next local day
    log: tuple[Event, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.child_id, "a child id")

    def __repr__(self) -> str:
        return (
            f"ChildGate({self.child_id!r}, {self.consent.value}, epoch={self.epoch}, lease={self.lease is not None}, "
            f"blocks={len(self.blocks)}, days={len(self.ledger)}, log={len(self.log)})"
        )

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


def _grant(gate: ChildGate, command: GrantConsent) -> tuple[Event, ...] | Rejection:
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    if gate.consent is Consent.GRANTED:
        return Rejection("consent-already-granted")
    if CORE not in command.scopes:
        return Rejection("core-scope-required")
    if not command.required <= command.disclosure:
        return Rejection("disclosure-incomplete")
    return (ConsentGranted(command.scopes, command.vpc_ref, command.disclosure),)


def _update(gate: ChildGate, command: UpdateConsent) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    if CORE not in command.scopes:
        return Rejection("core-scope-required")
    if not command.required <= command.disclosure:
        return Rejection("disclosure-incomplete")
    return (ConsentUpdated(command.scopes, command.disclosure),)


def _revoke(gate: ChildGate, command: RevokeConsent) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.GRANTED:
        return Rejection("consent-not-granted")
    return (ConsentRevoked(),)


def _delete(gate: ChildGate, command: RequestDeletion) -> tuple[Event, ...] | Rejection:
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    return (DeletionRequested(),)


def _purge(gate: ChildGate, command: PurgeGate) -> tuple[Event, ...] | Rejection:
    if gate.consent is not Consent.DELETED:
        return Rejection("consent-not-deleted")
    return (GatePurged(),)


def _acquire(gate: ChildGate, command: AcquireLease) -> tuple[Event, ...] | Rejection:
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


def _release(gate: ChildGate, command: ReleaseLease) -> tuple[Event, ...] | Rejection:
    lease = gate.lease
    if lease is None or lease.session_id != command.session_id:
        return Rejection("not-lease-holder")
    return (LeaseReleased(command.session_id, lease.day, min(command.used_s, lease.reserved_s)),)


def _block(gate: ChildGate, command: SetSafetyBlock) -> tuple[Event, ...] | Rejection:
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    if command.cause in gate.blocks:
        return ()
    return (SafetyBlockSet(command.cause),)


def _acknowledge(gate: ChildGate, command: AcknowledgeSafety) -> tuple[Event, ...] | Rejection:
    if not command.scope.covers(gate.child_id):
        return Rejection("not-a-guardian-of-this-child")
    if command.cause not in gate.blocks:
        return Rejection("no-such-block")
    return (SafetyAcknowledged(command.scope.guardian_id, command.cause),)


def _limit(gate: ChildGate, command: SetDailyLimit) -> tuple[Event, ...] | Rejection:
    if not command.scope.covers(gate.child_id):
        return Rejection("not-a-guardian-of-this-child")
    if gate.consent is Consent.DELETED:
        return Rejection("consent-deleted")
    if not MIN_DAILY_LIMIT_S <= command.limit_s <= MAX_DAILY_LIMIT_S:
        return Rejection("limit-out-of-range")
    captured = gate.limit_setting_s if gate.entry(command.day) is None else None
    return (DailyLimitSet(command.limit_s, command.day, captured),)


_DECIDERS: dict[type, Callable] = {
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


def decide(gate: ChildGate, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command produces in this state, or the reason it is refused. Never raises for a business rule."""
    decider = _DECIDERS.get(type(command))
    if decider is None:
        raise TypeError("not a gate command")
    return decider(gate, command)


def check_for_commit(gate: ChildGate, session_id: str, consent_epoch_at_start: int) -> Rejection | None:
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


def _on_granted(gate: ChildGate, event: ConsentGranted) -> ChildGate:
    return replace(gate, consent=Consent.GRANTED, scopes=event.scopes, vpc_ref=event.vpc_ref,
                   disclosure=event.disclosure, epoch=gate.epoch + 1)


def _on_updated(gate: ChildGate, event: ConsentUpdated) -> ChildGate:
    return replace(gate, scopes=event.scopes, disclosure=event.disclosure, epoch=gate.epoch + 1)


def _on_revoked(gate: ChildGate, event: ConsentRevoked) -> ChildGate:
    return replace(gate, consent=Consent.REVOKED, scopes=frozenset(), vpc_ref=None, disclosure=frozenset(),
                   epoch=gate.epoch + 1)


def _on_deletion(gate: ChildGate, event: DeletionRequested) -> ChildGate:
    return replace(gate, consent=Consent.DELETED, scopes=frozenset(), vpc_ref=None, disclosure=frozenset(),
                   epoch=gate.epoch + 1)


def _on_purged(gate: ChildGate, event: GatePurged) -> ChildGate:
    return replace(gate, blocks=frozenset(), lease=None, ledger=(), limit_setting_s=DEFAULT_DAILY_LIMIT_S)


def _on_acquired(gate: ChildGate, event: LeaseAcquired) -> ChildGate:
    return replace(gate, lease=Lease(event.session_id, event.day, event.reserved_s, event.consent_epoch),
                   ledger=_with_day(gate.ledger, event.day, event.limit_s))


def _on_released(gate: ChildGate, event: LeaseReleased) -> ChildGate:
    return replace(gate, lease=None, ledger=_charge(gate.ledger, event.day, event.charged_s))


def _on_block(gate: ChildGate, event: SafetyBlockSet) -> ChildGate:
    return replace(gate, blocks=gate.blocks | {event.cause})


def _on_acknowledged(gate: ChildGate, event: SafetyAcknowledged) -> ChildGate:
    return replace(gate, blocks=gate.blocks - {event.cause})


def _on_limit(gate: ChildGate, event: DailyLimitSet) -> ChildGate:
    ledger = gate.ledger if event.captured_s is None else _with_day(gate.ledger, event.day, event.captured_s)
    return replace(gate, limit_setting_s=event.limit_s, ledger=ledger)


_EVOLVERS: dict[type, Callable] = {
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


def evolve(gate: ChildGate, event: Event) -> ChildGate:
    """Fold one event into the state and the log."""
    evolver = _EVOLVERS.get(type(event))
    if evolver is None:
        raise TypeError("not a gate event")
    return replace(evolver(gate, event), log=gate.log + (event,))


def handle(gate: ChildGate, command: Command) -> tuple[ChildGate, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` for each event: the new state and the events, or the rejection."""
    outcome = decide(gate, command)
    if isinstance(outcome, Rejection):
        return outcome
    for event in outcome:
        gate = evolve(gate, event)
    return gate, outcome


def replay(child_id: str, events: tuple[Event, ...]) -> ChildGate:
    """Rehydration (O4): the state is the fold of `evolve` over the log from the initial state."""
    gate = ChildGate(child_id)
    for event in events:
        gate = evolve(gate, event)
    return gate
