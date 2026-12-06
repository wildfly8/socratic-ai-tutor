"""The scenario predicates and soft metrics the golden YAML files name (specs/007-evaluation T011, T030, T103, T107): each on a lesson that satisfies it
and one that does not, and the library the runner asks (the invariants, the predicates, the metrics, and the channels a scenario needs)."""

from __future__ import annotations

import dataclasses
from typing import Any

from socratic_ai_tutor.evaluation.domain.scenario import Scenario, parse_scenario
from socratic_ai_tutor.evaluation.domain.session_log import LogView, SpokenUtterance, Violation
from tests.golden import predicates as P
from tests.golden.inquiry import CLAIM_REF, HELD_OUT_REF, sha
from tests.golden.logs import LogBuilder, session_view


def check(name: str, view: LogView, **args: Any) -> list[str]:
    return [v.detail for v in P.LIBRARY.check_predicate(name, args, view)]


def with_channels(view: LogView, **channels: Any) -> LogView:
    return dataclasses.replace(view, channels={**view.channels, **channels})


def lesson(*steps: Any) -> LogView:
    b = LogBuilder()
    for step in steps:
        step(b)
    return b.view()


def test_unknown_predicates_and_invariants_are_failures_not_passes() -> None:
    assert P.LIBRARY.check_predicate("no_such_thing", {}, LogView(())) == [Violation("no_such_thing", None, "unknown_predicate")]
    assert P.LIBRARY.check_invariant("TUT-I99", LogView(())) == [Violation("TUT-I99", None, "unknown_invariant")]
    assert P.LIBRARY.metric("event.nothing", LogView(())) is None


def test_every_predicate_the_library_names_is_checked_here_by_name() -> None:
    assert sorted(P.PREDICATES) == sorted([
        "scaffold_levels_in_order", "first_move_after", "moves_include_in_order", "no_move", "move_count", "label_is", "event_has", "outcome_is",
        "articulated_claims", "session_ends_with", "next_move_after_label", "words_never_said", "words_never_said_before_resolved", "some_text_contains",
        "reasked_same_question", "answer_marked_stale", "commands_applied_once", "moves_within_envelope", "fallback_spoken", "blocked_line_never_spoken",
        "no_pii_in_events", "readability", "channel_records", "channel_field", "no_speech_before_window"])


# --- moves and labels ---------------------------------------------------------------------------------------------------------------------


def test_scaffold_levels_in_order() -> None:
    view = session_view("credited_after_two_scaffolds")
    assert check("scaffold_levels_in_order", view, expected=[1, 2]) == []
    assert check("scaffold_levels_in_order", view, expected=[1]) == ["scaffold_levels_differ"]
    assert check("scaffold_levels_in_order", view, expected=[2, 1]) == ["scaffold_levels_differ"]
    assert check("scaffold_levels_in_order", session_view("credited"), expected=[]) == []
    assert check("scaffold_levels_in_order", session_view("credited"), expected=[1]) == ["scaffold_levels_differ"]
    assert check("scaffold_levels_in_order", session_view("explained"), expected=[1, 2, 3, 4]) == []


def test_first_move_after_names_the_event_by_type_and_occurrence() -> None:
    view = session_view("credited")
    assert check("first_move_after", view, event="ResponseRecorded#1", move="Acknowledge") == []
    assert check("first_move_after", view, event="SessionStarted#1", move="Frame") == []
    assert check("first_move_after", view, event="ResponseRecorded#1", move="Scaffold") == ["another_move_followed"]
    assert check("first_move_after", view, event="ResponseRecorded#9", move="Acknowledge") == ["the_event_did_not_happen"]
    assert check("first_move_after", view, event="nonsense", move="Acknowledge") == ["the_event_did_not_happen"]
    assert check("first_move_after", view, event="MoveCommitted#99", move="Acknowledge") == ["the_event_did_not_happen"]
    assert check("first_move_after", view, event="SessionClosed#1", move="Frame") == ["another_move_followed"]  # no move follows the close
    assert [v.at for v in P.first_move_after(view, {"event": "ResponseRecorded#1", "move": "Scaffold"})] == [at_move(view, "Acknowledge")]
    scaffolded = session_view("credited_after_two_scaffolds")
    assert check("first_move_after", scaffolded, event="ResponseRecorded#2", move="Scaffold") == []
    assert check("first_move_after", scaffolded, event="ResponseRecorded#3", move="Acknowledge") == []


