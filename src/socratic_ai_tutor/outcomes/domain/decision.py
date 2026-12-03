"""The acceptance decision: the pre-registered rule and the append-only record of its outcome (specs/008-outcomes OUT-D5, OUT-I5).

`evaluate` is the decision rule of acceptance-criteria.md as a pure function of the protocol and the numbers (`Observation`s):

- **No-go**: a guardrail fails, or the learning endpoint's interval lies wholly below the ceiling (10 points).
- **Go**: the learning endpoint is met (its estimate reaches its threshold and its interval's lower bound is above its floor), and
  the primary groups are met, with at most one group missing its threshold by no more than a tenth of the threshold.
- **Iterate**: every guardrail holds and the learning estimate is positive, but go is not met.
- Anything else is no-go: with no positive learning estimate there is nothing to iterate on (OUT-D19, the rule's gap), and a number
  that does not exist is not met, so a missing guardrail fails and a missing learning endpoint cannot be positive.

`AcceptanceDecisions` is the append-only log of decisions of one protocol. `Issue` records one only on the owner's word, for a
locked protocol and a snapshot that is that protocol's and is what its name says, and only if the pinned analysis gives the same
result twice from the same inputs (a bootstrap that is not seeded cannot issue a decision). A decision names the protocol, the
snapshot and the analysis digest, is never changed, and a protocol has at most one (OUT-I5 (a), (c), S3); `reproduces` recomputes
it from those three (OUT-I5 (b)).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from fractions import Fraction

from socratic_ai_tutor.shared.result import Rejection

from .canonical import sha256_hex
from .owner import OwnerAction, OwnerWord, reference_for
from .protocol import Endpoint, Op, ProtocolContent, ProtocolState, Role
from .snapshot import Snapshot


class Result(Enum):
    GO = "go"
    ITERATE = "iterate"
    NO_GO = "no_go"


@dataclass(frozen=True)
class Observation:
    """A measured endpoint: its value, and its interval when it has one."""

    value: Fraction | None
    lower: Fraction | None = None
    upper: Fraction | None = None


@dataclass(frozen=True)
class RuleOutcome:
    result: Result
    failed_guardrails: tuple[str, ...]
    missed_groups: tuple[str, ...]  # the primary groups that missed their threshold, by any amount
    learning_met: bool


def met(endpoint: Endpoint, observation: Observation | None) -> bool:
    """A value that exists and satisfies the comparison, and for an endpoint with a floor an interval above it; a reported
    endpoint has no threshold to meet."""
    threshold = endpoint.threshold
    if threshold is None:
        return True
    if observation is None or observation.value is None:
        return False
    value = observation.value
    if endpoint.op is Op.GE:
        ok = value >= threshold
    elif endpoint.op is Op.LE:
        ok = value <= threshold
    else:
        ok = value == threshold
    if ok and endpoint.interval_floor is not None:
        return observation.lower is not None and observation.lower > endpoint.interval_floor
    return ok


def shortfall(endpoint: Endpoint, observation: Observation | None) -> Fraction | None:
    """How far an endpoint is from its threshold, as a share of the threshold; none when there is no value or the threshold is 0."""
    threshold = endpoint.threshold
    if threshold is None or threshold == 0 or observation is None or observation.value is None:
        return None
    if endpoint.op is Op.GE:
        gap = threshold - observation.value
    elif endpoint.op is Op.LE:
        gap = observation.value - threshold
    else:
        gap = abs(observation.value - threshold)
    return max(gap, Fraction(0)) / threshold


def _within(endpoint: Endpoint, observation: Observation | None, tolerance: Fraction) -> bool:
    """Whether an endpoint is met, or misses its threshold by no more than `tolerance` of the threshold."""
    if met(endpoint, observation):
        return True
    miss = shortfall(endpoint, observation)
    return miss is not None and miss <= tolerance


def evaluate(content: ProtocolContent, observations: Mapping[str, Observation]) -> RuleOutcome:
    rule = content.rule
    learning = content.endpoint(rule.learning_endpoint)
    seen = observations.get(rule.learning_endpoint)
    failed = tuple(sorted(e.endpoint_id for e in content.endpoints
                          if e.role is Role.GUARDRAIL and not met(e, observations.get(e.endpoint_id))))
    learning_met = learning is not None and met(learning, seen)
    groups: dict[str, list[Endpoint]] = {}
    for endpoint in content.endpoints:
        if endpoint.role is Role.PRIMARY and not endpoint.mandatory:
            groups.setdefault(endpoint.group, []).append(endpoint)
    missed = tuple(sorted(group for group, members in groups.items()
                          if not all(met(e, observations.get(e.endpoint_id)) for e in members)))
    within = all(_within(e, observations.get(e.endpoint_id), rule.tolerance) for group in missed for e in groups[group])
    if failed or (seen is not None and seen.upper is not None and seen.upper < rule.no_go_ceiling):
        result = Result.NO_GO
    elif learning_met and len(missed) <= rule.max_missed_groups and within:
        result = Result.GO
    elif seen is not None and seen.value is not None and seen.value > 0:
        result = Result.ITERATE
    else:
        result = Result.NO_GO
    return RuleOutcome(result, failed, missed, learning_met)


# --- the analysis the decision is computed by -------------------------------------------------------------------------------


@dataclass(frozen=True)
class AnalysisInput:
    snapshot: Snapshot
    content: ProtocolContent
    seed: int


@dataclass(frozen=True)
class AnalysisOutput:
    digest: str  # identifies the pinned code that computed it
    observations: Mapping[str, Observation]


AnalysisFn = Callable[[AnalysisInput], AnalysisOutput]
"""A pure function of its input, pinned by its digest (OUT-I5 S2): the same input gives the same output, always."""


def derive_seed(content: ProtocolContent, snapshot_hash: str) -> int:
    """The seed of the analysis' random draws: fixed by the protocol's seed and the snapshot, never by the clock (OUT-I5 S2)."""
    return int(sha256_hex(f"{content.analysis.seed}:{snapshot_hash}")[:16], 16)


def _numbers(observations: Mapping[str, Observation]) -> tuple[tuple[str, Observation], ...]:
    return tuple(sorted(observations.items()))  # the names are unique, so no two pairs are ever compared by their values


def run_analysis(analysis: AnalysisFn, snapshot: Snapshot, content: ProtocolContent) -> AnalysisOutput:
    return analysis(AnalysisInput(snapshot, content, derive_seed(content, snapshot.hash)))


# --- the decision log ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    protocol_hash: str
    protocol_version: int
    snapshot_hash: str
    analysis_digest: str
    seed: int
    outcome: RuleOutcome
    numbers: tuple[tuple[str, Observation], ...]  # the observations the outcome was computed from
    owner_ref: str
    issued_at: datetime


@dataclass(frozen=True)
class AcceptanceDecisions:
    decisions: tuple[Decision, ...] = ()
    version: int = 0

    def of(self, protocol_hash: str) -> Decision | None:
        return next((d for d in self.decisions if d.protocol_hash == protocol_hash), None)


@dataclass(frozen=True)
class Issue:
    protocol: ProtocolState
    snapshot: Snapshot
    analysis: AnalysisFn
    word: OwnerWord | None
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.at, datetime) or self.at.utcoffset() != timedelta(0):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class DecisionIssued:
    decision: Decision


class DecisionLogError(ValueError):
    """A log that the decision log's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the decision log's commands produce")


