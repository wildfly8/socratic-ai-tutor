"""`ClassProtocol`: the pre-registration of the class experiment and its lock (specs/008-outcomes OUT-D30, OUT-D32, FR-OUT-17;
OUT-I1 read with the
class as the unit).

The facilitator-in-class pilot is a design for the owner's decision (`class-pilot-design.md`): this module holds it as data and
rules and nothing that performs it. The content is the class unit's list of arms (classes in blocks of four, two of each arm, the
way `balanced` reads a home list), the word sets A and B (the contrast is within a class: Lumi facilitates one set, the teacher the
other), the admission rule of OUT-D32 (the thresholds that must hold before Lumi enters classes beyond the pilot) and the
cluster-aware analysis. Locking it runs only on the owner's word and only for complete content, and after the lock its hash never
changes (the same statements as OUT-I1; the home protocol's aggregate is untouched). Every number is exact (an integer or a
`Fraction`); the draft's numbers are proposals (`ratified` is false until the lock).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from fractions import Fraction

from arkacademy.shared.ids import require_id
from arkacademy.shared.result import Rejection

from .canonical import digest
from .owner import OwnerAction, OwnerWord, reference_for
from .protocol import AnalysisPlan, Status, balanced
from .words import WordSets


@dataclass(frozen=True)
class AdmissionRule:
    """OUT-D32: what the class pilot must show before Lumi enters classes beyond it. Gains are in percentage points, shares are
    fractions of one,
    latencies are milliseconds at the 95th percentile (`009`'s budget), and a margin of zero means "no worse than the control"."""

    min_gain_difference: Fraction  # the child-level delayed-gain difference, Lumi's set against the teacher's: 10 points
    interval_floor: Fraction  # the lower bound of its cluster-adjusted 95 % interval must exceed this: 0
    turn_equity_margin: Fraction  # the Gini with Lumi may exceed the control's by at most this: 0
    max_privacy_incidents: int  # 0
    max_critical_failures: int  # 0
    max_floor_yield_p95_ms: int  # `009`'s budget
    max_invitation_p95_ms: int  # `009`'s budget
    max_disruption_worsening: Fraction  # the teachers' rating with Lumi may be worse than the control's by at most this: 0
    min_guardian_opt_in: Fraction  # the share of invited guardians who granted `group_session`: 7/10
    requires_capability_benchmark: bool = True  # constitution VII: `007` EVL-D27 for the exact room configuration is the first gate
    ratified: bool = False

    def problems(self) -> tuple[str, ...]:
        problems: list[str] = []
        shares = (self.min_guardian_opt_in,)
        if any(not 0 <= share <= 1 for share in shares) or self.min_gain_difference < 0:
            problems.append("admission_thresholds_invalid")
        margins = (self.turn_equity_margin, self.max_disruption_worsening, self.max_privacy_incidents, self.max_critical_failures)
        if any(margin < 0 for margin in margins):
            problems.append("admission_margins_invalid")
        if self.max_floor_yield_p95_ms < 1 or self.max_invitation_p95_ms < 1:
            problems.append("admission_budget_invalid")
        if not self.requires_capability_benchmark:
            problems.append("capability_gate_missing")
        if not self.ratified:
            problems.append("admission_not_ratified")
        return tuple(problems)


@dataclass(frozen=True)
class ClassProtocolContent:
    """The class experiment's pre-registration. `kind` is `class`; the unit of assignment is the class (OUT-D30)."""

    version: int
    word_sets: WordSets
    randomization: tuple[str, ...]  # one arm per class sequence number: the set Lumi facilitates; blocks of four, two of each arm
    randomization_seed: int
    target_classes: int
    admission: AdmissionRule
    analysis: AnalysisPlan  # the cluster-aware estimator, the seed of its bootstrap, the draws and the interval

    @property
    def kind(self) -> str:
        return "class"

    def lock_problems(self) -> tuple[str, ...]:
        """Why this content cannot be locked, as stable codes; empty when it can."""
        problems: list[str] = []
        if not balanced(self.randomization, self.target_classes):
            problems.append("randomization_invalid")
        if self.word_sets.problems():
            problems.append("word_sets_invalid")
        if self.analysis.draws < 1 or not 0 < self.analysis.interval_percent < 100:
            problems.append("analysis_invalid")
        problems.extend(self.admission.problems())
        return tuple(problems)


def content_hash(content: ClassProtocolContent) -> str:
    """The class protocol's identity once locked: SHA-256 of the canonical serialization of its content."""
    return digest(content)


# --- state ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClassProtocolState:
    protocol_id: str
    status: Status
    content: ClassProtocolContent
    locked_hash: str | None = None
    locked_ref: str | None = None
    version: int = 1


# --- commands ------------------------------------------------------------------------------------------------------------


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class Draft:
    protocol_id: str
    content: ClassProtocolContent

    def __post_init__(self) -> None:
        require_id(self.protocol_id, "a class protocol id")


@dataclass(frozen=True)
class Edit:
    content: ClassProtocolContent


@dataclass(frozen=True)
class Lock:
    word: OwnerWord | None
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Close:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = Draft | Edit | Lock | Close


# --- events --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClassProtocolDrafted:
    protocol_id: str
    content: ClassProtocolContent


@dataclass(frozen=True)
class ClassProtocolEdited:
    content: ClassProtocolContent


@dataclass(frozen=True)
class ClassProtocolLocked:
    content_hash: str
    owner_ref: str
    at: datetime


@dataclass(frozen=True)
class ClassProtocolClosed:
    at: datetime


Event = ClassProtocolDrafted | ClassProtocolEdited | ClassProtocolLocked | ClassProtocolClosed


class ClassProtocolLogError(ValueError):
    """A log that the class protocol's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the class protocol's commands produce")


def decide(state: ClassProtocolState | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none when it repeats what is already true, or why it is refused."""
    if isinstance(command, Draft):
        if state is None:
            return (ClassProtocolDrafted(command.protocol_id, command.content),)
        return () if state.protocol_id == command.protocol_id else Rejection("protocol_exists", "another class protocol is already drafted")
    if state is None:
        return Rejection("no_such_protocol", "the class protocol is not drafted")
    if isinstance(command, Edit):
        if state.status is not Status.DRAFT:
            return Rejection("protocol_locked", "a locked class protocol is never edited")
        return () if command.content == state.content else (ClassProtocolEdited(command.content),)
    if isinstance(command, Lock):
        reference = reference_for(command.word, OwnerAction.LOCK_CLASS_PROTOCOL)
        if reference is None:
            return Rejection("owner_word_required", "locking the class protocol runs only on the owner's word")
        if state.status is Status.LOCKED:
            return ()
        if state.status is Status.CLOSED:
            return Rejection("protocol_closed", "the class protocol is closed")
        problems = state.content.lock_problems()
        if problems:
            return Rejection("content_incomplete", ",".join(problems))
        return (ClassProtocolLocked(content_hash(state.content), reference, command.at),)
    if state.status is Status.CLOSED:
        return ()
    if state.status is Status.DRAFT:
        return Rejection("not_locked", "a draft is not closed")
    return (ClassProtocolClosed(command.at),)


def evolve(state: ClassProtocolState | None, event: Event) -> ClassProtocolState:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log."""
    if isinstance(event, ClassProtocolDrafted):
        if state is not None:
            raise ClassProtocolLogError()
        return ClassProtocolState(event.protocol_id, Status.DRAFT, event.content)
    if state is None:
        raise ClassProtocolLogError()
    step = state.version + 1
    if isinstance(event, ClassProtocolEdited) and state.status is Status.DRAFT:
        return replace(state, content=event.content, version=step)
    if isinstance(event, ClassProtocolLocked) and state.status is Status.DRAFT and event.content_hash == content_hash(state.content):
        return replace(state, status=Status.LOCKED, locked_hash=event.content_hash, locked_ref=event.owner_ref, version=step)
    if isinstance(event, ClassProtocolClosed) and state.status is Status.LOCKED:
        return replace(state, status=Status.CLOSED, version=step)
    raise ClassProtocolLogError()


def fold(log: Iterable[Event]) -> ClassProtocolState | None:
    state: ClassProtocolState | None = None
    for event in log:
        state = evolve(state, event)
    return state
