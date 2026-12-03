"""`LearnerProgress`: the aggregate of one learner's evidence, word states and guardian reports (specs/002-learner-progress
invariants.md "The model"; LRN-I1 to LRN-I4).

State: `evidence` (the set `E`, by event id), `lessons` (the lesson facts of `Life`, by event id), the word snapshots
`words` (σ, one per item with evidence) and the reports rendered so far. Every applied fact gets the next `version`
(1, 2, 3 ... without gaps), which is how a report's cut-off names the evidence it was rendered from even when evidence
arrives out of order (the model's "highest applied evidence key" cannot: a late record with a smaller key would change what
"up to the cut-off" means; specs/002-learner-progress LRN-D8).

Every method returns the next state; nothing here reads a clock, draws an id or does I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum
from types import MappingProxyType

from socratic_ai_tutor.shared.ids import require_id

from .evidence import Evidence, LessonFact
from .report import GuardianReport, ReportPeriod, build_report
from .word import UNSEEN, WordSnapshot, fold, step


class ApplyResult(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"  # the same record was applied before: nothing changed
    CONFLICT = "conflict"  # the same event id with other content: the first record stands, nothing changed


@dataclass(frozen=True)
class AppliedEvidence:
    evidence: Evidence
    seq: int  # the learner's version when it was applied


@dataclass(frozen=True)
class AppliedLesson:
    fact: LessonFact
    seq: int


@dataclass(frozen=True)
class DueWord:
    item_id: str
    item_version: int  # the version of the item the child last met
    next_at: datetime


def _frozen(mapping: Mapping) -> Mapping:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class LearnerProgress:
    learner_id: str
    version: int = 0
    evidence: Mapping[str, AppliedEvidence] = field(default_factory=dict)
    lessons: Mapping[str, AppliedLesson] = field(default_factory=dict)
    words: Mapping[str, WordSnapshot] = field(default_factory=dict)
    reports: tuple[GuardianReport, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        for name in ("evidence", "lessons", "words"):
            object.__setattr__(self, name, _frozen(getattr(self, name)))

    # --- ApplyEvidence (LRN-I1) --------------------------------------------------------------------------------------

    def word(self, item_id: str) -> WordSnapshot:
        return self.words.get(item_id, UNSEEN)

    def apply_evidence(self, e: Evidence) -> tuple[LearnerProgress, ApplyResult]:
        known = self.evidence.get(e.event_id)
        if known is not None:
            return self, ApplyResult.DUPLICATE if known.evidence == e else ApplyResult.CONFLICT
        word = self.word(e.item_id)
        if word.last_key is None or e.key > word.last_key:
            snapshot = step(word, e)  # later than everything stored: one step of F (LRN-D1)
        else:
            snapshot = fold([a.evidence for a in self.evidence.values() if a.evidence.item_id == e.item_id] + [e])
        version = self.version + 1
        return replace(self, version=version, evidence={**self.evidence, e.event_id: AppliedEvidence(e, version)},
                       words={**self.words, e.item_id: snapshot}), ApplyResult.APPLIED

    def apply_lesson(self, fact: LessonFact) -> tuple[LearnerProgress, ApplyResult]:
        known = self.lessons.get(fact.event_id)
        if known is not None:
            return self, ApplyResult.DUPLICATE if known.fact == fact else ApplyResult.CONFLICT
        version = self.version + 1
        return replace(self, version=version, lessons={**self.lessons, fact.event_id: AppliedLesson(fact, version)}), \
            ApplyResult.APPLIED

    # --- snapshots, rehydration, purge (O4) ---------------------------------------------------------------------------

    @classmethod
    def rehydrate(cls, learner_id: str, evidence: Iterable[AppliedEvidence], lessons: Iterable[AppliedLesson],
                  reports: Iterable[GuardianReport] = ()) -> LearnerProgress:
        """The state that the stored records stand for: the word snapshots are recomputed, never trusted (LRN-I1, O4)."""
        stored_evidence, stored_lessons = list(evidence), list(lessons)
        versions = sorted([a.seq for a in stored_evidence] + [a.seq for a in stored_lessons])
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError("the stored versions are not 1 to n without gaps or repeats")
        by_event = {a.evidence.event_id: a for a in stored_evidence}
        by_lesson = {a.fact.event_id: a for a in stored_lessons}
        if len(by_event) != len(stored_evidence) or len(by_lesson) != len(stored_lessons):
            raise ValueError("the stored records repeat an event id")
        items = {a.evidence.item_id for a in stored_evidence}
        words = {item: fold([a.evidence for a in stored_evidence if a.evidence.item_id == item]) for item in items}
        return cls(learner_id, len(versions), by_event, by_lesson, words, tuple(reports))

    def as_of(self, version: int) -> LearnerProgress:
        """What the learner's progress was when it had reached `version`; reports are not part of a snapshot."""
        if isinstance(version, bool) or not isinstance(version, int) or not 0 <= version <= self.version:
            raise ValueError("as_of is a version this learner has reached")
        return self.rehydrate(self.learner_id,
                              (a for a in self.evidence.values() if a.seq <= version),
                              (a for a in self.lessons.values() if a.seq <= version))

    def purge(self) -> LearnerProgress:
        """Deletion: the evidence, the lesson facts, the word snapshots and every report go (FR-LRN-5)."""
        return LearnerProgress(self.learner_id)

    # --- reports (LRN-I4) -----------------------------------------------------------------------------------------------

    def render_report(self, period: ReportPeriod | None = None, as_of: int | None = None
                      ) -> tuple[LearnerProgress, GuardianReport]:
        """Render and keep a report of this snapshot, or of the one at `as_of` (the audit re-renders old cut-offs).

        A report is a pure function of one snapshot; rendering the same cut-off and period again stores nothing new.
        """
        snapshot = self if as_of is None else self.as_of(as_of)
        report = build_report(snapshot.learner_id, snapshot.version, [a.evidence for a in snapshot.evidence.values()],
                              snapshot.words, [a.fact for a in snapshot.lessons.values()], period)
        if report in self.reports:
            return self, report
        return replace(self, reports=self.reports + (report,)), report

    # --- due reviews (FR-LRN-4) -------------------------------------------------------------------------------------------

    def due(self, now: datetime, limit: int) -> tuple[DueWord, ...]:
        """The words whose next review time has come, most overdue first (ties by item), at most `limit`."""
        if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
            raise ValueError("now is a UTC time")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("limit is a non-negative integer")
        due = sorted((word.next_at, item, word.last_version) for item, word in self.words.items() if word.next_at <= now)
        return tuple(DueWord(item, version, next_at) for next_at, item, version in due[:limit])
