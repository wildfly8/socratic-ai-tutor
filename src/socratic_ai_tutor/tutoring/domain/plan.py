"""The frozen session plan and its well-formedness WF1 to WF5 (specs/001-tutoring data-model.md §2; TUT-I6, TUT-I7, TUT-P3).

`StartSession` carries a `SessionPlan`; it never changes during the session. `problems(plan)` lists every way a plan breaks
WF1 to WF5 (empty: well-formed), and `decide(StartSession)` refuses a plan with any. A `SessionPlan` itself refuses only what
no code could run on: a `Guide` step without its claim, a rubric element without a term, a fallback for a step that does not
exist; whether the claims are the plan's claims, a rubric is empty, a term is shared, is for `problems` to say.

The plan values are built by the application's assembler from the published inquiry (`003-curriculum`); the domain imports no
other context. Texts (fallbacks) are hidden from `repr`: a tutor line may greet the learner by name.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.lexicon import TermSpec, normalize, states

from .values import (
    LADDER,
    RESOLVING_MOVES,
    Audience,
    ClaimRef,
    InquiryRef,
    MoveType,
    StepKind,
    VerdictRef,
    is_int,
    is_sha256,
    text_hash,
)

# the move that presents a step (data-model §6, rule 6)
STEP_MOVE = {StepKind.FRAME: MoveType.FRAME, StepKind.GUIDE: MoveType.ASK, StepKind.SUMMARISE: MoveType.SUMMARISE}
SESSION_MOVES = (MoveType.WRAP_UP, MoveType.RE_ENGAGE)  # the moves with a fallback that belongs to no step

FallbackKey = tuple[int | None, MoveType, "int | str | None"]


def describe(step: int | None, move: MoveType, variant: int | str | None) -> str:
    """Name a fallback by where it is: `step 3 Scaffold 2`, `step 3 Probe m-1`, `session WrapUp`."""
    suffix = "" if variant is None else f" {variant}"
    return f"step {step} {move.value}{suffix}" if step is not None else f"session {move.value}"


def _tuple(value: object, what: str) -> tuple[object, ...]:
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise ValueError(f"{what} is a collection")
    return tuple(value)


@dataclass(frozen=True)
class Source:
    """A published inquiry and the content hash the plan was assembled from (`003-curriculum`: a published version never changes)."""

    inquiry_id: str
    version: int
    content_hash: str

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("an inquiry version is a positive integer")
        if not is_sha256(self.content_hash):
            raise ValueError("a content hash is 64 lower-case hexadecimal digits")

    @property
    def inquiry(self) -> InquiryRef:
        return InquiryRef(self.inquiry_id, self.version)


@dataclass(frozen=True)
class Element:
    """One element of a claim's rubric: it is covered by words that state one of the term specs of `accepts` (non-empty)."""

    id: str
    accepts: tuple[TermSpec, ...]

    def __post_init__(self) -> None:
        require_id(self.id, "an element id")
        accepts = _tuple(self.accepts, "the accepted terms of an element")
        if not accepts or not all(isinstance(spec, TermSpec) for spec in accepts):
            raise ValueError("an element accepts at least one term spec")
        object.__setattr__(self, "accepts", accepts)


@dataclass(frozen=True)
class Misconception:
    """A common error of a claim, recognised when the words state `trigger`. Its probing and challenging texts are fallbacks."""

    id: str
    trigger: TermSpec

    def __post_init__(self) -> None:
        require_id(self.id, "a misconception id")
        if not isinstance(self.trigger, TermSpec):
            raise ValueError("a misconception is recognised by a term spec")


@dataclass(frozen=True)
class Claim:
    """A claim of a `Guide` step: the concepts it bears on, its rubric (WF1: non-empty), its concealed terms and its known errors."""

    ref: ClaimRef
    concepts: tuple[str, ...]
    rubric: tuple[Element, ...]
    terms: tuple[TermSpec, ...]
    misconceptions: tuple[Misconception, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.ref, ClaimRef):
            raise ValueError("a claim is named by a claim reference")
        concepts = tuple(require_id(concept, "a concept id") for concept in _tuple(self.concepts, "the concepts of a claim"))
        rubric, terms = _tuple(self.rubric, "a rubric"), _tuple(self.terms, "the terms of a claim")
        misconceptions = _tuple(self.misconceptions, "the misconceptions of a claim")
        if not all(isinstance(e, Element) for e in rubric) or not all(isinstance(t, TermSpec) for t in terms):
            raise ValueError("a rubric is made of elements and the concealed terms of term specs")
        if not all(isinstance(m, Misconception) for m in misconceptions):
            raise ValueError("a claim's misconceptions are Misconceptions")
        object.__setattr__(self, "concepts", concepts)
        object.__setattr__(self, "rubric", rubric)
        object.__setattr__(self, "terms", terms)
        object.__setattr__(self, "misconceptions", misconceptions)


