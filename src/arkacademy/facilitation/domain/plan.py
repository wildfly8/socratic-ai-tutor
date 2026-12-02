"""The frozen group plan and its well-formedness WF1 to WF5 (specs/011-facilitation data-model.md §2; FAC-D7).

`OpenClass` carries the plan; it never changes during the class. It is `003-curriculum`'s published group activity plan: the
phases with their time boxes and pre-approved moves, the re-anchoring ladder, the plan-level cues, the safe-response scripts of
`005-safety` and the parameters. `problems(plan)` lists what is wrong with a plan (empty: well formed); `decide(OpenClass)` refuses
a plan that has any.

The language of each phase (`Phase.language`) is a realization parameter, frozen with the plan and never read by `decide`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from arkacademy.shared.ids import is_valid_id, require_id
from arkacademy.shared.lexicon import LeakSpec, leaks

from .values import (
    ADDRESSED_KINDS,
    OWN_SLOT,
    SAFE_SCRIPTS,
    SCRIPT_KINDS,
    SLOT,
    SLOT_KINDS,
    MoveKind,
    VerdictRef,
    is_int,
    is_sha256,
    text_hash,
)

LANGUAGES = frozenset({"en", "ko"})
REALIZATION_LANGUAGES = frozenset({"ko", "en", "mixed"})


@dataclass(frozen=True)
class PlanRef:
    """The published plan this plan came from: its id, version and content hash (recorded with the class)."""

    plan_id: str
    version: int
    content_hash: str

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("a plan version is a positive integer")
        if not is_sha256(self.content_hash):
            raise ValueError("a plan's content hash is a SHA-256")


@dataclass(frozen=True)
class GroupParams:
    """The plan's parameters (data-model §2; the defaults are proposed, FAC-Q11). Times are seconds; `*_pct` are whole percents,
    so that no rule compares floats. `tau` is the attribution threshold, frozen with the plan (FAC-I6 S3)."""

    budget_s: int = 2700  # B
    wrap_up_reserve_s: int = 120  # Wr
    cap: int = 6  # children per room, k = cap
    max_declines: int = 2  # D
    turn_window_s: int = 8
    longest_silence_s: int = 20  # T_s
    max_speech_s: int = 20
    rung_window_s: int = 20
    clear_window_s: int = 60
    ack_timeout_s: int = 30
    teacher_hold_s: int = 3  # the floor stays the teacher's this long after a teacher utterance
    tau: float = 0.80
    deadman_s: int = 15  # R
    realize_attempts: int = 2  # k_r
    dominance_min_children: int = 3
    dominance_window: int = 8
    dominance_pct: int = 50  # more than
    silence_s: int = 30
    off_topic_window: int = 6
    off_topic_pct: int = 50  # at least
    overrun_pct: int = 125  # past this share of the phase's budget

    def _positive(self) -> tuple[int, ...]:
        return (self.budget_s, self.wrap_up_reserve_s, self.cap, self.max_declines, self.turn_window_s, self.longest_silence_s,
                self.max_speech_s, self.rung_window_s, self.clear_window_s, self.ack_timeout_s, self.teacher_hold_s,
                self.deadman_s, self.realize_attempts, self.dominance_min_children, self.dominance_window, self.dominance_pct,
                self.silence_s, self.off_topic_window, self.off_topic_pct, self.overrun_pct)


@dataclass(frozen=True)
class Line:
    """One approved wording of a move: `language` (`en` or `ko`), the exact `text` and the verdict bound to its SHA-256."""

    language: str
    text: str = field(repr=False)
    verdict: VerdictRef


@dataclass(frozen=True)
class MovePlan:
    """A pre-approved move: its id, its kind and its approved lines (a text may hold the `{nickname}` slot of an `Invite`,
    `ReleaseTurn` or `EchoChild`)."""

    move_id: str
    kind: MoveKind
    lines: tuple[Line, ...]

    def __post_init__(self) -> None:
        require_id(self.move_id, "a move id")


class PhaseKind(StrEnum):
    WARM_UP = "WarmUp"
    ACTIVITY = "Activity"
    REVIEW = "Review"
    CLOSE = "Close"


class PhaseMode(StrEnum):
    WHOLE = "Whole"
    BREAKOUT = "Breakout"


class TurnPattern(StrEnum):
    ROOM_ONLY = "RoomOnly"
    ROUND_ROBIN = "RoundRobin"
    PAIR_PROMPTS = "PairPrompts"


@dataclass(frozen=True)
class Phase:
    """`{id, kind, budgetS, mode, turnPattern, script, moves}`: `script` is the ordered list of move ids of one round, `moves` the
    pre-approved moves the phase may use, `items` the activity's plan items a move may refer to, `conceals` the words the phase
    hides (no committed text may say them, `003` CUR-I2)."""

    phase_id: str
    kind: PhaseKind
    budget_s: int
    mode: PhaseMode
    turn_pattern: TurnPattern
    script: tuple[str, ...]
    moves: tuple[MovePlan, ...]
    items: tuple[str, ...] = ()
    conceals: tuple[LeakSpec, ...] = ()
    barge_in: bool = True  # a child's sustained speech yields Lumi (VOX-I5) when the activity allows it
    language: str = "en"  # realization only


@dataclass(frozen=True)
class GroupPlan:
    """The plan: `phases`, the `ladder` of re-anchoring moves (the last is the `HandBack`), the plan-level `common` moves
    (`WaitCue`, `ResumeCue`, `WrapUp`, `Goodbye`), the safe-response `scripts` of `005` and the parameters. `realizable` are the
    kinds a model may word; everything else is a pre-approved text (FAC-D2)."""

    phases: tuple[Phase, ...]
    ladder: tuple[MovePlan, ...]
    common: tuple[MovePlan, ...]
    scripts: tuple[MovePlan, ...] = ()
    params: GroupParams = field(default_factory=GroupParams)
    realizable: frozenset[MoveKind] = frozenset({MoveKind.INVITE, MoveKind.PROMPT_ROOM, MoveKind.PRAISE_GROUP})

    def find(self, phase: int, move_id: str) -> MovePlan | None:
        """The pre-approved move `move_id` the phase `phase` may use: its own, the ladder's, a plan-level one or a safe script."""
        pools = (self.phases[phase].moves if 0 <= phase < len(self.phases) else (), self.ladder, self.common, self.scripts)
        for pool in pools:
            for move in pool:
                if move.move_id == move_id:
                    return move
        return None

    def of_kind(self, phase: int, kind: MoveKind) -> MovePlan | None:
        """The first pre-approved move of `kind` in the phase, else the plan's."""
        for pool in (self.phases[phase].moves if 0 <= phase < len(self.phases) else (), self.common, self.scripts):
            for move in pool:
                if move.kind is kind:
                    return move
        return None

    def script_for(self, script_id: str) -> MovePlan | None:
        for move in self.scripts:
            if move.move_id == script_id:
                return move
        return None