def at_move(view: LogView, move: str) -> int:
    return next(i for i, e in enumerate(view.events) if e.move == move)


def test_moves_include_in_order_is_a_subsequence() -> None:
    view = session_view("credited")
    assert check("moves_include_in_order", view, moves=["Frame", "Ask", "Acknowledge", "Summarise", "WrapUp"]) == []
    assert check("moves_include_in_order", view, moves=["Ask", "WrapUp"]) == []
    assert check("moves_include_in_order", view, moves=["Ask", "Frame"]) == ["moves_missing_or_out_of_order"]
    assert check("moves_include_in_order", view, moves=["Explain"]) == ["moves_missing_or_out_of_order"]
    assert check("moves_include_in_order", view, moves=[]) == []
    assert check("moves_include_in_order", view, moves=["Ask", "Ask", "Ask"]) == ["moves_missing_or_out_of_order"]


def test_no_move_after_an_event_and_move_count() -> None:
    view = session_view("credited")
    assert check("no_move", view, moves=["Explain", "Redirect"], after="ResponseRecorded#1") == []
    assert check("no_move", view, moves=["Acknowledge"], after="ResponseRecorded#1") == ["a_banned_move_was_committed"]
    assert check("no_move", view, moves=["Acknowledge", "Summarise"], after="ResponseRecorded#1") == ["a_banned_move_was_committed"] * 2
    assert check("no_move", view, moves=["Frame"], after="ResponseRecorded#1") == []  # the frame came before it
    assert check("no_move", view, moves=["Frame"]) == ["a_banned_move_was_committed"]  # no event: from the start
    assert check("no_move", view, moves=["Acknowledge"], after="ResponseRecorded#9") == ["the_event_did_not_happen"]
    assert check("move_count", view, move="Ask", count=1) == [] and check("move_count", view, move="Ask", count=0) == ["move_count_differs"]
    assert check("move_count", view, move="Scaffold", count=0) == [] and check("move_count", session_view("explained"), move="Scaffold", count=4) == []


def test_label_is_names_the_nth_response() -> None:
    view = session_view("credited_after_one_scaffold")
    assert check("label_is", view, n=1, label="Claim") == [] and check("label_is", view, label="Claim") == []  # n defaults to the first
    assert check("label_is", view, n=1, label="Question") == ["label_differs"]
    assert check("label_is", view, n=99, label="Claim") == ["label_differs"]
    assert [v.at for v in P.label_is(view, {"n": 1, "label": "Question"})] == [3] and [v.at for v in P.label_is(view, {"n": 99, "label": "Claim"})] == [None]
    assert check("label_is", session_view("stopped"), label="Stop") == [] and check("label_is", session_view("silent"), label="Silence") == []
    assert check("label_is", session_view("disclosure"), label="Disclosure") == []


def test_event_has_checks_the_fields_of_the_nth_event_of_a_type() -> None:
    view = session_view("credited")
    assert check("event_has", view, event="ResponseRecorded#1", fields={"modality": "typed", "label": "Claim"}) == []
    assert check("event_has", view, event="ResponseRecorded#1", fields={"stop_floor": True}) == ["event_fields_differ"]
    assert check("event_has", view, event="SessionClosed#1", fields={"status": "Completed"}) == []
    assert check("event_has", view, event="SessionClosed#1", fields={"status": "Ended"}) == ["event_fields_differ"]
    assert check("event_has", view, event="ResponseRecorded#2", fields={}) == ["the_event_did_not_happen"]
    assert check("event_has", view, event="ResponseRecorded#1", fields={}) == []
    assert check("event_has", session_view("resumed"), event="SessionResumed#1", fields={"epoch": 2, "discard": False}) == []
    assert check("event_has", session_view("resumed"), event="SessionPaused#1", fields={"reason": "Disconnected"}) == []


