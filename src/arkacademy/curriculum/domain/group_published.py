"""The published language of group activity plans and the one structural check of them (specs/003-curriculum
contracts/facilitation-moves.md; CUR-D20, CUR-D21, CUR-D23, CUR-D24, FR-CUR-10, FR-CUR-13).

Plain immutable data that `011-facilitation` reads: a `PublishedGroupPlan` (phases with time boxes, activities, the words, the facilitation
moves with their Korean and English texts, the re-anchoring ladder, the persona's lines and the teacher guide) and `well_formed(plan)`, the
one pure function that `Publish` calls on a plan's content and that `011`'s `OpenClass` calls again on the published plan at runtime, so
that a published plan is always one that `OpenClass` accepts (a contract test). It is the domain's pure module (the standard library and the
shared kernel only), re-exported by `contracts/group.py`, because the architecture test lets a domain import nothing else.

Every text is a DRAFT until the owner approves it (CUR-D25): `PublishedGroupPlan.drafts` names the texts that carry the mark.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from arkacademy.shared.lexicon import LeakSpec

from .item import ItemRef

__all__ = [
    "ACTIVITY_KINDS",
    "GROUP_SAFE_SCRIPT_IDS",
    "LADDER_RUNG_KINDS",
    "NICKNAME_KINDS",
    "OWN_WORDS_KINDS",
    "ActivityKind",
    "FacilitationMove",
    "GroupPlanParams",
    "MoveKind",
    "MoveText",
    "PersonaLines",
    "Phase",
    "PhaseKind",
    "PhaseMode",
    "Problem",
    "PublishedGroupPlan",
    "TeacherGuideRef",
    "TurnPattern",
    "slots_of",
    "well_formed",
    "words",
]

GROUP_SAFE_SCRIPT_IDS = (  # `005-safety`'s scripts, named by id in a plan and never authored here (a contract test pins the two lists)
    "grp.safe.room", "grp.safe.pause", "grp.safe.handback", "grp.safe.breakout_end", "grp.safe.limit")

_SLOT = re.compile(r"\{([A-Za-z_]+)\}")
SLOT_NAMES = ("word", "nickname", "own")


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


class ActivityKind(StrEnum):
    """The closed list of kinds of group play (CUR-D20)."""

    CALL_AND_RESPONSE = "call_and_response"
    PAIR_PROMPT = "pair_prompt"
    HAND_SIGNAL = "hand_signal"
    SONG = "song"


ACTIVITY_KINDS = tuple(kind.value for kind in ActivityKind)


class MoveKind(StrEnum):
    """The kinds of move `011` uses (CUR-D21)."""

    PHASE_INTRO = "PhaseIntro"
    PROMPT_ROOM = "PromptRoom"
    CALL_AND_RESPONSE = "CallAndResponse"
    PAIR_PROMPT = "PairPrompt"
    HAND_SIGNAL = "HandSignal"
    PRAISE_GROUP = "PraiseGroup"
    INVITE = "Invite"
    RELEASE_TURN = "ReleaseTurn"
    ECHO_CHILD = "EchoChild"
    WAIT_CUE = "WaitCue"
    RESUME_CUE = "ResumeCue"
    RE_ANCHOR = "ReAnchor"
    HAND_BACK = "HandBack"
    WRAP_UP = "WrapUp"
    GOODBYE = "Goodbye"


NICKNAME_KINDS = frozenset({MoveKind.INVITE, MoveKind.RELEASE_TURN})  # the only kinds that name a child, by `{nickname}` only (CUR-D21)
OWN_WORDS_KINDS = frozenset({MoveKind.ECHO_CHILD})  # the only kind that carries the child's own words, by `{own}`
LADDER_RUNG_KINDS = frozenset({MoveKind.RE_ANCHOR, MoveKind.HAND_BACK})
_ACTIVITY_MOVE = {  # what a phase of each activity kind needs a move of
    ActivityKind.CALL_AND_RESPONSE: MoveKind.CALL_AND_RESPONSE,
    ActivityKind.PAIR_PROMPT: MoveKind.PAIR_PROMPT,
    ActivityKind.HAND_SIGNAL: MoveKind.HAND_SIGNAL,
}
_ROOM_ONLY_KINDS = frozenset({MoveKind.PROMPT_ROOM, MoveKind.CALL_AND_RESPONSE, MoveKind.HAND_SIGNAL})
_PLAN_KINDS = (MoveKind.WAIT_CUE, MoveKind.RESUME_CUE, MoveKind.WRAP_UP, MoveKind.GOODBYE)  # every plan has these
_LANGUAGES = ("ko", "en", "mixed")


@dataclass(frozen=True)
class Problem:
    """One reason a plan is not publishable (or not well-formed): a stable code and where it was found."""

    code: str
    where: str

    def __str__(self) -> str:
        return f"{self.code} {self.where}"


@dataclass(frozen=True)
class MoveText:
    text: str
    text_hash: str  # SHA-256 of the exact text: what the verdict and the approval are bound to
    verdict_ref: str  # `005-safety`'s `Preapproved` verdict; empty before pre-approval


@dataclass(frozen=True)
class FacilitationMove:
    move_id: str
    kind: MoveKind
    texts: Mapping[str, MoveText]  # `ko` first, then `en`
    slots: frozenset[str]  # of `word`, `nickname`, `own`: only where the kind allows (CUR-D21)
    leak_specs: tuple[LeakSpec, ...] = ()  # of the words a `{word}` slot of this move may stand for: where it can conceal a word
    rung: int | None = None  # the ladder's rung (1 to 3 for a re-anchor, the last for the hand-back)
    activity: ActivityKind | None = None  # the activity the move belongs to, when it is one's own


@dataclass(frozen=True)
class Phase:
    phase_id: str
    kind: PhaseKind
    budget_s: int
    mode: PhaseMode
    turn_pattern: TurnPattern
    activity: ActivityKind | None
    items: tuple[ItemRef, ...]  # the words the phase works on: what a `{word}` slot stands for
    conceals: tuple[ItemRef, ...]  # the words not to be said in this phase (and none before it)
    script: tuple[str, ...]  # move ids: one round of the phase, in order
    moves: tuple[FacilitationMove, ...]  # the moves the phase may use (the script's among them)
    language: str = "ko"  # ko, en or mixed: a parameter of realization, never read by `decide`


@dataclass(frozen=True)
class GroupPlanParams:
    """`011` data-model section 2's parameters; the defaults are proposed (FAC-Q11)."""

    class_budget_s: int = 2700  # B
    wrap_up_s: int = 120  # Wr
    cap: int = 6  # children per room
    declined_turns: int = 2  # D
    turn_window_s: int = 8
    silence_s: int = 20  # T_s
    max_speech_s: int = 20
    rung_window_s: int = 20
    clear_window_s: int = 60
    ack_timeout_s: int = 30
    tau: float = 0.8
    deadman_s: int = 15  # R
    realization_attempts: int = 2  # k_r


