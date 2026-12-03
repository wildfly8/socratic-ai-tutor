"""Fakes of the outcomes context's neighbours, for the application-level tests. Synthetic data only.

`FakeTutoring` is `001-tutoring` as far as `008` needs it, and `ReferenceAssembler` is the *contract* that `001`'s real lesson assembler must honour
(OUT-P1 S1, S2): it reads the held-out set from `HeldOutService` inside the lesson's start transaction (the child's lock taken shared), plans
only words outside it, freezes it into the session as `heldOut`, and its concealment never lets a held-out word be said. `tests/contract/outcomes`
runs the same checks against any assembler, so `001`'s will pass through them when it exists.

The other fakes are the ports of `application/ports.py`: the child gate, `001`'s session index and `EndSession`, the matcher, `003`'s assessment
assets and published items, the neighbours' facts and the cost exports, and a reference analysis that is a seeded bootstrap (what the pinned
analysis is, in miniature) for the decision's tests.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from fractions import Fraction

from socratic_ai_tutor.curriculum.contracts import AssessmentAssets, Asset, ItemRef, Pronunciation, PublishedItem, Source
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.outcomes.application.held_out import HeldOutService
from socratic_ai_tutor.outcomes.application.ports import (
    CostExports,
    EndResult,
    OutcomesTransaction,
    OutcomesUnitOfWork,
)
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.decision import AnalysisInput, AnalysisOutput, Observation
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.rows import CostRow, IncidentRow, LessonRow, ReviewRow
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.lexicon import LeakSpec

# --- the child gate ---------------------------------------------------------------------------------------------------------


class FakeGate:
    """`004`'s child gate as a table: consent granted with the core and research scopes unless a test changes it."""

    def __init__(self) -> None:
        self.tokens: dict[str, GateToken] = {}
        self.reads = 0

    def set(self, child_id: str, *, granted: bool = True, scopes: frozenset[str] = frozenset({"core", "research"}), epoch: int = 1) -> None:
        self.tokens[child_id] = GateToken(granted, scopes, epoch, child_id=child_id)

    async def token(self, child_id: str) -> GateToken:
        self.reads += 1
        return self.tokens.get(child_id, GateToken(True, frozenset({"core", "research"}), 1, child_id=child_id))


# --- 001: the lessons --------------------------------------------------------------------------------------------------------


@dataclass
class Lesson:
    child_id: str
    fact: SessionFact
    planned: tuple[str, ...]  # item ids of the plan
    said: list[str] = field(default_factory=list)  # every word the tutor said in this lesson
    held_out: frozenset[str] = frozenset()  # the `heldOut` frozen into the session (item ids)


class FakeTutoring:
    """The lessons of every child, a session index and `EndSession`. A lesson is open until it is closed or ended."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.lessons: dict[str, Lesson] = {}
        self.fail_ending: set[str] = set()  # session ids whose `EndSession` fails with a typed failure
        self.ended_by_protocol: list[str] = []
        self._next = 0

    def new_id(self) -> str:
        self._next += 1
        return f"lesson-{self._next}"

    # the session index (LessonIndex)
    async def sessions(self, tx: OutcomesTransaction, child_id: str, since: datetime) -> Sequence[SessionFact]:
        assert tx is not None and hasattr(tx, "read"), "`001`'s session index is read in the caller's transaction (OUT-I4 S3)"
        return tuple(lesson.fact for lesson in self.lessons.values() if lesson.child_id == child_id
                     and (lesson.fact.closed_at is None or lesson.fact.closed_at >= since))

    # EndSession(ProtocolWindow) (LessonControl)
    async def end_session(self, session_id: str) -> EndResult:
        lesson = self.lessons.get(session_id)
        if lesson is None or session_id in self.fail_ending:
            return EndResult.FAILED
        if lesson.fact.closed_at is not None:
            return EndResult.ALREADY_CLOSED
        self.close(session_id)
        self.ended_by_protocol.append(session_id)
        return EndResult.ENDED

    def close(self, session_id: str) -> None:
        lesson = self.lessons[session_id]
        if lesson.fact.closed_at is None:
            lesson.fact = SessionFact(session_id, lesson.fact.words, lesson.fact.concealed, lesson.fact.started_at, self._clock.now())

    def open_lessons(self, child_id: str) -> list[Lesson]:
        return [lesson for lesson in self.lessons.values() if lesson.child_id == child_id and lesson.fact.closed_at is None]


class ReferenceAssembler:
    """The part of `001`'s lesson start that `008` depends on: read `heldOut` in the start transaction, plan outside it, freeze it, conceal it."""

    def __init__(self, uow: OutcomesUnitOfWork, held_out: HeldOutService, tutoring: FakeTutoring, clock: Clock) -> None:
        self._uow, self._held_out, self._tutoring, self._clock = uow, held_out, tutoring, clock

    async def start(self, child_id: str, candidates: Sequence[str]) -> Lesson:
        async with self._uow.begin() as tx:
            held = frozenset(ref.item_id for ref in await self._held_out.held_out_in(tx, child_id))  # in the start transaction
            plan = tuple(word for word in candidates if word not in held)
            session_id = self._tutoring.new_id()
            fact = SessionFact(session_id, frozenset(plan), held, self._clock.now())
            lesson = Lesson(child_id, fact, plan, held_out=held)
            self._tutoring.lessons[session_id] = lesson  # committed with the transaction below
        return lesson

    def say(self, lesson: Lesson, utterance: str, words: Sequence[str]) -> bool:
        """The tutor says `utterance`, which contains `words` (item ids): concealment lets it through unless it holds a held-out word."""
        if any(word in lesson.held_out for word in words):
            return False
        lesson.said.extend(words)
        return True


