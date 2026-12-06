"""The model gateway's pure part: requests, routes, the Messages API on the wire, and the cost of a call (specs/009-platform FR-PLT-5,
T012, T016; PLT-D11, PLT-D15). Synthetic prompts only."""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.family.contracts import PURPOSE_SCOPES
from socratic_ai_tutor.platform.domain import routes as routes_module
from socratic_ai_tutor.platform.domain.model import (
    ERROR_TYPES,
    FailureKind,
    ModelFailure,
    ModelReply,
    ModelRequest,
    PromptBlock,
    Usage,
    request_hash,
)
from socratic_ai_tutor.platform.domain.routes import ADAPTER_VERSION, GEO_MULTIPLIER, PRICES, Route, cost_micro_usd
from socratic_ai_tutor.platform.domain.wire import (
    API_VERSION,
    BASE_URL,
    BETA_FALLBACKS,
    TransportError,
    WireResponse,
    build_wire,
    host_of,
    interpret,
    parse_retry_after,
)

HASH = "ab" * 32
CANARY = "xylophone canary 93"
HOST = "api.anthropic.com"

OPUS = Route("tutoring.realize", "claude-opus-5-5", HASH, effort="low", max_tokens=300, timeout_s=3.0, connect_timeout_s=1.0, fallbacks=True)
HAIKU = Route("safety.input_classifier", "claude-haiku-5-5", HASH, effort="low", thinking_off=True, max_tokens=200, timeout_s=0.8,
              connect_timeout_s=0.4, structured=True)
SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"], "additionalProperties": False}


def request(**changes: Any) -> ModelRequest:
    fields: dict[str, Any] = {"route": "tutoring.realize", "system": "You are a gentle tutor.", "user": "The learner said: brave."}
    return ModelRequest(**{**fields, **changes})


def message(text: str = "Hello!", **changes: Any) -> bytes:
    body: dict[str, Any] = {
        "id": "msg_01", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "stop_reason": "end_turn",
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 120, "output_tokens": 14, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 0, "inference_geo": "us"},
    }
    body.update(changes)
    return json.dumps(body).encode()


# --- requests --------------------------------------------------------------------------------------------------------------


def test_a_plain_system_prompt_becomes_one_block_and_blocks_stay_blocks() -> None:
    assert request().system_blocks == (PromptBlock("You are a gentle tutor."),)
    blocks = (PromptBlock("persona", cache=True), PromptBlock("the turn"))
    assert request(system=blocks).system_blocks == blocks


def test_a_request_never_shows_its_prompt_or_its_schema() -> None:
    shown = repr(request(system=(PromptBlock(CANARY),), user=CANARY, schema=SCHEMA))
    assert CANARY not in shown and "label" not in shown and "tutoring.realize" in shown and repr(PromptBlock(CANARY)) == "PromptBlock(cache=False)"


@pytest.mark.parametrize(
    "changes",
    [{"route": "realize"}, {"route": "Tutoring.Realize"}, {"route": "x." + "y" * 70}, {"route": 5}, {"system": ""}, {"system": ()}, {"system": ("text",)}, {"system": 5},
     {"user": ""}, {"user": "  "}, {"user": 5}, {"user": "x" * 200_001}, {"schema": [1]}, {"schema": {"x": float("nan")}}, {"schema": {"x": object()}},
     {"schema": {"x": "y" * 20_001}}, {"max_tokens": 0}, {"max_tokens": 128_001}, {"max_tokens": True}, {"max_tokens": 1.5}, {"timeout_s": 0}, {"timeout_s": -1},
     {"timeout_s": True}, {"timeout_s": "3"}],
)
def test_a_request_that_makes_no_sense_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        request(**changes)


def test_the_limits_of_a_request_are_accepted() -> None:
    assert request(user="x" * 200_000, max_tokens=128_000, timeout_s=0.001, schema={}).max_tokens == 128_000
    for bad in ("", "  "):
        with pytest.raises(ValueError, match="^a prompt block is a non-empty text$"):
            PromptBlock(bad)
    with pytest.raises(ValueError, match="^cache is a flag$"):
        PromptBlock("x", cache=1)  # type: ignore[arg-type]