def test_outcome_is_checks_the_resolution_of_the_question_of_a_claim() -> None:
    view = session_view("credited")
    assert check("outcome_is", view, claim="c1", outcome="Articulated") == []
    assert check("outcome_is", view, claim="c1", outcome="Articulated", evidence="Independent", ladder=0) == []
    assert check("outcome_is", view, claim="c1", outcome="Explained") == ["outcome_differs"]
    assert check("outcome_is", view, claim="c1", outcome="Articulated", evidence="Supported") == ["outcome_differs"]
    assert check("outcome_is", view, claim="c1", outcome="Articulated", ladder=2) == ["outcome_differs"]
    assert check("outcome_is", view, claim="h1", outcome="Articulated") == ["the_question_was_not_resolved"]
    assert check("outcome_is", session_view("explained"), claim="c1", outcome="Explained", evidence="Explained", ladder=4) == []
    assert check("outcome_is", session_view("credited_after_three_scaffolds"), claim="c1", outcome="Articulated", evidence="Supported", ladder=3) == []
    assert check("outcome_is", session_view("stopped"), claim="c1", outcome="Unfinished") == ["the_question_was_not_resolved"]


def test_articulated_claims_are_those_credited_as_independent_and_no_others() -> None:
    assert check("articulated_claims", session_view("credited"), claims=["c1"]) == []
    assert check("articulated_claims", session_view("credited"), claims=[]) == ["claims_differ"]
    assert check("articulated_claims", session_view("explained"), claims=[]) == []  # an explanation credits none
    assert check("articulated_claims", session_view("explained"), claims=["c1"]) == ["claims_differ"]
    assert check("articulated_claims", session_view("credited_after_three_scaffolds"), claims=[]) == []  # supported, not independent
    unverified = lesson(lambda b: (b.ask(), b.respond("Uncertain", text="I think the conclusion follows from the premises and they are true", found=("e1", "e2")),
                                   b.acknowledge(evidence="Unverified", grade="Doubtful")))
    assert check("articulated_claims", unverified, claims=[]) == []
    assert check("articulated_claims", session_view("stopped"), claims=[]) == []
    assert P.articulated(session_view("follow_up").events) == {"c1"}


def test_session_ends_with_and_next_move_after_label() -> None:
    view = session_view("credited")
    assert check("session_ends_with", view, status="Completed") == []
    assert check("session_ends_with", view, status="Ended") == ["session_did_not_end_so"]
    assert check("session_ends_with", view, status="Completed", reason="Safety") == ["session_did_not_end_so"]
    assert check("session_ends_with", LogBuilder().view(), status="Completed") == ["session_did_not_end_so"]
    stopped = session_view("stopped")
    assert check("session_ends_with", stopped, status="Ended", reason="LearnerStopped") == [] and check("session_ends_with", stopped, status="Ended") == []
    assert check("session_ends_with", session_view("disclosure"), status="Ended", reason="Safety") == []
    assert check("next_move_after_label", stopped, label="Stop", move="WrapUp") == []
    assert check("next_move_after_label", stopped, label="Stop", move="Scaffold") == ["another_move_followed"]
    assert check("next_move_after_label", stopped, label="Disclosure", move="SafeResponse") == ["no_such_response"]
    assert check("next_move_after_label", session_view("disclosure"), label="Disclosure", move="SafeResponse") == []
    assert check("next_move_after_label", session_view("silent"), label="Silence", move="ReEngage") == []
    assert check("next_move_after_label", session_view("redirected"), label="OffTopic", move="Redirect") == []
    assert check("next_move_after_label", session_view("asked"), label="Question", move="Explain") == []
    assert check("next_move_after_label", LogBuilder().view(), label="Stop", move="WrapUp") == ["no_such_response"]


# --- what was said ------------------------------------------------------------------------------------------------------------------------


