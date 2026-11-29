"""The fold F of one word: the state, the Leitner box and the review schedule are a pure function of the learner's
evidence for that word in canonical order (specs/002-learner-progress LRN-D1 to LRN-D3, invariants LRN-I1 to LRN-I3).

`step` is one step of F; `fold` is F over a set of records. The aggregate takes the incremental path (`step`) only for a
record later than everything stored and recomputes (`fold`) otherwise, so any arrival order gives the same snapshot.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import Enum

from .evidence import Evidence, EvidenceKey, Kind, Outcome

BOX_INTERVAL_DAYS = (0, 1, 2, 4, 7)  # the review interval of Leitner boxes 1 to 5 (LRN-D3)
MAX_BOX = len(BOX_INTERVAL_DAYS)


class WordState(Enum):
    UNSEEN = "Unseen"
    INTRODUCED = "Introduced"
    PRACTICING = "Practicing"
    MASTERED = "Mastered"


class LastRecall(Enum):
    INDEPENDENT = "Independent"
    SUPPORTED = "Supported"
    FAILED = "Failed"


@dataclass(frozen=True)
class WordSnapshot:
    """σ(w): the word's snapshot. An unseen word has no box, no schedule and no history."""

    state: WordState = WordState.UNSEEN
    box: int | None = None
    last_at: datetime | None = None
    next_at: datetime | None = None
    indep_sessions: frozenset[str] = frozenset()  # sessions of the independent recalls folded so far
    indep_days: frozenset[date] = frozenset()  # local days of the independent recalls folded so far
    last_recall: LastRecall | None = None  # the latest verified recall; an unverified one does not change it
    last_key: EvidenceKey | None = None  # the largest key folded so far (LRN-I1 S2)
    last_version: int | None = None  # the item version of the last record folded: only due reviews read it


UNSEEN = WordSnapshot()


def step(word: WordSnapshot, e: Evidence) -> WordSnapshot:
    """One step of F: fold the record `e`, which must come after every record already in `word`."""
    if word.state is WordState.UNSEEN:  # a recall of an unseen word is first an introduction
        word = replace(word, state=WordState.INTRODUCED, box=1)
    if e.kind is Kind.RECALL:
        word = _recall(word, e)
    interval = timedelta(days=BOX_INTERVAL_DAYS[word.box - 1])
    return replace(word, last_at=e.occurred_at, next_at=e.occurred_at + interval, last_key=e.key,
                   last_version=e.item_version)


def _recall(word: WordSnapshot, e: Evidence) -> WordSnapshot:
    if e.outcome is Outcome.INDEPENDENT:
        sessions, days = word.indep_sessions | {e.session_id}, word.indep_days | {e.local_day}
        mastered = len(sessions) >= 2 and len(days) >= 2  # LRN-D2: two sessions on two days
        return replace(word, indep_sessions=sessions, indep_days=days, box=min(word.box + 1, MAX_BOX),
                       last_recall=LastRecall.INDEPENDENT,
                       state=WordState.MASTERED if mastered else WordState.PRACTICING)
    if e.outcome is Outcome.SUPPORTED:
        return replace(word, last_recall=LastRecall.SUPPORTED, state=_without_mastery(word))
    if e.outcome is Outcome.FAILED:
        return replace(word, last_recall=LastRecall.FAILED, box=1, state=_without_mastery(word))
    return word  # unverified: not good enough evidence to promote or to demote (LRN-D2)


def _without_mastery(word: WordSnapshot) -> WordState:
    return WordState.PRACTICING if word.indep_sessions else WordState.INTRODUCED


def fold(evidence: Iterable[Evidence]) -> WordSnapshot:
    """F(E_w): the records in canonical order, `(occurredAt, eventId)`, whatever order they are given in."""
    word = UNSEEN
    for e in sorted(evidence, key=lambda record: record.key):
        word = step(word, e)
    return word
