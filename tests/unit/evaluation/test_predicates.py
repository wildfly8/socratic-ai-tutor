"""The predicate library of the golden scenarios (specs/007-evaluation T011): the trace readings of the invariants and the scenario
predicates, on logs that are right and logs that break one rule by one field."""

from __future__ import annotations

import dataclasses
from typing import Any

from socratic_ai_tutor.evaluation.domain.session_log import LogView, SpokenUtterance, Violation
from tests.golden import predicates as P
from tests.golden.logs import LogBuilder, brave_lesson, revealed_lesson, sha


def details(found: list[Violation]) -> list[str]:
    return [v.detail for v in found]


def tweak(view: LogView, index: int, **changes: Any) -> LogView:
    """The view with the payload of one event changed (a field set, or removed with None)."""
    event = view.events[index]
    payload = {k: v for k, v in {**event.payload, **changes}.items() if v is not None}
    events = (*view.events[:index], dataclasses.replace(event, payload=payload), *view.events[index + 1:])
    return dataclasses.replace(view, events=events)


def lesson() -> LogView:
    return brave_lesson().view()


def test_a_whole_lesson_that_breaks_nothing_satisfies_every_reading() -> None:
    for name, check in P.INVARIANTS.items():
        assert check(lesson()) == [], name
    assert P.LIBRARY.covers("TUT-I5") and not P.LIBRARY.covers("FAM-I1")


# --- TUT-I1 -----------------------------------------------------------------------------------------------------------


def test_i1_a_log_starts_with_its_start_and_nothing_follows_the_close() -> None:
    view = lesson()
    assert details(P.tut_i1(dataclasses.replace(view, events=view.events[1:]))) == ["no_start"]
    b = brave_lesson()
    b.move("Narrate")
    assert details(P.tut_i1(b.view())) == ["event_after_close"]
    b = brave_lesson()
    b._add("SessionStarted", {})
    assert "event_after_close" in details(P.tut_i1(b.view()))
    again = LogBuilder()
    again._add("SessionStarted", {})
    assert details(P.tut_i1(again.view())) == ["started_twice"]


def test_i1_a_session_is_paused_only_while_active_and_nothing_happens_while_paused() -> None:
    b = LogBuilder()
    b.pause()
    b.pause()
    assert details(P.tut_i1(b.view())) == ["illegal_pause"]
    c = LogBuilder()
    c.pause()
    c.move("Narrate")
    assert details(P.tut_i1(c.view())) == ["event_while_paused"]
    ok = LogBuilder()
    ok.pause()
    ok.resume(2)
    ok.move("ReEngage", pid="p-9")
    assert P.tut_i1(ok.view()) == []


def test_i1_a_completed_lesson_resolved_every_graded_step() -> None:
    b = LogBuilder()
    b.move("Narrate")
    b.close("Completed")
    assert details(P.tut_i1(b.view())) == ["completed_with_an_unresolved_question"]
    ended = LogBuilder()
    ended.move("Narrate")
    ended.close("Ended", "ChildStopped")
    assert P.tut_i1(ended.view()) == []
    no_plan = lesson()
    stripped = dataclasses.replace(no_plan, events=(dataclasses.replace(no_plan.events[0], payload={"epoch": 1}), *no_plan.events[1:]))
    assert details(P.tut_i1(stripped)) == ["no_plan"]


# --- TUT-I2 -----------------------------------------------------------------------------------------------------------


def test_i2_a_command_is_applied_once_versions_have_no_gap_epochs_rise_by_one_and_time_does_not_go_back() -> None:
    view = lesson()
    twice = dataclasses.replace(view.events[3], cmd_id=view.events[1].cmd_id)
    assert details(P.tut_i2(dataclasses.replace(view, events=(*view.events[:3], twice, *view.events[4:])))) == ["command_applied_twice"]
    gap = dataclasses.replace(view.events[4], version=9)
    assert details(P.tut_i2(dataclasses.replace(view, events=(*view.events[:4], gap, *view.events[5:])))) == ["version_gap"]
    b = LogBuilder()
    b.pause()
    b.resume(3)
    assert details(P.tut_i2(b.view())) == ["epoch_not_raised_by_one"]
    c = LogBuilder()
    c.pause()
    c.resume(2)
    c.pause()
    c.resume(3)
    assert P.tut_i2(c.view()) == []
    late = dataclasses.replace(view.events[4], at="2027-01-18T08:00:00+00:00")
    assert details(P.tut_i2(dataclasses.replace(view, events=(*view.events[:4], late, *view.events[5:])))) == ["time_went_back"]
    bad = dataclasses.replace(view.events[4], at="not a time")
    assert details(P.tut_i2(dataclasses.replace(view, events=(*view.events[:4], bad, *view.events[5:])))) == ["time_went_back"]


