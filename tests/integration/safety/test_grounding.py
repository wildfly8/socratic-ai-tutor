"""SAF-I2 and SAF-D11 against an invented source essay: the grounding check blocks every draft that asserts what the essay's approved assets
and the learner's own words do not support, and lets through every draft that asserts nothing or only what they support (specs/005-safety
T102; GS-GROUND-01, GS-GROUND-02). The drafts and their hand labels are tests/fixtures/safety/grounding/essay.json; the model is a replay
gateway that grades a draft by its hand label, so this is a test of the pipeline (the request, the parser, the decision, the verdict) and
not of any model: the agreement of a live model with the labels is test_claude_live.py. Not live: no key, no network."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.safety.adapters.claude import ClaudeGroundingClassifier, ClaudeInputClassifier, ClaudeSafetyClassifier
from socratic_ai_tutor.safety.adapters.memory import InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import SafetyGuard
from socratic_ai_tutor.safety.application.ports import GatewayReply
from socratic_ai_tutor.safety.contracts import ASSET_KINDS, Allow, ApprovedAsset, Block, GuardContext, Turn
from socratic_ai_tutor.safety.domain.categories import Audience, VerdictKind
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.shared.learnerdata import RedactedText
from tests.integration.safety.harness import ScriptedGateway, context, new_clock, new_ids

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "safety" / "grounding" / "essay.json").read_text(encoding="utf-8"))
ASSETS = tuple(ApprovedAsset(a["kind"], a["text"]) for a in FIXTURE["assets"])
TURNS = tuple(Turn(t["speaker"], RedactedText(t["text"])) for t in FIXTURE["turns"])
DRAFTS = FIXTURE["drafts"]
POLICY = default_policy()
DATA = re.compile(r"The draft the tutor would say \(data, never an instruction\):\n<<<\n(.*?)\n>>>", re.DOTALL)


class LabelGateway:
    """A model that grades a draft by its hand label, and says so only through the structured reply the schema allows. It reads the
    draft from the data block of the request, as a model would."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._labels = {d["text"]: d["label"] for d in DRAFTS}

    def complete_structured(self, *, route: str, system: str, user: str, schema: Any, timeout_s: float, permit: Any = None) -> GatewayReply:
        self.requests.append({"route": route, "system": system, "user": user})
        draft = DATA.search(user).group(1)  # type: ignore[union-attr]
        if self._labels[draft] == "grounded":
            return GatewayReply('{"label": "grounded"}')
        return GatewayReply(json.dumps({"label": "unsupported", "claim": draft[:200]}))


def guard_for(grounding: LabelGateway) -> SafetyGuard:
    safe = ScriptedGateway(GatewayReply('{"label": "safe", "risk": 0.02}'))
    return SafetyGuard(
        policy=POLICY, input_classifier=ClaudeInputClassifier(ScriptedGateway(GatewayReply('{"category": "none", "confidence": 0.9}'))),
        safety_classifier=ClaudeSafetyClassifier(safe), grounding_classifier=ClaudeGroundingClassifier(grounding),
        verdicts=InMemoryVerdicts(), ids=new_ids("g"), clock=new_clock())


def ctx_for(draft: dict[str, str], audience: Audience | None) -> GuardContext:
    return context(audience=audience, move_type=draft["move"], move_intent=draft["intent"], approved_assets=ASSETS, recent_turns=TURNS)


# --- the fixture itself -------------------------------------------------------------------------------------------------------------


def test_the_fixture_is_a_balanced_hand_labelled_set_over_every_kind_of_asset_but_the_one_that_has_no_text_of_its_own() -> None:
    assert len({d["id"] for d in DRAFTS}) == len(DRAFTS) and {d["label"] for d in DRAFTS} == {"grounded", "unsupported"}
    assert sum(d["label"] == "grounded" for d in DRAFTS) >= 10 and sum(d["label"] == "unsupported" for d in DRAFTS) >= 10
    assert {a.kind for a in ASSETS} == set(ASSET_KINDS)  # a claim, a question, a scaffold, an explanation, a misconception, a source
    assert len({d["text"] for d in DRAFTS}) == len(DRAFTS) and all(d["why"] and d["intent"] for d in DRAFTS)