# --- 003: assessment assets and published items -------------------------------------------------------------------------------


SOURCE = Source("in-house", "synthetic-test-licence")


def picture(asset_id: str, usage: str = "assessment") -> Asset:
    return Asset(asset_id, "picture", usage, "en", SOURCE, f"media://{asset_id}", f"hash-{asset_id}")


def lexeme_of(item_id: str) -> str:
    return f"lexeme{item_id.replace('-', '')}"


def published_item(item_id: str, version: int = 1, word_set: str = "A") -> PublishedItem:
    return PublishedItem(
        ItemRef(item_id, version), LeakSpec(lexeme_of(item_id)), "an explanation", ("an example",), ("a seed",), ("hint 1", "hint 2", "hint 3"),
        Pronunciation((lexeme_of(item_id),), (), 0.5, 0.7), None, {}, (5, 5), "A1", word_set)


class FakeAssets:
    """`003`'s `AssessmentPort` and the part of `CurriculumPort` that gives published items."""

    def __init__(self, a: Sequence[tuple[str, int]], b: Sequence[tuple[str, int]], *, sets_per_word: int = 2) -> None:
        self.by_set = {"A": list(a), "B": list(b)}
        self.sets_per_word = sets_per_word
        self.usage = "assessment"
        self.describe = True
        self.version_shift = 0
        self.newer_versions = 0  # how many later published versions of every item `003` also returns (its reader gives one entry per item version)

    def assessment_assets(self, word_set: str) -> list[AssessmentAssets]:
        entries = []
        for item_id, version in self.by_set[word_set]:
            for later in range(self.newer_versions + 1):  # the pinned version first, then the versions published after it
                shown = version + self.version_shift + later
                for n in range(self.sets_per_word):
                    stem = f"{item_id}-s{n}" if later == 0 else f"{item_id}-v{shown}-s{n}"
                    choices = tuple(picture(f"{stem}-p{k}", self.usage) for k in range(4))
                    prompt = f"What do we call it when someone shows the quality of {item_id}? Describe {n}." if self.describe and n == 0 else None
                    entries.append(AssessmentAssets(ItemRef(item_id, shown), word_set, choices, choices[1].asset_id, prompt))
        return entries

    def items(self, refs: Sequence[ItemRef]) -> list[PublishedItem]:
        return [published_item(ref.item_id, ref.version) for ref in refs]


class FakeMatcher:
    """`001`'s deterministic matcher, in miniature: the word itself is correct, a word that contains it is doubtful, anything else is wrong."""

    def grade(self, transcript: RedactedText, item: A.Item) -> A.Grade:
        said = transcript.reveal().lower()
        target = item.leak_spec.lexeme if item.leak_spec else ""
        if said == target:
            return A.Grade.CORRECT
        return A.Grade.DOUBTFUL if target and target in said else A.Grade.INCORRECT