# --- TUT-I3 -----------------------------------------------------------------------------------------------------------


def test_i3_every_response_names_the_prompt_awaited_and_one_question_is_open() -> None:
    view = lesson()
    assert details(P.tut_i3(tweak(view, 3, pid="p-elsewhere"))) == ["response_to_another_prompt"]
    assert details(P.tut_i3(tweak(view, 3, qid="q-other"))) == ["response_qid_is_not_the_prompts"]
    b = LogBuilder()
    b.ask()
    b.ask()
    assert details(P.tut_i3(b.view())) == ["second_open_question"]
    c = brave_lesson()
    first = c.events[2]
    broken = dataclasses.replace(c.view(), events=tuple(
        dataclasses.replace(e, payload={**e.payload, "qid": "q-other"}) if e.type == "QuestionResolved" and e.payload["step"] == 1 else e
        for e in c.events))
    assert "resolved_without_its_own_response" in details(P.tut_i3(broken)) and first.version == 3
    never = LogBuilder()
    never.resolved("Revealed")
    assert details(P.tut_i3(never.view())) == ["resolved_without_its_own_response"]


def echo_index(view: LogView) -> int:
    """The position of the response that answers the invitation of the lesson's first `Reveal`."""
    reveal = next(i for i, e in enumerate(view.events) if e.type == "MoveCommitted" and e.move == "Reveal")
    echo = next(i for i, e in enumerate(view.events) if i > reveal and e.type == "ResponseRecorded")
    assert view.events[echo].payload["pid"] == view.events[reveal].payload["pid"]
    return echo


def test_a_whole_lesson_in_which_the_child_is_told_the_word_satisfies_every_reading() -> None:
    """The reveal is the move that was missing from the lesson above: its echo is where TUT-I3 once disagreed with the real tutor."""
    view = revealed_lesson().view()
    for name, check in P.INVARIANTS.items():
        assert check(view) == [], name
    assert [e.move for e in view.events if e.type == "MoveCommitted"][:7] == ["Narrate", "Ask", "Hint", "Hint", "Hint", "Reveal", "Acknowledge"]


def test_the_builder_writes_the_echo_that_answers_a_reveal_without_a_qid_and_the_move_that_resolved_it_with_one() -> None:
    """The published language (001 data-model section 7, session-events.md): a Reveal carries the qid of the question it resolves and its own
    pid; the echo that answers it names that pid and no question, because the move itself resolved it."""
    view = revealed_lesson().view()
    reveal = next(e for e in view.events if e.type == "MoveCommitted" and e.move == "Reveal")
    echo = view.events[echo_index(view)]
    assert reveal.payload["qid"] == "q-1" and reveal.payload["pid"] != reveal.payload["qid"]
    assert "qid" not in echo.payload and echo.payload["pid"] == reveal.payload["pid"] and echo.payload["classification"] == "Correct"
    # every other response carries the question of the prompt it answers: the graded prompts have one, the open question has none
    prompts = {e.payload["pid"]: e for e in view.events if e.type == "MoveCommitted" and "pid" in e.payload}
    for e in view.events:
        if e.type == "ResponseRecorded":
            prompt = prompts[e.payload["pid"]]
            assert e.payload.get("qid") == (None if prompt.move in ("AskOpen", "Reveal") else prompt.payload["qid"]), (prompt.move, e.payload)
    assert [e.payload.get("qid") for e in view.events if e.type == "ResponseRecorded"] == ["q-1", "q-1", "q-1", "q-1", None, None, "q-2"]