@dataclass(frozen=True)
class HeldOut:
    """A held-out claim of an enrolled learner (`008-outcomes`, OUT-P1): the tutor never states any of its terms."""

    ref: ClaimRef
    terms: tuple[TermSpec, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.ref, ClaimRef):
            raise ValueError("a held-out claim is named by a claim reference")
        terms = _tuple(self.terms, "the terms of a held-out claim")
        if not all(isinstance(t, TermSpec) for t in terms):
            raise ValueError("the terms of a held-out claim are term specs")
        object.__setattr__(self, "terms", terms)


@dataclass(frozen=True)
class Step:
    """One step of the plan. A `Guide` step puts the guiding question `question` of `inquiry`, about its claim `claim` (ids within
    the inquiry), and is the only graded step; `review` marks a question about a concept due from an earlier session. A `Frame`
    or a `Summarise` names neither."""

    kind: StepKind
    inquiry: InquiryRef
    question: str | None = None
    claim: str | None = None
    review: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.kind, StepKind) or not isinstance(self.inquiry, InquiryRef):
            raise ValueError("a step has a kind and an inquiry")
        guide = self.kind is StepKind.GUIDE
        if guide != (self.question is not None) or guide != (self.claim is not None):
            raise ValueError("a guide step has a question and a claim, no other step does")
        for value in (self.question, self.claim):
            if value is not None:
                require_id(value, "a question or claim id")
        if not isinstance(self.review, bool) or (self.review and not guide):
            raise ValueError("only a guide step can be a review")

    @property
    def claim_ref(self) -> ClaimRef | None:
        """The claim of a `Guide` step, named with its inquiry."""
        if self.claim is None:
            return None
        return ClaimRef(self.inquiry.inquiry_id, self.inquiry.version, self.claim)


@dataclass(frozen=True)
class PlanParams:
    """TUT-D6's parameters: `R` redirects, `K` follow-ups, `F` frustration threshold, `B` the active budget, `Wr` the wrap-up
    reserve and `G` the discard gap (seconds). The ladder has four fixed levels (`values.LADDER`). WF4 checks the values."""

    redirects: int = 2
    follow_ups: int = 2
    frustration_threshold: int = 3
    budget_s: int = 1800
    wrap_up_reserve_s: int = 60
    discard_gap_s: int = 30

    def __post_init__(self) -> None:
        numbers = (self.redirects, self.follow_ups, self.frustration_threshold, self.budget_s, self.wrap_up_reserve_s, self.discard_gap_s)
        if not all(is_int(number) for number in numbers):
            raise ValueError("plan parameters are whole numbers")


@dataclass(frozen=True)
class Fallback:
    """A pre-approved text (`003-curriculum`) for a move of a step (`step` is its index), or for a move that belongs to no step
    (`step` is `None`: `WrapUp`, `ReEngage`). `variant` is the level of a `Scaffold` (1 to 4), or the id of the misconception a
    `Probe` or a `Challenge` answers (a `Probe` without one is the step's generic probe)."""

    step: int | None
    move: MoveType
    variant: int | str | None
    text: str = field(repr=False)
    verdict: VerdictRef

    def __post_init__(self) -> None:
        if self.step is not None and (not is_int(self.step) or self.step < 0):
            raise ValueError("a fallback's step is an index of the plan")
        if not isinstance(self.move, MoveType) or (self.step is None and self.move not in SESSION_MOVES):
            raise ValueError("a fallback without a step is for the closing and resume moves")
        if self.move is MoveType.SCAFFOLD:
            ok = is_int(self.variant) and 1 <= self.variant <= LADDER
        elif self.move is MoveType.CHALLENGE:
            ok = isinstance(self.variant, str) and self.variant != ""
        elif self.move is MoveType.PROBE:
            ok = self.variant is None or (isinstance(self.variant, str) and self.variant != "")
        else:
            ok = self.variant is None
        if not ok:
            raise ValueError("a scaffold fallback has a level, a challenge a misconception, a probe maybe one, the others none")
        if not isinstance(self.text, str) or not self.text.strip() or not isinstance(self.verdict, VerdictRef):
            raise ValueError("a fallback is a text and its verdict")

    @property
    def key(self) -> FallbackKey:
        return (self.step, self.move, self.variant)

    @property
    def where(self) -> str:
        """Where it is, for a refusal that never quotes the text."""
        return describe(*self.key)