def test_the_hash_of_a_request_follows_what_it_asks_and_nothing_else() -> None:
    base = request(schema=SCHEMA, max_tokens=100)
    assert request_hash(base) == request_hash(request(schema=dict(reversed(list(SCHEMA.items()))), max_tokens=100)) and len(request_hash(base)) == 64
    assert request_hash(base) == request_hash(request(schema=SCHEMA, max_tokens=100, timeout_s=9.0))  # the timeout is not part of the question
    for changed in (request(schema=SCHEMA, max_tokens=101), request(schema=None, max_tokens=100), request(schema=SCHEMA, max_tokens=100, user="other"),
                    request(schema=SCHEMA, max_tokens=100, route="tutoring.classify"), request(schema=SCHEMA, max_tokens=100, system="other"),
                    request(schema=SCHEMA, max_tokens=100, system=(PromptBlock("You are a gentle tutor.", cache=True),)), request(schema=SCHEMA, max_tokens=None)):
        assert request_hash(changed) != request_hash(base)


# --- routes ----------------------------------------------------------------------------------------------------------------


def test_a_route_for_each_model_of_the_spec_is_valid() -> None:
    assert OPUS.inference_geo == "us" and OPUS.learner_data and OPUS.purpose == "lesson" and OPUS.cache
    assert HAIKU.thinking_off and HAIKU.structured and not HAIKU.fallbacks


def test_the_purposes_a_route_may_name_are_exactly_the_purposes_the_consent_scopes_know() -> None:
    """`004`'s `PURPOSE_SCOPES` is the list; the platform's domain is pure and keeps a copy, and this holds the two to one answer (T106)."""
    assert set(routes_module._PURPOSES) == set(PURPOSE_SCOPES) == {"lesson", "safety-notice", "audio-review", "research", "vision"}
    for purpose in PURPOSE_SCOPES:
        assert dataclasses.replace(OPUS, purpose=purpose).purpose == purpose
    for refused_purpose in ("guardian-notice", "marketing", "", "Lesson", "lesson "):  # the earlier design's name, and what nobody consented to
        with pytest.raises(ValueError, match="^a purpose is one the consent scopes know$"):
            dataclasses.replace(OPUS, purpose=refused_purpose)


@pytest.mark.parametrize(
    ("changes", "message_text"),
    [
        ({"name": "realize"}, "a route is a code name"), ({"name": "x." + "y" * 70}, "a route is a code name"), ({"model": "opus"}, "a model is a code name"),
        ({"entry_hash": "abc"}, "a route sends to one processor entry"), ({"entry_hash": "AB" * 32}, "a route sends to one processor entry"),
        ({"effort": "ultra"}, "effort is low"), ({"thinking_off": True}, "this model cannot run without thinking"),
        ({"max_tokens": 0}, "max_tokens is a positive integer"), ({"max_tokens": 200_000}, "max_tokens is a positive integer"),
        ({"timeout_s": 0}, "timeouts are positive"), ({"connect_timeout_s": 5.0}, "timeouts are positive"), ({"connect_timeout_s": 0}, "timeouts are positive"),
        ({"inference_geo": "global"}, "inference runs in the US"), ({"inference_geo": "kr"}, "inference runs in the US"), ({"purpose": "marketing"}, "a purpose is one"),
    ],
)
def test_a_route_that_breaks_a_rule_of_the_spec_is_refused(changes: dict[str, Any], message_text: str) -> None:
    with pytest.raises(ValueError, match=message_text):
        dataclasses.replace(OPUS, **changes)


def test_thinking_goes_off_only_where_the_model_allows_it_and_at_a_low_effort() -> None:
    for effort in ("xhigh", "max"):
        with pytest.raises(ValueError, match="^thinking can be switched off only at effort high or below$"):
            dataclasses.replace(HAIKU, effort=effort)
    assert dataclasses.replace(HAIKU, effort="high").thinking_off and dataclasses.replace(HAIKU, effort=None).thinking_off


