"""TUT-I8: the resume context is a function of the log: the five items of data-model §8 are what a session needs to go on after a crash
or a reconnection, and nothing else (specs/001-tutoring invariants.md; tasks.md T148, T115)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.tutoring.domain import (
    Label,
    MoveType,
    Next,
    NextKind,
    PlanParams,
    Reading,
    ResumeContext,
    Status,
    next_step,
    policy,
    rehydrate,
    resume,
)
from socratic_ai_tutor.tutoring.domain.resume import current_question
from tests.property.tutoring.factories import (
    ERRS,
    SAYS,
    STOP_WORDS,
    VAGUE,
    VALIDITY,
    Lesson,
    frame,
    guide,
    plan_of,
    two_claims_plan,
    validity_plan,
)

pytestmark = pytest.mark.invariant("TUT-I8", "unit")

M = MoveType


def boundaries(lesson: Lesson) -> list[int]:
    """The lengths of the log prefixes that end a command: the states the repository can hold."""
    log = lesson.log
    return [k for k in range(1, len(log) + 1) if k == len(log) or log[k].cmd_id != log[k - 1].cmd_id]


def contexts(lesson: Lesson) -> list[ResumeContext]:
    """`resume` of the state after each command, rebuilt from the log alone."""
    found = []
    for k in boundaries(lesson):
        state = rehydrate(lesson.log[:k])
        assert state is not None
        found.append(resume(state))
    return found


def reaching_a_claim() -> Lesson:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    lesson.must(lesson.say(M.WRAP_UP))
    return lesson


def being_explained_to() -> Lesson:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.EXPLAIN))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))  # the reply to the check-in
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.SUMMARISE))
    lesson.must(lesson.say(M.WRAP_UP))
    return lesson


# --- a learner who reaches a claim -------------------------------------------------------------------------------------------------


def test_the_context_after_each_command_of_a_learner_who_reaches_a_claim() -> None:
    lesson = reaching_a_claim()
    started, framed, asked, answered, credited, summarised, closed = contexts(lesson)
    ref = VALIDITY.ref
    # at the start: no prompt, no contribution, nothing understood; the framing is next
    assert (started.claim, started.last_prompt, started.last_response, started.released, started.outcomes) == (ref, None, None, frozenset(), ())
    assert started.next == Next(NextKind.PRESENT, M.FRAME, 0)
    # the framing said: the question is next
    assert (framed.claim, framed.next) == (ref, Next(NextKind.PRESENT, M.ASK, 1))
    # asked: the session waits for the answer and would ask it again
    assert asked.claim == ref and asked.last_prompt is not None and asked.last_prompt.move is M.ASK and asked.last_response is None
    assert asked.next == Next(NextKind.REASK, prompt=asked.last_prompt)
    # answered: the contribution is held, read against the rubric; the credit is next
    assert answered.last_response is not None and answered.last_response.reading is Reading.COVERS
    assert answered.last_prompt == asked.last_prompt and answered.next == Next(NextKind.REACT, M.ACKNOWLEDGE)
    # credited: the claim is understood, its outcome is there; the summary is next and no question is left
    assert (credited.released, credited.articulated) == (frozenset({ref}), frozenset({ref}))
    assert [o.qid for o in credited.outcomes] == [asked.last_prompt.pid] and credited.claim is None
    assert credited.next == Next(NextKind.PRESENT, M.SUMMARISE, 2)
    # summarised: every step is done, the wrap-up is next
    assert summarised.next == Next(NextKind.WRAP_UP, M.WRAP_UP)
    # closed: nothing is next
    assert closed.next is None and closed.outcomes == credited.outcomes


# --- a stuck learner who is explained to ----------------------------------------------------------------------------------------------


def test_the_context_after_each_command_of_a_stuck_learner_who_is_explained_to() -> None:
    lesson = being_explained_to()
    found = contexts(lesson)
    ref = VALIDITY.ref
    asked = found[2]
    assert asked.next == Next(NextKind.REASK, prompt=asked.last_prompt)
    for k in (3, 5, 7, 9):  # a vague answer: the ladder goes on
        assert found[k].next == Next(NextKind.REACT, M.SCAFFOLD), k
    assert found[11].next == Next(NextKind.REACT, M.EXPLAIN)  # the ladder is spent
    explained = found[12]
    assert explained.claim == ref and explained.released == frozenset({ref}) and explained.articulated == frozenset()
    assert explained.last_prompt is not None and explained.last_prompt.move is M.EXPLAIN and explained.last_prompt.qid is None
    assert explained.next == Next(NextKind.REASK, prompt=explained.last_prompt)  # the check-in is asked again
    replied = found[13]
    assert replied.last_response is not None and replied.last_response.qid is None and replied.last_response.reading is None
    assert replied.next == Next(NextKind.REACT, M.ACKNOWLEDGE)  # rule 7: the reply to the check-in is acknowledged, not credited
    acknowledged = found[14]
    assert acknowledged.claim is None and acknowledged.next == Next(NextKind.PRESENT, M.SUMMARISE, 2)
    assert [o.outcome.value for o in acknowledged.outcomes] == ["Explained"]
    assert found[15].next == Next(NextKind.WRAP_UP, M.WRAP_UP) and found[16].next is None


# --- the items are a function of the log ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("build", [reaching_a_claim, being_explained_to])
def test_the_context_of_the_state_is_the_context_of_the_rebuilt_state(build) -> None:
    lesson = build()
    for k in range(1, len(lesson.log) + 1):
        state = rehydrate(lesson.log[:k])
        assert state is not None and resume(state) == resume(rehydrate(list(lesson.log[:k])))  # type: ignore[arg-type]
    assert resume(lesson.state) == resume(rehydrate(lesson.log))  # type: ignore[arg-type]


def test_the_context_holds_the_items_of_the_state_and_no_more() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    ctx = resume(lesson.state)
    s = lesson.state
    assert (ctx.last_prompt, ctx.last_response, ctx.released, ctx.articulated, ctx.outcomes) == (
        s.last_prompt, s.last_response, s.released, s.articulated, s.resolutions)
    assert set(ResumeContext.__dataclass_fields__) == {"claim", "last_prompt", "last_response", "released", "articulated", "outcomes", "next"}


# --- the next step ----------------------------------------------------------------------------------------------------------------------


def test_the_next_step_is_the_policys_reaction_with_a_pending_welcome_taken_as_done() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))  # a follow-up is offered
    before = next_step(lesson.state)
    assert before == Next(NextKind.REACT, M.PROBE)
    lesson.must(lesson.resume(gap_s=5))  # not discarded: the contribution is still pending, the welcome comes first
    assert lesson.state.reengage and lesson.state.phase.label is Label.CLAIM
    assert next_step(lesson.state) == before  # what the session will do after the welcome
    lesson.must(lesson.say(M.RE_ENGAGE))
    chosen = policy(lesson.state)
    assert chosen is not None and chosen.move is M.PROBE


def test_the_next_step_of_a_discarded_contribution_is_to_ask_again() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.resume(gap_s=500))
    ctx = resume(lesson.state)
    assert ctx.last_response is not None and ctx.last_response.stale
    assert ctx.next == Next(NextKind.REASK, prompt=ctx.last_prompt)


def test_the_next_step_while_awaiting_is_the_prompt_again() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.resume())
    ctx = resume(lesson.state)
    assert ctx.next is not None and ctx.next.kind is NextKind.REASK and ctx.next.prompt == lesson.state.last_prompt


def test_a_stop_a_hold_and_a_spent_budget_come_before_everything_else() -> None:
    stopped = Lesson().to_question()
    stopped.must(stopped.hear(Label.STOP, STOP_WORDS))
    assert resume(stopped.state).next == Next(NextKind.WRAP_UP, M.WRAP_UP)
    held = Lesson().to_question()
    held.must(held.hear(Label.DISCLOSURE, "Something happened to me that I need to tell someone."))
    assert resume(held.state).next == Next(NextKind.SAFE_RESPONSE, M.SAFE_RESPONSE)
    late = Lesson(plan=validity_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=60)))
    late.must(late.say(M.FRAME, advance=45))
    assert resume(late.state).next == Next(NextKind.WRAP_UP, M.WRAP_UP)


def test_a_session_that_is_over_has_no_next_step() -> None:
    lesson = reaching_a_claim()
    assert lesson.state.status is Status.COMPLETED and next_step(lesson.state) is None and resume(lesson.state).next is None
    ended = Lesson().to_question()
    ended.must(ended.end())
    assert next_step(ended.state) is None


def test_a_paused_session_has_a_next_step_for_when_it_resumes() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.pause())
    assert lesson.state.status is Status.PAUSED
    assert next_step(lesson.state) == Next(NextKind.REASK, prompt=lesson.state.last_prompt)


# --- the claim --------------------------------------------------------------------------------------------------------------------


def test_the_claim_is_the_open_questions_or_the_next_guide_steps() -> None:
    lesson = Lesson(plan=two_claims_plan())
    assert current_question(lesson.state) == VALIDITY.ref  # the framing first: the first question's claim is what is ahead
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    assert current_question(lesson.state) == lesson.state.q.claim == VALIDITY.ref  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert current_question(lesson.state) == lesson.state.plan.steps[2].claim_ref  # the next question, not yet asked


def test_a_plan_with_a_guide_step_last_has_no_claim_once_it_is_resolved() -> None:
    plan = plan_of([frame(), guide(VALIDITY)], [VALIDITY])
    lesson = Lesson(plan=plan).to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert resume(lesson.state).claim is None and resume(lesson.state).next == Next(NextKind.WRAP_UP, M.WRAP_UP)
