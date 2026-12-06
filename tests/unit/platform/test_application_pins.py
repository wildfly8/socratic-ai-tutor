"""What the application layer does at its edges and with its clock, pinned where no test had yet looked: every way the migrator refuses tells
telemetry once, a report keeps what it applied and drops notices a later migration mended; the gateway's latency, its guard on a slow transport
and its synchronous shell; the relay's pace when nothing is due and when the store is away, and a delivery that is not yet due; the emitter's
durations (specs/009-platform T006, T011, T012; PLT-D20, PLT-D21). Synthetic values only; no network and no real wait beyond a third of a second."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch, ProcessorEntry
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedSyncModel, ScriptedTransport, message_body, reply_for
from socratic_ai_tutor.platform.application import relay as relay_module
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, ensure_roles, migrate
from socratic_ai_tutor.platform.application.model_gateway import Gateway, Routes, RouteSpec, SyncGateway, SyncRecordingModel, prepare
from socratic_ai_tutor.platform.application.relay import HandlerState, Relay, RelayCounts
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow, RetryLater
from socratic_ai_tutor.platform.domain.migrations import Applied, MigrationFile
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.platform.domain.rls import PolicyFacts, TableFacts
from socratic_ai_tutor.platform.domain.roles import ROLES, RoleFacts, RoleSpec
from socratic_ai_tutor.platform.domain.routes import Route
from socratic_ai_tutor.platform.domain.telemetry import KEYS, Kind, Level, LogRecord, MetricRecord, SpanRecord
from socratic_ai_tutor.platform.domain.wire import WireRequest, WireResponse
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryMigrationStore, MemoryRelayStore

ENTRY = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies", ("redacted transcript",))
SOURCE = OutboxSource("tutoring.outbox")
EVIDENCE = "tutoring.evidence"


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def telemetry(clock: ManualClock | None = None) -> tuple[Telemetry, InMemoryExporter]:
    exporter = InMemoryExporter()
    return Telemetry(exporter, clock or ManualClock(), strict=True), exporter


def logs(exporter: InMemoryExporter, event: str) -> list[LogRecord]:
    return [r for r in exporter.records if isinstance(r, LogRecord) and r.event == event]


def metrics(exporter: InMemoryExporter, name: str) -> list[MetricRecord]:
    return [r for r in exporter.records if isinstance(r, MetricRecord) and r.name == name]


# --- the migrator ----------------------------------------------------------------------------------------------------------------


def mig(context: str, version: int, sql: str = "SELECT 1;") -> MigrationFile:
    return MigrationFile.make(context, f"{version:04d}_step.sql", sql)


def unlocked_table(executed: list[str]) -> list[TableFacts]:
    return [TableFacts("family", "t", frozenset({"learner_id"}), False, False)] if any("CREATE TABLE" in sql for sql in executed) else []


def test_a_refusal_says_its_codes_and_every_way_to_refuse_tells_telemetry_once_with_their_number() -> None:
    assert str(MigrationRefused(["a:1", "b:2"])) == "migration refused: a:1, b:2" and MigrationRefused(["a:1"]).codes == ("a:1",)
    healthy = {name: RoleFacts(name) for name in ROLES}
    cases: list[tuple[str, MemoryMigrationStore, list[MigrationFile]]] = [
        ("roles", MemoryMigrationStore(roles={**healthy, "socratic_ai_tutor_app": RoleFacts("socratic_ai_tutor_app", bypass_rls=True)}), [mig("family", 1)]),
        ("plan", MemoryMigrationStore(), [mig("family", 1), mig("family", 3), mig("elsewhere", 1)]),
        ("destructive", MemoryMigrationStore(), [mig("family", 1, "DROP TABLE x; TRUNCATE y;")]),
        ("migration roles", MemoryMigrationStore(), [mig("family", 1, "CREATE ROLE a; ALTER ROLE b;")]),
        ("lint", MemoryMigrationStore(facts=unlocked_table), [mig("family", 1, "CREATE TABLE family.t (learner_id text);")]),
    ]
    for name, store, files in cases:
        t, exporter = telemetry()
        with pytest.raises(MigrationRefused) as refused:
            run(migrate(files, store, exemptions={}, telemetry=t))
        records = logs(exporter, "db.migration_refused")
        assert len(records) == 1 and dict(records[0].attributes.items) == {"count": len(refused.value.codes)}, name
        assert records[0].level is Level.ERROR, name


def test_the_roles_a_run_requires_are_the_ones_it_was_given_and_the_order_of_contexts_is_the_one_it_was_given() -> None:
    required = {"custom_role": RoleSpec("custom_role", "a role that is not the platform's")}
    store = MemoryMigrationStore(roles={"custom_role": RoleFacts("custom_role", superuser=True)})
    with pytest.raises(MigrationRefused) as refused:
        run(ensure_roles(store, required))
    assert refused.value.codes == ("roles:superuser:custom_role",) and store.created == []
    ordered = MemoryMigrationStore()
    report = run(migrate([mig("alpha", 1, "SELECT 'alpha';"), mig("zeta", 1, "SELECT 'zeta';")], ordered, order=("zeta", "alpha")))
    assert ordered.executed == ["SELECT 'zeta';", "SELECT 'alpha';"] and [a.context for a in report.applied] == ["zeta", "alpha"]


def test_a_report_keeps_what_was_applied_whole_and_drops_a_notice_that_a_later_migration_mended() -> None:
    def facts(executed: list[str]) -> list[TableFacts]:
        mended = any("-- mended" in sql for sql in executed)
        policy = PolicyFacts("visible", "all", frozenset(), True, () if mended else ("app.role",))
        return [TableFacts("outcomes", "t", frozenset({"learner_id"}), True, True, (policy,))]

    first, second = mig("family", 1, "-- bypass\nSELECT 1;"), mig("family", 2, "-- mended\nSELECT 2;")
    store = MemoryMigrationStore(facts=facts)
    one = run(migrate([first], store))
    assert [(n.code, n.subject) for n in one.notices] == [("setting-bypass:visible", "outcomes.t")]
    both = run(migrate([first, second], store))  # the first is applied already: the second mends what it said
    assert both.applied == (Applied("family", 2, "step", second.checksum),) and both.notices == ()
    fresh = MemoryMigrationStore(facts=facts)
    report = run(migrate([first, second], fresh))
    assert report.applied == (Applied("family", 1, "step", first.checksum), Applied("family", 2, "step", second.checksum))
    assert report.notices == ()  # the notice of the first was true when it was said and is not now


# --- the model gateway -------------------------------------------------------------------------------------------------------------


def make_routes(**changes: Any) -> Routes:
    return Routes(
        [
            RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5", effort="low", fallbacks=True, timeout_s=3.0, connect_timeout_s=1.0),
            RouteSpec.of(ENTRY, "safety.classify", "claude-haiku-5-5", effort="low", thinking_off=True, structured=True, timeout_s=0.8, connect_timeout_s=0.4),
        ],
        **changes,
    )


class Permit:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        self.asked.append(purpose)
        return True


def ask(route: str = "tutoring.realize", **changes: Any) -> ModelRequest:
    return ModelRequest(**{"route": route, "system": "You are a gentle tutor.", "user": "The learner said: brave.", **changes})


def test_the_routes_know_their_base_url_and_api_version_and_hash_their_configuration_with_the_host() -> None:
    routes = make_routes()
    assert (routes.base_url, routes.api_version) == ("https://api.anthropic.com", "2026-10-21")
    other = make_routes(base_url="https://api.anthropic.com/", api_version="2026-10-22")
    assert (other.base_url, other.api_version) == ("https://api.anthropic.com/", "2026-10-22")
    route = routes.get("tutoring.realize").route  # type: ignore[union-attr]
    assert routes.config_hash("tutoring.realize") == route.config_hash(host="api.anthropic.com", api_version="2026-10-21")
    assert other.config_hash("tutoring.realize") == route.config_hash(host="api.anthropic.com", api_version="2026-10-22")
    with pytest.raises(EndpointMismatch, match="^a route sends to the processor entry whose hash it carries$"):
        Routes([RouteSpec(Route("tutoring.realize", "claude-opus-5-5", "ab" * 32), ENTRY)])


def test_a_structured_route_without_its_schema_is_a_defect_of_the_caller_and_the_failure_names_the_configuration() -> None:
    routes = make_routes()
    failure = prepare(routes, ask("safety.classify"), Permit())  # no schema for a structured route
    assert failure == ModelFailure(FailureKind.REJECTED, "safety.classify", routes.config_hash("safety.classify"))
    unstructured = prepare(routes, ask(schema={"type": "object"}), Permit())  # a schema for a free-text route
    assert unstructured == ModelFailure(FailureKind.REJECTED, "tutoring.realize", routes.config_hash("tutoring.realize"))
    assert prepare(routes, ask("nothing.here"), Permit()) == ModelFailure(FailureKind.UNKNOWN_ROUTE, "nothing.here")


def test_a_call_on_a_route_nobody_configured_is_counted_under_a_processor_called_unknown() -> None:
    gateway = Gateway(make_routes(), ScriptedTransport(), ManualClock())
    result = run(gateway.complete(ask("nothing.here")))
    assert isinstance(result, ModelFailure) and result.kind is FailureKind.UNKNOWN_ROUTE
    assert set(gateway.ledger.by_processor()) == {"unknown"} and gateway.ledger.by_processor()["unknown"].failures == 1


def test_a_calls_latency_is_the_time_the_transport_took_on_the_clock_it_was_given_and_nothing_else() -> None:
    clock = ManualClock()
    clock.advance(100.0)  # the clock does not start at zero: only the difference counts
    t, exporter = telemetry(clock)

    def slow(wire: WireRequest) -> WireResponse:
        clock.advance(0.25)
        return WireResponse(200, message_body())

    gateway = Gateway(make_routes(), ScriptedTransport(slow, lambda wire: WireResponse(200, message_body())), clock, telemetry=t)
    run(gateway.complete(ask(), permit=Permit()))
    run(gateway.complete(ask(), permit=Permit()))  # the second takes no time at all
    latencies = metrics(exporter, "model.latency_ms")
    assert [r.value for r in latencies] == [250.0, 0.0] and not any(r.is_count for r in latencies)
    assert [dict(r.attributes.items) for r in latencies] == [{"route": "tutoring.realize"}] * 2


def test_a_transport_that_is_a_little_slower_than_its_timeout_still_answers_within_the_gateways_own_guard() -> None:
    class Slow:
        async def send(self, wire: WireRequest) -> WireResponse:
            await asyncio.sleep(0.3)  # longer than the route's 0.2 s, shorter than the guard (the timeout and half a second more)
            return WireResponse(200, message_body())

    routes = Routes([RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5", effort="low", timeout_s=0.2, connect_timeout_s=0.1)])
    result = run(Gateway(routes, Slow(), ManualClock()).complete(ask(), permit=Permit()))
    assert isinstance(result, ModelReply)


class Defective:
    """Routes whose lookup raises: a defect inside the gateway, which must come out as a failure and not as an exception."""

    base_url, api_version, host = "https://api.anthropic.com", "2026-10-21", "api.anthropic.com"

    def __init__(self) -> None:
        self.lookups = 0

    def get(self, name: str) -> RouteSpec | None:
        self.lookups += 1
        if self.lookups == 1:  # the call's own lookup; the accounting after it asks again and must not meet the defect twice
            raise RuntimeError("a defect")
        return None

    def config_hash(self, name: str) -> str:
        return "c" * 64


def test_the_synchronous_gateway_counts_with_the_clock_and_turns_a_defect_or_a_transport_that_raises_into_typed_failures() -> None:
    clock = ManualClock()
    t, exporter = telemetry(clock)

    def slow(wire: WireRequest) -> WireResponse:
        clock.advance(0.125)
        return WireResponse(200, message_body())

    gateway = SyncGateway(make_routes(), ScriptedTransport(slow).sync(), clock, telemetry=t)
    assert isinstance(gateway.complete(ask(), permit=Permit()), ModelReply)
    assert [r.value for r in metrics(exporter, "model.latency_ms")] == [125.0] and len(metrics(exporter, "model.calls")) == 1

    t2, exporter2 = telemetry()
    broken = SyncGateway(Defective(), ScriptedTransport().sync(), ManualClock(), telemetry=t2)  # type: ignore[arg-type]
    failure = broken.complete(ask(), permit=Permit())
    assert failure == ModelFailure(FailureKind.INTERNAL, "tutoring.realize")
    assert [r.error.node for r in logs(exporter2, "unhandled.error") if r.error] == ["model.gateway"]
    assert len(metrics(exporter2, "model.calls")) == 1 and metrics(exporter2, "model.calls")[0].attributes.as_dict()["ok"] is False

    class Raising:
        def send(self, wire: WireRequest) -> WireResponse:
            raise ConnectionResetError("the connection broke")

    t3, exporter3 = telemetry()
    outage = SyncGateway(make_routes(), Raising(), ManualClock(), telemetry=t3).complete(ask(), permit=Permit())
    assert isinstance(outage, ModelFailure) and outage.kind is FailureKind.UNAVAILABLE
    assert [r.error.node for r in logs(exporter3, "unhandled.error") if r.error] == ["model.transport"]


def test_a_synchronous_recording_model_passes_the_permit_on_to_the_model_it_wraps() -> None:
    inner = ScriptedSyncModel(default=lambda request: reply_for(request))
    saved: list[Any] = []

    class Sink:
        def save(self, recording: Any) -> None:
            saved.append(recording)

    permit = Permit()
    SyncRecordingModel(inner, Sink()).complete(ask(), permit=permit)
    assert inner.permits == [permit] and len(saved) == 1


# --- the relay ---------------------------------------------------------------------------------------------------------------------


class Idle:
    """A store with nothing due, or that is away for its first `away` claims."""

    def __init__(self, away: int = 0) -> None:
        self.away, self.claims = away, 0

    def claim(self, source: OutboxSource, topics: Any, now: Any) -> Any:
        self.claims += 1
        if self.claims <= self.away:
            raise ConnectionError("the store is away")
        return self._nothing()

    @asynccontextmanager
    async def _nothing(self) -> Any:
        yield None


class Flaky(Idle):
    """A store that is away for the claims whose numbers it is given and answers the others (nothing due)."""

    def __init__(self, away_at: set[int]) -> None:
        super().__init__()
        self.away_at = away_at

    def claim(self, source: OutboxSource, topics: Any, now: Any) -> Any:
        self.claims += 1
        if self.claims in self.away_at:
            raise ConnectionError("the store is away")
        return self._nothing()


class Quiet:
    async def handle(self, row: OutboxRow) -> None:
        return None


def waits_of(monkeypatch: pytest.MonkeyPatch, relay: Relay, passes: int, **options: Any) -> list[float]:
    """The times `run_forever` waits for, in the passes it makes before it is told to stop (time itself is not waited for)."""
    waited: list[float] = []
    stop = asyncio.Event()

    async def wait_for(awaitable: Any, timeout: float) -> None:
        awaitable.close()
        waited.append(timeout)
        if len(waited) == passes:
            stop.set()

    async def go() -> None:
        monkeypatch.setattr(relay_module.asyncio, "wait_for", wait_for)
        await relay.run_forever(stop, **options)

    run(go())
    return waited


def test_a_relay_with_nothing_due_waits_a_second_between_passes_unless_told_another_interval() -> None:
    relay = Relay(Idle(), ManualClock())
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, relay, 3) == [1.0, 1.0, 1.0]
    other = Relay(Idle(), ManualClock())
    other.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, other, 2, poll_interval_s=0.25) == [0.25, 0.25]


def test_a_relay_whose_store_is_away_waits_twice_as_long_each_time_up_to_a_ceiling_and_starts_again_when_the_store_is_back() -> None:
    store = Idle(away=12)
    t, exporter = telemetry()
    relay = Relay(store, ManualClock(), telemetry=t)
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    with pytest.MonkeyPatch.context() as patch:
        waited = waits_of(patch, relay, 14, poll_interval_s=0.01)
    # failures 1 to 8 double the wait (0.02 ... 2.56); the exponent stops at 8, so the ninth to twelfth wait as the eighth did
    assert waited[:12] == pytest.approx([0.01 * 2 ** min(n, 8) for n in range(1, 13)])
    assert waited[12:] == [0.01, 0.01]  # the store came back: the pace of an idle relay again
    errors = logs(exporter, "unhandled.error")
    assert len(errors) == 12 and {r.error.node for r in errors if r.error} == {"outbox.relay"} and {r.level for r in errors} == {Level.ERROR}
    assert relay_module.MAX_BACKOFF_S == 30.0
    capped = Relay(Idle(away=3), ManualClock())
    capped.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    with pytest.MonkeyPatch.context() as patch:
        assert waits_of(patch, capped, 3, poll_interval_s=10.0) == [20.0, 30.0, 30.0]  # 20, then 40 and 80 are held to the ceiling


def test_a_store_that_comes_back_and_goes_away_again_is_waited_for_from_the_start_again() -> None:
    relay = Relay(Flaky({1, 2, 4}), ManualClock())  # claims 1, 2 and 4 fail; 3 and 5 find nothing due
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    with pytest.MonkeyPatch.context() as patch:
        waited = waits_of(patch, relay, 5, poll_interval_s=0.01)
    assert waited == pytest.approx([0.02, 0.04, 0.01, 0.02, 0.01])  # the second outage doubles from the first wait, not from the end of the first


def test_a_pass_takes_a_hundred_rows_at_most_unless_told_another_limit_and_a_handler_has_half_a_minute() -> None:
    store, clock = MemoryRelayStore(), ManualClock()
    relay = Relay(store, clock)
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    for n in range(150):
        store.add("tutoring.outbox", EVIDENCE, {"n": n})
    assert run(relay.run_once()).rows == 100 and run(relay.run_once(limit=7)).rows == 7 and run(relay.run_once()).rows == 43
    assert relay._timeout == 30.0  # a default the contexts rely on: a handler is cut off after half a minute


class Failing:
    def __init__(self, error: BaseException) -> None:
        self.error, self.calls = error, 0

    async def handle(self, row: OutboxRow) -> None:
        self.calls += 1
        raise self.error


def test_a_delivery_that_is_not_due_yet_is_left_alone_while_another_handler_of_the_row_is_tried() -> None:
    store, clock = MemoryRelayStore(), ManualClock()
    t, exporter = telemetry(clock)
    relay = Relay(store, clock, policy=RetryPolicy(max_attempts=3, base_delay_s=1.0), telemetry=t)
    slow, quick = Failing(RetryLater("busy", delay_s=100.0)), Failing(RetryLater("busy", delay_s=1.0))
    relay.register(SOURCE, EVIDENCE, "progress.evidence", slow)
    relay.register(SOURCE, EVIDENCE, "family.portal", quick)
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    first = run(relay.run_once())
    assert first == RelayCounts(rows=1, delivered=0, retried=2, dead=0, finished=0)  # both were tried, both are waiting: two retries counted
    assert [r.value for r in metrics(exporter, "outbox.retried")] == [1, 1]
    clock.advance(2.0)  # the quick one is due, the slow one waits for a hundred seconds
    second = run(relay.run_once())
    assert (slow.calls, quick.calls) == (1, 2) and second == RelayCounts(rows=1, delivered=0, retried=1, dead=0, finished=0)
    assert store.states[("tutoring.outbox", row, "progress.evidence")] == HandlerState("pending", 1, ManualClock().now() + timedelta(seconds=100.0))


def test_what_a_delivery_records_is_its_attempts_and_what_a_burial_counts_names_its_handler() -> None:
    store, clock = MemoryRelayStore(), ManualClock()
    t, exporter = telemetry(clock)
    relay = Relay(store, clock, telemetry=t)
    relay.register(SOURCE, EVIDENCE, "progress.evidence", Quiet())
    relay.register(SOURCE, EVIDENCE, "family.portal", Failing(GiveUp("cannot_apply")))
    row = store.add("tutoring.outbox", EVIDENCE, {"n": 1})
    assert run(relay.run_once()) == RelayCounts(rows=1, delivered=1, retried=0, dead=1, finished=1)
    assert store.states[("tutoring.outbox", row, "progress.evidence")] == HandlerState("delivered", 1)
    assert store.states[("tutoring.outbox", row, "family.portal")] == HandlerState("dead", 1)
    dead = metrics(exporter, "outbox.dead")
    assert [dict(r.attributes.items) for r in dead] == [{"handler": "family.portal", "source": "tutoring.outbox", "topic": EVIDENCE}]


def test_a_failure_is_kept_as_the_name_of_its_type_when_that_is_a_code_and_as_other_when_it_is_not() -> None:
    class Ünicode(Exception):  # a name with a character no code has
        pass

    class Plain(Exception):
        pass

    long_name = type("L" * 70, (Exception,), {})
    for error, code in ((Plain("x"), "error:plain"), (Ünicode("x"), "error:other"), (long_name("x"), "error:other"), (OSError("x"), "error:oserror")):
        store, clock = MemoryRelayStore(), ManualClock()
        relay = Relay(store, clock)
        relay.register(SOURCE, EVIDENCE, "progress.evidence", Failing(error))
        store.add("tutoring.outbox", EVIDENCE, {"n": 1})
        run(relay.run_once())
        assert next(iter(store.codes.values())) == code


# --- the emitter -------------------------------------------------------------------------------------------------------------------


def test_a_span_lasts_as_long_as_the_clock_says_and_a_span_that_took_no_time_lasts_no_time() -> None:
    clock = ManualClock()
    clock.advance(500.0)
    t, exporter = telemetry(clock)
    with t.span("turn.latency"):
        clock.advance(0.5)
    with t.span("turn.latency"):
        pass
    first, second = (r for r in exporter.records if isinstance(r, SpanRecord))
    assert (first.duration_ms, second.duration_ms) == (500.0, 0.0) and first.start_s == clock.now().timestamp() - 0.5


def test_a_record_holds_as_many_attributes_as_it_may_and_a_refusal_is_a_count_of_one_that_names_its_reason() -> None:
    samples = {Kind.ID: "learner-synthetic-1", Kind.NAME: "tutoring.realize", Kind.LABEL: Level.INFO, Kind.COUNT: 1, Kind.NUMBER: 0.5,
               Kind.FLAG: True, Kind.MILLIS: 1.0}
    fields = {key: samples[kind] for key, kind in list(KEYS.items())[:24]}
    t = Telemetry(InMemoryExporter(), ManualClock())  # not strict: a refusal is counted
    assert len(t.attrs(**fields)) == 24 and t.dropped == {}  # exactly as many as a record holds: nothing is dropped
    over = {key: samples[kind] for key, kind in list(KEYS.items())[:25]}
    assert len(t.attrs(**over)) == 24 and t.dropped == {"attribute_refused": 1}


def test_an_observation_keeps_the_attributes_it_was_given_and_a_dropped_emission_is_one_count_naming_the_reason() -> None:
    t, exporter = telemetry()
    attributes = t.attrs(route="tutoring.realize")
    t.observe("model.latency_ms", 12.5, attributes)
    t.count("model.calls", attributes)
    observed, counted = metrics(exporter, "model.latency_ms")[0], metrics(exporter, "model.calls")[0]
    assert (observed.value, observed.is_count, observed.attributes) == (12.5, False, attributes)
    assert (counted.value, counted.is_count, counted.attributes) == (1, True, attributes)
    lenient_exporter = InMemoryExporter()
    lenient = Telemetry(lenient_exporter, ManualClock())
    lenient.count("not.registered")
    (dropped,) = lenient_exporter.records
    assert isinstance(dropped, MetricRecord) and dropped.name == "telemetry.dropped" and dropped.value == 1 and dropped.is_count is True
    assert dropped.attributes.as_dict() == {"reason": "name_refused"}
    assert lenient.dropped == {"name_refused": 1}
