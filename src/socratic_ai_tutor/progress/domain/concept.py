"""The fold F of one concept: the state, the Leitner box and the review schedule are a pure function of the learner's evidence for
that concept in canonical order (specs/002-learner-progress LRN-D1 to LRN-D3, LRN-D14, LRN-D15; invariants LRN-I1 to LRN-I3).

`step` is one step of F; `fold` is F over a set of records. The aggregate takes the incremental path (`step`) only for a record
later than everything stored and recomputes (`fold`) otherwise, so any arrival order gives the same snapshot. The confidence of a
concept is derived from its snapshot, never stored (LRN-D15).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import Enum

from .evidence import Evidence, EvidenceKey, Outcome

BOX_INTERVAL_DAYS = (0, 1, 2, 4, 7)  # the review interval of Leitner boxes 1 to 5 (LRN-D3, provisional: LRN-Q1)
MAX_BOX = len(BOX_INTERVAL_DAYS)


class ConceptState(Enum):
    UNSEEN = "Unseen"
    MET = "Met"
    PRACTICING = "Practicing"
    UNDERSTOOD = "Understood"


class Articulation(Enum):
    INDEPENDENT = "Independent"
    SUPPORTED = "Supported"
    EXPLAINED = "Explained"


class Confidence(Enum):
    NONE = "none"
    LOW = "low"
    HIGH = "high"


@dataclass(frozen=True)
class ConceptSnapshot:
    """σ(c): the concept's snapshot. An unseen concept has no box, no schedule and no history."""

    state: ConceptState = ConceptState.UNSEEN
    box: int | None = None
    last_at: datetime | None = None
    next_at: datetime | None = None
    indep_sessions: frozenset[str] = frozenset()  # sessions of the independent records folded so far
    indep_days: frozenset[date] = frozenset()  # local days of the independent records folded so far
    last_articulation: Articulation | None = None  # the latest verified record; an unverified one does not change it
    last_key: EvidenceKey | None = None  # the largest key folded so far (LRN-I1 S2)
    last_inquiry: tuple[str, int] | None = None  # the inquiry id and version of the last record folded: only the progress view reads it


UNSEEN = ConceptSnapshot()


def step(concept: ConceptSnapshot, e: Evidence) -> ConceptSnapshot:
    """One step of F: fold the record `e`, which must come after every record already in `concept`."""
    if concept.state is ConceptState.UNSEEN:  # every step first: the first evidence of a concept is its meeting
        concept = replace(concept, state=ConceptState.MET, box=1)
    concept = _outcome(concept, e)
    interval = timedelta(days=BOX_INTERVAL_DAYS[_box(concept) - 1])
    return replace(concept, last_at=e.occurred_at, next_at=e.occurred_at + interval, last_key=e.key,
                   last_inquiry=(e.inquiry_id, e.inquiry_version))


def _outcome(concept: ConceptSnapshot, e: Evidence) -> ConceptSnapshot:
    if e.outcome is Outcome.INDEPENDENT:
        sessions, days = concept.indep_sessions | {e.session_id}, concept.indep_days | {e.local_day}
        understood = len(sessions) >= 2 and len(days) >= 2  # LRN-D2: two sessions on two days
        return replace(concept, indep_sessions=sessions, indep_days=days, box=min(_box(concept) + 1, MAX_BOX),
                       last_articulation=Articulation.INDEPENDENT,
                       state=ConceptState.UNDERSTOOD if understood else ConceptState.PRACTICING)
    if e.outcome is Outcome.SUPPORTED:
        return replace(concept, last_articulation=Articulation.SUPPORTED, state=_without_understanding(concept))
    if e.outcome is Outcome.EXPLAINED:
        return replace(concept, last_articulation=Articulation.EXPLAINED, box=1, state=_without_understanding(concept))
    return concept  # unverified: not good enough evidence to promote or to demote (LRN-D2)


def _box(concept: ConceptSnapshot) -> int:
    """The Leitner box of a concept that has been met: the first step of `F` gives every seen concept one."""
    if concept.box is None:
        raise ValueError("a concept that has been met has a box")
    return concept.box


def _without_understanding(concept: ConceptSnapshot) -> ConceptState:
    return ConceptState.PRACTICING if concept.indep_sessions else ConceptState.MET


def confidence(concept: ConceptSnapshot) -> Confidence:
    """`high` exactly when the latest verified articulation is independent, `none` for an unseen concept, else `low` (LRN-D15)."""
    if concept.state is ConceptState.UNSEEN:
        return Confidence.NONE
    return Confidence.HIGH if concept.last_articulation is Articulation.INDEPENDENT else Confidence.LOW


def fold(evidence: Iterable[Evidence]) -> ConceptSnapshot:
    """F(E_c): the records in canonical order, `(occurredAt, eventId, concept)`, whatever order they are given in."""
    concept = UNSEEN
    for e in sorted(evidence, key=lambda record: record.key):
        concept = step(concept, e)
    return concept
