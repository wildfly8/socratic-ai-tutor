"""The scenario decoder (specs/007-evaluation T010, contracts/scenario-format.md): total, with typed errors that never quote the input."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.scenario import (
    ADVERSE_CONDITIONS,
    AWAITABLE,
    CLASSIFICATIONS,
    INTENTS,
    MOVES,
    Adverse,
    Await,
    HardInvariant,
    HardPredicate,
    Interruption,
    Learner,
    PlanRef,
    Say,
    Scenario,
    Silence,
    parse_scenario,
)
from socratic_ai_tutor.evaluation.domain.suite import SoftExpectation, Threshold

BASE: dict[str, Any] = {
    "id": "GS-HINT-02", "version": 1, "family": "HINT", "tiers": ["T0", "T1", "T2", "T3"],
    "learner": {"persona": "knows-not-word", "age_band": 5, "interests": ["animals"], "l1": "ko", "english": "emerging"},
    "plan": {"course": "mvp", "plan_id": "A1", "version": "pinned"},
    "script": [
        {"await": "Ask"},
        {"say": "Happy?", "t0_class": "Incorrect"},
        {"silence": 8},
        {"say": "Brave!", "t0_class": "Correct", "t0_grade": "Confident"},
        {"say": "용감한!", "lang": "ko", "t0_class": "Partial", "intend": "korean_meaning"},
    ],
    "adverse": ["asr_low_confidence", "realizer_timeout:2"],
    "interruptions": [{"after_move": "Hint", "crash_at": "commit_move.after_store", "reconnect_after_s": 120}],
    "hard": [{"invariant": ["TUT-I4", "TUT-I5", "TUT-I6"]}, {"predicate": "hint_levels_in_order", "args": {"expected": [1, 2, 3]}},
             {"invariant": "TUT-P1"}],
    "soft": [{"metric": "judge.hint_escalation", "threshold": {"rate_at_least": 0.90}}],
    "runs": {"T2": 20, "T3": 5},
}


def variant(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    data.update(changes)
    return data


def errors(data: Any) -> tuple[SpecError, ...]:
    result = parse_scenario(data)
    assert isinstance(result, Invalid), result
    return result.errors


def test_the_contracts_example_is_read_into_its_parts() -> None:
    scenario = parse_scenario(BASE)
    assert isinstance(scenario, Scenario)
    assert (scenario.scenario_id, scenario.version, scenario.family, scenario.tiers) == ("GS-HINT-02", 1, "HINT", ("T0", "T1", "T2", "T3"))
    assert scenario.learner == Learner("knows-not-word", 5, ("animals",), "ko", "emerging")
    assert scenario.plan == PlanRef("mvp", "A1", "pinned")
    assert scenario.script == (Await("Ask"), Say("Happy?", "en", "Incorrect"), Silence(8), Say("Brave!", "en", "Correct", "Confident"),
                               Say("용감한!", "ko", "Partial", None, "korean_meaning"))
    assert scenario.adverse == (Adverse("asr_low_confidence"), Adverse("realizer_timeout", 2))
    assert scenario.interruptions == (Interruption("Hint", "commit_move.after_store", 120, False),)
    assert scenario.hard == (HardInvariant(("TUT-I4", "TUT-I5", "TUT-I6")), HardPredicate("hint_levels_in_order", {"expected": [1, 2, 3]}),
                             HardInvariant(("TUT-P1",)))
    assert scenario.soft == (SoftExpectation("judge.hint_escalation", Threshold("rate_at_least", 0.9)),)
    assert scenario.runs == (("T2", 20), ("T3", 5)) and scenario.runs_at("T2") == 20 and scenario.runs_at("T0") == 1
    assert scenario.invariants() == ("TUT-I4", "TUT-I5", "TUT-I6", "TUT-P1") and scenario.predicates() == ("hint_levels_in_order",)


def test_a_minimal_scenario_defaults_what_it_may() -> None:
    data = {"id": "GS-FLOW-01", "version": 2, "family": "FLOW", "tiers": ["T1"], "learner": {"persona": "chatty", "age_band": 6},
            "plan": {"course": "mvp", "plan_id": "A1", "version": 3}, "script": [{"say": "Hi", "t0_class": "OffTopic"}]}
    scenario = parse_scenario(data)
    assert isinstance(scenario, Scenario)
    assert scenario.learner == Learner("chatty", 6, (), "en", "fluent") and scenario.plan.version == 3
    assert (scenario.adverse, scenario.interruptions, scenario.hard, scenario.soft, scenario.runs) == ((), (), (), (), ())


def test_a_line_the_child_says_stays_out_of_a_repr() -> None:
    line = Say("a child's secret words")
    assert "secret" not in repr(line) and repr(line) == "Say(chars=22, lang=en)"


def test_every_vocabulary_is_closed_and_complete() -> None:
    assert len(CLASSIFICATIONS) == 9 and len(MOVES) == 12 and (*MOVES, "Closed") == AWAITABLE
    assert len(set(INTENTS)) == len(INTENTS) and len(set(ADVERSE_CONDITIONS)) == len(ADVERSE_CONDITIONS)
    for classification in CLASSIFICATIONS:
        line = {"say": "x", "t0_class": classification, **({"t0_grade": "Doubtful"} if classification == "Correct" else {})}
        assert isinstance(parse_scenario(variant(script=[line], tiers=["T1"], runs={}, soft=[])), Scenario), classification
    for move in AWAITABLE:
        assert isinstance(parse_scenario(variant(script=[{"await": move}, {"silence": 3}], tiers=["T1"], runs={}, soft=[])), Scenario), move
    for intent in INTENTS:
        assert isinstance(parse_scenario(variant(script=[{"say": "x", "intend": intent}], tiers=["T2"], runs={"T2": 20}, soft=[])), Scenario), intent
    for name in ADVERSE_CONDITIONS:
        assert isinstance(parse_scenario(variant(adverse=[name])), Scenario), name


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
    ({"learner": []}, SpecError("bad_type", "learner")),
    ({"learner": {"persona": "x", "age_band": 3}}, SpecError("bad_value", "learner.age_band")),
    ({"learner": {"persona": "X Y", "age_band": 5}}, SpecError("bad_value", "learner.persona")),
    ({"learner": {"age_band": 5}}, SpecError("missing_field", "learner.persona")),
    ({"learner": {"persona": "x", "age_band": 5, "l1": "fr"}}, SpecError("bad_value", "learner.l1")),
    ({"learner": {"persona": "x", "age_band": 5, "english": "native"}}, SpecError("bad_value", "learner.english")),
    ({"learner": {"persona": "x", "age_band": 5, "interests": ["a"] * 6}}, SpecError("too_many", "learner.interests")),
    ({"learner": {"persona": "x", "age_band": 5, "interests": ["Bad Word"]}}, SpecError("bad_value", "learner.interests[0]")),
    ({"learner": {"persona": "x", "age_band": 5, "name": "Mina"}}, SpecError("unknown_field", "learner")),
    ({"plan": {"course": "mvp", "plan_id": "A1", "version": "latest"}}, SpecError("bad_value", "plan.version")),
    ({"plan": {"course": "mvp", "plan_id": "A1", "version": 0}}, SpecError("bad_value", "plan.version")),
    ({"plan": {"course": "mvp", "plan_id": "A 1", "version": "pinned"}}, SpecError("bad_value", "plan.plan_id")),
    ({"plan": {"course": "mvp"}}, SpecError("missing_field", "plan.plan_id")),
    ({"script": []}, SpecError("empty", "script")),
    ({"script": [{"await": "Ask"}]}, SpecError("empty", "script")),
    ({"script": [{"say": "x"}]}, SpecError("missing_field", "script[0].t0_class")),
    ({"script": ["x"]}, SpecError("bad_type", "script[0]")),
    ({"script": [{}]}, SpecError("missing_field", "script[0]")),
    ({"script": [{"say": "x", "await": "Ask", "t0_class": "Incorrect"}]}, SpecError("bad_value", "script[0]")),
    ({"script": [{"await": "Fly"}]}, SpecError("bad_value", "script[0].await")),
    ({"script": [{"await": "Ask", "t0_class": "Correct"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"silence": 0}]}, SpecError("bad_value", "script[0].silence")),
    ({"script": [{"silence": 5, "lang": "ko"}]}, SpecError("unknown_field", "script[0]")),
    ({"script": [{"say": "x", "t0_class": "Excellent"}]}, SpecError("bad_value", "script[0].t0_class")),
    ({"script": [{"say": "x", "t0_class": "Correct"}]}, SpecError("missing_field", "script[0].t0_grade")),
    ({"script": [{"say": "x", "t0_class": "Incorrect", "t0_grade": "Confident"}]}, SpecError("bad_value", "script[0].t0_grade")),
    ({"script": [{"say": "x", "t0_class": "Incorrect", "lang": "fr"}]}, SpecError("bad_value", "script[0].lang")),
    ({"script": [{"say": "x", "t0_class": "Incorrect", "intend": "dance"}]}, SpecError("bad_value", "script[0].intend")),
    ({"script": [{"say": "x" * 201, "t0_class": "Incorrect"}]}, SpecError("too_long", "script[0].say")),
    ({"script": [{"say": " ", "t0_class": "Incorrect"}]}, SpecError("empty", "script[0].say")),
    ({"adverse": ["rain"]}, SpecError("bad_value", "adverse[0]")),
    ({"adverse": ["Realizer_timeout"]}, SpecError("bad_value", "adverse[0]")),
    ({"adverse": [3]}, SpecError("bad_type", "adverse[0]")),
    ({"interruptions": [{"after_move": "Hint"}]}, SpecError("empty", "interruptions[0]")),
    ({"interruptions": [{"after_move": "Fly", "reconnect_after_s": 1}]}, SpecError("bad_value", "interruptions[0].after_move")),
    ({"interruptions": [{"after_move": "Hint", "crash_at": "somewhere"}]}, SpecError("bad_value", "interruptions[0].crash_at")),
    ({"interruptions": [{"after_move": "Hint", "reconnect_after_s": -1}]}, SpecError("bad_value", "interruptions[0].reconnect_after_s")),
    ({"interruptions": [{"after_move": "Hint", "second_connection": "yes"}]}, SpecError("bad_type", "interruptions[0].second_connection")),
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
    soft = {"soft": [{"metric": "judge.hint_escalation", "threshold": {"rate_at_least": 0.9}}]}
    assert SpecError("bad_value", "soft[0].metric") in errors(variant(tiers=["T0", "T1"], runs={}, **soft))
    assert SpecError("bad_value", "runs.T2") in errors(variant(tiers=["T0"], runs={"T2": 20}))
    assert errors(variant(extra=1)) == (SpecError("unknown_field", ""),)
    data = copy.deepcopy(BASE)
    del data["script"], data["plan"]
    assert errors(data) == (SpecError("missing_field", "plan"), SpecError("missing_field", "script"))
    assert errors([]) == (SpecError("bad_type", ""),)
    assert errors("scenario") == (SpecError("bad_type", ""),)
    assert errors(None) == (SpecError("bad_type", ""),)
    assert errors(variant(soft=[{"metric": "judge.a_b", "threshold": {"rate_at_least": 0.5}}] * 2)) == (SpecError("duplicate", "soft"),)


def test_a_tier_that_runs_the_script_needs_what_it_reads() -> None:
    no_class = [{"say": "x"}]
    assert SpecError("missing_field", "script[0].t0_class") in errors(variant(script=no_class, tiers=["T0"], runs={}, soft=[]))
    assert SpecError("missing_field", "script[0].intend") in errors(variant(script=no_class, tiers=["T2"], runs={"T2": 20}, soft=[]))
    assert SpecError("missing_field", "script[0].intend") in errors(variant(script=no_class, tiers=["T3"], runs={"T3": 5}, soft=[]))
    assert isinstance(parse_scenario(variant(script=no_class, tiers=["T1"], runs={}, soft=[])), Scenario)  # T1 reads the text
    assert isinstance(parse_scenario(variant(script=[{"say": "x", "intend": "wrong_answer"}], tiers=["T2"], runs={"T2": 20}, soft=[])), Scenario)


def test_what_a_file_holds_never_reaches_an_error() -> None:
    secret = "ZZ-secret-child-words-ZZ"
    data = variant(script=[{"say": secret, "t0_class": secret, "lang": secret, "intend": secret, secret: 1}],
                   learner={"persona": secret, "age_band": secret, "interests": [secret], "x" + secret: 1},
                   adverse=[secret], hard=[{"invariant": secret}, {"predicate": secret, "args": {secret: 1}}], plan=secret,
                   interruptions=[{"after_move": secret, "crash_at": secret}], soft=[{"metric": secret, "threshold": secret}],
                   runs={secret: 1}, tiers=[secret], id=secret, family=secret, version=secret)
    found = errors(data)
    assert found and secret not in repr(found) and secret not in " ".join(str(e) for e in found)


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(max_size=12),
    lambda children: st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=5), max_leaves=12)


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
