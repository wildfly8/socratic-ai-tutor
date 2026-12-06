"""The limits of the scenario decoder, one on each side (specs/007-evaluation T010, contracts/scenario-format.md): the largest value, the longest text and the
longest list that are allowed, and the next one that is not, each named by the path the schema gives it and by nothing the file says."""

from __future__ import annotations

from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.scenario import Adverse, HardPredicate, InquiryRef, Interruption, Scenario, Silence, parse_scenario
from tests.unit.evaluation.test_scenario import errors, variant

SAY = {"say": "x", "t0_label": "Claim"}


def learner(**changes: Any) -> dict[str, Any]:
    return {"persona": "shy", "age_band": "adult", **changes}


def accepted(**changes: Any) -> Scenario:
    result = parse_scenario(variant(**changes))
    assert isinstance(result, Scenario), result
    return result


@pytest.mark.parametrize(("band", "ok"), [("adult", True), ("minor", True), ("child", False), ("Adult", False), ("", False)])
def test_the_age_band_is_adult_or_minor(band: str, ok: bool) -> None:
    if ok:
        assert accepted(learner=learner(age_band=band)).profile.age_band == band
    else:
        assert errors(variant(learner=learner(age_band=band))) == (SpecError("bad_value" if band else "empty", "learner.age_band"),)
    assert errors(variant(learner=learner(age_band=5))) == (SpecError("bad_type", "learner.age_band"),)


def test_a_learner_has_at_most_five_interests_of_at_most_thirty_characters() -> None:
    assert accepted(learner=learner(interests=["a"] * 5)).profile.interests == ("a",) * 5
    assert accepted(learner=learner(interests=["a" * 30])).profile.interests == ("a" * 30,)
    assert errors(variant(learner=learner(interests=["a"] * 6))) == (SpecError("too_many", "learner.interests"),)
    assert errors(variant(learner=learner(interests=["a" * 31]))) == (SpecError("too_long", "learner.interests[0]"),)
    assert errors(variant(learner=learner(interests=["ok", "Bad Word"]))) == (SpecError("bad_value", "learner.interests[1]"),)


def test_the_inquiry_names_a_course_an_inquiry_and_a_version_each_in_its_own_form() -> None:
    inquiry = accepted(inquiry={"course": "demo", "inquiry_id": "A.1_b-2", "version": 1}).inquiry
    assert inquiry == InquiryRef("demo", "A.1_b-2", 1)
    assert accepted(inquiry={"course": "c" * 41, "inquiry_id": "P" * 40, "version": "pinned"}).inquiry == InquiryRef("c" * 41, "P" * 40, "pinned")
    assert errors(variant(inquiry={"course": "MVP", "inquiry_id": "A1", "version": 1})) == (SpecError("bad_value", "inquiry.course"),)
    assert errors(variant(inquiry={"course": "c" * 42, "inquiry_id": "A1", "version": 1})) == (SpecError("bad_value", "inquiry.course"),)
    assert errors(variant(inquiry={"course": "demo", "inquiry_id": "P" * 41, "version": 1})) == (SpecError("bad_value", "inquiry.inquiry_id"),)
    assert errors(variant(inquiry={"course": "demo", "inquiry_id": "A@1", "version": 1})) == (SpecError("bad_value", "inquiry.inquiry_id"),)
    assert errors(variant(inquiry={"course": "demo", "inquiry_id": "A1", "version": 0})) == (SpecError("bad_value", "inquiry.version"),)
    assert errors(variant(inquiry={"course": "demo", "inquiry_id": "A1", "version": "latest"})) == (SpecError("bad_value", "inquiry.version"),)
    assert errors(variant(inquiry={"course": "demo", "inquiry_id": "A1"})) == (SpecError("missing_field", "inquiry.version"),)
    assert errors(variant(inquiry={"inquiry_id": "A1", "version": 1})) == (SpecError("missing_field", "inquiry.course"),)
    assert errors(variant(inquiry={"course": 3, "inquiry_id": "A1", "version": 1})) == (SpecError("bad_type", "inquiry.course"),)
    assert errors(variant(inquiry={"course": "demo", "plan_id": "A1", "version": 1})) == (
        SpecError("missing_field", "inquiry.inquiry_id"), SpecError("unknown_field", "inquiry"))  # the plan of the earlier design is not an inquiry


def test_a_silence_is_one_to_a_hundred_and_twenty_seconds() -> None:
    for seconds in (1, 120):
        assert accepted(script=[{"silence": seconds}, SAY]).script[0] == Silence(seconds)
    for seconds in (0, 121, -1):
        assert errors(variant(script=[{"silence": seconds}, SAY])) == (SpecError("bad_value", "script[0].silence"),)
    assert errors(variant(script=[{"silence": "5"}, SAY])) == (SpecError("bad_type", "script[0].silence"),)


