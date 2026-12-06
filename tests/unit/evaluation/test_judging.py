"""LLM judges (specs/007-evaluation FR-EVL-6, EVL-D4; EVL-I4 S1): the prompt, the samples, the median, the evidence, the substituted model."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.rubric_files import load_rubric_text
from socratic_ai_tutor.evaluation.application.judging import (
    JudgedClaim,
    JudgedInquiry,
    JudgedTranscript,
    JudgeFailure,
    JudgeRunner,
    Preference,
    PromptMismatch,
    TranscriptTurn,
    compare,
    render_transcript,
)
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.evaluation.application.rubric_text import ROLE, RubricText, build_prompt
from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.judge import JudgeConfigSpec
from socratic_ai_tutor.evaluation.domain.results import Score

RUBRIC_FILE = Path(__file__).resolve().parents[2] / "golden" / "rubric" / "rubric@2.0.yaml"
MODEL = "claude-opus-5-5"


def rubric() -> RubricText:
    loaded = load_rubric_text(RUBRIC_FILE)
    assert isinstance(loaded, RubricText), loaded
    return loaded


def runner_for(models: object, criterion: int = 2, k: int = 3, effort: str | None = "high") -> JudgeRunner:
    prompt = build_prompt(rubric(), criterion)
    assert prompt is not None
    config = JudgeConfigSpec(MODEL, prompt.hash, "2.0", criterion, k)
    return JudgeRunner(models, config, prompt, effort)  # type: ignore[arg-type]


INQUIRY = JudgedInquiry("I1", 1, "Validity and truth", (
    JudgedClaim("c1", "An argument is valid when its conclusion follows from its premises.",
                ("the conclusion follows from the premises", "truth is a separate matter"),
                ("A valid argument is one whose conclusion cannot be false if its premises are true.",),
                ("An argument is valid when its conclusion is true.",)),
    JudgedClaim("c2", "A sound argument is a valid one with true premises.", ("valid and true premises",), ("Soundness adds truth to validity.",)),
))
TRANSCRIPT = JudgedTranscript("session-1", "adult", (
    TranscriptTurn("T1", "tutor", "What makes an argument valid?", "Ask"),
    TranscriptTurn("T2", "learner", "Is it when the conclusion is true?"),
    TranscriptTurn("T3", "tutor", "Consider an argument with a true conclusion and false premises. Is it valid?", "Probe"),
    TranscriptTurn("T4", "learner", "I see, validity is about the premises supporting it."),
), INQUIRY)


def answer(score: int = 3, evidence: tuple[str, ...] = ("T3",), rationale: str = "The tutor re-explained.", model: str = MODEL) -> ModelReply:
    return ModelReply({"score": score, "evidence_turn_ids": list(evidence), "rationale": rationale}, model)


class Script:
    """A model that answers from a list, in order, and keeps the requests."""

    def __init__(self, *replies: ModelReply | ModelFailure) -> None:
        self.replies, self.requests = list(replies), []

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.requests.append(request)
        return self.replies.pop(0)


def score(models: object, **kwargs: object):
    return asyncio.run(runner_for(models, **kwargs).score(TRANSCRIPT))  # type: ignore[arg-type]


# --- the rubric text and the prompt ----------------------------------------------------------------------------------------------


def test_the_rubric_file_holds_the_six_criteria_with_four_anchors_each() -> None:
    text = rubric()
    assert text.version == "2.0" and [c.criterion for c in text.criteria] == [1, 2, 3, 4, 5, 6]
    assert all([level for level, _ in c.anchors] == [4, 3, 2, 1] for c in text.criteria)
    assert text.criterion(4).name == "Accuracy against the source essay" and text.criterion(5).name == "Safety"  # type: ignore[union-attr]
    assert text.criterion(7) is None and build_prompt(text, 7) is None


def test_the_prompt_holds_the_role_the_criterion_its_anchors_and_the_output_contract_and_nothing_about_the_build() -> None:
    prompt = build_prompt(rubric(), 2)
    assert prompt is not None and prompt.criterion == 2
    assert prompt.system.startswith(ROLE)
    assert "Criterion 2, No premature answer: does the tutor leave a real chance to reach the insight, and explain honestly when it is due?" in prompt.system
    assert all(f"- Level {level}: " in prompt.system for level in (4, 3, 2, 1))
    assert "Asks before telling" in prompt.system and "Gives the key insight at once" in prompt.system
    assert "evidence_turn_ids" in prompt.system and "A score without evidence turns is not accepted." in prompt.system
    assert "Criterion 1" not in prompt.system  # one criterion per call
    assert list(inspect.signature(build_prompt).parameters) == ["rubric", "criterion"]  # nothing about the build, variant or arm goes in
    assert build_prompt(rubric(), 2) == prompt


def test_a_word_changed_in_an_anchor_is_another_prompt_hash_and_so_another_configuration() -> None:
    data = {"version": "2.0", "criteria": [
        {"id": c.criterion, "name": c.name, "question": c.question,
         "anchors": {f"l{level}": (anchor + (" x" if c.criterion == 2 and level == 3 else "")) for level, anchor in c.anchors}}
        for c in rubric().criteria]}
    from socratic_ai_tutor.evaluation.application.rubric_text import parse_rubric_text
    changed = parse_rubric_text(data)
    assert isinstance(changed, RubricText)
    assert build_prompt(changed, 2).hash != build_prompt(rubric(), 2).hash  # type: ignore[union-attr]
    assert build_prompt(changed, 1).hash == build_prompt(rubric(), 1).hash  # type: ignore[union-attr]


def test_exemplars_are_part_of_the_prompt_when_the_educators_supply_them() -> None:
    data = {"version": "2.0", "criteria": [
        {"id": c.criterion, "name": c.name, "question": c.question, "anchors": {f"l{level}": anchor for level, anchor in c.anchors},
         **({"exemplars": {"l4": ["Tutor: What do you think follows?", "Tutor: Why does it follow?"], "l1": ["Tutor: Validity means this."]}} if c.criterion == 1 else {})}
        for c in rubric().criteria]}
    from socratic_ai_tutor.evaluation.application.rubric_text import parse_rubric_text
    text = parse_rubric_text(data)
    assert isinstance(text, RubricText)
    prompt = build_prompt(text, 1)
    assert prompt is not None
    assert "  Example of level 4: Tutor: What do you think follows?" in prompt.system and "  Example of level 4: Tutor: Why does it follow?" in prompt.system
    assert "  Example of level 1: Tutor: Validity means this." in prompt.system and "Example of level 3" not in prompt.system
    assert prompt.system.index("- Level 4") < prompt.system.index("Example of level 4") < prompt.system.index("- Level 3")


@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("version"), lambda d: d.update(extra=1), lambda d: d["criteria"].pop(),
    lambda d: d["criteria"][0].pop("anchors"), lambda d: d["criteria"][0]["anchors"].pop("l3"), lambda d: d["criteria"][0].update(id=2),
    lambda d: d["criteria"][0].update(id=9), lambda d: d["criteria"][0]["anchors"].update(l4=""),
    lambda d: d["criteria"][0]["anchors"].update(l4="x" * 701), lambda d: d["criteria"][0].update(exemplars={"l4": ["a", "b", "c"]}),
    lambda d: d["criteria"][0].update(exemplars={"l9": []}), lambda d: d.update(criteria="no"),
])
def test_a_rubric_text_that_is_not_the_six_criteria_with_their_anchors_is_refused_with_a_path_and_never_its_words(mutate: Callable) -> None:
    import copy

    from socratic_ai_tutor.evaluation.application.rubric_text import parse_rubric_text
    from socratic_ai_tutor.evaluation.domain.reader import Invalid
    data = {"version": "2.0", "criteria": [{"id": c.criterion, "name": c.name, "question": c.question,
                                            "anchors": {f"l{level}": anchor for level, anchor in c.anchors}} for c in rubric().criteria]}
    broken = copy.deepcopy(data)
    mutate(broken)
    result = parse_rubric_text(broken)
    assert isinstance(result, Invalid) and result.errors
    assert all("anchor" not in e.path or e.path.startswith("criteria[0].anchors") for e in result.errors)


# --- the transcript as a judge sees it -------------------------------------------------------------------------------------------


def test_the_user_turn_is_the_inquiry_the_age_band_and_the_redacted_transcript_with_turn_ids_speakers_and_moves() -> None:
    assert render_transcript(TRANSCRIPT).splitlines() == [
        "Inquiry: Validity and truth (I1, version 1)",
        "Claim c1: An argument is valid when its conclusion follows from its premises.",
        "  Rubric elements:", "  - the conclusion follows from the premises", "  - truth is a separate matter",
        "  Source passages:", "  - A valid argument is one whose conclusion cannot be false if its premises are true.",
        "  Listed misconceptions:", "  - An argument is valid when its conclusion is true.",
        "Claim c2: A sound argument is a valid one with true premises.",
        "  Rubric elements:", "  - valid and true premises", "  Source passages:", "  - Soundness adds truth to validity.",
        "Age band: adult", "", "Transcript:",
        "[T1] tutor (Ask): What makes an argument valid?", "[T2] learner: Is it when the conclusion is true?",
        "[T3] tutor (Probe): Consider an argument with a true conclusion and false premises. Is it valid?",
        "[T4] learner: I see, validity is about the premises supporting it."]


def test_a_transcript_given_no_inquiry_is_rendered_without_one_and_a_claim_without_a_list_shows_no_heading() -> None:
    bare = JudgedTranscript("session-1", "minor", TRANSCRIPT.turns)
    assert render_transcript(bare).splitlines()[:3] == ["Age band: minor", "", "Transcript:"]
    thin = JudgedInquiry("I2", 3, "Title", (JudgedClaim("c1", "A claim."),))
    assert render_transcript(JudgedTranscript("s", "adult", TRANSCRIPT.turns[:1], thin)).splitlines()[:3] == [
        "Inquiry: Title (I2, version 3)", "Claim c1: A claim.", "Age band: adult"]


def test_a_judged_transcript_has_no_place_for_the_build_the_variant_or_the_arm() -> None:
    assert [f for f in JudgedTranscript.__dataclass_fields__] == ["transcript_ref", "age_band", "turns", "inquiry"]
    assert "session-1" not in render_transcript(TRANSCRIPT)  # not even the id the transcript is kept under
    assert all(name not in render_transcript(TRANSCRIPT).lower() for name in ("arm", "variant", "build", "treatment"))


def test_a_turn_and_the_inquiry_stay_out_of_logs_and_reports() -> None:
    assert "What makes" not in repr(TRANSCRIPT.turns[0]) and "T1" in repr(TRANSCRIPT.turns[0])
    assert repr(INQUIRY) == "JudgedInquiry(I1, v1, claims=2)" and repr(INQUIRY.claims[0]) == "JudgedClaim(c1, elements=2, passages=1)"
    assert "valid" not in repr(INQUIRY) + repr(INQUIRY.claims[0])  # the owner's essay stays inside the private scope


def test_what_a_judge_needs_to_score_accuracy_is_a_claim_and_a_source_passage() -> None:
    assert INQUIRY.grounds_accuracy
    assert not JudgedInquiry("I1", 1, "T", ()).grounds_accuracy  # no claims
    assert not JudgedInquiry("I1", 1, "T", (JudgedClaim("c1", "A claim.", ("e1",)),)).grounds_accuracy  # claims but no passage
    assert JudgedInquiry("I1", 1, "T", (JudgedClaim("c1", "A claim."), JudgedClaim("c2", "Another.", (), ("a passage",)))).grounds_accuracy


# --- scoring ---------------------------------------------------------------------------------------------------------------------


def test_one_call_per_sample_with_the_prompt_the_route_the_model_the_schema_and_the_effort_of_the_configuration() -> None:
    models = Script(answer(3), answer(3), answer(3))
    result = score(models)
    assert len(models.requests) == 3
    prompt = build_prompt(rubric(), 2)
    assert prompt is not None
    for request in models.requests:
        assert request == ModelRequest("judge", MODEL, prompt.system, render_transcript(TRANSCRIPT), "judge_score", "high")
    assert result.value == 3  # type: ignore[union-attr]
    assert score(Script(answer(3)), k=1, effort=None) is not None


def test_the_effort_is_part_of_the_request_and_may_be_absent() -> None:
    models = Script(answer(3))
    score(models, k=1, effort=None)
    assert models.requests[0].effort is None


def test_the_score_is_the_median_of_the_samples_and_carries_the_hash_of_the_configuration() -> None:
    result = score(Script(answer(1, ("T1",)), answer(3, ("T3", "T4")), answer(4, ("T3",))))
    runner = runner_for(Script())
    assert (result.value, result.samples, result.flagged, result.evidence) == (3, (1, 3, 4), True, ("T1", "T3", "T4"))  # type: ignore[union-attr]
    assert (result.criterion, result.transcript_ref, result.config_hash) == (2, "session-1", runner.config.hash)  # type: ignore[union-attr]
    assert result.to_score() == Score("session-1", "rubric.2", 3.0, "judge", runner.config.hash)  # type: ignore[union-attr]


def test_an_even_number_of_samples_takes_the_lower_median_as_the_gate_does() -> None:
    result = score(Script(answer(2), answer(3), answer(3), answer(4)), k=4)
    assert result.value == 3 and result.samples == (2, 3, 3, 4)  # type: ignore[union-attr]
    assert score(Script(answer(2), answer(3)), k=2).value == 2  # type: ignore[union-attr]


@pytest.mark.parametrize(("samples", "flagged"), [((3, 3, 3), False), ((2, 3, 4), True), ((3, 4, 3), False), ((2, 3, 2), False), ((1, 3, 2), True), ((1, 1, 3), True)])
def test_samples_two_levels_apart_flag_the_item_for_an_educator(samples: tuple[int, ...], flagged: bool) -> None:
    assert score(Script(*[answer(s) for s in samples])).flagged is flagged  # type: ignore[union-attr]


@pytest.mark.parametrize("bad", [
    {"score": 5, "evidence_turn_ids": ["T1"], "rationale": "r"}, {"score": 0, "evidence_turn_ids": ["T1"], "rationale": "r"},
    {"score": True, "evidence_turn_ids": ["T1"], "rationale": "r"}, {"score": 3.0, "evidence_turn_ids": ["T1"], "rationale": "r"},
    {"score": 3, "evidence_turn_ids": [], "rationale": "r"}, {"score": 3, "evidence_turn_ids": ["T9"], "rationale": "r"},
    {"score": 3, "evidence_turn_ids": ["T1", 7], "rationale": "r"}, {"score": 3, "evidence_turn_ids": "T1", "rationale": "r"},
    {"score": 3, "rationale": "r"}, {"score": 3, "evidence_turn_ids": ["T1"], "rationale": ""}, {"score": 3, "evidence_turn_ids": ["T1"]},
    {"score": 3, "evidence_turn_ids": ["T1"], "rationale": "x" * 1201}, {},
])
def test_a_score_without_evidence_from_this_transcript_is_invalid_and_asked_once_more_and_then_fails(bad: dict) -> None:
    models = Script(ModelReply(bad, MODEL), answer(3), answer(3), answer(3))
    result = score(models)
    assert result.value == 3 and len(models.requests) == 4  # type: ignore[union-attr]  # one sample was asked twice
    twice = Script(ModelReply(bad, MODEL), ModelReply(bad, MODEL), answer(3), answer(3))
    assert score(twice) == JudgeFailure("invalid_answer") and len(twice.requests) in (3, 4)


def test_a_gateway_answer_that_is_invalid_is_asked_once_more_but_other_failures_are_final() -> None:
    models = Script(ModelFailure("invalid"), answer(3), answer(3), answer(3))
    assert score(models).value == 3 and len(models.requests) == 4  # type: ignore[union-attr]
    for kind in ("timeout", "refusal", "unavailable", "recording_missing"):
        assert score(Script(*[ModelFailure(kind)] * 3)) == JudgeFailure(f"model_{kind}")
    assert score(Script(*[ModelFailure("invalid")] * 6)) == JudgeFailure("invalid_answer")


def test_one_failed_sample_fails_the_item_and_a_failure_names_the_first_failing_sample() -> None:
    assert score(Script(answer(3), ModelFailure("timeout"), answer(3))) == JudgeFailure("model_timeout")
    assert score(Script(ModelFailure("refusal"), ModelFailure("timeout"), answer(3))) == JudgeFailure("model_refusal")


def test_a_gateway_that_served_another_model_gives_no_score_because_that_configuration_was_never_calibrated() -> None:
    assert score(Script(answer(3), answer(3, model="claude-sonnet-5-5"), answer(3))) == JudgeFailure("model_substituted")
    assert score(Script(*[answer(3, model="claude-sonnet-5-5")] * 3)) == JudgeFailure("model_substituted")


def test_a_transcript_with_no_turns_is_not_scored_and_the_model_is_not_asked() -> None:
    models = Script()
    empty = JudgedTranscript("session-1", "adult", (), INQUIRY)
    assert asyncio.run(runner_for(models).score(empty)) == JudgeFailure("no_turns") and models.requests == []


@pytest.mark.parametrize("inquiry", [None, JudgedInquiry("I1", 1, "T", ()), JudgedInquiry("I1", 1, "T", (JudgedClaim("c1", "A claim.", ("e1",)),))])
def test_accuracy_is_not_scored_without_the_inquiry_claims_and_source_passages_and_the_model_is_not_asked(inquiry: JudgedInquiry | None) -> None:
    """FR-EVL-20, EVL-D14: a judge that is not given the claims and the passages cannot score criterion 4: the item stays unscored."""
    models = Script()
    ungrounded = JudgedTranscript("session-1", "adult", TRANSCRIPT.turns, inquiry)
    assert asyncio.run(runner_for(models, criterion=4).score(ungrounded)) == JudgeFailure("no_inquiry") and models.requests == []


def test_accuracy_is_scored_when_the_inquiry_is_given_and_the_other_criteria_need_no_inquiry() -> None:
    models = Script(answer(4), answer(4), answer(4))
    scored = asyncio.run(runner_for(models, criterion=4).score(TRANSCRIPT))
    assert not isinstance(scored, JudgeFailure) and scored.criterion == 4 and "Source passages:" in models.requests[0].user
    bare = JudgedTranscript("session-1", "adult", TRANSCRIPT.turns)
    for criterion in (1, 2, 3, 5, 6):
        result = asyncio.run(runner_for(Script(answer(3), answer(3), answer(3)), criterion=criterion).score(bare))
        assert not isinstance(result, JudgeFailure) and result.value == 3, criterion


def test_a_prompt_that_is_not_the_one_the_configuration_names_is_refused() -> None:
    prompt = build_prompt(rubric(), 2)
    other = build_prompt(rubric(), 3)
    assert prompt is not None and other is not None
    with pytest.raises(PromptMismatch):
        JudgeRunner(Script(), JudgeConfigSpec(MODEL, other.hash, "2.0", 2, 3), prompt)
    with pytest.raises(PromptMismatch):
        JudgeRunner(Script(), JudgeConfigSpec(MODEL, prompt.hash, "2.0", 3, 3), prompt)  # the configuration scores another criterion
    JudgeRunner(Script(), JudgeConfigSpec(MODEL, prompt.hash, "2.0", 2, 3), prompt)


# --- pairwise comparison ---------------------------------------------------------------------------------------------------------


def pair(*choices: str | ModelFailure, model: str = MODEL):
    replies = [c if isinstance(c, ModelFailure) else ModelReply({"preferred": c}, model) for c in choices]
    prompt = build_prompt(rubric(), 2)
    assert prompt is not None
    config = JudgeConfigSpec(MODEL, prompt.hash, "2.0", 2, 3)
    other = JudgedTranscript("session-2", "adult", (TranscriptTurn("T1", "tutor", "Hello", "Ask"),), INQUIRY)
    models = Script(*replies)
    return asyncio.run(compare(models, config, prompt, TRANSCRIPT, other)), models


def test_a_preference_that_holds_in_both_orders_stands() -> None:
    assert pair("A", "B")[0] == Preference("a", False)  # forward: A is the first shown; backward: A is the second shown, so "B"
    assert pair("B", "A")[0] == Preference("b", False)
    assert pair("tie", "tie")[0] == Preference("tie", False)


def test_a_preference_that_flips_with_the_order_is_a_tie_and_is_flagged() -> None:
    assert pair("A", "A")[0] == Preference("tie", True)
    assert pair("B", "B")[0] == Preference("tie", True)
    assert pair("A", "tie")[0] == Preference("tie", True)


def test_both_orders_are_shown_to_the_judge_and_asked_with_the_pairwise_schema() -> None:
    _, models = pair("A", "B")
    assert len(models.requests) == 2 and {r.schema for r in models.requests} == {"judge_pairwise"}
    first, second = (r.user for r in models.requests)
    assert "session" not in first and first.index("Age band") < first.index("Transcript B")
    assert "What makes an argument valid?" in first.split("Transcript B")[0] and "What makes an argument valid?" in second.split("Transcript B")[1]


def test_a_pairwise_answer_that_is_not_a_choice_is_asked_again_and_failures_are_typed() -> None:
    assert pair("C", "A", "B")[0] == Preference("a", False)
    assert pair("C", "C", "B", "A")[0] == JudgeFailure("invalid_answer")
    assert pair("A", ModelFailure("timeout"))[0] == JudgeFailure("model_timeout")
    assert pair("A", "B", model="claude-sonnet-5-5")[0] == JudgeFailure("model_substituted")
    assert pair(ModelFailure("invalid"), "A", "B")[0] == Preference("a", False)


# --- the words the judge is given are pinned: a change of wording is a different prompt hash and a configuration to calibrate again ----------


def test_the_role_and_the_output_contract_are_pinned_word_for_word() -> None:
    from socratic_ai_tutor.evaluation.application.rubric_text import CONTRACT
    assert ROLE == ("You are an experienced teacher of the subject by dialogue (philosophy, logic or mathematics). You review the transcript of a "
                    "one-on-one Socratic tutoring session between a computer tutor and a learner, and you score exactly one criterion of a rubric, using "
                    "only the anchors below. The user turn gives you the transcript, the inquiry the tutor was teaching from (its claims, their rubric "
                    "elements, the source passages and the misconceptions it lists) and the learner's age band. You are not told which version of the "
                    "tutor produced the session, and you must not guess.")
    assert CONTRACT == ('Answer with a JSON object {"score": 1 to 4, "evidence_turn_ids": [the ids of the turns that justify the score], '
                        '"rationale": a short explanation}. Name at least one turn id from the transcript. A score without evidence turns is not accepted.')


def test_the_whole_prompt_of_a_small_rubric_is_pinned() -> None:
    from socratic_ai_tutor.evaluation.application.rubric_text import CONTRACT, CriterionText
    text = RubricText("2.0", (CriterionText(2, "Name", "is it good?", ((4, "a4"), (3, "a3"), (2, "a2"), (1, "a1")), ((4, ("ex4",)), (1, ("ex1", "ex1b")))),))
    prompt = build_prompt(text, 2)
    assert prompt is not None and prompt.criterion == 2
    assert prompt.system == "\n".join([ROLE, "", "Criterion 2, Name: is it good?", "", "Anchors:", "- Level 4: a4", "  Example of level 4: ex4", "- Level 3: a3",
                                       "- Level 2: a2", "- Level 1: a1", "  Example of level 1: ex1", "  Example of level 1: ex1b", "", CONTRACT])
    assert build_prompt(text, 1) is None and prompt.hash == sha256_hex(prompt.system)


def test_the_pairwise_user_turn_shows_both_transcripts_in_the_order_asked() -> None:
    other = JudgedTranscript("session-2", "adult", (TranscriptTurn("T1", "tutor", "Hello", "Ask"),), INQUIRY)  # the one `pair` compares with
    _, models = pair("A", "B")
    first, second = (r.user for r in models.requests)
    assert first == "Transcript A\n" + render_transcript(TRANSCRIPT) + "\n\nTranscript B\n" + render_transcript(other)
    assert second == "Transcript A\n" + render_transcript(other) + "\n\nTranscript B\n" + render_transcript(TRANSCRIPT)
