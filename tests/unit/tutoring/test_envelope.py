"""The envelope, the policy and the plan's concealment as the state sees it (data-model §6): every rule of the table, the order of the
rules, the reason of the policy's pick, `forbidden`, `fallback_for` and `budget_spent` (specs/001-tutoring tasks.md T114)."""

from __future__ import annotations

from dataclasses import replace

from socratic_ai_tutor.tutoring.domain import (
    Label,
    MoveCommitted,
    MoveType,
    PlanParams,
    allowed,
    fallback_for,
    forbidden,
    policy,
)
from socratic_ai_tutor.tutoring.domain.envelope import EMPTY, budget_spent, envelope, followups
from tests.property.tutoring.factories import (
    ERRS,
    HEDGED,
    HELD,
    PART,
    SAYS,
    SOUNDNESS,
    VAGUE,
    VALIDITY,
    Lesson,
    frame,
    guide,
    plan_of,
    summarise,
    two_claims_plan,
    validity_plan,
)

M = MoveType


def rule_of(lesson: Lesson) -> str:
    return envelope(lesson.state)[1]


def soundness_lesson(**params) -> Lesson:
    plan = plan_of([frame(), guide(SOUNDNESS), summarise()], [SOUNDNESS], params=PlanParams(**params) if params else None)
    return Lesson(plan=plan).to_question()


# --- the rules of the table, one by one -----------------------------------------------------------------------------------------------


def test_no_rule_applies_to_a_session_that_is_not_active() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.pause())
    assert envelope(lesson.state) == (EMPTY, "none") and policy(lesson.state) is None
    lesson.must(lesson.end())
    assert envelope(lesson.state) == (EMPTY, "none")


def test_rule_1_a_safety_hold_allows_only_the_safe_response() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.DISCLOSURE))
    assert envelope(lesson.state) == ({M.SAFE_RESPONSE}, "1")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.SAFE_RESPONSE, "safety_hold")


def test_rule_2_a_stop_or_a_spent_budget_allows_only_the_wrap_up() -> None:
    stopped = Lesson().to_question()
    stopped.must(stopped.hear(Label.STOP))
    assert envelope(stopped.state) == ({M.WRAP_UP}, "2")
    spent = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))
    spent.must(spent.say(M.FRAME, advance=40))
    assert envelope(spent.state) == ({M.WRAP_UP}, "2")
    choice = policy(spent.state)
    assert choice is not None and (choice.move, choice.reason) == (M.WRAP_UP, "stop_or_budget")


def test_rule_3_a_pending_welcome_allows_only_the_re_engage() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.resume())
    assert envelope(lesson.state) == ({M.RE_ENGAGE}, "3")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.RE_ENGAGE, "re_engage")


def test_rule_4_a_session_that_waits_for_the_learner_allows_no_move() -> None:
    lesson = Lesson().to_question()  # AwaitAnswer
    assert envelope(lesson.state) == (EMPTY, "4") and policy(lesson.state) is None
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))  # AwaitOpen: the check-in
    assert envelope(lesson.state) == (EMPTY, "4")


def test_rule_5_every_step_done_allows_the_wrap_up() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    assert envelope(lesson.state) == ({M.WRAP_UP}, "5")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.WRAP_UP, "lesson_done")


def test_rule_6_names_the_move_of_the_step_at_the_cursor() -> None:
    lesson = Lesson()
    assert [(envelope(lesson.state), policy(lesson.state).move)] == [(({M.FRAME}, "6"), M.FRAME)]  # type: ignore[union-attr]
    lesson.must(lesson.say(M.FRAME))
    assert envelope(lesson.state) == ({M.ASK}, "6")
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert envelope(lesson.state) == ({M.SUMMARISE}, "6")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.SUMMARISE, "next_step")