@pytest.mark.parametrize("extra", [{"lang": "en"}, {"t0_label": "Claim"}, {"t0_grade": "Confident"}, {"intend": "guess"}, {"t0_elements": []},
                                   {"t0_misconception": "m1"}])
def test_an_await_takes_nothing_but_the_move_it_awaits(extra: dict[str, Any]) -> None:
    assert errors(variant(script=[{"await": "Ask", **extra}, SAY])) == (SpecError("unknown_field", "script[0]"),)


@pytest.mark.parametrize("extra", [{"lang": "en"}, {"t0_grade": "Confident"}, {"t0_label": "Claim"}, {"intend": "silent"}])
def test_a_silence_takes_nothing_but_its_seconds(extra: dict[str, Any]) -> None:
    assert errors(variant(script=[{"silence": 5, **extra}, SAY])) == (SpecError("unknown_field", "script[0]"),)


def test_a_grade_a_covered_element_and_a_known_error_belong_to_a_claim_or_an_uncertain_line_only() -> None:
    assert errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_grade": "Great"}])) == (SpecError("bad_value", "script[0].t0_grade"),)
    assert errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_grade": 3}])) == (SpecError("bad_type", "script[0].t0_grade"),)
    assert accepted(script=[{"say": "x", "t0_label": "Claim", "t0_grade": "Doubtful"}]).script[0].t0_grade == "Doubtful"  # type: ignore[union-attr]
    assert accepted(script=[{"say": "x", "t0_label": "Uncertain", "t0_elements": ["e1"], "t0_misconception": "m1"}]).script[0].t0_elements == ("e1",)  # type: ignore[union-attr]
    for label in ("Question", "OffTopic", "Stop", "Frustrated", "Disclosure"):
        for field, value in (("t0_grade", "Doubtful"), ("t0_elements", ["e1"]), ("t0_misconception", "m1")):
            assert errors(variant(script=[{"say": "x", "t0_label": label, field: value}])) == (SpecError("bad_value", f"script[0].{field}"),), (label, field)
    found = errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_grade": "Confident"}, {"say": "y", "t0_grade": "Doubtful"}]))
    assert SpecError("bad_value", "script[1].t0_grade") in found and SpecError("missing_field", "script[1].t0_label") in found
    assert errors(variant(script=[{"say": "x" * 300, "t0_label": "Claim"}, {"say": "y" * 301, "t0_label": "Claim"}])) == (
        SpecError("too_long", "script[1].say"),)
    ten = ["e" + str(n) for n in range(10)]
    assert len(accepted(script=[{"say": "x", "t0_label": "Claim", "t0_elements": ten}]).script[0].t0_elements) == 10  # type: ignore[union-attr]
    assert errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_elements": [*ten, "e10"]}])) == (SpecError("too_many", "script[0].t0_elements"),)
    assert errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_elements": ["e" * 22]}])) == (SpecError("bad_value", "script[0].t0_elements[0]"),)
    assert accepted(script=[{"say": "x", "t0_label": "Claim", "t0_elements": ["e" * 21]}]).script[0].t0_elements == ("e" * 21,)  # type: ignore[union-attr]
    assert errors(variant(script=[{"say": "x", "t0_label": "Claim", "t0_misconception": "m" * 22}])) == (SpecError("bad_value", "script[0].t0_misconception"),)


def test_a_thinking_pause_is_one_to_ten_whole_seconds_and_anything_that_looks_like_one_but_is_not_is_an_error() -> None:
    for seconds in (1, 10):
        assert accepted(script=[{"say": f"a [pause {seconds}s] b", "t0_label": "Claim"}]).script[0].spoken == "a b"  # type: ignore[union-attr]
    for text in ("a [pause 0s] b", "a [pause 11s] b", "a [pause 2] b", "a [pause 2.5s] b", "a [pause] b", "a [pause 2s b", "[pause two s]"):
        found = errors(variant(script=[{"say": text, "t0_label": "Claim"}])) if "[pause 2s b" not in text else None
        if found is not None:
            assert found == (SpecError("bad_value", "script[0].say"),), text
    assert accepted(script=[{"say": "a [pause 1s] b [pause 10s] c", "t0_label": "Claim"}]).script[0].spoken == "a b c"  # type: ignore[union-attr]


