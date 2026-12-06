"""TUT-I6: concealment: a claim's terms are not stated before its question is resolved, and a held-out term never is
(specs/001-tutoring invariants.md; tasks.md T146, T111, T114)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.lexicon import states
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Claim,
    Element,
    Label,
    MoveType,
    allowed,
    forbidden,
    problems,
)
from socratic_ai_tutor.tutoring.domain.plan import hidden_terms
from tests.property.tutoring.factories import (
    ERRS,
    HELD,
    NEUTRAL,
    SAYS,
    SOUNDNESS,
    VAGUE,
    VALIDITY,
    Lesson,
    frame,
    full_plan,
    guide,
    plan_of,
    ref,
    summarise,
    term,
    two_claims_plan,
)

pytestmark = pytest.mark.invariant("TUT-I6", "unit")

M = MoveType


def leaks(outcome) -> bool:
    return isinstance(outcome, Rejection) and outcome.code == "leak"


# --- what the matcher counts as stating a term --------------------------------------------------------------------------------


def test_a_text_with_a_listed_inflection_states_the_term() -> None:
    lesson = Lesson()
    assert leaks(lesson.say(M.FRAME, "Today we think about validity."))  # a listed form
    assert leaks(lesson.say(M.FRAME, "Today we think about what makes an argument valid."))  # another listed form


def test_a_form_that_is_not_listed_is_not_stated() -> None:
    lesson = Lesson()
    out = lesson.say(M.FRAME, "Today we think about arguments that are invalid or validated by someone.")
    assert not isinstance(out, Rejection)


def test_case_and_punctuation_do_not_hide_a_term() -> None:
    for text in ("VALIDITY is the topic.", "The topic is... Validity!", "valid, valid; (valid)", "the topic: v-a-l-i-d"):
        assert leaks(Lesson().say(M.FRAME, text)), text


PHRASED = Claim(
    ref("c-phrase"), ("k-phrase",),
    (Element("e-assume", (term("assume the opposite"),)),),
    (term("proof by contradiction", "reductio"),),
)


def test_a_phrase_form_is_stated_across_punctuation_and_case() -> None:
    plan = plan_of([frame(), guide(PHRASED), summarise()], [PHRASED])
    assert problems(plan) == ()
    for text in ("Today: proof by contradiction.", "Today: PROOF, by -- contradiction!", "We say reductio for it."):
        assert leaks(Lesson(plan=plan).say(M.FRAME, text)), text
    for text in ("Today: proof, and a contradiction.", "Proving by showing a contradiction."):  # the words are not consecutive
        assert not isinstance(Lesson(plan=plan).say(M.FRAME, text), Rejection), text


def test_an_allow_pattern_context_is_not_a_statement() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert not isinstance(lesson.say(M.SCAFFOLD, "That is a valid point, let us look at it another way."), Rejection)


def test_an_allow_pattern_does_not_excuse_the_term_beside_it() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert leaks(lesson.say(M.SCAFFOLD, "That is a valid point about a valid argument."))


# --- what is concealed where -------------------------------------------------------------------------------------------------


def test_a_frame_that_states_a_later_claim_is_rejected() -> None:
    lesson = Lesson(plan=two_claims_plan())
    for claim in (VALIDITY, SOUNDNESS):
        text = f"Today we think about {claim.terms[0].forms[0]}."
        assert leaks(lesson.say(M.FRAME, text)), text


def test_the_ask_of_a_question_does_not_state_its_own_claim() -> None:
    lesson = Lesson()
    lesson.must(lesson.say(M.FRAME))
    assert leaks(lesson.say(M.ASK, "What is validity?"))
    assert not isinstance(lesson.say(M.ASK, "When does an argument guarantee its conclusion?"), Rejection)


def test_the_ask_of_a_review_question_does_not_state_its_claim() -> None:
    lesson = Lesson(plan=two_claims_plan())
    lesson.must(lesson.say(M.FRAME))
    for claim, words in ((VALIDITY, SAYS["c-validity"]), (SOUNDNESS, SAYS["c-soundness"])):
        lesson.must(lesson.say(M.ASK))
        lesson.must(lesson.hear(Label.CLAIM, words))
        lesson.must(lesson.say(M.ACKNOWLEDGE, f"Yes, that is {claim.terms[0].forms[0]}."))
    assert lesson.state.plan.steps[lesson.state.cursor].review
    assert leaks(lesson.say(M.ASK, "What is correlation?"))
    assert not isinstance(lesson.say(M.ASK, "If two things happen together, did one cause the other?"), Rejection)


def test_a_claim_may_be_stated_once_its_question_is_resolved() -> None:
    lesson = Lesson(plan=two_claims_plan())
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE, "Yes, that is validity."))
    assert any(states("validity", t) for t in VALIDITY.terms) and not any(states("validity", t) for t in forbidden(lesson.state, M.ASK))
    assert leaks(lesson.say(M.ASK, "Now what about soundness?"))  # the next claim is still concealed
    assert not isinstance(lesson.say(M.ASK, "Given validity, when is an argument convincing?"), Rejection)


def test_the_explain_and_the_credit_may_state_their_own_claim_and_no_other() -> None:
    for resolving, setup in ((M.ACKNOWLEDGE, (Label.CLAIM, SAYS["c-validity"])), (M.EXPLAIN, (Label.QUESTION, "Can you tell me?"))):
        lesson = Lesson(plan=two_claims_plan())
        lesson.must(lesson.say(M.FRAME))
        lesson.must(lesson.say(M.ASK))
        lesson.must(lesson.hear(*setup))
        assert leaks(lesson.say(resolving, "Yes, that is validity and also soundness."))
        assert not isinstance(lesson.say(resolving, "Yes, that is validity."), Rejection)


def test_a_move_that_does_not_resolve_may_not_state_the_open_claim() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert leaks(lesson.say(M.SCAFFOLD, "Think about validity again."))
    lesson.must(lesson.say(M.SCAFFOLD, NEUTRAL))
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert leaks(lesson.say(M.PROBE, "Is validity about the conclusion being true?"))
    assert leaks(lesson.say(M.CHALLENGE, "Is validity about the conclusion being true?"))


def test_a_held_out_term_is_rejected_in_every_move() -> None:
    """At each point of a session, every move the envelope allows refuses the held-out term in any spelling the matcher knows."""
    plan = plan_of([frame(), guide(VALIDITY), summarise()], [VALIDITY], held_out=(HELD,))
    lesson = Lesson(plan=plan)
    seen: set[MoveType] = set()

    def every_allowed_move_refuses_it() -> None:
        for move in sorted(allowed(lesson.state), key=lambda m: m.value):
            seen.add(move)
            for text in ("That is cogent.", "Cogency matters, and COGENT things too.", "c-o-g-e-n-t"):
                assert leaks(lesson.say(move, text)), (move, text)
            assert any(states("cogent", t) for t in forbidden(lesson.state, move)), move

    every_allowed_move_refuses_it()  # the framing
    lesson.must(lesson.say(M.FRAME))
    every_allowed_move_refuses_it()  # the question
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    every_allowed_move_refuses_it()  # a scaffold
    lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    every_allowed_move_refuses_it()  # a redirect (or a scaffold)
    lesson.must(lesson.say(M.REDIRECT))
    lesson.must(lesson.hear(Label.QUESTION, "Can you tell me?"))
    every_allowed_move_refuses_it()  # the explanation, which resolves the question
    lesson.must(lesson.say(M.EXPLAIN))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    every_allowed_move_refuses_it()  # the credit for the reply to the check-in
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    every_allowed_move_refuses_it()  # the summary
    lesson.must(lesson.say(M.SUMMARISE))
    every_allowed_move_refuses_it()  # the wrap-up
    assert seen == {M.FRAME, M.ASK, M.SCAFFOLD, M.REDIRECT, M.EXPLAIN, M.ACKNOWLEDGE, M.SUMMARISE, M.WRAP_UP}


def test_a_held_out_term_is_rejected_in_the_closing_moves_and_the_welcome() -> None:
    plan = plan_of([frame(), guide(VALIDITY), summarise()], [VALIDITY], held_out=(HELD,))
    lesson = Lesson(plan=plan).to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    assert leaks(lesson.say(M.WRAP_UP, "Thank you, you were cogent today."))
    lesson.must(lesson.say(M.WRAP_UP))
    welcome = Lesson(plan=plan).to_question()
    welcome.must(welcome.resume())
    assert leaks(welcome.say(M.RE_ENGAGE, "Welcome back, be cogent."))


def test_forbidden_is_the_concealed_terms_less_the_claim_the_move_resolves() -> None:
    lesson = Lesson(plan=plan_of([frame(), guide(VALIDITY), guide(SOUNDNESS), summarise()], [VALIDITY, SOUNDNESS], held_out=(HELD,)))
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    everything = {*VALIDITY.terms, *SOUNDNESS.terms, *HELD.terms}
    assert set(forbidden(lesson.state, M.ASK)) == everything == set(forbidden(lesson.state, M.SCAFFOLD))
    for resolving in (M.ACKNOWLEDGE, M.EXPLAIN):
        assert set(forbidden(lesson.state, resolving)) == everything - set(VALIDITY.terms)
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert set(forbidden(lesson.state, M.ASK)) == {*SOUNDNESS.terms, *HELD.terms}


def test_the_difference_is_over_claims_so_a_shared_spec_is_not_removed_with_a_claim() -> None:
    """The held-out specs stay forbidden for the move that resolves a claim: they are never the open claim's own terms (WF3)."""
    plan = plan_of([frame(), guide(VALIDITY), summarise()], [VALIDITY], held_out=(HELD,))
    lesson = Lesson(plan=plan).to_question()
    lesson.must(lesson.hear(Label.QUESTION, "Can you tell me?"))
    assert set(forbidden(lesson.state, M.EXPLAIN)) == set(HELD.terms)