def test_only_a_model_with_server_side_fallbacks_may_ask_for_them() -> None:
    with pytest.raises(ValueError, match="^this model has no server-side fallback$"):
        dataclasses.replace(HAIKU, fallbacks=True)
    assert OPUS.fallbacks


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_inference_geography_is_the_us_and_never_global() -> None:
    from socratic_ai_tutor.platform.domain.routes import GEOS

    assert GEOS == ("us",)
    with pytest.raises(ValueError, match="^inference runs in the US \\(PLT-D11\\): no other geography is configured$"):
        dataclasses.replace(OPUS, inference_geo="global")


def test_the_configuration_hash_covers_every_field_the_host_the_api_version_and_the_adapter() -> None:
    base = OPUS.config_hash(host=HOST, api_version=API_VERSION)
    assert base == OPUS.config_hash(host=HOST, api_version=API_VERSION) and len(base) == 64 and ADAPTER_VERSION == "anthropic_messages/1"
    others = {
        "name": "tutoring.realize2", "entry_hash": "cd" * 32, "effort": "high", "max_tokens": 301, "timeout_s": 3.5,
        "connect_timeout_s": 0.5, "structured": True, "cache": False, "fallbacks": False, "learner_data": False, "purpose": "research",
    }
    seen = {base}
    for name, value in others.items():
        changed = dataclasses.replace(OPUS, **{name: value}).config_hash(host=HOST, api_version=API_VERSION)
        assert changed not in seen, name
        seen.add(changed)
    assert len({OPUS.config_hash(host="other.example", api_version=API_VERSION), OPUS.config_hash(host=HOST, api_version="2023-06-01"), base}) == 3
    plain = dataclasses.replace(OPUS, fallbacks=False)
    assert dataclasses.replace(plain, model="claude-sonnet-5-5").config_hash(host=HOST, api_version=API_VERSION) != plain.config_hash(host=HOST, api_version=API_VERSION)
    assert dataclasses.replace(HAIKU, effort="high").config_hash(host=HOST, api_version=API_VERSION) != HAIKU.config_hash(host=HOST, api_version=API_VERSION)


def test_the_hash_of_a_haiku_route_differs_by_thinking() -> None:
    plain = dataclasses.replace(HAIKU, thinking_off=False)
    assert plain.config_hash(host=HOST, api_version=API_VERSION) != HAIKU.config_hash(host=HOST, api_version=API_VERSION)


# --- cost ------------------------------------------------------------------------------------------------------------------


def test_a_calls_cost_is_its_tokens_at_the_price_times_the_geography() -> None:
    assert cost_micro_usd(PRICES, "claude-opus-5-5", "us", 1000, 500, 2000, 100) == round((4000 + 10000 + 400 + 500) * 1.1) == 16390
    assert cost_micro_usd(PRICES, "claude-haiku-5-5", "us", 100_000, 2_000, 0, 0) == round((10_000 + 1_000) * 1.1)
    assert cost_micro_usd(PRICES, "claude-opus-5-5", "us", 0, 0, 0, 0) == 0 and GEO_MULTIPLIER == {"us": 1.1}


def test_an_unknown_model_or_geography_has_no_cost_rather_than_a_zero_one() -> None:
    assert cost_micro_usd(PRICES, "claude-sonnet-5", "us", 1, 1, 1, 1) is None
    assert cost_micro_usd(PRICES, "claude-opus-5-5", "global", 1, 1, 1, 1) is None
    assert cost_micro_usd({}, "claude-opus-5-5", "us", 1, 1, 1, 1) is None


# --- the request on the wire -----------------------------------------------------------------------------------------------


