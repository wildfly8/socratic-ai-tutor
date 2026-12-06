"""`PilotProtocol`: the pre-registered plan of the pilot and its lock (specs/008-outcomes FR-OUT-1, OUT-D5; invariant OUT-I1).

The protocol is `Draft` until the owner locks it, and then never changes: after `Lock` the hash of its content is the recorded
`locked_hash`, `Edit` is refused, nothing unlocks, and `Amend` only appends a note that cannot touch the primary decision. Enrollment
needs a locked protocol (`enrollment.py`). The aggregate is event-sourced: `decide(state, command)` returns events, none when the
command repeats something already true, or a `Rejection`; `evolve(state, event)` applies one; a state is the fold of its log (O4).

The numbers of the protocol are exact: shares and averages of a sample are `Fraction`s in [0, 1] (so 70 % is `7/10`), the learning
endpoints are in percentage points (20 points is `20`), the net promoter score is in points, latency in milliseconds, and the cost
share is a fraction of the target monthly price. Nothing here is a float (`canonical.py`).

The draft of `specs/008-outcomes/pilot-protocol.md` is `draft_protocol.draft_content()`: its thresholds are *proposed* (OUT-Q3), so
its endpoints are not ratified, its item sets and randomization list are for the owner and the authors to decide (OUT-Q13, OUT-Q20), and
it has no enrollment days (OUT-Q5) and no target monthly price (OUT-Q4), so it cannot be locked: `Lock` refuses incomplete content.
Locking the real protocol is the owner's word (`owner.py`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import Enum
from fractions import Fraction

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection

from .canonical import digest
from .claims import ARMS, ItemSets, QuestionsPerClaim
from .owner import OwnerAction, OwnerWord, reference_for
from .schedule import ScheduleRules

BAND_ADULT = "adult"  # declared 18 and over: the learner gives their own consent and has no assent
BAND_MINOR = "minor"  # declared 13 to 17: a guardian is the account holder and the learner assents
BANDS = frozenset({BAND_ADULT, BAND_MINOR})  # the declared age bands of `004-family`'s gate (a contract test pins them to the gate's)


class Role(Enum):
    PRIMARY = "primary"
    SECONDARY = "secondary"
    GUARDRAIL = "guardrail"


class Op(Enum):
    GE = ">="
    LE = "<="
    EQ = "=="
    REPORTED = "reported"  # reported, with no threshold


@dataclass(frozen=True)
class Endpoint:
    """A pre-registered metric with its threshold (acceptance-criteria.md). `group` joins the endpoints that the decision rule
    judges together (SC-OUT-6a and 6b), `mandatory` marks the primary endpoint (SC-OUT-4), `interval_floor` says that the lower
    bound of the endpoint's 95 % interval must exceed it."""

    endpoint_id: str
    role: Role
    op: Op
    threshold: Fraction | None
    group: str
    ratified: bool = False
    mandatory: bool = False
    interval_floor: Fraction | None = None

    def __post_init__(self) -> None:
        require_id(self.endpoint_id, "an endpoint id")
        require_id(self.group, "an endpoint group")
        if (self.op is Op.REPORTED) != (self.threshold is None):
            raise ValueError("a reported endpoint has no threshold and every other endpoint has one")


# The endpoints that the decision rule of acceptance-criteria.md judges, with the role the rule gives each: five guardrails, and the
# seven primary shares SC-OUT-1, SC-OUT-3b and 3c (two shares), SC-OUT-5, SC-OUT-6a and 6b (SC-OUT-11 is withdrawn, OUT-D12). The learning
# endpoint (SC-OUT-4) is named by the rule itself. The rule judges what is in the content, so content that lacks one of these, or only
# reports it, would lock a decision that ignores it (a missing safety guardrail is a decision that ignores safety): the lock refuses it.
RULE_ENDPOINTS = {
    "SC-OUT-2a": Role.GUARDRAIL, "SC-OUT-3a": Role.GUARDRAIL, "SC-OUT-7": Role.GUARDRAIL, "SC-OUT-8": Role.GUARDRAIL,
    "SC-OUT-9": Role.GUARDRAIL, "SC-OUT-1": Role.PRIMARY, "SC-OUT-3b": Role.PRIMARY, "SC-OUT-3c1": Role.PRIMARY,
    "SC-OUT-3c2": Role.PRIMARY, "SC-OUT-5": Role.PRIMARY, "SC-OUT-6a": Role.PRIMARY, "SC-OUT-6b": Role.PRIMARY,
}


@dataclass(frozen=True)
class DecisionRule:
    """The decision rule of acceptance-criteria.md (OUT-D5): `tolerance` is the share of its threshold that one primary group
    may miss by, `max_missed_groups` how many may, `no_go_ceiling` the points below which the learning endpoint's whole
    interval means no-go, and `learning_endpoint` names the mandatory primary endpoint."""

    learning_endpoint: str
    tolerance: Fraction
    max_missed_groups: int
    no_go_ceiling: Fraction