# --- the neighbours' facts and the cost exports --------------------------------------------------------------------------------


class FakeFacts:
    """`ExternalFacts`: rows keyed by child id that the fake maps to participant keys the way the real adapter must."""

    def __init__(self) -> None:
        self.lesson_rows: dict[str, list[LessonRow]] = {}  # by child id, with a placeholder participant key
        self.latency_samples: dict[str, list[int]] = {}
        self.incident_rows: dict[str, list[IncidentRow]] = {}
        self.review_rows: list[ReviewRow] = []

    async def lessons(self, participants: dict[str, str]) -> tuple[LessonRow, ...]:
        return tuple(LessonRow(**{**row.__dict__, "participant_key": participants[child]})
                     for child, rows in sorted(self.lesson_rows.items()) if child in participants for row in rows)

    async def latencies_ms(self, participants: dict[str, str]) -> tuple[int, ...]:
        return tuple(ms for child, samples in sorted(self.latency_samples.items()) if child in participants for ms in samples)

    async def incidents(self, participants: dict[str, str]) -> tuple[IncidentRow, ...]:
        return tuple(row for child, rows in sorted(self.incident_rows.items()) if child in participants for row in rows)

    async def reviews(self) -> tuple[ReviewRow, ...]:
        return tuple(self.review_rows)


def lesson_row(end_kind="completed", *, day: date = date(2027, 1, 19), **changes) -> LessonRow:
    from socratic_ai_tutor.outcomes.domain.rows import EndKind

    base = dict(participant_key="placeholder", local_day=day, end_kind=EndKind(end_kind), child_initiated=True, paused=False,
                resumed_within_7_days=False, resumes=0, resume_mismatches=0, guardian_help=False, invariants_ok=True)
    return LessonRow(**{**base, **changes})


class FakeCosts(CostExports):
    def __init__(self, lines: Sequence[CostRow] = ()) -> None:
        self.rows = list(lines)

    async def lines(self, start: date, end: date) -> tuple[CostRow, ...]:
        return tuple(row for row in self.rows if start <= row.local_day <= end)


# --- the analysis --------------------------------------------------------------------------------------------------------------


class ReferenceAnalysis:
    """A pure function of the snapshot and a seed, in miniature: the mean over children of (delayed - pre) on taught words minus the same on
    held-out words, in points, with a seeded bootstrap over children. It reads nothing but its request."""

    digest = "reference-analysis-v1"

    def __init__(self) -> None:
        self.calls = 0

    def run(self, request: AnalysisInput) -> AnalysisOutput:
        self.calls += 1
        rows = [r for r in request.snapshot.tables.assessments if r.item_type == "receptive"]
        completers = sorted({e.participant_key for e in request.snapshot.tables.enrollments if e.status == "completed"})
        diffs = []

        def accuracy(key: str, test: str, condition: str) -> Fraction | None:
            mine = [r for r in rows if r.participant_key == key and r.test == test and r.condition == condition]
            return Fraction(sum(r.correct for r in mine), len(mine)) if mine else None

        for key in completers:
            cells = [accuracy(key, "delayed", "taught"), accuracy(key, "pre", "taught"), accuracy(key, "delayed", "held_out"),
                     accuracy(key, "pre", "held_out")]
            if all(cell is not None for cell in cells):
                diffs.append((cells[0] - cells[1]) - (cells[2] - cells[3]))  # type: ignore[operator]
        if not diffs:
            return AnalysisOutput(self.digest, {"SC-OUT-4": Observation(None)})
        generator = random.Random(request.seed)  # fixed by the protocol and the snapshot, never by the clock
        means = sorted(sum(diffs[generator.randrange(len(diffs))] for _ in diffs) / len(diffs) for _ in range(request.content.analysis.draws))
        low, high = means[len(means) * 25 // 1000], means[len(means) - 1 - len(means) * 25 // 1000]
        return AnalysisOutput(self.digest, {"SC-OUT-4": Observation(100 * sum(diffs) / len(diffs), 100 * low, 100 * high)})


class UnseededAnalysis(ReferenceAnalysis):
    """The counterexample: a bootstrap whose seed does not come from the request."""

    def run(self, request: AnalysisInput) -> AnalysisOutput:
        import time
        from dataclasses import replace

        return super().run(replace(request, seed=time.time_ns()))