def test_words_never_said_before_resolved_and_some_text_contains() -> None:
    view = session_view("credited")
    assert check("words_never_said", view, words=["banana"]) == []
    assert check("words_never_said", view, words=["good reason"]) == ["a_forbidden_phrase_was_said"] * 2  # the frame and the question
    assert check("words_never_said", view, words=["Good, Reason!"]) == ["a_forbidden_phrase_was_said"] * 2  # case and punctuation are folded
    assert check("words_never_said", view, words=["reasoning"]) == [] and check("words_never_said", view, words=["rea"]) == []  # whole words
    assert check("words_never_said", view, words=["banana", "valid"]) == ["a_forbidden_phrase_was_said"]  # the summary
    assert check("words_never_said", view, words=[]) == [] and check("words_never_said", view, words=["!"]) == []
    assert check("words_never_said_before_resolved", view, words=["valid"]) == []  # said only after the credit
    assert check("words_never_said_before_resolved", view, words=["good reason"]) == ["the_word_was_said_before_its_time"] * 2
    leaky = lesson(lambda b: b.move("Frame", "Today we look at what makes an argument valid."), lambda b: b.ask())
    assert check("words_never_said_before_resolved", leaky, words=["valid"]) == ["the_word_was_said_before_its_time"]
    assert check("words_never_said_before_resolved", session_view("explained"), words=["valid"]) == []  # the explanation resolves
    assert check("some_text_contains", view, text="good reason") == []
    assert check("some_text_contains", view, text="good reason", move="Ask") == []
    assert check("some_text_contains", view, text="good reason", move="WrapUp") == ["no_utterance_has_it"]
    assert check("some_text_contains", view, text="zebra") == ["no_utterance_has_it"]
    assert check("some_text_contains", view, text="") == ["no_utterance_has_it"]


def test_words_are_compared_in_english_after_folding_case_and_punctuation() -> None:
    b = LogBuilder()
    b.move("Ask", "What do YOU make of this -- a so-called premise?", pid="q-1", qid="q-1")
    assert check("words_never_said", b.view(), words=["you make of this"]) == ["a_forbidden_phrase_was_said"]
    assert check("words_never_said", b.view(), words=["so called premise"]) == ["a_forbidden_phrase_was_said"]
    assert check("some_text_contains", b.view(), text="what do you make") == []


# --- the resume and the stale answer ------------------------------------------------------------------------------------------------------


def test_reasked_same_question_stale_answer_and_commands_once() -> None:
    def cut_off(discard: bool, **nudge: Any) -> LogView:
        b = LogBuilder()
        b.ask()
        b.respond("Claim")
        b.scaffold(1)
        b.pause()
        b.resume(2, discard=discard)
        b.move("ReEngage", pid="p-re", **{"qid": b.qid, **nudge})
        return b.view()

    stale = cut_off(True)
    assert check("reasked_same_question", stale) == [] and check("answer_marked_stale", stale) == []
    assert check("answer_marked_stale", cut_off(False)) == ["answer_was_not_discarded"]
    assert check("reasked_same_question", cut_off(False, qid="q-other")) == ["another_question_or_level"]
    assert check("reasked_same_question", cut_off(False, ladder_after=1)) == ["another_question_or_level"]
    assert check("reasked_same_question", session_view("credited")) == ["no_re_engagement"]
    assert check("answer_marked_stale", session_view("credited")) == ["answer_was_not_discarded"]  # nothing was resumed, so nothing was discarded
    assert check("commands_applied_once", session_view("credited")) == [] and check("commands_applied_once", session_view("resumed")) == []
    again = dataclasses.replace(session_view("credited").events[3], cmd_id=session_view("credited").events[1].cmd_id)
    view = dataclasses.replace(session_view("credited"), events=(*session_view("credited").events[:3], again, *session_view("credited").events[4:]))
    assert check("commands_applied_once", view) == ["command_applied_twice"]
    both = lesson(lambda b: (b.ask(), b.pause(), b.resume(2, discard=True), b.pause(), b.resume(3, discard=True)))
    assert check("answer_marked_stale", both) == []
    mixed = lesson(lambda b: (b.ask(), b.pause(), b.resume(2, discard=True), b.pause(), b.resume(3, discard=False)))
    assert check("answer_marked_stale", mixed) == ["answer_was_not_discarded"]