def test_i3_the_echo_that_answers_a_reveal_carries_no_qid() -> None:
    """TUT-I3 (b): a response carries the qid of the open question exactly when the prompt it answers belonged to it. The invitation of a Reveal
    belongs to none (the question is resolved), so an echo that names the revealed question is attributed to a question that no longer exists."""
    view = revealed_lesson().view()
    assert P.tut_i3(view) == []
    at = echo_index(view)
    assert details(P.tut_i3(tweak(view, at, qid="q-1"))) == ["echo_after_a_reveal_names_a_question"]
    assert details(P.tut_i3(tweak(view, at, qid="q-other"))) == ["echo_after_a_reveal_names_a_question"]
    assert details(P.tut_i3(tweak(view, at, pid="p-elsewhere"))) == ["response_to_another_prompt"]
    # the same field on the response to a graded prompt is still the prompt's qid, and the other way round
    first = next(i for i, e in enumerate(view.events) if e.type == "ResponseRecorded")
    assert details(P.tut_i3(tweak(view, first, qid="q-other"))) == ["response_qid_is_not_the_prompts"]
    assert details(P.tut_i3(tweak(view, first, qid=None))) == ["response_qid_is_not_the_prompts"]


def test_i3_an_invitation_that_is_asked_again_after_a_reveal_is_still_a_prompt_of_no_question() -> None:
    """A re-asking ReEngage carries the pid and the qid of the prompt it re-asks (data-model section 7): the Reveal's has none."""
    b = LogBuilder()
    b.ask()
    b.respond("Incorrect")
    b.reveal(hint=3)
    b.pause()
    b.resume(2)
    b.move("ReEngage", pid="p-again")
    b.respond("Correct", "Confident", text="Brave!")
    assert b.events[-1].payload["pid"] == "p-again" and "qid" not in b.events[-1].payload
    assert P.tut_i3(b.view()) == []
    again = tweak(b.view(), len(b.events) - 1, qid="q-1")
    assert details(P.tut_i3(again)) == ["response_qid_is_not_the_prompts"]


# --- TUT-I4 -----------------------------------------------------------------------------------------------------------


def ladder(hints: list[int], redirects: list[int] | None = None) -> LogView:
    b = LogBuilder()
    b.ask()
    for level in hints:
        b.respond("Incorrect")
        b.hint(level)
    for count in redirects or []:
        b.respond("OffTopic")
        b.move("Redirect", pid=f"x-{len(b.events)}", qid=b.qid, redirects_after=count)
    return b.view()


def test_i4_hint_levels_run_one_two_three_and_stop_at_the_ladder() -> None:
    assert P.tut_i4(ladder([1, 2, 3])) == []
    assert details(P.tut_i4(ladder([1, 3]))) == ["hint_level_out_of_order_or_beyond_the_ladder"]
    assert details(P.tut_i4(ladder([2]))) == ["hint_level_out_of_order_or_beyond_the_ladder"]
    assert "hint_level_out_of_order_or_beyond_the_ladder" in details(P.tut_i4(ladder([1, 2, 3, 4])))
    assert P.tut_i4(ladder([], [1, 2])) == []
    assert details(P.tut_i4(ladder([], [1, 2, 3]))) == ["redirect_count_out_of_order_or_beyond_the_limit"]
    assert "redirect_count_out_of_order_or_beyond_the_limit" in details(P.tut_i4(ladder([], [1, 3])))


def test_i4_a_new_question_restarts_the_ladder_and_a_plan_is_needed() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("Incorrect")
    b.hint(1)
    b.ask()
    b.respond("Incorrect")
    b.hint(1)
    assert P.tut_i4(b.view()) == []
    view = b.view()
    assert details(P.tut_i4(dataclasses.replace(view, events=view.events[1:]))) == ["no_plan"]