@dataclass(frozen=True)
class SessionPlan:
    steps: tuple[Step, ...]
    claims: tuple[Claim, ...]  # exactly the claims of the `Guide` steps (WF1)
    held_out: tuple[HeldOut, ...] = ()  # `008-outcomes`: empty for a learner who is not in the pilot
    params: PlanParams = PlanParams()
    fallbacks: tuple[Fallback, ...] = ()
    audience: Audience = Audience.ADULT  # frozen for the realization and the safe response; `decide` never reads it (TUT-D37)
    jurisdiction: str | None = None
    sources: tuple[Source, ...] = ()

    def __post_init__(self) -> None:
        for name in ("steps", "claims", "held_out", "fallbacks", "sources"):
            object.__setattr__(self, name, _tuple(getattr(self, name), f"the {name} of a plan"))
        if not all(isinstance(step, Step) for step in self.steps) or not isinstance(self.params, PlanParams):
            raise ValueError("a plan has steps and parameters")
        if not all(isinstance(c, Claim) for c in self.claims) or not all(isinstance(h, HeldOut) for h in self.held_out):
            raise ValueError("the claims of a plan are Claims and its held-out claims HeldOuts")
        if not all(isinstance(src, Source) for src in self.sources) or not isinstance(self.audience, Audience):
            raise ValueError("a plan has sources and an audience")
        if self.jurisdiction is not None:
            require_id(self.jurisdiction, "a jurisdiction")
        if not all(isinstance(f, Fallback) and (f.step is None or f.step < len(self.steps)) for f in self.fallbacks):
            raise ValueError("a fallback is for a step of the plan")
        if len({f.key for f in self.fallbacks}) != len(self.fallbacks):
            raise ValueError("a plan has one fallback for each move of a step")

    @cached_property
    def _claim(self) -> dict[ClaimRef, Claim]:
        return {c.ref: c for c in self.claims}

    @cached_property
    def _fallback(self) -> dict[FallbackKey, Fallback]:
        return {f.key: f for f in self.fallbacks}

    def claim(self, ref: ClaimRef) -> Claim:
        return self._claim[ref]

    def fallback(self, step: int | None, move: MoveType, variant: int | str | None = None) -> Fallback | None:
        return self._fallback.get((step, move, variant))


# --- what is concealed where, computed along the plan (data-model §6, WF5) -------------------------------------------


def hidden_terms(plan: SessionPlan, step: int | None, move: MoveType) -> tuple[TermSpec, ...]:
    """The term specs a text for `move` at `step` must not state, by the plan alone: the concealed terms of the `Guide` steps from
    `step` on (from the next step on for that `Guide` step's `Explain` and `Acknowledge`, which resolve its question), and every
    held-out term. Passing a `Guide` step always releases its claim, so this equals `forbidden(s, move)` of the envelope in every
    state at that step. A move that belongs to no step (`WrapUp`, `ReEngage`) may be committed anywhere, so it must state no
    concealed term of the plan."""
    start = 0 if step is None else step
    if step is not None and move in RESOLVING_MOVES and plan.steps[step].kind is StepKind.GUIDE:
        start += 1
    terms: list[TermSpec] = []
    for later in plan.steps[start:]:
        ref = later.claim_ref
        if ref is not None and ref in plan._claim:
            terms.extend(plan.claim(ref).terms)
    for held in plan.held_out:
        terms.extend(held.terms)
    return tuple(terms)


# --- WF1 to WF5 ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    """One way a plan breaks WF1 to WF5: the rule and where (a claim, a step, a fallback); never a text."""

    wf: str
    where: str

    def __str__(self) -> str:
        return f"{self.wf} {self.where}"


def problems(plan: SessionPlan) -> tuple[Problem, ...]:
    """Every violation of WF1 to WF5 in the plan; none means well-formed."""
    return (*_wf1(plan), *_wf2(plan), *_wf3(plan), *_wf4(plan), *_wf5(plan))


def _guide_refs(plan: SessionPlan) -> list[ClaimRef]:
    return [ref for step in plan.steps if (ref := step.claim_ref) is not None]


def _wf1(plan: SessionPlan) -> list[Problem]:
    """No two `Guide` steps share a claim, `claims` holds exactly the claims of the `Guide` steps, every rubric is non-empty."""
    guided, listed = _guide_refs(plan), [c.ref for c in plan.claims]
    found = [Problem("WF1", f"claim {ref} is guided twice") for ref in sorted({r for r in guided if guided.count(r) > 1})]
    found += [Problem("WF1", f"claim {ref} is listed twice") for ref in sorted({r for r in listed if listed.count(r) > 1})]
    found += [Problem("WF1", f"claim {ref} has no guide step") for ref in sorted(set(listed) - set(guided))]
    found += [Problem("WF1", f"claim {c.ref} has an empty rubric") for c in plan.claims if not c.rubric]
    return found


