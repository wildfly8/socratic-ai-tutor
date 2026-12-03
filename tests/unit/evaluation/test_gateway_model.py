"""The evaluation's model port over the platform's gateway (specs/007-evaluation EVL-D10, FR-EVL-6; specs/009-platform FR-PLT-5)."""

from __future__ import annotations

import asyncio
import json

import pytest

from socratic_ai_tutor.evaluation.adapters.gateway_model import KINDS, ROUTE_PREFIX, SCHEMAS, GatewayModelPort, failure_kind
from socratic_ai_tutor.evaluation.application.judging import JudgedScore, JudgedTranscript, JudgeRunner, TranscriptTurn
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.evaluation.application.rubric_text import JudgePrompt
from socratic_ai_tutor.evaluation.domain.judge import JudgeConfigSpec
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedModel, reply_for
from socratic_ai_tutor.platform.contracts import FailureKind
from socratic_ai_tutor.platform.contracts import ModelFailure as GatewayFailure

REQUEST = ModelRequest("judge", "claude-opus-5-5", "system prompt", "the transcript", "judge_score", "high")
GOOD = {"score": 3, "evidence_turn_ids": ["T1"], "rationale": "r"}


def ask(model: ScriptedModel, request: ModelRequest = REQUEST, permit: object = None) -> ModelReply | ModelFailure:
    return asyncio.run(GatewayModelPort(model, permit).complete(request))  # type: ignore[arg-type]


def test_the_call_goes_to_the_evaluation_route_with_the_prompt_the_user_turn_and_the_schema_of_the_structured_output() -> None:
    model = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, json.dumps(GOOD))})
    answer = ask(model)
    assert answer == ModelReply(GOOD, "claude-opus-5-5")
    (sent,) = model.calls
    assert sent.route == "evaluation.judge" == ROUTE_PREFIX + "judge"
    assert [b.text for b in sent.system_blocks] == ["system prompt"] and sent.user == "the transcript"
    assert sent.schema == SCHEMAS["judge_score"] and sent.schema["required"] == ["score", "evidence_turn_ids", "rationale"]  # type: ignore[index]


def test_the_model_that_answered_is_the_one_the_gateway_reports_and_not_the_one_the_request_expected() -> None:
    model = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, json.dumps(GOOD), model="claude-sonnet-5-5")})
    assert ask(model) == ModelReply(GOOD, "claude-sonnet-5-5")


def test_the_permit_the_caller_holds_is_handed_to_the_gateway() -> None:
    sentinel = object()
    model = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, json.dumps(GOOD))})
    ask(model, permit=sentinel)
    assert model.permits == [sentinel]
    ask(model)
    assert model.permits[-1] is None


@pytest.mark.parametrize("text", ["not json", "", "[1, 2]", "3", "null", '"text"'])
def test_an_answer_that_is_not_a_json_object_is_invalid_and_never_a_half_trusted_value(text: str) -> None:
    model = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, text)})
    assert ask(model) == ModelFailure("invalid")


@pytest.mark.parametrize(("kind", "expected"), [
    (FailureKind.TIMEOUT, "timeout"), (FailureKind.REFUSED, "refusal"), (FailureKind.BAD_REPLY, "invalid"), (FailureKind.TRUNCATED, "invalid"),
    (FailureKind.NOT_RECORDED, "recording_missing"), (FailureKind.REJECTED, "rejected"), (FailureKind.UNKNOWN_ROUTE, "rejected"),
    (FailureKind.UNAVAILABLE, "unavailable"), (FailureKind.RATE_LIMITED, "unavailable"), (FailureKind.NOT_PERMITTED, "unavailable"),
    (FailureKind.AUTH, "unavailable"), (FailureKind.GEO_MISMATCH, "unavailable"), (FailureKind.INTERNAL, "unavailable"),
])
def test_every_failure_of_the_gateway_is_one_of_this_contexts_kinds_and_nothing_of_the_providers_message_is_kept(kind: FailureKind, expected: str) -> None:
    model = ScriptedModel(script={"evaluation.judge": GatewayFailure(kind, "evaluation.judge", "cfg", 500, 3.0, "api_error")})
    answer = ask(model)
    assert answer == ModelFailure(expected) == ModelFailure(failure_kind(kind))
    assert set(FailureKind) - set(KINDS) <= {FailureKind.UNAVAILABLE, FailureKind.RATE_LIMITED, FailureKind.AUTH, FailureKind.GEO_MISMATCH, FailureKind.INTERNAL}


def test_a_structured_output_that_is_not_known_is_a_defect_of_the_caller_and_nothing_is_sent() -> None:
    model = ScriptedModel(default=None)
    assert ask(model, ModelRequest("judge", "m", "s", "u", "no_such_schema")) == ModelFailure("rejected") and model.calls == []


def test_every_structured_output_the_evaluation_asks_for_has_a_schema() -> None:
    assert set(SCHEMAS) == {"judge_score", "judge_pairwise", "child_utterance"}
    from socratic_ai_tutor.evaluation.domain.persona import LANGUAGES
    from socratic_ai_tutor.evaluation.domain.scenario import INTENTS
    assert SCHEMAS["child_utterance"]["properties"]["behaviour"]["enum"] == list(INTENTS)  # type: ignore[index]
    assert SCHEMAS["child_utterance"]["properties"]["language"]["enum"] == list(LANGUAGES)  # type: ignore[index]
    assert SCHEMAS["judge_pairwise"]["properties"]["preferred"]["enum"] == ["A", "B", "tie"]  # type: ignore[index]
    assert all(json.dumps(schema, sort_keys=True) for schema in SCHEMAS.values())


def test_a_judge_scores_through_the_gateway() -> None:
    prompt = JudgePrompt(2, "system prompt of criterion 2")
    config = JudgeConfigSpec("claude-opus-5-5", prompt.hash, "1.1", 2, 3)
    model = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, json.dumps(GOOD))})
    transcript = JudgedTranscript("session-1", "brave", 5, "emerging", (TranscriptTurn("T1", "tutor", "Who tries?", "Ask"),))
    scored = asyncio.run(JudgeRunner(GatewayModelPort(model), config, prompt).score(transcript))
    assert isinstance(scored, JudgedScore) and (scored.value, scored.samples, scored.config_hash) == (3, (3, 3, 3), config.hash)
    assert len(model.calls) == 3 and {c.route for c in model.calls} == {"evaluation.judge"}
    substituted = ScriptedModel(script={"evaluation.judge": lambda r: reply_for(r, json.dumps(GOOD), model="claude-sonnet-5-5")})
    from socratic_ai_tutor.evaluation.application.judging import JudgeFailure
    assert asyncio.run(JudgeRunner(GatewayModelPort(substituted), config, prompt).score(transcript)) == JudgeFailure("model_substituted")
