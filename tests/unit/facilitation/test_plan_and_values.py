"""The group plan's well-formedness WF1 to WF5 and the values (specs/011-facilitation data-model.md §1, §2)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from arkacademy.facilitation.domain import (
    Facets,
    Floor,
    FloorKind,
    GroupParams,
    GroupPlan,
    Known,
    Line,
    Move,
    MoveKind,
    MovePlan,
    NicknameRef,
    PhaseKind,
    PhaseMode,
    PlanRef,
    TeacherAction,
    TeacherActionKind,
    Unattributed,
    VerdictRef,
    problems,
    text_hash,
)
from arkacademy.facilitation.domain.values import AttributionSource, OwnUtterance, PlanItem, UnattributedReason, child, lumi
from arkacademy.shared.lexicon import LeakSpec
from tests.property.facilitation.factories import POLICY, line, make_plan, move_plan


def wfs(plan: GroupPlan) -> set[str]:
    return {p.wf for p in problems(plan)}


def test_the_synthetic_plan_is_well_formed() -> None:
    assert problems(make_plan()) == ()
    assert problems(make_plan(conceals=(LeakSpec("banana"),))) == ()


@pytest.mark.parametrize("field", ["budget_s", "cap", "max_declines", "turn_window_s", "longest_silence_s", "silence_s", "overrun_pct"])
def test_wf1_every_parameter_is_positive(field: str) -> None:
    assert "WF1" in wfs(replace(make_plan(), params=GroupParams(**{field: 0})))


def test_wf1_the_budget_exceeds_the_reserve_tau_is_a_confidence_and_the_ladder_has_two_rungs() -> None:
    plan = make_plan()
    assert "WF1" in wfs(replace(plan, params=GroupParams(budget_s=100, wrap_up_reserve_s=100)))
    assert "WF1" in wfs(replace(plan, params=GroupParams(tau=0.0))) and "WF1" in wfs(replace(plan, params=GroupParams(tau=1.5)))
    assert problems(replace(plan, params=GroupParams(tau=1.0))) == ()
    assert "WF1" in wfs(replace(plan, ladder=plan.ladder[-1:]))
    assert any(x.wf == "WF1" for x in problems(replace(plan, params=GroupParams(cap=True))))  # type: ignore[arg-type]


def test_wf2_the_phases_run_warm_up_activities_and_close_within_the_budget() -> None:
    plan = make_plan()
    assert "WF2" in wfs(replace(plan, phases=plan.phases[1:]))  # no warm-up
    assert "WF2" in wfs(replace(plan, phases=plan.phases[:-1]))  # no close
    assert "WF2" in wfs(replace(plan, phases=(*plan.phases, plan.phases[0])))  # two of them, and a repeated id
    assert "WF2" in wfs(replace(plan, phases=(plan.phases[0], plan.phases[-1], plan.phases[-1])))
    big = replace(plan.phases[1], budget_s=3000)
    assert "WF2" in wfs(replace(plan, phases=(plan.phases[0], big, *plan.phases[2:])))
    zero = replace(plan.phases[1], budget_s=0)
    assert "WF2" in wfs(replace(plan, phases=(plan.phases[0], zero, *plan.phases[2:])))
    breakout_review = replace(plan.phases[3], mode=PhaseMode.BREAKOUT)
    assert "WF2" in wfs(replace(plan, phases=(*plan.phases[:3], breakout_review, plan.phases[4])))
    odd = replace(plan.phases[1], language="fr")
    assert "WF2" in wfs(replace(plan, phases=(plan.phases[0], odd, *plan.phases[2:])))
    assert replace(plan.phases[0], kind=PhaseKind.REVIEW).kind is PhaseKind.REVIEW


def test_wf3_the_ladder_ends_in_one_hand_back() -> None:
    plan = make_plan()
    hb = plan.ladder[-1]
    assert "WF3" in wfs(replace(plan, ladder=plan.ladder[:-1]))
    assert "WF3" in wfs(replace(plan, ladder=(hb, *plan.ladder)))
    assert "WF3" in wfs(replace(plan, ladder=(replace(plan.ladder[0], kind=MoveKind.WAIT_CUE), *plan.ladder[1:])))
    assert "WF3" in wfs(replace(plan, ladder=()))


def test_wf4_every_phase_and_the_plan_have_the_moves_the_policy_can_choose() -> None:
    plan = make_plan()
    for kind in (MoveKind.WAIT_CUE, MoveKind.RESUME_CUE, MoveKind.WRAP_UP, MoveKind.GOODBYE):
        assert "WF4" in wfs(replace(plan, common=tuple(m for m in plan.common if m.kind is not kind)))
    no_intro = replace(plan.phases[1], moves=tuple(m for m in plan.phases[1].moves if m.kind is not MoveKind.PHASE_INTRO))
    assert "WF4" in wfs(replace(plan, phases=(plan.phases[0], no_intro, *plan.phases[2:])))
    no_invite = replace(plan.phases[1], moves=tuple(m for m in plan.phases[1].moves if m.kind is not MoveKind.INVITE))
    assert "WF4" in wfs(replace(plan, phases=(plan.phases[0], no_invite, *plan.phases[2:])))
    no_pair = replace(plan.phases[2], moves=tuple(m for m in plan.phases[2].moves if m.kind is not MoveKind.PAIR_PROMPT), script=("act2-prompt",))
    assert "WF4" in wfs(replace(plan, phases=(*plan.phases[:2], no_pair, *plan.phases[3:])))
    bad_script = replace(plan.phases[0], script=("nowhere",))
    assert "WF4" in wfs(replace(plan, phases=(bad_script, *plan.phases[1:])))
    not_a_script_kind = replace(plan.phases[0], script=("warm-intro",))
    assert "WF4" in wfs(replace(plan, phases=(not_a_script_kind, *plan.phases[1:])))
    twice = replace(plan.phases[0], moves=(*plan.phases[0].moves, plan.phases[0].moves[0]))
    assert "WF4" in wfs(replace(plan, phases=(twice, *plan.phases[1:])))
    assert "WF4" in wfs(replace(plan, scripts=(move_plan("grp.other", MoveKind.SAFE_RESPONSE, "x."),)))
    assert "WF4" in wfs(replace(plan, scripts=(move_plan("grp.safe.room", MoveKind.WAIT_CUE, "Let us breathe."),)))
    assert "WF4" in wfs(replace(plan, common=(*plan.common, plan.common[0])))
    assert problems(replace(plan, scripts=())) == ()  # no approved script: the facilitator is silent and hands back, the plan is still well formed


def test_wf5_every_text_is_preapproved_bound_to_its_hash_and_names_no_child_but_through_the_slot() -> None:
    plan = make_plan()
    wrong = MovePlan("wait", MoveKind.WAIT_CUE, (Line("en", "Take your time.", VerdictRef("v", text_hash("Other.") or "", POLICY, "Preapproved")),))
    assert "WF5" in wfs(replace(plan, common=(wrong, *plan.common[1:])))
    allow = MovePlan("wait", MoveKind.WAIT_CUE, (Line("en", "Take your time.", VerdictRef("v", text_hash("Take your time.") or "", POLICY, "Allow")),))
    assert "WF5" in wfs(replace(plan, common=(allow, *plan.common[1:])))
    slot_in_wrong_kind = move_plan("wait", MoveKind.WAIT_CUE, "{nickname}, take your time.")
    assert "WF5" in wfs(replace(plan, common=(slot_in_wrong_kind, *plan.common[1:])))
    braces = move_plan("wait", MoveKind.WAIT_CUE, "Take your {time}.")
    assert "WF5" in wfs(replace(plan, common=(braces, *plan.common[1:])))
    no_slot = move_plan("act1-invite", MoveKind.INVITE, "Would you like to try?")
    moves = tuple(no_slot if m.move_id == "act1-invite" else m for m in plan.phases[1].moves)
    assert "WF5" in wfs(replace(plan, phases=(plan.phases[0], replace(plan.phases[1], moves=moves), *plan.phases[2:])))
    empty = MovePlan("wait", MoveKind.WAIT_CUE, ())
    assert "WF5" in wfs(replace(plan, common=(empty, *plan.common[1:])))
    odd_language = MovePlan("wait", MoveKind.WAIT_CUE, (line("Take your time.", "de"),))
    assert "WF5" in wfs(replace(plan, common=(odd_language, *plan.common[1:])))


def test_wf5_a_text_that_says_a_concealed_word_is_refused_in_the_phase_and_in_the_plan_level_moves() -> None:
    plan = make_plan(conceals=(LeakSpec("banana"),))
    leaky = move_plan("act1-prompt", MoveKind.PROMPT_ROOM, "Who likes a banana?")
    moves = tuple(leaky if m.move_id == "act1-prompt" else m for m in plan.phases[1].moves)
    assert "WF5" in wfs(replace(plan, phases=(plan.phases[0], replace(plan.phases[1], moves=moves), *plan.phases[2:])))
    common = move_plan("wait", MoveKind.WAIT_CUE, "Think of a b-a-n-a-n-a.")
    assert "WF5" in wfs(replace(plan, common=(common, *plan.common[1:])))
    assert "WF5" not in wfs(replace(make_plan(), common=(common, *make_plan().common[1:])))


def test_a_plan_that_is_not_a_plan_has_a_problem_and_a_problem_prints_its_rule() -> None:
    found = problems("nope")  # type: ignore[arg-type]
    assert len(found) == 1 and str(found[0]) == "WF1 that is not a plan"


def test_the_plan_ref_and_the_values_refuse_what_cannot_be_read() -> None:
    with pytest.raises(ValueError, match="^a plan version is a positive integer$"):
        PlanRef("p", 0, "a" * 64)
    with pytest.raises(ValueError, match="^a plan's content hash is a SHA-256$"):
        PlanRef("p", 1, "nope")
    with pytest.raises(ValueError, match="^a plan id is a short identifier$"):
        PlanRef("", 1, "a" * 64)
    with pytest.raises(ValueError, match="^Lumi and Child name their holder; Free and Teacher name none$"):
        Floor(FloorKind.LUMI)
    with pytest.raises(ValueError, match="^Lumi and Child name their holder; Free and Teacher name none$"):
        Floor(FloorKind.FREE, "x")
    assert lumi("m").ref == "m" and child("c1").kind is FloorKind.CHILD
    with pytest.raises(ValueError, match="^a confidence is a number from 0 to 1$"):
        Known("c1", AttributionSource.TRACK, 1.5)
    with pytest.raises(ValueError, match="^a confidence is a number from 0 to 1$"):
        Known("c1", AttributionSource.TRACK, float("nan"))
    with pytest.raises(ValueError, match="^a confidence is a number from 0 to 1$"):
        Known("c1", AttributionSource.TRACK, True)
    with pytest.raises(ValueError, match="^a source is Track or Diarization$"):
        Known("c1", "Track", 0.9)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^an unattributed utterance has a reason$"):
        Unattributed("Overlap")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a facet is true or false$"):
        Facets(1, True, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a teacher action has a kind$"):
        TeacherAction("Pause")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a teacher action names rooms, children and cues by id$"):
        TeacherAction(TeacherActionKind.PAUSE, room="no way")
    with pytest.raises(ValueError, match="^a plan item is a short identifier$"):
        PlanItem("")
    assert NicknameRef("c1") != OwnUtterance("c1", "u1") and Unattributed(UnattributedReason.OVERLAP).reason.value == "Overlap"


def test_facets_make_eligibility_a_function_of_the_four_and_can_be_changed_one_at_a_time() -> None:
    f = Facets(True, True, True, False)
    assert f.eligible
    for facet, value in (("consent", False), ("gate", False), ("present", False), ("opted_out", True)):
        g = Facets(**{**f.__dict__, facet: value})
        assert not g.eligible
    from arkacademy.facilitation.domain import Facet

    assert not f.with_facet(Facet.CONSENT, False).eligible and f.with_facet(Facet.OPTED_OUT, False) == f
    assert f.with_facet(Facet.GATE, False) == Facets(True, False, True, False)
    assert f.with_facet(Facet.PRESENT, False) == Facets(True, True, False, False)
    assert f.with_facet(Facet.OPTED_OUT, True) == Facets(True, True, True, True)


def test_a_move_refuses_what_it_cannot_carry_and_hides_its_text() -> None:
    v = VerdictRef("v1", text_hash("Hello") or "", POLICY, "Preapproved")
    m = Move("m1", MoveKind.PROMPT_ROOM, None, None, (), "Hello", v, "c" * 64)
    assert "Hello" not in repr(m) and m.text_hash == text_hash("Hello")
    for bad in ({"text": " "}, {"ctx_digest": "x"}, {"refs": [PlanItem("a")]}, {"kind": "PromptRoom"}, {"move_ref": ""}, {"addressee": ""}):
        args = {"id": "m1", "kind": MoveKind.PROMPT_ROOM, "move_ref": None, "addressee": None, "refs": (), "text": "Hello", "verdict": v,
                "ctx_digest": "c" * 64, **bad}
        with pytest.raises(ValueError):
            Move(**args)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a verdict is bound to a SHA-256 text hash$"):
        VerdictRef("v", "x", POLICY, "Allow")
    with pytest.raises(ValueError, match="^a verdict names its policy version$"):
        VerdictRef("v", "a" * 64, "", "Allow")
    with pytest.raises(ValueError, match="^a verdict has a kind$"):
        VerdictRef("v", "a" * 64, POLICY, "")
    assert text_hash("\ud800") is None


def test_the_nickname_slot_is_for_invite_and_release_turn_and_an_echo_carries_the_childs_words_in_own() -> None:
    plan = make_plan()

    def with_echo(text: str) -> GroupPlan:
        moves = tuple(move_plan("act1-echo", MoveKind.ECHO_CHILD, text) if m.move_id == "act1-echo" else m for m in plan.phases[1].moves)
        return replace(plan, phases=(plan.phases[0], replace(plan.phases[1], moves=moves), *plan.phases[2:]))

    assert problems(with_echo("{own}! We heard you.")) == ()
    assert "WF5" in wfs(with_echo("{nickname}, you said it!"))
    wait = move_plan("wait", MoveKind.WAIT_CUE, "{own}, take your time.")
    assert "WF5" in wfs(replace(plan, common=(wait, *plan.common[1:])))
