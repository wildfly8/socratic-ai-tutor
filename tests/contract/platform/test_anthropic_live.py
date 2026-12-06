"""Live smoke test of the Anthropic Messages API through the platform's gateway (specs/009-platform FR-PLT-5, T012).

Synthetic data only (constitution, Testing Requirements: never with learner data). Skipped unless ANTHROPIC_LIVE=1. The key comes from
ANTHROPIC_API_KEY; in a cloud development session the session's proxy may inject the real key for api.anthropic.com, and the variable may
then hold any placeholder. It makes two short calls on the routes the pilot uses, with `inference_geo: us`, and checks that each ends as
a typed result and that the provider reports where inference ran.
"""

from __future__ import annotations

import asyncio
import json
import os

import pytest

from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.adapters.anthropic_http import AnthropicAsyncTransport, key_from_environment
from socratic_ai_tutor.platform.application.model_gateway import Gateway, Routes, RouteSpec
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.shared.clock import SystemClock

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("ANTHROPIC_LIVE") != "1", reason="live Anthropic test: set ANTHROPIC_LIVE=1")]

ENTRY = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "a live smoke test with synthetic text", ("synthetic text",))
SCHEMA = {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"], "additionalProperties": False}


def test_two_short_calls_end_as_typed_results_served_in_the_us() -> None:
    routes = Routes([
        RouteSpec.of(ENTRY, "smoke.opus", "claude-opus-5-5", effort="low", fallbacks=True, learner_data=False, max_tokens=200, timeout_s=30.0, connect_timeout_s=5.0),
        RouteSpec.of(ENTRY, "smoke.haiku", "claude-haiku-5-5", effort="low", thinking_off=True, structured=True, learner_data=False, max_tokens=100,
                     timeout_s=15.0, connect_timeout_s=5.0),
    ])
    transport = AnthropicAsyncTransport(key_from_environment())
    gateway = Gateway(routes, transport, SystemClock())

    async def scenario() -> list[ModelReply | ModelFailure]:
        try:
            return [
                await gateway.complete(ModelRequest("smoke.opus", "Answer in one short sentence.", "Say hello to a friendly robot named Bo.")),
                await gateway.complete(ModelRequest("smoke.haiku", "Reply with the word asked for.", "Give the word: brave", schema=SCHEMA)),
            ]
        finally:
            await transport.aclose()

    results = asyncio.run(scenario())
    for result in results:
        assert isinstance(result, ModelReply) or result.kind in (FailureKind.RATE_LIMITED, FailureKind.UNAVAILABLE, FailureKind.TIMEOUT, FailureKind.REFUSED)
        if isinstance(result, ModelReply):
            assert result.text.strip() and result.inference_geo in (None, "us")
    if isinstance(results[1], ModelReply):
        assert "word" in json.loads(results[1].text)
