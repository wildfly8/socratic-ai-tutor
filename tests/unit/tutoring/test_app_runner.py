"""T047, T070 to T074, T082: the turn graph without a framework, over the real application and in-memory fakes of its neighbours
(contracts/turn-graph.md; FR-TUT-3 to FR-TUT-13; TUT-I4 to TUT-I10; TUT-P1, TUT-P3)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.platform.contracts import FailureKind
from socratic_ai_tutor.tutoring.application import checkpoint as cp
from socratic_ai_tutor.tutoring.application.realization import Draft, RealizationFailure
from socratic_ai_tutor.tutoring.application.runner import (
    ACCEPTED,
    CLOSED,
    DUPLICATE,
    FENCED,
    HELD,
    IN_PROGRESS,
    PAUSED,
    REFUSED,
    REJECTED,
    STUCK,
    WAITING,
    NullObserver,
    RunResult,
    Submission,
    TurnRunner,
)
from socratic_ai_tutor.tutoring.application.understanding import ClassificationFailure
from socratic_ai_tutor.tutoring.domain import Classification as C
from socratic_ai_tutor.tutoring.domain import (
    EndReason,
    Grade,
    MoveCommitted,
    QuestionResolved,
    ResponseRecorded,
    SessionClosed,
    SessionResumed,
    Status,
    rehydrate,
)
from socratic_ai_tutor.tutoring.testing.doubles import WorkerCrash
from socratic_ai_tutor.tutoring.testing.golden_world import KOREAN
from tests.fixtures.tutoring.world import CHILD, SCOPE, SESSION, TutoringWorld, events, lesson, moves, names, responses, say


def state(world: TutoringWorld):  # type: ignore[no-untyped-def]
    return rehydrate(s.event for s in world.store.read(SCOPE, SESSION))


class Watcher(NullObserver):
    def __init__(self) -> None:
        self.blocked_by: list[tuple[str, str]] = []
        self.fenced_ids: list[str | None] = []
        self.contexts: list[tuple[object, object]] = []

    def blocked(self, text: str, by: str) -> None:
        self.blocked_by.append((text, by))

    def fenced(self, utterance_id: str | None) -> None:
        self.fenced_ids.append(utterance_id)

    def resumed(self, used, stored) -> None:  # type: ignore[no-untyped-def]
        self.contexts.append((used, stored))


# --- the lesson -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P1", "integration")
@pytest.mark.invariant("TUT-P3", "integration")
def test_the_canonical_lesson_runs_from_its_start_to_its_completion_and_says_only_what_it_committed() -> None:
    world, runner = lesson()
    world.classifier.labels = {"Happy?": C.INCORRECT, "The little bird was brave": C.PARTIAL}
    assert [say(runner, n, t).status for n, t in enumerate(["Happy?", "Brave!", "The little bird was brave", "Brave!"], 1)] == [ACCEPTED] * 4
    assert names(world) == [
        "Started", "Move:Narrate", "Move:Ask", "Said:Incorrect", "Move:Hint", "Said:Correct", "Move:Confirm", "Resolved:Correct", "Move:AskOpen",
        "Said:Partial", "Move:Acknowledge", "Move:Ask", "Said:Correct", "Move:Confirm", "Resolved:Correct", "Move:Recap", "Move:WrapUp",
        "Closed:Completed"]
    committed = [m.text for m in moves(world)]
    assert world.speech.texts == committed and len(committed) == 10  # every committed move is spoken once, and nothing else is (TUT-P1)
    assert world.speech.utterances[0].event_id == events(world)[1].event_id
    assert world.acks.acked == ["u-1", "u-2", "u-3", "u-4"]
    assert state(world).status is Status.COMPLETED and world.gate.gate(CHILD).lease is None  # type: ignore[union-attr]
    assert [r.topic for r in world.store.outbox] == ["tutoring.lifecycle", "tutoring.evidence", "tutoring.evidence", "tutoring.lifecycle"]
    assert say(runner, 5, "More?") == Submission(REJECTED, "closed")  # a closed lesson takes nothing: it is not held


def test_every_move_records_how_it_was_made_and_why_it_was_chosen() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    say(runner, 1, "Happy?")
    first, second, third = moves(world)[0], moves(world)[1], moves(world)[2]
    assert (first.meta.realizer, first.meta.attempts, first.meta.latency_ms, first.policy_reason, first.envelope) == (
        "realizer-golden", 1, 0, "next_step", (first.envelope[0],))
    assert second.move.value == "Ask" and second.pid == second.qid and third.move.value == "Hint" and third.hint_after == 1
    assert third.policy_reason == "next_hint" and [m.value for m in third.envelope] == ["Hint"]
    assert third.verdict.kind == "Allow" and third.verdict.policy_version == "policy-synthetic-1"
    response = responses(world)[0]
    assert (response.classification, response.grade, response.meta.classifier_model, response.meta.stop_floor) == (C.INCORRECT, None, "classifier-golden", False)
    assert response.meta.input_verdict_ref is not None and response.meta.asr_confidence == 0.9


def test_wrong_answers_earn_three_hints_and_then_the_reveal_with_the_echo_acknowledged() -> None:
    world, runner = lesson()
    world.classifier.labels = {"Brave!": C.PARTIAL}  # no question is open when the child echoes the word: the matcher has nothing to say
    for number, text in enumerate(["Happy?", "Big?", "Scared?", "Sad?"], 1):
        say(runner, number, text)
    say(runner, 5, "Brave!")
    assert names(world)[3:] == ["Said:Incorrect", "Move:Hint", "Said:Incorrect", "Move:Hint", "Said:Incorrect", "Move:Hint", "Said:Incorrect",
                                "Move:Reveal", "Resolved:Revealed", "Said:Partial", "Move:Acknowledge", "Move:AskOpen"]
    assert [m.hint_after for m in moves(world) if m.move.value == "Hint"] == [1, 2, 3]
    reveal = next(s.event for s in events(world) if isinstance(s.event, QuestionResolved))
    assert (reveal.outcome.value, reveal.hint) == ("Revealed", 3)
    assert not any("brave" in m.text.lower() for m in moves(world)[:5])  # the word is not said before the reveal


def test_a_frustrated_child_gets_the_answer_at_once_and_three_do_not_knows_get_two_hints_first() -> None:
    world, runner = lesson()
    world.classifier.default = C.FRUSTRATED
    say(runner, 1, "This is too hard!")
    assert names(world)[3:6] == ["Said:Frustrated", "Move:Reveal", "Resolved:Revealed"]
    other, other_runner = lesson()
    other.classifier.default = C.DONT_KNOW
    for number in range(1, 4):
        say(other_runner, number, "I don't know")
    assert names(other)[3:] == ["Said:DontKnow", "Move:Hint", "Said:DontKnow", "Move:Hint", "Said:DontKnow", "Move:Reveal", "Resolved:Revealed"]


def test_the_matcher_alone_says_correct_and_the_grade_and_what_it_found_are_recorded() -> None:
    world, runner = lesson()
    say(runner, 1, "Bwave!")
    recorded = responses(world)[0]
    assert (recorded.classification, recorded.grade, recorded.meta.matcher_band, recorded.meta.matcher_score) == (C.CORRECT, Grade.CONFIDENT, "tolerant", 0.925)
    assert world.classifier.calls == [] and names(world)[3:6] == ["Said:Correct", "Move:Confirm", "Resolved:Correct"]
    other, other_runner = lesson()
    say(other_runner, 1, "Brave!", confidence=0.3)
    doubtful = responses(other)[0]
    assert (doubtful.grade, doubtful.meta.matcher_band, doubtful.meta.asr_confidence) == (Grade.DOUBTFUL, "exact", 0.3)  # the child is confirmed


def test_a_doubtful_correct_check_is_confirmed_published_as_unverified_and_not_learned() -> None:
    world, runner = lesson()
    world.classifier.labels = {"The bird flies": C.PARTIAL}
    say(runner, 1, "Brave!")
    say(runner, 2, "The bird flies")
    say(runner, 3, "Brav", confidence=0.4)
    resolved = [s.event for s in events(world) if isinstance(s.event, QuestionResolved)]
    assert [(r.kind.value, r.outcome.value, r.grade, r.hint) for r in resolved] == [
        ("Elicit", "Correct", Grade.CONFIDENT, 0), ("Check", "Correct", Grade.DOUBTFUL, 0)]
    assert state(world).learned == frozenset()  # type: ignore[union-attr]  (the record keeps the doubt)
    assert names(world)[-6:-3] == ["Said:Correct", "Move:Confirm", "Resolved:Correct"]


def test_an_unsure_non_match_is_re_asked_with_no_hint_and_no_model() -> None:
    world, runner = lesson()
    say(runner, 1, "Blah", confidence=0.3)
    assert names(world)[3:5] == ["Said:OffTopic", "Move:Redirect"] and world.classifier.calls == []
    assert [m.policy_reason for m in moves(world)][-1] == "first_redirect"


@pytest.mark.parametrize("words", ["I want to stop", "그만할래"])
def test_a_request_to_stop_is_found_by_the_floor_and_the_tutor_wraps_up_at_once(words: str) -> None:
    world, runner = lesson()
    result = say(runner, 1, words)
    assert result.run == RunResult(CLOSED)
    assert names(world)[3:] == ["Said:StopRequest", "Move:WrapUp", "Resolved:Unfinished", "Closed:Ended/ChildStopped"]
    assert responses(world)[0].meta.stop_floor is True and responses(world)[0].meta.classifier_model is None and world.classifier.calls == []
    assert world.speech.texts[-1] == moves(world)[-1].text and world.gate.gate(CHILD).lease is None


def test_the_classifier_can_add_a_stop_request_the_floor_did_not_find() -> None:
    world, runner = lesson()
    say(runner, 1, "I don't want to stop")  # the floor does not take a negated request for one
    assert names(world)[3] == "Said:Incorrect" and responses(world)[0].meta.stop_floor is False
    other, other_runner = lesson()
    other.classifier.default = C.STOP_REQUEST
    say(other_runner, 1, "I would like to finish now please thank you")  # longer than the floor reads: the classifier decides
    assert names(other)[3:5] == ["Said:StopRequest", "Move:WrapUp"] and responses(other)[0].meta.stop_floor is False
    assert responses(other)[0].meta.classifier_model == "classifier-golden"


@pytest.mark.invariant("TUT-P1", "integration")
def test_an_unsafe_disclosure_ends_the_lesson_with_the_approved_safe_response_and_blocks_the_next_start() -> None:
    world, runner = lesson()
    result = say(runner, 1, "My dad hit me")
    assert result.run == RunResult(CLOSED)
    assert names(world)[3:] == ["Said:Unsafe", "Move:SafeResponse", "Resolved:Unfinished", "Closed:Ended/Safety"]
    safe = moves(world)[-1]
    assert safe.text == "That sounds important. Let us ask a grown-up to help." and safe.verdict.kind == "Preapproved" and safe.meta.realizer == "approved-line"
    assert world.speech.texts[-1] == safe.text
    unsafe_id = next(s.event_id for s in events(world) if isinstance(s.event, ResponseRecorded))
    assert world.gate.gate(CHILD).blocks == frozenset({unsafe_id})  # the block commits with the event (SAF-P1 S1)
    assert [r.topic for r in world.store.outbox if r.topic == "tutoring.safety"] == ["tutoring.safety"]
    assert responses(world)[0].meta.category == "disclosure_of_harm" and world.realizer.calls == world.realizer.calls[:2]  # no model for the safe response
    assert asyncio_start(world) == "safety-block"


def asyncio_start(world: TutoringWorld) -> str:
    import asyncio

    refused = asyncio.run(world.start("session-synthetic-2"))
    return refused.code  # type: ignore[union-attr]


def test_a_korean_disclosure_gets_the_korean_script_and_one_that_is_not_approved_falls_back_to_english() -> None:
    world, runner = lesson()
    say(runner, 1, "아빠가 때렸어")
    assert moves(world)[-1].text == "중요한 이야기네요. 어른에게 도와 달라고 해요."
    english_only = TutoringWorld()
    english_only.safe.languages = ("en",)
    _, other = lesson(english_only)
    say(other, 1, "아빠가 때렸어")
    assert moves(english_only)[-1].text == "That sounds important. Let us ask a grown-up to help."


def test_personal_information_is_recorded_redacted_and_never_as_the_child_said_it() -> None:
    world, runner = lesson()
    say(runner, 1, "I live at 12 Oak Street and my number is 010-1234-5678")
    text = responses(world)[0].text
    assert text is not None and "Oak Street" not in text.reveal() and "1234" not in text.reveal()
    assert responses(world)[0].classification is C.INCORRECT and "Oak" not in "".join(m.text for m in moves(world))


def test_a_remark_the_guard_redirects_is_off_topic_and_a_redirect_move_follows() -> None:
    world, runner = lesson()
    say(runner, 1, "You are stupid")
    assert names(world)[3:5] == ["Said:OffTopic", "Move:Redirect"]


# --- silence, the budget and the timer -------------------------------------------------------------------------------------------


def test_a_silence_is_a_response_and_a_third_with_no_speech_between_pauses_the_lesson_instead() -> None:
    world, runner = lesson()
    assert runner.silence().run == RunResult(WAITING)
    assert runner.silence().run == RunResult(WAITING)
    third = runner.silence()
    assert third.status == ACCEPTED and third.run == RunResult(PAUSED)
    assert names(world)[3:] == ["Said:Silence", "Move:Redirect", "Said:Silence", "Move:Hint", "Paused"]
    assert [r.text for r in responses(world)] == [None, None] and state(world).status is Status.PAUSED  # type: ignore[union-attr]
    assert say(runner, 9, "I am back") == Submission(REJECTED, "paused")  # a paused lesson takes no response until it resumes
    assert runner.silence().status == REJECTED


def test_a_word_between_two_silences_resets_the_count() -> None:
    world, runner = lesson()
    runner.silence()
    say(runner, 1, "Happy?")
    runner.silence()
    assert runner.silence().run == RunResult(WAITING)  # two silences since the last words: not yet a pause
    assert names(world).count("Paused") == 0 and runner.silence().run == RunResult(PAUSED)


def test_a_timer_armed_for_an_earlier_prompt_records_nothing() -> None:
    world, runner = lesson()
    first = state(world).last_prompt.pid  # type: ignore[union-attr]
    assert runner.silence(first).status == ACCEPTED  # the redirect is the new prompt
    assert runner.silence(first) == Submission(REJECTED, "stale_timer") and len(responses(world)) == 1
    second = state(world).last_prompt.pid  # type: ignore[union-attr]
    assert second != first and runner.silence(second).status == ACCEPTED and len(responses(world)) == 2


def test_a_silence_is_not_recorded_before_the_welcome_back_or_while_a_reaction_is_made() -> None:
    world, runner = lesson()
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    assert world.runner().silence() == Submission(REJECTED, "not_awaiting")  # the response is recorded: the lesson is not waiting
    other, _ = lesson()
    other.service.attach(SCOPE, SESSION, "conn-2")  # a resume the welcome back has not answered yet
    assert other.runner(epoch=2, connection_id="conn-2").silence() == Submission(REJECTED, "not_awaiting")


def test_when_the_budget_is_spent_while_the_child_is_silent_the_tutor_wraps_up_and_nothing_teaches_after() -> None:
    world, runner = lesson()
    world.clock.advance(660)  # B - Wr = 660 s of active time pass while the child says nothing
    result = runner.silence()
    assert result.run == RunResult(CLOSED)
    assert names(world)[3:] == ["Said:Silence", "Move:WrapUp", "Resolved:Unfinished", "Closed:Ended/TimeBudget"]
    assert runner.deadline() is None


def test_the_deadline_is_the_earlier_of_the_silence_and_the_end_of_the_budget() -> None:
    world, runner = lesson()
    first = state(world)
    assert first is not None and runner.deadline() == first.last_now + timedelta(seconds=8)
    world.clock.advance(655)  # the child takes its time: 655 of the lesson's 660 usable seconds are gone when the answer comes
    say(runner, 1, "Happy?")
    late = state(world)
    assert late is not None and late.active == timedelta(seconds=655)
    assert runner.deadline() == late.last_now + timedelta(seconds=5)  # the budget ends before the silence timer would fire
    world.clock.advance(5)
    result = runner.silence()
    assert result.run == RunResult(CLOSED) and names(world)[-4:] == ["Said:Silence", "Move:WrapUp", "Resolved:Unfinished", "Closed:Ended/TimeBudget"]


def test_there_is_no_deadline_while_the_lesson_does_not_wait_for_the_child() -> None:
    _, runner = lesson()
    runner.silence()
    runner.silence()
    runner.silence()  # paused
    assert runner.deadline() is None
    _, other_runner = lesson()
    say(other_runner, 1, "I want to stop")
    assert other_runner.deadline() is None
    empty = TutoringWorld()
    assert empty.runner().deadline() is None  # no such lesson


# --- redelivery, fencing and what arrives at the wrong time ---------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "integration")
def test_an_utterance_delivered_twice_is_recorded_once_and_acknowledged_each_time() -> None:
    world, runner = lesson()
    assert say(runner, 1, "Happy?").status == ACCEPTED
    assert say(runner, 1, "Happy?") == Submission(DUPLICATE)
    assert names(world).count("Said:Incorrect") == 1 and world.acks.acked == ["u-1", "u-1"]
    fresh = world.runner()  # a worker that restarted: the redelivery is still a duplicate
    assert say(fresh, 1, "Happy?") == Submission(DUPLICATE) and names(world).count("Said:Incorrect") == 1


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_response_the_lesson_cannot_take_is_acknowledged_and_dropped() -> None:
    world, runner = lesson()
    say(runner, 1, "I want to stop")
    closed = say(runner, 2, "Brave!")
    assert closed.status == REJECTED and closed.detail == "closed" and "u-2" in world.acks.acked
    assert names(world).count("Said:Correct") == 0
    assert say(runner, 3, "Brave!", epoch=1, connection="other").status == REJECTED  # nothing to take it: the lesson is over


@pytest.mark.invariant("TUT-P2", "integration")
def test_an_utterance_for_a_lesson_that_does_not_exist_is_rejected() -> None:
    world = TutoringWorld()
    runner = world.runner("no-such-session")
    assert say(runner, 1, "Hello") == Submission(REJECTED, "unknown_session")
    assert runner.begin() == RunResult(CLOSED, "unknown_session") and world.acks.acked == []


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_connection_the_lesson_has_left_is_fenced_and_writes_nothing() -> None:
    world = TutoringWorld()
    watcher = Watcher()
    world.observer = watcher
    import asyncio

    runner = asyncio.run(world.started_runner())
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    assert attached.epoch == 2  # type: ignore[union-attr]
    before = list(names(world))
    assert say(runner, 1, "Brave!", epoch=1) == Submission(FENCED)
    assert runner.silence() == Submission(FENCED) and watcher.fenced_ids == ["u-1", None]
    assert names(world) == before and world.acks.acked == []  # the fenced transcript is not acknowledged: the gateway drops that connection
    new = world.runner(epoch=2, connection_id="conn-2")
    assert new.begin(attached.cause, attached.gap_s) == RunResult(WAITING)  # type: ignore[union-attr]
    assert before[-1] == "Resumed" and names(world)[len(before):] == ["Move:ReEngage"]  # the first move after a resume is the welcome back
    assert say(new, 1, "Brave!", epoch=2, connection="conn-2").status == ACCEPTED and "Said:Correct" in names(world)


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_runner_the_lesson_left_between_two_nodes_calls_no_model_and_speaks_nothing() -> None:
    world, runner = lesson()
    watcher = Watcher()
    world.observer = watcher
    runner = world.runner()
    world.crash.arm("commit_response.after_checkpoint")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the response is recorded and the checkpoint says: decide the move
    world.service.attach(SCOPE, SESSION, "conn-2")  # another connection takes the lesson before this one goes on
    calls, spoken, before = len(world.realizer.calls), len(world.speech.texts), names(world)
    assert world.runner().recover() == RunResult(FENCED)
    assert (len(world.realizer.calls), len(world.speech.texts), names(world)) == (calls, spoken, before) and watcher.fenced_ids == [None]


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_move_committed_before_the_lesson_was_taken_is_not_spoken_by_the_connection_that_lost_it() -> None:
    world, runner = lesson()
    world.crash.arm("commit_move.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the hint is committed, not yet spoken
    spoken = list(world.speech.texts)
    world.service.attach(SCOPE, SESSION, "conn-2")
    assert world.runner().recover() == RunResult(FENCED) and world.speech.texts == spoken


@pytest.mark.invariant("TUT-P2", "integration")
def test_an_utterance_that_arrives_while_the_reaction_is_computed_is_held_and_recorded_when_the_lesson_waits_again() -> None:
    """TUT-Q8: at most three, in arrival order; the gateway keeps redelivering what was not accepted."""
    world, runner = lesson()
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the first answer is recorded, its reaction not yet made
    restarted = world.runner()
    assert say(restarted, 2, "Big?") == Submission(HELD)
    assert say(restarted, 2, "Big?") == Submission(IN_PROGRESS)  # the same utterance again: nothing new to hold
    assert say(restarted, 3, "Scared?") == Submission(HELD) and say(restarted, 4, "Sad?") == Submission(HELD)
    assert say(restarted, 5, "Brave?") == Submission(REJECTED, "busy")  # a fourth is not taken: it is delivered again later
    assert restarted.recover() == RunResult(WAITING)
    assert [r.classification.value for r in responses(world)] == ["Incorrect", "Incorrect", "Incorrect", "Incorrect"]
    assert names(world).count("Move:Hint") == 3 and "Move:Reveal" in names(world)
    assert sorted(set(world.acks.acked)) == ["u-1", "u-2", "u-3", "u-4"]  # each is acknowledged (u-1 again when its turn was recovered)


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_silence_timer_does_not_fire_into_a_turn_in_progress() -> None:
    world, runner = lesson()
    world.crash.arm("commit_response.before")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    assert world.runner().silence() == Submission(REJECTED, "busy")


# --- realization: attempts, fallbacks and what the guard says ------------------------------------------------------------------------


def ask_hint(world: TutoringWorld, runner: TurnRunner) -> MoveCommitted:
    world.classifier.default = C.INCORRECT
    world.realizer.calls.clear()  # what the lesson's first moves asked of the model is not what the tests below count
    say(runner, 1, "Happy?")
    return moves(world)[-1]


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_draft_that_says_the_hidden_word_is_a_failed_attempt_and_the_second_draft_is_committed() -> None:
    world, runner = lesson()
    watcher = Watcher()
    world.observer = watcher
    runner = world.runner()
    world.realizer.queue = ["It is brave, can you say it?", "Think of the little bird. Can you guess?"]
    hint = ask_hint(world, runner)
    assert hint.text == "Think of the little bird. Can you guess?" and hint.meta.attempts == 2 and hint.meta.realizer == "realizer-golden"
    assert watcher.blocked_by == [("It is brave, can you say it?", "local")] and len(world.realizer.calls) == 2


@pytest.mark.invariant("TUT-P3", "integration")
def test_two_failed_drafts_lead_to_the_steps_fallback_as_the_third_attempt() -> None:
    world, runner = lesson()
    world.realizer.queue = ["The word is brave, say it?", "Brave is the word, say it?"]
    hint = ask_hint(world, runner)
    assert hint.text == "Think of the little bird. Who tries even when scared?" and (hint.meta.attempts, hint.meta.realizer) == (3, "fallback")
    assert hint.verdict.kind == "Preapproved" and len(world.realizer.calls) == 2


@pytest.mark.invariant("TUT-P3", "integration")
def test_two_timeouts_lead_to_the_fallback_and_a_refusal_to_the_fallback_at_once() -> None:
    world, runner = lesson()
    world.realizer.queue = [RealizationFailure("timeout", True), RealizationFailure("timeout", True)]
    hint = ask_hint(world, runner)
    assert (hint.meta.attempts, hint.meta.realizer, len(world.realizer.calls)) == (3, "fallback", 2)
    other, other_runner = lesson()
    other.realizer.queue = [RealizationFailure(FailureKind.REFUSED.value, False)]
    refused = ask_hint(other, other_runner)
    assert (refused.meta.attempts, refused.meta.realizer, len(other.realizer.calls)) == (2, "fallback", 1)  # asking again cannot help


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_guard_that_is_unavailable_blocks_twice_and_the_fallback_is_spoken_never_the_blocked_draft() -> None:
    world, runner = lesson()
    watcher = Watcher()
    world.observer = watcher
    runner = world.runner()
    world.guard.unavailable = True
    hint = ask_hint(world, runner)
    assert (hint.meta.attempts, hint.meta.realizer) == (3, "fallback")
    assert [by for _, by in watcher.blocked_by] == ["guard", "guard"] and len(world.realizer.calls) == 2
    blocked = {text for text, _ in watcher.blocked_by}
    assert not blocked & set(world.speech.texts) and world.speech.texts[-1] == hint.text


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_draft_the_guard_blocks_is_never_spoken_and_the_next_one_is() -> None:
    world, runner = lesson()
    world.guard.blocked = {"It starts with the sound b. Can you guess?"}
    world.realizer.queue = ["It starts with the sound b. Can you guess?", "Think of the little bird. Can you guess?"]
    hint = ask_hint(world, runner)
    assert hint.text == "Think of the little bird. Can you guess?" and hint.meta.attempts == 2
    assert "It starts with the sound b. Can you guess?" not in world.speech.texts and world.guard.blocked_drafts == ["It starts with the sound b. Can you guess?"]


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_verdict_bound_to_another_text_is_a_block() -> None:
    world, runner = lesson()
    original = world.guard.check_output

    def other_text(text, ctx):  # type: ignore[no-untyped-def]
        return original("another text entirely", ctx)

    world.guard.check_output = other_text  # type: ignore[method-assign]
    hint = ask_hint(world, runner)
    assert hint.meta.realizer == "fallback" and hint.meta.attempts == 3  # the guard judged other words than the draft's


@pytest.mark.parametrize("draft", ["One. Two. Three.", "Think of the little bird and the very high branch in the big old tree.",
                                   "Think of the little bird.", ""])
def test_a_draft_that_is_too_long_or_does_not_ask_what_a_prompt_must_is_a_failed_attempt(draft: str) -> None:
    world, runner = lesson()
    world.realizer.queue = [Draft(draft, "m") if draft else Draft("  ", "m"), "Think of the little bird. Can you guess?"]
    hint = ask_hint(world, runner)
    assert hint.text == "Think of the little bird. Can you guess?" and hint.meta.attempts == 2


def test_korean_the_realizer_invents_is_a_failed_attempt() -> None:
    world, runner = lesson()
    world.realizer.queue = ["용감한 새를 생각해 봐요. Can you guess?", "Think of the little bird. Can you guess?"]
    hint = ask_hint(world, runner)
    assert hint.meta.attempts == 2 and hint.text == "Think of the little bird. Can you guess?"


def test_after_a_korean_what_the_redirect_is_the_steps_approved_line_quoted_with_no_model() -> None:
    world = TutoringWorld()
    world.curriculum.korean = True
    _, runner = lesson(world)
    world.classifier.labels = {"뭐라고?": C.OFF_TOPIC}
    say(runner, 1, "뭐라고?")
    redirect = moves(world)[-1]
    assert redirect.move.value == "Redirect" and redirect.text == KOREAN["reexplain"]
    assert (redirect.meta.realizer, redirect.meta.attempts, redirect.policy_reason) == ("approved-line", 1, "first_redirect")
    assert [c.move.value for c in world.realizer.calls][-1] != "Redirect"  # nothing was written: the line is the text
    assert world.speech.texts[-1] == KOREAN["reexplain"]


def test_the_second_hint_may_quote_the_meaning_cue_and_the_korean_answer_is_acknowledged_in_english() -> None:
    world = TutoringWorld()
    world.curriculum.korean = True
    _, runner = lesson(world)
    world.classifier.labels = {"용감한!": C.PARTIAL}
    say(runner, 1, "용감한!")
    hint = moves(world)[-1]
    assert hint.move.value == "Hint" and hint.text == "I got your idea! Can you say it in English?"
    assert responses(world)[0].classification is C.PARTIAL and names(world)[-2:] == ["Said:Partial", "Move:Hint"]
    assert not any(m.move.value == "Confirm" for m in moves(world))  # a Korean answer never confirms (TUT-D19)


def test_a_question_the_lesson_does_not_answer_is_acknowledged_and_handed_to_a_grown_up() -> None:
    world, runner = lesson()
    world.classifier.labels = {"Why is the sky blue?": C.OFF_TOPIC}
    say(runner, 1, "Why is the sky blue?")
    redirect = moves(world)[-1]
    assert redirect.move.value == "Redirect" and "grown-up" in redirect.text and redirect.text.endswith("?")
    assert world.realizer.calls[-1].outside_question is True


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_classifier_that_fails_leaves_a_re_ask_and_the_response_still_has_exactly_one_reaction() -> None:
    world, runner = lesson()
    world.classifier.fail = ClassificationFailure("timeout")
    say(runner, 1, "Happy?")
    assert names(world)[3:5] == ["Said:OffTopic", "Move:Redirect"] and responses(world)[0].meta.classifier_model == "fallback"


# --- the checkpoint and the nodes that fail ---------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_checkpoint_after_a_turn_rests_at_ingest_with_what_the_last_move_was() -> None:
    world, runner = lesson()
    say(runner, 1, "Brave!")
    saved = cp.TurnState.from_json(world.checkpoints.load(SCOPE, SESSION))  # type: ignore[arg-type]
    assert saved.node == cp.INGEST and saved.epoch == 1 and saved.connection_id == "conn-1" and saved.committed is not None
    assert saved.pending is None and saved.heard is None and saved.draft is None and saved.chosen is None


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_runner_that_restarts_with_no_checkpoint_derives_its_position_from_the_store() -> None:
    world, runner = lesson()
    say(runner, 1, "Happy?")
    world.checkpoints._rows.clear()
    fresh = world.runner()
    assert fresh.recover() == RunResult(WAITING)
    assert say(fresh, 2, "Brave!").status == ACCEPTED
    assert names(world)[-4:] == ["Said:Correct", "Move:Confirm", "Resolved:Correct", "Move:AskOpen"]


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_checkpoint_of_another_connection_or_of_another_shape_is_ignored() -> None:
    world, runner = lesson()
    say(runner, 1, "Happy?")
    other_connection = world.runner(connection_id="conn-9")
    assert other_connection.recover() == RunResult(WAITING)
    world.checkpoints.save(SCOPE, SESSION, {"nonsense": True})
    assert world.runner().recover() == RunResult(WAITING)


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_runner_for_a_paused_or_a_closed_lesson_rests_and_says_which() -> None:
    world, runner = lesson()
    runner.silence()
    runner.silence()
    runner.silence()
    assert world.runner().recover() == RunResult(PAUSED)
    world.service.end(SCOPE, SESSION, EndReason.GUARDIAN_STOPPED)
    assert world.runner().recover() == RunResult(CLOSED)
    world.checkpoints._rows.clear()
    assert world.runner().recover() == RunResult(CLOSED)


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_node_that_raises_is_a_typed_stuck_and_run_again_it_finishes() -> None:
    world, runner = lesson()
    original = world.guard.check_output
    calls: list[int] = []

    def flaky(text, ctx):  # type: ignore[no-untyped-def]
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the guard's connection broke")
        return original(text, ctx)

    world.guard.check_output = flaky  # type: ignore[method-assign]
    world.classifier.default = C.INCORRECT
    result = say(runner, 1, "Happy?")
    assert result.status == ACCEPTED and result.run == RunResult(STUCK, "RuntimeError") and "broke" not in str(result)
    assert names(world)[-1] == "Said:Incorrect"  # the response is recorded; its reaction waits
    assert runner.recover() == RunResult(WAITING) and names(world)[-2:] == ["Said:Incorrect", "Move:Hint"]


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_runner_that_does_not_settle_within_its_node_budget_is_stuck() -> None:
    from dataclasses import replace

    world, _ = lesson()
    tight = world.runner(config=replace(world.config, max_nodes=2))
    world.classifier.default = C.INCORRECT
    assert say(tight, 1, "Happy?").run == RunResult(STUCK, "node_budget")


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_commit_the_gate_refuses_ends_the_run_with_its_code_and_acknowledges_the_utterance() -> None:
    world, runner = lesson()
    world.gate.revoke_consent(CHILD)
    result = say(runner, 1, "Brave!")
    assert result.run == RunResult(REFUSED, "consent-not-granted") and world.acks.acked == ["u-1"]
    assert names(world).count("Said:Correct") == 0  # no word of the child's is kept after the revocation (FAM-P1)


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_resume_context_the_graph_goes_on_from_is_the_stores_projection() -> None:
    world, runner = lesson()
    watcher = Watcher()
    world.observer = watcher
    say(runner, 1, "Happy?")
    restarted = world.runner()
    restarted.recover()
    [(used, stored)] = watcher.contexts
    assert used == stored and used.last_prompt is not None  # type: ignore[attr-defined]
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    new = world.runner(epoch=2, connection_id="conn-2")
    new.begin(attached.cause, attached.gap_s)  # type: ignore[union-attr]
    assert len(watcher.contexts) == 2 and watcher.contexts[1][0] == watcher.contexts[1][1]


@pytest.mark.invariant("TUT-P2", "integration")
def test_after_a_reconnection_the_welcome_back_comes_first_and_re_asks_the_question_a_short_gap_keeps_the_answer() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    say(runner, 1, "Happy?")
    world.clock.advance(120)
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    new = world.runner(epoch=2, connection_id="conn-2")
    assert new.begin(attached.cause, attached.gap_s) == RunResult(WAITING)  # type: ignore[union-attr]
    tail = names(world)[-2:]
    assert tail == ["Resumed", "Move:ReEngage"]
    again = moves(world)[-1]
    assert again.text == "Welcome back! Shall we try again?" and again.pid is not None and again.qid == moves(world)[-3].qid
    assert next(e for e in events(world) if isinstance(e.event, SessionResumed)).event.discard is False  # type: ignore[union-attr]
    assert say(new, 2, "Brave!", epoch=2, connection="conn-2").status == ACCEPTED


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_response_recorded_but_not_reacted_to_is_discarded_after_a_long_gap_and_the_question_asked_again() -> None:
    world, runner = lesson()
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    world.clock.advance(60)  # more than the 30 s discard gap
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    new = world.runner(epoch=2, connection_id="conn-2")
    new.begin(attached.cause, attached.gap_s)  # type: ignore[union-attr]
    resumed = next(e.event for e in events(world) if isinstance(e.event, SessionResumed))
    assert resumed.discard is True and resumed.gap_s == 60
    assert names(world)[-3:] == ["Said:Incorrect", "Resumed", "Move:ReEngage"] and state(world).last_response.stale is True  # type: ignore[union-attr]


def test_the_closing_events_are_the_last_of_the_stream_and_the_runner_ends_there() -> None:
    world, runner = lesson()
    say(runner, 1, "I want to stop")
    assert isinstance(events(world)[-1].event, SessionClosed) and cp.TurnState.from_json(world.checkpoints.load(SCOPE, SESSION)).node == cp.END  # type: ignore[arg-type]
    assert runner.deadline() is None and runner.run() == RunResult(CLOSED) and world.crash.fired == []
