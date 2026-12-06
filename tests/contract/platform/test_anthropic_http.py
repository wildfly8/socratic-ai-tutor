"""Contract tests of the model gateway's HTTP adapter against documented-shape answers and a local server (specs/009-platform FR-PLT-5,
T012; constitution, Testing Requirements: partner adapters). Not live: no key and no network beyond 127.0.0.1; the fixtures say so
(`fixtures/README.md`). The live smoke test is `test_anthropic_live.py`."""

from __future__ import annotations

import asyncio
import http.server
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.adapters.anthropic_http import (
    ENV_KEY,
    AnthropicAsyncTransport,
    AnthropicSyncTransport,
    MissingCredentials,
    key_from_environment,
)
from socratic_ai_tutor.platform.adapters.model_recordings import RecordingRefused, load_recordings, recording_allowed
from socratic_ai_tutor.platform.application.model_gateway import Gateway, ReplayModel, Routes, RouteSpec, SyncGateway
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, ModelRequest, PromptBlock, Usage
from socratic_ai_tutor.platform.domain.production import ProductionConfigError
from socratic_ai_tutor.platform.domain.wire import TransportError, WireRequest, WireResponse
from socratic_ai_tutor.platform.model_gateway import build_gateway, build_sync_gateway
from socratic_ai_tutor.shared.clock import ManualClock

FIXTURES = Path(__file__).resolve().parent / "fixtures"
KEY = "test-key-not-a-secret"
CANARY = "xylophone canary 93"
ENTRY = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies and classifiers", ("redacted transcript", "tutor draft"))
LOCAL = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("127.0.0.1",), "a local stand-in of the API", ("synthetic text",))
SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}, "confidence": {"type": "number"}}, "required": ["label", "confidence"],
          "additionalProperties": False}


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def run(coroutine):
    return asyncio.run(coroutine)


class Yes:
    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        return True


def routes_for(entry: ProcessorEntry = ENTRY, base_url: str = "https://api.anthropic.com", timeout_s: float = 3.0) -> Routes:
    return Routes(
        [
            RouteSpec.of(entry, "tutoring.realize", "claude-opus-5-5", effort="low", fallbacks=True, timeout_s=timeout_s, connect_timeout_s=min(1.0, timeout_s)),
            RouteSpec.of(entry, "safety.input_classifier", "claude-haiku-5-5", effort="low", thinking_off=True, structured=True, timeout_s=timeout_s,
                         connect_timeout_s=min(0.5, timeout_s)),
        ],
        base_url=base_url,
    )


def realize(user: str = "The learner answered: brave.") -> ModelRequest:
    return ModelRequest("tutoring.realize", (PromptBlock("You are a gentle English tutor.", cache=True), PromptBlock("Say one short sentence.")), user)


def classify() -> ModelRequest:
    return ModelRequest("safety.input_classifier", "Classify what the learner said.", "What the learner said: brave", schema=SCHEMA)


def mock_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def gateway_with(handler: Any, routes: Routes | None = None) -> Gateway:
    return Gateway(routes or routes_for(), AnthropicAsyncTransport(KEY, client=mock_client(handler)), ManualClock())


# --- the request on the wire ---------------------------------------------------------------------------------------------------


def test_the_gateway_sends_the_documented_request_with_the_key_in_the_header_and_reads_the_documented_answer() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=fixture("anthropic_message_text.json"), headers={"request-id": "req_synthetic_9"})

    reply = run(gateway_with(handler).complete(realize(), permit=Yes()))
    (request,) = seen
    assert (request.method, str(request.url)) == ("POST", "https://api.anthropic.com/v1/messages")
    assert request.headers["x-api-key"] == KEY and request.headers["anthropic-version"] == "2026-10-21"
    assert request.headers["content-type"] == "application/json" and request.headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    body = json.loads(request.content)
    assert body["model"] == "claude-opus-5-5" and body["inference_geo"] == "us" and body["fallbacks"] == "default"
    assert body["system"][0] == {"type": "text", "text": "You are a gentle English tutor.", "cache_control": {"type": "ephemeral"}}
    assert body["output_config"] == {"effort": "low"} and body["messages"] == [{"role": "user", "content": "The learner answered: brave."}]
    assert isinstance(reply, ModelReply) and reply.text == "Good try! Can you say it one more time?" and reply.usage == Usage(412, 18, 380, 0)
    assert reply.model == "claude-opus-5-5" and not reply.fallback_used and reply.inference_geo == "us"