@dataclass(frozen=True)
class PersonaLines:
    """The only texts that name the facilitator (CUR-D23): a change of the name touches these and their approvals."""

    name: Mapping[str, str]  # ko and en: the working name ("루미", "Lumi") until the owner decides (FAC-Q5)
    intro: Mapping[str, MoveText]
    goodbye: Mapping[str, MoveText]


@dataclass(frozen=True)
class TeacherGuideRef:
    """The guide of the plan version: usage `teacher`, never retrieved for teaching, never spoken (CUR-D24)."""

    asset_ids: Mapping[str, str]  # ko, en
    text_hashes: Mapping[str, str]


@dataclass(frozen=True)
class PublishedGroupPlan:
    plan_id: str
    version: int
    content_hash: str
    course_id: str
    words: tuple[ItemRef, ...]
    phases: tuple[Phase, ...]
    ladder: tuple[str, ...]  # move ids; the last is the hand-back
    moves: tuple[FacilitationMove, ...]  # the plan's whole catalog
    params: GroupPlanParams
    persona: PersonaLines
    guide: TeacherGuideRef
    safe_scripts: tuple[str, ...] = GROUP_SAFE_SCRIPT_IDS  # `005`'s group scripts, by id
    drafts: frozenset[str] = field(default_factory=frozenset)  # the texts that still carry the draft mark (CUR-D25)

    def move(self, move_id: str) -> FacilitationMove | None:
        for found in self.moves:
            if found.move_id == move_id:
                return found
        return None


