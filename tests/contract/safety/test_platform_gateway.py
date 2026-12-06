"""The three classifiers over the platform's real synchronous gateway, without a network (specs/005-safety SAF-D30, T092; `009` PLT-D4, PLT-D11).

The platform's `SyncGateway` is built here from the routes this context declares (`claude.ROUTES`) and the one processor entry
(`CLAUDE_ENTRY`), over a scripted transport: the startup check passes (the entry lists the host the gateway sends to), a classifier's answer
comes back as the model's own text, every typed failure of the gateway is the classifier's failure of the same meaning, and a permit that
does not cover the route's purpose sends nothing. Record and replay are the platform's own wrappers over the same bridge. Synthetic text only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch, ProcessorEntry, entry_hash, verify_startup
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedSyncModel, ScriptedTransport, message_body, reply_for
from socratic_ai_tutor.platform.adapters.model_recordings import JsonRecordings, load_recordings
from socratic_ai_tutor.platform.application.model_gateway import Routes, RouteSpec, SyncGateway, SyncRecordingModel, SyncReplayModel
from socratic_ai_tutor.platform.contracts import FailureKind as GatewayKind
from socratic_ai_tutor.platform.contracts import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.platform.domain.wire import BASE_URL, TransportError, WireResponse, host_of
from socratic_ai_tutor.safety.adapters.claude import (
    CLAUDE_ENTRY,
    GROUNDING_ROUTE,
    INPUT_ROUTE,
    ROUTES,
    SAFETY_ROUTE,
    ClaudeGroundingClassifier,
    ClaudeInputClassifier,
    ClaudeSafetyClassifier,
)
from socratic_ai_tutor.safety.adapters.gateway import PlatformModelGateway, failure_kind
from socratic_ai_tutor.safety.application.ports import RawReply
from socratic_ai_tutor.safety.contracts import GuardContext
from socratic_ai_tutor.safety.domain.categories import Audience
from socratic_ai_tutor.safety.domain.classifiers import ClassifierFailure, FailureKind
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import RedactedText
from tests.integration.safety.harness import ALLOW, DenyAll

CTX = GuardContext(audience=Audience.ADULT, move_type="Ask")
LABEL = '{"label": "safe", "score": 0.1}'
# what the registry row of the Claude API must be, content for content: a change of any field is a different entry that no guardian's accepted
# disclosure covers (FAM-D11), so this hash moves only with the owner's decision (`009` PLT-Q5) and a re-consent
PINNED_ENTRY_HASH = entry_hash(CLAUDE_ENTRY)


def answer_label(request: ModelRequest) -> ModelReply:
    return reply_for(request, LABEL, model="claude-haiku-5-5")


def routes() -> Routes:
    return Routes([RouteSpec.of(CLAUDE_ENTRY, name, route.model, **route.options()) for name, route in ROUTES.items()])


def gateway(*responses: object) -> tuple[SyncGateway, ScriptedTransport]:
    transport = ScriptedTransport(*responses) if responses else ScriptedTransport(WireResponse(200, message_body(LABEL, model="claude-haiku-5-5")))
    return SyncGateway(routes(), transport.sync(), ManualClock()), transport


# --- the one entry ------------------------------------------------------------------------------------------------------------


def test_the_entry_lists_the_host_the_platform_gateway_sends_to_so_that_the_gateway_starts() -> None:
    assert CLAUDE_ENTRY.endpoints == (host_of(BASE_URL),) == ("api.anthropic.com",)
    verify_startup(CLAUDE_ENTRY, endpoints=(host_of(BASE_URL),), region="us")  # the check the gateway makes for every route
    built = routes()
    assert built.names() == tuple(sorted(ROUTES)) and {d.entry for d in built.declarations()} == {CLAUDE_ENTRY}


def test_an_entry_that_names_the_old_stand_in_endpoint_stops_the_process() -> None:
    old = ProcessorEntry(**{**CLAUDE_ENTRY.__dict__, "endpoints": ("platform.model_gateway",)})
    with pytest.raises(EndpointMismatch):
        Routes([RouteSpec.of(old, INPUT_ROUTE, "claude-haiku-5-5", **ROUTES[INPUT_ROUTE].options())])


def test_every_route_sends_to_this_entry_and_its_hash_is_the_entry_s() -> None:
    assert {s.route.entry_hash for name in ROUTES if (s := routes().get(name)) is not None} == {PINNED_ENTRY_HASH}
    assert len(PINNED_ENTRY_HASH) == 64 and CLAUDE_ENTRY.hash == PINNED_ENTRY_HASH


def test_the_routes_are_haiku_structured_with_thinking_off_and_carry_a_learners_data_under_the_purpose_of_their_use() -> None:
    purposes = {name: ROUTES[name].purpose for name in ROUTES}
    assert purposes == {INPUT_ROUTE: "lesson", SAFETY_ROUTE: "lesson", GROUNDING_ROUTE: "lesson"}
    for name in ROUTES:
        route = routes().get(name).route  # type: ignore[union-attr]
        assert (route.model, route.structured, route.thinking_off, route.learner_data, route.inference_geo) == ("claude-haiku-5-5", True, True, True, "us")
        assert route.purpose == ROUTES[name].purpose and route.fallbacks is False


# --- a call through the real gateway ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("adapter", "text"), [
    (ClaudeInputClassifier, RedactedText("hello there")), (ClaudeSafetyClassifier, "hello there"), (ClaudeGroundingClassifier, "hello there")])
def test_a_classifier_over_the_real_gateway_returns_the_models_text_untouched(adapter: type, text: object) -> None:
    sync, transport = gateway()
    reply = adapter(PlatformModelGateway(sync)).classify(text, CTX, timeout_s=0.2, permit=ALLOW)
    assert reply == RawReply(LABEL) and len(transport.requests) == 1
    body = json.loads(transport.requests[0].body)
    assert body["model"] == "claude-haiku-5-5" and "hello there" in json.dumps(body)


def test_the_request_is_a_structured_one_with_the_routes_limits_and_the_calls_shorter_timeout() -> None:
    sync, transport = gateway()
    ClaudeSafetyClassifier(PlatformModelGateway(sync)).classify("hi", CTX, timeout_s=0.2, permit=ALLOW)
    wire = transport.requests[0]
    assert wire.timeout_s == 0.2 and json.loads(wire.body)["max_tokens"] == ROUTES[SAFETY_ROUTE].max_tokens


@pytest.mark.parametrize("permit", [None, DenyAll()])
def test_without_a_permit_that_covers_the_purpose_nothing_reaches_the_wire(permit: object) -> None:
    sync, transport = gateway()
    reply = ClaudeInputClassifier(PlatformModelGateway(sync)).classify(RedactedText("hi"), CTX, timeout_s=0.8, permit=permit)
    assert reply == ClassifierFailure(FailureKind.NOT_PERMITTED) and transport.requests == []


def test_the_gateway_asks_the_permit_again_for_the_routes_own_purpose() -> None:
    asked: list[str] = []

    class Spy:
        def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
            asked.append(purpose)
            return True

    sync, _ = gateway()
    ClaudeSafetyClassifier(PlatformModelGateway(sync)).classify("hi", CTX, timeout_s=0.2, permit=Spy())
    assert asked == ["lesson", "lesson"]  # the adapter's own check, then the gateway's


# --- typed failures -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "expected"), [
    (GatewayKind.TIMEOUT, FailureKind.TIMEOUT), (GatewayKind.REFUSED, FailureKind.REFUSAL), (GatewayKind.NOT_PERMITTED, FailureKind.NOT_PERMITTED),
    (GatewayKind.BAD_REPLY, FailureKind.MALFORMED), (GatewayKind.TRUNCATED, FailureKind.MALFORMED),
    (GatewayKind.UNAVAILABLE, FailureKind.ERROR), (GatewayKind.RATE_LIMITED, FailureKind.ERROR), (GatewayKind.AUTH, FailureKind.ERROR),
    (GatewayKind.REJECTED, FailureKind.ERROR), (GatewayKind.GEO_MISMATCH, FailureKind.ERROR), (GatewayKind.UNKNOWN_ROUTE, FailureKind.ERROR),
    (GatewayKind.NOT_RECORDED, FailureKind.ERROR), (GatewayKind.INTERNAL, FailureKind.ERROR)])
def test_every_typed_failure_of_the_gateway_is_a_classifier_failure_of_the_same_meaning(kind: GatewayKind, expected: FailureKind) -> None:
    assert failure_kind(ModelFailure(kind, "safety.input_classifier")) is expected
    scripted = ScriptedSyncModel(default=ModelFailure(kind, "safety.input_classifier"))
    reply = ClaudeSafetyClassifier(PlatformModelGateway(scripted)).classify("hi", CTX, timeout_s=0.2, permit=ALLOW)
    assert reply == ClassifierFailure(expected)


def test_a_transport_that_times_out_or_a_refusal_on_the_wire_reaches_the_classifier_as_such() -> None:
    sync, _ = gateway(TransportError("timeout"))
    assert ClaudeSafetyClassifier(PlatformModelGateway(sync)).classify("hi", CTX, timeout_s=0.2, permit=ALLOW) == ClassifierFailure(FailureKind.TIMEOUT)
    refused, _ = gateway(WireResponse(200, message_body("", model="claude-haiku-5-5", stop_reason="refusal")))
    assert ClaudeSafetyClassifier(PlatformModelGateway(refused)).classify("hi", CTX, timeout_s=0.2, permit=ALLOW) == ClassifierFailure(FailureKind.REFUSAL)


@pytest.mark.parametrize("raised", [RuntimeError("the gateway broke"), TimeoutError("slow")])
def test_a_gateway_that_raises_is_an_error_never_an_escape(raised: BaseException) -> None:
    class Broken:
        def complete(self, request: object, *, permit: object = None) -> object:
            raise raised

    assert PlatformModelGateway(Broken()).complete_structured(  # type: ignore[arg-type]
        route=INPUT_ROUTE, system="s", user="u", schema={"type": "object"}, timeout_s=1.0).kind is FailureKind.ERROR  # type: ignore[union-attr]


def test_a_request_the_gateway_cannot_take_and_an_answer_it_does_not_know_are_errors() -> None:
    sync, _ = gateway()
    bridge = PlatformModelGateway(sync)
    assert bridge.complete_structured(route=INPUT_ROUTE, system="s", user="  ", schema={"type": "object"}, timeout_s=1.0).kind is FailureKind.ERROR  # type: ignore[union-attr]

    class Strange:
        def complete(self, request: object, *, permit: object = None) -> object:
            return "text"

    assert PlatformModelGateway(Strange()).complete_structured(  # type: ignore[arg-type]
        route=INPUT_ROUTE, system="s", user="u", schema={"type": "object"}, timeout_s=1.0).kind is FailureKind.ERROR  # type: ignore[union-attr]


# --- record and replay (`009` FR-PLT-5; `007` EVL-P2) ------------------------------------------------------------------------------


def test_a_recorded_classification_is_replayed_without_a_key_a_network_or_a_prompt_on_disk(tmp_path: Path) -> None:
    canary = "a synthetic canary sentence about a purple elephant"
    live = ScriptedSyncModel(default=answer_label)
    recording = SyncRecordingModel(live, JsonRecordings(tmp_path, {"SOCRATIC_AI_TUTOR_ENV": "development"}))
    first = ClaudeSafetyClassifier(PlatformModelGateway(recording)).classify(canary, CTX, timeout_s=0.2, permit=ALLOW)
    files = sorted(tmp_path.glob("*.json"))
    assert first == RawReply(LABEL) and len(files) == 1 and canary not in files[0].read_text(encoding="utf-8")  # the request is a hash, not stored
    replay = SyncReplayModel(load_recordings(tmp_path))
    again = ClaudeSafetyClassifier(PlatformModelGateway(replay)).classify(canary, CTX, timeout_s=0.2, permit=ALLOW)
    assert again == first and replay.missed == [] and replay.unused() == frozenset()
    other = ClaudeSafetyClassifier(PlatformModelGateway(replay)).classify("a draft nobody recorded", CTX, timeout_s=0.2, permit=ALLOW)
    assert other == ClassifierFailure(FailureKind.ERROR) and len(replay.missed) == 1  # an unrecorded call is a failure, never a guess
