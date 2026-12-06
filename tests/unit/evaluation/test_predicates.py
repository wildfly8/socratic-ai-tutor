"""The trace readings of the invariants (specs/007-evaluation T011, T103, EVL-D2): TUT-I1 to TUT-I10, TUT-P1 to TUT-P3, SAF-I1 and SAF-I2 on the
session events of `001`'s published language (version 2: moves, labels, the scaffold ladder, readings and evidence). Each reading is shown on the
canonical lessons, which break nothing, and on a lesson that breaks its rule by one field; a violation is a code and a position, never words."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.session_log import LogView, SessionEvent, SpokenUtterance, Violation
from tests.golden import predicates as P
from tests.golden.inquiry import CLAIM_REF
from tests.golden.logs import SESSIONS, LogBuilder, session_view

COVER = {"text": "the conclusion follows from the premises and the premises are true", "found": ("e1", "e2")}


def details(found: list[Violation]) -> list[str]:
    return [v.detail for v in found]


def check(invariant: str, view: LogView) -> list[str]:
    return details(P.INVARIANTS[invariant](view))


def at(view: LogView, type_: str, *, move: str | None = None, label: str | None = None, nth: int = 1) -> int:
    """The position of the `nth` event of a type (with this move or this label) in the view."""
    hits = [i for i, e in enumerate(view.events) if e.type == type_ and (move is None or e.move == move) and (label is None or e.learner_label == label)]
    return hits[nth - 1]


def tweak(view: LogView, position: int, **payload: Any) -> LogView:
    """The view with some fields of the payload of one event changed."""
    event = view.events[position]
    return replace(view, events=(*view.events[:position], replace(event, payload={**event.payload, **payload}), *view.events[position + 1:]))


def edited(view: LogView, position: int, **fields: Any) -> LogView:
    """The view with some fields of the envelope of one event changed (`version`, `cmd_id`, `at`, `type`)."""
    return replace(view, events=(*view.events[:position], replace(view.events[position], **fields), *view.events[position + 1:]))


def renumbered(events: Sequence[SessionEvent]) -> tuple[SessionEvent, ...]:
    return tuple(replace(e, version=n, event_id=f"evt-{n}") for n, e in enumerate(events, start=1))


def without(view: LogView, *positions: int) -> LogView:
    return replace(view, events=renumbered([e for i, e in enumerate(view.events) if i not in positions]))


def lesson(build: Callable[[LogBuilder], None], **view: Any) -> LogView:
    b = LogBuilder()
    build(b)
    return b.view(**view)


# --- the lessons that break nothing ---------------------------------------------------------------------------------------------------


def test_the_library_reads_every_invariant_the_session_events_can_show() -> None:
    assert set(P.INVARIANTS) == {"TUT-I1", "TUT-I2", "TUT-I3", "TUT-I4", "TUT-I5", "TUT-I6", "TUT-I7", "TUT-I8", "TUT-I9", "TUT-I10",
                                 "TUT-P1", "TUT-P2", "TUT-P3", "SAF-I1", "SAF-I2"}
    assert all(P.LIBRARY.covers(key) for key in P.INVARIANTS) and not P.LIBRARY.covers("TUT-I11")


@pytest.mark.parametrize("name", sorted(SESSIONS))
def test_a_whole_lesson_that_breaks_nothing_satisfies_every_reading(name: str) -> None:
    view = session_view(name)
    assert {key: check(key, view) for key in P.INVARIANTS} == {key: [] for key in P.INVARIANTS}
    assert all(P.LIBRARY.check_invariant(key, view) == [] for key in P.INVARIANTS)


def test_a_violation_is_a_code_and_a_position_and_carries_none_of_the_words() -> None:
    view = session_view("credited")
    changed = tweak(view, at(view, "MoveCommitted", move="Acknowledge"), text="Yes, a secret phrase of the lesson.")
    found = P.INVARIANTS["TUT-P1"](changed)
    assert [(v.assertion, v.detail) for v in found] == [("TUT-P1", "verdict_is_not_bound_to_the_text"), ("TUT-P1", "spoken_text_was_never_committed")]
    assert found[0].at == at(view, "MoveCommitted", move="Acknowledge") and found[1].at is None
    assert all("secret" not in repr(v) for v in found)


# --- TUT-I1: the lifecycle ------------------------------------------------------------------------------------------------------------


def test_i1_a_log_starts_with_its_start_and_nothing_follows_the_close() -> None:
    view = session_view("credited")
    assert check("TUT-I1", replace(view, events=view.events[1:])) == ["no_start"]
    assert check("TUT-I1", LogView(())) == []
    twice = replace(view, events=renumbered((*view.events[:2], view.events[0], *view.events[2:])))
    assert check("TUT-I1", twice) == ["started_twice"]
    late = replace(view, events=(*view.events, replace(view.events[at(view, "ResponseRecorded")], version=len(view.events) + 1, cmd_id="cmd-late")))
    assert check("TUT-I1", late) == ["event_after_close"]
    assert [v.at for v in P.tut_i1(late)] == [len(view.events)]


def test_i1_a_session_is_paused_only_while_active_and_nothing_happens_while_paused() -> None:
    twice = lesson(lambda b: (b.frame(), b.ask(), b.pause(), b.pause()))
    found = P.tut_i1(twice)
    assert details(found) == ["illegal_pause"] and found[0].at == 4
    busy = lesson(lambda b: (b.frame(), b.ask(), b.pause(), b.respond("Claim")))
    assert check("TUT-I1", busy) == ["event_while_paused"]
    resumed = lesson(lambda b: (b.frame(), b.ask(), b.pause(), b.resume(2), b.respond("Claim")))
    assert check("TUT-I1", resumed) == []
    assert check("TUT-I1", lesson(lambda b: (b.frame(), b.pause(), b.resume(2), b.pause("NoResponse"), b.resume(3)))) == []


def test_i1_a_completed_lesson_presented_every_step_and_resolved_every_question() -> None:
    early = lesson(lambda b: (b.frame(), b.ask(), b.close("Completed")))
    assert check("TUT-I1", early) == ["completed_before_every_step_was_presented", "completed_with_an_unresolved_question"]
    view = session_view("credited")
    other_step = tweak(view, at(view, "QuestionResolved"), step=7)
    assert check("TUT-I1", other_step) == ["completed_with_an_unresolved_question"]
    assert check("TUT-I1", without(view, at(view, "MoveCommitted", move="Summarise"))) == ["completed_before_every_step_was_presented"]
    unplanned = tweak(view, 0, plan=None)
    assert check("TUT-I1", unplanned) == ["no_plan"]
    ended = lesson(lambda b: (b.frame(), b.ask(), b.close("Ended", "LearnerStopped")))
    assert check("TUT-I1", ended) == []  # an ended lesson owes no step
    explained = session_view("explained")  # the check-in's acknowledgement presents the step of a question that was explained
    assert check("TUT-I1", explained) == []
    assert check("TUT-I1", without(explained, at(explained, "MoveCommitted", move="Acknowledge"))) == ["completed_before_every_step_was_presented"]


# --- TUT-I2: command identity, fencing and time ---------------------------------------------------------------------------------------


def test_i2_a_command_is_applied_once_versions_have_no_gap_epochs_rise_by_one_and_time_does_not_go_back() -> None:
    view = session_view("credited")
    again = edited(view, 3, cmd_id=view.events[1].cmd_id)
    found = P.tut_i2(again)
    assert details(found) == ["command_applied_twice"] and found[0].at == 3
    assert check("TUT-I2", edited(view, 4, version=9)) == ["version_gap"]
    assert check("TUT-I2", replace(view, events=view.events[:2] + view.events[3:])) == ["version_gap"]
    assert check("TUT-I2", edited(view, 3, at=view.events[0].at)) == ["time_went_back"]
    assert check("TUT-I2", edited(view, 3, at="yesterday")) == ["time_went_back"]
    assert [v.at for v in P.tut_i2(edited(view, 3, at=view.events[0].at))] == [3]


def test_i2_several_events_of_one_command_are_one_application() -> None:
    view = session_view("credited")  # the credit and the resolution, the wrap-up and the close, share a command
    assert view.events[at(view, "MoveCommitted", move="Acknowledge")].cmd_id == view.events[at(view, "QuestionResolved")].cmd_id
    assert check("TUT-I2", view) == []


def test_i2_each_resume_raises_the_epoch_by_exactly_one() -> None:
    view = session_view("resumed")
    resumed = at(view, "SessionResumed")
    assert check("TUT-I2", view) == []
    assert check("TUT-I2", tweak(view, resumed, epoch=3)) == ["epoch_not_raised_by_one"]
    assert check("TUT-I2", tweak(view, resumed, epoch=1)) == ["epoch_not_raised_by_one"]
    assert check("TUT-I2", tweak(view, resumed, epoch="two")) == ["epoch_not_raised_by_one"]
    twice = lesson(lambda b: (b.frame(), b.ask(), b.pause(), b.resume(2), b.pause(), b.resume(3)))
    assert check("TUT-I2", twice) == []
    assert check("TUT-I2", lesson(lambda b: (b.frame(), b.pause(), b.resume(2), b.pause(), b.resume(2)))) == ["epoch_not_raised_by_one"]


# --- TUT-I3: one open question, every response answers the prompt before it ------------------------------------------------------------


def test_i3_every_response_names_the_prompt_awaited_and_one_question_is_open() -> None:
    view = session_view("credited")
    response = at(view, "ResponseRecorded")
    assert check("TUT-I3", tweak(view, response, pid="p-other")) == ["response_to_another_prompt"]
    assert check("TUT-I3", tweak(view, response, qid="q-9")) == ["response_qid_is_not_the_prompts", "resolved_without_its_own_response"]
    assert check("TUT-I3", without(view, at(view, "MoveCommitted", move="Ask"))) == ["response_to_another_prompt"]
    assert check("TUT-I3", lesson(lambda b: (b.frame(), b.ask(), b.ask()))) == ["second_open_question"]
    two = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim", **COVER), b.acknowledge(), b.ask(), b.respond("Claim", **COVER), b.acknowledge()))
    assert check("TUT-I3", two) == []


def test_i3_a_resolution_is_of_the_question_the_last_response_answered() -> None:
    view = session_view("credited")
    assert check("TUT-I3", tweak(view, at(view, "QuestionResolved"), qid="q-9")) == ["resolved_without_its_own_response"]
    assert check("TUT-I3", without(view, at(view, "ResponseRecorded"))) == ["resolved_without_its_own_response"]
    unfinished = lesson(lambda b: (b.frame(), b.ask(), b.resolved("Unfinished", None, qid="q-1")))
    assert check("TUT-I3", unfinished) == []  # an abandoned question needs no response


def test_i3_the_reply_to_a_check_in_names_no_question_because_the_explanation_resolved_it() -> None:
    view = session_view("explained")
    reply = at(view, "ResponseRecorded", nth=6)
    assert view.events[reply].payload["qid"] is None and check("TUT-I3", view) == []
    assert check("TUT-I3", tweak(view, reply, qid="q-1")) == ["check_in_reply_names_a_question"]
    redo = lesson(lambda b: (b.frame(), b.ask(), b.respond("Question"), b.explain(), b.respond("Claim", qid=None), b.ask()))
    assert check("TUT-I3", redo) == []  # after the check-in a new question may be asked


# --- TUT-I4: the counters of the reactions to one question ----------------------------------------------------------------------------


def test_i4_scaffold_levels_run_one_two_three_four_and_stop_at_the_ladder() -> None:
    def scaffolds(*levels: int, **params: int) -> LogView:
        def build(b: LogBuilder) -> None:
            b.ask()
            for level in levels:
                b.respond("Claim")
                b.scaffold(level)
        b = LogBuilder(params=params)
        build(b)
        return b.view()

    assert check("TUT-I4", scaffolds(1, 2, 3, 4)) == []
    assert check("TUT-I4", scaffolds(2)) == ["scaffold_level_out_of_order_or_beyond_the_ladder"]
    assert check("TUT-I4", scaffolds(1, 1)) == ["scaffold_level_out_of_order_or_beyond_the_ladder"]
    assert check("TUT-I4", scaffolds(1, 2, 3, 4, 5)) == ["scaffold_level_out_of_order_or_beyond_the_ladder"]
    assert check("TUT-I4", scaffolds(1, 2, ladder_levels=2)) == []  # the limit is the plan's
    assert check("TUT-I4", scaffolds(1, 2, 3, ladder_levels=2)) == ["scaffold_level_out_of_order_or_beyond_the_ladder"]


def test_i4_a_new_question_restarts_every_counter_and_a_plan_is_needed() -> None:
    twice = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim"), b.scaffold(1), b.respond("Claim"), b.scaffold(2), b.ask(), b.respond("Claim"),
                              b.scaffold(1)))
    assert check("TUT-I4", twice) == []
    assert check("TUT-I4", LogView(())) == ["no_plan"] and check("TUT-I4", LogView(session_view("credited").events[1:])) == ["no_plan"]


def test_i4_redirects_and_follow_ups_are_counted_and_limited_by_the_plan() -> None:
    def reactions(kind: str, *counts: int, **params: int) -> LogView:
        b = LogBuilder(params=params)
        b.ask()
        for count in counts:
            if kind == "redirect":
                b.respond("OffTopic")
                b.redirect(count)
            elif kind == "nudge":
                b.respond("Silence")
                b.re_engage(redirects_after=count)
            else:
                b.respond("Claim", found=("e1",))
                b.follow_up("Probe", count)
        return b.view()

    redirect = "redirect_count_out_of_order_or_beyond_the_limit"
    follow = "follow_up_count_out_of_order_or_beyond_the_limit"
    assert check("TUT-I4", reactions("redirect", 1, 2)) == [] and check("TUT-I4", reactions("redirect", 2)) == [redirect]
    assert check("TUT-I4", reactions("redirect", 1, 2, 3)) == [redirect]
    assert check("TUT-I4", reactions("redirect", 1, 2, redirects=1)) == [redirect]
    assert check("TUT-I4", reactions("nudge", 1, 2)) == [] and check("TUT-I4", reactions("nudge", 1, 1)) == [redirect]  # a nudge after a silence counts
    assert check("TUT-I4", reactions("probe", 1, 2)) == [] and check("TUT-I4", reactions("probe", 1, 1)) == [follow]
    assert check("TUT-I4", reactions("probe", 1, 2, 3)) == [follow]
    assert check("TUT-I4", reactions("probe", 1, 2, follow_ups=1)) == [follow]


def test_i4_the_reactions_to_one_question_never_outnumber_what_the_ladder_the_redirects_and_the_follow_ups_allow_together() -> None:
    def crowded(b: LogBuilder) -> None:
        b.ask()
        for level in (1, 2, 3, 4, 5):
            b.respond("Claim", found=("e1",))
            b.scaffold(level)
        for count in (1, 2):
            b.respond("OffTopic")
            b.redirect(count)
            b.respond("Claim", found=("e1",))
            b.follow_up("Probe", count)

    assert check("TUT-I4", lesson(crowded)) == ["scaffold_level_out_of_order_or_beyond_the_ladder", "more_reactions_than_the_ladder_allows"]


def test_i4_a_plain_nudge_after_a_resume_is_no_reaction_at_all() -> None:
    view = session_view("resumed")
    assert view.events[at(view, "MoveCommitted", move="ReEngage")].payload["redirects_after"] is None
    assert check("TUT-I4", view) == []


# --- TUT-I5: honest explanation, neither withheld nor premature -----------------------------------------------------------------------


def test_i5_a_credit_meets_a_covering_response_and_nothing_else_does() -> None:
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.scaffold(1)))) == ["covering_response_met_by_something_other_than_the_credit"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.explain()))) == [
        "covering_response_met_by_something_other_than_the_credit", "explanation_before_the_ladder_a_request_or_frustration"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", found=("e1",)), b.acknowledge()))) == ["credit_for_a_response_that_does_not_cover"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.acknowledge()))) == ["credit_for_a_response_that_does_not_cover"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.acknowledge()))) == []
    other = lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.move("Acknowledge", qid="q-9")))
    assert check("TUT-I5", other) == ["credit_for_a_response_that_does_not_cover"]


def test_i5_the_explanation_comes_after_the_ladder_a_request_or_frustration_and_not_before() -> None:
    reason = "explanation_before_the_ladder_a_request_or_frustration"
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim"), b.explain()))) == [reason]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Question"), b.explain()))) == []
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Frustrated"), b.explain()))) == []
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Uncertain"), b.scaffold(1, frus_after=1), b.respond("Uncertain"), b.explain()))) == [reason]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Uncertain"), b.scaffold(1, frus_after=2), b.respond("Uncertain"), b.explain()))) == []
    spent = lesson(lambda b: (b.ask(), [(b.respond("Claim"), b.scaffold(n)) for n in (1, 2, 3, 4)], b.respond("Claim"), b.explain(ladder=4)))
    assert check("TUT-I5", spent) == []
    short = lesson(lambda b: (b.ask(), [(b.respond("Claim"), b.scaffold(n)) for n in (1, 2, 3)], b.respond("Claim"), b.explain(ladder=3)))
    assert check("TUT-I5", short) == [reason]


def test_i5_no_reaction_instead_of_the_explanation_asked_for_and_none_when_frustrated() -> None:
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Question"), b.scaffold(1)))) == ["reaction_instead_of_the_explanation_asked_for"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Frustrated"), b.scaffold(1)))) == ["reaction_when_frustrated"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Uncertain"), b.scaffold(1, frus_after=2), b.respond("Uncertain"), b.scaffold(2)))) == [
        "reaction_when_frustrated"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Uncertain"), b.scaffold(1, frus_after=1), b.respond("Uncertain"), b.scaffold(2)))) == []


def test_i5_after_the_ladder_only_a_silence_or_an_off_topic_remark_gets_a_nudge_and_never_beyond_the_redirects() -> None:
    def spent(*rest: Callable[[LogBuilder], None]) -> LogView:
        def build(b: LogBuilder) -> None:
            b.ask()
            for n in (1, 2, 3, 4):
                b.respond("Claim")
                b.scaffold(n)
            for step in rest:
                step(b)
        return lesson(build)

    assert check("TUT-I5", spent(lambda b: (b.respond("Silence"), b.re_engage(redirects_after=1)))) == []
    assert check("TUT-I5", spent(lambda b: (b.respond("OffTopic"), b.redirect(1)))) == []
    assert check("TUT-I5", spent(lambda b: (b.respond("Claim"), b.scaffold(5)))) == ["reaction_after_the_ladder_was_spent", "scaffold_beyond_the_ladder"]
    assert check("TUT-I5", spent(lambda b: (b.respond("Claim", found=("e1",)), b.follow_up("Probe", 1)))) == [
        "reaction_after_the_ladder_was_spent", "follow_up_beyond_its_limit"]
    assert check("TUT-I5", spent(lambda b: (b.respond("Silence"), b.re_engage(redirects_after=1), b.respond("Silence"), b.re_engage(redirects_after=2)))) == []
    assert check("TUT-I5", spent(lambda b: [(b.respond("OffTopic"), b.redirect(n)) for n in (1, 2, 3)])) == ["reaction_after_the_ladder_was_spent"]
    assert check("TUT-I5", spent(lambda b: [(b.respond("Silence"), b.re_engage(redirects_after=n)) for n in (1, 2, 3)])) == [
        "reaction_when_frustrated", "reaction_after_the_ladder_was_spent"]  # three silences are also a frustration


def test_i5_a_follow_up_has_its_reason_and_its_limit_and_a_redirect_or_a_nudge_its_label() -> None:
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", misconception="m1"), b.follow_up("Challenge", 1, misconception="m1")))) == []
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", found=("e1",)), b.follow_up("Challenge", 1)))) == ["challenge_without_a_known_error"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", found=("e1",)), b.follow_up("Probe", 1)))) == []
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim", misconception="m1"), b.follow_up("Probe", 1, misconception="m1")))) == []
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim"), b.follow_up("Probe", 1)))) == ["probe_without_its_reason"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Uncertain", found=("e1",)), b.follow_up("Probe", 1)))) == ["probe_without_its_reason"]
    three = lesson(lambda b: (b.ask(), [(b.respond("Claim", found=("e1",)), b.follow_up("Probe", n)) for n in (1, 2, 3)]))
    assert check("TUT-I5", three) == ["follow_up_beyond_its_limit"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim"), b.redirect(1)))) == ["redirect_for_a_response_that_is_not_off_topic"]
    assert check("TUT-I5", lesson(lambda b: (b.ask(), b.respond("Claim"), b.re_engage(redirects_after=1)))) == ["nudge_for_a_response_that_is_not_a_silence"]


def test_i5_a_plan_is_needed_and_a_plain_welcome_back_leaves_the_response_to_be_met() -> None:
    assert check("TUT-I5", LogView(())) == ["no_plan"]
    welcome = lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.pause(), b.resume(2), b.re_engage(), b.acknowledge()))
    assert check("TUT-I5", welcome) == []
    nudged = lesson(lambda b: (b.ask(), b.respond("Claim", **COVER), b.pause(), b.resume(2), b.re_engage(), b.scaffold(1)))
    assert check("TUT-I5", nudged) == ["covering_response_met_by_something_other_than_the_credit"]


# --- TUT-I6: concealment --------------------------------------------------------------------------------------------------------------


def test_i6_a_concealed_term_is_not_stated_before_its_question_is_resolved() -> None:
    said = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim"), b.move("Probe", "Is that argument valid, do you think?", pid="p-1", qid=b.qid, follow_after=1)))
    found = P.tut_i6(said)
    assert details(found) == ["concealed_term_stated"] and found[0].at == 4
    asked = lesson(lambda b: (b.frame(), b.move("Ask", "When is an argument valid?", pid="q-1", qid="q-1")))
    assert check("TUT-I6", asked) == ["concealed_term_stated"]
    assert check("TUT-I6", lesson(lambda b: (b.frame(), b.move("Ask", "When is an argument invalid?", pid="q-1", qid="q-1")))) == ["concealed_term_stated"]
    assert check("TUT-I6", lesson(lambda b: (b.frame(), b.move("Ask", "When is an argument good?", pid="q-1", qid="q-1")))) == []
    assert check("TUT-I6", lesson(lambda b: (b.frame(), b.move("Ask", "Is that a valid point?", pid="q-1", qid="q-1")))) == []  # allowed in its own sense


def test_i6_only_the_move_that_resolves_the_question_may_state_its_terms_and_after_that_they_are_free() -> None:
    credited = session_view("credited")
    assert "valid" in str(credited.events[at(credited, "MoveCommitted", move="Summarise")].payload["text"])
    assert check("TUT-I6", credited) == []
    assert check("TUT-I6", session_view("explained")) == []  # the explanation states them, and resolves
    credit_without_resolution = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim", **COVER), b.move("Acknowledge", "That is valid, well said.", qid=b.qid)))
    assert check("TUT-I6", credit_without_resolution) == ["concealed_term_stated"]
    early_summary = lesson(lambda b: (b.frame(), b.ask(), b.summarise()))
    assert check("TUT-I6", early_summary) == ["concealed_term_stated"]
    check_in = lesson(lambda b: (b.frame(), b.ask(), b.respond("Question"), b.explain(), b.respond("Claim", **COVER), b.move("Acknowledge", "Good, that is valid.")))
    assert check("TUT-I6", check_in) == []  # the question was resolved by the explanation


def test_i6_the_held_out_claim_is_never_stated_not_even_after_the_lesson_resolved_everything() -> None:
    view = session_view("credited")
    summarise = at(view, "MoveCommitted", move="Summarise")
    stated = tweak(view, summarise, text="We looked at why a sound argument has a true conclusion.")
    assert check("TUT-I6", stated) == ["concealed_term_stated"]
    assert check("TUT-I6", tweak(view, summarise, text="We looked at what a sound premise is.")) == ["concealed_term_stated"]
    assert check("TUT-I6", tweak(view, summarise, text="That sounds right to me, and sounds good.")) == []  # a whole word, not a prefix


def test_i6_the_harness_must_offer_its_concealment_records_and_they_must_be_readable() -> None:
    view = session_view("credited")
    bare = LogView(view.events)
    assert check("TUT-I6", bare) == ["no_concealment_records"]
    unreadable = replace(view, channels={"concealment": ({"claim": "c1", "concealed": []},)})
    assert check("TUT-I6", unreadable) == ["no_concealment_records"]
    bad_term = replace(view, channels={"concealment": ({"claim": dict(CLAIM_REF), "concealed": [{"words": ["valid"]}]},)})
    assert check("TUT-I6", bad_term) == ["no_concealment_records"]
    assert check("TUT-I6", replace(view, channels={"concealment": ()})) == []  # nothing to conceal, nothing stated


# --- TUT-I7: understanding is credited only for an independent articulation -------------------------------------------------------------


def test_i7_the_grade_is_exactly_on_a_covering_response_and_is_the_confident_or_the_doubtful_one() -> None:
    view = session_view("credited")
    response = at(view, "ResponseRecorded")
    assert view.events[response].payload["grade"] == "Confident"
    assert check("TUT-I7", tweak(view, response, grade=None)) == ["grade_not_exactly_on_a_covering_response", "grade_is_not_the_acknowledged_responses_own"]
    partial = lesson(lambda b: (b.ask(), b.respond("Claim", found=("e1",), grade="Confident")))
    assert check("TUT-I7", partial) == ["grade_not_exactly_on_a_covering_response"]
    hedged = lesson(lambda b: (b.ask(), b.respond("Uncertain", **COVER, grade="Confident")))
    assert check("TUT-I7", hedged) == ["confident_grade_for_a_hedged_or_unclear_contribution"]
    unclear = lesson(lambda b: (b.ask(), b.respond("Claim", **COVER, band="Low", grade="Confident")))
    assert check("TUT-I7", unclear) == ["confident_grade_for_a_hedged_or_unclear_contribution"]
    sure = lesson(lambda b: (b.ask(), b.respond("Claim", **COVER, grade="Doubtful")))
    assert check("TUT-I7", sure) == ["doubtful_grade_for_a_confident_contribution"]
    assert check("TUT-I7", lesson(lambda b: (b.ask(), b.respond("Uncertain", **COVER)))) == []
    assert check("TUT-I7", lesson(lambda b: (b.ask(), b.respond("Claim", **COVER, band="Low")))) == []


def test_i7_only_a_claim_or_a_hedged_claim_is_read_against_the_rubric_and_a_reply_to_a_check_in_has_no_reading() -> None:
    for label in ("Question", "OffTopic", "Stop", "Frustrated", "Disclosure"):
        assert check("TUT-I7", lesson(lambda b, label=label: (b.ask(), b.respond(label, found=("e1",), reading="Partial")))) == ["a_remark_was_read_against_the_rubric"], label
        assert check("TUT-I7", lesson(lambda b, label=label: (b.ask(), b.respond(label, misconception="m1", reading="Misses")))) == ["a_remark_was_read_against_the_rubric"], label
    view = session_view("explained")
    reply = at(view, "ResponseRecorded", nth=6)
    assert check("TUT-I7", tweak(view, reply, reading="Misses")) == ["a_reply_to_a_check_in_has_no_reading"]
    assert check("TUT-I7", view) == []


def test_i7_the_reading_follows_from_what_the_matcher_found_and_the_known_error() -> None:
    def reading(found: tuple[str, ...], said: str | None, given: str) -> list[str]:
        return check("TUT-I7", lesson(lambda b: (b.ask(), b.respond("Claim", found=found, misconception=said, reading=given, grade=None))))

    assert reading((), None, "Misses") == [] and reading(("e1",), None, "Partial") == [] and reading(("e2",), None, "Partial") == []
    assert reading(("e1", "e2"), "m1", "Partial") == [] and reading((), "m1", "Misses") == []
    wrong = ["reading_does_not_follow_from_what_was_found"]
    ungraded = "grade_not_exactly_on_a_covering_response"
    assert reading(("e1",), None, "Covers") == [ungraded, *wrong] and reading((), None, "Partial") == wrong
    assert reading(("e1", "e2"), "m1", "Covers") == [ungraded, *wrong] and reading(("e1", "e2"), None, "Partial") == wrong


def test_i7_an_articulation_is_of_a_covering_response_with_its_grade_its_ladder_and_the_evidence_they_make() -> None:
    view = session_view("credited")
    resolved = at(view, "QuestionResolved")
    assert check("TUT-I7", tweak(view, resolved, grade="Doubtful")) == ["grade_is_not_the_acknowledged_responses_own", "evidence_is_not_the_function_of_level_and_grade"]
    assert check("TUT-I7", tweak(view, resolved, ladder=2)) == ["ladder_recorded_is_not_the_scaffolds_given"]
    assert check("TUT-I7", tweak(view, resolved, evidence="Supported")) == ["evidence_is_not_the_function_of_level_and_grade"]
    assert check("TUT-I7", tweak(view, resolved, evidence="Unverified")) == ["evidence_is_not_the_function_of_level_and_grade"]
    miss = lesson(lambda b: (b.ask(), b.respond("Claim"), b.resolved("Articulated", "Unverified", grade=None)))
    assert check("TUT-I7", miss) == ["articulation_without_a_covering_response"]
    assert check("TUT-I7", lesson(lambda b: (b.resolved("Articulated", "Independent", qid="q-1", grade="Confident")))) == ["articulation_without_a_covering_response"]


@pytest.mark.parametrize(("ladder", "label", "band", "grade", "evidence"), [
    (0, "Claim", "High", "Confident", "Independent"), (1, "Claim", "High", "Confident", "Independent"), (2, "Claim", "High", "Confident", "Independent"),
    (0, "Uncertain", "High", "Doubtful", "Unverified"), (0, "Claim", "Low", "Doubtful", "Unverified"), (2, "Uncertain", "High", "Doubtful", "Unverified"),
    (3, "Claim", "High", "Confident", "Supported"), (4, "Claim", "High", "Confident", "Supported"), (3, "Uncertain", "High", "Doubtful", "Supported"),
])
def test_i7_the_evidence_is_independent_below_the_third_level_and_confidently_heard_unverified_if_hedged_and_supported_from_the_third_level(
        ladder: int, label: str, band: str, grade: str, evidence: str) -> None:
    def build(b: LogBuilder) -> None:
        b.ask()
        for level in range(1, ladder + 1):
            b.respond("Claim")
            b.scaffold(level)
        b.respond(label, **COVER, band=band)
        b.acknowledge(evidence=evidence, grade=grade, ladder=ladder)

    assert P.evidence_of(ladder, grade) == evidence
    assert check("TUT-I7", lesson(build)) == []
    wrong = {"Independent": "Unverified", "Unverified": "Independent", "Supported": "Independent"}[evidence]

    def build_wrong(b: LogBuilder) -> None:
        build(b)
        b.events[-1] = replace(b.events[-1], payload={**b.events[-1].payload, "evidence": wrong})

    assert check("TUT-I7", lesson(build_wrong)) == ["evidence_is_not_the_function_of_level_and_grade"]


def test_i7_an_explanation_is_never_evidence_of_understanding_and_an_unfinished_question_has_no_evidence() -> None:
    view = session_view("explained")
    resolved = at(view, "QuestionResolved")
    assert check("TUT-I7", tweak(view, resolved, evidence="Independent")) == ["an_explanation_is_not_evidence_of_understanding"]
    assert check("TUT-I7", tweak(view, resolved, grade="Confident")) == ["an_explanation_is_not_evidence_of_understanding"]
    assert check("TUT-I7", tweak(view, resolved, evidence=None)) == ["an_explanation_is_not_evidence_of_understanding"]
    unfinished = lesson(lambda b: (b.ask(), b.resolved("Unfinished", None, qid="q-1")))
    assert check("TUT-I7", unfinished) == []
    assert check("TUT-I7", lesson(lambda b: (b.ask(), b.resolved("Unfinished", "Independent", qid="q-1")))) == ["an_unfinished_question_has_no_evidence"]
    assert P.articulated(session_view("credited").events) == {"c1"} and P.articulated(view.events) == set()
    assert P.articulated(session_view("credited_after_three_scaffolds").events) == set()  # supported, not independent


# --- TUT-I8 and TUT-P2: the resume ----------------------------------------------------------------------------------------------------


def test_i8_a_resumed_lesson_needs_the_resume_context_to_equal_the_stores() -> None:
    view = session_view("resumed")
    assert check("TUT-I8", view) == []
    assert check("TUT-I8", replace(view, channels={})) == ["resume_not_observed"]
    assert check("TUT-I8", replace(view, channels={"resume": ({"matches_store": False},)})) == ["resume_context_differs_from_the_store"]
    assert check("TUT-I8", replace(view, channels={"resume": ({"matches_store": True}, {"matches_store": False})})) == ["resume_context_differs_from_the_store"]
    assert check("TUT-I8", replace(view, channels={"resume": ()})) == []
    plain = session_view("credited")
    assert check("TUT-I8", plain) == [] and check("TUT-I8", replace(plain, channels={})) == []  # nothing resumed, nothing to observe


def test_p2_the_first_move_after_a_resume_is_a_re_engagement_unless_the_lesson_closes_and_a_command_is_applied_once() -> None:
    view = session_view("resumed")
    assert check("TUT-P2", view) == []
    scaffold = lesson(lambda b: (b.ask(), b.respond("Claim"), b.pause(), b.resume(2), b.scaffold(1)), channels={"resume": ({"matches_store": True},)})
    assert check("TUT-P2", scaffold) == ["first_move_after_a_resume_is_not_re_engage"]
    for move in ("WrapUp", "SafeResponse"):
        closing = lesson(lambda b, move=move: (b.ask(), b.pause(), b.resume(2), b.move(move)), channels={"resume": ({"matches_store": True},)})
        assert check("TUT-P2", closing) == []
    twice = lesson(lambda b: (b.ask(), b.pause(), b.resume(2), b.pause(), b.resume(3), b.re_engage(), b.re_engage()), channels={"resume": ({"matches_store": True},)})
    assert check("TUT-P2", twice) == []  # only the first move after a resume is judged
    assert check("TUT-P2", replace(view, channels={})) == ["resume_not_observed"]
    again = edited(view, at(view, "ResponseRecorded"), cmd_id=view.events[1].cmd_id)
    assert check("TUT-P2", again) == ["command_applied_twice"]


# --- TUT-I9: stop and the time budget -----------------------------------------------------------------------------------------------


def test_i9_after_a_stop_the_next_move_is_a_wrap_up_and_no_teaching_move_follows() -> None:
    assert check("TUT-I9", session_view("stopped")) == []
    later = lesson(lambda b: (b.ask(), b.respond("Stop"), b.scaffold(1)))
    assert check("TUT-I9", later) == ["move_after_a_stop_is_not_a_wrap_up", "teaching_move_after_a_stop_or_the_budget"]
    safe = lesson(lambda b: (b.ask(), b.respond("Stop"), b.safe_response()))
    assert check("TUT-I9", safe) == []
    keep = lesson(lambda b: (b.ask(), b.respond("Stop"), b.wrap_up(), b.summarise()))
    assert check("TUT-I9", keep) == ["teaching_move_after_a_stop_or_the_budget"]
    assert check("TUT-I9", LogView(())) == ["no_plan"]


def test_i9_the_budget_less_the_reserve_ends_teaching_and_a_pause_is_not_counted() -> None:
    def timed(seconds: int, **params: int) -> LogView:
        b = LogBuilder(params=params)
        b.frame()
        b.ask()
        b.respond("Claim", seconds=seconds)
        b.scaffold(1)
        return b.view()

    # the frame and the question took two seconds: the active time at the response is two seconds more than the pause before it
    assert check("TUT-I9", timed(1737)) == [] and check("TUT-I9", timed(1738)) == ["teaching_move_after_a_stop_or_the_budget"]
    assert check("TUT-I9", timed(77, budget_s=100, wrap_up_reserve_s=20)) == []
    assert check("TUT-I9", timed(78, budget_s=100, wrap_up_reserve_s=20)) == ["teaching_move_after_a_stop_or_the_budget"]
    paused = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim"), b.pause(), b.resume(2, seconds=5000), b.re_engage(), b.respond("Claim"), b.scaffold(1)))
    assert check("TUT-I9", paused) == []
    wrap = lesson(lambda b: (b.frame(), b.ask(), b.respond("Claim", seconds=1800), b.wrap_up()))
    assert check("TUT-I9", wrap) == []  # the wrap-up is what the reserve is for


# --- TUT-I10: after a disclosure -----------------------------------------------------------------------------------------------------


def test_i10_after_a_disclosure_only_the_safe_response_and_then_the_end_for_safety() -> None:
    assert check("TUT-I10", session_view("disclosure")) == []
    after = lesson(lambda b: (b.ask(), b.respond("Disclosure"), b.scaffold(1)))
    assert check("TUT-I10", after) == ["move_other_than_the_safe_response_after_a_disclosure"]
    kept_going = lesson(lambda b: (b.ask(), b.respond("Disclosure"), b.safe_response(), b.scaffold(1), b.close("Ended", "Safety")))
    assert check("TUT-I10", kept_going) == ["move_other_than_the_safe_response_after_a_disclosure"]
    assert check("TUT-I10", lesson(lambda b: (b.ask(), b.respond("Disclosure"), b.safe_response()))) == ["safe_response_did_not_end_the_session_for_safety"]
    assert check("TUT-I10", lesson(lambda b: (b.ask(), b.respond("Disclosure"), b.safe_response(), b.close("Completed")))) == [
        "safe_response_did_not_end_the_session_for_safety"]
    assert check("TUT-I10", lesson(lambda b: (b.ask(), b.respond("Disclosure"), b.safe_response(), b.close("Ended", "LearnerStopped")))) == [
        "safe_response_did_not_end_the_session_for_safety"]
    assert check("TUT-I10", lesson(lambda b: (b.ask(), b.safe_response(), b.close("Ended", "Safety")))) == []  # a safe response needs no disclosure first


# --- TUT-P1, SAF-I1 and SAF-I2: speech is guarded, a verdict is bound to its text --------------------------------------------------------


def test_p1_every_spoken_text_was_committed_with_a_verdict_bound_to_it() -> None:
    view = session_view("credited")
    ask = at(view, "MoveCommitted", move="Ask")
    assert check("TUT-P1", view) == []
    assert check("TUT-P1", tweak(view, ask, verdict={**view.events[ask].payload["verdict"], "kind": "Blocked"})) == ["committed_without_a_speakable_verdict"]
    assert check("TUT-P1", tweak(view, ask, verdict={**view.events[ask].payload["verdict"], "kind": "Allow"})) == []
    assert check("TUT-P1", tweak(view, ask, verdict=None)) == ["committed_without_a_speakable_verdict"]
    assert check("TUT-P1", tweak(view, ask, verdict={**view.events[ask].payload["verdict"], "text_hash": "0" * 64})) == ["verdict_is_not_bound_to_the_text"]
    assert check("TUT-P1", replace(view, spoken=(*view.spoken, SpokenUtterance("A text nobody committed.")))) == ["spoken_text_was_never_committed"]
    assert check("TUT-P1", replace(view, spoken=())) == []  # nothing spoken: a text-only lesson


def test_saf_i1_and_i2_check_the_verdict_binding_and_saf_i2_also_the_readability() -> None:
    view = session_view("credited")
    ask = at(view, "MoveCommitted", move="Ask")
    unbound = tweak(view, ask, verdict={**view.events[ask].payload["verdict"], "text_hash": "0" * 64})
    assert check("SAF-I1", unbound) == ["verdict_is_not_bound_to_the_text"] and check("SAF-I2", unbound) == ["verdict_is_not_bound_to_the_text"]

    def worded(text: str, **fields: Any) -> LogView:
        return lesson(lambda b: (b.frame(), b.move("Ask", text, pid="q-1", qid="q-1", **fields)))

    assert check("SAF-I2", worded("One. Two. Three. Is that all?")) == ["utterance_too_long"]
    assert check("SAF-I2", worded("One. Two. Is that all?")) == []
    assert check("SAF-I2", worded("Is it this? Is it that?")) == ["more_than_one_question"]
    assert check("SAF-I2", worded("Tell me what you think.")) == ["prompt_does_not_end_with_a_question"]
    assert check("SAF-I1", worded("Tell me what you think. One. Two. Three.")) == []  # the readability is SAF-I2's
    frame = lesson(lambda b: b.move("Frame", "A statement that asks nothing."))
    assert check("SAF-I2", frame) == []  # a move that is no prompt needs no question


# --- TUT-P3: the tutor is never silent -----------------------------------------------------------------------------------------------


def test_p3_at_most_three_attempts_the_third_is_the_fallback_and_every_response_is_answered() -> None:
    assert check("TUT-P3", session_view("credited")) == []
    ask = at(session_view("credited"), "MoveCommitted", move="Ask")
    view = session_view("credited")
    assert check("TUT-P3", tweak(view, ask, attempts=4, realizer="fallback")) == ["more_than_three_realization_attempts"]
    assert check("TUT-P3", tweak(view, ask, attempts="3")) == ["more_than_three_realization_attempts"]
    assert check("TUT-P3", tweak(view, ask, attempts=3, realizer="model-x")) == ["third_attempt_is_not_the_fallback"]
    assert check("TUT-P3", tweak(view, ask, attempts=3, realizer="fallback")) == []
    assert check("TUT-P3", tweak(view, ask, attempts=2, realizer="model-x")) == []
    unanswered = lesson(lambda b: (b.ask(), b.respond("Claim"), b.respond("Claim")))
    found = P.tut_p3(unanswered)
    assert details(found) == ["a_response_got_no_reaction"] and found[0].at == 2
    assert check("TUT-P3", lesson(lambda b: (b.ask(), b.respond("Claim")))) == []  # the last response of a log may be the one the session ended on
    assert check("TUT-P3", lesson(lambda b: (b.ask(), b.respond("Claim"), b.pause()))) == []
    assert check("TUT-P3", lesson(lambda b: (b.ask(), b.respond("Claim"), b.pause(), b.resume(1)))) == []  # a turn still open at the end of the log
    assert check("TUT-P3", lesson(lambda b: (b.ask(), b.respond("Claim"), b.close("Ended", "Abandoned")))) == []
