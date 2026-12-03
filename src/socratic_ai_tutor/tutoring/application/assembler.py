"""Lesson assembly: the frozen plan of a session (specs/001-tutoring FR-TUT-2, FR-TUT-1, TUT-D6, TUT-I6, TUT-P3; T048, T075).

The course's next lesson plan for the learner's progress is the curriculum's (`003`, published and pinned: a session keeps the plan
version and content hash it was assembled from, CUR-I3). This module takes it, adds up to two review checks of words that
`002-learner-progress` says are due, refuses any held-out word of an enrolled learner (`008-outcomes` OUT-P1: the held-out words
are neither planned nor said), maps it onto the domain's `SessionPlan` (steps, words with their leak specs, parameters, every pre-approved
fallback with its verdict) and refuses what `problems(plan)` names (WF1 to WF5): a plan that cannot be committed is refused before the
child gate is touched, with a code and never a text.

Two stages, because the held-out set is read inside the start transaction (OUT-P1 S1) and the queries of `002` are `async`: `gather`
is `async` and reads what does not depend on the transaction; `build` is the rest, synchronous, and takes the held-out words.

A review word's check is placed before the last `Recap`, so that it is separated from anything it could be a cue for (a word of an
earlier session has no `Elicit` here: WF2 does not apply). Its fallbacks are the item's own (`PublishedItem.fallbacks`, "a check of this
word on its own").
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from socratic_ai_tutor.curriculum.contracts import (
    CurriculumPort,
    ItemRef,
    NoPlan,
    PublishedItem,
    PublishedPlan,
    PublishedStep,
    UnknownItem,
)
from socratic_ai_tutor.curriculum.contracts import Fallback as PublishedFallback
from socratic_ai_tutor.curriculum.contracts import L1Lines as PublishedL1Lines
from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.outcomes.contracts import HeldOutPort
from socratic_ai_tutor.progress.contracts import ProgressPort
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import (
    Fallback,
    L1Lines,
    MoveType,
    ObjectiveId,
    PlanParams,
    PlanRef,
    SessionPlan,
    Step,
    StepKind,
    Word,
    problems,
)
from socratic_ai_tutor.tutoring.domain.values import text_hash

from .ports import FallbackVerdicts, SessionStore

MAX_REVIEWS = 2  # FR-TUT-2: up to two review checks of words due
_KINDS = {
    "narrate": StepKind.NARRATE, "ask_open": StepKind.ASK_OPEN, "elicit": StepKind.ELICIT, "check": StepKind.CHECK, "recap": StepKind.RECAP,
}
_MOVES = {
    "narrate": MoveType.NARRATE, "ask_open": MoveType.ASK_OPEN, "acknowledge": MoveType.ACKNOWLEDGE, "ask": MoveType.ASK,
    "redirect": MoveType.REDIRECT, "reveal": MoveType.REVEAL, "confirm": MoveType.CONFIRM, "recap": MoveType.RECAP,
    "wrap_up": MoveType.WRAP_UP, "re_engage": MoveType.RE_ENGAGE,
}


@dataclass(frozen=True)
class AssemblyRefused:
    """The plan cannot be assembled: `reason` is a fixed code (`no_plan:<why>`, `unknown_item`, `held_out_in_plan`, `held_out_unresolved`,
    `fallback_unapproved`, `ill_formed:<WF rule>`), never a text and never a child."""

    reason: str


@dataclass(frozen=True)
class Gathered:
    """What `gather` read: the published plan, the published items of its words and of the review words, the review words in order."""

    published: PublishedPlan
    items: Mapping[ItemRef, PublishedItem]
    reviews: tuple[ItemRef, ...]


@dataclass(frozen=True)
class Assembled:
    plan_ref: PlanRef
    plan: SessionPlan


def objective(ref: ItemRef) -> ObjectiveId:
    return ObjectiveId(ref.item_id, ref.version)


def _fallback_move(name: str) -> tuple[MoveType, int | None] | None:
    if name.startswith("hint") and name[4:].isdigit() and int(name[4:]) >= 1:
        return MoveType.HINT, int(name[4:])
    move = _MOVES.get(name)
    return None if move is None else (move, None)


class LessonAssembler:
    def __init__(self, curriculum: CurriculumPort, progress: ProgressPort, held_out: HeldOutPort, store: SessionStore,
                 verdicts: FallbackVerdicts, *, max_reviews: int = MAX_REVIEWS) -> None:
        self._curriculum, self._progress, self._held_out, self._store = curriculum, progress, held_out, store
        self._verdicts, self._max_reviews = verdicts, max_reviews

    async def gather(self, scope: LearnerScope, course_id: str) -> Gathered | AssemblyRefused:
        """The course's next plan for this learner and the words due for review (reads of `002` and `003`; no write, no transaction)."""
        learner = scope.child_id
        view = await self._progress.progress_view(learner)
        published = self._curriculum.next_plan(course_id, view.for_curriculum(self._store.completed_plans(scope)))
        if isinstance(published, NoPlan):
            return AssemblyRefused(f"no_plan:{published.reason}")
        in_plan = {step.item_ref for step in published.steps if step.item_ref is not None}
        due = [ref for ref in await self._progress.due_reviews(learner, self._max_reviews) if ref not in in_plan]
        reviews = tuple(dict.fromkeys(due))[: self._max_reviews]
        try:
            found = self._curriculum.items(sorted((*in_plan, *reviews), key=lambda ref: (ref.item_id, ref.version)))
        except UnknownItem:
            return AssemblyRefused("unknown_item")
        return Gathered(published, {item.ref: item for item in found}, reviews)

    def build(self, gathered: Gathered, scope: LearnerScope, tx: Tx | None = None) -> Assembled | AssemblyRefused:
        """The session plan, refusing a held-out word in the plan (read in `tx`, the start transaction) or a plan that is not well
        formed."""
        held = sorted(self._held_out.held_out(scope.child_id, tx), key=lambda ref: (ref.item_id, ref.version))
        published, items = gathered.published, gathered.items
        in_lesson = {step.item_ref for step in published.steps if step.item_ref is not None} | set(gathered.reviews)
        if in_lesson & set(held):
            return AssemblyRefused("held_out_in_plan")
        try:
            held_items = self._curriculum.items(held) if held else []
        except UnknownItem:
            return AssemblyRefused("held_out_unresolved")  # a word that cannot be concealed makes no lesson
        steps, remap = self._steps(published, gathered.reviews)
        words = tuple(Word(objective(ref), items[ref].leak_spec) for ref in dict.fromkeys(self._refs(steps, items)))
        fallbacks = self._fallbacks(published, gathered, remap, steps)
        if isinstance(fallbacks, AssemblyRefused):
            return fallbacks
        p = published.params
        params = PlanParams(
            p.hint_levels, p.redirects, p.frustration_threshold, p.budget_s, p.wrap_up_reserve_s, p.discard_gap_s, p.l1_support)
        plan = SessionPlan(steps, words, tuple(Word(objective(item.ref), item.leak_spec) for item in held_items), params, fallbacks)
        found = problems(plan)
        if found:
            return AssemblyRefused(f"ill_formed:{found[0].wf}")
        return Assembled(PlanRef(published.ref.plan_id, published.ref.version, published.ref.content_hash), plan)

    # --- the mapping ----------------------------------------------------------------------------------------------------------

    def _steps(self, published: PublishedPlan, reviews: Sequence[ItemRef]) -> tuple[tuple[Step, ...], dict[int, int]]:
        """The steps with the review checks before the last recap, and where each published step went."""
        steps = [self._step(step) for step in published.steps]
        at = len(steps) - 1 if steps and steps[-1].kind is StepKind.RECAP else len(steps)
        steps[at:at] = [Step(StepKind.CHECK, objective(ref)) for ref in reviews]
        added = len(reviews)
        return tuple(steps), {n: n + (added if n >= at else 0) for n in range(len(published.steps))}

    @staticmethod
    def _step(published: PublishedStep) -> Step:
        kind = _KINDS[published.kind]
        lines = published.l1_lines
        mapped = None if lines is None else _lines(lines)
        o = None if published.item_ref is None else objective(published.item_ref)
        return Step(kind, o, kind is StepKind.NARRATE and o is not None, mapped)

    @staticmethod
    def _refs(steps: Sequence[Step], items: Mapping[ItemRef, PublishedItem]) -> list[ItemRef]:
        by_objective = {objective(ref): ref for ref in items}
        return [by_objective[step.o] for step in steps if step.o is not None]

    def _fallbacks(self, published: PublishedPlan, gathered: Gathered, remap: Mapping[int, int],
                   steps: Sequence[Step]) -> tuple[Fallback, ...] | AssemblyRefused:
        found: list[Fallback] = []
        sources: list[tuple[int | None, str, PublishedFallback]] = [
            (remap[step], name, fallback) for step, by_move in published.fallbacks.items() for name, fallback in by_move.items()
        ]
        sources += [(None, name, fallback) for name, fallback in published.session_fallbacks.items()]
        for index, step in enumerate(steps):  # a review check carries its item's own fallbacks
            if step.kind is StepKind.CHECK and index not in remap.values() and step.o is not None:
                item = next(i for i in gathered.items.values() if objective(i.ref) == step.o)
                sources += [(index, name, fallback) for name, fallback in item.fallbacks.items()]
        for where, name, source in sources:
            mapped = _fallback_move(name)
            if mapped is None:
                continue  # a name this context has no move for
            move, level = mapped
            verdict = self._verdicts.verdict_for(source.verdict_ref, source.text)
            if verdict is None or source.text_hash != text_hash(source.text):
                return AssemblyRefused("fallback_unapproved")
            found.append(Fallback(where, move, level, source.text, verdict))
        return tuple(found)


def _lines(lines: PublishedL1Lines) -> L1Lines | None:
    if lines.instruction is None and lines.meaning_cue is None and lines.reexplain is None:
        return None
    return L1Lines(lines.instruction, lines.meaning_cue, lines.reexplain)
