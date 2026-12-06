"""Fakes of the outcomes context's neighbours, for the application-level tests. Synthetic data only.

`FakeTutoring` is `001-tutoring` as far as `008` needs it, and `ReferenceAssembler` is the *contract* that `001`'s real session assembler must
honour (OUT-P1 S1, S2): it reads the held-out set from `HeldOutService` inside the session's start transaction (the learner's lock taken
shared), plans only claims outside it, freezes it into the session as `heldOut`, and its concealment never lets a held-out claim be stated.
`tests/contract/outcomes` runs the same checks against any assembler, so `001`'s will pass through them when it exists.

The other fakes are the ports of `application/ports.py`: the learner gate, `001`'s session index and `EndSession`, `003`'s assessment
questions and published inquiries, the neighbours' facts and the cost exports, and a reference analysis that is a seeded bootstrap (what the
pinned analysis is, in miniature) for the decision's tests. The code still says `learner_id` where the learner's id is meant.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from fractions import Fraction

from socratic_ai_tutor.curriculum.contracts import (
    AssessmentOption,
    AssessmentQuestion,
    InquiryRef,
    PublishedInquiry,
    RubricElement,
    TermSpec,
    UnknownInquiry,
)
from socratic_ai_tutor.curriculum.contracts.fakes import fallback, synthetic_inquiry
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.outcomes.application.held_out import HeldOutService
from socratic_ai_tutor.outcomes.application.ports import (
    CostExports,
    EndResult,
    LessonFact,
    OutcomesTransaction,
    OutcomesUnitOfWork,
)
from socratic_ai_tutor.outcomes.application.refs import claim_key, inquiry_pin, inquiry_ref
from socratic_ai_tutor.outcomes.domain.claims import AssessedClaim, ClaimKey, ClaimPin
from socratic_ai_tutor.outcomes.domain.decision import AnalysisInput, AnalysisOutput, Observation
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.protocol import ProtocolContent
from socratic_ai_tutor.outcomes.domain.rows import CostRow, EndKind, IncidentRow, ReviewRow
from socratic_ai_tutor.shared.clock import Clock

# --- the learner gate ---------------------------------------------------------------------------------------------------------


class FakeGate:
    """`004`'s learner gate as a table: consent granted with the core and research scopes and the declared band `adult`, unless a test
    changes it."""

    def __init__(self) -> None:
        self.tokens: dict[str, GateToken] = {}
        self.reads = 0

    def set(self, learner_id: str, *, granted: bool = True, scopes: frozenset[str] = frozenset({"core", "research"}), epoch: int = 1,
            band: str = "adult") -> None:
        self.tokens[learner_id] = GateToken(granted, scopes, epoch, learner_id=learner_id, band=band)

    async def token(self, learner_id: str) -> GateToken:
        self.reads += 1
        return self.tokens.get(learner_id, GateToken(True, frozenset({"core", "research"}), 1, learner_id=learner_id, band="adult"))


# --- 001: the sessions -------------------------------------------------------------------------------------------------------


@dataclass
class Lesson:
    """One tutoring session of a learner as the fake keeps it (`001` calls it a session)."""

    learner_id: str
    fact: SessionFact
    planned: tuple[ClaimKey, ...]  # the claims of the plan
    said: list[ClaimKey] = field(default_factory=list)  # every claim the tutor stated in this session
    held_out: frozenset[ClaimKey] = frozenset()  # the `heldOut` frozen into the session


class FakeTutoring:
    """The sessions of every learner, a session index and `EndSession`. A session is open until it is closed or ended."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.lessons: dict[str, Lesson] = {}
        self.fail_ending: set[str] = set()  # session ids whose `EndSession` fails with a typed failure
        self.ended_by_protocol: list[str] = []
        self._next = 0

    def new_id(self) -> str:
        self._next += 1
        return f"session-{self._next}"

    # the session index (LessonIndex)
    async def sessions(self, tx: OutcomesTransaction, learner_id: str, since: datetime) -> Sequence[SessionFact]:
        assert tx is not None and hasattr(tx, "read"), "`001`'s session index is read in the caller's transaction (OUT-I4 S3)"
        return tuple(lesson.fact for lesson in self.lessons.values() if lesson.learner_id == learner_id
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
            lesson.fact = SessionFact(session_id, lesson.fact.claims, lesson.fact.concealed, lesson.fact.started_at, self._clock.now())

    def open_lessons(self, learner_id: str) -> list[Lesson]:
        return [lesson for lesson in self.lessons.values() if lesson.learner_id == learner_id and lesson.fact.closed_at is None]


class ReferenceAssembler:
    """The part of `001`'s session start that `008` depends on: read `heldOut` in the start transaction, plan outside it, freeze it, conceal it."""

    def __init__(self, uow: OutcomesUnitOfWork, held_out: HeldOutService, tutoring: FakeTutoring, clock: Clock) -> None:
        self._uow, self._held_out, self._tutoring, self._clock = uow, held_out, tutoring, clock

    async def start(self, learner_id: str, candidates: Sequence[ClaimKey]) -> Lesson:
        async with self._uow.begin() as tx:
            held = frozenset(claim_key(ref) for ref in await self._held_out.held_out_in(tx, learner_id))  # in the start transaction
            plan = tuple(claim for claim in candidates if claim not in held)
            session_id = self._tutoring.new_id()
            fact = SessionFact(session_id, frozenset(plan), held, self._clock.now())
            lesson = Lesson(learner_id, fact, plan, held_out=held)
            self._tutoring.lessons[session_id] = lesson  # committed with the transaction below
        return lesson

    def say(self, lesson: Lesson, utterance: str, claims: Sequence[ClaimKey]) -> bool:
        """The tutor says `utterance`, which states `claims`: concealment lets it through unless it states a held-out claim."""
        if any(claim in lesson.held_out for claim in claims):
            return False
        lesson.said.extend(claims)
        return True


# --- 003: assessment questions and published inquiries -----------------------------------------------------------------------


RUBRIC = (RubricElement("e1", "the first element", (TermSpec(("first element",)),)),
          RubricElement("e2", "the second element", (TermSpec(("second element",)),)))


class FakeAssets:
    """`003`'s `AssessmentPort` and the part of `CurriculumPort` that gives published inquiries, over the claims of a protocol: for each
    assessed claim `choices` `choice` questions (three options, the stem free of the claim's terms) and `explains` `explain` questions.

    The knobs make `003` misbehave: `drop` claims have no questions, `version_shift` returns questions of another version, `extra_claim`
    adds a question of a claim the protocol does not assess, `copy_lesson_question` words the first `choice` question of every claim as
    the first guiding question of its inquiry, `unpublished` inquiries are unknown to `inquiries`."""

    def __init__(self, content: ProtocolContent, *, choices: int = 2, explains: int = 1) -> None:
        self.claims = list(content.item_sets.assessed())
        self.pinned = {inquiry_ref(pin) for pin in content.item_sets.pinned()}  # `003`'s references of the inquiries the protocol pins
        self.choices, self.explains = choices, explains
        self.drop: set[ClaimKey] = set()
        self.version_shift = 0
        self.extra_claim = False
        self.copy_lesson_question = False
        self.unpublished: set[str] = set()
        self.reads = 0

    def _questions(self, shown: InquiryRef, claim: AssessedClaim) -> list[AssessmentQuestion]:
        term = claim.concealed[0]
        topic = f"{claim.ref.inquiry.inquiry_id} {claim.ref.claim_id}"
        out = []
        for k in range(self.choices):
            stem = f"Which of these statements about {topic} holds? ({k})"
            if self.copy_lesson_question and k == 0:
                stem = synthetic_inquiry(claim.ref.inquiry.inquiry_id, claim.ref.inquiry.version).questions[0].text.text
            options = tuple(AssessmentOption(f"o{j}", fallback(f"Option {j}: {term.forms[0]} as {topic}"), j == (k + 1) % 3) for j in range(3))
            out.append(AssessmentQuestion(shown, f"{claim.ref.claim_id}-c{k}", claim.ref.claim_id, (), "choice", fallback(stem), options,
                                          concealed=claim.concealed))
        for k in range(self.explains):
            out.append(AssessmentQuestion(shown, f"{claim.ref.claim_id}-e{k}", claim.ref.claim_id, (), "explain",
                                          fallback(f"In your own words, what is the idea of {topic}? ({k})"), rubric=RUBRIC,
                                          concealed=claim.concealed))
        return out

    def assessment_questions(self, refs: Sequence[InquiryRef]) -> list[AssessmentQuestion]:
        self.reads += 1
        found: list[AssessmentQuestion] = []
        for ref in refs:
            if ref not in self.pinned or ref.inquiry_id in self.unpublished:
                continue
            shown = replace(ref, version=ref.version + self.version_shift) if self.version_shift else ref
            for claim in self.claims:
                if inquiry_ref(claim.ref.inquiry) == ref and claim.key not in self.drop:
                    found.extend(self._questions(shown, claim))
            if self.extra_claim:
                found.extend(self._questions(shown, AssessedClaim(ClaimPin(inquiry_pin(ref), "c9"), (TermSpec(("extra",)),))))
        return found

    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]:
        found = []
        for ref in refs:
            if ref not in self.pinned or ref.inquiry_id in self.unpublished:
                raise UnknownInquiry(ref.inquiry_id)
            inquiry = synthetic_inquiry(ref.inquiry_id, ref.version)
            assert inquiry.ref == ref, "the synthetic references of the tests and of `003`'s fakes agree"
            found.append(inquiry)
        return found