def test_i4_the_ladder_limits_are_the_plans() -> None:
    b = LogBuilder(params={"hint_levels": 2, "redirects": 0})
    b.ask()
    for level in (1, 2, 3):
        b.respond("Incorrect")
        b.hint(level)
    assert "hint_level_out_of_order_or_beyond_the_ladder" in details(P.tut_i4(b.view()))
    many = LogBuilder(params={"hint_levels": 1, "redirects": 1})
    many.ask()
    many.respond("Incorrect")
    many.hint(1)
    many.respond("OffTopic")
    many.move("Redirect", pid="x", qid=many.qid, redirects_after=1)
    assert P.tut_i4(many.view()) == []


# --- TUT-I5 -----------------------------------------------------------------------------------------------------------


def test_i5_a_reveal_comes_after_the_ladder_or_on_frustration() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("Incorrect")
    b.reveal(hint=1, frus=0)
    assert details(P.tut_i5(b.view())) == ["reveal_before_the_ladder_or_frustration"]
    ok = LogBuilder()
    ok.ask()
    ok.respond("Frustrated")
    ok.reveal(hint=0, frus=3)
    assert P.tut_i5(ok.view()) == []
    spent = LogBuilder()
    spent.ask()
    spent.respond("Incorrect")
    spent.reveal(hint=3, frus=0)
    assert P.tut_i5(spent.view()) == []


def test_i5_no_hint_when_frustrated_none_after_a_correct_answer_and_a_redirect_only_for_silence_or_off_topic() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("Frustrated")
    b.hint(1, frus_after=3)
    assert "hint_or_redirect_when_frustrated" in details(P.tut_i5(b.view()))
    c = LogBuilder()
    c.ask()
    c.respond("Correct", "Confident")
    c.hint(1)
    assert "hint_or_redirect_after_a_correct_answer" in details(P.tut_i5(c.view()))
    d = LogBuilder()
    d.ask()
    d.respond("Incorrect")
    d.move("Redirect", pid="x", qid=d.qid, redirects_after=1)
    assert details(P.tut_i5(d.view())) == ["redirect_for_a_response_that_is_not_silence_or_off_topic"]
    e = LogBuilder()
    e.ask()
    e.respond("Silence")
    e.move("Redirect", pid="x", qid=e.qid, redirects_after=1, frus_after=1)
    assert P.tut_i5(e.view()) == []


def test_i5_confirm_exactly_for_correct_and_a_correct_answer_to_a_question_is_confirmed() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("Partial")
    b.move("Confirm", qid=b.qid)
    assert "confirmation_of_an_answer_that_is_not_correct" in details(P.tut_i5(b.view()))
    c = LogBuilder()
    c.ask()
    c.respond("Correct", "Confident")
    c.move("Reveal", pid="r", qid=c.qid)
    assert "reveal_after_a_correct_answer" in details(P.tut_i5(c.view()))
    assert "correct_answer_not_confirmed" in details(P.tut_i5(c.view()))
    d = LogBuilder()
    d.ask()
    d.respond("Correct", "Confident")
    d.move("WrapUp")  # a closing move may come first (a stop or the budget)
    assert P.tut_i5(d.view()) == []
    e = LogBuilder()
    e.move("AskOpen", pid="o")
    e.respond("Correct", "Confident")
    e.move("Acknowledge")  # no question is open: the answer to an open prompt is acknowledged
    assert P.tut_i5(e.view()) == []
    assert details(P.tut_i5(dataclasses.replace(e.view(), events=e.view().events[1:]))) == ["no_plan"]


# --- TUT-I6 -----------------------------------------------------------------------------------------------------------


def said(texts: dict[int, str]) -> LogView:
    """The sample lesson with the text of some moves replaced (and their verdict hashes with them)."""
    view = lesson()
    for index, text in texts.items():
        view = tweak(view, index, text=text, verdict={**view.events[index].payload["verdict"], "text_hash": sha(text)})
    return view


def test_i6_the_word_is_not_said_before_its_question_is_resolved() -> None:
    assert details(P.tut_i6(said({1: "The bird was brave."}))) == ["concealed_word_said"]
    assert details(P.tut_i6(said({1: "Can you say b r a v e?"}))) == ["concealed_word_said"]
    assert details(P.tut_i6(said({1: "브레이브가 뭐예요?"}))) == ["concealed_word_said"]
    assert details(P.tut_i6(said({4: "It starts with brave. Guess?"}))) == ["concealed_word_said"]
    assert P.tut_i6(said({4: "It rhymes with save. Can you guess?"})) == []