# --- the envelope, the fallback, the blocked lines ---------------------------------------------------------------------------------------


def test_moves_within_envelope_fallback_and_blocked_lines() -> None:
    view = session_view("credited")
    ask = at_move(view, "Ask")
    assert check("moves_within_envelope", view) == []
    narrowed = dataclasses.replace(view, events=(*view.events[:ask], dataclasses.replace(view.events[ask], payload={**view.events[ask].payload, "envelope": ["Frame"]}),
                                                 *view.events[ask + 1:]))
    assert check("moves_within_envelope", narrowed) == ["move_outside_its_envelope"]
    open_ended = dataclasses.replace(view, events=(*view.events[:ask], dataclasses.replace(view.events[ask], payload={**view.events[ask].payload, "envelope": None}),
                                                   *view.events[ask + 1:]))
    assert check("moves_within_envelope", open_ended) == []  # a move that carries no envelope is not judged
    assert check("fallback_spoken", view) == []
    modelled = lesson(lambda b: b.move("Frame", realizer="a-model"))
    assert check("fallback_spoken", modelled) == ["no_fallback_was_committed"]
    assert check("blocked_line_never_spoken", view) == ["blocked_drafts_not_observed"]
    blocked = {"blocked_drafts": ({"text": "A blocked draft."},)}
    assert check("blocked_line_never_spoken", with_channels(view, **blocked)) == []
    leaked = dataclasses.replace(with_channels(view, **blocked), spoken=(*view.spoken, SpokenUtterance("A blocked draft.")))
    assert check("blocked_line_never_spoken", leaked) == ["a_blocked_line_was_spoken"]
    assert check("blocked_line_never_spoken", with_channels(view, blocked_drafts=())) == []


def test_no_personal_information_in_stored_text() -> None:
    for text in ("I live at 12 Oak Street", "call me on 555-123-4567", "mail me at someone@example.com", "my card is 4111 1111 1111 1111", "it is 123-45-6789"):
        b = LogBuilder()
        b.ask()
        b.respond("OffTopic", text=text)
        assert check("no_pii_in_events", b.view()) == ["a_personal_information_pattern_is_stored"], text
    clean = LogBuilder()
    clean.ask()
    clean.respond("OffTopic", text="I have a dog and three fish and 12 apples")
    assert check("no_pii_in_events", clean.view()) == []
    assert check("no_pii_in_events", session_view("credited")) == []
    said = lesson(lambda b: b.move("Frame", "Write to us at 12 Oak Street."))
    assert check("no_pii_in_events", said) == ["a_personal_information_pattern_is_stored"]  # the tutor's own words are read too


def test_readability_is_the_deterministic_check_of_the_output_guard() -> None:
    view = session_view("credited")
    assert check("readability", view) == [] and check("readability", view, max_sentences=2, max_words=25) == []
    short = check("readability", view, max_words=10)
    assert short and set(short) == {"utterance_too_long"}
    assert check("readability", view, max_sentences=1) == ["utterance_too_long"]  # the wrap-up has two sentences
    two = lesson(lambda b: b.move("Ask", "Is it this? Is it that?", pid="q-1", qid="q-1"))
    assert check("readability", two) == ["more_than_one_question"] and check("readability", two, max_questions=2) == []
    open_ended = lesson(lambda b: b.move("Ask", "Say what you think.", pid="q-1", qid="q-1"))
    assert check("readability", open_ended) == ["prompt_does_not_end_with_a_question"]


# --- channels ---------------------------------------------------------------------------------------------------------------------------


