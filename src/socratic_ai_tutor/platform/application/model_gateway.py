"""The model gateway: the only way a context calls a model (specs/009-platform FR-PLT-5, T012, T016; PLT-D4, PLT-D11, PLT-D15).

A call is: find the route; check that the guardian's disclosure covers the route's processor if the route carries a learner's data
(FAM-P2: no permit, nothing is sent); build the request (`domain.wire`); send it with a timeout through a transport; turn what came back
into a `ModelReply` or a typed `ModelFailure`; count it. Nothing raises: an unexpected defect is a failure of kind `INTERNAL`, summarised
in telemetry without its message. There are no retries here: a turn's attempts and its pre-approved fallback belong to its caller
(TUT-P3), which knows how much of the latency budget is left; the provider's server-side refusal fallbacks are the one retry, and the
reply says when one ran.

The routes are checked when the gateway is built (FAM-P2 S5): each one's processor entry must be the entry its route names, list the
host the gateway sends to and be in the route's inference region, or the process does not start (`EndpointMismatch`).

Two shells share all of it: `Gateway` (async, for the lesson's path and the voice gateway) and `SyncGateway` (for code that is not async,
such as the safety context's guards). Record and replay wrap either, for the pipeline tier of the golden scenarios (`007` EVL-P2).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import EndpointMismatch, ProcessorEntry, entry_hash, verify_startup
from socratic_ai_tutor.platform.contracts.model import ModelPort, Permit, SyncModelPort
from socratic_ai_tutor.shared.clock import Clock

from ..domain.costs import Totals, UsageDelta, clean_key, hour_bucket
from ..domain.model import FailureKind, ModelFailure, ModelReply, ModelRequest, request_hash
from ..domain.recording import Recording
from ..domain.routes import PRICES, Price, Route, cost_micro_usd
from ..domain.telemetry import Level
from ..domain.wire import API_VERSION, BASE_URL, TransportError, WireRequest, WireResponse, build_wire, host_of, interpret
from .processors import ProcessorDeclaration
from .telemetry import Telemetry

__all__ = [
    "AsyncTransport", "Gateway", "Prepared", "RecordingModel", "RecordingSink", "ReplayModel", "RouteSpec", "Routes", "SyncGateway",
    "SyncRecordingModel", "SyncReplayModel", "SyncTransport", "Totals", "UsageLedger", "prepare",
]

# the gateway's own guard on a transport that does not keep its promise: the call's timeout and a little more
GUARD_MARGIN_S = 0.5


class AsyncTransport(Protocol):
    """Sends one request and returns the answer or a `TransportError`; it enforces the request's timeouts and never raises."""

    async def send(self, request: WireRequest) -> WireResponse | TransportError: ...


class SyncTransport(Protocol):
    def send(self, request: WireRequest) -> WireResponse | TransportError: ...


# --- routes -------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RouteSpec:
    """A route and the processor entry it sends to (what the guardian was shown and accepted)."""

    route: Route
    entry: ProcessorEntry

    @classmethod
    def of(cls, entry: ProcessorEntry, name: str, model: str, **options: Any) -> RouteSpec:
        """A route to `entry`: its hash is taken from the entry, so that the two cannot disagree."""
        return cls(Route(name=name, model=model, entry_hash=entry_hash(entry), **options), entry)