# --- the neighbours' facts and the cost exports --------------------------------------------------------------------------------


class FakeFacts:
    """`ExternalFacts`: facts keyed by learner id that the fake maps to participant keys the way the real adapter must."""

    def __init__(self) -> None:
        self.lesson_facts: dict[str, list[LessonFact]] = {}  # by learner id, with a placeholder participant key
        self.latency_samples: dict[str, list[int]] = {}
        self.incident_rows: dict[str, list[IncidentRow]] = {}
        self.review_rows: list[ReviewRow] = []

    async def lessons(self, participants: dict[str, str]) -> tuple[LessonFact, ...]:
        return tuple(replace(fact, participant_key=participants[who]) for who, facts in sorted(self.lesson_facts.items())
                     if who in participants for fact in facts)

    async def latencies_ms(self, participants: dict[str, str]) -> tuple[int, ...]:
        return tuple(ms for who, samples in sorted(self.latency_samples.items()) if who in participants for ms in samples)

    async def incidents(self, participants: dict[str, str]) -> tuple[IncidentRow, ...]:
        return tuple(row for who, rows in sorted(self.incident_rows.items()) if who in participants for row in rows)

    async def reviews(self) -> tuple[ReviewRow, ...]:
        return tuple(self.review_rows)


def lesson_fact(end_kind: str = "completed", *, started_at: datetime, **changes) -> LessonFact:
    """A session fact of an unknown participant (the fake gives it the key); `independent` and `explained` count the evidence of the session."""
    return LessonFact(**{**dict(participant_key="placeholder", started_at=started_at, end_kind=EndKind(end_kind)), **changes})


