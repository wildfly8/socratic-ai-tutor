"""The model gateway's call: routes and their startup check, the guardian's permit, typed failures, counting, record and replay
(specs/009-platform FR-PLT-5, T012, T016; PLT-D4, PLT-D11; FAM-P2). Synthetic prompts only; no network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch, ProcessorEntry
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedModel, ScriptedSyncModel, ScriptedTransport, message_body, reply_for
from socratic_ai_tutor.platform.application import model_gateway as gateway_module
from socratic_ai_tutor.platform.application.model_gateway import (
    Gateway,
    RecordingModel,
    ReplayModel,
    Routes,
    RouteSpec,
    SyncGateway,
    SyncRecordingModel,
    SyncReplayModel,
    Totals,
    UsageLedger,
    prepare,
)
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, ModelRequest, PromptBlock, Usage, request_hash
from socratic_ai_tutor.platform.domain.recording import Recording, recording_from_dict, recording_to_dict
from socratic_ai_tutor.platform.domain.routes import Price, Route
from socratic_ai_tutor.platform.domain.wire import TransportError, WireResponse
from socratic_ai_tutor.shared.clock import ManualClock

CANARY = "xylophone canary 93"
ENTRY = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies and classifiers", ("redacted transcript", "tutor draft"))
SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"], "additionalProperties": False}


def run(coroutine):
    return asyncio.run(coroutine)


def make_routes(**changes: Any) -> Routes:
    return Routes(
        [
            RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5", effort="low", fallbacks=True, timeout_s=3.0, connect_timeout_s=1.0),
            RouteSpec.of(ENTRY, "safety.input_classifier", "claude-haiku-5-5", effort="low", thinking_off=True, structured=True, timeout_s=0.8,
                         connect_timeout_s=0.4),
            RouteSpec.of(ENTRY, "eval.judge", "claude-haiku-5-5", effort="low", learner_data=False, timeout_s=2.0, connect_timeout_s=1.0),
        ],
        **changes,
    )


class Permit:
    def __init__(self, answer: Any = True) -> None:
        self.answer, self.asked = answer, []

    def permits(self, entry: ProcessorEntry, purpose: str) -> Any:
        self.asked.append((entry, purpose))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def ask(route: str = "tutoring.realize", **changes: Any) -> ModelRequest:
    fields: dict[str, Any] = {"route": route, "system": "You are a gentle tutor.", "user": "The learner said: brave."}
    return ModelRequest(**{**fields, **changes})


def classify() -> ModelRequest:
    return ask("safety.input_classifier", schema=SCHEMA)


def build(*responses: Any, **options: Any) -> tuple[Gateway, ScriptedTransport]:
    transport = ScriptedTransport(*responses)
    return Gateway(options.pop("routes", make_routes()), transport, ManualClock(), **options), transport


# --- the routes and their startup check ---------------------------------------------------------------------------------------


def test_the_routes_are_checked_against_their_entries_when_they_are_built() -> None:
    routes = make_routes()
    assert routes.names() == ("eval.judge", "safety.input_classifier", "tutoring.realize") and routes.host == "api.anthropic.com"
    assert routes.get("nothing.here") is None and routes.get("tutoring.realize").entry == ENTRY  # type: ignore[union-attr]
    assert {d.entry for d in routes.declarations()} == {ENTRY} and {d.endpoints for d in routes.declarations()} == {("api.anthropic.com",)}
    assert {d.region for d in routes.declarations()} == {"us"}


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_route_to_an_endpoint_or_a_region_its_entry_does_not_list_stops_the_process() -> None:
    with pytest.raises(EndpointMismatch):
        make_routes(base_url="https://elsewhere.example")  # the gateway would send to a host no guardian was shown
    other_region = ProcessorEntry("claude-api", "Anthropic, PBC", "global", ("api.anthropic.com",), "x", ("y",))
    with pytest.raises(EndpointMismatch):
        Routes([RouteSpec.of(other_region, "tutoring.realize", "claude-opus-5-5")])
    with pytest.raises(EndpointMismatch):
        Routes([RouteSpec(Route("tutoring.realize", "claude-opus-5-5", "ab" * 32), ENTRY)])  # the route names another entry than the one given
    assert Routes([RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5")], base_url="https://api.anthropic.com/").host == "api.anthropic.com"


def test_a_route_is_configured_once_and_its_configuration_hash_follows_the_host_and_the_api_version() -> None:
    spec = RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5")
    with pytest.raises(ValueError, match="^a route is configured once$"):
        Routes([spec, spec])
    base = Routes([spec]).config_hash("tutoring.realize")
    assert base == Routes([spec]).config_hash("tutoring.realize") and len(base) == 64
    assert base != Routes([spec], api_version="2023-06-01").config_hash("tutoring.realize")
    local = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("127.0.0.1",), "x", ("y",))
    assert Routes([RouteSpec.of(local, "tutoring.realize", "claude-opus-5-5")], base_url="http://127.0.0.1:9").config_hash("tutoring.realize") != base


# --- before the call -------------------------------------------------------------------------------------------------------


def test_an_unknown_route_is_a_typed_failure_and_nothing_is_sent() -> None:
    gateway, transport = build()
    assert run(gateway.complete(ask("tutoring.unknown"))) == ModelFailure(FailureKind.UNKNOWN_ROUTE, "tutoring.unknown")
    assert transport.requests == []


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("permit", [None, Permit(False), Permit(RuntimeError(CANARY)), Permit("yes"), Permit(1), Permit(None)])
def test_a_route_that_carries_a_learners_data_sends_nothing_without_the_guardians_permit(permit: Any) -> None:
    gateway, transport = build()
    failure = run(gateway.complete(ask(user=CANARY), permit=permit))
    assert isinstance(failure, ModelFailure) and failure.kind is FailureKind.NOT_PERMITTED and failure.route == "tutoring.realize"
    assert failure.config_hash == gateway._routes.config_hash("tutoring.realize") and CANARY not in repr(failure)
    assert transport.requests == []  # nothing left the service


def test_the_permit_is_asked_for_the_routes_entry_and_purpose_and_a_yes_sends_the_request() -> None:
    gateway, transport = build(WireResponse(200, message_body("Good!")))
    permit = Permit(True)
    reply = run(gateway.complete(ask(), permit=permit))
    assert isinstance(reply, ModelReply) and reply.text == "Good!" and permit.asked == [(ENTRY, "lesson")] and len(transport.requests) == 1


def test_a_route_without_a_learners_data_needs_no_permit_and_does_not_ask_for_one() -> None:
    gateway, _ = build(WireResponse(200, message_body("ok", model="claude-haiku-5-5")))
    permit = Permit(False)
    assert isinstance(run(gateway.complete(ask("eval.judge"), permit=permit)), ModelReply) and permit.asked == []
    assert isinstance(run(gateway.complete(ask("eval.judge"))), ModelReply)


@pytest.mark.parametrize(("route", "schema"), [("safety.input_classifier", None), ("tutoring.realize", SCHEMA), ("eval.judge", SCHEMA)])
def test_a_structured_route_needs_its_schema_and_a_free_text_route_takes_none(route: str, schema: Any) -> None:
    gateway, transport = build()
    failure = run(gateway.complete(ModelRequest(route=route, system="s", user="u", schema=schema), permit=Permit()))
    assert isinstance(failure, ModelFailure) and failure.kind is FailureKind.REJECTED and failure.route == route and transport.requests == []


def test_prepare_gives_the_route_the_hash_and_the_request_on_the_wire() -> None:
    routes = make_routes()
    prepared = prepare(routes, ask(), Permit())
    assert not isinstance(prepared, ModelFailure) and prepared.spec.route.name == "tutoring.realize" and prepared.config_hash == routes.config_hash("tutoring.realize")
    assert json.loads(prepared.wire.body)["model"] == "claude-opus-5-5" and CANARY not in repr(prepared)


# --- the call --------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_what_is_sent_is_the_documented_request_without_a_key_and_pinned_to_the_us() -> None:
    gateway, transport = build(WireResponse(200, message_body("Good!")), WireResponse(200, message_body('{"label": "none"}', model="claude-haiku-5-5")))
    run(gateway.complete(ask(system=(PromptBlock("rules", cache=True), PromptBlock("turn"))), permit=Permit()))
    run(gateway.complete(classify(), permit=Permit()))
    opus, haiku = transport.requests
    assert json.loads(opus.body)["inference_geo"] == json.loads(haiku.body)["inference_geo"] == "us"
    assert dict(opus.headers)["anthropic-beta"] == "server-side-fallback-2026-07-01" and "anthropic-beta" not in dict(haiku.headers)
    assert json.loads(opus.body)["fallbacks"] == "default" and "fallbacks" not in json.loads(haiku.body) and json.loads(haiku.body)["thinking"] == {"type": "disabled"}
    assert all("x-api-key" not in {name.lower() for name, _ in r.headers} for r in (opus, haiku))
    assert (opus.timeout_s, opus.connect_timeout_s) == (3.0, 1.0) and (haiku.timeout_s, haiku.connect_timeout_s) == (0.8, 0.4)


def test_a_reply_has_the_text_the_model_the_usage_and_the_configuration_of_its_route() -> None:
    routes = make_routes()
    gateway, _ = build(WireResponse(200, message_body("Good try!", usage={"input_tokens": 100, "output_tokens": 7, "inference_geo": "us"})), routes=routes)
    reply = run(gateway.complete(ask(), permit=Permit()))
    assert isinstance(reply, ModelReply)
    assert (reply.text, reply.model, reply.usage, reply.route, reply.config_hash, reply.fallback_used) == (
        "Good try!", "claude-opus-5-5", Usage(100, 7, 0, 0), "tutoring.realize", routes.config_hash("tutoring.realize"), False)


def test_a_server_side_fallback_is_reported() -> None:
    gateway, _ = build(WireResponse(200, message_body("Hello.", model="claude-opus-4-8")))
    reply = run(gateway.complete(ask(), permit=Permit()))
    assert isinstance(reply, ModelReply) and reply.fallback_used and reply.model == "claude-opus-4-8"


@pytest.mark.parametrize(
    ("outcome", "kind", "extras"),
    [
        (TransportError("timeout"), FailureKind.TIMEOUT, {}), (TransportError("network"), FailureKind.UNAVAILABLE, {}),
        (WireResponse(429, b"{}", 7.0), FailureKind.RATE_LIMITED, {"retry_after_s": 7.0, "http_status": 429}),
        (WireResponse(529, b'{"error": {"type": "overloaded_error"}}'), FailureKind.UNAVAILABLE, {"http_status": 529, "error_type": "overloaded_error"}),
        (WireResponse(401, b"{}"), FailureKind.AUTH, {"http_status": 401}), (WireResponse(400, b"{}"), FailureKind.REJECTED, {"http_status": 400}),
        (WireResponse(200, message_body(stop_reason="refusal")), FailureKind.REFUSED, {"http_status": 200}),
        (WireResponse(200, message_body(stop_reason="max_tokens")), FailureKind.TRUNCATED, {"http_status": 200}),
        (WireResponse(200, b"not json"), FailureKind.BAD_REPLY, {"http_status": 200}),
        (WireResponse(200, message_body(usage={"input_tokens": 1, "output_tokens": 1, "inference_geo": "global"})), FailureKind.GEO_MISMATCH, {"http_status": 200}),
    ],
)
def test_every_way_a_call_can_fail_is_a_typed_failure_with_the_routes_configuration(outcome: Any, kind: FailureKind, extras: dict[str, Any]) -> None:
    routes = make_routes()
    gateway, _ = build(outcome, routes=routes)
    failure = run(gateway.complete(ask(), permit=Permit()))
    assert failure == ModelFailure(kind, "tutoring.realize", routes.config_hash("tutoring.realize"), **extras)


def test_a_transport_that_raises_is_an_outage_and_a_defect_is_an_internal_failure_and_neither_is_raised() -> None:
    exporter = InMemoryExporter()
    telemetry = Telemetry(exporter, ManualClock(), strict=True)

    def explode(request: Any) -> Any:
        raise ConnectionError(f"could not reach the provider for {CANARY}")

    gateway, _ = build(explode, telemetry=telemetry)
    assert run(gateway.complete(ask(), permit=Permit())) == ModelFailure(
        FailureKind.UNAVAILABLE, "tutoring.realize", gateway._routes.config_hash("tutoring.realize"))
    logged = [f for f in exporter.forms() if f["name"] == "unhandled.error"]
    assert [f["attributes"]["error.node"] for f in logged] == ["model.transport"] and CANARY not in exporter.text()  # type: ignore[index]


def test_a_defect_inside_the_gateway_is_a_typed_internal_failure_that_names_no_message() -> None:
    exporter = InMemoryExporter()
    gateway, _ = build(telemetry=Telemetry(exporter, ManualClock(), strict=True))
    original = gateway_module.prepare
    gateway_module.prepare = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(CANARY))  # type: ignore[assignment]
    try:
        assert run(gateway.complete(ask(user=CANARY), permit=Permit())) == ModelFailure(FailureKind.INTERNAL, "tutoring.realize")
    finally:
        gateway_module.prepare = original
    log = [f for f in exporter.forms() if f["name"] == "unhandled.error"]
    assert len(log) == 1 and log[0]["attributes"]["error.type"] == "RuntimeError" and log[0]["attributes"]["error.node"] == "model.gateway"  # type: ignore[index]
    assert CANARY not in exporter.text()


def test_a_transport_that_never_answers_is_cut_off_by_the_gateways_own_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gateway_module, "GUARD_MARGIN_S", 0.02)

    class Hanging:
        async def send(self, request: Any) -> Any:
            await asyncio.sleep(30)

    routes = Routes([RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5", timeout_s=0.05, connect_timeout_s=0.05)])
    gateway = Gateway(routes, Hanging(), ManualClock())
    failure = run(asyncio.wait_for(gateway.complete(ask(), permit=Permit()), 5))
    assert isinstance(failure, ModelFailure) and failure.kind is FailureKind.TIMEOUT


# --- counting --------------------------------------------------------------------------------------------------------------


def test_the_ledger_counts_calls_tokens_and_cost_by_route_and_processor_and_a_failure_costs_nothing() -> None:
    ledger = UsageLedger()
    gateway, _ = build(
        WireResponse(200, message_body("a", usage={"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 2000, "cache_creation_input_tokens": 100,
                                                  "inference_geo": "us"})),
        WireResponse(200, message_body("b", model="claude-opus-5-5", usage={"input_tokens": 10, "output_tokens": 5, "inference_geo": "us"})),
        WireResponse(500, b"{}"), ledger=ledger,
    )
    for _ in range(3):
        run(gateway.complete(ask(), permit=Permit()))
    assert ledger.by_route() == {"tutoring.realize": Totals(calls=3, failures=1, input_tokens=1010, output_tokens=505, cache_read_tokens=2000,
                                                          cache_write_tokens=100, cost_micro_usd=16390 + round((40 + 100) * 1.1))}
    assert ledger.by_processor() == {"claude-api": ledger.total()} and ledger.total().calls == 3


def test_a_model_without_a_price_is_counted_as_unpriced_not_free() -> None:
    ledger = UsageLedger({"claude-haiku-5-5": Price(1.0, 2.0, 0.1, 1.25)})
    gateway, _ = build(WireResponse(200, message_body("a", usage={"input_tokens": 1_000_000, "output_tokens": 0, "inference_geo": "us"})), ledger=ledger)
    run(gateway.complete(ask(), permit=Permit()))
    assert ledger.total() == Totals(calls=1, input_tokens=1_000_000, unpriced_calls=1)
    haiku_ledger = UsageLedger({"claude-haiku-5-5": Price(1.0, 2.0, 0.1, 1.25)})
    haiku, _ = build(WireResponse(200, message_body("{}", model="claude-haiku-5-5", usage={"input_tokens": 1_000_000, "output_tokens": 0})), ledger=haiku_ledger)
    run(haiku.complete(ask("eval.judge"), permit=None))
    assert haiku_ledger.total().cost_micro_usd == 1_100_000 and haiku_ledger.total().unpriced_calls == 0


def test_the_gateway_counts_each_call_to_the_hour_its_clock_says_it_was_made_in() -> None:
    clock = ManualClock()  # 2027-01-18 00:00 UTC
    ledger = UsageLedger()
    transport = ScriptedTransport(
        WireResponse(200, message_body("a", usage={"input_tokens": 10, "output_tokens": 5, "inference_geo": "us"})),
        WireResponse(200, message_body("b", usage={"input_tokens": 10, "output_tokens": 5, "inference_geo": "us"})),
        WireResponse(500, b"{}"),
    )
    gateway = Gateway(make_routes(), transport, clock, ledger=ledger)
    run(gateway.complete(ask(), permit=Permit()))
    clock.advance(90 * 60)
    run(gateway.complete(ask(), permit=Permit()))
    run(gateway.complete(ask(), permit=Permit()))  # a failure, in the same hour as the second call
    assert [(d.bucket.isoformat(), d.model, d.totals.calls, d.totals.failures) for d in ledger.drain()] == [
        ("2027-01-18T00:00:00+00:00", "claude-opus-5-5", 1, 0),
        ("2027-01-18T01:00:00+00:00", "", 1, 1),
        ("2027-01-18T01:00:00+00:00", "claude-opus-5-5", 1, 0),
    ]


def test_the_ledger_adds_totals_and_starts_empty() -> None:
    assert UsageLedger().total() == Totals() and UsageLedger().by_route() == {}
    assert Totals(1, 2, 3, 4, 5, 6, 7, 8) + Totals(10, 20, 30, 40, 50, 60, 70, 80) == Totals(11, 22, 33, 44, 55, 66, 77, 88)


def test_telemetry_counts_calls_latency_cost_and_failures_without_the_prompt() -> None:
    exporter = InMemoryExporter()
    clock = ManualClock()
    telemetry = Telemetry(exporter, clock, strict=True)

    def slow(request: Any) -> WireResponse:
        clock.advance(0.25)
        return WireResponse(200, message_body("ok", usage={"input_tokens": 1000, "output_tokens": 500, "inference_geo": "us"}))

    gateway = Gateway(make_routes(), ScriptedTransport(slow, WireResponse(200, message_body(stop_reason="refusal"))), clock, telemetry=telemetry)
    run(gateway.complete(ask(user=CANARY), permit=Permit()))
    run(gateway.complete(ask(user=CANARY), permit=Permit()))
    forms = [(f["kind"], f["name"], f["attributes"]) for f in exporter.forms()]
    route = {"route": "tutoring.realize"}
    assert forms[0] == ("metric", "model.calls", {**route, "ok": True}) and forms[1][:2] == ("metric", "model.latency_ms")
    assert exporter.forms()[1]["value"] == pytest.approx(250.0)
    assert forms[2] == ("metric", "model.cost_micro_usd", {**route, "model": "claude-opus-5-5"}) and exporter.forms()[2]["value"] == round((4000 + 10000) * 1.1)
    assert forms[3] == ("metric", "model.calls", {**route, "ok": False}) and forms[5] == ("metric", "model.failures", {**route, "failure": "refused"})
    assert forms[6] == ("log", "model.failure", {**route, "failure": "refused"}) and CANARY not in exporter.text()


# --- the same, synchronously -------------------------------------------------------------------------------------------------


def test_the_sync_gateway_answers_and_refuses_in_the_same_way() -> None:
    transport = ScriptedTransport(WireResponse(200, message_body("Good!")), TransportError("timeout"), WireResponse(200, message_body("again")))
    ledger = UsageLedger()
    gateway = SyncGateway(make_routes(), transport.sync(), ManualClock(), ledger=ledger)
    assert isinstance(gateway.complete(ask(), permit=Permit()), ModelReply)
    assert gateway.complete(ask(), permit=Permit()) == ModelFailure(FailureKind.TIMEOUT, "tutoring.realize", gateway._routes.config_hash("tutoring.realize"))
    sent = len(transport.requests)
    assert gateway.complete(ask()) == ModelFailure(FailureKind.NOT_PERMITTED, "tutoring.realize", gateway._routes.config_hash("tutoring.realize"))
    assert gateway.complete(ask("tutoring.unknown")).kind is FailureKind.UNKNOWN_ROUTE and len(transport.requests) == sent
    assert ledger.total().calls == 4 and ledger.total().failures == 3


def test_the_sync_gateway_survives_a_transport_that_raises() -> None:
    def explode(request: Any) -> Any:
        raise OSError(CANARY)

    gateway = SyncGateway(make_routes(), ScriptedTransport(explode).sync(), ManualClock())
    failure = gateway.complete(ask(), permit=Permit())
    assert isinstance(failure, ModelFailure) and failure.kind is FailureKind.UNAVAILABLE and CANARY not in repr(failure)


# --- record and replay -----------------------------------------------------------------------------------------------------


class Sink:
    def __init__(self) -> None:
        self.saved: list[Recording] = []

    def save(self, recording: Recording) -> None:
        self.saved.append(recording)


def test_a_call_is_recorded_under_the_hash_of_its_request_with_no_prompt_in_it() -> None:
    gateway, _ = build(WireResponse(200, message_body("Good try!")), WireResponse(429, b"{}", 3.0))
    sink = Sink()
    recording = RecordingModel(gateway, sink)
    request = ask(user=CANARY)
    first, second = run(recording.complete(request, permit=Permit())), run(recording.complete(request, permit=Permit()))
    assert [r.request_hash for r in sink.saved] == [request_hash(request)] * 2 and [r.result for r in sink.saved] == [first, second]
    assert CANARY not in json.dumps([recording_to_dict(r) for r in sink.saved])


def test_a_replay_answers_with_what_was_recorded_whatever_the_permit_and_says_what_it_was_not_asked() -> None:
    asked, other = ask(user="one"), ask(user="two")
    reply, failure = reply_for(asked, "Good!"), ModelFailure(FailureKind.REFUSED, "tutoring.realize", "cfg", 200)
    recordings = {request_hash(asked): Recording(request_hash(asked), "tutoring.realize", reply),
                  request_hash(other): Recording(request_hash(other), "tutoring.realize", failure)}
    replay = ReplayModel(recordings)
    assert run(replay.complete(asked)) is reply and run(replay.complete(other, permit=Permit(False))) is failure
    assert run(replay.complete(ask(user="three"))) == ModelFailure(FailureKind.NOT_RECORDED, "tutoring.realize")
    assert replay.used == set(recordings) and replay.missed == [request_hash(ask(user="three"))] and replay.unused() == frozenset()
    fresh = SyncReplayModel(recordings)
    assert fresh.complete(asked) is reply and fresh.unused() == {request_hash(other)} and fresh.missed == []


def test_the_sync_recorder_records_a_sync_models_calls() -> None:
    model, sink = ScriptedSyncModel(default=lambda request: reply_for(request, "ok")), Sink()
    result = SyncRecordingModel(model, sink).complete(ask(), permit=None)
    assert sink.saved == [Recording(request_hash(ask()), "tutoring.realize", result)] and model.calls == [ask()]


def test_a_recording_survives_its_file_form_and_a_file_that_is_not_one_is_refused() -> None:
    request = ask()
    reply = ModelReply("Good!", "claude-opus-4-8", Usage(1, 2, 3, 4), "end_turn", "tutoring.realize", "cfg", True, "us")
    failure = ModelFailure(FailureKind.RATE_LIMITED, "tutoring.realize", "cfg", 429, 7.5, "rate_limit_error")
    for result in (reply, failure, ModelFailure(FailureKind.TIMEOUT, "tutoring.realize")):
        recording = Recording(request_hash(request), "tutoring.realize", result)
        assert recording_from_dict(json.loads(json.dumps(recording_to_dict(recording)))) == recording
    good = recording_to_dict(Recording(request_hash(request), "tutoring.realize", reply))
    for bad in (None, [], {}, {**good, "format": "other/1"}, {**good, "request_hash": "short"}, {**good, "route": 5}, {**good, "result": []},
                {**good, "result": {**good["result"], "kind": "other"}}, {**good, "result": {**good["result"], "usage": {}}},
                {**good, "result": {**good["result"], "text": 5}}, {**good, "result": {**good["result"], "model": "Opus"}},
                {**good, "result": {"kind": "failure", "failure": "made_up", "config_hash": "", "http_status": None, "retry_after_s": None, "error_type": None}},
                {**good, "result": {"kind": "failure", "failure": "timeout", "config_hash": "", "http_status": "200", "retry_after_s": None, "error_type": None}}):
        with pytest.raises(ValueError, match="^not a model recording$"):
            recording_from_dict(bad)


# --- the fakes -------------------------------------------------------------------------------------------------------------


def test_a_scripted_model_answers_by_route_keeps_the_requests_and_the_permits_and_lists_every_prompt() -> None:
    scripted = ScriptedModel({"tutoring.realize": lambda request: reply_for(request, "Good!")},
                             default=ModelFailure(FailureKind.TIMEOUT, "x.y"))
    permit = Permit()
    assert run(scripted.complete(ask(system=(PromptBlock("rules"), PromptBlock("turn")), user="u1"), permit=permit)).text == "Good!"  # type: ignore[union-attr]
    assert run(scripted.complete(ask("safety.input_classifier", schema=SCHEMA, user="u2"))).kind is FailureKind.TIMEOUT  # type: ignore[union-attr]
    assert scripted.permits == [permit, None] and [r.route for r in scripted.calls] == ["tutoring.realize", "safety.input_classifier"]
    assert scripted.prompts == ["rules", "turn", "You are a gentle tutor.", "u1", "u2"]
    assert run(ScriptedModel().complete(ask())) == ModelFailure(FailureKind.UNKNOWN_ROUTE, "tutoring.realize")
    fixed = reply_for(ask(), "fixed")
    assert ScriptedSyncModel({"tutoring.realize": fixed}).complete(ask()) is fixed


def test_the_scripted_transport_repeats_its_last_answer_and_defaults_to_a_good_one() -> None:
    transport = ScriptedTransport(TransportError("timeout"), WireResponse(500, b"{}"))
    answers = [run(transport.send(request)) for request in (prepare(make_routes(), ask(), Permit()).wire,) * 3]  # type: ignore[union-attr]
    assert answers == [TransportError("timeout"), WireResponse(500, b"{}"), WireResponse(500, b"{}")] and len(transport.requests) == 3
    assert run(ScriptedTransport().send(prepare(make_routes(), ask(), Permit()).wire)).status == 200  # type: ignore[union-attr]
