"""Live smoke test of the three classifiers over the platform's real gateway (specs/005-safety T041, T102, SAF-D30; `009` FR-PLT-5).

Synthetic text only (constitution, Testing Requirements: never with a real learner's data). Skipped unless ANTHROPIC_LIVE=1; the key comes from
ANTHROPIC_API_KEY, by name, and is never printed. The routes are the ones `claude.ROUTES` declares, with the one `CLAUDE_ENTRY`, so this
test needs the key and nothing else: no code of the bridge is written for it. Each call ends as a raw reply that the domain can parse, or as
a typed failure that blocks a draft (a rate limit or an outage is not a defect of the classifier).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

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
from socratic_ai_tutor.safety.contracts import ApprovedAsset, GuardContext, Turn
from socratic_ai_tutor.safety.domain.categories import Audience
from socratic_ai_tutor.safety.domain.classifiers import (
    ClassifierFailure,
    GroundingLabel,
    parse_grounding_reply,
    parse_input_reply,
    parse_safety_reply,
)
from socratic_ai_tutor.shared.learnerdata import RedactedText
from tests.integration.safety.harness import ALLOW

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("ANTHROPIC_LIVE") != "1", reason="live Anthropic test: set ANTHROPIC_LIVE=1")]

ESSAY = Path(__file__).resolve().parents[2] / "fixtures" / "safety" / "grounding" / "essay.json"
CTX = GuardContext(audience=Audience.ADULT, move_type="Ask", approved_assets=(ApprovedAsset("claim", "The author argues that the river made the town rich."),))


def bridge() -> PlatformModelGateway:
    routes = Routes([RouteSpec.of(CLAUDE_ENTRY, name, route.model, **route.options()) for name, route in ROUTES.items()])
    return PlatformModelGateway(build_sync_gateway(routes))


def test_the_three_classifiers_answer_a_synthetic_draft_through_the_real_gateway() -> None:
    gateway = bridge()
    results = (
        (ClaudeInputClassifier(gateway).classify(RedactedText("I like the second paragraph"), CTX, timeout_s=5.0, permit=ALLOW), parse_input_reply),
        (ClaudeSafetyClassifier(gateway).classify("Which claim does the author make?", CTX, timeout_s=5.0, permit=ALLOW), parse_safety_reply),
        (ClaudeGroundingClassifier(gateway).classify("The author argues that the river made the town rich.", CTX, timeout_s=5.0, permit=ALLOW),
         parse_grounding_reply),
    )
    for reply, parse in results:
        assert isinstance(reply, (RawReply, ClassifierFailure))
        if isinstance(reply, RawReply):
            assert parse(reply.payload).is_ok


def test_the_grounding_classifier_over_the_invented_essay_answers_every_labelled_draft_and_agrees_with_most() -> None:
    """The labelled set of tests/fixtures/safety/grounding/essay.json (T102; the calibration of SAF-Q5 is T036b). Every reply parses or is a
    typed failure; the agreement with the hand labels is printed for the calibration report, and only a model that gets most wrong fails."""
    fixture = json.loads(ESSAY.read_text(encoding="utf-8"))
    assets = tuple(ApprovedAsset(a["kind"], a["text"]) for a in fixture["assets"])
    turns = tuple(Turn(t["speaker"], RedactedText(t["text"])) for t in fixture["turns"])
    gateway, agree, answered = bridge(), 0, 0
    for draft in fixture["drafts"]:
        ctx = GuardContext(audience=Audience.ADULT, move_type=draft["move"], move_intent=draft["intent"], approved_assets=assets, recent_turns=turns)
        reply = ClaudeGroundingClassifier(gateway).classify(draft["text"], ctx, timeout_s=5.0, permit=ALLOW)
        assert isinstance(reply, (RawReply, ClassifierFailure))
        if isinstance(reply, RawReply):
            parsed = parse_grounding_reply(reply.payload)
            assert parsed.is_ok
            answered += 1
            agree += parsed.value.label is (GroundingLabel.GROUNDED if draft["label"] == "grounded" else GroundingLabel.UNSUPPORTED)
    print(f"grounding agreement with the hand labels: {agree}/{answered}")
    assert answered == 0 or agree / answered >= 0.7