class FakeCosts(CostExports):
    def __init__(self, lines: Sequence[CostRow] = ()) -> None:
        self.rows = list(lines)

    async def lines(self, start: date, end: date) -> tuple[CostRow, ...]:
        return tuple(row for row in self.rows if start <= row.local_day <= end)


# --- the analysis --------------------------------------------------------------------------------------------------------------


class ReferenceAnalysis:
    """A pure function of the snapshot and a seed, in miniature: the mean over completers of (delayed - pre) on taught claims minus the same
    on held-out claims, on `choice` questions, in points, with a seeded bootstrap over learners. It reads nothing but its request."""

    digest = "reference-analysis-v2"

    def __init__(self) -> None:
        self.calls = 0

    def run(self, request: AnalysisInput) -> AnalysisOutput:
        self.calls += 1
        rows = [r for r in request.snapshot.tables.assessments if r.format == "choice"]
        completers = sorted({e.participant_key for e in request.snapshot.tables.enrollments if e.status == "completed"})
        diffs = []

        def score(key: str, test: str, condition: str) -> Fraction | None:
            mine = [r for r in rows if r.participant_key == key and r.test == test and r.condition == condition]
            return sum((r.score for r in mine), Fraction(0)) / len(mine) if mine else None

        for key in completers:
            cells = [score(key, "delayed", "taught"), score(key, "pre", "taught"), score(key, "delayed", "held_out"), score(key, "pre", "held_out")]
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

        return super().run(replace(request, seed=time.time_ns()))