@dataclass(frozen=True)
class Problem:
    """One way a plan is not well formed: the rule (`WF1` to `WF5`) and where."""

    wf: str
    where: str

    def __str__(self) -> str:
        return f"{self.wf} {self.where}"


def _pools(plan: GroupPlan) -> list[tuple[str, tuple[MovePlan, ...]]]:
    pools = [(f"phase {p.phase_id}", p.moves) for p in plan.phases]
    return [*pools, ("ladder", plan.ladder), ("common", plan.common), ("scripts", plan.scripts)]


def _wf1(plan: GroupPlan, out: list[Problem]) -> None:
    p = plan.params
    if not all(is_int(v) and v > 0 for v in p._positive()):
        out.append(Problem("WF1", "every parameter is a positive integer"))
        return
    if p.budget_s <= p.wrap_up_reserve_s:
        out.append(Problem("WF1", "the budget exceeds the wrap-up reserve"))
    if len(plan.ladder) < 2:
        out.append(Problem("WF1", "the ladder has at least two rungs"))
    if isinstance(p.tau, bool) or not isinstance(p.tau, int | float) or not 0 < p.tau <= 1:
        out.append(Problem("WF1", "tau is above 0 and at most 1"))


def _wf2(plan: GroupPlan, out: list[Problem]) -> None:
    phases = plan.phases
    ids = [p.phase_id for p in phases]
    if not all(is_valid_id(i) for i in ids) or len(set(ids)) != len(ids):
        out.append(Problem("WF2", "phase ids are distinct identifiers"))
    kinds = [p.kind for p in phases]
    if len(phases) < 3 or kinds[0] is not PhaseKind.WARM_UP or kinds[-1] is not PhaseKind.CLOSE:
        out.append(Problem("WF2", "the phases run WarmUp, activities and reviews, Close"))
    elif any(k not in (PhaseKind.ACTIVITY, PhaseKind.REVIEW) for k in kinds[1:-1]):
        out.append(Problem("WF2", "between the warm-up and the close there are activities and reviews only"))
    if any(not is_int(p.budget_s) or p.budget_s <= 0 for p in phases):
        out.append(Problem("WF2", "every phase has a positive budget"))
    elif plan.params.budget_s > plan.params.wrap_up_reserve_s and sum(p.budget_s for p in phases) > (
            plan.params.budget_s - plan.params.wrap_up_reserve_s):
        out.append(Problem("WF2", "the budgets sum to at most the class budget less the reserve"))
    for p in phases:
        if p.mode is PhaseMode.BREAKOUT and p.kind is not PhaseKind.ACTIVITY:
            out.append(Problem("WF2", f"phase {p.phase_id} is a breakout but not an activity"))
        if p.language not in REALIZATION_LANGUAGES:
            out.append(Problem("WF2", f"phase {p.phase_id} has an unknown language"))