def test_a_cursor_past_the_last_step_which_no_session_reaches_gets_no_move_and_no_error() -> None:
    """The envelope is total: a state that the proofs rule out (S1.1: the cursor is at most the number of steps) is given an empty envelope
    and no rule, not a guess and not an exception."""
    lesson = Lesson()
    beyond = replace(lesson.state, cursor=lesson.state.m + 1)
    assert envelope(beyond) == (EMPTY, "none") and allowed(beyond) == EMPTY and policy(beyond) is None


def test_rule_7_the_reply_to_a_check_in_is_acknowledged_without_a_question() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))
    lesson.must(lesson.hear(Label.CLAIM))
    assert envelope(lesson.state) == ({M.ACKNOWLEDGE}, "7")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.ACKNOWLEDGE, "acknowledge")


def test_rule_8a_a_covering_response_is_credited() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert envelope(lesson.state) == ({M.ACKNOWLEDGE}, "8a")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.ACKNOWLEDGE, "articulated")


def test_rule_8a_precedes_8b_so_a_hedged_covering_response_at_the_threshold_is_credited() -> None:
    lesson = Lesson().to_question()  # F = 3
    for _ in range(2):
        lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.UNCERTAIN, HEDGED))
    assert lesson.state.q.frus + 1 >= lesson.plan.params.frustration_threshold  # type: ignore[union-attr]  # rule 8b would match
    assert envelope(lesson.state) == ({M.ACKNOWLEDGE}, "8a")
    uncovered = Lesson().to_question()
    for _ in range(2):
        uncovered.must(uncovered.hear(Label.UNCERTAIN, "I am not sure."))
        uncovered.must(uncovered.say(M.SCAFFOLD))
    uncovered.must(uncovered.hear(Label.UNCERTAIN, "I am not sure."))
    assert envelope(uncovered.state) == ({M.EXPLAIN}, "8b")  # the same position, no covering words: the explanation


def test_rule_8a_does_not_credit_a_partial_reading() -> None:
    lesson = soundness_lesson()
    lesson.must(lesson.hear(Label.CLAIM, PART["c-soundness"]))
    moves, rule = envelope(lesson.state)
    assert rule == "8d" and M.ACKNOWLEDGE not in moves


def test_rule_8b_a_question_or_frustration_gives_the_explanation() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    assert envelope(lesson.state) == ({M.EXPLAIN}, "8b")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "learner_asked")
    frustrated = Lesson().to_question()
    frustrated.must(frustrated.hear(Label.FRUSTRATED))
    assert envelope(frustrated.state) == ({M.EXPLAIN}, "8b")
    choice = policy(frustrated.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "frustrated")


def test_rule_8b_counts_the_weight_of_the_current_response() -> None:
    lesson = Lesson().to_question()
    for _ in range(2):
        lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))
        lesson.must(lesson.say(M.SCAFFOLD))
    assert lesson.state.q.frus == 2  # type: ignore[union-attr]  # 2 < F: the frustration so far does not reach the threshold
    lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))  # 2 + w(Uncertain) = 3
    assert envelope(lesson.state) == ({M.EXPLAIN}, "8b")


def test_rule_8c_silence_is_nudged_and_off_topic_is_redirected_while_redirects_are_left() -> None:
    silent = Lesson().to_question()
    silent.must(silent.hear(Label.SILENCE))
    assert envelope(silent.state) == ({M.RE_ENGAGE, M.SCAFFOLD}, "8c")
    choice = policy(silent.state)
    assert choice is not None and (choice.move, choice.reason) == (M.RE_ENGAGE, "redirect")
    off = Lesson().to_question()
    off.must(off.hear(Label.OFF_TOPIC))
    assert envelope(off.state) == ({M.REDIRECT, M.SCAFFOLD}, "8c")
    choice = policy(off.state)
    assert choice is not None and (choice.move, choice.reason) == (M.REDIRECT, "redirect")


