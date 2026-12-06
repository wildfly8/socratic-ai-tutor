"""Lesson assembly: the frozen plan of a session (specs/001-tutoring FR-TUT-2, FR-TUT-1, TUT-D33, TUT-Q11, TUT-Q17, TUT-I6, TUT-P3; T123).

The course's next inquiry for the learner's progress is the curriculum's (`003`: published and pinned, so that a session keeps the
version and the content hash it was assembled from, CUR-I3) and the learner's progress is `002`'s (the concepts with their schedule and
the claims resolved per inquiry). This module takes the inquiry and:

* drops the questions the learner has resolved already, so that an inquiry an earlier session left unfinished (the budget, a stop) continues
  at its first unresolved question, with a fresh `Frame` (TUT-Q17);
* adds up to two review questions of concepts that `002` says are due: for each concept, the teaching question of the newest published
  inquiry whose claim bears on it, placed after the inquiry's last question by default (TUT-Q11 makes the place configuration);
* never plans what `008` holds out of an enrolled learner's lessons (OUT-P1): an inquiry that holds a held-out claim is no part of the plan,
  and the held-out claims' concealed terms are frozen into it, so that the tutor never states them;
* never plans for a minor an inquiry that `003` does not publish for minors;
* freezes the audience and the jurisdiction, and maps the whole onto the domain's `SessionPlan`: steps, claims with their rubric, concealed
  terms and misconceptions, the parameters, every pre-approved fallback with its verdict (`005`), the sources with their content hash;
* refuses a plan that `problems(plan)` names (WF1 to WF5). A review whose terms or texts collide with the rest of the plan is left out and
  reported (`LeftOut`), because the lesson is the inquiry's and the review is a bonus; the inquiry's own collision refuses the start.

Two stages, because the held-out set is read inside the start transaction (OUT-P1 S1), where the learner gate has granted the start and the
band and the jurisdiction are known, and because the queries of `002` are `async`: `gather` is `async` and reads what does not depend on the
transaction; `build` is the rest, synchronous.

A refusal is a fixed code, never a text and never a learner: `no_inquiry:<why>`, `nothing_to_teach`, `not_for_minors`, `held_out_in_plan`,
`held_out_unresolved`, `fallback_unapproved`, `ill_formed:<WF rule>`, `plan_invalid`. A review is left out with `no_question`, `in_plan`,
`not_for_minors`, `held_out`, `fallback_unapproved` or `ill_formed:<WF rule>` (the plan with it would break that rule: a collision).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from socratic_ai_tutor.curriculum.contracts import (
    ClaimRef as PublishedClaimRef,
)
from socratic_ai_tutor.curriculum.contracts import (
    ConceptRef,
    CurriculumPort,
    NoInquiry,
    PublishedClaim,
    PublishedInquiry,
    PublishedQuestion,
    UnknownInquiry,
)
from socratic_ai_tutor.curriculum.contracts import Fallback as PublishedFallback
from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.outcomes.contracts import HeldOutPort
from socratic_ai_tutor.progress.contracts import ProgressPort
from socratic_ai_tutor.safety.contracts import FallbackVerdicts
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Claim,
    ClaimRef,
    Element,
    Fallback,
    HeldOut,
    InquiryRef,
    Misconception,
    MoveType,
    PlanParams,
    SessionPlan,
    Source,
    Step,
    StepKind,
    VerdictRef,
    problems,
)
from socratic_ai_tutor.tutoring.domain.plan import STEP_MOVE, FallbackKey, required_fallbacks
from socratic_ai_tutor.tutoring.domain.values import LADDER

MAX_REVIEWS = 2  # FR-TUT-2: up to two review questions of concepts due
DEFAULT_PARAMS = PlanParams()  # TUT-D6's defaults (provisional configuration, TUT-Q11)
ReviewPlacement = Literal["after_last_question", "after_frame"]  # TUT-Q11: configuration; the first is the default
SHA256_PREFIX = "sha256:"  # the curriculum writes a content hash with it, the plan's `Source` without


@dataclass(frozen=True)
class AssemblyRefused:
    """The plan cannot be assembled; `reason` is one of the fixed codes of the module's description."""

    reason: str


@dataclass(frozen=True)
class LeftOut:
    """A due concept that the plan holds no review of, and why: a code and a concept id, never a text and never a learner."""

    concept_id: str
    reason: str


@dataclass(frozen=True)
class Review:
    """A due concept and the teaching question of a published inquiry that bears on it."""

    concept_id: str
    inquiry: PublishedInquiry
    question: PublishedQuestion


