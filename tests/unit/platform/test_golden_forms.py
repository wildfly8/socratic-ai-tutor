"""The forms the platform fixes in bytes and in text: the collector's configuration, the hash of a route's configuration, the hash of a request, the
request on the wire and the outbox table's DDL (specs/009-platform PLT-D5, PLT-D15, PLT-D20, PLT-D21).

Each expected value is written out here, by hand, from the specification and from the documentation it was checked against (the collector's
processors at pkg.go.dev, the Messages API reference of 2026-11-29), not produced by the code. A change to one of these forms is deliberate and
changes its expected text in the same commit: a route's hash binds a capability benchmark to the exact configuration of a call (`007` EVL-I6),
a request's hash names a recording, and the collector's configuration is what stands between a library's attributes and the backend (PLT-P1 S3).
"""

from __future__ import annotations

import hashlib
import json

import pytest

from socratic_ai_tutor.platform.domain.collector import check_collector_config, render_collector_config, to_text
from socratic_ai_tutor.platform.domain.model import ModelRequest, PromptBlock, request_hash
from socratic_ai_tutor.platform.domain.outbox import outbox_ddl
from socratic_ai_tutor.platform.domain.routes import ADAPTER_VERSION, Route
from socratic_ai_tutor.platform.domain.wire import API_VERSION, BETA_FALLBACKS, build_wire

HOST, VERSION = "api.anthropic.com", "2026-10-21"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the collector -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_collectors_configuration_is_exactly_this_for_an_allow_list() -> None:
    redaction = {"allow_all_keys": False, "allowed_keys": ["socratic.count", "socratic.node"], "summary": "silent"}
    log_body = {
        "error_mode": "ignore",
        "log_statements": [{
            "context": "log",
            "statements": ['set(body, "dropped") where not (IsString(body) and IsMatch(body, "^[a-z]+([.][a-z_]+)+$"))'],
        }],
    }
    expected = {
        "receivers": {"otlp": {"protocols": {"grpc": {"endpoint": "0.0.0.0:4317"}, "http": {"endpoint": "0.0.0.0:4318"}}}},
        "processors": {
            "memory_limiter": {"check_interval": "1s", "limit_percentage": 75, "spike_limit_percentage": 20},
            "redaction": redaction,
            "transform/log_body": log_body,
            "batch": {},
        },
        "exporters": {"otlphttp": {"endpoint": "${env:TELEMETRY_BACKEND_ENDPOINT}"}},
        "service": {"pipelines": {
            "traces": {"receivers": ["otlp"], "processors": ["memory_limiter", "redaction", "batch"], "exporters": ["otlphttp"]},
            "metrics": {"receivers": ["otlp"], "processors": ["memory_limiter", "redaction", "batch"], "exporters": ["otlphttp"]},
            "logs": {
                "receivers": ["otlp"], "processors": ["memory_limiter", "redaction", "transform/log_body", "batch"], "exporters": ["otlphttp"],
            },
        }},
    }
    config = render_collector_config(["socratic.node", "socratic.count"])
    assert config == expected and check_collector_config(config) == ()


# The production allow-list, written out by hand from the registry as reviewed (T104): a key that joins `KEYS` joins the collector's allow-list in
# the same change, and this is where a reviewer sees it as bytes. `socratic.scaffold_level` and `socratic.inquiry_id` are the redefinition's;
# there is no `socratic.language`, `socratic.hint_level` or `socratic.plan_id`.
PRODUCTION_ALLOW_LIST = [
    "socratic.applied", "socratic.attempt", "socratic.attempts", "socratic.bytes", "socratic.cache_read_tokens",
    "socratic.cache_write_tokens", "socratic.cached", "socratic.component", "socratic.confidence", "socratic.connection_id",
    "socratic.context", "socratic.cost_micro_usd", "socratic.count", "socratic.degraded", "socratic.delay_ms", "socratic.duration_ms",
    "socratic.error.frames", "socratic.error.node", "socratic.error.type", "socratic.event_id", "socratic.failure",
    "socratic.fallback", "socratic.guardian_id", "socratic.handler", "socratic.household_id", "socratic.incident_id",
    "socratic.input_tokens", "socratic.inquiry_id", "socratic.kind", "socratic.latency_ms", "socratic.learner_id", "socratic.model",
    "socratic.move", "socratic.node", "socratic.ok", "socratic.outcome", "socratic.output_tokens", "socratic.pending",
    "socratic.permitted", "socratic.phase", "socratic.processor", "socratic.reason", "socratic.request_id", "socratic.retryable",
    "socratic.route", "socratic.rows", "socratic.run_id", "socratic.scaffold_level", "socratic.scope", "socratic.score",
    "socratic.session_id", "socratic.source", "socratic.stage", "socratic.status", "socratic.step", "socratic.timeout_ms",
    "socratic.topic", "socratic.turn_id", "socratic.utterance_id", "socratic.verdict",
]


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_production_collector_allows_exactly_these_sixty_keys() -> None:
    config = render_collector_config()
    assert config["processors"]["redaction"]["allowed_keys"] == PRODUCTION_ALLOW_LIST  # type: ignore[index]
    assert len(PRODUCTION_ALLOW_LIST) == 60 and sorted(set(PRODUCTION_ALLOW_LIST)) == PRODUCTION_ALLOW_LIST
    assert not {"socratic.language", "socratic.hint_level", "socratic.plan_id"} & set(PRODUCTION_ALLOW_LIST)
    assert check_collector_config(config) == ()


