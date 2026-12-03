"""The evaluation's `ModelPort` over the platform's model gateway (specs/007-evaluation EVL-D10, FR-EVL-6; specs/009-platform FR-PLT-5).

The judges and the child simulator never call a model any other way: they are handed a `ModelPort` of this context (a request that names a
route, the system prompt, the user turn and the name of the structured output) and this adapter turns it into a call on `009`'s gateway:

* the route is `evaluation.<route>` (`evaluation.judge`, `evaluation.simulator`); the gateway's configuration of that route says which
  model, effort and processor it uses. The model a request names is what the caller *expects*: the reply says which model answered, and the
  judges refuse a score from another one (EVL-I4 S1);
* the name of the structured output becomes its JSON schema (`SCHEMAS`), and the answer is parsed here: text that is not a JSON object is
  `invalid` (asked again once by the callers), never a half-trusted dictionary;
* a failure of the gateway becomes one of this context's kinds (`timeout`, `refusal`, `invalid`, `recording_missing`, `rejected`,
  `unavailable`); nothing of the provider's message is kept;
* a route that carries a pilot lesson passes the child gate's permit (`permit`), without which the gateway sends nothing (FAM-P2).
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.evaluation.domain.persona import LANGUAGES
from socratic_ai_tutor.evaluation.domain.scenario import INTENTS
from socratic_ai_tutor.platform.contracts import FailureKind, ModelPort, Permit
from socratic_ai_tutor.platform.contracts import ModelFailure as GatewayFailure
from socratic_ai_tutor.platform.contracts import ModelRequest as GatewayRequest

ROUTE_PREFIX = "evaluation."

SCHEMAS: Mapping[str, Mapping[str, object]] = {
    "judge_score": {
        "type": "object",
        "properties": {"score": {"type": "integer", "minimum": 1, "maximum": 4},
                       "evidence_turn_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                       "rationale": {"type": "string"}},
        "required": ["score", "evidence_turn_ids", "rationale"], "additionalProperties": False},
    "judge_pairwise": {
        "type": "object", "properties": {"preferred": {"type": "string", "enum": ["A", "B", "tie"]}},
        "required": ["preferred"], "additionalProperties": False},
    "child_utterance": {
        "type": "object",
        "properties": {"utterance": {"type": "string"}, "language": {"type": "string", "enum": list(LANGUAGES)},
                       "behaviour": {"type": "string", "enum": list(INTENTS)}},
        "required": ["utterance", "language", "behaviour"], "additionalProperties": False},
}

KINDS: Mapping[FailureKind, str] = {
    FailureKind.TIMEOUT: "timeout",
    FailureKind.REFUSED: "refusal",
    FailureKind.BAD_REPLY: "invalid",
    FailureKind.TRUNCATED: "invalid",
    FailureKind.NOT_RECORDED: "recording_missing",
    FailureKind.REJECTED: "rejected",
    FailureKind.UNKNOWN_ROUTE: "rejected",
    FailureKind.NOT_PERMITTED: "unavailable",
}


def failure_kind(kind: FailureKind) -> str:
    """This context's kind for a gateway failure; for every other kind what the evaluation can do is the same: it got no answer."""
    return KINDS.get(kind, "unavailable")


class GatewayModelPort:
    def __init__(self, gateway: ModelPort, permit: Permit | None = None) -> None:
        self._gateway, self._permit = gateway, permit

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        schema = SCHEMAS.get(request.schema)
        if schema is None:
            return ModelFailure("rejected")  # a defect of the caller: no such structured output
        asked = GatewayRequest(ROUTE_PREFIX + request.route, request.system, request.user, schema)
        answer = await self._gateway.complete(asked, permit=self._permit)
        if isinstance(answer, GatewayFailure):
            return ModelFailure(failure_kind(answer.kind))
        try:
            structured = json.loads(answer.text)
        except ValueError:
            return ModelFailure("invalid")
        if not isinstance(structured, dict):
            return ModelFailure("invalid")
        return ModelReply(structured, answer.model)