def test_rule_8c_ends_with_the_redirects_and_the_ladder_takes_over() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(redirects=1, frustration_threshold=9))).to_question()
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    lesson.must(lesson.say(M.REDIRECT))
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    assert envelope(lesson.state) == ({M.SCAFFOLD}, "8d")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.SCAFFOLD, "next_scaffold")


def test_rule_8d_the_ladder_and_the_follow_ups() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert envelope(lesson.state) == ({M.SCAFFOLD}, "8d")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.SCAFFOLD, "next_scaffold")
    lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert envelope(lesson.state) == ({M.SCAFFOLD, M.PROBE, M.CHALLENGE}, "8d")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.PROBE, "probe")  # a follow-up comes before the next level
    lesson.must(lesson.say(M.PROBE))
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.CHALLENGE, "challenge")  # the second follow-up is the challenge


def test_rule_8d_with_the_ladder_spent_the_ladder_is_the_explanation() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert envelope(lesson.state) == ({M.EXPLAIN}, "8d")
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "ladder_spent")


# --- the order of the rules ---------------------------------------------------------------------------------------------------------


def test_the_rules_are_applied_in_order() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))  # rule 8a would apply
    s = lesson.state
    assert envelope(replace(s, reengage=True)) == ({M.RE_ENGAGE}, "3")  # 3 before 8
    assert envelope(replace(s, reengage=True, stop_requested=True)) == ({M.WRAP_UP}, "2")  # 2 before 3
    assert envelope(replace(s, reengage=True, stop_requested=True, safety_hold=True)) == ({M.SAFE_RESPONSE}, "1")  # 1 before 2
    waiting = Lesson().to_question().state
    assert envelope(replace(waiting, stop_requested=True)) == ({M.WRAP_UP}, "2")  # 2 before 4
    assert envelope(replace(waiting, reengage=True)) == ({M.RE_ENGAGE}, "3")  # 3 before 4


def test_follow_ups_are_offered_only_for_a_misconception_or_a_partial_claim_and_only_while_they_can_be_used() -> None:
    lesson = soundness_lesson()
    lesson.must(lesson.hear(Label.CLAIM, PART["c-soundness"]))
    assert followups(lesson.state) == {M.PROBE}  # a partial claim: a probe only
    lesson.must(lesson.say(M.PROBE))
    lesson.must(lesson.hear(Label.UNCERTAIN, PART["c-soundness"]))
    assert followups(lesson.state) == set()  # a hedge is not a claim: no follow-up
    erring = Lesson().to_question()
    erring.must(erring.hear(Label.CLAIM, ERRS["c-validity"]))
    assert followups(erring.state) == {M.PROBE, M.CHALLENGE}
    exhausted = replace(erring.state, q=replace(erring.state.q, follow=2))  # type: ignore[type-var]
    assert followups(exhausted) == set()
    spent = replace(erring.state, q=replace(erring.state.q, ladder=4))  # type: ignore[type-var]
    assert followups(spent) == set()


def test_the_policy_chooses_inside_the_envelope_and_the_envelope_is_recorded_sorted() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    offered = allowed(lesson.state)
    chosen = policy(lesson.state)
    assert chosen is not None and chosen.move in offered
    lesson.must(lesson.say(chosen.move))
    event = next(e for e in reversed(lesson.log) if isinstance(e, MoveCommitted))
    assert event.envelope == tuple(sorted(offered)) == (M.CHALLENGE, M.PROBE, M.SCAFFOLD)
    assert event.policy_reason == chosen.reason == "probe"


def test_a_move_other_than_the_policys_is_recorded_as_an_override() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    lesson.must(lesson.say(M.SCAFFOLD))  # the policy would probe
    event = next(e for e in reversed(lesson.log) if isinstance(e, MoveCommitted))
    assert (event.move, event.policy_reason) == (M.SCAFFOLD, "override")


# --- the budget -------------------------------------------------------------------------------------------------------------------------