@dataclass(frozen=True)
class Gathered:
    """What `gather` read: the inquiry, its questions still to teach (in order), the review candidates (most overdue first), the due
    concepts it already left out, and the budget the plan will ask the learner gate for."""

    inquiry: PublishedInquiry
    questions: tuple[PublishedQuestion, ...]
    reviews: tuple[Review, ...]
    left_out: tuple[LeftOut, ...]
    budget_s: int


@dataclass(frozen=True)
class Assembled:
    plan: SessionPlan
    left_out: tuple[LeftOut, ...]


@dataclass(frozen=True)
class _Part:
    """One step of the plan and where its texts come from: the inquiry, and for a `Guide` step the question."""

    step: Step
    inquiry: PublishedInquiry
    question: PublishedQuestion | None = None


class LessonAssembler:
    def __init__(
        self,
        curriculum: CurriculumPort,
        progress: ProgressPort,
        held_out: HeldOutPort,
        verdicts: FallbackVerdicts,
        *,
        params: PlanParams = DEFAULT_PARAMS,
        max_reviews: int = MAX_REVIEWS,
        review_placement: ReviewPlacement = "after_last_question",
    ) -> None:
        self._curriculum, self._progress, self._held_out, self._verdicts = curriculum, progress, held_out, verdicts
        self._params, self._max_reviews, self._placement = params, max_reviews, review_placement

    # --- stage one: what does not depend on the transaction -------------------------------------------------------------------

    async def gather(self, scope: LearnerScope, course_id: str) -> Gathered | AssemblyRefused:
        """The course's next inquiry for this learner, the questions of it left to teach and the due reviews (reads of `002` and `003`;
        no write and no transaction)."""
        learner = scope.learner_id
        view = await self._progress.progress_view(learner)
        published = self._curriculum.next_inquiry(course_id, view.for_curriculum())
        if isinstance(published, NoInquiry):
            return AssemblyRefused(f"no_inquiry:{published.reason}")
        resolved = frozenset(view.resolved_claims.get(published.ref.inquiry_id, ()))
        questions = tuple(question for question in published.questions if question.claim_id not in resolved)
        if not questions:
            return AssemblyRefused("nothing_to_teach")
        reviews, left_out = self._candidates(await self._progress.due_reviews(learner, self._max_reviews), published, questions)
        return Gathered(published, questions, reviews, left_out, self._params.budget_s)

    def _candidates(
        self, due: list[ConceptRef], published: PublishedInquiry, questions: tuple[PublishedQuestion, ...]
    ) -> tuple[tuple[Review, ...], tuple[LeftOut, ...]]:
        """For each due concept, the question that reviews it: the first teaching question (in the inquiry's order) of the newest published
        inquiry whose claim has the concept as its principal one, else one whose claim bears on it. A question the plan holds already,
        as the inquiry's own or as another review, is not asked twice."""
        taken = {(published.ref, question.claim_id) for question in questions}
        reviews: list[Review] = []
        left_out: list[LeftOut] = []
        for concept in dict.fromkeys(due):
            found = next(
                (
                    (inquiry, question)
                    for inquiry in self._curriculum.inquiries_for([concept])
                    if (question := _question_for(inquiry, concept.concept_id)) is not None
                ),
                None,
            )
            if found is None:
                left_out.append(LeftOut(concept.concept_id, "no_question"))
                continue
            inquiry, question = found
            if (inquiry.ref, question.claim_id) in taken:
                left_out.append(LeftOut(concept.concept_id, "in_plan"))
                continue
            taken.add((inquiry.ref, question.claim_id))
            reviews.append(Review(concept.concept_id, inquiry, question))
        return tuple(reviews), tuple(left_out)

    # --- stage two: in the start transaction ----------------------------------------------------------------------------------

    def build(
        self, gathered: Gathered, scope: LearnerScope, tx: Tx | None = None, *, audience: Audience, jurisdiction: str | None
    ) -> Assembled | AssemblyRefused:
        """The session plan for `audience` and `jurisdiction`, with the held-out claims read in `tx`, the start transaction (OUT-P1 S1).
        A published inquiry or a held-out claim that the domain cannot hold (an identifier, a hash, a text that breaks its rules) is a
        defect of a neighbour: the start is refused (`plan_invalid`), never crashed."""
        try:
            return self._build(gathered, scope, tx, audience, jurisdiction)
        except ValueError:
            return AssemblyRefused("plan_invalid")

    def _build(
        self, gathered: Gathered, scope: LearnerScope, tx: Tx | None, audience: Audience, jurisdiction: str | None
    ) -> Assembled | AssemblyRefused:
        main = gathered.inquiry
        if audience is Audience.MINOR and not main.for_minors:
            return AssemblyRefused("not_for_minors")
        held = self._held_out.held_out(scope.learner_id, tx)
        if _holds(main, held):
            return AssemblyRefused("held_out_in_plan")
        terms = self._held_terms(held)
        if isinstance(terms, AssemblyRefused):
            return terms
        plans = _Plans(self._verdicts, self._params, self._placement, main, terms, audience, jurisdiction)
        guides = tuple(_guide(main, question, review=False) for question in gathered.questions)
        plan = plans.of(guides, ())
        if isinstance(plan, AssemblyRefused):
            return plan
        left_out = list(gathered.left_out)
        asked: list[_Part] = []
        for review in gathered.reviews:
            candidate = _guide(review.inquiry, review.question, review=True)
            why = self._why_not(review, audience, held)
            if why is None:
                trial = plans.of(guides, (*asked, candidate))
                if isinstance(trial, SessionPlan):
                    asked.append(candidate)
                    plan = trial
                    continue
                why = trial.reason
            left_out.append(LeftOut(review.concept_id, why))
        return Assembled(plan, tuple(left_out))

    @staticmethod
    def _why_not(review: Review, audience: Audience, held: frozenset[PublishedClaimRef]) -> str | None:
        if audience is Audience.MINOR and not review.inquiry.for_minors:
            return "not_for_minors"
        if _holds(review.inquiry, held):
            return "held_out"
        return None

    def _held_terms(self, held: frozenset[PublishedClaimRef]) -> tuple[HeldOut, ...] | AssemblyRefused:
        """The concealed terms of each held-out claim, at the version the held-out set pins; a claim that cannot be resolved makes no
        lesson, since a term that cannot be concealed would be stated."""
        found: list[HeldOut] = []
        for claim in sorted(held, key=lambda c: (c.inquiry.inquiry_id, c.inquiry.version, c.claim_id)):
            try:
                terms = self._curriculum.claim_terms([claim])
            except UnknownInquiry:
                return AssemblyRefused("held_out_unresolved")
            found.append(HeldOut(ClaimRef(claim.inquiry.inquiry_id, claim.inquiry.version, claim.claim_id), tuple(terms)))
        return tuple(found)


