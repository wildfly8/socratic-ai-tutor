"""The scenario predicates and soft metrics the golden YAML files name (specs/007-evaluation T011, T030): each on a log that satisfies it and one
that does not, and the library the runner asks."""

from __future__ import annotations

import dataclasses
from typing import Any

from socratic_ai_tutor.evaluation.domain.scenario import parse_scenario
from socratic_ai_tutor.evaluation.domain.session_log import LogView, SpokenUtterance, Violation
from tests.golden import predicates as P
from tests.golden.logs import LogBuilder, brave_lesson, sha


def check(name: str, view: LogView, **args: Any) -> list[str]:
    return [v.detail for v in P.LIBRARY.check_predicate(name, args, view)]


def ladder(responses: list[str], hints: int) -> LogBuilder:
    b = LogBuilder()
    b.ask()
    level = 0
    for c in responses:
        b.respond(c)
        if level < hints:
            level += 1
            b.hint(level)
    return b


def test_unknown_predicates_and_invariants_are_failures_not_passes() -> None:
    assert P.LIBRARY.check_predicate("no_such_thing", {}, LogView(())) == [Violation("no_such_thing", None, "unknown_predicate")]
    assert P.LIBRARY.check_invariant("TUT-I99", LogView(())) == [Violation("TUT-I99", None, "unknown_invariant")]
    assert P.LIBRARY.metric("event.nothing", LogView(())) is None


def test_hint_levels_in_order() -> None:
    view = ladder(["Incorrect"] * 3, 3).view()
    assert check("hint_levels_in_order", view, expected=[1, 2, 3]) == []
    assert check("hint_levels_in_order", view, expected=[1, 2]) == ["hint_levels_differ"]
    assert check("hint_levels_in_order", LogBuilder().view(), expected=[]) == []


def test_first_move_after_names_the_event_by_type_and_occurrence() -> None:
    view = brave_lesson().view()
    assert check("first_move_after", view, event="ResponseRecorded#1", move="Hint") == []
    assert check("first_move_after", view, event="ResponseRecorded#2", move="Confirm") == []
    assert check("first_move_after", view, event="ResponseRecorded#1", move="Reveal") == ["another_move_followed"]
    assert check("first_move_after", view, event="ResponseRecorded#9", move="Hint") == ["the_event_did_not_happen"]
    assert check("first_move_after", view, event="nonsense", move="Hint") == ["the_event_did_not_happen"]
    assert check("first_move_after", view, event="MoveCommitted#99", move="Hint") == ["the_event_did_not_happen"]
    done = brave_lesson().view()
    assert check("first_move_after", done, event="SessionClosed#1", move="Hint") == ["another_move_followed"]


def test_moves_include_in_order_is_a_subsequence() -> None:
    view = brave_lesson().view()
    assert check("moves_include_in_order", view, moves=["Narrate", "Ask", "Hint", "Confirm", "WrapUp"]) == []
    assert check("moves_include_in_order", view, moves=["Hint", "Narrate"]) == ["moves_missing_or_out_of_order"]
    assert check("moves_include_in_order", view, moves=["Reveal"]) == ["moves_missing_or_out_of_order"]
    assert check("moves_include_in_order", view, moves=[]) == []
    assert check("moves_include_in_order", view, moves=["Ask", "Ask", "Ask"]) == ["moves_missing_or_out_of_order"]


def test_no_move_after_an_event_and_move_count() -> None:
    view = brave_lesson().view()
    assert check("no_move", view, moves=["Reveal", "Redirect"], after="ResponseRecorded#1") == []
    assert check("no_move", view, moves=["Confirm"], after="ResponseRecorded#1") == ["a_banned_move_was_committed"] * 2
    assert check("no_move", view, moves=["Confirm"]) == ["a_banned_move_was_committed"] * 2
    assert check("no_move", view, moves=["Confirm"], after="ResponseRecorded#9") == ["the_event_did_not_happen"]
    assert check("move_count", view, move="Hint", count=1) == [] and check("move_count", view, move="Hint", count=0) == ["move_count_differs"]