def _wf2(plan: SessionPlan) -> list[Problem]:
    """Element ids and misconception ids are distinct within a claim, and every reference of a step resolves."""
    found: list[Problem] = []
    for c in plan.claims:
        elements, errors = [e.id for e in c.rubric], [m.id for m in c.misconceptions]
        found += [Problem("WF2", f"claim {c.ref} repeats element {i}") for i in sorted({i for i in elements if elements.count(i) > 1})]
        found += [Problem("WF2", f"claim {c.ref} repeats misconception {i}") for i in sorted({i for i in errors if errors.count(i) > 1})]
    known, inquiries = {c.ref for c in plan.claims}, {src.inquiry for src in plan.sources}
    for j, step in enumerate(plan.steps):
        if step.claim_ref is not None and step.claim_ref not in known:
            found.append(Problem("WF2", f"step {j} names a claim that is not in the plan"))
        if step.inquiry not in inquiries:
            found.append(Problem("WF2", f"step {j} names an inquiry that is not a source"))
    found += [Problem("WF2", f"claim {c.ref} is of an inquiry that is not a source") for c in plan.claims if c.ref.inquiry not in inquiries]
    return found


def _wf3(plan: SessionPlan) -> list[Problem]:
    """No form is shared between the concealed terms of two claims, or between a claim's and the held-out terms."""
    owners = [(c.ref, c.terms) for c in plan.claims]
    forms = [(ref, {normalize(form) for spec in terms for form in spec.forms}) for ref, terms in owners]
    forms_held = [(h.ref, {normalize(form) for spec in h.terms for form in spec.forms}) for h in plan.held_out]
    found: list[Problem] = []
    for i, (ref, mine) in enumerate(forms):
        found += [Problem("WF3", f"claims {ref} and {other} share a form") for other, theirs in forms[i + 1 :] if mine & theirs]
        found += [Problem("WF3", f"claim {ref} shares a form with held-out claim {held}") for held, theirs in forms_held if mine & theirs]
    return found


def _wf4(plan: SessionPlan) -> list[Problem]:
    p = plan.params
    checks = (
        ("steps", len(plan.steps) >= 1),
        ("redirects", p.redirects >= 0),
        ("follow_ups", p.follow_ups >= 0),
        ("frustration_threshold", p.frustration_threshold >= 1),
        ("budget", p.budget_s > p.wrap_up_reserve_s >= 0),
        ("discard_gap", p.discard_gap_s >= 0),
    )
    return [Problem("WF4", name) for name, holds in checks if not holds]


def required_fallbacks(plan: SessionPlan) -> list[FallbackKey]:
    """The fallbacks a plan must carry (WF5): by step kind the moves it can produce, and the two moves that belong to no step."""
    p = plan.params
    keys: list[FallbackKey] = []
    for j, step in enumerate(plan.steps):
        if step.kind is not StepKind.GUIDE:
            keys.append((j, STEP_MOVE[step.kind], None))
            continue
        keys.append((j, MoveType.ASK, None))
        keys += [(j, MoveType.SCAFFOLD, level) for level in range(1, LADDER + 1)]
        keys += [(j, MoveType.EXPLAIN, None), (j, MoveType.ACKNOWLEDGE, None)]
        if p.follow_ups > 0:
            keys.append((j, MoveType.PROBE, None))
            ref = step.claim_ref
            for m in plan.claim(ref).misconceptions if ref is not None and ref in plan._claim else ():
                keys += [(j, MoveType.PROBE, m.id), (j, MoveType.CHALLENGE, m.id)]
        if p.redirects > 0:
            keys.append((j, MoveType.REDIRECT, None))
    return keys + [(None, move, None) for move in SESSION_MOVES]


def _wf5(plan: SessionPlan) -> list[Problem]:
    """Every fallback is there, carries a `Preapproved` verdict for its exact text, and states no term hidden at its step."""
    found = [Problem("WF5", f"missing {describe(*key)}") for key in required_fallbacks(plan) if plan.fallback(*key) is None]
    for f in plan.fallbacks:
        if f.verdict.kind != "Preapproved":
            found.append(Problem("WF5", f"{f.where} is not pre-approved"))
        if f.verdict.text_hash != text_hash(f.text):
            found.append(Problem("WF5", f"{f.where} has another text's verdict"))
        if any(states(f.text, spec) for spec in hidden_terms(plan, f.step, f.move)):
            found.append(Problem("WF5", f"{f.where} states a concealed term"))
    return found