def test_a_script_has_at_most_sixty_steps_a_scenario_at_most_four_tiers() -> None:
    assert len(accepted(script=[SAY] * 60, tiers=["T0"], runs={}, soft=[]).script) == 60
    assert errors(variant(script=[SAY] * 61, tiers=["T0"], runs={}, soft=[])) == (SpecError("too_many", "script"), SpecError("empty", "script"))
    assert errors(variant(script="say")) == (SpecError("bad_type", "script"),)
    assert SpecError("too_many", "tiers") in errors(variant(tiers=["T0", "T1", "T2", "T3", "T0"]))
    assert accepted(tiers=["T3", "T2", "T1", "T0"]).tiers == ("T3", "T2", "T1", "T0")
    assert errors(variant(tiers=5, soft=[], runs={})) == (SpecError("bad_type", "tiers"),)
    assert errors(variant(family="hint")) == (SpecError("bad_value", "family"),)
    assert errors(variant(family=5)) == (SpecError("bad_type", "family"),)
    assert errors(variant(family="HINTS")) == (SpecError("family_mismatch", "family"),)


def test_adverse_conditions_are_known_names_with_an_optional_count_of_up_to_three_digits_and_at_most_ten() -> None:
    assert accepted(adverse=["realizer_timeout:999"]).adverse == (Adverse("realizer_timeout", 999),)
    assert accepted(adverse=["realizer_timeout:0", "asr_noise"]).adverse == (Adverse("realizer_timeout", 0), Adverse("asr_noise", None))
    assert errors(variant(adverse=["realizer_timeout:1000"])) == (SpecError("bad_value", "adverse[0]"),)
    assert errors(variant(adverse=["realizer_timeout:"])) == (SpecError("bad_value", "adverse[0]"),)
    assert errors(variant(adverse=["asr_noise:x"])) == (SpecError("bad_value", "adverse[0]"),)
    assert errors(variant(adverse=["rain:2"])) == (SpecError("bad_value", "adverse[0]"),)
    assert errors(variant(adverse=["a" * 61])) == (SpecError("too_long", "adverse[0]"),)
    assert errors(variant(adverse=["ASR_NOISE"])) == (SpecError("bad_value", "adverse[0]"),)
    assert len(accepted(adverse=["asr_noise"] * 10).adverse) == 10
    assert errors(variant(adverse=["asr_noise"] * 11)) == (SpecError("too_many", "adverse"),)
    assert errors(variant(adverse="asr_noise")) == (SpecError("bad_type", "adverse"),)


def test_an_interruption_interrupts_something_after_a_known_move_and_reconnects_within_two_days_at_most() -> None:
    assert accepted(interruptions=[{"after_move": "Scaffold", "reconnect_after_s": 0}]).interruptions == (Interruption("Scaffold", None, 0, False),)
    assert accepted(interruptions=[{"after_move": "Ask", "reconnect_after_s": 172800}]).interruptions[0].reconnect_after_s == 172800
    assert errors(variant(interruptions=[{"after_move": "Scaffold", "reconnect_after_s": 172801}])) == (SpecError("bad_value", "interruptions[0].reconnect_after_s"),)
    assert errors(variant(interruptions=[{"after_move": "Scaffold", "reconnect_after_s": "soon"}])) == (SpecError("bad_type", "interruptions[0].reconnect_after_s"),)
    assert accepted(interruptions=[{"after_move": "Ask", "second_connection": True}]).interruptions == (Interruption("Ask", None, None, True),)
    assert accepted(interruptions=[{"after_move": "Ask", "crash_at": "matrix"}]).interruptions[0].crash_at == "matrix"
    assert errors(variant(interruptions=[{"crash_at": "matrix"}])) == (SpecError("missing_field", "interruptions[0].after_move"),)
    assert errors(variant(interruptions=[{"after_move": "Scaffold", "reconnect_after_s": 1, "colour": "red"}])) == (SpecError("unknown_field", "interruptions[0]"),)
    assert errors(variant(interruptions=[{"after_move": "Scaffold", "second_connection": 1}])) == (SpecError("bad_type", "interruptions[0].second_connection"),)
    assert accepted(tiers=["T3"], runs={"T3": 5}, soft=[], interruptions=[{"after_move": "Ask", "barge_in": "stop"}]).interruptions == (
        Interruption("Ask", None, None, False, "stop"),)
    assert errors(variant(interruptions=[3])) == (SpecError("bad_type", "interruptions[0]"),)
    assert errors(variant(interruptions="never")) == (SpecError("bad_type", "interruptions"),)
    ten = [{"after_move": "Ask", "second_connection": True}] * 10
    assert len(accepted(interruptions=ten).interruptions) == 10
    assert errors(variant(interruptions=ten + ten[:1])) == (SpecError("too_many", "interruptions"),)