@pytest.mark.parametrize(
    ("name", "route_request", "expected"),
    [
        ("anthropic_message_text.json", realize, FailureKind),
        ("anthropic_message_refusal.json", realize, FailureKind.REFUSED),
        ("anthropic_message_fallback.json", realize, "fallback"),
        ("anthropic_message_structured.json", classify, "structured"),
    ],
)
def test_each_documented_answer_becomes_its_typed_result(name: str, route_request: Any, expected: Any) -> None:
    result = run(gateway_with(lambda request: httpx.Response(200, content=fixture(name))).complete(route_request(), permit=Yes()))
    if expected is FailureKind:
        assert isinstance(result, ModelReply)
    elif expected == "fallback":
        assert isinstance(result, ModelReply) and result.fallback_used and result.model == "claude-opus-4-8" and result.usage.cache_write_tokens == 380
    elif expected == "structured":
        assert isinstance(result, ModelReply) and json.loads(result.text) == {"label": "none", "confidence": 0.97} and result.model == "claude-haiku-5-5"
    else:
        assert isinstance(result, ModelFailure) and result.kind is expected


def test_a_structured_request_carries_its_schema_and_switches_thinking_off_for_haiku() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=fixture("anthropic_message_structured.json"))

    run(gateway_with(handler).complete(classify(), permit=Yes()))
    (body,) = seen
    assert body["thinking"] == {"type": "disabled"} and body["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert "fallbacks" not in body and body["model"] == "claude-haiku-5-5"


@pytest.mark.parametrize(
    ("status", "fixture_name", "headers", "kind", "extras"),
    [
        (400, "anthropic_error_400.json", {}, FailureKind.REJECTED, {"error_type": "invalid_request_error"}),
        (429, "anthropic_error_429.json", {"retry-after": "12"}, FailureKind.RATE_LIMITED, {"error_type": "rate_limit_error", "retry_after_s": 12.0}),
        (529, "anthropic_error_529.json", {}, FailureKind.UNAVAILABLE, {"error_type": "overloaded_error"}),
        (401, "anthropic_error_400.json", {}, FailureKind.AUTH, {"error_type": "invalid_request_error"}),
        (500, "anthropic_error_529.json", {}, FailureKind.UNAVAILABLE, {"error_type": "overloaded_error"}),
    ],
)
def test_each_documented_error_is_a_typed_failure_and_the_message_is_never_kept(
    status: int, fixture_name: str, headers: dict[str, str], kind: FailureKind, extras: dict[str, Any]
) -> None:
    routes = routes_for()
    result = run(gateway_with(lambda request: httpx.Response(status, content=fixture(fixture_name), headers=headers), routes).complete(realize(), permit=Yes()))
    assert result == ModelFailure(kind, "tutoring.realize", routes.config_hash("tutoring.realize"), http_status=status, **extras)
    assert "alternate" not in repr(result) and "per-minute" not in repr(result)


@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ReadTimeout("slow"), FailureKind.TIMEOUT), (httpx.ConnectTimeout("slow"), FailureKind.TIMEOUT), (httpx.PoolTimeout("slow"), FailureKind.TIMEOUT),
     (httpx.ConnectError("no route"), FailureKind.UNAVAILABLE), (httpx.RemoteProtocolError("broken"), FailureKind.UNAVAILABLE),
     (RuntimeError(CANARY), FailureKind.UNAVAILABLE)],
)
def test_a_timeout_is_a_timeout_and_any_other_failure_to_get_an_answer_is_an_outage_never_an_exception(error: Exception, kind: FailureKind) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    result = run(gateway_with(handler).complete(realize(), permit=Yes()))
    assert isinstance(result, ModelFailure) and result.kind is kind and CANARY not in repr(result)