def test_budget_spent_is_the_active_time_at_or_past_the_budget_less_the_reserve() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))
    assert not budget_spent(lesson.state)
    lesson.must(lesson.say(M.FRAME, advance=39))
    assert not budget_spent(lesson.state)
    lesson.must(lesson.say(M.ASK, advance=1))
    assert budget_spent(lesson.state)


# --- what is concealed and which text stands in -----------------------------------------------------------------------------------------


def test_forbidden_in_the_state_is_the_concealed_claims_and_the_held_out_terms() -> None:
    plan = plan_of([frame(), guide(VALIDITY), guide(SOUNDNESS), summarise()], [VALIDITY, SOUNDNESS], held_out=(HELD,))
    lesson = Lesson(plan=plan)
    assert set(forbidden(lesson.state, M.FRAME)) == {*VALIDITY.terms, *SOUNDNESS.terms, *HELD.terms}
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert set(forbidden(lesson.state, M.ACKNOWLEDGE)) == {*SOUNDNESS.terms, *HELD.terms}  # the claim of the credit is its own
    assert set(forbidden(lesson.state, M.SCAFFOLD)) == {*VALIDITY.terms, *SOUNDNESS.terms, *HELD.terms}


# --- the pre-approved text for each move ---------------------------------------------------------------------------------------------------


def test_fallback_for_the_moves_of_no_step() -> None:
    lesson = Lesson().to_question()
    for move in (M.WRAP_UP, M.RE_ENGAGE):
        found = fallback_for(lesson.state, move)
        assert found is not None and (found.step, found.move, found.variant) == (None, move, None)


def test_fallback_for_a_scaffold_is_the_one_for_the_level_it_reaches() -> None:
    lesson = Lesson().to_question()
    for level in (1, 2, 3, 4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        found = fallback_for(lesson.state, M.SCAFFOLD)
        assert found is not None and (found.step, found.move, found.variant) == (1, M.SCAFFOLD, level)
        lesson.must(lesson.say(M.SCAFFOLD))


def test_fallback_for_a_follow_up_is_the_one_for_the_misconception_the_response_matched() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    for move in (M.PROBE, M.CHALLENGE):
        found = fallback_for(lesson.state, move)
        assert found is not None and (found.step, found.move, found.variant) == (1, move, "m-true-conclusion")
    plain = Lesson(plan=plan_of([frame(), guide(SOUNDNESS), summarise()], [SOUNDNESS])).to_question()
    plain.must(plain.hear(Label.CLAIM, PART["c-soundness"]))  # a partial claim matched no misconception
    found = fallback_for(plain.state, M.PROBE)
    assert found is not None and (found.step, found.move, found.variant) == (1, M.PROBE, None)  # the step's generic probe
    assert fallback_for(plain.state, M.CHALLENGE) is None  # there is no generic challenge: it needs an error to challenge


def test_fallback_for_the_other_moves_is_the_one_of_the_current_step() -> None:
    lesson = Lesson()
    found = fallback_for(lesson.state, M.FRAME)
    assert found is not None and (found.step, found.move) == (0, M.FRAME)
    lesson.must(lesson.say(M.FRAME))
    for move in (M.ASK, M.EXPLAIN, M.ACKNOWLEDGE, M.REDIRECT):
        found = fallback_for(lesson.state, move)
        assert found is not None and (found.step, found.move, found.variant) == (1, move, None), move
    assert fallback_for(lesson.state, M.SAFE_RESPONSE) is None  # the safe response is `005-safety`'s


def test_a_fallback_is_pre_approved_wherever_it_is_asked_for() -> None:
    lesson = Lesson(plan=two_claims_plan())
    found = [f for move in M if (f := fallback_for(lesson.state, move)) is not None]
    assert {f.move for f in found} == {M.FRAME, M.WRAP_UP, M.RE_ENGAGE}  # at the framing: the step's move and the two of no step
    assert all(f.verdict.kind == "Preapproved" and f.text for f in found)
