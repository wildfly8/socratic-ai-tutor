"""A synthetic group plan for the golden scenarios and the console's fake class: five phases, a four-rung ladder, the plan-level cues
and the safe-response scripts, every text pre-approved and bound to its hash. It has no `EchoChild` move: the evaluation's contract
forbids Lumi to repeat a child's words, so the golden class never echoes. Invented words only; the content of a real plan is `003`'s."""

from __future__ import annotations

from arkacademy.facilitation.domain import (
    GroupParams,
    GroupPlan,
    Line,
    MoveKind,
    MovePlan,
    Phase,
    PhaseKind,
    PhaseMode,
    PlanRef,
    TurnPattern,
    VerdictRef,
    text_hash,
)

POLICY = "policy-synthetic-1"
PLAN_REF = PlanRef("group-plan-synthetic", 1, "b" * 64)


def line(text: str, language: str = "en") -> Line:
    h = text_hash(text) or ""
    return Line(language, text, VerdictRef(f"verdict-{h[:12]}", h, POLICY, "Preapproved"))


def move(move_id: str, kind: MoveKind, text: str) -> MovePlan:
    return MovePlan(move_id, kind, (line(text),))


def _phase_moves(tag: str) -> tuple[MovePlan, ...]:
    return (
        move(f"{tag}-intro", MoveKind.PHASE_INTRO, f"Welcome to {tag}."),
        move(f"{tag}-prompt", MoveKind.PROMPT_ROOM, "Who can tell us something?"),
        move(f"{tag}-call", MoveKind.CALL_AND_RESPONSE, "Say it with me!"),
        move(f"{tag}-praise", MoveKind.PRAISE_GROUP, "Nice work, everyone."),
        move(f"{tag}-invite", MoveKind.INVITE, "{nickname}, would you like to try? It is fine to pass."),
        move(f"{tag}-pair", MoveKind.PAIR_PROMPT, "Tell your partner one thing."),
    )


def synthetic_plan(params: GroupParams | None = None) -> GroupPlan:
    phases = (
        Phase(
            "warm",
            PhaseKind.WARM_UP,
            240,
            PhaseMode.WHOLE,
            TurnPattern.ROOM_ONLY,
            ("warm-prompt", "warm-call"),
            _phase_moves("warm"),
            ("apple",),
        ),
        Phase(
            "act1",
            PhaseKind.ACTIVITY,
            900,
            PhaseMode.WHOLE,
            TurnPattern.ROUND_ROBIN,
            ("act1-prompt", "act1-praise"),
            _phase_moves("act1"),
            ("apple", "banana"),
        ),
        Phase(
            "act2",
            PhaseKind.ACTIVITY,
            600,
            PhaseMode.BREAKOUT,
            TurnPattern.PAIR_PROMPTS,
            ("act2-pair", "act2-prompt"),
            _phase_moves("act2"),
            ("banana",),
        ),
        Phase(
            "review",
            PhaseKind.REVIEW,
            480,
            PhaseMode.WHOLE,
            TurnPattern.ROUND_ROBIN,
            ("review-prompt",),
            _phase_moves("review"),
            ("apple",),
        ),
        Phase(
            "close",
            PhaseKind.CLOSE,
            120,
            PhaseMode.WHOLE,
            TurnPattern.ROOM_ONLY,
            (),
            (move("close-intro", MoveKind.PHASE_INTRO, "Time to finish."),),
        ),
    )
    ladder = (
        move("lad-1", MoveKind.RE_ANCHOR, "Let us come back together."),
        move("lad-2", MoveKind.RE_ANCHOR, "Show me a hand signal."),
        move("lad-3", MoveKind.RE_ANCHOR, "Let us ask the teacher."),
        move("lad-4", MoveKind.HAND_BACK, "Your teacher will take it from here."),
    )
    common = (
        move("wait", MoveKind.WAIT_CUE, "Take your time."),
        move("resume", MoveKind.RESUME_CUE, "Welcome back, everyone."),
        move("wrap", MoveKind.WRAP_UP, "Let us wrap up."),
        move("bye", MoveKind.GOODBYE, "Goodbye, see you soon."),
    )
    safe = (
        move("grp.safe.room", MoveKind.SAFE_RESPONSE, "Let us all take a breath."),
        move("grp.safe.pause", MoveKind.SAFE_RESPONSE, "Let us pause for a moment."),
    )
    return GroupPlan(phases, ladder, common, safe, params or GroupParams())