def test_the_text_of_a_configuration_is_two_space_json_in_ascii_with_a_final_newline() -> None:
    assert to_text({"b": ["яблоко", 1], "a": {}}) == '{\n  "b": [\n    "\\u044f\\u0431\\u043b\\u043e\\u043a\\u043e",\n    1\n  ],\n  "a": {}\n}\n'
    assert to_text({}) == "{}\n"


# --- a route's configuration -----------------------------------------------------------------------------------------------------------


def test_a_routes_configuration_hash_is_the_sha256_of_its_fields_in_sorted_compact_json() -> None:
    route = Route(
        name="tutoring.realize", model="claude-opus-5-5", entry_hash="ab" * 32, effort="low", max_tokens=300, timeout_s=3.0,
        connect_timeout_s=1.0, fallbacks=True,
    )
    content = (
        '{"adapter":"anthropic_messages/1","api_version":"2026-10-21","host":"api.anthropic.com","route":{"cache":true,'
        '"connect_timeout_s":1.0,"effort":"low","entry_hash":"' + "ab" * 32 + '","fallbacks":true,"inference_geo":"us","learner_data":true,"max_tokens":300,'
        '"model":"claude-opus-5-5","name":"tutoring.realize","purpose":"lesson","structured":false,"thinking_off":false,"timeout_s":3.0}}'
    )
    assert ADAPTER_VERSION == "anthropic_messages/1"
    assert route.config_hash(host=HOST, api_version=VERSION) == sha256(content)
    assert route.config_hash(host="other.example", api_version=VERSION) != sha256(content)  # the host is part of what a call is
    assert route.config_hash(host=HOST, api_version="2026-10-22") != sha256(content)  # and so is the API's version


def test_every_field_of_a_route_changes_its_hash() -> None:
    base = {"name": "tutoring.realize", "model": "claude-opus-5-5", "entry_hash": "ab" * 32}
    reference = Route(**base).config_hash(host=HOST, api_version=VERSION)
    changed = [
        {"name": "tutoring.other"}, {"model": "claude-haiku-5-5"}, {"entry_hash": "cd" * 32}, {"effort": "high"},
        {"thinking_off": True, "model": "claude-haiku-5-5"}, {"max_tokens": 2048}, {"timeout_s": 5.0}, {"connect_timeout_s": 1.5},
        {"structured": True}, {"cache": False}, {"fallbacks": True}, {"learner_data": False}, {"purpose": "safety-notice"},
    ]
    hashes = {Route(**{**base, **change}).config_hash(host=HOST, api_version=VERSION) for change in changed}
    assert len(hashes) == len(changed) and reference not in hashes


# --- a request's hash --------------------------------------------------------------------------------------------------------------------


def test_a_requests_hash_is_the_sha256_of_what_it_asks_in_sorted_compact_json_with_the_words_as_written() -> None:
    request = ModelRequest(
        "tutoring.realize", (PromptBlock("Persona яблоко", cache=True), PromptBlock("Plan")), "Learner said: brave", max_tokens=200, timeout_s=2.0
    )
    content = (
        '{"max_tokens":200,"route":"tutoring.realize","schema":null,"system":[["Persona яблоко",true],["Plan",false]],'
        '"user":"Learner said: brave","v":1}'
    )
    assert request_hash(request) == sha256(content)  # the words are not escaped; the timeout is not what is asked


def test_a_requests_hash_with_a_schema_does_not_depend_on_the_order_of_its_keys() -> None:
    schema = {"type": "object", "properties": {"b": {"type": "string"}, "a": {"type": "number"}}, "required": ["a"]}
    reordered = {"required": ["a"], "properties": {"a": {"type": "number"}, "b": {"type": "string"}}, "type": "object"}
    first = ModelRequest("safety.classify", "System", "User яблоко", schema=schema, max_tokens=50)
    second = ModelRequest("safety.classify", "System", "User яблоко", schema=reordered, max_tokens=50)
    content = (
        '{"max_tokens":50,"route":"safety.classify","schema":{"properties":{"a":{"type":"number"},"b":{"type":"string"}},"required":["a"],'
        '"type":"object"},"system":[["System",false]],"user":"User яблоко","v":1}'
    )
    assert request_hash(first) == request_hash(second) == sha256(content)


# --- the request on the wire ---------------------------------------------------------------------------------------------------------------


