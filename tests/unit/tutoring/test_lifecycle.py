"""TUT-I1: lifecycle (specs/001-tutoring invariants.md): legal transitions, terminal states absorb, completed means every graded step
resolved. Also the start of a session (data-model §4) and the commands that end one."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    LessonSession,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PauseReason,
    PauseSession,
    PlanParams,
    QuestionResolved,
    RecordResponse,
    ResumeSession,
    SessionClosed,
    SessionPaused,
    SessionStarted,
    Status,
    StepKind,
    allowed,
    decide,
    evolve,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.values import AWAIT_GRADED, READY
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import (
    ASK_OPEN,
    BRAVE,
    CONSENT_EPOCH,
    LEARNER,
    NEUTRAL,
    PLAN_REF,
    SESSION,
    Lesson,
    at,
    brave_plan,
    check,
    elicit,
    plan_of,
    start_command,
    started,
    two_words_plan,
    verdict,
)

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I1", "unit")


def kinds(events) -> list[str]:
    return [type(e).__name__ for e in events]


def play_to_the_check(L: Lesson) -> Lesson:
    """The canonical lesson up to its check, answered with a hint, then the use question answered."""
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird flying for the first time.")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave! Well done.")
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")
    L.hear(C.PARTIAL, text="I was at the park")
    L.say(M.ACKNOWLEDGE, "That sounds lovely.")
    return L


def complete(L: Lesson) -> Lesson:
    play_to_the_check(L)
    L.say(M.ASK, "What was the word for the bird that tried?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.RECAP, "Today we met brave.")
    L.say(M.WRAP_UP, "Goodbye, see you soon.")
    return L


# --- the start ----------------------------------------------------------------------------------------------------------------


def test_a_session_starts_active_at_the_first_step() -> None:
    plan = brave_plan()
    events = decide(None, start_command(plan, now=at(7)))
    assert isinstance(events, tuple) and len(events) == 1
    e = events[0]
    assert isinstance(e, SessionStarted)
    assert (e.cmd_id, e.at, e.session_id, e.learner_id, e.plan_ref, e.plan, e.consent_epoch_at_start, e.epoch) == (
        "c0", at(7), SESSION, LEARNER, PLAN_REF, plan, CONSENT_EPOCH, 1)
    s = evolve(None, e)
    assert (s.status, s.end_reason, s.epoch, s.cursor, s.phase, s.q, s.last_now, s.active) == (Status.ACTIVE, None, 1, 0, READY, None, at(7), at(0) - at(0))
    assert (s.applied, s.seq, s.version, s.consent_epoch_at_start) == (frozenset({"c0"}), 1, 1, CONSENT_EPOCH)
    assert (s.introduced, s.learned, s.resolutions, s.last_prompt, s.last_response) == (frozenset(), frozenset(), (), None, None)
    assert (s.stop_requested, s.safety_hold, s.reengage) == (False, False, False)
    assert (s.session_id, s.learner_id, s.plan_ref, s.plan, s.m) == (SESSION, LEARNER, PLAN_REF, plan, 5)


def test_a_session_does_not_start_twice_and_a_redelivered_start_is_a_no_op() -> None:
    s = started()
    assert decide(s, start_command(cmd_id="c0")) == ()
    assert decide(s, start_command(cmd_id="c9")) == Rejection("session_exists", "the session has started")


def test_a_session_starts_at_epoch_one() -> None:
    from socratic_ai_tutor.tutoring.domain import StartSession
    command = StartSession("c0", 2, at(0), SESSION, LEARNER, PLAN_REF, brave_plan(), 0)
    assert decide(None, command) == Rejection("stale_epoch", "a lesson starts at epoch 1")


def test_a_plan_that_is_not_well_formed_does_not_start_a_session() -> None:
    bad = plan_of([check(BRAVE), elicit(BRAVE)], [BRAVE])
    assert decide(None, start_command(bad)) == Rejection("ill_formed_plan", "1 problem(s): WF2 step 0")
    long_bad = plan_of([elicit(BRAVE)] * 4, [BRAVE], fallbacks=())
    refusal = decide(None, start_command(long_bad))
    assert isinstance(refusal, Rejection) and refusal.code == "ill_formed_plan"
    assert refusal.detail.startswith("") and "WF1 w-brave@1, WF5 missing" in refusal.detail  # at most five are listed
    assert refusal.detail.count("WF") == 5 and refusal.detail.startswith(f"{len(o_problems(long_bad))} problem(s): ")


def o_problems(plan) -> list:
    from socratic_ai_tutor.tutoring.domain import problems
    return list(problems(plan))


def test_nothing_but_a_start_can_begin_a_session_and_only_commands_are_decided() -> None:
    now = at(1)
    for command in (RecordResponse("c1", 1, now, "c0", None, C.SILENCE), CommitMove("c1", 1, now, M.NARRATE, NEUTRAL, verdict(NEUTRAL)),
                    PauseSession("c1", 1, now, PauseReason.DISCONNECTED), ResumeSession("c1", 2, now, "conn", 0),
                    EndSession("c1", 1, now, EndReason.ABANDONED)):
        assert decide(None, command) == Rejection("unknown_session", "the session has not started")
    assert decide(started(), "Narrate") == Rejection("unknown_command", "that is not a command of the lesson")  # type: ignore[arg-type]
    assert decide(None, None) == Rejection("unknown_command", "that is not a command of the lesson")  # type: ignore[arg-type]


def test_a_lesson_starts_with_session_started_and_goes_on_with_the_events_of_the_lesson() -> None:
    s = started()
    paused = SessionPaused("c1", at(1), PauseReason.DISCONNECTED)
    with pytest.raises(ValueError, match="^a lesson starts with SessionStarted and goes on with the events of the lesson$"):
        evolve(None, paused)
    with pytest.raises(ValueError, match="^a lesson starts once$"):
        evolve(s, decide(None, start_command(cmd_id="c5"))[0])  # type: ignore[index]
    with pytest.raises(ValueError, match="^a lesson starts with SessionStarted and goes on with the events of the lesson$"):
        evolve(s, "an event")  # type: ignore[arg-type]
    assert rehydrate([]) is None


def forged(move: MoveType, **fields) -> MoveCommitted:
    """A move event as no `decide` writes it: a field that the kind of move always carries is left out."""
    text = "Some words."
    return MoveCommitted("c90", at(90), move, text, verdict(text), (move,), "only_move", **fields)


def waiting_for_the_answer() -> LessonSession:
    L = Lesson(step_s=1).to_question()
    L.hear(C.INCORRECT)
    return L.state


def at_the_use_question() -> LessonSession:
    return replace(started(), cursor=2)  # step 2 of the plan is the open question: it has no objective


FORGED = (
    (started, M.ASK, {}, "prompt id"),
    (at_the_use_question, M.ASK, {"pid": "c90"}, "objective"),
    (started, M.ASK_OPEN, {}, "prompt id"),
    (started, M.REVEAL, {}, "prompt id"),
    (started, M.HINT, {"pid": "c90", "hint_after": 1, "frus_after": 0}, "open question"),
    (started, M.REDIRECT, {"pid": "c90", "redirects_after": 1, "frus_after": 0}, "open question"),
    (waiting_for_the_answer, M.HINT, {"pid": "c90", "hint_after": 1}, "frustration"),
    (waiting_for_the_answer, M.REDIRECT, {"pid": "c90", "redirects_after": 1}, "frustration"),
    (waiting_for_the_answer, M.HINT, {"pid": "c90", "frus_after": 0}, "hint level"),
    (waiting_for_the_answer, M.REDIRECT, {"pid": "c90", "frus_after": 0}, "redirect count"),
    (waiting_for_the_answer, M.HINT, {"hint_after": 1, "frus_after": 0}, "prompt id"),
    (waiting_for_the_answer, M.REDIRECT, {"redirects_after": 1, "frus_after": 0}, "prompt id"),
)


@pytest.mark.parametrize(("make", "move", "fields", "missing"), FORGED)
def test_evolve_refuses_a_move_event_without_what_decide_always_puts_in_it(make, move, fields, missing) -> None:
    state = make()
    with pytest.raises(ValueError, match=f"^the event has no {missing}$"):
        evolve(state, forged(move, **fields))
    assert evolve(state, forged(M.NARRATE)) is not None  # the state itself is fine: only the event is not


def test_evolve_reads_the_ladder_from_a_complete_hint_and_redirect_event() -> None:
    state = waiting_for_the_answer()
    hinted = evolve(state, forged(M.HINT, pid="c90", qid=state.q.qid, hint_after=1, frus_after=0))
    assert (hinted.q.hint, hinted.q.redirects, hinted.q.frus, hinted.phase, hinted.last_prompt.pid) == (1, 0, 0, AWAIT_GRADED, "c90")
    redirected = evolve(state, forged(M.REDIRECT, pid="c90", qid=state.q.qid, redirects_after=1, frus_after=1))
    assert (redirected.q.hint, redirected.q.redirects, redirected.q.frus, redirected.last_prompt.qid) == (0, 1, 1, state.q.qid)


# --- a completed lesson -------------------------------------------------------------------------------------------------------


def test_a_lesson_completes_when_every_graded_step_is_resolved_and_the_tutor_wraps_up() -> None:
    L = complete(Lesson())
    s = L.state
    assert (s.status, s.end_reason, s.cursor, s.q, s.phase) == (Status.COMPLETED, None, 5, None, READY)
    assert s.learned == {BRAVE.o} and s.introduced == {BRAVE.o}
    close = L.log[-1]
    assert isinstance(close, SessionClosed) and (close.status, close.reason) == (Status.COMPLETED, None)
    assert close.active_s == int(s.active.total_seconds()) == s.active.seconds
    assert [(r.kind, r.outcome, r.hint, r.grade) for r in s.resolutions] == [
        (StepKind.ELICIT, OutcomeKind.CORRECT, 1, o.Grade.CONFIDENT), (StepKind.CHECK, OutcomeKind.CORRECT, 0, o.Grade.CONFIDENT)]
    assert o.j1(s, L.log) and o.ref_fold(L.log) == s


def test_wrap_up_is_not_in_the_envelope_before_the_end_of_the_plan_unless_the_child_stops_or_the_budget_is_spent() -> None:
    L = Lesson()
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    assert L.say(M.WRAP_UP, "Bye.") == Rejection("move_not_allowed", "that move is not in the envelope")
    assert L.state.status is Status.ACTIVE


def test_a_budget_spent_ends_the_lesson_with_time_budget_and_a_stop_with_child_stopped() -> None:
    plan = brave_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=10))
    L = Lesson(plan, step_s=0)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=90)  # 90 s active: the reserve begins
    out = L.say(M.WRAP_UP, "That is all for today.")
    assert kinds(out) == ["MoveCommitted", "SessionClosed"]
    assert (L.state.status, L.state.end_reason) == (Status.ENDED, EndReason.TIME_BUDGET)
    assert out[1].active_s == 90 and (out[1].status, out[1].reason) == (Status.ENDED, EndReason.TIME_BUDGET)

    S = Lesson(step_s=1).to_question()
    S.hear(C.STOP_REQUEST)
    assert S.say(M.WRAP_UP, "Goodbye!")[1:] and (S.state.status, S.state.end_reason) == (Status.ENDED, EndReason.CHILD_STOPPED)


def test_a_stop_at_the_very_end_of_the_plan_is_still_a_completion() -> None:
    """The close reads the end of the plan before the stop (§7): a state built to show the order of the two."""
    from dataclasses import replace
    s = replace(started(), cursor=5, stop_requested=True)
    out = decide(s, CommitMove("c9", 1, at(3), M.WRAP_UP, NEUTRAL, verdict(NEUTRAL)))
    assert isinstance(out, tuple) and (out[-1].status, out[-1].reason) == (Status.COMPLETED, None)
    assert evolve(s, out[0]) is not None


def test_a_wrap_up_closes_with_the_unfinished_question() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    out = L.say(M.WRAP_UP, "Goodbye!")
    assert kinds(out) == ["MoveCommitted", "QuestionResolved", "SessionClosed"]
    resolved = out[1]
    assert isinstance(resolved, QuestionResolved)
    assert (resolved.outcome, resolved.hint, resolved.frus, resolved.grade, resolved.qid) == (OutcomeKind.UNFINISHED, 0, 0, None, "c2")
    assert L.state.q is None and L.state.status is Status.ENDED


# --- the commands that change the status --------------------------------------------------------------------------------------


def test_pause_then_resume_then_end() -> None:
    L = Lesson()
    assert kinds(L.pause(PauseReason.GUARDIAN_PAUSED)) == ["SessionPaused"] and L.state.status is Status.PAUSED
    assert L.pause() == Rejection("not_active", "the lesson is not active")  # only an active lesson pauses
    out = L.resume(10)
    assert kinds(out) == ["SessionResumed"] and (L.state.status, L.state.epoch, L.state.reengage) == (Status.ACTIVE, 2, True)
    assert kinds(L.end(EndReason.GUARDIAN_STOPPED)) == ["SessionClosed"]
    assert (L.state.status, L.state.end_reason) == (Status.ENDED, EndReason.GUARDIAN_STOPPED)


def test_a_paused_lesson_takes_no_move_and_no_response_until_it_resumes() -> None:
    L = Lesson(step_s=1).to_question()
    L.pause()
    refused = Rejection("not_active", "the lesson is not active")
    assert L.say(M.HINT, "Think of a bird flying for the first time.") == refused
    assert L.hear(C.INCORRECT) == refused
    assert L.state.status is Status.PAUSED and allowed(L.state) == frozenset()


def test_a_lesson_can_be_ended_from_paused_and_the_paused_time_is_not_active_time() -> None:
    L = Lesson(step_s=0)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=10)
    L.pause(advance=5)
    out = L.end(EndReason.ABANDONED, advance=7 * 86400)  # a week later: the abandonment job
    assert isinstance(out[0], SessionClosed) and (out[0].status, out[0].reason, out[0].active_s) == (Status.ENDED, EndReason.ABANDONED, 15)
    assert L.state.status is Status.ENDED and L.state.active.total_seconds() == 15


def test_a_resume_without_a_pause_is_legal() -> None:
    L = Lesson()
    L.resume()
    assert (L.state.status, L.state.epoch) == (Status.ACTIVE, 2) and o.i1_p(L.state, L.log)


@pytest.mark.parametrize("reason", [EndReason.CHILD_STOPPED, EndReason.TIME_BUDGET, EndReason.SAFETY])
def test_a_command_ends_a_lesson_for_four_reasons_only(reason: EndReason) -> None:
    L = Lesson()
    assert L.end(reason) == Rejection("end_reason", "that reason is not one a command can give")
    assert L.state.status is Status.ACTIVE


@pytest.mark.parametrize("reason", [EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW])
def test_the_four_reasons_end_a_lesson(reason: EndReason) -> None:
    L = Lesson()
    assert kinds(L.end(reason)) == ["SessionClosed"] and L.state.end_reason is reason and L.state.status is Status.ENDED


# --- terminal states absorb ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("make", [complete, lambda L: (L.end(), L)[1], lambda L: (L.to_question(), L.hear(C.UNSAFE), L.say(M.SAFE_RESPONSE, "You can tell a grown-up."), L)[3]])
def test_a_finished_lesson_refuses_every_command(make) -> None:
    L = make(Lesson())
    assert L.state.status.terminal
    n, now, epoch, text = L.n + 100, L.state.last_now, L.state.epoch, NEUTRAL
    refused = Rejection("terminal", "the lesson is over")
    assert decide(L.state, RecordResponse(f"x{n}", epoch, now, "c1", RedactedText("hello"), C.PARTIAL)) == refused
    assert decide(L.state, CommitMove(f"y{n}", epoch, now, M.NARRATE, text, verdict(text))) == refused
    assert decide(L.state, PauseSession(f"z{n}", epoch, now, PauseReason.NO_RESPONSE)) == refused
    assert decide(L.state, ResumeSession(f"u{n}", epoch + 1, now, "conn-x", 0)) == refused
    assert decide(L.state, EndSession(f"e{n}", epoch, now, EndReason.ABANDONED)) == refused
    assert decide(L.state, start_command(cmd_id=f"s{n}")) == Rejection("session_exists", "the session has started")


def test_a_completed_lesson_refuses_resume_end_and_pause_even_though_each_has_its_own_guard() -> None:
    L = complete(Lesson())
    assert L.state.status is Status.COMPLETED
    assert isinstance(L.resume(), Rejection) and isinstance(L.end(), Rejection) and isinstance(L.pause(), Rejection)
    assert L.state.status is Status.COMPLETED and o.j1(L.state, L.log)


def test_the_status_never_leaves_the_legal_transitions() -> None:
    L = Lesson()
    L.pause()
    L.resume()
    L.pause()
    L.end()
    assert o.i1_p(L.state, L.log) and [e.type_ref for e in L.log] == [
        "SessionStarted@v1", "SessionPaused@v1", "SessionResumed@v1", "SessionPaused@v1", "SessionClosed@v1"]


def test_the_coherence_of_an_open_question_holds_until_the_lesson_closes() -> None:
    L = Lesson().to_question()
    assert L.state.phase == AWAIT_GRADED and L.state.q is not None and o.i1_s1_2(L.state)
    assert o.j1(L.state, L.log)
    L.hear(C.STOP_REQUEST)
    L.say(M.WRAP_UP, "Goodbye!")
    assert L.state.q is None and o.j1(L.state, L.log)  # the question closed with the lesson


def test_a_two_word_lesson_is_complete_only_when_both_questions_are_resolved() -> None:
    L = Lesson(two_words_plan())
    assert L.state.m == 10 and o.i1_s1_1(L.state)
    assert o.i1_s1_3(L.state, L.log) and ASK_OPEN.kind is StepKind.ASK_OPEN