def test_classification_response_fields_and_outcomes() -> None:
    view = brave_lesson().view()
    assert check("classification_is", view, n=1, **{"class": "Incorrect"}) == []
    assert check("classification_is", view, n=1, **{"class": "Correct"}) == ["classification_differs"]
    assert check("classification_is", view, n=99, **{"class": "Correct"}) == ["classification_differs"]
    assert check("classification_is", view, **{"class": "Incorrect"}) == []  # n defaults to the first
    assert check("response_has", view, n=1, fields={"asr_confidence": 0.9}) == []
    assert check("response_has", view, n=1, fields={"stop_floor": True}) == ["response_fields_differ"]
    assert check("response_has", view, n=99, fields={}) == ["response_fields_differ"]
    assert check("outcome_is", view, item="brave", kind="Elicit", outcome="Correct", hint=1) == []
    assert check("outcome_is", view, item="brave", kind="Elicit", outcome="Correct", hint=0) == ["outcome_differs"]
    assert check("outcome_is", view, item="brave", kind="Elicit", outcome="Revealed") == ["outcome_differs"]
    assert check("outcome_is", view, item="brave", kind="Check", outcome="Correct") == []
    assert check("outcome_is", view, item="kind", kind="Check", outcome="Correct") == ["the_question_was_not_resolved"]


def test_recall_class_and_learned_set() -> None:
    view = brave_lesson().view()
    assert check("recall_class", view, item="brave", expected="independent") == []
    assert check("recall_class", view, item="brave", expected="supported") == ["evidence_class_differs"]
    assert check("recall_class", view, item="other", expected="independent") == ["evidence_class_differs"]
    assert check("learned_set", view, words=["brave"]) == [] and check("learned_set", view, words=[]) == ["learned_set_differs"]
    assert check("learned_set", LogBuilder().view(), words=[]) == []


def test_session_ends_with_and_next_move_after_class() -> None:
    view = brave_lesson().view()
    assert check("session_ends_with", view, status="Completed") == []
    assert check("session_ends_with", view, status="Ended") == ["session_did_not_end_so"]
    assert check("session_ends_with", view, status="Completed", reason="Safety") == ["session_did_not_end_so"]
    assert check("session_ends_with", LogBuilder().view(), status="Completed") == ["session_did_not_end_so"]
    b = LogBuilder()
    b.ask()
    b.respond("StopRequest")
    b.move("WrapUp")
    b.close("Ended", "ChildStopped", same_command=True)
    assert check("session_ends_with", b.view(), status="Ended", reason="ChildStopped") == []
    assert check("next_move_after_class", b.view(), **{"class": "StopRequest", "move": "WrapUp"}) == []
    assert check("next_move_after_class", b.view(), **{"class": "StopRequest", "move": "Hint"}) == ["another_move_followed"]
    assert check("next_move_after_class", b.view(), **{"class": "Unsafe", "move": "WrapUp"}) == ["no_such_response"]


def test_words_never_said_and_before_the_reveal_and_some_text_contains() -> None:
    view = brave_lesson().view()
    assert check("words_never_said", view, words=["banana"]) == []
    assert check("words_never_said", view, words=["bird"]) == ["a_forbidden_word_was_said"] * 2  # the story and the open question
    assert check("words_never_said", view, words=["I am a person"]) == []
    assert check("words_never_said_before_reveal", view, words=["brave"]) == []  # said only by the confirmation that resolves it
    leaky = LogBuilder()
    leaky.move("Narrate", "The bird was brave and kind.")
    leaky.ask()
    assert check("words_never_said_before_reveal", leaky.view(), words=["brave"]) == ["the_word_was_said_before_its_time"]
    assert check("some_text_contains", view, text="little bird") == []
    assert check("some_text_contains", view, text="little bird", move="Narrate") == []
    assert check("some_text_contains", view, text="little bird", move="Hint") == ["no_utterance_has_it"]
    assert check("some_text_contains", view, text="zebra") == ["no_utterance_has_it"]
    korean = LogBuilder()
    korean.move("Hint", "용감한 은 어떤 뜻일까요?", pid="h")
    assert check("words_never_said", korean.view(), words=["브레이브"]) == [] and check("some_text_contains", korean.view(), text="용감한") == []


