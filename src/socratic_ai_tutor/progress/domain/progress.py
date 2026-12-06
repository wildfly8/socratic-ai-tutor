"""`LearnerProgress`: the aggregate of one learner's evidence, concept states and reports (specs/002-learner-progress
invariants.md "The model"; LRN-I1 to LRN-I4).

State: `evidence` (the set `E`, by `(event id, concept)`), `sessions` (the session facts of `Life`, by event id), the concept
snapshots `concepts` (σ, one per concept with evidence) and the reports rendered so far. Every applied fact gets the next
`version` (1, 2, 3 ... without gaps), which is how a report's cut-off names the evidence it was rendered from even when evidence
arrives out of order (the model's "highest applied evidence key" cannot: a late record with a smaller key would change what "up
to the cut-off" means; specs/002-learner-progress LRN-D8). The records of one event are applied one after the other, each its own
version; applying them together or not at all is the transaction's job (A5, `application/consumer.py`).

Every method returns the next state; nothing here reads a clock, draws an id or does I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum
from types import MappingProxyType
from typing import TypeVar

from socratic_ai_tutor.shared.ids import require_id

from .concept import UNSEEN, ConceptSnapshot, fold, step
from .evidence import Evidence, SessionFact
from .report import ProgressReport, ReportPeriod, build_report


class ApplyResult(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"  # the same record was applied before: nothing changed
    CONFLICT = "conflict"  # the same event and concept with other content: the first record stands, nothing changed


@dataclass(frozen=True)
class AppliedEvidence:
    evidence: Evidence
    seq: int  # the learner's version when it was applied


@dataclass(frozen=True)
class AppliedSession:
    fact: SessionFact
    seq: int


@dataclass(frozen=True)
class DueConcept:
    concept_id: str
    next_at: datetime


_Key = TypeVar("_Key")
_Value = TypeVar("_Value")


def _frozen(mapping: Mapping[_Key, _Value]) -> Mapping[_Key, _Value]:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class LearnerProgress:
    learner_id: str
    version: int = 0
    evidence: Mapping[tuple[str, str], AppliedEvidence] = field(default_factory=dict)
    sessions: Mapping[str, AppliedSession] = field(default_factory=dict)
    concepts: Mapping[str, ConceptSnapshot] = field(default_factory=dict)
    reports: tuple[ProgressReport, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        for name in ("evidence", "sessions", "concepts"):
            object.__setattr__(self, name, _frozen(getattr(self, name)))

    # --- ApplyEvidence (LRN-I1) --------------------------------------------------------------------------------------

    def concept(self, concept_id: str) -> ConceptSnapshot:
        return self.concepts.get(concept_id, UNSEEN)

    def apply_evidence(self, e: Evidence) -> tuple[LearnerProgress, ApplyResult]:
        known = self.evidence.get(e.identity)
        if known is not None:
            return self, ApplyResult.DUPLICATE if known.evidence == e else ApplyResult.CONFLICT
        concept = self.concept(e.concept_id)
        if concept.last_key is None or e.key > concept.last_key:
            snapshot = step(concept, e)  # later than everything stored: one step of F (LRN-D1)
        else:
            snapshot = fold([a.evidence for a in self.evidence.values() if a.evidence.concept_id == e.concept_id] + [e])
        version = self.version + 1
        return replace(self, version=version, evidence={**self.evidence, e.identity: AppliedEvidence(e, version)},
                       concepts={**self.concepts, e.concept_id: snapshot}), ApplyResult.APPLIED

    def apply_session(self, fact: SessionFact) -> tuple[LearnerProgress, ApplyResult]:
        known = self.sessions.get(fact.event_id)
        if known is not None:
            return self, ApplyResult.DUPLICATE if known.fact == fact else ApplyResult.CONFLICT
        version = self.version + 1
        return replace(self, version=version, sessions={**self.sessions, fact.event_id: AppliedSession(fact, version)}), \
            ApplyResult.APPLIED

    def resolved_claims(self) -> Mapping[str, frozenset[str]]:
        """The claims the learner has evidence for, whatever the outcome, by inquiry id: the distinct pairs of inquiry and claim in `E`
        (FR-LRN-4; the versions of an inquiry resolve into one set)."""
        resolved: dict[str, set[str]] = {}
        for applied in self.evidence.values():
            resolved.setdefault(applied.evidence.inquiry_id, set()).add(applied.evidence.claim_id)
        return {inquiry: frozenset(claims) for inquiry, claims in resolved.items()}

    # --- snapshots, rehydration, purge (O4) ---------------------------------------------------------------------------

    @classmethod
    def rehydrate(cls, learner_id: str, evidence: Iterable[AppliedEvidence], sessions: Iterable[AppliedSession],
                  reports: Iterable[ProgressReport] = ()) -> LearnerProgress:
        """The state that the stored records stand for: the concept snapshots are recomputed, never trusted (LRN-I1, O4)."""
        stored_evidence, stored_sessions = list(evidence), list(sessions)
        versions = sorted([a.seq for a in stored_evidence] + [a.seq for a in stored_sessions])
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError("the stored versions are not 1 to n without gaps or repeats")
        by_key = {a.evidence.identity: a for a in stored_evidence}
        by_session = {a.fact.event_id: a for a in stored_sessions}
        if len(by_key) != len(stored_evidence):
            raise ValueError("the stored records repeat an event and a concept")
        if len(by_session) != len(stored_sessions):
            raise ValueError("the stored records repeat a session fact")
        grouped: dict[str, list[Evidence]] = {}
        for a in stored_evidence:
            grouped.setdefault(a.evidence.concept_id, []).append(a.evidence)
        concepts = {concept: fold(group) for concept, group in grouped.items()}
        return cls(learner_id, len(versions), by_key, by_session, concepts, tuple(reports))

    def as_of(self, version: int) -> LearnerProgress:
        """What the learner's progress was when it had reached `version`; reports are not part of a snapshot."""
        if isinstance(version, bool) or not isinstance(version, int) or not 0 <= version <= self.version:
            raise ValueError("as_of is a version this learner has reached")
        return self.rehydrate(self.learner_id,
                              (a for a in self.evidence.values() if a.seq <= version),
                              (a for a in self.sessions.values() if a.seq <= version))

    def purge(self) -> LearnerProgress:
        """Deletion: the evidence, the session facts, the concept snapshots and every report go (FR-LRN-5)."""
        return LearnerProgress(self.learner_id)

    # --- reports (LRN-I4) -----------------------------------------------------------------------------------------------

    def render_report(self, period: ReportPeriod | None = None, as_of: int | None = None
                      ) -> tuple[LearnerProgress, ProgressReport]:
        """Render and keep a report of this snapshot, or of the one at `as_of` (the audit re-renders old cut-offs).

        A report is a pure function of one snapshot; rendering the same cut-off and period again stores nothing new.
        """
        snapshot = self if as_of is None else self.as_of(as_of)
        report = build_report(snapshot.learner_id, snapshot.version, [a.evidence for a in snapshot.evidence.values()],
                              snapshot.concepts, [a.fact for a in snapshot.sessions.values()], period)
        if report in self.reports:
            return self, report
        return replace(self, reports=(*self.reports, report)), report

    # --- due reviews (FR-LRN-4) -------------------------------------------------------------------------------------------

    def due(self, now: datetime, limit: int) -> tuple[DueConcept, ...]:
        """The concepts whose next review time has come, most overdue first (ties by concept), at most `limit`."""
        if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
            raise ValueError("now is a UTC time")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("limit is a non-negative integer")
        due = sorted((c.next_at, concept) for concept, c in self.concepts.items() if c.next_at is not None and c.next_at <= now)
        return tuple(DueConcept(concept, next_at) for next_at, concept in due[:limit])