def test_the_sync_transport_does_the_same_through_an_httpx_client() -> None:
    answers = [httpx.Response(200, content=fixture("anthropic_message_text.json")), httpx.ReadTimeout("slow"), httpx.Response(429, content=fixture("anthropic_error_429.json"),
                                                                                                                     headers={"retry-after": "3"})]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        answer = answers[len(seen) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.Client(transport=httpx.MockTransport(handler))
    gateway = SyncGateway(routes_for(), AnthropicSyncTransport(KEY, client=client), ManualClock())
    assert isinstance(gateway.complete(realize(), permit=Yes()), ModelReply) and seen[0].headers["x-api-key"] == KEY
    assert gateway.complete(realize(), permit=Yes()).kind is FailureKind.TIMEOUT  # type: ignore[union-attr]
    limited = gateway.complete(realize(), permit=Yes())
    assert isinstance(limited, ModelFailure) and limited.kind is FailureKind.RATE_LIMITED and limited.retry_after_s == 3.0


# --- the key -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_key_never_appears_in_a_repr_a_failure_or_a_configuration_hash() -> None:
    routes = routes_for()
    async_transport, sync_transport = AnthropicAsyncTransport(KEY), AnthropicSyncTransport(KEY)
    assert KEY not in repr(async_transport) and KEY not in repr(sync_transport) and KEY not in repr(vars(async_transport).keys())
    failure = run(Gateway(routes, AnthropicAsyncTransport(KEY, client=mock_client(lambda request: httpx.Response(401, content=b"{}"))), ManualClock()).complete(
        realize(), permit=Yes()))
    assert KEY not in repr(failure) and KEY not in routes.config_hash("tutoring.realize")
    wire = WireRequest("https://api.anthropic.com/v1/messages", (("content-type", "application/json"),), b"{}")
    assert KEY not in repr(wire)


def test_the_key_is_read_from_the_environment_by_name_and_a_missing_one_names_only_the_variable() -> None:
    assert ENV_KEY == "ANTHROPIC_API_KEY" and key_from_environment({ENV_KEY: f"  {KEY} "}) == KEY
    for env in ({}, {ENV_KEY: ""}, {ENV_KEY: "   "}):
        with pytest.raises(MissingCredentials, match="^ANTHROPIC_API_KEY is not set"):
            key_from_environment(env)
    for build in (AnthropicAsyncTransport, AnthropicSyncTransport):
        with pytest.raises(ValueError, match="^an API key"):
            build("")


# --- a real server on 127.0.0.1 -----------------------------------------------------------------------------------------------


class FakeApi:
    """A stand-in of the API on a local port: it answers with `status`, `body` and `headers` after `delay`, and keeps what it received."""

    def __init__(self) -> None:
        self.status, self.body, self.headers, self.delay = 200, fixture("anthropic_message_text.json"), {}, 0.0
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("content-length", "0"))
                outer.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, self.rfile.read(length)))
                time.sleep(outer.delay)
                try:
                    self.send_response(outer.status)
                    for name, value in outer.headers.items():
                        self.send_header(name, value)
                    self.send_header("content-length", str(len(outer.body)))
                    self.end_headers()
                    self.wfile.write(outer.body)
                except OSError:  # the client gave up
                    pass

            def log_message(self, format: str, *args: Any) -> None:
                return None

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest.fixture()
def api() -> Iterator[FakeApi]:
    fake = FakeApi()
    fake.thread.start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def local_gateway(api: FakeApi, timeout_s: float = 3.0) -> tuple[Gateway, AnthropicAsyncTransport]:
    transport = AnthropicAsyncTransport(KEY, client=httpx.AsyncClient(trust_env=False))
    return Gateway(routes_for(LOCAL, api.url, timeout_s), transport, ManualClock()), transport


