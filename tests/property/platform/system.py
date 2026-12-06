"""A process that emits telemetry in every way the platform allows or fails to prevent, and the backend that receives it (PLT-P1).

`System` has the emitter and its exporter, the conventional logger of code that does not use the emitter (its stream is the process's
standard output, which is collected), the output of the importer command (also standard output: it prints counts and codes), a
standard-library logger of a vendor's client with the platform's bridge on it, the collector's configuration, and the vendors' own
emissions, which reach the collector without passing the emitter. `backend()` is what the backend holds: our records and the vendors' after
the collector (simulated from its configuration), and the standard output.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter, StdlibLogBridge
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedTransport
from socratic_ai_tutor.platform.application.model_gateway import Gateway, Routes, RouteSpec
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.outbox import OutboxRow
from socratic_ai_tutor.platform.domain.collector import render_collector_config
from socratic_ai_tutor.platform.domain.model import ModelRequest
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.platform.domain.production import ProductionConfigError, require_safe_environment
from socratic_ai_tutor.platform.domain.telemetry import KEYS, SPANS, WIRE_KEYS, Level, TelemetryRefused, wire_form
from socratic_ai_tutor.platform.domain.wire import TransportError, WireResponse
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname, Transcript
from tests.property.platform.oracles import forward, leaked, s1_holds, s3_holds, text_of
from tests.unit.platform.doubles import MemoryRelayStore

ENTRY = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "synthetic", ("synthetic text",))
SIGNAL = {"span": "traces", "metric": "metrics", "log": "logs"}
EXPECTED_KEYS = {f"socratic.{key}" for key in KEYS} | {"socratic.error.type", "socratic.error.frames", "socratic.error.node"}
NO_LEARNER_DATA = {"learner_data": False}  # the route's flag, under the name it still has until the rename (T103): a route that carries none of a learner's data
CONTENT_ROUTE = "content.review"  # a route of the tests for the owner's content: an essay passage in the request, no learner's data, no permit


class Yes:
    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        return True


@dataclass(frozen=True)
class TurnState:
    """The state a turn graph holds: a learner's data in the kernel's types, as the platform's contract has it."""

    transcript: Transcript
    nickname: Nickname
    contact: GuardianContact
    turn: int = 1

    @classmethod
    def of(cls, text: str) -> TurnState:
        """A turn's state whose learner-data values all hold `text`."""
        return cls(Transcript(text), Nickname(text[:40]), GuardianContact(text[:200]))