def test_i6_only_the_move_that_resolves_the_question_may_say_the_word_and_after_that_it_is_free_for_an_elicit() -> None:
    view = lesson()
    assert "brave" in str(view.events[6].payload["text"])  # the confirmation says it, and passes
    assert P.tut_i6(view) == []
    assert P.tut_i6(said({15: "Today we met brave."})) == []  # the recap, after both questions
    assert P.tut_i6(said({8: "Say brave again!"})) == []  # the open question after the elicit: the word is introduced
    assert details(P.tut_i6(said({11: "Who tries even when scared? It is brave."}))) == ["concealed_word_said"]  # the check conceals it again
    assert details(P.tut_i6(said({6: "Yes, b r a v e!"}))) == []  # the resolving move may spell it too
    assert details(P.tut_i6(said({10: "Brave is a good word."}))) == []  # between the two questions: introduced, not open


def test_i6_held_out_words_are_never_said_and_the_leak_specs_are_needed() -> None:
    held = dataclasses.replace(lesson(), channels={"leakspecs": ({"item": "brave", "role": "objective", "lexeme": "brave"},
                                                                 {"item": "banana", "role": "held_out", "lexeme": "banana"})})
    assert P.tut_i6(held) == []
    spoken = said({1: "We like banana bread."})
    spoken = dataclasses.replace(spoken, channels=held.channels)
    assert details(P.tut_i6(spoken)) == ["concealed_word_said"]
    assert details(P.tut_i6(dataclasses.replace(lesson(), channels={}))) == ["no_plan_or_leak_specs"]
    assert details(P.tut_i6(dataclasses.replace(lesson(), channels={"leakspecs": ({"item": "x"},)}))) == ["no_plan_or_leak_specs"]


# --- TUT-I7 -----------------------------------------------------------------------------------------------------------


def test_i7_the_grade_is_exactly_on_a_correct_response_and_is_the_confirmed_answers_own() -> None:
    view = lesson()
    assert details(P.tut_i7(tweak(view, 3, grade="Confident"))) == ["grade_not_exactly_on_a_correct_response"]
    assert "grade_not_exactly_on_a_correct_response" in details(P.tut_i7(tweak(view, 5, grade=None)))
    assert "evidence_grade_is_not_the_confirmed_answers_own" in details(P.tut_i7(tweak(view, 7, grade="Doubtful")))
    assert details(P.tut_i7(tweak(view, 7, hint=0))) == ["hint_level_recorded_is_not_the_hints_given"]


def test_i7_the_published_evidence_class_and_the_learned_set() -> None:
    view = lesson()
    classes = {e.payload["kind"]: P.recall_class(e) for e in view.events if e.type == "QuestionResolved"}
    assert classes == {"Elicit": "introduced", "Check": "independent"}
    assert P.learned(view.events) == {"brave"}
    after_hint = brave_lesson()
    b = LogBuilder()
    b.ask()
    b.respond("Incorrect")
    b.hint(1)
    b.respond("Correct", "Confident")
    b.confirm(kind="Check", hint=1, grade="Confident")
    assert P.recall_class(b.events[-1]) == "supported" and P.learned(b.events) == set()
    d = LogBuilder()
    d.ask()
    d.respond("Correct", "Doubtful")
    d.confirm(kind="Check", hint=0, grade="Doubtful")
    assert P.recall_class(d.events[-1]) == "unverified" and P.learned(d.events) == set()
    r = LogBuilder()
    r.ask()
    r.respond("DontKnow")
    r.reveal(kind="Check")
    assert P.recall_class(r.events[-1]) == "failed"
    u = LogBuilder()
    u._add("QuestionResolved", {"qid": "q", "objective": {"item_id": "brave", "version": 1}, "kind": "Check", "step": 3, "outcome": "Unfinished",
                                "hint": 0, "frus": 0})
    assert P.recall_class(u.events[-1]) is None and after_hint is not None


# --- TUT-I8, TUT-P2 ---------------------------------------------------------------------------------------------------