class _Plans:
    """The plans of one build: what stays the same while the reviews are tried one by one, and the verdicts read so far (a verdict is
    read once per build and never kept longer: a policy can be revoked between two starts)."""

    def __init__(
        self,
        verdicts: FallbackVerdicts,
        params: PlanParams,
        placement: ReviewPlacement,
        main: PublishedInquiry,
        held: tuple[HeldOut, ...],
        audience: Audience,
        jurisdiction: str | None,
    ) -> None:
        self._verdicts, self._params, self._placement, self._main = verdicts, params, placement, main
        self._held, self._audience, self._jurisdiction = held, audience, jurisdiction
        self._read: dict[tuple[str, str], VerdictRef | None] = {}

    def of(self, guides: tuple[_Part, ...], reviews: tuple[_Part, ...]) -> SessionPlan | AssemblyRefused:
        """The plan of the inquiry's questions and these review questions, or why there is none: a fallback no one approved, or the first
        rule of WF1 to WF5 that it breaks."""
        main = self._main
        frame, summary = _Part(Step(StepKind.FRAME, _ref(main)), main), _Part(Step(StepKind.SUMMARISE, _ref(main)), main)
        parts = (frame, *reviews, *guides, summary) if self._placement == "after_frame" else (frame, *guides, *reviews, summary)
        skeleton = SessionPlan(
            tuple(part.step for part in parts),
            tuple(_claim(part.inquiry, part.question) for part in parts if part.question is not None),
            self._held,
            self._params,
            (),
            self._audience,
            self._jurisdiction,
            tuple(dict.fromkeys(_source(part.inquiry) for part in parts)),
        )
        texts = _texts(parts)
        fallbacks: list[Fallback] = []
        for key in required_fallbacks(skeleton):
            published = texts[key]
            verdict = self._verdict(published)
            if verdict is None:
                return AssemblyRefused("fallback_unapproved")
            fallbacks.append(Fallback(key[0], key[1], key[2], published.text, verdict))
        plan = replace(skeleton, fallbacks=tuple(fallbacks))
        found = problems(plan)
        return AssemblyRefused(f"ill_formed:{found[0].wf}") if found else plan

    def _verdict(self, published: PublishedFallback) -> VerdictRef | None:
        key = (published.verdict_ref, published.text)
        if key not in self._read:
            given = self._verdicts.verdict_for(published.verdict_ref, published.text)
            self._read[key] = None if given is None else VerdictRef(given.id, given.text_hash, given.policy_version, given.kind.value)
        return self._read[key]


