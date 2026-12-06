"""The frozen session plan and WF1 to WF5 (data-model §2): what a plan refuses by itself, what `problems` reports, the required
fallbacks by step kind, and the terms hidden at each step."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.tutoring.domain import (
    Claim,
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
    problems,
)
from socratic_ai_tutor.tutoring.domain.plan import STEP_MOVE, describe, hidden_terms, required_fallbacks
from tests.property.tutoring.factories import (
    CAUSE,
    EARLIER,
    EVIDENCE,
    FALLACY,
    HASH,
    HELD,
    INQ,
    NEUTRAL,
    SOUNDNESS,
    VALIDITY,
    frame,
    full_plan,
    guide,
    plan_of,
    ref,
    summarise,
    term,
    two_claims_plan,
    validity_plan,
    verdict,
)

M = MoveType


def wf(plan: SessionPlan) -> list[str]:
    return [problem.wf for problem in problems(plan)]


def where(plan: SessionPlan) -> str:
    return "; ".join(str(problem) for problem in problems(plan))


# --- what the plan values refuse by themselves --------------------------------------------------------------------------------


def test_a_guide_step_has_a_question_and_a_claim_and_no_other_step_has():
    assert guide(VALIDITY).claim_ref == ref("c-validity") and guide(VALIDITY).question == "q-validity"
    assert frame().claim_ref is None and summarise().claim_ref is None
    with pytest.raises(ValueError):
        Step(StepKind.GUIDE, INQ)
    with pytest.raises(ValueError):
        Step(StepKind.GUIDE, INQ, question="q-x")
    with pytest.raises(ValueError):
        Step(StepKind.FRAME, INQ, claim="c-x")
    with pytest.raises(ValueError):
        Step(StepKind.SUMMARISE, INQ, question="q-x", claim="c-x")
    with pytest.raises(ValueError):
        Step(StepKind.FRAME, INQ, review=True)  # only a guide step can be a review question
    with pytest.raises(ValueError):
        Step("Guide", INQ, question="q", claim="c")  # type: ignore[arg-type]
    assert guide(CAUSE, review=True).review and guide(CAUSE, review=True).inquiry == EARLIER


def test_a_rubric_element_accepts_at_least_one_term_spec_and_a_source_names_a_hash():
    with pytest.raises(ValueError):
        Element("e-1", ())
    with pytest.raises(ValueError):
        Element("e-1", ("not a spec",))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Element("not an id", (term("x"),))
    Source("inq", 1, HASH)
    for bad in (("inq", 0, HASH), ("inq", 1, "abc"), ("", 1, HASH)):
        with pytest.raises(ValueError):
            Source(*bad)
    assert Source("inq", 2, HASH).inquiry == InquiryRef("inq", 2)


def test_claims_misconceptions_and_held_out_claims_are_checked():
    with pytest.raises(ValueError):
        Misconception("m-1", "a string")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Claim("c-1", (), (Element("e", (term("x"),)),), (term("y"),))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Claim(ref("c-1"), (), ("e",), (term("y"),))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Claim(ref("c-1"), (), (Element("e", (term("x"),)),), (term("y"),), ("a string",))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HeldOut(ref("c-h"), ("cogent",))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HeldOut("c-h", (term("cogent"),))  # type: ignore[arg-type]
    empty = Claim(ref("c-1"), (), (), (term("y"),))  # an empty rubric is built, so that WF1 can report it
    assert empty.rubric == ()


def test_a_fallback_has_the_variant_its_move_takes():
    ok = verdict(NEUTRAL, "Preapproved")
    Fallback(0, M.SCAFFOLD, 3, NEUTRAL, ok)
    Fallback(0, M.PROBE, None, NEUTRAL, ok)
    Fallback(0, M.PROBE, "m-1", NEUTRAL, ok)
    Fallback(0, M.CHALLENGE, "m-1", NEUTRAL, ok)
    Fallback(None, M.WRAP_UP, None, NEUTRAL, ok)
    Fallback(None, M.RE_ENGAGE, None, NEUTRAL, ok)
    for step, move, variant in [(0, M.SCAFFOLD, None), (0, M.SCAFFOLD, 0), (0, M.SCAFFOLD, 5), (0, M.SCAFFOLD, "x"), (0, M.CHALLENGE, None),
                                (0, M.PROBE, ""), (0, M.ASK, 1), (0, M.EXPLAIN, "m-1"), (None, M.ASK, None), (None, M.SCAFFOLD, 1),
                                (-1, M.ASK, None), (True, M.ASK, None)]:
        with pytest.raises(ValueError):
            Fallback(step, move, variant, NEUTRAL, ok)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Fallback(0, M.ASK, None, "   ", ok)
    with pytest.raises(ValueError):
        Fallback(0, M.ASK, None, NEUTRAL, None)  # type: ignore[arg-type]
    assert Fallback(2, M.SCAFFOLD, 3, NEUTRAL, ok).key == (2, M.SCAFFOLD, 3)
    assert Fallback(2, M.SCAFFOLD, 3, NEUTRAL, ok).where == "step 2 Scaffold 3"
    assert Fallback(None, M.WRAP_UP, None, NEUTRAL, ok).where == "session WrapUp"


def test_a_fallback_never_shows_its_text_in_its_repr_nor_does_the_plan_that_holds_it():
    plan = validity_plan()
    assert NEUTRAL not in repr(plan.fallbacks[0]) and NEUTRAL not in repr(plan)


def test_a_plan_refuses_what_no_code_could_run_on():
    base = validity_plan()
    with pytest.raises(ValueError):
        replace(base, fallbacks=(*base.fallbacks, base.fallbacks[0]))  # one fallback for each move of a step
    with pytest.raises(ValueError):
        replace(base, fallbacks=(Fallback(9, M.ASK, None, NEUTRAL, verdict(NEUTRAL, "Preapproved")),))  # a step the plan does not have
    with pytest.raises(ValueError):
        replace(base, steps="not steps")
    with pytest.raises(ValueError):
        replace(base, steps=(*base.steps, "x"))
    with pytest.raises(ValueError):
        replace(base, claims=(*base.claims, "x"))
    with pytest.raises(ValueError):
        replace(base, jurisdiction="not an id")
    with pytest.raises(ValueError):
        replace(base, audience="adult")
    with pytest.raises(ValueError):
        PlanParams(redirects=1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        PlanParams(budget_s=True)


def test_a_plan_finds_its_claims_and_fallbacks():
    plan = validity_plan()
    assert plan.claim(ref("c-validity")) is VALIDITY
    with pytest.raises(KeyError):
        plan.claim(ref("c-missing"))
    found = plan.fallback(1, M.SCAFFOLD, 2)
    assert found is not None and found.key == (1, M.SCAFFOLD, 2)
    assert plan.fallback(1, M.SCAFFOLD, 9) is None and plan.fallback(None, M.WRAP_UP) is not None and plan.fallback(0, M.ASK) is None


def test_the_move_that_presents_a_step_depends_on_its_kind():
    assert STEP_MOVE == {StepKind.FRAME: M.FRAME, StepKind.GUIDE: M.ASK, StepKind.SUMMARISE: M.SUMMARISE}
    assert describe(3, M.SCAFFOLD, 2) == "step 3 Scaffold 2" and describe(None, M.WRAP_UP, None) == "session WrapUp"
    assert describe(1, M.PROBE, "m-1") == "step 1 Probe m-1"


# --- well-formedness -------------------------------------------------------------------------------------------------------------


def test_the_plans_of_the_factories_are_well_formed():
    for plan in (validity_plan(), two_claims_plan(), full_plan(), validity_plan(held_out=(HELD,)),
                 plan_of([frame(), summarise()], [])):
        assert problems(plan) == (), where(plan)


def test_wf1_no_two_guide_steps_share_a_claim_and_the_claims_are_exactly_those_of_the_guide_steps_with_a_rubric():
    twice = plan_of([frame(), guide(VALIDITY), guide(VALIDITY), summarise()], [VALIDITY])
    assert any("guided twice" in str(p) for p in problems(twice)) and wf(twice).count("WF1") == 1
    listed = replace(validity_plan(), claims=(VALIDITY, VALIDITY))
    assert "listed twice" in where(listed)
    extra = replace(validity_plan(), claims=(VALIDITY, SOUNDNESS))
    assert "has no guide step" in where(extra)
    bare = replace(VALIDITY, rubric=())
    assert "empty rubric" in where(replace(validity_plan(), claims=(bare,)))
    with_a_claim_missing = replace(validity_plan(), claims=())
    assert "WF2" in wf(with_a_claim_missing)  # the step names a claim that is not in the plan


def test_wf2_ids_are_distinct_within_a_claim_and_every_reference_resolves():
    twin_elements = replace(VALIDITY, rubric=(VALIDITY.rubric[0], VALIDITY.rubric[0]))
    assert "repeats element e-guarantee" in where(replace(validity_plan(), claims=(twin_elements,)))
    twin_errors = replace(VALIDITY, misconceptions=(VALIDITY.misconceptions[0], VALIDITY.misconceptions[0]))
    assert "repeats misconception m-true-conclusion" in where(replace(validity_plan(), claims=(twin_errors,)))
    other = Step(StepKind.FRAME, InquiryRef("inq-unknown", 1))
    assert "names an inquiry that is not a source" in where(replace(validity_plan(), steps=(other, *validity_plan().steps[1:])))
    foreign = replace(validity_plan(), sources=(Source("inq-other", 1, HASH),))
    assert where(foreign).count("not a source") >= 3  # three steps and a claim of an inquiry the plan has no source for
    unknown = Step(StepKind.GUIDE, INQ, question="q-x", claim="c-nowhere")
    assert "names a claim that is not in the plan" in where(plan_of([unknown], [], sources=(Source(INQ.inquiry_id, INQ.version, HASH),)))


def test_wf3_concealed_forms_are_disjoint_between_claims_and_from_the_held_out_terms():
    clash = replace(SOUNDNESS, terms=(term("Valid!"),))  # the same form as validity's, whatever its case and punctuation
    assert "share a form" in where(plan_of([frame(), guide(VALIDITY), guide(clash), summarise()], [VALIDITY, clash]))
    held_clash = HeldOut(ref("c-h", InquiryRef("inq-held", 1)), (term("validity"),))
    assert "held-out claim" in where(validity_plan(held_out=(held_clash,)))
    ok_forms = plan_of([frame(), guide(VALIDITY), guide(EVIDENCE), summarise()], [VALIDITY, EVIDENCE])
    assert problems(ok_forms) == ()


def test_wf4_the_parameters_are_in_range():
    def failing(**params) -> list[str]:
        return [p.where for p in problems(replace(validity_plan(), params=PlanParams(**params))) if p.wf == "WF4"]

    assert failing() == []
    assert failing(redirects=-1) == ["redirects"] and failing(follow_ups=-1) == ["follow_ups"]
    assert failing(frustration_threshold=0) == ["frustration_threshold"]
    assert failing(budget_s=60, wrap_up_reserve_s=60) == ["budget"] and failing(wrap_up_reserve_s=-1) == ["budget"]
    assert failing(discard_gap_s=-1) == ["discard_gap"]
    assert failing(redirects=0, follow_ups=0, discard_gap_s=0, wrap_up_reserve_s=0) == []
    assert [p.where for p in problems(plan_of([], [])) if p.wf == "WF4"] == ["steps"]


def test_wf5_the_required_fallbacks_by_step_kind():
    one = required_fallbacks(validity_plan())
    assert (0, M.FRAME, None) in one and (2, M.SUMMARISE, None) in one
    assert [k for k in one if k[0] == 1] == [
        (1, M.ASK, None), (1, M.SCAFFOLD, 1), (1, M.SCAFFOLD, 2), (1, M.SCAFFOLD, 3), (1, M.SCAFFOLD, 4), (1, M.EXPLAIN, None),
        (1, M.ACKNOWLEDGE, None), (1, M.PROBE, None), (1, M.PROBE, "m-true-conclusion"), (1, M.CHALLENGE, "m-true-conclusion"),
        (1, M.REDIRECT, None)]
    assert one[-2:] == [(None, M.WRAP_UP, None), (None, M.RE_ENGAGE, None)]
    assert len(one) == 1 + 11 + 1 + 2  # a framing, a guide step with one misconception, a summary, the two of no step
    many = required_fallbacks(plan_of([guide(FALLACY)], [FALLACY]))
    assert sum(k[1] is M.PROBE for k in many) == 3 and sum(k[1] is M.CHALLENGE for k in many) == 2  # a generic probe, and two of its own
    no_follow = required_fallbacks(plan_of([guide(VALIDITY)], [VALIDITY], params=PlanParams(follow_ups=0)))
    assert not any(k[1] in (M.PROBE, M.CHALLENGE) for k in no_follow)
    no_redirect = required_fallbacks(plan_of([guide(VALIDITY)], [VALIDITY], params=PlanParams(redirects=0)))
    assert not any(k[1] is M.REDIRECT for k in no_redirect)


def test_wf5_a_missing_fallback_is_reported_by_where_it_is():
    plan = validity_plan()
    for gone in (1, M.SCAFFOLD, 3), (1, M.ASK, None), (0, M.FRAME, None), (None, M.WRAP_UP, None), (1, M.CHALLENGE, "m-true-conclusion"):
        kept = tuple(f for f in plan.fallbacks if f.key != gone)
        assert len(kept) == len(plan.fallbacks) - 1
        assert [str(p) for p in problems(replace(plan, fallbacks=kept))] == [f"WF5 missing {describe(*gone)}"]


def test_wf5_a_fallback_is_pre_approved_and_its_verdict_is_for_its_exact_text():
    plan = validity_plan()
    first = plan.fallbacks[0]
    allowed_only = replace(first, verdict=verdict(first.text, "Allow"))
    assert [str(p) for p in problems(replace(plan, fallbacks=(allowed_only, *plan.fallbacks[1:])))] == [f"WF5 {first.where} is not pre-approved"]
    other_text = replace(first, verdict=verdict("Another text entirely.", "Preapproved"))
    assert [str(p) for p in problems(replace(plan, fallbacks=(other_text, *plan.fallbacks[1:])))] == [f"WF5 {first.where} has another text's verdict"]


def test_wf5_a_fallback_states_no_term_hidden_at_its_step():
    plan = two_claims_plan(held_out=(HELD,))  # steps: frame, validity, soundness, cause (review), summarise
    by_key = {f.key: f for f in plan.fallbacks}

    def said(key, text) -> list[str]:
        f = replace(by_key[key], text=text, verdict=verdict(text, "Preapproved"))
        return [str(p) for p in problems(replace(plan, fallbacks=tuple(f if g.key == key else g for g in plan.fallbacks)))]

    assert said((1, M.ASK, None), "Is this argument valid?") == ["WF5 step 1 Ask states a concealed term"]  # a question that says its answer
    assert said((1, M.ACKNOWLEDGE, None), "Yes, that is validity.") == []  # the move that resolves a question may state its terms ...
    assert said((1, M.EXPLAIN, None), "That is what valid means.") == []
    assert said((1, M.ACKNOWLEDGE, None), "Yes, and that is also soundness.") == ["WF5 step 1 Acknowledge states a concealed term"]  # ... not a later one
    assert said((2, M.SCAFFOLD, 3), "Think about validity here.") == []  # validity is released by step 2
    assert said((2, M.SCAFFOLD, 3), "Think about soundness here.") == ["WF5 step 2 Scaffold 3 states a concealed term"]
    assert said((0, M.FRAME, None), "Today: correlation.") == ["WF5 step 0 Frame states a concealed term"]
    assert said((4, M.SUMMARISE, None), "We met validity and soundness.") == []  # every claim is resolved by the summary
    assert said((4, M.SUMMARISE, None), "That was cogent work.") == ["WF5 step 4 Summarise states a concealed term"]  # a held-out term, anywhere
    assert said((None, M.WRAP_UP, None), "We met validity today.") == ["WF5 session WrapUp states a concealed term"]  # committed anywhere
    assert said((None, M.RE_ENGAGE, None), "Welcome back, valid or not.") == ["WF5 session ReEngage states a concealed term"]


def test_the_hidden_terms_along_the_plan():
    plan = two_claims_plan(held_out=(HELD,))
    valid, sound, corr, cogent = VALIDITY.terms[0], SOUNDNESS.terms[0], CAUSE.terms[0], HELD.terms[0]
    assert hidden_terms(plan, 0, M.FRAME) == (valid, sound, corr, cogent)
    assert hidden_terms(plan, 1, M.ASK) == (valid, sound, corr, cogent)
    assert hidden_terms(plan, 1, M.SCAFFOLD) == (valid, sound, corr, cogent)
    assert hidden_terms(plan, 1, M.ACKNOWLEDGE) == (sound, corr, cogent)  # its own claim's terms may be stated by the move that resolves it
    assert hidden_terms(plan, 1, M.EXPLAIN) == (sound, corr, cogent)
    assert hidden_terms(plan, 3, M.EXPLAIN) == (cogent,)
    assert hidden_terms(plan, 4, M.SUMMARISE) == (cogent,)
    assert hidden_terms(plan, None, M.WRAP_UP) == (valid, sound, corr, cogent)
    assert hidden_terms(plan, 0, M.FRAME) == hidden_terms(plan, None, M.RE_ENGAGE)


def test_problems_never_quote_a_text_or_a_term():
    plan = two_claims_plan(held_out=(HELD,))
    bad = replace(plan.fallbacks[0], text="We discuss validity and cogency.", verdict=verdict("We discuss validity and cogency.", "Allow"))
    shown = where(replace(plan, fallbacks=(bad, *plan.fallbacks[1:])))
    assert "validity" not in shown and "cogency" not in shown and "discuss" not in shown