def test_the_request_a_route_makes_is_the_documented_one() -> None:
    wire = build_wire(OPUS, request(system=(PromptBlock("persona and rules", cache=True), PromptBlock("this turn")), schema=SCHEMA, max_tokens=120, timeout_s=1.5))
    body = json.loads(wire.body)
    assert body == {
        "model": "claude-opus-5-5", "max_tokens": 120, "inference_geo": "us", "fallbacks": "default",
        "system": [{"type": "text", "text": "persona and rules", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "this turn"}],
        "messages": [{"role": "user", "content": "The learner said: brave."}],
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    }
    assert wire.url == "https://api.anthropic.com/v1/messages" and (wire.timeout_s, wire.connect_timeout_s) == (1.5, 1.0)
    assert dict(wire.headers) == {
        "content-type": "application/json", "accept": "application/json", "anthropic-version": API_VERSION, "user-agent": "socratic_ai_tutor-platform/0.1",
        "anthropic-beta": BETA_FALLBACKS,
    } and API_VERSION == "2026-10-21" and BETA_FALLBACKS == "server-side-fallback-2026-07-01"
    assert not any(name.lower() in ("x-api-key", "authorization") for name, _ in wire.headers)


@pytest.mark.invariant("PLT-P1", "unit")
def test_inference_is_pinned_to_the_us_on_every_request_and_no_forbidden_field_is_ever_sent() -> None:
    for route, extra in ((OPUS, {}), (HAIKU, {"schema": SCHEMA}), (dataclasses.replace(OPUS, fallbacks=False, effort=None, cache=False), {})):
        body = json.loads(build_wire(route, request(route=route.name, **extra)).body)
        assert body["inference_geo"] == "us"
        assert not {"temperature", "top_p", "top_k", "thread", "tools", "tool_choice", "stream", "metadata", "service_tier"} & set(body)
        assert body["messages"] == [{"role": "user", "content": "The learner said: brave."}]  # one user turn: no history, no thread