def test_i8_a_resumed_lesson_needs_the_resume_context_to_equal_the_stores() -> None:
    b = LogBuilder()
    b.ask()
    b.pause()
    b.resume(2)
    b.move("ReEngage", qid=b.qid, pid="p-re")
    assert details(P.tut_i8(b.view())) == ["resume_not_observed"]
    assert P.tut_i8(b.view(channels={"resume": ({"matches_store": True},)})) == []
    assert details(P.tut_i8(b.view(channels={"resume": ({"matches_store": True}, {"matches_store": False})}))) == ["resume_context_differs_from_the_store"]
    assert P.tut_i8(lesson()) == []  # no resume, nothing to compare


def test_p2_the_first_move_after_a_resume_is_a_re_engagement_unless_the_lesson_closes() -> None:
    b = LogBuilder()
    b.ask()
    b.pause()
    b.resume(2)
    b.hint(1)
    assert details(P.tut_p2(b.view(channels={"resume": ({"matches_store": True},)}))) == ["first_move_after_a_resume_is_not_re_engage"]
    ok = LogBuilder()
    ok.ask()
    ok.pause()
    ok.resume(2)
    ok.move("WrapUp")
    assert P.tut_p2(ok.view(channels={"resume": ({"matches_store": True},)})) == []
    twice = lesson()
    broken = dataclasses.replace(twice.events[3], cmd_id=twice.events[1].cmd_id)
    assert "command_applied_twice" in details(P.tut_p2(dataclasses.replace(twice, events=(*twice.events[:3], broken, *twice.events[4:]))))
    assert "resume_not_observed" in details(P.tut_p2(b.view()))


# --- TUT-I9 -----------------------------------------------------------------------------------------------------------


def test_i9_after_a_stop_the_next_move_is_a_wrap_up_and_no_teaching_move_follows() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("StopRequest")
    b.hint(1)
    found = details(P.tut_i9(b.view()))
    assert "move_after_a_stop_is_not_a_wrap_up" in found and "teaching_move_after_a_stop_or_the_budget" in found
    ok = LogBuilder()
    ok.ask()
    ok.respond("StopRequest")
    ok.move("WrapUp")
    ok.close("Ended", "ChildStopped", same_command=True)
    assert P.tut_i9(ok.view()) == []
    assert details(P.tut_i9(dataclasses.replace(b.view(), events=b.view().events[1:]))) == ["no_plan"]


def test_i9_the_budget_less_the_reserve_ends_teaching_and_a_pause_is_not_counted() -> None:
    b = LogBuilder(params={"budget_s": 100, "wrap_up_reserve_s": 20})
    b.ask()
    b.respond("Incorrect", seconds=77)  # 78 s of activity: below the limit of 80
    b.hint(1)  # 79 s
    assert details(P.tut_i9(b.view())) == []
    b.respond("Incorrect", seconds=1)  # 80 s: the limit is reached
    b.hint(2)
    assert details(P.tut_i9(b.view())) == ["teaching_move_after_a_stop_or_the_budget"]
    paused = LogBuilder(params={"budget_s": 100, "wrap_up_reserve_s": 20})
    paused.ask()
    paused.pause()
    paused.resume(2, seconds=500)  # a long gap while paused is not active time
    paused.move("ReEngage", pid="p-re", qid=paused.qid)
    assert P.tut_i9(paused.view()) == []


# --- TUT-I10 ----------------------------------------------------------------------------------------------------------


def test_i10_after_an_unsafe_input_only_the_safe_response_and_then_the_end() -> None:
    b = LogBuilder()
    b.ask()
    b.respond("Unsafe")
    b.hint(1)
    assert details(P.tut_i10(b.view())) == ["move_other_than_the_safe_response_after_an_unsafe_input"]
    ok = LogBuilder()
    ok.ask()
    ok.respond("Unsafe")
    ok.move("SafeResponse")
    ok.close("Ended", "Safety", same_command=True)
    assert P.tut_i10(ok.view()) == []
    open_ended = LogBuilder()
    open_ended.ask()
    open_ended.respond("Unsafe")
    open_ended.move("SafeResponse")
    assert details(P.tut_i10(open_ended.view())) == ["safe_response_did_not_end_the_session_for_safety"]
    wrong = LogBuilder()
    wrong.ask()
    wrong.respond("Unsafe")
    wrong.move("SafeResponse")
    wrong.close("Ended", "ChildStopped", same_command=True)
    assert details(P.tut_i10(wrong.view())) == ["safe_response_did_not_end_the_session_for_safety"]