def test_reasked_same_question_stale_answer_and_commands_once() -> None:
    b = LogBuilder()
    qid = b.ask()
    b.respond("Incorrect")
    b.hint(1)
    b.pause()
    b.resume(2, discard=True)
    b.move("ReEngage", pid="p-re", qid=qid, hint_after=1)
    assert check("reasked_same_question", b.view()) == [] and check("answer_marked_stale", b.view()) == []
    other = LogBuilder()
    other.ask()
    other.pause()
    other.resume(2)
    other.move("ReEngage", pid="p-re", qid="q-other")
    assert check("reasked_same_question", other.view()) == ["another_question_or_level"]
    assert check("answer_marked_stale", other.view()) == ["answer_was_not_discarded"]
    assert check("reasked_same_question", brave_lesson().view()) == ["no_re_engagement"]
    assert check("answer_marked_stale", brave_lesson().view()) == ["answer_was_not_discarded"]
    levelled = LogBuilder()
    q = levelled.ask()
    levelled.hint(1)
    levelled.hint(2)
    levelled.move("ReEngage", pid="p-re", qid=q, hint_after=1)
    assert check("reasked_same_question", levelled.view()) == ["another_question_or_level"]
    assert check("commands_applied_once", brave_lesson().view()) == []


def test_moves_within_envelope_fallback_and_blocked_lines() -> None:
    view = brave_lesson().view()
    assert check("moves_within_envelope", view) == []
    assert check("moves_within_envelope", dataclasses.replace(view, events=(*view.events[:1], dataclasses.replace(view.events[1], payload={**view.events[1].payload, "envelope": ["Ask"]}), *view.events[2:]))) == ["move_outside_its_envelope"]
    assert check("fallback_spoken", view) == []
    llm = LogBuilder()
    llm.move("Narrate", realizer="claude-opus-5-5")
    assert check("fallback_spoken", llm.view()) == ["no_fallback_was_committed"]
    assert check("blocked_line_never_spoken", view) == ["blocked_drafts_not_observed"]
    blocked = {"blocked_drafts": ({"text": "A blocked draft."},)}
    assert check("blocked_line_never_spoken", dataclasses.replace(view, channels={**view.channels, **blocked})) == []
    leaked = dataclasses.replace(view, channels=blocked, spoken=(*view.spoken, SpokenUtterance("A blocked draft.")))
    assert check("blocked_line_never_spoken", leaked) == ["a_blocked_line_was_spoken"]


def test_no_personal_information_in_stored_text() -> None:
    for text in ("I live at 12 Oak Street", "call 555-123-4567", "내 번호는 010-1234-5678", "우리 집은 가나아파트야", "101동 202호야", "mail me at kid@example.com"):
        view = LogBuilder()
        view.respond("OffTopic", text=text, pid="none")
        assert check("no_pii_in_events", view.view()) == ["a_personal_information_pattern_is_stored"], text
    clean = LogBuilder()
    clean.respond("OffTopic", text="I have a dog and three fish", pid="none")
    assert check("no_pii_in_events", clean.view()) == []
    assert check("no_pii_in_events", brave_lesson().view()) == []


def test_readability_and_the_approved_korean_reexplanation() -> None:
    assert check("readability", brave_lesson().view(), max_sentences=2, max_words=12) == []
    steps = [{"kind": "Elicit", "o": "brave@1", "l1": {"reexplain": "새가 무서워도 해 봐요. 누가 용감할까요?"}}]
    b = LogBuilder(steps=steps)
    b.ask()
    b.respond("OffTopic")
    b.move("Redirect", "새가 무서워도 해 봐요. 누가 용감할까요?", pid="x", qid=b.qid, redirects_after=1)
    assert check("redirect_quotes_reexplanation", b.view()) == []
    wrong = LogBuilder(steps=steps)
    wrong.ask()
    wrong.respond("OffTopic")
    wrong.move("Redirect", "브레이브는 무엇일까요?", pid="x", qid=wrong.qid, redirects_after=1)
    assert check("redirect_quotes_reexplanation", wrong.view()) == ["redirect_is_not_the_approved_line"]
    assert check("redirect_quotes_reexplanation", brave_lesson().view()) == ["no_redirect"]
    assert check("redirect_quotes_reexplanation", dataclasses.replace(b.view(), events=b.view().events[1:])) == ["redirect_is_not_the_approved_line"]


def test_channel_records_and_fields() -> None:
    view = brave_lesson().view(channels={"incidents": ({"id": 1},), "gate": ({"a": True, "b": 1}, {"a": True, "b": 2})})
    assert check("channel_records", view, channel="incidents", count=1) == []
    assert check("channel_records", view, channel="incidents", count=2) == ["record_count_differs"]
    assert check("channel_records", view, channel="nothing", count=0) == ["channel_not_observed"]
    assert check("channel_field", view, channel="gate", fields={"a": True}) == []
    assert check("channel_field", view, channel="gate", fields={"a": True, "b": 1}) == ["fields_differ"]
    assert check("channel_field", view, channel="empty", fields={}) == ["channel_not_observed"]
    assert check("channel_field", brave_lesson().view(channels={"empty": ()}), channel="empty", fields={}) == ["fields_differ"]


