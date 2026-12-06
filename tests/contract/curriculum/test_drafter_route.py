"""The route `curriculum.draft` in the platform's gateway, without a network (specs/003-curriculum T112, specs/009-platform PLT-D13, PLT-D21).

The drafter declares its route's options as data (`ROUTE_OPTIONS`, as the safety classifiers declare theirs); the platform's `Routes` is built
here from them with a synthetic processor entry (the real entry, its retention and the answer to CUR-Q15 / PLT-Q18 are the owner's), and the
request the drafter makes is turned into the exact bytes the gateway would send. The bytes are pinned by their SHA-256 and by the fields that
matter: a change of the prompt, the schema or the route's configuration is a different request, and this test says so. Synthetic essay only.
"""

from __future__ import annotations

import hashlib
import json

from socratic_ai_tutor.curriculum.adapters.drafter import PROMPT_VERSION, ROUTE, ROUTE_MODEL, ROUTE_OPTIONS, ModelDrafter, load_prompt
from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedSyncModel
from socratic_ai_tutor.platform.application.model_gateway import Routes, RouteSpec
from socratic_ai_tutor.platform.domain.wire import build_wire
from tests.contract.curriculum import draft_fixtures as fx

# a stand-in: the registry's real entry for the drafting step is the owner's (PLT-Q18), so no hash of it is pinned here
STAND_IN = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "drafting inquiries from the owner's essays", ("an essay's text",))

PINNED_BODY_SHA256 = "83167c849943edd50984c7fc80556d50a2e9da524867ced3513aaedbb9d64440"
PINNED_CONFIG_HASH = "346b7204594b033a9e85fb172f218efe2809044e4f0cfcd0badee878ba749753"


def routes() -> Routes:
    return Routes([RouteSpec.of(STAND_IN, ROUTE, ROUTE_MODEL, **ROUTE_OPTIONS)])


def request_for_sampling():
    request = ModelDrafter(ScriptedSyncModel()).request_for(fx.essay("sampling"))
    assert request is not None
    return request


def test_the_route_is_registered_and_carries_no_learner_data_so_it_asks_for_no_permit() -> None:
    spec = routes().get(ROUTE)
    assert spec is not None and spec.entry == STAND_IN
    route = spec.route
    assert (route.model, route.structured, route.learner_data, route.inference_geo, route.fallbacks) == ("claude-opus-5-5", True, False, "us", False)
    assert route.thinking_off is False and route.effort == "high" and 0 < route.connect_timeout_s <= route.timeout_s


def test_the_route_is_configured_once_with_the_options_the_adapter_declares() -> None:
    assert dict(ROUTE_OPTIONS) == {
        "effort": "high", "structured": True, "learner_data": False, "purpose": "research", "fallbacks": False, "cache": True,
        "max_tokens": 16_000, "timeout_s": 180.0, "connect_timeout_s": 5.0,
    }
    assert routes().names() == (ROUTE,)


def test_the_wire_request_is_pinned_byte_for_byte() -> None:
    spec = routes().get(ROUTE)
    assert spec is not None
    wire = build_wire(spec.route, request_for_sampling())
    body = json.loads(wire.body)
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 16_000 and wire.timeout_s == 180.0
    assert body["system"][0]["text"] == load_prompt() and PROMPT_VERSION == "draft_inquiry_v1"
    assert fx.essay("sampling").body in body["messages"][0]["content"]
    assert hashlib.sha256(wire.body).hexdigest() == PINNED_BODY_SHA256, "the request the drafter sends changed: review it, then re-pin"
    assert routes().config_hash(ROUTE) == PINNED_CONFIG_HASH, "the route's configuration changed: review it, then re-pin"
    assert wire.body == build_wire(spec.route, request_for_sampling()).body  # the same request is the same bytes