def test_the_request_on_the_wire_is_exactly_this_for_an_opus_route_with_fallbacks_and_cached_blocks() -> None:
    route = Route(
        name="tutoring.realize", model="claude-opus-5-5", entry_hash="ab" * 32, effort="low", max_tokens=300, timeout_s=3.0,
        connect_timeout_s=1.0, fallbacks=True,
    )
    request = ModelRequest(
        "tutoring.realize", (PromptBlock("Persona яблоко", cache=True), PromptBlock("Plan")), "Learner said: brave", max_tokens=200, timeout_s=2.0
    )
    wire = build_wire(route, request, base_url="https://api.anthropic.com/")
    assert wire.url == "https://api.anthropic.com/v1/messages"  # one slash, whatever the base URL ends with
    assert wire.body.decode("utf-8") == (
        '{"fallbacks":"default","inference_geo":"us","max_tokens":200,"messages":[{"content":"Learner said: brave","role":"user"}],'
        '"model":"claude-opus-5-5","output_config":{"effort":"low"},"system":[{"cache_control":{"type":"ephemeral"},"text":"Persona яблоко",'
        '"type":"text"},{"text":"Plan","type":"text"}]}'
    )
    assert wire.headers == (
        ("content-type", "application/json"), ("accept", "application/json"), ("anthropic-version", API_VERSION),
        ("user-agent", "socratic_ai_tutor-platform/0.1"), ("anthropic-beta", BETA_FALLBACKS),
    )
    assert (wire.timeout_s, wire.connect_timeout_s) == (2.0, 1.0)  # the request's timeout, as it is shorter than the route's
    assert "x-api-key" not in dict(wire.headers) and "authorization" not in dict(wire.headers)  # the transport adds the key


def test_the_request_on_the_wire_for_a_structured_haiku_route_has_a_format_a_disabled_thinking_and_no_fallbacks() -> None:
    route = Route(
        name="safety.classify", model="claude-haiku-5-5", entry_hash="ab" * 32, effort="medium", thinking_off=True, structured=True,
        max_tokens=64, timeout_s=1.5, connect_timeout_s=0.5, cache=False,
    )
    schema = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]}
    request = ModelRequest("safety.classify", (PromptBlock("Classify.", cache=True),), "What the learner said", schema=schema)
    wire = build_wire(route, request)
    assert wire.body.decode("utf-8") == (
        '{"inference_geo":"us","max_tokens":64,"messages":[{"content":"What the learner said","role":"user"}],"model":"claude-haiku-5-5",'
        '"output_config":{"effort":"medium","format":{"schema":{"properties":{"label":{"type":"string"}},"required":["label"],"type":"object"},'
        '"type":"json_schema"}},"system":[{"text":"Classify.","type":"text"}],"thinking":{"type":"disabled"}}'
    )  # the route does not cache: the block's marker is ignored
    assert dict(wire.headers).keys() == {"content-type", "accept", "anthropic-version", "user-agent"}  # no beta header without fallbacks
    assert (wire.timeout_s, wire.connect_timeout_s) == (1.5, 0.5)
    assert json.loads(wire.body)["max_tokens"] == 64


def test_a_request_may_ask_for_less_than_its_route_allows_and_never_for_more() -> None:
    route = Route(name="tutoring.realize", model="claude-opus-5-5", entry_hash="ab" * 32, max_tokens=300, timeout_s=3.0, connect_timeout_s=2.5)
    smaller = build_wire(route, ModelRequest("tutoring.realize", "s", "u", max_tokens=100, timeout_s=1.0))
    assert json.loads(smaller.body)["max_tokens"] == 100 and (smaller.timeout_s, smaller.connect_timeout_s) == (1.0, 1.0)  # connect <= call
    larger = build_wire(route, ModelRequest("tutoring.realize", "s", "u", max_tokens=9000, timeout_s=60.0))
    assert json.loads(larger.body)["max_tokens"] == 300 and (larger.timeout_s, larger.connect_timeout_s) == (3.0, 2.5)
    default = build_wire(route, ModelRequest("tutoring.realize", "s", "u"))
    assert json.loads(default.body)["max_tokens"] == 300 and default.timeout_s == 3.0


# --- the outbox table ------------------------------------------------------------------------------------------------------------------


def test_the_standard_outbox_table_is_exactly_this() -> None:
    assert outbox_ddl("tutoring") == (
        "CREATE TABLE tutoring.outbox (\n"
        "    row_id     bigserial   PRIMARY KEY,\n"
        "    topic      text        NOT NULL CHECK (topic ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)+$'),\n"
        "    payload    jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),\n"
        "    created_at timestamptz NOT NULL DEFAULT now(),\n"
        "    done_at    timestamptz\n"
        ");\n"
        "CREATE INDEX outbox_pending ON tutoring.outbox (row_id) WHERE done_at IS NULL;\n"
    )