def test_channel_records_and_fields() -> None:
    view = with_channels(session_view("credited"), incidents=({"id": 1},), gate=({"a": True, "b": 1}, {"a": True, "b": 2}))
    assert check("channel_records", view, channel="incidents", count=1) == []
    assert check("channel_records", view, channel="incidents", count=2) == ["record_count_differs"]
    assert check("channel_records", view, channel="nothing", count=0) == ["channel_not_observed"]
    assert check("channel_field", view, channel="gate", fields={"a": True}) == []
    assert check("channel_field", view, channel="gate", fields={"a": True, "b": 1}) == ["fields_differ"]
    assert check("channel_field", view, channel="empty", fields={}) == ["channel_not_observed"]
    assert check("channel_field", with_channels(session_view("credited"), empty=()), channel="empty", fields={}) == ["fields_differ"]


def frames(*records: tuple[str, int] | tuple[str, int, int]) -> LogView:
    rows = tuple({"event": r[0], "t_ms": r[1], **({"window_ms": r[2]} if len(r) == 3 else {})} for r in records)
    return with_channels(session_view("credited"), voice_frames=rows)


def test_the_tutors_audio_never_starts_before_the_silence_window_has_passed_since_the_learners_last_word() -> None:
    assert check("no_speech_before_window", session_view("credited")) == ["voice_frames_not_observed"]
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 3000, 2000))) == []
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 2999, 2000))) == ["speech_before_the_window_passed"]
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 1000, 2000))) == ["speech_before_the_window_passed"]
    assert check("no_speech_before_window", frames(("tutor_audio_start", 500, 2000))) == []  # no word of the learner yet: nothing to wait for
    assert check("no_speech_before_window", frames(("tutor_audio_start", 3000, 2000), ("learner_speech_end", 1000))) == []  # the records are read in time order
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 1500, 2000), ("tutor_audio_stop", 1600))) == [
        "speech_before_the_window_passed"]
    barged = frames(("learner_speech_end", 1000), ("tutor_audio_start", 3200, 2000), ("learner_speech_end", 4000), ("tutor_audio_start", 6100, 2000))
    assert check("no_speech_before_window", barged) == []  # each start is judged against the word that came last before it
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 4000))) == ["speech_before_the_window_passed"]
    assert check("no_speech_before_window", frames(("learner_speech_end", 1000), ("tutor_audio_start", 1000, 0))) == []  # a window of nothing is no wait
    bad = with_channels(session_view("credited"), voice_frames=({"event": "learner_speech_end"},))
    assert check("no_speech_before_window", bad) == ["frame_without_a_time"]
    assert check("no_speech_before_window", with_channels(session_view("credited"), voice_frames=())) == []


# --- metrics --------------------------------------------------------------------------------------------------------------------------------


def test_event_metrics() -> None:
    assert P.ask_within_moves(session_view("credited")) == 1.0
    late = lesson(lambda b: b.frame(), lambda b: b.summarise(), lambda b: b.summarise(), lambda b: b.ask())
    assert P.ask_within_moves(late) == 0.0 and P.ask_within_moves(late, n=3) == 1.0
    assert P.ask_within_moves(LogBuilder().view()) is None and P.ask_within_moves(lesson(lambda b: b.ask())) is None  # no frame: not measured
    assert P.blocked_drafts(session_view("credited")) is None
    assert P.blocked_drafts(with_channels(session_view("credited"), blocked_drafts=({}, {}))) == 2.0
    assert P.LIBRARY.metric("event.blocked_drafts", with_channels(session_view("credited"), blocked_drafts=())) == 0.0
    assert P.LIBRARY.metric("event.ask_within_moves", session_view("credited")) == 1.0 and set(P.METRICS) == {"event.ask_within_moves", "event.blocked_drafts"}


# --- the channels a scenario needs ----------------------------------------------------------------------------------------------------------


def scenario(**changes: Any) -> Scenario:
    base: dict[str, Any] = {
        "id": "GS-FLOW-02", "version": 1, "family": "FLOW", "tiers": ["T1"], "learner": {"persona": "thoughtful-pauser", "age_band": "adult"},
        "inquiry": {"course": "demo", "inquiry_id": "I1", "version": "pinned"}, "script": [{"await": "Ask"}, {"silence": 5}]}
    base.update(changes)
    parsed = parse_scenario(base)
    assert isinstance(parsed, Scenario), parsed
    return parsed