def _ref(inquiry: PublishedInquiry) -> InquiryRef:
    return InquiryRef(inquiry.ref.inquiry_id, inquiry.ref.version)


def _source(inquiry: PublishedInquiry) -> Source:
    return Source(inquiry.ref.inquiry_id, inquiry.ref.version, inquiry.ref.content_hash.removeprefix(SHA256_PREFIX))


def _guide(inquiry: PublishedInquiry, question: PublishedQuestion, *, review: bool) -> _Part:
    return _Part(Step(StepKind.GUIDE, _ref(inquiry), question.question_id, question.claim_id, review), inquiry, question)


def _claim_of(inquiry: PublishedInquiry, question: PublishedQuestion) -> PublishedClaim:
    claim = inquiry.claim(question.claim_id)
    if claim is None:
        raise ValueError("a teaching question is about a claim of its inquiry")
    return claim


def _claim(inquiry: PublishedInquiry, question: PublishedQuestion) -> Claim:
    """The domain's claim of a `Guide` step: its rubric, concealed terms and known errors, as published."""
    published = _claim_of(inquiry, question)
    ref = ClaimRef(inquiry.ref.inquiry_id, inquiry.ref.version, published.claim_id)
    return Claim(
        ref,
        published.concepts,
        tuple(Element(e.element_id, e.accepts) for e in published.rubric),
        published.concealed,
        tuple(Misconception(m.misconception_id, m.trigger) for m in published.misconceptions),
    )


def _question_for(inquiry: PublishedInquiry, concept_id: str) -> PublishedQuestion | None:
    """The first teaching question whose claim has `concept_id` as its principal concept (CUR-D32), else the first that bears on it."""
    bearing = [
        (question, claim)
        for question in inquiry.questions
        if (claim := inquiry.claim(question.claim_id)) is not None and concept_id in claim.concepts
    ]
    principal = next((question for question, claim in bearing if claim.concepts[0] == concept_id), None)
    return principal or (bearing[0][0] if bearing else None)


def _holds(inquiry: PublishedInquiry, held: frozenset[PublishedClaimRef]) -> bool:
    """Whether the inquiry has a claim that is held out: claims are compared by inquiry id and claim id, whatever the version."""
    pairs = {(claim.inquiry.inquiry_id, claim.claim_id) for claim in held}
    return any((inquiry.ref.inquiry_id, claim.claim_id) in pairs for claim in inquiry.claims)


def _texts(parts: tuple[_Part, ...]) -> Mapping[FallbackKey, PublishedFallback]:
    """Every published text a plan of these parts could need, by where it goes (`required_fallbacks` says which it does)."""
    main = parts[0].inquiry
    texts: dict[FallbackKey, PublishedFallback] = {
        (None, MoveType.WRAP_UP, None): main.fallbacks.wrap_up,
        (None, MoveType.RE_ENGAGE, None): main.fallbacks.re_engage,
    }
    for j, part in enumerate(parts):
        question, own = part.question, part.inquiry.fallbacks
        if question is None:
            texts[(j, STEP_MOVE[part.step.kind], None)] = own.frame if part.step.kind is StepKind.FRAME else own.summarise
            continue
        texts[(j, MoveType.ASK, None)] = question.text
        texts.update({(j, MoveType.SCAFFOLD, level): question.ladder.at(level) for level in range(1, LADDER + 1)})
        texts[(j, MoveType.EXPLAIN, None)] = question.explanation
        texts[(j, MoveType.ACKNOWLEDGE, None)] = question.acknowledge
        texts[(j, MoveType.PROBE, None)] = own.probe
        texts[(j, MoveType.REDIRECT, None)] = question.redirect
        for error in _claim_of(part.inquiry, question).misconceptions:
            texts[(j, MoveType.PROBE, error.misconception_id)] = error.probe
            texts[(j, MoveType.CHALLENGE, error.misconception_id)] = error.challenge
    return texts