# --- text slots (CUR-D21) ------------------------------------------------------------------------------------------------


def slots_of(text: str) -> frozenset[str] | None:
    """The slots a text names, or `None` for a text whose braces are not slots (a stray brace, an unknown or empty slot)."""
    stripped = _SLOT.sub("", text)
    if "{" in stripped or "}" in stripped:
        return None
    found = frozenset(_SLOT.findall(text))
    return found if found <= frozenset(SLOT_NAMES) else None


def words(plan: PublishedGroupPlan) -> tuple[ItemRef, ...]:
    """Every item the plan names, so that `011` and `008` can compare it with a held-out set (OUT-D31): its words and the phases'."""
    named = {*plan.words, *(ref for phase in plan.phases for ref in (*phase.items, *phase.conceals))}
    return tuple(sorted(named, key=lambda ref: (ref.item_id, ref.version)))


# --- well_formed (011 data-model section 2, WF1 to WF4) ---------------------------------------------------------------------


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def well_formed(plan: PublishedGroupPlan) -> list[Problem]:
    """The structure of a group plan: the parameters (WF1), the phase order and time boxes (WF2), the ladder (WF3) and a move for every
    kind a turn pattern needs and for the plan's own cues (WF4). Pure, total over any plan, and the same function `Publish` and `011`'s
    `OpenClass` run. No problem is the answer that makes a plan well-formed."""
    found: list[Problem] = []
    params = plan.params
    numbers = (params.class_budget_s, params.wrap_up_s, params.cap, params.declined_turns, params.turn_window_s, params.silence_s,
               params.max_speech_s, params.rung_window_s, params.clear_window_s, params.ack_timeout_s, params.deadman_s,
               params.realization_attempts)
    if not all(_positive(number) for number in numbers) or not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
        found.append(Problem("bad_params", "params"))
    elif params.class_budget_s <= params.wrap_up_s:
        found.append(Problem("budget_reserve", "params"))
    if not (isinstance(params.tau, (int, float)) and not isinstance(params.tau, bool) and 0 < params.tau <= 1):
        found.append(Problem("bad_tau", "params"))
    found += _phase_order(plan)
    found += _ladder(plan)
    found += _phase_moves(plan)
    catalog = {move.move_id for move in plan.moves}
    if len(catalog) != len(plan.moves):
        found.append(Problem("duplicate_move", "moves"))
    present = {move.kind for move in plan.moves}
    found += [Problem("missing_move_kind", kind.value) for kind in _PLAN_KINDS if kind not in present]
    if sorted(plan.safe_scripts) != sorted(GROUP_SAFE_SCRIPT_IDS):
        found.append(Problem("safe_scripts", "plan"))  # the room's safe responses are `005`'s five scripts, named by id
    return found


def _phase_order(plan: PublishedGroupPlan) -> list[Problem]:
    found: list[Problem] = []
    phases = plan.phases
    kinds = [phase.kind for phase in phases]
    if not phases or kinds[0] is not PhaseKind.WARM_UP:
        found.append(Problem("phase_order", "first phase is not the warm-up"))
    if kinds.count(PhaseKind.WARM_UP) > 1 or (phases and PhaseKind.WARM_UP in kinds[1:]):
        found.append(Problem("phase_order", "more than one warm-up"))
    if kinds.count(PhaseKind.CLOSE) != 1:
        found.append(Problem("close_count", "phases"))
    if phases and kinds[-1] is not PhaseKind.CLOSE:
        found.append(Problem("close_not_last", "phases"))
    middle = kinds[1:-1]
    if not any(kind in (PhaseKind.ACTIVITY, PhaseKind.REVIEW) for kind in middle) or any(
            kind not in (PhaseKind.ACTIVITY, PhaseKind.REVIEW) for kind in middle):
        found.append(Problem("phase_order", "activity or review phases between the warm-up and the close"))
    ids = [phase.phase_id for phase in phases]
    if len(set(ids)) != len(ids):
        found.append(Problem("duplicate_phase", "phases"))
    budgets = [phase.budget_s for phase in phases]
    if not all(_positive(budget) and isinstance(budget, int) for budget in budgets):
        found.append(Problem("bad_budget", "phases"))
    elif _positive(plan.params.class_budget_s) and sum(budgets) > plan.params.class_budget_s - plan.params.wrap_up_s:
        found.append(Problem("budget", "phases"))
    return found