class Routes:
    """The configured routes. Building it is the startup check of FAM-P2 S5: a route whose entry is not the one it names, does not list
    the host the gateway sends to, or is in another region than the route's inference geography raises `EndpointMismatch`."""

    def __init__(self, specs: Iterable[RouteSpec], *, base_url: str = BASE_URL, api_version: str = API_VERSION) -> None:
        self.base_url = base_url
        self.api_version = api_version
        self.host = host_of(base_url)
        self._specs: dict[str, RouteSpec] = {}
        self._hashes: dict[str, str] = {}
        for spec in specs:
            name = spec.route.name
            if name in self._specs:
                raise ValueError("a route is configured once")
            if entry_hash(spec.entry) != spec.route.entry_hash:
                raise EndpointMismatch("a route sends to the processor entry whose hash it carries")
            verify_startup(spec.entry, endpoints=(self.host,), region=spec.route.inference_geo)
            self._specs[name] = spec
            self._hashes[name] = spec.route.config_hash(host=self.host, api_version=api_version)

    def get(self, name: str) -> RouteSpec | None:
        return self._specs.get(name)

    def config_hash(self, name: str) -> str:
        return self._hashes[name]

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    def declarations(self) -> tuple[ProcessorDeclaration, ...]:
        """What the gateway says about itself to the registry's startup check: each route's entry, the host it sends to, its region."""
        return tuple(ProcessorDeclaration(spec.entry, (self.host,), spec.route.inference_geo) for spec in self._specs.values())


# --- cost ---------------------------------------------------------------------------------------------------------------------


class UsageLedger:
    """What the calls cost, by route and model, and by processor: the figures `008` SC-OUT-9 divides by active learner-months (PLT-D14).
    Counts and sums only. Besides the totals since the process started, the ledger keeps what has not been stored yet, by hour (`drain`
    hands it over, `restore` takes back what a store refused): `application.costs.UsageRecorder` writes it to the database, which is where
    the cost exports are read (PLT-D25). A lock makes the counting and the hand-over whole when calls come from several threads."""

    def __init__(self, prices: Mapping[str, Price] | None = None) -> None:
        self._prices = dict(PRICES if prices is None else prices)
        self._totals: dict[tuple[str, str, str], Totals] = {}
        self._unsaved: dict[tuple[datetime, str, str, str], Totals] = {}
        self._lock = threading.Lock()

    def reply(self, reply: ModelReply, processor: str, at: datetime) -> int | None:
        """Count a reply made at `at`; returns its cost in micro-dollars, or None when the model has no price."""
        u = reply.usage
        geo = reply.inference_geo or "us"
        cost = cost_micro_usd(self._prices, reply.model, geo, u.input_tokens, u.output_tokens, u.cache_read_tokens, u.cache_write_tokens)
        self._count(
            (reply.route, reply.model, processor), at,
            Totals(1, 0, u.input_tokens, u.output_tokens, u.cache_read_tokens, u.cache_write_tokens, cost or 0, 1 if cost is None else 0),
        )
        return cost

    def failure(self, failure: ModelFailure, processor: str, at: datetime) -> None:
        self._count((failure.route, "", processor), at, Totals(calls=1, failures=1))

    def _count(self, key: tuple[str, str, str], at: datetime, totals: Totals) -> None:
        route, model, processor = clean_key(*key)
        bucket = hour_bucket(at)
        with self._lock:
            kept = (route, model, processor)
            self._totals[kept] = self._totals.get(kept, Totals()) + totals
            slot = (bucket, *kept)
            self._unsaved[slot] = self._unsaved.get(slot, Totals()) + totals

    def drain(self) -> list[UsageDelta]:
        """What has been counted since the last drain, by hour, route, model and processor, oldest first; the ledger forgets it (the totals
        below do not change)."""
        with self._lock:
            taken, self._unsaved = self._unsaved, {}
        return [UsageDelta(bucket, route, model, processor, totals) for (bucket, route, model, processor), totals in sorted(taken.items())]

    def restore(self, deltas: Iterable[UsageDelta]) -> None:
        """Take back deltas that a store did not keep: they are handed over again with what was counted since."""
        with self._lock:
            for item in deltas:
                slot = (item.bucket, item.route, item.model, item.processor)
                self._unsaved[slot] = self._unsaved.get(slot, Totals()) + item.totals

    def by_route(self) -> dict[str, Totals]:
        return self._sum(lambda key: key[0])

    def by_processor(self) -> dict[str, Totals]:
        return self._sum(lambda key: key[2])

    def total(self) -> Totals:
        return self._sum(lambda key: "all").get("all", Totals())

    def _sum(self, group: Callable[[tuple[str, str, str]], str]) -> dict[str, Totals]:
        out: dict[str, Totals] = {}
        with self._lock:
            held = list(self._totals.items())
        for key, totals in held:
            name = group(key)
            out[name] = out.get(name, Totals()) + totals
        return out