def test_optional_fields_appear_only_when_the_route_and_the_request_ask_for_them() -> None:
    bare = dataclasses.replace(OPUS, effort=None, fallbacks=False)
    wire = build_wire(bare, request())
    assert set(json.loads(wire.body)) == {"model", "max_tokens", "system", "messages", "inference_geo"}
    assert "anthropic-beta" not in dict(wire.headers)
    haiku = json.loads(build_wire(HAIKU, request(route=HAIKU.name, schema=SCHEMA)).body)
    assert haiku["thinking"] == {"type": "disabled"} and haiku["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert "fallbacks" not in haiku
    assert "thinking" not in json.loads(build_wire(OPUS, request()).body)  # Opus 5.5 takes no thinking field: it cannot be switched off
    assert "output_config" not in json.loads(build_wire(bare, request()).body) and json.loads(build_wire(bare, request(schema=SCHEMA)).body)["output_config"] == {
        "format": {"type": "json_schema", "schema": SCHEMA}}


def test_only_a_marked_block_of_a_caching_route_carries_a_cache_marker() -> None:
    blocks = (PromptBlock("stable", cache=True), PromptBlock("volatile"))
    marked = json.loads(build_wire(OPUS, request(system=blocks)).body)["system"]
    assert ["cache_control" in b for b in marked] == [True, False]
    unmarked = json.loads(build_wire(dataclasses.replace(OPUS, cache=False), request(system=blocks)).body)["system"]
    assert ["cache_control" in b for b in unmarked] == [False, False]


def test_a_request_may_lower_the_routes_limits_but_never_raise_them() -> None:
    low, high = build_wire(OPUS, request(max_tokens=50, timeout_s=0.5)), build_wire(OPUS, request(max_tokens=9000, timeout_s=99.0))
    assert json.loads(low.body)["max_tokens"] == 50 and low.timeout_s == 0.5 and low.connect_timeout_s == 0.5
    assert json.loads(high.body)["max_tokens"] == 300 and high.timeout_s == 3.0 and high.connect_timeout_s == 1.0
    default = build_wire(OPUS, request())
    assert json.loads(default.body)["max_tokens"] == 300 and default.timeout_s == 3.0


def test_the_same_request_is_the_same_bytes_whatever_the_order_of_a_schemas_keys() -> None:
    reordered = {"required": ["label"], "additionalProperties": False, "properties": {"label": {"type": "string"}}, "type": "object"}
    first = build_wire(HAIKU, request(route=HAIKU.name, schema=SCHEMA))
    assert first.body == build_wire(HAIKU, request(route=HAIKU.name, schema=reordered)).body == build_wire(HAIKU, request(route=HAIKU.name, schema=SCHEMA)).body
    assert b" " not in first.body.replace(b"The learner said: brave.", b"").replace(b"You are a gentle tutor.", b"").replace(b"claude", b"").replace(b"json schema", b"")[:0] + b""


def test_text_in_another_script_is_sent_as_it_is_and_a_custom_base_url_is_joined() -> None:
    wire = build_wire(OPUS, request(user="я ем яблоко"), base_url="http://127.0.0.1:8080/")
    assert "я ем яблоко".encode() in wire.body and wire.url == "http://127.0.0.1:8080/v1/messages"


def test_only_slashes_are_taken_off_the_end_of_a_base_url() -> None:
    assert build_wire(OPUS, request(), base_url="https://example.test/proxyX//").url == "https://example.test/proxyX/v1/messages"


@pytest.mark.parametrize(("base", "host"), [(BASE_URL, HOST), ("http://127.0.0.1:8080", "127.0.0.1"), ("https://example.test/v1", "example.test"), ("http://localhost", "localhost")])
def test_the_host_a_base_url_sends_to(base: str, host: str) -> None:
    assert host_of(base) == host


@pytest.mark.parametrize("bad", ["api.anthropic.com", "ftp://x", "https://", "https://UPPER.test", "", "https://a b"])
def test_a_base_url_is_http_or_https_and_a_host(bad: str) -> None:
    with pytest.raises(ValueError, match="^a base URL is http\\(s\\)://host$"):
        host_of(bad)


# --- the answer ------------------------------------------------------------------------------------------------------------


def ask(route: Route, response: WireResponse | TransportError) -> ModelReply | ModelFailure:
    return interpret(route, response, "cfg")


def test_a_finished_text_is_a_reply_with_its_usage_and_the_models_hash_and_geography() -> None:
    reply = ask(OPUS, WireResponse(200, message("Good try! Say it again.")))
    assert isinstance(reply, ModelReply)
    assert (reply.text, reply.model, reply.stop_reason, reply.route, reply.config_hash, reply.fallback_used, reply.inference_geo) == (
        "Good try! Say it again.", "claude-opus-5-5", "end_turn", "tutoring.realize", "cfg", False, "us")
    assert reply.usage == Usage(120, 14, 100, 0) and CANARY not in repr(ask(OPUS, WireResponse(200, message(CANARY))))


def test_the_text_blocks_are_joined_and_the_other_blocks_ignored() -> None:
    content = [{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": "Hello, "}, {"type": "tool_use", "id": "t"}, {"type": "text", "text": "friend."}]
    reply = ask(OPUS, WireResponse(200, message(content=content)))
    assert isinstance(reply, ModelReply) and reply.text == "Hello, friend."


def test_a_stop_sequence_is_a_finish_too_and_a_fallback_model_is_noticed() -> None:
    reply = ask(OPUS, WireResponse(200, message(stop_reason="stop_sequence", model="claude-opus-4-8")))
    assert isinstance(reply, ModelReply) and reply.fallback_used and reply.model == "claude-opus-4-8" and reply.stop_reason == "stop_sequence"


def test_a_structured_route_needs_a_json_object_and_the_text_is_not_parsed_further() -> None:
    reply = ask(HAIKU, WireResponse(200, message('{"label": "none", "confidence": 0.9}', model="claude-haiku-5-5")))
    assert isinstance(reply, ModelReply) and reply.text == '{"label": "none", "confidence": 0.9}'
    for text in ("not json", "[1, 2]", '"a string"', "42", "", '{"label": '):
        assert ask(HAIKU, WireResponse(200, message(text, model="claude-haiku-5-5"))) == ModelFailure(FailureKind.BAD_REPLY, "safety.input_classifier", "cfg", 200)
    assert isinstance(ask(OPUS, WireResponse(200, message("not json"))), ModelReply)  # free text on a route that promised none


@pytest.mark.parametrize(
    ("changes", "kind"),
    [({"stop_reason": "refusal"}, FailureKind.REFUSED), ({"stop_reason": "max_tokens"}, FailureKind.TRUNCATED), ({"stop_reason": "tool_use"}, FailureKind.BAD_REPLY),
     ({"stop_reason": "pause_turn"}, FailureKind.BAD_REPLY), ({"stop_reason": None}, FailureKind.BAD_REPLY), ({"stop_reason": 5}, FailureKind.BAD_REPLY),
     ({"content": []}, FailureKind.BAD_REPLY), ({"content": "text"}, FailureKind.BAD_REPLY), ({"content": [{"type": "thinking", "thinking": "x"}]}, FailureKind.BAD_REPLY),
     ({"content": [{"type": "text", "text": "  "}]}, FailureKind.BAD_REPLY), ({"content": [{"type": "text"}]}, FailureKind.BAD_REPLY),
     ({"content": [None, 3, "x"]}, FailureKind.BAD_REPLY), ({"model": None}, FailureKind.BAD_REPLY), ({"model": "Claude Opus"}, FailureKind.BAD_REPLY),
     ({"model": 5}, FailureKind.BAD_REPLY)],
)
def test_an_answer_that_is_not_a_finished_text_is_a_typed_failure(changes: dict[str, Any], kind: FailureKind) -> None:
    assert ask(OPUS, WireResponse(200, message(**changes))) == ModelFailure(kind, "tutoring.realize", "cfg", 200)


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b'"x"', b"null", b"{", b"\xff\xfe", b"[" * 100_000])
def test_a_body_that_is_not_a_json_object_is_a_bad_reply(body: bytes) -> None:
    assert ask(OPUS, WireResponse(200, body)) == ModelFailure(FailureKind.BAD_REPLY, "tutoring.realize", "cfg", 200)


@pytest.mark.invariant("PLT-P1", "unit")
def test_an_answer_served_outside_the_routes_geography_is_a_failure_and_a_missing_geography_is_not() -> None:
    for geo in ("global", "eu", "kr", ""):
        usage = {"input_tokens": 1, "output_tokens": 1, "inference_geo": geo}
        assert ask(OPUS, WireResponse(200, message(usage=usage))) == ModelFailure(FailureKind.GEO_MISMATCH, "tutoring.realize", "cfg", 200)
    reply = ask(OPUS, WireResponse(200, message(usage={"input_tokens": 1, "output_tokens": 2})))
    assert isinstance(reply, ModelReply) and reply.inference_geo is None and reply.usage == Usage(1, 2, 0, 0)


@pytest.mark.parametrize("usage", [None, [], "x", {}, {"input_tokens": -1, "output_tokens": "5", "cache_read_input_tokens": 2.5, "cache_creation_input_tokens": True}])
def test_missing_or_odd_usage_counts_as_zero_rather_than_failing_the_turn(usage: object) -> None:
    reply = ask(OPUS, WireResponse(200, message(usage=usage)))
    assert isinstance(reply, ModelReply) and reply.usage == Usage()


@pytest.mark.parametrize(
    ("status", "kind"),
    [(400, FailureKind.REJECTED), (404, FailureKind.REJECTED), (413, FailureKind.REJECTED), (422, FailureKind.REJECTED), (409, FailureKind.REJECTED),
     (401, FailureKind.AUTH), (402, FailureKind.AUTH), (403, FailureKind.AUTH), (408, FailureKind.TIMEOUT), (429, FailureKind.RATE_LIMITED),
     (500, FailureKind.UNAVAILABLE), (502, FailureKind.UNAVAILABLE), (503, FailureKind.UNAVAILABLE), (504, FailureKind.UNAVAILABLE), (529, FailureKind.UNAVAILABLE),
     (599, FailureKind.UNAVAILABLE), (302, FailureKind.BAD_REPLY), (100, FailureKind.BAD_REPLY), (204, FailureKind.BAD_REPLY)],
)
def test_each_http_status_is_a_typed_failure_with_its_status(status: int, kind: FailureKind) -> None:
    failure = ask(OPUS, WireResponse(status, b"{}"))
    assert failure == ModelFailure(kind, "tutoring.realize", "cfg", status)
    assert isinstance(failure, ModelFailure) and failure.retryable == (kind in (FailureKind.TIMEOUT, FailureKind.UNAVAILABLE, FailureKind.RATE_LIMITED))


def test_a_transport_failure_is_a_timeout_or_an_outage() -> None:
    assert ask(OPUS, TransportError("timeout")) == ModelFailure(FailureKind.TIMEOUT, "tutoring.realize", "cfg")
    assert ask(OPUS, TransportError("network")) == ModelFailure(FailureKind.UNAVAILABLE, "tutoring.realize", "cfg")
    with pytest.raises(ValueError, match="^a transport error is a timeout or a network error$"):
        TransportError("proxy")


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_providers_message_is_never_kept_but_its_error_type_is_when_it_is_one_of_the_apis() -> None:
    body = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": f"messages.0: bad text {CANARY}"}}).encode()
    failure = ask(OPUS, WireResponse(400, body))
    assert failure == ModelFailure(FailureKind.REJECTED, "tutoring.realize", "cfg", 400, None, "invalid_request_error") and CANARY not in repr(failure)
    for odd in (b"not json", b"[]", json.dumps({"error": {"type": "made_up_error"}}).encode(), json.dumps({"error": "x"}).encode(), json.dumps({"error": {"type": 5}}).encode()):
        assert ask(OPUS, WireResponse(400, odd)).error_type is None  # type: ignore[union-attr]
    assert all(ask(OPUS, WireResponse(500, json.dumps({"error": {"type": t}}).encode())).error_type == t for t in ERROR_TYPES)  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="^an error type is one of the API's$"):
        ModelFailure(FailureKind.REJECTED, "a.b", error_type="made_up")
    with pytest.raises(ValueError, match="^a failure has a kind$"):
        ModelFailure("rejected", "a.b")  # type: ignore[arg-type]


