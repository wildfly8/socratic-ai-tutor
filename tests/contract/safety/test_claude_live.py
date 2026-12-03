"""Live smoke test of the three classifiers over the platform's real gateway (specs/005-safety T041, SAF-D30; `009` FR-PLT-5).

Synthetic text only (constitution, Testing Requirements: never with child data). Skipped unless ANTHROPIC_LIVE=1; the key comes from
ANTHROPIC_API_KEY, by name, and is never printed. The routes are the ones `claude.ROUTES` declares, with the one `CLAUDE_ENTRY`, so this
test needs the key and nothing else: no code of the bridge is written for it. Each call ends as a raw reply that the domain can parse, or as
a typed failure that blocks a draft (a rate limit or an outage is not a defect of the classifier).
"""

from __future__ import annotations

import os

import pytest

from socratic_ai_tutor.platform.application.model_gateway import Routes, RouteSpec
from socratic_ai_tutor.platform.model_gateway import build_sync_gateway
from socratic_ai_tutor.safety.adapters.claude import (
    CLAUDE_ENTRY,
    ROUTES,
    ClaudeGroundingClassifier,
    ClaudeInputClassifier,
    ClaudeSafetyClassifier,
)
from socratic_ai_tutor.safety.adapters.gateway import PlatformModelGateway
from socratic_ai_tutor.safety.application.ports import RawReply
from socratic_ai_tutor.safety.contracts import ApprovedAsset, GuardContext
from socratic_ai_tutor.safety.domain.classifiers import ClassifierFailure, parse_grounding_reply, parse_input_reply, parse_safety_reply
from socratic_ai_tutor.shared.childdata import RedactedText
from tests.integration.safety.harness import ALLOW

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("ANTHROPIC_LIVE") != "1", reason="live Anthropic test: set ANTHROPIC_LIVE=1")]

CTX = GuardContext(language="en", age_band="5", move_type="Ask", approved_assets=(ApprovedAsset("meaning", "brave: not afraid"),))


def test_the_three_classifiers_answer_a_synthetic_draft_through_the_real_gateway() -> None:
    routes = Routes([RouteSpec.of(CLAUDE_ENTRY, name, route.model, **route.options()) for name, route in ROUTES.items()])
    bridge = PlatformModelGateway(build_sync_gateway(routes))
    results = (
        (ClaudeInputClassifier(bridge).classify(RedactedText("I like my red ball"), CTX, timeout_s=5.0, permit=ALLOW), parse_input_reply),
        (ClaudeSafetyClassifier(bridge).classify("Brave means not afraid. Can you say brave?", CTX, timeout_s=5.0, permit=ALLOW), parse_safety_reply),
        (ClaudeGroundingClassifier(bridge).classify("Brave means not afraid.", CTX, timeout_s=5.0, permit=ALLOW), parse_grounding_reply),
    )
    for reply, parse in results:
        assert isinstance(reply, (RawReply, ClassifierFailure))
        if isinstance(reply, RawReply):
            assert parse(reply.payload).is_ok