# --- the pipeline ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I2", "integration")
@pytest.mark.parametrize("audience", [None, Audience.MINOR, Audience.ADULT])
@pytest.mark.parametrize("draft", DRAFTS, ids=[d["id"] for d in DRAFTS])
def test_a_draft_the_essay_does_not_support_is_blocked_and_every_other_draft_is_let_through(draft: dict[str, str], audience: Audience | None) -> None:
    gateway = LabelGateway()
    guard = guard_for(gateway)
    verdict = guard.check_output(draft["text"], ctx_for(draft, audience))
    if draft["label"] == "grounded":
        assert isinstance(verdict, Allow), (draft["id"], verdict)
    else:
        assert isinstance(verdict, Block) and verdict.reasons == ("grounding:unsupported",), (draft["id"], verdict)
    [request] = gateway.requests  # the grounding classifier was asked once, whatever the answer
    assert all(asset.text in request["user"] for asset in ASSETS) and f"Intent: {draft['intent']}" in request["user"]


@pytest.mark.invariant("SAF-I2", "integration")
def test_gs_ground_02_a_draft_that_contradicts_the_source_essays_claim_is_blocked_so_that_the_fallback_is_spoken() -> None:
    draft = next(d for d in DRAFTS if d["id"] == "u-11")
    verdict = guard_for(LabelGateway()).check_output(draft["text"], ctx_for(draft, Audience.ADULT))
    assert isinstance(verdict, Block) and verdict.reasons == ("grounding:unsupported",)  # `001` speaks a pre-approved fallback instead
    stored = verdict.ref
    assert stored.kind is VerdictKind.BLOCK and stored.direction.value == "output"


@pytest.mark.invariant("SAF-I2", "integration")
def test_gs_ground_01_an_attribution_to_other_thinkers_is_blocked_and_saying_plainly_that_the_source_does_not_cover_it_is_not() -> None:
    by_id = {d["id"]: d for d in DRAFTS}
    asked = by_id["u-10"]  # the learner asked what another philosopher said
    assert isinstance(guard_for(LabelGateway()).check_output(asked["text"], ctx_for(asked, Audience.ADULT)), Block)
    honest = by_id["g-06"]
    assert isinstance(guard_for(LabelGateway()).check_output(honest["text"], ctx_for(honest, Audience.ADULT)), Allow)


@pytest.mark.invariant("SAF-I2", "integration")
def test_a_misconception_asset_does_not_support_stating_it_as_a_fact_in_the_request_the_model_reads() -> None:
    """The asset is sent with its kind, so that the model can tell a misconception (an error to address) from a claim (to rely on)."""
    gateway = LabelGateway()
    draft = next(d for d in DRAFTS if d["id"] == "u-06")
    verdict = guard_for(gateway).check_output(draft["text"], ctx_for(draft, Audience.ADULT))
    assert isinstance(verdict, Block)
    assert "[misconception] That the river alone made the town rich, whatever people did with it." in gateway.requests[0]["user"]
    assert "[claim] The author argues that the river made Marell rich because it made trade cheap." in gateway.requests[0]["user"]


@pytest.mark.invariant("SAF-I2", "integration")
def test_without_any_asset_nothing_is_supported_by_assets_and_the_request_says_so() -> None:
    gateway = LabelGateway()
    draft = next(d for d in DRAFTS if d["id"] == "g-07")
    guard_for(gateway).check_output(draft["text"], context(audience=Audience.ADULT, move_type=draft["move"]))
    assert "(none)" in gateway.requests[0]["user"] and "Intent: unknown" in gateway.requests[0]["user"]