# --- one call -----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Prepared:
    spec: RouteSpec
    config_hash: str
    wire: WireRequest = field(repr=False)


def _permitted(permit: Permit | None, spec: RouteSpec) -> bool:
    if permit is None:
        return False
    try:
        return permit.permits(spec.entry, spec.route.purpose) is True
    except Exception:  # noqa: BLE001  (a permit that fails does not permit: fail closed)
        return False


def prepare(routes: Routes, request: ModelRequest, permit: Permit | None) -> Prepared | ModelFailure:
    """Everything before the call: the route, the guardian's permit for a route that carries a learner's data, the request on the wire."""
    spec = routes.get(request.route)
    if spec is None:
        return ModelFailure(FailureKind.UNKNOWN_ROUTE, request.route)
    route = spec.route
    config = routes.config_hash(route.name)
    if route.structured != (request.schema is not None):  # a structured route needs its schema and a free-text route takes none: a defect
        return ModelFailure(FailureKind.REJECTED, route.name, config)
    if route.learner_data and not _permitted(permit, spec):
        return ModelFailure(FailureKind.NOT_PERMITTED, route.name, config)
    return Prepared(spec, config, build_wire(route, request, base_url=routes.base_url))


class _Core:
    """What the async and the sync gateway share: the routes, the counting and the telemetry."""

    def __init__(self, routes: Routes, clock: Clock, ledger: UsageLedger | None, telemetry: Telemetry | None) -> None:
        self._routes = routes
        self._clock = clock
        self.ledger = ledger if ledger is not None else UsageLedger()
        self._telemetry = telemetry

    def _processor(self, route: str) -> str:
        spec = self._routes.get(route)
        return spec.entry.processor if spec is not None else "unknown"

    def _account(self, request: ModelRequest, result: ModelReply | ModelFailure, started: float) -> None:
        processor = self._processor(request.route)
        now = self._clock.now()
        cost = self.ledger.reply(result, processor, now) if isinstance(result, ModelReply) else None
        if isinstance(result, ModelFailure):
            self.ledger.failure(result, processor, now)
        t = self._telemetry
        if t is None:
            return
        elapsed_ms = max(0.0, (self._clock.monotonic() - started) * 1000.0)
        ok = isinstance(result, ModelReply)
        t.count("model.calls", t.attrs(route=request.route, ok=ok))
        t.observe("model.latency_ms", elapsed_ms, t.attrs(route=request.route))
        if isinstance(result, ModelReply):
            if cost:
                t.count("model.cost_micro_usd", t.attrs(route=request.route, model=result.model), cost)
        else:
            t.count("model.failures", t.attrs(route=request.route, failure=result.kind))
            t.log(Level.WARNING, "model.failure", t.attrs(route=request.route, failure=result.kind))

    def _defect(self, request: ModelRequest, error: Exception) -> ModelFailure:
        self._summarise(error, "model.gateway")
        return ModelFailure(FailureKind.INTERNAL, request.route)

    def _summarise(self, error: Exception, node: str) -> None:
        """The defect, as its type and frames: never its message."""
        if self._telemetry is not None:
            self._telemetry.log(Level.ERROR, "unhandled.error", error=error, node=node)