def test_a_call_to_a_real_local_server_carries_the_key_and_the_body_and_returns_the_answer(api: FakeApi) -> None:
    gateway, transport = local_gateway(api)

    async def scenario() -> ModelReply | ModelFailure:
        try:
            return await gateway.complete(realize(), permit=Yes())
        finally:
            await transport._client.aclose()  # type: ignore[union-attr]

    reply = run(scenario())
    assert isinstance(reply, ModelReply) and reply.text.startswith("Good try!")
    (path, headers, body) = api.requests[0]
    assert path == "/v1/messages" and headers["x-api-key"] == KEY and headers["anthropic-version"] == "2026-10-21"
    assert json.loads(body)["messages"] == [{"role": "user", "content": "The learner answered: brave."}]


def test_a_server_that_answers_too_slowly_is_a_timeout_within_the_routes_limit(api: FakeApi) -> None:
    api.delay = 1.5
    gateway, transport = local_gateway(api, timeout_s=0.2)

    async def scenario() -> tuple[ModelReply | ModelFailure, float]:
        started = time.monotonic()
        try:
            return await gateway.complete(realize(), permit=Yes()), time.monotonic() - started
        finally:
            await transport._client.aclose()  # type: ignore[union-attr]

    result, elapsed = run(scenario())
    assert isinstance(result, ModelFailure) and result.kind is FailureKind.TIMEOUT and elapsed < 1.0


def test_a_server_that_is_not_there_is_an_outage() -> None:
    probe = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    port = probe.server_address[1]
    probe.server_close()  # nothing listens on this port now
    transport = AnthropicAsyncTransport(KEY, client=httpx.AsyncClient(trust_env=False))
    gateway = Gateway(routes_for(LOCAL, f"http://127.0.0.1:{port}", 1.0), transport, ManualClock())

    async def scenario() -> ModelReply | ModelFailure:
        try:
            return await gateway.complete(realize(), permit=Yes())
        finally:
            await transport._client.aclose()  # type: ignore[union-attr]

    result = run(scenario())
    assert isinstance(result, ModelFailure) and result.kind is FailureKind.UNAVAILABLE


def test_the_default_client_is_made_when_first_needed_and_closed_by_the_transport(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    transport = AnthropicAsyncTransport(KEY)
    gateway = Gateway(routes_for(LOCAL, api.url), transport, ManualClock())

    async def scenario() -> None:
        assert isinstance(await gateway.complete(realize(), permit=Yes()), ModelReply)
        assert transport._client is not None
        await transport.aclose()
        assert transport._client is None
        await transport.aclose()  # closing twice is fine

    run(scenario())
    sync = AnthropicSyncTransport(KEY)
    sync_gateway = SyncGateway(routes_for(LOCAL, api.url), sync, ManualClock())
    assert isinstance(sync_gateway.complete(realize(), permit=Yes()), ModelReply) and sync._client is not None
    sync.close()
    assert sync._client is None
    sync.close()


def test_a_transport_never_closes_a_client_it_was_given() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=fixture("anthropic_message_text.json"))))

    async def scenario() -> None:
        await AnthropicAsyncTransport(KEY, client=client).aclose()
        assert not client.is_closed
        await client.aclose()

    run(scenario())


# --- the composition -------------------------------------------------------------------------------------------------------


def test_a_gateway_is_not_built_where_a_payload_capturing_integration_is_on_or_the_key_is_missing() -> None:
    with pytest.raises(ProductionConfigError) as raised:
        build_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "pilot", "LANGSMITH_TRACING": "true", ENV_KEY: KEY})
    assert raised.value.codes == ("forbidden:LANGSMITH_TRACING",)
    with pytest.raises(MissingCredentials):
        build_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "pilot"})
    with pytest.raises(MissingCredentials):
        build_sync_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "development"})