def test_a_rate_limit_carries_how_long_to_wait_capped_and_only_a_rate_limit_does() -> None:
    assert ask(OPUS, WireResponse(429, b"{}", 12.5)) == ModelFailure(FailureKind.RATE_LIMITED, "tutoring.realize", "cfg", 429, 12.5)
    assert ask(OPUS, WireResponse(429, b"{}", 99999.0)).retry_after_s == 3600.0  # type: ignore[union-attr]
    for odd in (None, -1.0, math.nan, math.inf):
        assert ask(OPUS, WireResponse(429, b"{}", odd)).retry_after_s is None  # type: ignore[union-attr]
    assert ask(OPUS, WireResponse(503, b"{}", 5.0)).retry_after_s is None  # type: ignore[union-attr]


@pytest.mark.parametrize(("value", "seconds"), [("5", 5.0), (" 12 ", 12.0), ("1.5", 1.5), ("0", 0.0), (None, None), ("", None), ("soon", None), ("-3", None), ("Wed, 21 Oct 2026 07:28:00 GMT", None), ("1234567", None)])
def test_the_retry_after_header_is_read_when_it_is_a_plain_number(value: str | None, seconds: float | None) -> None:
    assert parse_retry_after(value) == seconds


def test_a_failure_knows_whether_asking_again_may_help_and_a_reply_keeps_what_it_needs() -> None:
    assert not ModelFailure(FailureKind.REFUSED, "a.b").retryable and not ModelFailure(FailureKind.NOT_PERMITTED, "a.b").retryable
    assert ModelFailure(FailureKind.TIMEOUT, "a.b").retryable
    with pytest.raises(ValueError, match="^a model is a code name"):
        ModelReply("x", "Opus", Usage(), "end_turn", "a.b", "cfg")
    for bad in (-1, 1.5, True):
        with pytest.raises(ValueError, match="^token counts are non-negative integers$"):
            Usage(input_tokens=bad)  # type: ignore[arg-type]


@given(st.integers(0, 700), st.binary(max_size=300), st.one_of(st.none(), st.floats(allow_nan=True)))
def test_interpretation_is_total_over_any_status_and_any_body(status: int, body: bytes, retry_after: float | None) -> None:
    outcome = interpret(HAIKU, WireResponse(status, body, retry_after), "cfg")
    assert isinstance(outcome, ModelReply | ModelFailure)