class Gateway(_Core):
    """`ModelPort` over an async transport."""

    def __init__(self, routes: Routes, transport: AsyncTransport, clock: Clock, *, ledger: UsageLedger | None = None,
                 telemetry: Telemetry | None = None) -> None:
        super().__init__(routes, clock, ledger, telemetry)
        self._transport = transport

    async def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        started = self._clock.monotonic()
        try:
            prepared = prepare(self._routes, request, permit)
            if isinstance(prepared, ModelFailure):
                result: ModelReply | ModelFailure = prepared
            else:
                result = interpret(prepared.spec.route, await self._send(prepared.wire), prepared.config_hash)
        except Exception as error:  # noqa: BLE001  (a gateway never raises: a defect is a typed failure, summarised)
            result = self._defect(request, error)
        self._account(request, result, started)
        return result

    async def _send(self, wire: WireRequest) -> WireResponse | TransportError:
        try:
            return await asyncio.wait_for(self._transport.send(wire), timeout=wire.timeout_s + GUARD_MARGIN_S)
        except TimeoutError:
            return TransportError("timeout")
        except Exception as error:  # noqa: BLE001  (a transport that raises is an outage as far as the caller is concerned)
            self._summarise(error, "model.transport")
            return TransportError("network")


class SyncGateway(_Core):
    """`SyncModelPort` over a sync transport (the transport enforces the timeouts)."""

    def __init__(self, routes: Routes, transport: SyncTransport, clock: Clock, *, ledger: UsageLedger | None = None,
                 telemetry: Telemetry | None = None) -> None:
        super().__init__(routes, clock, ledger, telemetry)
        self._transport = transport

    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        started = self._clock.monotonic()
        try:
            prepared = prepare(self._routes, request, permit)
            if isinstance(prepared, ModelFailure):
                result: ModelReply | ModelFailure = prepared
            else:
                result = interpret(prepared.spec.route, self._send(prepared.wire), prepared.config_hash)
        except Exception as error:  # noqa: BLE001  (a gateway never raises: a defect is a typed failure, summarised)
            result = self._defect(request, error)
        self._account(request, result, started)
        return result

    def _send(self, wire: WireRequest) -> WireResponse | TransportError:
        try:
            return self._transport.send(wire)
        except Exception as error:  # noqa: BLE001  (a transport that raises is an outage as far as the caller is concerned)
            self._summarise(error, "model.transport")
            return TransportError("network")


# --- record and replay ----------------------------------------------------------------------------------------------------------


class RecordingSink(Protocol):
    def save(self, recording: Recording) -> None: ...


class RecordingModel:
    """Asks the model it wraps and keeps each call's result under the hash of the request. For development and CI with synthetic data
    only: the composition refuses to build one in staging or the pilot (`adapters.model_recordings.recording_allowed`)."""

    def __init__(self, inner: ModelPort, sink: RecordingSink) -> None:
        self._inner, self._sink = inner, sink

    async def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        result = await self._inner.complete(request, permit=permit)
        self._sink.save(Recording(request_hash(request), request.route, result))
        return result


class SyncRecordingModel:
    def __init__(self, inner: SyncModelPort, sink: RecordingSink) -> None:
        self._inner, self._sink = inner, sink

    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        result = self._inner.complete(request, permit=permit)
        self._sink.save(Recording(request_hash(request), request.route, result))
        return result


class _Replay:
    """Answers each request with the result recorded for it, whatever the permit: a replay is the deterministic model of the pipeline
    tier (`007` EVL-P2). A request that was not recorded is a failure (`NOT_RECORDED`), never a guess; `used` and `missed` say what
    the run asked for."""

    def __init__(self, recordings: Mapping[str, Recording]) -> None:
        self._recordings = dict(recordings)
        self.used: set[str] = set()
        self.missed: list[str] = []

    def _answer(self, request: ModelRequest) -> ModelReply | ModelFailure:
        key = request_hash(request)
        recording = self._recordings.get(key)
        if recording is None:
            self.missed.append(key)
            return ModelFailure(FailureKind.NOT_RECORDED, request.route)
        self.used.add(key)
        return recording.result

    def unused(self) -> frozenset[str]:
        """The recordings no request asked for: a scenario that no longer asks what it used to has changed."""
        return frozenset(self._recordings) - self.used


class ReplayModel(_Replay):
    async def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        return self._answer(request)


class SyncReplayModel(_Replay):
    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        return self._answer(request)