class System:
    def __init__(self, *, strict: bool) -> None:
        self.clock = ManualClock()
        self.exporter = InMemoryExporter()
        self.telemetry = Telemetry(self.exporter, self.clock, strict=strict)
        self.strict = strict
        self.legacy_stream = io.StringIO()
        self.stdout = io.StringIO()  # what the importer command prints
        self.legacy = logging.Logger("legacy")
        handler = logging.StreamHandler(self.legacy_stream)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        self.legacy.addHandler(handler)
        self.vendor_log = logging.Logger("httpx.client")
        self.vendor_log.addHandler(StdlibLogBridge(self.telemetry, logging.DEBUG))
        self.config = render_collector_config()
        self.vendor_records: list[dict[str, Any]] = []
        self.started_with: list[Mapping[str, str]] = []
        self.canaries: set[str] = set()
        self.relay_store = MemoryRelayStore()
        self.relay = Relay(self.relay_store, self.clock, policy=RetryPolicy(max_attempts=3, base_delay_s=1.0), telemetry=self.telemetry)
        self.relay.register(OutboxSource("tutoring.outbox"), "tutoring.evidence", "progress.evidence", _Failing(self))

    # -- the actions ---------------------------------------------------------------------------------------------------------

    def emit_count(self, fields: Mapping[str, object]) -> None:
        try:
            self.telemetry.count("outbox.delivered", self.telemetry.attrs(**fields))
        except TelemetryRefused:
            assert self.strict  # a lenient emitter never raises

    def emit_span(self, name: str, fields: Mapping[str, object], make_error: Any, text: str) -> None:
        try:
            with self.telemetry.span(name, self.telemetry.attrs(**fields), node="realize"):
                local_state = text  # noqa: F841  (a local that a traceback with variables would show)
                if make_error is not None:
                    raise make_error(text)
        except TelemetryRefused:
            assert self.strict
        except BaseException as error:  # noqa: BLE001  (the business exception goes on; the test is what catches it)
            assert make_error is not None and not isinstance(error, TelemetryRefused)

    def emit_observe(self, fields: Mapping[str, object]) -> None:
        try:
            self.telemetry.observe("model.latency_ms", 12.5, self.telemetry.attrs(**fields))
        except TelemetryRefused:
            assert self.strict

    def emit_log(self, event: str, fields: Mapping[str, object], make_error: Any, text: str) -> None:
        error = make_error(text) if make_error is not None else None
        try:
            self.telemetry.log(logging_level(), event, self.telemetry.attrs(**fields), error=error, node="guard_out")
        except TelemetryRefused:
            assert self.strict

    def emit_stdlib(self, text: str, with_error: bool) -> None:
        self.vendor_log.warning("request failed for %s: %s", "the learner", text)
        if with_error:
            try:
                raise ConnectionError(f"could not send {text}")
            except ConnectionError:
                self.vendor_log.exception("send failed: %s", text)

    def emit_legacy(self, text: str) -> None:
        state = TurnState.of(text)
        self.legacy.error("turn failed, state=%r", state)
        self.legacy.error("turn failed, state=%s", state)  # a dataclass prints as its repr
        self.legacy.error("the nickname is %r and the transcript %r", state.nickname, state.transcript)
        try:
            self.legacy.error(f"the transcript was {state.transcript}")
        except Exception as error:  # noqa: BLE001  (the f-string raises: legacy code that logs what it caught)
            self.legacy.error("could not log the transcript: %s", error)

    def inject(self, record: Mapping[str, Any]) -> None:
        self.vendor_records.append(dict(record))

    def start(self, environ: Mapping[str, str]) -> bool:
        try:
            require_safe_environment(environ)
        except ProductionConfigError:
            return False
        self.started_with.append(environ)
        return True

    def gateway_call(self, text: str, outcome: str, carries_learner_data: bool = True) -> None:
        """A model call on a route that carries a learner's data (with the guardian's permit) or on one that carries none (an essay passage to
        review: no permit is asked). The provider's rejection echoes the request, as providers do."""
        answers = {
            "ok": WireResponse(200, b'{"type":"message","model":"claude-opus-5-5","stop_reason":"end_turn","content":[{"type":"text","text":"Good!"}],"usage":{}}'),
            "rejected": WireResponse(400, json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": f"bad request: {text}"}}).encode()),
            "refused": WireResponse(200, b'{"stop_reason":"refusal","content":[]}'), "timeout": TransportError("timeout"), "outage": WireResponse(529, b"{}"),
        }
        if carries_learner_data:
            route, permit = "tutoring.realize", Yes()
            spec = RouteSpec.of(ENTRY, route, "claude-opus-5-5", effort="low", fallbacks=True)
        else:
            route, permit = CONTENT_ROUTE, None
            spec = RouteSpec.of(ENTRY, route, "claude-opus-5-5", effort="low", fallbacks=True, **NO_LEARNER_DATA)
        gateway = Gateway(Routes([spec]), ScriptedTransport(answers[outcome]), self.clock, telemetry=self.telemetry)
        asyncio.run(gateway.complete(ModelRequest(route, "You are a gentle tutor.", text), permit=permit))

    def importer_run(self, passages: Sequence[str], fail_at: int, make_error: Any) -> None:
        run_importer(self.telemetry, self.stdout, passages, fail_at, make_error)

    def relay_row(self, text: str) -> None:
        self.relay_store.add("tutoring.outbox", "tutoring.evidence", {"text": text, "learner_id": "learner-synthetic-1"})
        asyncio.run(self.relay.run_once())
        self.clock.advance(30.0)

    # -- the backend and the invariant ----------------------------------------------------------------------------------------

    def backend(self) -> list[str]:
        texts: list[str] = []
        for record in self.exporter.records:
            form = wire_form(record)
            body = form["name"] if form["kind"] == "log" else None
            texts.append(text_of(forward(self.config, SIGNAL[str(form["kind"])], {**form, "body": body})))
        texts.extend(text_of(forward(self.config, str(v["signal"]), v)) for v in self.vendor_records)
        texts.append(self.legacy_stream.getvalue())
        texts.append(self.stdout.getvalue())
        return texts

    def s1(self) -> bool:
        return all(s1_holds(wire_form(record), EXPECTED_KEYS) for record in self.exporter.records)

    def s3(self) -> bool:
        return s3_holds(self.config, EXPECTED_KEYS)

    def s4(self) -> bool:
        from tests.property.platform.oracles import production_must_stop

        def production(env: Mapping[str, str]) -> bool:
            return env.get("SOCRATIC_AI_TUTOR_ENV", "").strip().lower() not in ("development", "test")

        return not any(production(env) and production_must_stop(env) for env in self.started_with)

    def p(self) -> bool:
        return not leaked("\n".join(self.backend()), self.canaries)

    def j(self) -> bool:
        return self.p() and self.s1() and self.s3() and self.s4()


class _Failing:
    """A handler of the relay that fails with a message that holds the row's text, now and then."""

    def __init__(self, system: System) -> None:
        self._system = system
        self._calls = 0

    async def handle(self, row: OutboxRow) -> None:
        self._calls += 1
        if self._calls % 2 == 1:
            raise ValueError(f"cannot apply {row.payload['text']}")


def run_importer(telemetry: Telemetry, out: io.StringIO, passages: Sequence[str], fail_at: int, make_error: Any) -> None:
    """The importer command (PLT-D35, FR-PLT-21) over passages of the owner's essays and inquiries: it reads each, counts what it read and prints
    counts and codes, never text. A passage it cannot read raises, with a careless message that names the passage, and the command's handler
    reports the failure through the emitter, which keeps the exception's type, frames and node and nothing of its message."""
    read = 0
    try:
        with telemetry.span("job.run", telemetry.attrs(component="curriculum.importer"), node="importer"):
            for index, passage in enumerate(passages):
                if index == fail_at:
                    raise make_error(passage)
                read += 1
    except BaseException as error:  # noqa: BLE001  (the command's handler: the failure is reported by its type and frames, and the run ends)
        telemetry.log(Level.ERROR, "unhandled.error", error=error, node="importer")
        out.write(f"refused: unreadable-passage {read + 1} of {len(passages)}\n")
        return
    telemetry.count("job.runs", telemetry.attrs(component="curriculum.importer", ok=True))
    out.write(f"imported {read} passages\n")


def logging_level() -> Any:
    from socratic_ai_tutor.platform.domain.telemetry import Level

    return Level.WARNING


def registered_spans() -> list[str]:
    return sorted(SPANS)


def all_wire_keys() -> frozenset[str]:
    return WIRE_KEYS