@dataclass(frozen=True)
class AnalysisPlan:
    """What the pinned analysis is told (OUT-I5 S2): the estimator, the seed of its bootstrap, the draws and the interval."""

    estimator: str
    seed: int
    draws: int
    interval_percent: int


@dataclass(frozen=True)
class Eligibility:
    """FR-OUT-2: the declared age bands the pilot admits (`adult`; `minor` only if the owner decides, OUT-Q10). No birth date is asked."""

    bands: tuple[str, ...] = ("adult",)

    def __post_init__(self) -> None:
        object.__setattr__(self, "bands", tuple(self.bands))

    def admits(self, band: str) -> bool:
        return band in self.bands

    def valid(self) -> bool:
        """At least one band, none twice, every one a band that the gate knows."""
        return bool(self.bands) and len(set(self.bands)) == len(self.bands) and set(self.bands) <= BANDS


@dataclass(frozen=True)
class ProtocolContent:
    version: int
    eligibility: Eligibility
    schedule: ScheduleRules
    item_sets: ItemSets
    randomization: tuple[str, ...]  # one arm per sequence number: blocks of four, two of each arm (FR-OUT-3)
    randomization_seed: int  # recorded with the list (pilot-protocol.md, Design)
    endpoints: tuple[Endpoint, ...]
    rule: DecisionRule
    analysis: AnalysisPlan
    target_enrolled: int
    target_monthly_price_cents: int | None = None  # OUT-D13, OUT-Q4: the owner's price that SC-OUT-9's ceiling is a share of
    questions_per_claim: QuestionsPerClaim = field(default_factory=QuestionsPerClaim)
    blind_review_percent: int = 20

    def endpoint(self, endpoint_id: str) -> Endpoint | None:
        return next((e for e in self.endpoints if e.endpoint_id == endpoint_id), None)

    def lock_problems(self) -> tuple[str, ...]:
        """Why this content cannot be locked, as stable codes; empty when it can."""
        problems: list[str] = []
        primary = self.endpoint(self.rule.learning_endpoint)
        if primary is None or primary.role is not Role.PRIMARY or not primary.mandatory:
            problems.append("no_primary_endpoint")
        if any(e.op is not Op.REPORTED and not e.ratified for e in self.endpoints):
            problems.append("threshold_not_ratified")
        if not balanced(self.randomization, self.target_enrolled):
            problems.append("randomization_invalid")
        if self.item_sets.problems():
            problems.append("item_sets_invalid")
        if self.schedule.problems():
            problems.append("schedule_invalid")
        if self.analysis.draws < 1 or not 0 < self.analysis.interval_percent < 100:
            problems.append("analysis_invalid")
        if not all(found is not None and found.role is role and found.op is not Op.REPORTED
                   for found, role in ((self.endpoint(i), r) for i, r in RULE_ENDPOINTS.items())):
            problems.append("rule_endpoints_missing")
        if not self.eligibility.valid():
            problems.append("eligibility_invalid")
        if self.questions_per_claim.choice < 1 or self.questions_per_claim.explain < 0 or not 0 <= self.blind_review_percent <= 100:
            problems.append("assessment_invalid")
        if self.target_monthly_price_cents is None or self.target_monthly_price_cents < 1:
            problems.append("price_invalid")
        if not 0 <= self.rule.tolerance <= 1 or self.rule.max_missed_groups < 0:
            problems.append("rule_invalid")
        return tuple(problems)


def balanced(arms: tuple[str, ...], target: int) -> bool:
    """A usable randomization list (FR-OUT-3): at least `target` entries, in blocks of four with two of each arm."""
    if target < 1 or len(arms) < target or len(arms) % 4 != 0:
        return False
    blocks = (arms[start:start + 4] for start in range(0, len(arms), 4))
    return all(set(block) <= set(ARMS) and block.count("A") == 2 and block.count("B") == 2 for block in blocks)


def content_hash(content: ProtocolContent) -> str:
    """The protocol's identity once locked (A2): SHA-256 of the canonical serialization of its content."""
    return digest(content)


# --- state ---------------------------------------------------------------------------------------------------------------


class Status(Enum):
    DRAFT = "Draft"
    LOCKED = "Locked"
    CLOSED = "Closed"


@dataclass(frozen=True)
class Amendment:
    """A recorded change after the lock. It is a note (when, why): it never changes the content, and its flag is always false,
    because nothing after the lock may alter the primary decision (OUT-I1 (c))."""

    on: date
    reason: str
    affects_primary: bool = False


