"""The frozen session plan and its well-formedness WF1 to WF5 (specs/001-tutoring data-model.md §2; TUT-I6, TUT-I7, TUT-P3).

`StartSession` carries a `SessionPlan`; it never changes during the session. `problems(plan)` lists every way a plan breaks
WF1 to WF5 (empty: well-formed), and `decide(StartSession)` refuses a plan with any. A `SessionPlan` itself refuses only what
no code could run on: a step without its objective, an objective without its word, a fallback for a step that does not exist.

Objectives are the plan's own `ObjectiveId`s (an item at a version); the application maps `curriculum.contracts.PublishedPlan`
onto this shape. Texts (fallbacks) are hidden from `repr`: a tutor line may greet the child by nickname.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property

from arkacademy.shared.ids import require_id
from arkacademy.shared.lexicon import LeakSpec, leaks, normalize

from .values import GRADED, RESOLVING_MOVES, MoveType, ObjectiveId, StepKind, VerdictRef, is_int, text_hash

_SHA256 = re.compile(r"[0-9a-f]{64}")

# the move that presents a step (data-model §6, rule 6)
STEP_MOVE = {
    StepKind.NARRATE: MoveType.NARRATE,
    StepKind.RECAP: MoveType.RECAP,
    StepKind.ASK_OPEN: MoveType.ASK_OPEN,
    StepKind.ELICIT: MoveType.ASK,
    StepKind.CHECK: MoveType.ASK,
}
SESSION_MOVES = (MoveType.WRAP_UP, MoveType.RE_ENGAGE)  # the moves with a fallback that belongs to no step


def describe(step: int | None, move: MoveType, level: int | None) -> str:
    """Name a fallback by where it is: `step 3 Hint 2`, `session WrapUp`."""
    suffix = "" if level is None else f" {level}"
    return f"step {step} {move.value}{suffix}" if step is not None else f"session {move.value}"


@dataclass(frozen=True)
class PlanRef:
    """The published plan version a session was assembled from, and its content hash (CUR-I3: it never changes)."""

    plan_id: str
    version: int
    content_hash: str

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("a plan version is a positive integer")
        if not isinstance(self.content_hash, str) or _SHA256.fullmatch(self.content_hash) is None:
            raise ValueError("a content hash is 64 lower-case hexadecimal digits")


@dataclass(frozen=True)
class L1Lines:
    """The approved first-language (Korean) lines of a graded step, quoted verbatim when `l1_support` is `hints` (TUT-D19).
    Realization parameters: frozen with the plan, never read by `decide`."""

    instruction: str | None = None
    meaning_cue: str | None = None
    reexplain: str | None = None

    def __post_init__(self) -> None:
        for line in (self.instruction, self.meaning_cue, self.reexplain):
            if line is not None and (not isinstance(line, str) or not line.strip()):
                raise ValueError("a first-language line is a non-empty text")


@dataclass(frozen=True)
class Step:
    """One step of the plan: `o` is the objective of an `Elicit`, a `Check` and a concealing `Narrate`, and nothing else."""

    kind: StepKind
    o: ObjectiveId | None = None
    conceals: bool = False
    l1: L1Lines | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, StepKind):
            raise ValueError("a step has a kind")
        if not isinstance(self.conceals, bool) or (self.conceals and self.kind is not StepKind.NARRATE):
            raise ValueError("only a story can conceal a word")
        needs = self.kind in GRADED or self.conceals
        if needs != (self.o is not None) or (self.o is not None and not isinstance(self.o, ObjectiveId)):
            raise ValueError("a graded step and a concealing story have an objective, no other step does")
        if self.l1 is not None and not isinstance(self.l1, L1Lines):
            raise ValueError("a step's first-language lines are L1Lines")


@dataclass(frozen=True)
class Word:
    """An objective of the plan, or a held-out one, with the lexeme spec that says when a text names it."""

    o: ObjectiveId
    leak: LeakSpec

    def __post_init__(self) -> None:
        if not isinstance(self.o, ObjectiveId) or not isinstance(self.leak, LeakSpec):
            raise ValueError("a word is an objective and its leak spec")


@dataclass(frozen=True)
class PlanParams:
    """TUT-D6's parameters (the names of `curriculum.contracts.PlanParams`): H hint levels, R redirects, F frustration
    threshold, B the active budget, Wr the wrap-up reserve and G the discard gap (seconds). WF4 checks their values."""

    hint_levels: int = 3
    redirects: int = 2
    frustration_threshold: int = 3
    budget_s: int = 720
    wrap_up_reserve_s: int = 60
    discard_gap_s: int = 30
    l1_support: str = "none"  # a realization parameter (TUT-D19): none or hints

    def __post_init__(self) -> None:
        numbers = (self.hint_levels, self.redirects, self.frustration_threshold, self.budget_s, self.wrap_up_reserve_s,
                   self.discard_gap_s)
        if not all(is_int(number) for number in numbers) or self.l1_support not in ("none", "hints"):
            raise ValueError("plan parameters are whole numbers, and l1_support is none or hints")


@dataclass(frozen=True)
class Fallback:
    """A pre-approved text (`003-curriculum`) for a move of a step (`step` is its index), or for a move that belongs to no
    step (`step` is `None`: `WrapUp`, `ReEngage`). A `Hint` has one per level."""

    step: int | None
    move: MoveType
    level: int | None
    text: str = field(repr=False)
    verdict: VerdictRef

    def __post_init__(self) -> None:
        if self.step is not None and (not is_int(self.step) or self.step < 0):
            raise ValueError("a fallback's step is an index of the plan")
        if not isinstance(self.move, MoveType) or (self.step is None and self.move not in SESSION_MOVES):
            raise ValueError("a fallback without a step is for the closing and resume moves")
        has_level = self.level is not None
        if (self.move is MoveType.HINT) != has_level or (has_level and (not is_int(self.level) or self.level < 1)):
            raise ValueError("a hint fallback has a level from 1, no other fallback has one")
        if not isinstance(self.text, str) or not self.text.strip() or not isinstance(self.verdict, VerdictRef):
            raise ValueError("a fallback is a text and its verdict")

    @property
    def key(self) -> tuple[int | None, MoveType, int | None]:
        return (self.step, self.move, self.level)

    @property
    def where(self) -> str:
        """Where it is, for a refusal that never quotes the text."""
        return describe(*self.key)


@dataclass(frozen=True)
class SessionPlan:
    steps: tuple[Step, ...]
    words: tuple[Word, ...]  # the objectives of the steps, `O ∪ Rv`, each once
    held_out: tuple[Word, ...] = ()  # `008-outcomes`: empty for a learner who is not in the pilot
    params: PlanParams = PlanParams()
    fallbacks: tuple[Fallback, ...] = ()

    def __post_init__(self) -> None:
        for name in ("steps", "words", "held_out", "fallbacks"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not all(isinstance(step, Step) for step in self.steps) or not isinstance(self.params, PlanParams):
            raise ValueError("a plan has steps and parameters")
        if not all(isinstance(w, Word) for w in (*self.words, *self.held_out)):
            raise ValueError("the words of a plan are Words")
        if len(self._leak) != len(self.words) or set(self._leak) != {s.o for s in self.steps if s.o is not None}:
            raise ValueError("the words of a plan are exactly the objectives of its steps, each once")
        if not all(isinstance(f, Fallback) and (f.step is None or f.step < len(self.steps)) for f in self.fallbacks):
            raise ValueError("a fallback is for a step of the plan")
        if len({f.key for f in self.fallbacks}) != len(self.fallbacks):
            raise ValueError("a plan has one fallback for each move of a step")

    @cached_property
    def _leak(self) -> dict[ObjectiveId, LeakSpec]:
        return {w.o: w.leak for w in self.words}

    @cached_property
    def _fallback(self) -> dict[tuple[int | None, MoveType, int | None], Fallback]:
        return {f.key: f for f in self.fallbacks}

    @cached_property
    def new_objectives(self) -> frozenset[ObjectiveId]:
        """`O`: the objectives that have an `Elicit` step (new words)."""
        return frozenset(s.o for s in self.steps if s.kind is StepKind.ELICIT and s.o is not None)

    @cached_property
    def review_objectives(self) -> frozenset[ObjectiveId]:
        """`Rv`: the objectives of `Check` steps that are not new (words of an earlier session)."""
        return frozenset(s.o for s in self.steps if s.kind is StepKind.CHECK and s.o is not None) - self.new_objectives

    def leak(self, o: ObjectiveId) -> LeakSpec:
        return self._leak[o]

    def elicit_index(self, o: ObjectiveId | None) -> int | None:
        """The index of the `Elicit` of `o`; none when it has none (a step with no objective has no `Elicit`)."""
        return next((j for j, s in enumerate(self.steps) if s.kind is StepKind.ELICIT and s.o == o), None)

    def fallback(self, step: int | None, move: MoveType, level: int | None = None) -> Fallback | None:
        return self._fallback.get((step, move, level))


# --- what is concealed where, computed along the plan (data-model §6, WF5) -------------------------------------------


def hidden_objectives(plan: SessionPlan, step: int | None, move: MoveType) -> frozenset[ObjectiveId]:
    """The objectives a text for `move` at `step` must not name, by the plan alone: the words whose `Elicit` is not resolved
    yet, and a graded step's own word until the move that resolves its question. Passing an `Elicit` step always introduces
    its objective, so this equals `concealed(s)` of the envelope in every state at that step. A move that belongs to no step
    (`WrapUp`, `ReEngage`) may be committed anywhere, so it must name no word of the plan."""
    if step is None:
        return frozenset(plan.new_objectives | plan.review_objectives)
    here = plan.steps[step]
    hidden = {s.o for s in plan.steps[step + 1:] if s.kind is StepKind.ELICIT and s.o is not None}  # the `Elicit` of this step is passed
    if here.kind in GRADED and move not in RESOLVING_MOVES and here.o is not None:
        hidden.add(here.o)  # a graded step's own word, until the move that resolves its question
    return frozenset(hidden)


def static_forbidden(plan: SessionPlan, step: int | None, move: MoveType) -> tuple[LeakSpec, ...]:
    """The lexeme specs a text for `move` at `step` must not leak: the hidden words and every held-out word."""
    return (*(plan.leak(o) for o in sorted(hidden_objectives(plan, step, move))), *(w.leak for w in plan.held_out))


# --- WF1 to WF5 ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    """One way a plan breaks WF1 to WF5: the rule and where (an objective, a step, a fallback); never a text."""

    wf: str
    where: str

    def __str__(self) -> str:
        return f"{self.wf} {self.where}"


def problems(plan: SessionPlan) -> tuple[Problem, ...]:
    """Every violation of WF1 to WF5 in the plan; none means well-formed."""
    return (*_wf1(plan), *_wf2(plan), *_wf3(plan), *_wf4(plan), *_wf5(plan))


def _wf1(plan: SessionPlan) -> list[Problem]:
    """Every objective that has an `Elicit` has exactly one."""
    elicits = [s.o for s in plan.steps if s.kind is StepKind.ELICIT and s.o is not None]
    return [Problem("WF1", str(o)) for o in sorted({o for o in elicits if elicits.count(o) > 1})]


def _wf2(plan: SessionPlan) -> list[Problem]:
    """A `Check` of a new word comes after its `Elicit`; a concealing story comes before it."""
    found = []
    for j, step in enumerate(plan.steps):
        first = plan.elicit_index(step.o)
        if step.kind is StepKind.CHECK and first is not None and not first < j:
            found.append(Problem("WF2", f"step {j}"))
        if step.conceals and (first is None or not j < first):
            found.append(Problem("WF2", f"step {j}"))
    return found


def _wf3(plan: SessionPlan) -> list[Problem]:
    """No lexeme is shared between the held-out words and the plan's, and no two objectives share one."""
    words = [(w.o, normalize(w.leak.lexeme)) for w in plan.words]
    lexemes = [lexeme for _, lexeme in words]
    held = {normalize(w.leak.lexeme) for w in plan.held_out}
    return [Problem("WF3", str(o)) for o, lexeme in words if lexemes.count(lexeme) > 1 or lexeme in held]