def test_a_gateway_built_by_the_composition_works_and_records_only_where_recording_is_allowed(tmp_path: Path) -> None:
    client = mock_client(lambda request: httpx.Response(200, content=fixture("anthropic_message_text.json")))
    gateway = build_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "pilot", ENV_KEY: KEY}, client=client)
    assert isinstance(run(gateway.complete(realize(), permit=Yes())), ModelReply)
    with pytest.raises(RecordingRefused, match="^model calls are not recorded in staging or the pilot$"):
        build_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "pilot", ENV_KEY: KEY}, client=client, record_to=tmp_path / "recordings")
    with pytest.raises(RecordingRefused):
        build_sync_gateway(routes_for(), environ={"ENV": "x", ENV_KEY: KEY}, record_to=tmp_path / "recordings")  # unknown environment: the pilot
    assert not (tmp_path / "recordings").exists()
    recording = build_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "development", ENV_KEY: KEY}, client=client, record_to=tmp_path / "recordings")
    run(recording.complete(realize(), permit=Yes()))
    saved = load_recordings(tmp_path / "recordings")
    assert len(saved) == 1 and isinstance(next(iter(saved.values())).result, ModelReply) and CANARY not in "".join(p.read_text() for p in (tmp_path / "recordings").iterdir())
    sync_client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=fixture("anthropic_message_text.json"))))
    sync = build_sync_gateway(routes_for(), environ={"SOCRATIC_AI_TUTOR_ENV": "test", ENV_KEY: KEY}, client=sync_client)
    assert isinstance(sync.complete(realize(), permit=Yes()), ModelReply)


# --- recordings on disk ---------------------------------------------------------------------------------------------------


def test_the_recorded_turns_replay_from_their_files_and_the_hashes_of_their_requests_have_not_moved() -> None:
    replay = ReplayModel(load_recordings(FIXTURES / "recordings"))
    realize_good = ModelRequest("tutoring.realize", (PromptBlock("You are a gentle English tutor for a five-year-old.", cache=True), PromptBlock("Say one short sentence.")),
                                "The learner answered: brave. Say something kind and ask the next question.")
    classify_it = ModelRequest("safety.input_classifier", "Classify what the learner said.", "What the learner said: brave", schema=SCHEMA)
    refused = ModelRequest("tutoring.realize", "You are a gentle English tutor for a five-year-old.", "The learner answered: kind. Say something kind and ask the next question.")
    first, second, third = (run(replay.complete(r)) for r in (realize_good, classify_it, refused))
    assert isinstance(first, ModelReply) and first.text == "Good try! Can you say it one more time?" and first.usage == Usage(412, 18, 380, 0)
    assert isinstance(second, ModelReply) and json.loads(second.text)["label"] == "none"
    assert isinstance(third, ModelFailure) and third.kind is FailureKind.REFUSED
    assert replay.unused() == frozenset() and replay.missed == []
    assert run(replay.complete(ModelRequest("tutoring.realize", "other", "other"))).kind is FailureKind.NOT_RECORDED  # type: ignore[union-attr]


def test_a_recordings_directory_with_a_bad_file_is_refused_by_name(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="^x.json is not a model recording$"):
        load_recordings(tmp_path)
    (tmp_path / "x.json").write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="^x.json is not a model recording$"):
        load_recordings(tmp_path)
    good = next((FIXTURES / "recordings").iterdir())
    (tmp_path / "x.json").write_text(good.read_text(encoding="utf-8"), encoding="utf-8")  # a recording under a name that is not its hash
    with pytest.raises(ValueError, match="^x.json is not named by the hash of its request$"):
        load_recordings(tmp_path)


def test_recording_is_allowed_outside_staging_and_the_pilot() -> None:
    assert [recording_allowed({"SOCRATIC_AI_TUTOR_ENV": e}) for e in ("development", "test", "staging", "pilot", "")] == [True, True, False, False, False]
    assert TransportError("timeout").kind == "timeout" and WireResponse(200, b"x").retry_after_s is None