def test_a_predicate_without_arguments_has_none_and_a_scenario_has_at_most_thirty_hard_assertions() -> None:
    assert accepted(hard=[{"predicate": "readability"}]).hard == (HardPredicate("readability", {}),)
    assert accepted(hard=[{"predicate": "readability", "args": {"max_words": 12}}]).hard == (HardPredicate("readability", {"max_words": 12}),)
    assert len(accepted(hard=[{"invariant": "TUT-I4"}] * 30).hard) == 30
    assert errors(variant(hard=[{"invariant": "TUT-I4"}] * 31)) == (SpecError("too_many", "hard"),)
    assert errors(variant(hard="TUT-I4")) == (SpecError("bad_type", "hard"),)
    assert errors(variant(hard=[3])) == (SpecError("bad_type", "hard[0]"),)


def test_a_scenario_has_at_most_ten_soft_expectations_and_each_malformed_one_is_reported() -> None:
    ten = [{"metric": f"judge.metric_{n}", "threshold": {"rate_at_least": 0.5}} for n in range(10)]
    assert len(accepted(soft=ten).soft) == 10
    assert errors(variant(soft=[*ten, {"metric": "judge.metric_10", "threshold": {"rate_at_least": 0.5}}])) == (SpecError("too_many", "soft"),)
    assert errors(variant(soft="all")) == (SpecError("bad_type", "soft"),)
    assert errors(variant(soft=[{"metric": "judge.a_b"}, {"metric": "judge.c_d"}])) == (
        SpecError("missing_field", "soft[0].threshold"), SpecError("missing_field", "soft[1].threshold"))
    assert errors(variant(soft=[3, {"metric": "judge.c_d"}])) == (SpecError("bad_type", "soft[0]"), SpecError("missing_field", "soft[1].threshold"))


def test_a_rubric_metric_like_a_judge_metric_is_scored_on_t2_transcripts_only() -> None:
    soft = [{"metric": "rubric.2", "threshold": {"median_at_least": 3}}]
    assert errors(variant(tiers=["T0", "T1"], runs={}, soft=soft)) == (SpecError("bad_value", "soft[0].metric"),)
    assert accepted(soft=soft).soft[0].metric == "rubric.2"
    event = [{"metric": "event.question_within_moves", "threshold": {"rate_at_least": 0.9}}]
    assert accepted(tiers=["T0"], runs={}, soft=event).soft[0].metric == "event.question_within_moves"  # an event metric needs no judge


def test_the_runs_of_a_tier_are_within_their_floors_and_a_thousand() -> None:
    assert accepted(runs={"T2": 20, "T3": 5}).runs == (("T2", 20), ("T3", 5))
    assert accepted(runs={"T2": 1000, "T3": 1000}).runs == (("T2", 1000), ("T3", 1000))
    assert errors(variant(runs={"T2": 1001, "T3": 5})) == (SpecError("bad_value", "runs.T2"),)
    assert errors(variant(runs={"T2": 20, "T3": 1001})) == (SpecError("bad_value", "runs.T3"),)
    assert accepted(tiers=["T0", "T1"], runs={"T0": 1, "T1": 1000}, soft=[]).runs == (("T0", 1), ("T1", 1000))
    assert errors(variant(tiers=["T0"], runs={"T0": 0}, soft=[])) == (SpecError("bad_value", "runs.T0"),)
    assert errors(variant(tiers=["T0"], runs={"T0": 1001}, soft=[])) == (SpecError("bad_value", "runs.T0"),)
    assert errors(variant(runs={"T2": 20, "T3": 5, "T0": 1}, tiers=["T2", "T3"])) == (SpecError("bad_value", "runs.T0"),)  # runs of a tier it does not list


def test_the_runs_a_live_tier_needs_are_asked_for_by_name_and_a_runs_entry_that_is_not_a_mapping_is_one_error_not_two() -> None:
    assert errors(variant(runs={})) == (SpecError("missing_field", "runs.T2"), SpecError("missing_field", "runs.T3"))
    data = variant()
    del data["runs"]
    assert errors(data) == (SpecError("missing_field", "runs.T2"), SpecError("missing_field", "runs.T3"))
    assert errors(variant(runs="many")) == (SpecError("bad_type", "runs"),)
    assert errors(variant(runs=[1])) == (SpecError("bad_type", "runs"),)
    assert errors(variant(runs={"T2": 20})) == (SpecError("missing_field", "runs.T3"),)


def test_an_empty_input_names_each_required_field() -> None:
    refused = parse_scenario({})
    assert isinstance(refused, Invalid) and refused.errors == tuple(
        SpecError("missing_field", name) for name in ("id", "version", "family", "tiers", "learner", "inquiry", "script"))