def _wf4(plan: SessionPlan) -> list[Problem]:
    p = plan.params
    checks = (
        ("steps", len(plan.steps) >= 1), ("hint_levels", p.hint_levels >= 1), ("redirects", p.redirects >= 0),
        ("frustration_threshold", p.frustration_threshold >= 1),
        ("budget", p.budget_s > p.wrap_up_reserve_s >= 0), ("discard_gap", p.discard_gap_s >= 0),
    )
    return [Problem("WF4", name) for name, holds in checks if not holds]


def required_fallbacks(plan: SessionPlan) -> list[tuple[int | None, MoveType, int | None]]:
    """The fallbacks a plan must carry: for every step the moves it can produce (`003-curriculum`: `step_moves`), and the
    two moves that belong to no step."""
    p = plan.params
    keys: list[tuple[int | None, MoveType, int | None]] = []
    for j, step in enumerate(plan.steps):
        if step.kind in (StepKind.NARRATE, StepKind.RECAP):
            keys.append((j, STEP_MOVE[step.kind], None))
        elif step.kind is StepKind.ASK_OPEN:
            keys += [(j, MoveType.ASK_OPEN, None), (j, MoveType.ACKNOWLEDGE, None)]
        else:
            keys.append((j, MoveType.ASK, None))
            keys += [(j, MoveType.HINT, level) for level in range(1, p.hint_levels + 1)]
            keys += [(j, MoveType.REDIRECT, None)] if p.redirects > 0 else []
            keys += [(j, MoveType.REVEAL, None), (j, MoveType.CONFIRM, None), (j, MoveType.ACKNOWLEDGE, None)]
    return keys + [(None, move, None) for move in SESSION_MOVES]


def _wf5(plan: SessionPlan) -> list[Problem]:
    """Every fallback is there, carries a `Preapproved` verdict for its exact text, and leaks no word hidden at its step."""
    found = [Problem("WF5", f"missing {describe(*key)}") for key in required_fallbacks(plan) if plan.fallback(*key) is None]
    for f in plan.fallbacks:
        if f.verdict.kind != "Preapproved":
            found.append(Problem("WF5", f"{f.where} is not pre-approved"))
        if f.verdict.text_hash != text_hash(f.text):
            found.append(Problem("WF5", f"{f.where} has another text's verdict"))
        if any(leaks(f.text, spec) for spec in static_forbidden(plan, f.step, f.move)):
            found.append(Problem("WF5", f"{f.where} leaks a word"))
    return found