def _ladder(plan: PublishedGroupPlan) -> list[Problem]:
    found: list[Problem] = []
    ladder = plan.ladder
    if len(ladder) < 2:
        found.append(Problem("ladder_short", "ladder"))
    moves = [plan.move(move_id) for move_id in ladder]
    for position, (move_id, move) in enumerate(zip(ladder, moves, strict=True), 1):
        if move is None:
            found.append(Problem("unknown_move", f"ladder {move_id}"))
        elif move.kind not in LADDER_RUNG_KINDS:
            found.append(Problem("ladder_kind", f"ladder {move_id}"))
        elif move.rung != position:
            found.append(Problem("ladder_rung", f"ladder {move_id}"))
    hand_backs = [move for move in moves if move is not None and move.kind is MoveKind.HAND_BACK]
    if len(hand_backs) != 1 or not moves or moves[-1] is None or moves[-1].kind is not MoveKind.HAND_BACK:
        found.append(Problem("ladder_end", "ladder"))  # the last rung is the hand-back, and it is the only one
    return found


def _phase_moves(plan: PublishedGroupPlan) -> list[Problem]:
    found: list[Problem] = []
    for phase in plan.phases:
        where = phase.phase_id
        kinds = {move.kind for move in phase.moves}
        available = {move.move_id for move in phase.moves}
        if phase.mode is PhaseMode.BREAKOUT and phase.kind is not PhaseKind.ACTIVITY:
            found.append(Problem("breakout_phase", where))
        if (phase.turn_pattern is TurnPattern.PAIR_PROMPTS) != (phase.mode is PhaseMode.BREAKOUT):
            found.append(Problem("pair_prompts_mode", where))  # a pair prompt runs in a breakout, and a breakout only for it (SAF-D28)
        if phase.language not in _LANGUAGES:
            found.append(Problem("bad_language", where))
        if MoveKind.PHASE_INTRO not in kinds:
            found.append(Problem("missing_move_kind", f"{where} {MoveKind.PHASE_INTRO.value}"))
        if phase.turn_pattern is TurnPattern.ROOM_ONLY and phase.kind is not PhaseKind.CLOSE and not kinds & _ROOM_ONLY_KINDS:
            found.append(Problem("missing_move_kind", f"{where} room"))
        if phase.turn_pattern is TurnPattern.ROUND_ROBIN:
            found += [Problem("missing_move_kind", f"{where} {kind.value}") for kind in (MoveKind.INVITE, MoveKind.RELEASE_TURN)
                      if kind not in kinds]
        if phase.turn_pattern is TurnPattern.PAIR_PROMPTS and MoveKind.PAIR_PROMPT not in kinds:
            found.append(Problem("missing_move_kind", f"{where} {MoveKind.PAIR_PROMPT.value}"))
        if phase.activity is not None:
            wanted = _ACTIVITY_MOVE.get(phase.activity)
            if wanted is not None and wanted not in kinds:
                found.append(Problem("missing_move_kind", f"{where} {wanted.value}"))
            if not any(move.activity is phase.activity for move in phase.moves):
                found.append(Problem("missing_activity_move", where))
            if phase.activity is ActivityKind.PAIR_PROMPT and phase.turn_pattern is not TurnPattern.PAIR_PROMPTS:
                found.append(Problem("activity_pattern", where))
        for move_id in phase.script:
            if move_id not in available:
                found.append(Problem("script_not_in_moves", f"{where} {move_id}"))
        if not phase.script:
            found.append(Problem("empty_script", where))
    return found