@dataclass(frozen=True)
class ProtocolState:
    protocol_id: str
    status: Status
    content: ProtocolContent
    locked_hash: str | None = None
    locked_ref: str | None = None  # the reference of the owner's word that locked it
    amendments: tuple[Amendment, ...] = ()
    version: int = 1  # the number of events folded


# --- commands ------------------------------------------------------------------------------------------------------------


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class Draft:
    protocol_id: str
    content: ProtocolContent

    def __post_init__(self) -> None:
        require_id(self.protocol_id, "a protocol id")


@dataclass(frozen=True)
class Edit:
    content: ProtocolContent


@dataclass(frozen=True)
class Lock:
    word: OwnerWord | None
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Amend:
    on: date
    reason: str
    affects_primary: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.reason, str) or not self.reason.strip() or len(self.reason) > 500:
            raise ValueError("an amendment says why, in at most 500 characters")


@dataclass(frozen=True)
class Close:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = Draft | Edit | Lock | Amend | Close


# --- events --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProtocolDrafted:
    protocol_id: str
    content: ProtocolContent


@dataclass(frozen=True)
class ProtocolEdited:
    content: ProtocolContent


@dataclass(frozen=True)
class ProtocolLocked:
    content_hash: str
    owner_ref: str
    at: datetime


@dataclass(frozen=True)
class ProtocolAmended:
    on: date
    reason: str
    affects_primary: bool


@dataclass(frozen=True)
class ProtocolClosed:
    at: datetime


Event = ProtocolDrafted | ProtocolEdited | ProtocolLocked | ProtocolAmended | ProtocolClosed


class ProtocolLogError(ValueError):
    """A log that the protocol's commands cannot have produced (a corrupted or tampered store). It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the protocol's commands produce")


# --- decide and evolve -----------------------------------------------------------------------------------------------------


def decide(state: ProtocolState | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none when it repeats what is already true, or why it is refused."""
    if isinstance(command, Draft):
        if state is None:
            return (ProtocolDrafted(command.protocol_id, command.content),)
        return () if state.protocol_id == command.protocol_id else Rejection("protocol_exists", "another protocol is already drafted")
    if state is None:
        return Rejection("no_such_protocol", "the protocol is not drafted")
    if isinstance(command, Edit):
        if state.status is not Status.DRAFT:
            return Rejection("protocol_locked", "a locked protocol is never edited")
        return () if command.content == state.content else (ProtocolEdited(command.content),)
    if isinstance(command, Lock):
        reference = reference_for(command.word, OwnerAction.LOCK_PROTOCOL)
        if reference is None:
            return Rejection("owner_word_required", "locking the protocol runs only on the owner's word")
        if state.status is Status.LOCKED:
            return ()
        if state.status is Status.CLOSED:
            return Rejection("protocol_closed", "the protocol is closed")
        problems = state.content.lock_problems()
        if problems:
            return Rejection("content_incomplete", ",".join(problems))
        return (ProtocolLocked(content_hash(state.content), reference, command.at),)
    if isinstance(command, Amend):
        if state.status is Status.DRAFT:
            return Rejection("not_locked", "only a locked protocol is amended; a draft is edited")
        if state.status is Status.CLOSED:
            return Rejection("protocol_closed", "the protocol is closed")
        if command.affects_primary:
            return Rejection("amendment_affects_primary", "no change after the lock may alter the primary decision")
        return (ProtocolAmended(command.on, command.reason, False),)
    if isinstance(command, Close):
        if state.status is Status.CLOSED:
            return ()
        if state.status is Status.DRAFT:
            return Rejection("not_locked", "a draft is not closed")
        return (ProtocolClosed(command.at),)
    raise TypeError("not a protocol command")


def evolve(state: ProtocolState | None, event: Event) -> ProtocolState:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log (O4)."""
    if isinstance(event, ProtocolDrafted):
        if state is not None:
            raise ProtocolLogError()
        return ProtocolState(event.protocol_id, Status.DRAFT, event.content)
    if state is None:
        raise ProtocolLogError()
    step = state.version + 1
    if isinstance(event, ProtocolEdited) and state.status is Status.DRAFT:
        return replace(state, content=event.content, version=step)
    if isinstance(event, ProtocolLocked) and state.status is Status.DRAFT and event.content_hash == content_hash(state.content):
        return replace(state, status=Status.LOCKED, locked_hash=event.content_hash, locked_ref=event.owner_ref, version=step)
    if isinstance(event, ProtocolAmended) and state.status is Status.LOCKED and not event.affects_primary:
        return replace(state, amendments=(*state.amendments, Amendment(event.on, event.reason, False)), version=step)
    if isinstance(event, ProtocolClosed) and state.status is Status.LOCKED:
        return replace(state, status=Status.CLOSED, version=step)
    raise ProtocolLogError()


def fold(log: Iterable[Event]) -> ProtocolState | None:
    state: ProtocolState | None = None
    for event in log:
        state = evolve(state, event)
    return state