def _wf3(plan: GroupPlan, out: list[Problem]) -> None:
    ladder = plan.ladder
    if not ladder or ladder[-1].kind is not MoveKind.HAND_BACK or any(m.kind is MoveKind.HAND_BACK for m in ladder[:-1]):
        out.append(Problem("WF3", "the ladder ends in one HandBack and has no other"))
    if any(m.kind is not MoveKind.RE_ANCHOR for m in ladder[:-1]):
        out.append(Problem("WF3", "every rung before the last is a ReAnchor"))


def _wf4(plan: GroupPlan, out: list[Problem]) -> None:
    for kind in (MoveKind.WAIT_CUE, MoveKind.RESUME_CUE, MoveKind.WRAP_UP, MoveKind.GOODBYE):
        if not any(m.kind is kind for m in plan.common):
            out.append(Problem("WF4", f"the plan has no {kind.value}"))
    for script in plan.scripts:
        if script.move_id not in SAFE_SCRIPTS or script.kind is not MoveKind.SAFE_RESPONSE:
            out.append(Problem("WF4", f"{script.move_id} is not a safe-response script of 005"))
    for index, p in enumerate(plan.phases):
        where = f"phase {p.phase_id}"
        own = {m.move_id: m for m in p.moves}
        if len(own) != len(p.moves):
            out.append(Problem("WF4", f"{where} repeats a move id"))
        if not any(m.kind is MoveKind.PHASE_INTRO for m in p.moves):
            out.append(Problem("WF4", f"{where} has no PhaseIntro"))
        if any(sid not in own or own[sid].kind not in SCRIPT_KINDS for sid in p.script):
            out.append(Problem("WF4", f"{where}: the script names a move the phase lacks or one that is not a script kind"))
        if p.kind is not PhaseKind.CLOSE and not p.script:
            out.append(Problem("WF4", f"{where} has an empty script"))
        needed = {TurnPattern.ROUND_ROBIN: MoveKind.INVITE, TurnPattern.PAIR_PROMPTS: MoveKind.PAIR_PROMPT}.get(p.turn_pattern)
        if needed is not None and p.kind is not PhaseKind.CLOSE and plan.of_kind(index, needed) is None:  # a room-only phase needs a script
            out.append(Problem("WF4", f"{where} has no pre-approved {needed.value} for its turn pattern"))
    ids = [m.move_id for _, pool in _pools(plan)[len(plan.phases):] for m in pool]
    if len(set(ids)) != len(ids):
        out.append(Problem("WF4", "plan-level move ids repeat"))


def _wf5(plan: GroupPlan, out: list[Problem]) -> None:
    every_conceal = [spec for p in plan.phases for spec in p.conceals]
    for index, (where, pool) in enumerate(_pools(plan)):
        own = plan.phases[index].conceals if index < len(plan.phases) else tuple(every_conceal)
        for move in pool:
            if not move.lines or any(line.language not in LANGUAGES for line in move.lines):
                out.append(Problem("WF5", f"{where}: {move.move_id} has no approved line or an unknown language"))
            for line in move.lines:
                label = f"{where}: {move.move_id}/{line.language}"
                if (not isinstance(line.text, str) or not line.text.strip() or text_hash(line.text) != line.verdict.text_hash
                        or line.verdict.kind != "Preapproved"):
                    out.append(Problem("WF5", f"{label} is not Preapproved and bound to its exact text"))
                    continue
                bare = line.text.replace(SLOT, "").replace(OWN_SLOT, "")
                if ((SLOT in line.text and move.kind not in SLOT_KINDS) or (OWN_SLOT in line.text and move.kind is not MoveKind.ECHO_CHILD)
                        or "{" in bare or "}" in bare):
                    out.append(Problem("WF5", f"{label} names a child outside the slot of an invitation"))
                if move.kind in ADDRESSED_KINDS and SLOT not in line.text and move.kind is MoveKind.INVITE:
                    out.append(Problem("WF5", f"{label} does not carry the addressee's slot"))
                if any(leaks(bare, spec) for spec in own):
                    out.append(Problem("WF5", f"{label} says a concealed word"))


def problems(plan: GroupPlan) -> tuple[Problem, ...]:
    """Every way `plan` is not well formed (WF1 to WF5); empty when it is."""
    out: list[Problem] = []
    if not isinstance(plan, GroupPlan):
        return (Problem("WF1", "that is not a plan"),)
    _wf1(plan, out)
    _wf2(plan, out)
    _wf3(plan, out)
    _wf4(plan, out)
    _wf5(plan, out)
    return tuple(out)