def test_the_plan_hides_at_a_step_what_the_state_hides() -> None:
    """`hidden_terms` (what WF5 checks the fallbacks against) is `forbidden` of the state at each step of a session."""
    lesson = Lesson(plan=full_plan())
    assert set(hidden_terms(lesson.plan, 0, M.FRAME)) == set(forbidden(lesson.state, M.FRAME))
    lesson.must(lesson.say(M.FRAME))
    for step in range(1, 6):
        assert lesson.state.cursor == step
        lesson.must(lesson.say(M.ASK))
        assert set(hidden_terms(lesson.plan, step, M.ASK)) == set(forbidden(lesson.state, M.ASK))
        assert set(hidden_terms(lesson.plan, step, M.SCAFFOLD)) == set(forbidden(lesson.state, M.SCAFFOLD))
        assert set(hidden_terms(lesson.plan, step, M.EXPLAIN)) == set(forbidden(lesson.state, M.EXPLAIN))
        claim = lesson.plan.claim(lesson.state.q.claim)  # type: ignore[union-attr]
        lesson.must(lesson.hear(Label.CLAIM, SAYS[claim.ref.claim_id]))
        lesson.must(lesson.say(M.ACKNOWLEDGE))


def test_a_move_of_no_step_states_no_concealed_term_anywhere_in_the_plan() -> None:
    plan = full_plan(held_out=(HELD,))
    everything = {t for c in plan.claims for t in c.terms} | set(HELD.terms)
    for move in (M.WRAP_UP, M.RE_ENGAGE):
        assert set(hidden_terms(plan, None, move)) == everything


def test_a_released_term_stays_released_for_the_rest_of_the_session() -> None:
    lesson = Lesson(plan=two_claims_plan())
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.QUESTION, "Can you tell me?"))
    lesson.must(lesson.say(M.EXPLAIN, "Validity means the conclusion has to be true if the premises are."))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE, "Good, validity again."))
    assert leaks(lesson.say(M.ASK, "Is a valid argument always sound?"))  # validity is released, soundness is not
    assert not isinstance(lesson.say(M.ASK, "Given validity, when is an argument convincing?"), Rejection)
