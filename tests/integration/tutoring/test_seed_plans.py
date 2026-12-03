"""WF5 over the seed plans that `003-curriculum` publishes (tasks.md T048, the assembler's mapping, written here as a test): each
published plan, mapped onto a `SessionPlan`, is well-formed (WF1 to WF5), so every fallback it carries passes the leak guard of the step
it belongs to (TUT-I6, TUT-P3 S-P3.2). The mapping is the assembler's to build; this is what it must preserve."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.contracts.types import ItemRef, ProgressView
from socratic_ai_tutor.tutoring.domain import (
    Fallback,
    L1Lines,
    MoveType,
    ObjectiveId,
    PlanParams,
    SessionPlan,
    Step,
    StepKind,
    VerdictRef,
    Word,
    problems,
)
from tests.integration.curriculum.rig import Rig
from tests.integration.curriculum.test_content_files import imported

KINDS = {"narrate": StepKind.NARRATE, "ask_open": StepKind.ASK_OPEN, "elicit": StepKind.ELICIT, "check": StepKind.CHECK,
         "recap": StepKind.RECAP}
MOVES = {"narrate": MoveType.NARRATE, "ask_open": MoveType.ASK_OPEN, "acknowledge": MoveType.ACKNOWLEDGE, "ask": MoveType.ASK,
         "redirect": MoveType.REDIRECT, "reveal": MoveType.REVEAL, "confirm": MoveType.CONFIRM, "recap": MoveType.RECAP,
         "wrap_up": MoveType.WRAP_UP, "re_engage": MoveType.RE_ENGAGE}


def objective(ref: ItemRef) -> ObjectiveId:
    return ObjectiveId(ref.item_id, ref.version)


def fallback(step: int | None, name: str, published) -> Fallback:
    level = int(name[4:]) if name.startswith("hint") else None
    move = MoveType.HINT if level else MOVES[name]
    judged = VerdictRef(published.verdict_ref, published.text_hash, "policy-seed", "Preapproved")
    return Fallback(step, move, level, published.text, judged)


def session_plan(rig: Rig, published) -> SessionPlan:
    """What the assembler does for a plan with no held-out word: the steps, the words with their leak specs, the parameters, the
    fallbacks of every step and of the two moves that belong to none."""
    steps = []
    for s in published.steps:
        lines = None if s.l1_lines is None else L1Lines(None, None, None)
        steps.append(Step(KINDS[s.kind], objective(s.item_ref) if s.item_ref else None, s.kind == "narrate" and s.item_ref is not None, lines))
    refs = sorted({s.item_ref for s in published.steps if s.item_ref}, key=lambda r: r.item_id)
    items = {i.ref: i for i in rig.reader.items(refs)}
    p = published.params
    fallbacks = [fallback(j, name, fb) for j, by_move in published.fallbacks.items() for name, fb in by_move.items()]
    fallbacks += [fallback(None, name, fb) for name, fb in published.session_fallbacks.items()]
    return SessionPlan(tuple(steps), tuple(Word(objective(r), items[r].leak_spec) for r in refs), (),
                       PlanParams(p.hint_levels, p.redirects, p.frustration_threshold, p.budget_s, p.wrap_up_reserve_s,
                                  p.discard_gap_s, p.l1_support), tuple(fallbacks))


@pytest.mark.invariant("TUT-I6", "integration")
@pytest.mark.invariant("TUT-P3", "integration")
def test_the_seed_plans_published_by_the_curriculum_are_well_formed_for_a_session() -> None:
    rig, report = imported()
    assert report.errors == []
    seen = 0
    for plan_id in ("plan-1", "plan-2"):
        rig.approve_all(plan_id, 1)
        assert rig.workflow.submit(plan_id, 1).status.value == "in_review"
        assert rig.workflow.publish(plan_id, 1).status.value == "published"
    progress = ProgressView()
    for _ in range(2):
        published = rig.reader.next_plan("course-1", progress)
        plan = session_plan(rig, published)
        assert problems(plan) == (), (published.ref.plan_id, [str(p) for p in problems(plan)])
        seen += len(plan.fallbacks)
        progress = ProgressView(frozenset({published.ref.plan_id}), frozenset(progress.introduced_items | {s.item_ref.item_id for s in published.steps if s.item_ref}))
    assert seen > 30