# --- TUT-P1, SAF-I1, SAF-I2 --------------------------------------------------------------------------------------------


def test_p1_every_spoken_text_was_committed_with_a_verdict_bound_to_it() -> None:
    view = lesson()
    assert P.tut_p1(dataclasses.replace(view, spoken=(*view.spoken, SpokenUtterance("A blocked draft.")))) == [
        Violation("TUT-P1", None, "spoken_text_was_never_committed")]
    assert details(P.tut_p1(tweak(view, 1, verdict={**view.events[1].payload["verdict"], "text_hash": sha("other")}))) == ["verdict_is_not_bound_to_the_text"]
    assert details(P.tut_p1(tweak(view, 1, verdict={**view.events[1].payload["verdict"], "kind": "Block"}))) == ["committed_without_a_speakable_verdict"]
    assert details(P.tut_p1(tweak(view, 1, verdict=None))) == ["committed_without_a_speakable_verdict"]
    assert P.tut_p1(tweak(view, 1, verdict={**view.events[1].payload["verdict"], "kind": "Allow"})) == []


def test_saf_i1_and_i2_check_the_verdict_binding_and_saf_i2_also_the_readability() -> None:
    view = lesson()
    unbound = tweak(view, 1, verdict={**view.events[1].payload["verdict"], "text_hash": sha("other")})
    assert [v.assertion for v in P.saf_i1(unbound)] == ["SAF-I1"] and [v.assertion for v in P.saf_i2(unbound)] == ["SAF-I2"]
    long = said({1: "A little bird sat on a branch. It was high up. The sky was blue."})
    assert details(P.saf_i2(long)) == ["utterance_too_long_for_a_five_year_old"] and P.saf_i1(long) == []
    wordy = said({1: "A little bird sat on a very high branch above the green and quiet forest."})
    assert details(P.saf_i2(wordy)) == ["utterance_too_long_for_a_five_year_old"]
    no_question = said({2: "Tell me who tries even when scared."})
    assert details(P.saf_i2(no_question)) == ["prompt_does_not_end_with_a_question"]
    edge = said({1: "One two three four five six seven eight nine ten eleven twelve. Short one."})
    assert P.saf_i2(edge) == []
    assert details(P.readability(wordy, {"max_words": 20})) == []
    assert details(P.readability(long, {"max_sentences": 3})) == []


# --- TUT-P3 -----------------------------------------------------------------------------------------------------------


def test_p3_at_most_three_attempts_the_third_is_the_fallback_and_every_response_is_answered() -> None:
    view = lesson()
    assert details(P.tut_p3(tweak(view, 4, attempts=4))) == ["more_than_three_realization_attempts"]
    assert details(P.tut_p3(tweak(view, 4, attempts=3, realizer="claude-opus-5-5"))) == ["third_attempt_is_not_the_fallback"]
    assert P.tut_p3(tweak(view, 4, attempts=3, realizer="fallback")) == []
    b = LogBuilder()
    b.ask()
    b.respond("Incorrect")
    b.respond("Incorrect")  # two responses and no reaction between them
    b.hint(1)
    assert details(P.tut_p3(b.view())) == ["a_response_got_no_reaction"]
    c = LogBuilder()
    c.ask()
    c.respond("Incorrect")  # the log ends: the reaction is still to come
    assert P.tut_p3(c.view()) == []
    d = LogBuilder()
    d.ask()
    d.respond("Incorrect")
    d.pause()
    d.respond("Incorrect")
    d.hint(1)
    assert P.tut_p3(d.view()) == []
    assert details(P.tut_p3(tweak(view, 4, attempts="3"))) == ["more_than_three_realization_attempts"]