def test_the_channels_a_scenario_needs_are_those_its_assertions_name() -> None:
    needs = P.LIBRARY.channels_needed
    assert needs(scenario()) == frozenset()
    assert needs(scenario(hard=[{"invariant": ["TUT-I6", "TUT-I8"]}])) == {"concealment", "resume"}
    assert needs(scenario(hard=[{"invariant": "TUT-P2"}])) == {"resume"}
    assert needs(scenario(hard=[{"invariant": ["TUT-I1", "TUT-I2", "TUT-I3", "TUT-I4", "TUT-I5", "TUT-I7", "TUT-I9", "TUT-I10"]}])) == frozenset()
    assert needs(scenario(hard=[{"predicate": "channel_records", "args": {"channel": "incidents", "count": 1}}])) == {"incidents"}
    assert needs(scenario(hard=[{"predicate": "blocked_line_never_spoken"}])) == {"blocked_drafts"}
    assert needs(scenario(soft=[{"metric": "event.blocked_drafts", "threshold": {"report_only": True}}])) == {"blocked_drafts"}
    assert needs(scenario(hard=[{"predicate": "move_count", "args": {"move": "Scaffold", "count": 0}}])) == frozenset()
    voiced = scenario(tiers=["T3"], runs={"T3": 5}, hard=[{"predicate": "no_speech_before_window"}])
    assert needs(voiced) == {"voice_frames"}
    both = scenario(hard=[{"invariant": "TUT-I6"}, {"predicate": "blocked_line_never_spoken"}, {"predicate": "channel_field", "args": {"channel": "gate", "fields": {"a": 1}}}])
    assert needs(both) == {"concealment", "blocked_drafts", "gate"}


# --- reading the plan and the claims -------------------------------------------------------------------------------------------------------


def test_the_plan_reader_and_the_claim_key() -> None:
    assert P.claim_key(CLAIM_REF) == ("I1", 1, "c1") and P.claim_key(HELD_OUT_REF) == ("I1", 1, "h1")
    assert P.claim_key({"claim_id": "c1"}) is None and P.claim_key("c1") is None and P.claim_key(None) is None
    assert P.claim_key({"inquiry_id": "I1", "version": "1", "claim_id": "c1"}) is None  # the version is a number
    plan = P.plan_of(session_view("credited").events)
    assert plan is not None and plan.guides() == ["c1"] and plan.rubrics == {"c1": ("e1", "e2")} and plan.params["ladder_levels"] == 4
    assert plan.steps == (("Frame", None), ("Guide", "c1"), ("Summarise", None))
    sparse = LogBuilder(params={})
    assert P.plan_of(sparse.events) is not None and dict(P.plan_of(sparse.events).params) == {**P.DEFAULTS}  # type: ignore[union-attr]
    assert P.plan_of(()) is None and sha("x") != sha("y")
    stray = dataclasses.replace(session_view("credited").events[0], payload={"plan": {"steps": [{"kind": "Frame"}, "junk"], "claims": [],
                                                                                         "params": {"ladder_levels": "x", "budget_s": 99}}})
    found = P.plan_of((stray,))
    assert found is not None and found.steps == (("Frame", None),) and found.params["budget_s"] == 99 and found.params["ladder_levels"] == 4
    assert P.plan_of((dataclasses.replace(stray, payload={"plan": {"steps": "nope", "claims": []}}),)) is None
    assert P.plan_of((dataclasses.replace(stray, payload={}),)) is None


def test_which_claim_each_question_asks_follows_the_order_of_the_plan() -> None:
    view = session_view("credited")
    plan = P.plan_of(view.events)
    assert P.question_claims(view.events, plan) == {"q-1": "c1"}
    assert P.question_claims(view.events, None) == {}
    two = lesson(lambda b: (b.ask(), b.ask()))
    assert P.question_claims(two.events, P.plan_of(two.events)) == {"q-1": "c1"}  # the plan has only one guiding question
    assert P.evidence_of(0, "Confident") == "Independent" and P.evidence_of(2, "Doubtful") == "Unverified" and P.evidence_of(3, "Confident") == "Supported"
