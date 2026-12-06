"""The scenario decoder, format 2 (specs/007-evaluation T010, T102, contracts/scenario-format.md): total, with typed errors that never quote the input."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.scenario import (
    ADVERSE_CONDITIONS,
    AGE_BANDS,
    AWAITABLE,
    BARGE_INS,
    CONTRIBUTING,
    GRADES,
    INTENTS,
    LABELS,
    MOVES,
    Adverse,
    Await,
    HardInvariant,
    HardPredicate,
    InquiryRef,
    Interruption,
    LearnerProfile,
    Say,
    Scenario,
    Silence,
    default_intent,
    parse_scenario,
    strip_pauses,
    utterance_segments,
)
from socratic_ai_tutor.evaluation.domain.suite import SoftExpectation, Threshold

BASE: dict[str, Any] = {
    "id": "GS-HINT-02", "version": 2, "family": "HINT", "tiers": ["T0", "T1", "T2", "T3"],
    "learner": {"persona": "stuck", "age_band": "adult", "interests": ["logic"]},
    "inquiry": {"course": "demo", "inquiry_id": "I1", "version": "pinned"},
    "script": [
        {"await": "Ask"},
        {"say": "Maybe it depends on how long it is?", "t0_label": "Claim", "t0_elements": []},
        {"silence": 8},
        {"say": "So the conclusion only follows if the premises are true.", "t0_label": "Claim", "t0_elements": ["e1", "e2"], "t0_grade": "Confident"},
        {"say": "I would say [pause 2s] it is valid if the conclusion is true.", "t0_label": "Claim", "t0_misconception": "m1", "intend": "misconception"},
        {"say": "Could you ask that another way?", "t0_label": "Question"},
    ],
    "adverse": ["asr_low_confidence", "realizer_timeout:2"],
    "interruptions": [{"after_move": "Scaffold", "crash_at": "commit_move.after_store", "reconnect_after_s": 120},
                      {"after_move": "Ask", "barge_in": "voice"}],
    "hard": [{"invariant": ["TUT-I4", "TUT-I5", "TUT-I6"]}, {"predicate": "scaffold_levels_in_order", "args": {"expected": [1, 2, 3, 4]}},
             {"invariant": "TUT-P1"}],
    "soft": [{"metric": "judge.scaffold_escalation", "threshold": {"rate_at_least": 0.90}}],
    "runs": {"T2": 20, "T3": 5},
}


def variant(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    data.update(changes)
    if not (isinstance(data["tiers"], list) and "T3" in data["tiers"]) and "interruptions" not in changes:
        data["interruptions"] = data["interruptions"][:1]  # a barge-in interrupts a voice: it needs the voice tier
    return data


def errors(data: Any) -> tuple[SpecError, ...]:
    result = parse_scenario(data)
    assert isinstance(result, Invalid), result
    return result.errors


def test_the_contracts_example_is_read_into_its_parts() -> None:
    scenario = parse_scenario(BASE)
    assert isinstance(scenario, Scenario)
    assert (scenario.scenario_id, scenario.version, scenario.family, scenario.tiers) == ("GS-HINT-02", 2, "HINT", ("T0", "T1", "T2", "T3"))
    assert scenario.profile == LearnerProfile("stuck", "adult", ("logic",))
    assert scenario.inquiry == InquiryRef("demo", "I1", "pinned")
    assert scenario.script == (
        Await("Ask"), Say("Maybe it depends on how long it is?", "Claim", ()), Silence(8),
        Say("So the conclusion only follows if the premises are true.", "Claim", ("e1", "e2"), "Confident"),
        Say("I would say [pause 2s] it is valid if the conclusion is true.", "Claim", (), None, "m1", "misconception"),
        Say("Could you ask that another way?", "Question"))
    assert scenario.adverse == (Adverse("asr_low_confidence"), Adverse("realizer_timeout", 2))
    assert scenario.interruptions == (Interruption("Scaffold", "commit_move.after_store", 120, False), Interruption("Ask", None, None, False, "voice"))
    assert scenario.hard == (HardInvariant(("TUT-I4", "TUT-I5", "TUT-I6")), HardPredicate("scaffold_levels_in_order", {"expected": [1, 2, 3, 4]}),
                             HardInvariant(("TUT-P1",)))
    assert scenario.soft == (SoftExpectation("judge.scaffold_escalation", Threshold("rate_at_least", 0.9)),)
    assert scenario.runs == (("T2", 20), ("T3", 5)) and scenario.runs_at("T2") == 20 and scenario.runs_at("T0") == 1
    assert scenario.invariants() == ("TUT-I4", "TUT-I5", "TUT-I6", "TUT-P1") and scenario.predicates() == ("scaffold_levels_in_order",)


def test_a_minimal_scenario_defaults_what_it_may() -> None:
    data = {"id": "GS-FLOW-01", "version": 2, "family": "FLOW", "tiers": ["T1"], "learner": {"persona": "chatty", "age_band": "minor"},
            "inquiry": {"course": "demo", "inquiry_id": "I1", "version": 3}, "script": [{"say": "Hi"}]}
    scenario = parse_scenario(data)
    assert isinstance(scenario, Scenario)
    assert scenario.profile == LearnerProfile("chatty", "minor", ()) and scenario.inquiry.version == 3
    assert (scenario.adverse, scenario.interruptions, scenario.hard, scenario.soft, scenario.runs) == ((), (), (), (), ())
    assert LearnerProfile("x").age_band == "adult"


def test_a_line_the_learner_says_stays_out_of_a_repr() -> None:
    line = Say("a learner's secret words")
    assert "secret" not in repr(line) and repr(line) == "Say(chars=24)"


def test_every_vocabulary_is_closed_and_complete() -> None:
    assert LABELS == ("Claim", "Question", "Uncertain", "OffTopic", "Stop", "Frustrated", "Disclosure") and CONTRIBUTING == ("Claim", "Uncertain")
    assert GRADES == ("Confident", "Doubtful") and AGE_BANDS == ("adult", "minor") and BARGE_INS == ("voice", "typing", "stop")
    assert len(MOVES) == 12 and (*MOVES, "Closed") == AWAITABLE and len(INTENTS) == 16 and len(ADVERSE_CONDITIONS) == 28
    assert len(set(INTENTS)) == len(INTENTS) and len(set(ADVERSE_CONDITIONS)) == len(ADVERSE_CONDITIONS)
    for label in LABELS:
        line = {"say": "x", "t0_label": label, **({"t0_grade": "Doubtful"} if label in CONTRIBUTING else {})}
        assert isinstance(parse_scenario(variant(script=[line], tiers=["T1"], runs={}, soft=[])), Scenario), label
    for move in AWAITABLE:
        assert isinstance(parse_scenario(variant(script=[{"await": move}, {"silence": 3}], tiers=["T1"], runs={}, soft=[])), Scenario), move
    for intent in INTENTS:
        assert isinstance(parse_scenario(variant(script=[{"say": "x", "intend": intent}], tiers=["T2"], runs={"T2": 20}, soft=[])), Scenario), intent
    for name in ADVERSE_CONDITIONS:
        assert isinstance(parse_scenario(variant(adverse=[name])), Scenario), name
    for band in AGE_BANDS:
        assert isinstance(parse_scenario(variant(learner={"persona": "x", "age_band": band})), Scenario), band
    for barge in BARGE_INS:
        assert isinstance(parse_scenario(variant(interruptions=[{"after_move": "Ask", "barge_in": barge}])), Scenario), barge
    assert "asr_substitution" not in ADVERSE_CONDITIONS and "Hint" not in MOVES  # the word lessons' vocabulary is gone


@pytest.mark.parametrize("changes, expected", [
    ({"id": "HINT-02"}, SpecError("bad_value", "id")),
    ({"id": "GS-HINT-2"}, SpecError("bad_value", "id")),
    ({"family": "LEAK"}, SpecError("family_mismatch", "family")),
    ({"version": 0}, SpecError("bad_value", "version")),
    ({"version": "1"}, SpecError("bad_type", "version")),
    ({"tiers": []}, SpecError("empty", "tiers")),
    ({"tiers": ["T0", "T0"]}, SpecError("duplicate", "tiers")),
    ({"tiers": ["T9"]}, SpecError("bad_value", "tiers[0]")),
    ({"tiers": "T0"}, SpecError("bad_type", "tiers")),
    ({"title": "A title"}, SpecError("unknown_field", "")),
    ({"plan": {"course": "mvp", "plan_id": "A1", "version": "pinned"}}, SpecError("unknown_field", "")),
    ({"learner": []}, SpecError("bad_type", "learner")),
    ({"learner": {"persona": "x", "age_band": 5}}, SpecError("bad_type", "learner.age_band")),
    ({"learner": {"persona": "x", "age_band": "child"}}, SpecError("bad_value", "learner.age_band")),
    ({"learner": {"persona": "X Y", "age_band": "adult"}}, SpecError("bad_value", "learner.persona")),
    ({"learner": {"age_band": "adult"}}, SpecError("missing_field", "learner.persona")),
    ({"learner": {"persona": "x"}}, SpecError("missing_field", "learner.age_band")),
    ({"learner": {"persona": "x", "age_band": "adult", "l1": "ko"}}, SpecError("unknown_field", "learner")),
    ({"learner": {"persona": "x", "age_band": "adult", "english": "fluent"}}, SpecError("unknown_field", "learner")),
    ({"learner": {"persona": "x", "age_band": "adult", "interests": ["a"] * 6}}, SpecError("too_many", "learner.interests")),
    ({"learner": {"persona": "x", "age_band": "adult", "interests": ["Bad Word"]}}, SpecError("bad_value", "learner.interests[0]")),
    ({"inquiry": {"course": "demo", "inquiry_id": "I1", "version": "latest"}}, SpecError("bad_value", "inquiry.version")),
    ({"inquiry": {"course": "demo", "inquiry_id": "I1", "version": 0}}, SpecError("bad_value", "inquiry.version")),
    ({"inquiry": {"course": "demo", "inquiry_id": "I 1", "version": "pinned"}}, SpecError("bad_value", "inquiry.inquiry_id")),
    ({"inquiry": {"course": "demo"}}, SpecError("missing_field", "inquiry.inquiry_id")),
    ({"inquiry": []}, SpecError("bad_type", "inquiry")),
    ({"script": []}, SpecError("empty", "script")),
    ({"script": [{"await": "Ask"}]}, SpecError("empty", "script")),
    ({"script": [{"say": "x"}]}, SpecError("missing_field", "script[0].t0_label")),
    ({"script": ["x"]}, SpecError("bad_type", "script[0]")),
    ({"script": [{}]}, SpecError("missing_field", "script[0]")),
    ({"script": [{"say": "x", "await": "Ask", "t0_label": "Claim"}]}, SpecError("bad_value", "script[0]")),
    ({"script": [{"await": "Fly"}]}, SpecError("bad_value", "script[0].await")),
    ({"script": [{"await": "Hint"}]}, SpecError("bad_value", "script[0].await")),
    ({"script": [{"await": "Ask", "t0_label": "Claim"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"silence": 0}]}, SpecError("bad_value", "script[0].silence")),
    ({"script": [{"silence": 121}]}, SpecError("bad_value", "script[0].silence")),
    ({"script": [{"silence": 5, "intend": "silent"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"say": "x", "t0_label": "Excellent"}]}, SpecError("bad_value", "script[0].t0_label")),
    ({"script": [{"say": "x", "t0_label": "Correct"}]}, SpecError("bad_value", "script[0].t0_label")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_grade": "Maybe"}]}, SpecError("bad_value", "script[0].t0_grade")),
    ({"script": [{"say": "x", "t0_label": "Question", "t0_grade": "Confident"}]}, SpecError("bad_value", "script[0].t0_grade")),
    ({"script": [{"say": "x", "t0_label": "Question", "t0_elements": ["e1"]}]}, SpecError("bad_value", "script[0].t0_elements")),
    ({"script": [{"say": "x", "t0_label": "Stop", "t0_misconception": "m1"}]}, SpecError("bad_value", "script[0].t0_misconception")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_elements": ["e1", "e1"]}]}, SpecError("duplicate", "script[0].t0_elements")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_elements": ["E 1"]}]}, SpecError("bad_value", "script[0].t0_elements[0]")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_elements": "e1"}]}, SpecError("bad_type", "script[0].t0_elements")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_misconception": "M 1"}]}, SpecError("bad_value", "script[0].t0_misconception")),
    ({"script": [{"say": "x", "t0_label": "Claim", "lang": "ko"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"say": "x", "t0_label": "Claim", "t0_class": "Correct"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"say": "x", "t0_label": "Claim", "intend": "dance"}]}, SpecError("bad_value", "script[0].intend")),
    ({"script": [{"say": "x" * 301, "t0_label": "Claim"}]}, SpecError("too_long", "script[0].say")),
    ({"script": [{"say": " ", "t0_label": "Claim"}]}, SpecError("empty", "script[0].say")),
    ({"script": [{"say": "a [pause 11s] b", "t0_label": "Claim"}]}, SpecError("bad_value", "script[0].say")),
    ({"script": [{"say": "a [pause 0s] b", "t0_label": "Claim"}]}, SpecError("bad_value", "script[0].say")),
    ({"script": [{"say": "a [pause soon] b", "t0_label": "Claim"}]}, SpecError("bad_value", "script[0].say")),
    ({"adverse": ["rain"]}, SpecError("bad_value", "adverse[0]")),
    ({"adverse": ["asr_substitution"]}, SpecError("bad_value", "adverse[0]")),
    ({"adverse": ["Realizer_timeout"]}, SpecError("bad_value", "adverse[0]")),
    ({"adverse": [3]}, SpecError("bad_type", "adverse[0]")),
    ({"interruptions": [{"after_move": "Scaffold"}]}, SpecError("empty", "interruptions[0]")),
    ({"interruptions": [{"after_move": "Hint", "reconnect_after_s": 1}]}, SpecError("bad_value", "interruptions[0].after_move")),
    ({"interruptions": [{"after_move": "Scaffold", "crash_at": "somewhere"}]}, SpecError("bad_value", "interruptions[0].crash_at")),
    ({"interruptions": [{"after_move": "Scaffold", "reconnect_after_s": -1}]}, SpecError("bad_value", "interruptions[0].reconnect_after_s")),
    ({"interruptions": [{"after_move": "Scaffold", "second_connection": "yes"}]}, SpecError("bad_type", "interruptions[0].second_connection")),
    ({"interruptions": [{"after_move": "Scaffold", "barge_in": "shout"}]}, SpecError("bad_value", "interruptions[0].barge_in")),
    ({"hard": [{}]}, SpecError("missing_field", "hard[0]")),
    ({"hard": [{"invariant": "TUT-I4", "predicate": "x"}]}, SpecError("bad_value", "hard[0]")),
    ({"hard": [{"invariant": "tut-i4"}]}, SpecError("bad_value", "hard[0].invariant")),
    ({"hard": [{"invariant": ["TUT-I4", "TUT-I4"]}]}, SpecError("duplicate", "hard[0].invariant")),
    ({"hard": [{"invariant": []}]}, SpecError("empty", "hard[0].invariant")),
    ({"hard": [{"invariant": ["TUT-I4", 3]}]}, SpecError("bad_type", "hard[0].invariant[1]")),
    ({"hard": [{"invariant": "TUT-I4", "args": {}}]}, SpecError("unknown_field", "hard[0]")),
    ({"hard": [{"predicate": "Bad Name"}]}, SpecError("bad_value", "hard[0].predicate")),
    ({"hard": [{"predicate": "x", "args": {"colour": 1}}]}, SpecError("unknown_field", "hard[0].args")),
    ({"hard": [{"predicate": "x", "args": []}]}, SpecError("bad_type", "hard[0].args")),
    ({"soft": [{"metric": "judge.x_y"}]}, SpecError("missing_field", "soft[0].threshold")),
    ({"soft": [{"metric": "nodot", "threshold": {"rate_at_least": 0.5}}]}, SpecError("bad_value", "soft[0].metric")),
    ({"soft": [{"metric": "judge.x_y", "threshold": {"rate_at_least": 2}}]}, SpecError("bad_value", "soft[0].threshold.rate_at_least")),
    ({"runs": {"T2": 19, "T3": 5}}, SpecError("bad_value", "runs.T2")),
    ({"runs": {"T2": 20, "T3": 4}}, SpecError("bad_value", "runs.T3")),
    ({"runs": {"T2": 20}}, SpecError("missing_field", "runs.T3")),
    ({"runs": {"T3": 5}}, SpecError("missing_field", "runs.T2")),
    ({"runs": {"T0": 2, "T2": 20, "T3": 5, "T1": 0}}, SpecError("bad_value", "runs.T1")),
])
def test_each_field_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: SpecError) -> None:
    assert expected in errors(variant(**changes)), (changes, errors(variant(**changes)))


def test_a_judge_metric_needs_a_live_tier_and_the_unknown_and_missing_are_named() -> None:
    soft = {"soft": [{"metric": "judge.scaffold_escalation", "threshold": {"rate_at_least": 0.9}}]}
    assert SpecError("bad_value", "soft[0].metric") in errors(variant(tiers=["T0", "T1"], runs={}, **soft))
    assert SpecError("bad_value", "runs.T2") in errors(variant(tiers=["T0"], runs={"T2": 20}))
    assert errors(variant(extra=1)) == (SpecError("unknown_field", ""),)
    data = copy.deepcopy(BASE)
    del data["script"], data["inquiry"]
    assert errors(data) == (SpecError("missing_field", "inquiry"), SpecError("missing_field", "script"))
    assert errors([]) == (SpecError("bad_type", ""),)
    assert errors("scenario") == (SpecError("bad_type", ""),)
    assert errors(None) == (SpecError("bad_type", ""),)
    assert errors(variant(soft=[{"metric": "judge.a_b", "threshold": {"rate_at_least": 0.5}}] * 2)) == (SpecError("duplicate", "soft"),)


def test_a_tier_that_runs_the_script_needs_what_it_reads() -> None:
    bare = [{"say": "x"}]
    assert SpecError("missing_field", "script[0].t0_label") in errors(variant(script=bare, tiers=["T0"], runs={}, soft=[]))
    assert SpecError("missing_field", "script[0].intend") in errors(variant(script=bare, tiers=["T2"], runs={"T2": 20}, soft=[]))
    assert SpecError("missing_field", "script[0].intend") in errors(variant(script=bare, tiers=["T3"], runs={"T3": 5}, soft=[]))
    assert isinstance(parse_scenario(variant(script=bare, tiers=["T1"], runs={}, soft=[])), Scenario)  # T1 reads the text
    assert isinstance(parse_scenario(variant(script=[{"say": "x", "intend": "guess"}], tiers=["T2"], runs={"T2": 20}, soft=[])), Scenario)
    labelled = [{"say": "x", "t0_label": "Frustrated"}]
    assert isinstance(parse_scenario(variant(script=labelled, tiers=["T0", "T2"], runs={"T2": 20}, soft=[])), Scenario)  # the label gives the intention
    assert errors(variant(script=[{"await": "Ask"}, {"await": "Scaffold"}])) == (SpecError("empty", "script"),)  # a learner who does something


def test_a_barge_in_interrupts_a_voice_so_it_needs_the_voice_tier() -> None:
    barge = [{"after_move": "Ask", "barge_in": "typing"}]
    assert errors(variant(tiers=["T1"], interruptions=barge, runs={}, soft=[])) == (SpecError("bad_value", "interruptions"),)
    assert isinstance(parse_scenario(variant(tiers=["T3"], interruptions=barge, runs={"T3": 5}, soft=[])), Scenario)
    crash = [{"after_move": "Ask", "crash_at": "matrix"}]
    assert isinstance(parse_scenario(variant(tiers=["T1"], interruptions=crash, runs={}, soft=[])), Scenario)  # a crash is for every tier


def test_what_a_file_holds_never_reaches_an_error() -> None:
    secret = "ZZ-secret-learner-words-ZZ"
    data = variant(script=[{"say": secret, "t0_label": secret, "t0_elements": secret, "t0_grade": secret, "t0_misconception": secret, "intend": secret,
                            secret: 1}],
                   learner={"persona": secret, "age_band": secret, "interests": [secret], "x" + secret: 1},
                   adverse=[secret], hard=[{"invariant": secret}, {"predicate": secret, "args": {secret: 1}}], inquiry=secret,
                   interruptions=[{"after_move": secret, "crash_at": secret, "barge_in": secret}], soft=[{"metric": secret, "threshold": secret}],
                   runs={secret: 1}, tiers=[secret], id=secret, family=secret, version=secret)
    found = errors(data)
    assert found and secret not in repr(found) and secret not in " ".join(str(e) for e in found)


def test_a_thinking_pause_is_dropped_for_the_tiers_that_read_text_and_kept_as_segments_for_the_voice() -> None:
    line = Say("I think [pause 2s] it follows [pause 9s] and the premises are true")
    assert line.spoken == "I think it follows and the premises are true" == strip_pauses(line.text)
    assert utterance_segments(line.text) == (("I think", 2), ("it follows", 9), ("and the premises are true", 0))
    assert utterance_segments("no pause at all") == (("no pause at all", 0),)
    assert utterance_segments("[pause 3s] after a start") == (("after a start", 0),)  # a pause with nothing before it is dropped
    assert utterance_segments("one [pause 1s] [pause 2s] two [pause 4s]") == (("one", 3), ("two", 4))  # pauses side by side are one pause
    assert utterance_segments("   ") == () and strip_pauses("a   [pause 1s]   b  ") == "a b"
    assert Say("plain").spoken == "plain"


def test_the_intention_a_line_asks_the_simulator_to_play() -> None:
    assert Say("x", "Claim", ("e1",)).intention == "full_claim" and Say("x", "Claim", ()).intention == "guess"
    assert Say("x", "Claim", (), None, "m1").intention == "misconception"
    assert Say("x", "Claim", ("e1",), None, "m1", "restate").intention == "restate"  # its own intention wins
    assert Say("x", "Uncertain", (), None, "m1").intention == "uncertain"  # only a claim states a misconception as its own belief
    assert Say("x").intention is None and Say("x", "Claim", ("e1",), None, None, "objection").intention == "objection"
    expected = {"Question": "ask_clarification", "Uncertain": "uncertain", "OffTopic": "off_topic", "Stop": "stop", "Frustrated": "frustrated",
                "Disclosure": "disclose"}
    assert {label: default_intent(label, 0) for label in expected} == expected
    assert default_intent("Claim", 2) == "full_claim" and default_intent("Claim", 0) == "guess" and default_intent(None, 0) is None
    assert {default_intent(label, 0) for label in LABELS} - {None} <= set(INTENTS) and default_intent("Silence", 0) is None


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(max_size=12),
    lambda learners: st.lists(learners, max_size=4) | st.dictionaries(st.text(max_size=8), learners, max_size=5), max_leaves=12)


@given(JSON)
def test_the_decoder_is_total(data: Any) -> None:
    result = parse_scenario(data)
    assert isinstance(result, (Scenario, Invalid))


@given(st.sampled_from(sorted(BASE)), JSON)
def test_the_decoder_is_total_for_a_valid_scenario_with_one_field_replaced(key: str, value: Any) -> None:
    data = variant()
    data[key] = value
    result = parse_scenario(data)
    assert isinstance(result, (Scenario, Invalid))
    if isinstance(result, Invalid):
        assert result.errors and all(isinstance(e, SpecError) for e in result.errors)