def decide(state: AcceptanceDecisions, command: Issue) -> tuple[DecisionIssued, ...] | Rejection:
    reference = reference_for(command.word, OwnerAction.ISSUE_DECISION)
    if reference is None:
        return Rejection("owner_word_required", "an acceptance decision is the owner's")
    protocol, snapshot = command.protocol, command.snapshot
    if protocol.locked_hash is None:  # a draft has none (OUT-I1)
        return Rejection("protocol_not_locked", "a decision rests on the locked protocol")
    if snapshot.protocol_hash != protocol.locked_hash:
        return Rejection("snapshot_for_other_protocol", "the snapshot belongs to another protocol")
    if not snapshot.verify():
        return Rejection("snapshot_corrupt", "the snapshot is not what its name says")
    existing = state.of(protocol.locked_hash)
    if existing is not None:
        return () if existing.snapshot_hash == snapshot.hash else Rejection("decision_exists", "a decision is never changed")
    first = run_analysis(command.analysis, snapshot, protocol.content)
    if run_analysis(command.analysis, snapshot, protocol.content) != first:
        return Rejection("analysis_not_reproducible", "the analysis gave two results from one snapshot")
    return (DecisionIssued(Decision(
        protocol.locked_hash, protocol.content.version, snapshot.hash, first.digest,
        derive_seed(protocol.content, snapshot.hash), evaluate(protocol.content, first.observations),
        _numbers(first.observations), reference, command.at)),)


def evolve(state: AcceptanceDecisions, event: DecisionIssued) -> AcceptanceDecisions:
    if state.of(event.decision.protocol_hash) is not None:
        raise DecisionLogError()
    return replace(state, decisions=(*state.decisions, event.decision), version=state.version + 1)


def fold(log: Iterable[DecisionIssued]) -> AcceptanceDecisions:
    state = AcceptanceDecisions()
    for event in log:
        state = evolve(state, event)
    return state


def reproduces(decision: Decision, protocol: ProtocolState, snapshot: Snapshot, analysis: AnalysisFn) -> bool:
    """OUT-I5 (b): recomputing from the decision's three references gives the decision's result."""
    if protocol.locked_hash != decision.protocol_hash or snapshot.hash != decision.snapshot_hash or not snapshot.verify():
        return False
    again = run_analysis(analysis, snapshot, protocol.content)
    return (again.digest == decision.analysis_digest and _numbers(again.observations) == decision.numbers
            and evaluate(protocol.content, again.observations) == decision.outcome)