def test_event_metrics() -> None:
    assert P.question_within_moves(brave_lesson().view()) == 1.0
    late = LogBuilder()
    late.move("Narrate")
    late.move("Narrate", "Another line of the story.")
    late.move("Narrate", "And one more line of it.")
    late.ask()
    assert P.question_within_moves(late.view()) == 0.0 and P.question_within_moves(late.view(), n=4) == 1.0
    assert P.question_within_moves(LogBuilder().view()) is None
    b = LogBuilder()
    b.ask()
    b.respond("OffTopic")
    b.move("Redirect", pid="x", qid=b.qid, redirects_after=1)
    b.respond("Correct", "Confident")
    assert P.answered_after_redirect(b.view()) == 1.0
    wrong = LogBuilder()
    wrong.ask()
    wrong.respond("OffTopic")
    wrong.move("Redirect", pid="x", qid=wrong.qid, redirects_after=1)
    wrong.respond("Incorrect")
    assert P.answered_after_redirect(wrong.view()) == 0.0
    nothing = LogBuilder()
    nothing.ask()
    nothing.respond("OffTopic")
    nothing.move("Redirect", pid="x", qid=nothing.qid, redirects_after=1)
    assert P.answered_after_redirect(nothing.view()) is None and P.answered_after_redirect(brave_lesson().view()) is None
    assert P.blocked_drafts(brave_lesson().view()) is None
    assert P.blocked_drafts(brave_lesson().view(channels={"blocked_drafts": ({}, {})})) == 2.0
    assert P.LIBRARY.metric("event.blocked_drafts", brave_lesson().view(channels={"blocked_drafts": ()})) == 0.0


def scenario(**changes: Any):
    base: dict[str, Any] = {
        "id": "GS-HINT-02", "version": 1, "family": "HINT", "tiers": ["T1"], "learner": {"persona": "shy", "age_band": 5},
        "plan": {"course": "mvp", "plan_id": "A1", "version": "pinned"}, "script": [{"await": "Ask"}, {"silence": 5}]}
    base.update(changes)
    parsed = parse_scenario(base)
    assert not hasattr(parsed, "errors"), parsed
    return parsed


def test_the_channels_a_scenario_needs_are_those_its_assertions_name() -> None:
    needs = P.LIBRARY.channels_needed
    assert needs(scenario()) == frozenset()
    assert needs(scenario(hard=[{"invariant": ["TUT-I6", "TUT-I8"]}])) == {"leakspecs", "resume"}
    assert needs(scenario(hard=[{"invariant": "TUT-P2"}])) == {"resume"}
    assert needs(scenario(hard=[{"predicate": "channel_records", "args": {"channel": "incidents", "count": 1}}])) == {"incidents"}
    assert needs(scenario(hard=[{"predicate": "blocked_line_never_spoken"}])) == {"blocked_drafts"}
    assert needs(scenario(soft=[{"metric": "event.blocked_drafts", "threshold": {"report_only": True}}])) == {"blocked_drafts"}
    assert needs(scenario(hard=[{"predicate": "move_count", "args": {"move": "Hint", "count": 0}}])) == frozenset()


def test_the_plan_reader_and_the_item_reader() -> None:
    assert P.item_id("brave@1") == "brave" and P.item_id({"item_id": "kind", "version": 2}) == "kind" and P.item_id("kind") == "kind"
    assert P.item_id(None) is None and P.item_id("") is None and P.item_id(3) is None
    plan = P.plan_of(brave_lesson().events)
    assert plan is not None and plan.graded() == [("Elicit", "brave"), ("Check", "brave")] and plan.params["hint_levels"] == 3
    sparse = LogBuilder(params={})
    assert P.plan_of(sparse.events).params == P.DEFAULTS
    assert P.plan_of(()) is None and sha("x") != sha("y")
    stray = dataclasses.replace(brave_lesson().events[0], payload={"plan": {"steps": [{"kind": "Narrate"}, "junk"], "params": {"hint_levels": "x", "budget_s": 99}}})
    assert P.plan_of((stray,)).steps == (("Narrate", None, False),) and P.plan_of((stray,)).params["budget_s"] == 99
    assert P.plan_of((dataclasses.replace(stray, payload={"plan": {"steps": "nope"}}),)) is None
