"""PLT-P1 end to end: canary utterances and passages of essays and inquiries, in English, accented Latin, Greek letters, the symbols of logic
and mathematics and other scripts, with the personal-information patterns of an English-speaking learner (an email address, a phone number, a
street address, a display name), through the real parts of the platform on a real PostgreSQL 16 (specs/009-platform PLT-P1, T020, T100, SC-PLT-2,
SC-PLT-11; the throwaway server of `tests/pg.py`, skipped where it is not installed). Synthetic data only: every name, number and address below
is invented.

This is golden T1 without the collector container (there is no Docker in the development sandbox): the canaries go in as the learner's words
and as the owner's content, and the audit looks at everything that leaves. What runs: the migrator (with telemetry), the processor registry loaded
from its table and the startup check, a turn of the graph per canary with a node that fails with the learner's words in the exception, the model
gateway (real routes, permit, request building and typed failures) on a scripted transport whose provider echoes the prompt in its error message,
on a route that carries a learner's data and, for a passage, on one that carries none, the importer command over passages of essays and inquiries,
the outbox relay on PostgreSQL with a handler that fails with the row's text in its message until the row is dead, legacy code that logs the turn's
state with `%r`, `%s` and an f-string, and a vendor's logger and the vendors' own spans and logs that do not pass the emitter.

What is audited: the backend (every exported record after the collector's processors, simulated from the rendered configuration, and the
vendors' records after them), the process's standard output (the JSON lines the exporter writes, the importer's printed lines and the legacy
stream), and the platform's own tables in PostgreSQL. None of them holds a canary, in the form it was written, as JSON would escape it, or in part
(the marker, the words after it, a half of a long text). The audit is not vacuous: the canaries are in the context's own outbox table and in the
requests that went to the processor, and the same audit finds one that is planted behind a collector without its redaction processor.

NOT built: the same audit with a real collector (the OpenTelemetry Collector with its `redaction` processor running in a container, SC-PLT-2's
own wording). The collector's configuration is rendered and checked, and its effect is simulated from the configuration, not run.
"""

from __future__ import annotations

import asyncio
import copy
import io
import json
import logging
import os
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import RegistryRow
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter, JsonLinesExporter, StdlibLogBridge
from socratic_ai_tutor.platform.adapters.fake_model import ScriptedTransport
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.adapters.pg_outbox import PgRelayStore
from socratic_ai_tutor.platform.adapters.pg_registry import load_registry, registry_insert_sql
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.model_gateway import Gateway, Routes, RouteSpec
from socratic_ai_tutor.platform.application.processors import ensure_startup
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.application.telemetry import Record, Telemetry
from socratic_ai_tutor.platform.contracts.outbox import OutboxRow, outbox_ddl
from socratic_ai_tutor.platform.domain.collector import render_collector_config
from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelRequest
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.platform.domain.telemetry import Level, wire_form
from socratic_ai_tutor.platform.domain.wire import TransportError, WireResponse
from socratic_ai_tutor.shared.clock import ManualClock
from tests.property.platform.oracles import forward, leaked, text_of
from tests.property.platform.strategies import Node
from tests.property.platform.system import CONTENT_ROUTE, ENTRY, NO_LEARNER_DATA, SIGNAL, TurnState, Yes, run_importer

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

MARKER = "ZQ03"
CANARIES = (
    "ZQ0301 I want to eat a brave apple",
    "ZQ0302 Voilà un café crème, très déçu, señor Núñez",
    "ZQ0303 Φιλοσοφία εὐδαιμονία αβγ δεζ",
    "ZQ0304 ∀x (P(x) → Q(x)) ∧ ¬∃y R(y) ⊢ ∴ ⊥ and x ∈ ℝ",
    "ZQ0305 Привет, я люблю математику",
    "ZQ0306 我喜欢数学和哲学",
    "ZQ0307 my name is Quill Merrow and my email is ada.merrow@example.test",
    "ZQ0308 call me on +1 415 555 0134 or at (415) 555-0134",
    "ZQ0309 I live at 12 Oak Street apartment 304, Springfield and go to Maple Grove School",
    'ZQ0310 Suppose a promise is made in a hurry and kept at a cost: "I said I would, so I will" is a reason, though it names no benefit.',
    "ZQ0311 If P implies Q and Q implies R, then P implies R; yet the pupil asked why the chain should be trusted.\nThat question is the real subject.",
    "ZQ0312 Inquiry: when is a definition a discovery and when is it a decision? Consider the word \"triangle\" before the angles are measured.",
)
PASSAGE_CANARIES = CANARIES[-3:]  # passages of an essay and of an inquiry: the owner's content, which no learner-data type protects (PLT-P1 A6)
OUTCOMES = ("ok", "rejected", "refused", "timeout", "outage")
SOURCE = OutboxSource("tutoring.outbox")
TOPIC = "tutoring.evidence"
PLATFORM_TABLES = ("public.outbox_deliveries", "public.outbox_dead_letters", "public.schema_migrations", "public.processor_registry")


class Both:
    """The exporter of a process: records kept for the test, and the JSON lines a log collector would read from standard output."""

    def __init__(self, stream: io.StringIO) -> None:
        self.memory = InMemoryExporter()
        self.lines = JsonLinesExporter(stream)

    def export(self, record: Record) -> None:
        self.memory.export(record)
        self.lines.export(record)


class Failing:
    """A handler that cannot apply a row, and says why with the row's words."""

    async def handle(self, row: OutboxRow) -> None:
        raise ValueError(f"cannot apply {row.payload['text']}")


def answer_for(outcome: str, text: str) -> WireResponse | TransportError:
    return {
        "ok": WireResponse(200, b'{"type":"message","model":"claude-opus-5-5","stop_reason":"end_turn","content":[{"type":"text","text":"Good!"}],"usage":{}}'),
        "rejected": WireResponse(  # the provider's message echoes the prompt, as providers do
            400, json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": f"bad request: {text}"}}).encode()),
        "refused": WireResponse(200, b'{"stop_reason":"refusal","content":[]}'),
        "timeout": TransportError("timeout"),
        "outage": WireResponse(529, b"{}"),
    }[outcome]


class Process:
    """One process of the service, with every way it has to say something."""

    def __init__(self, connection: Any, connect: Any) -> None:
        self.connection = connection
        self.clock = ManualClock()
        self.stdout = io.StringIO()
        self.importer_out = io.StringIO()  # what the importer command prints
        self.exporter = Both(self.stdout)
        self.telemetry = Telemetry(self.exporter, self.clock, strict=False)  # as in production: a refused field is dropped, not raised
        self.legacy_stream = io.StringIO()
        self.legacy = logging.Logger("legacy")
        handler = logging.StreamHandler(self.legacy_stream)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        self.legacy.addHandler(handler)
        self.vendor_log = logging.Logger("httpx.client")
        self.vendor_log.addHandler(StdlibLogBridge(self.telemetry, logging.DEBUG))
        self.vendor_records: list[dict[str, Any]] = []
        self.requests_to_processor: list[bytes] = []
        self.relay = Relay(PgRelayStore(connect), self.clock, policy=RetryPolicy(max_attempts=2, base_delay_s=1.0), telemetry=self.telemetry)
        self.relay.register(SOURCE, TOPIC, "progress.evidence", Failing())
        self.routes = Routes([
            RouteSpec.of(ENTRY, "tutoring.realize", "claude-opus-5-5", effort="low", fallbacks=True),
            RouteSpec.of(ENTRY, CONTENT_ROUTE, "claude-opus-5-5", effort="low", fallbacks=True, **NO_LEARNER_DATA),  # a route that carries no learner's data
        ])

    async def turn(self, number: int, text: str) -> None:
        """One turn of the graph with `text` in the learner's transcript, failing at a node, and everything around it."""
        state = TurnState.of(text)
        nodes = list(Node)
        fail_at = number % (len(nodes) + 1)  # one of the nodes, or none
        try:
            for index, node in enumerate(nodes):
                with self.telemetry.span("graph.node", self.telemetry.attrs(node=node, session_id=f"sess-synthetic-{number}"), node=node.value):
                    if index == fail_at:
                        raise ValueError(f"the learner said {text}")
        except ValueError as error:
            self.telemetry.log(Level.ERROR, "unhandled.error", error=error, node="guard_out")
            self.legacy.error("turn failed, state=%r", state)
            self.legacy.error("turn failed, state=%s", state)
            self.legacy.error("the nickname is %r and the transcript %r", state.nickname, state.transcript)
            try:
                self.legacy.error(f"the transcript was {state.transcript}")  # an f-string: it raises
            except Exception as refused:  # noqa: BLE001  (legacy code that logs what it caught)
                self.legacy.error("could not log the transcript: %s", refused)
        outcome = OUTCOMES[number % len(OUTCOMES)]
        transport = ScriptedTransport(answer_for(outcome, text))
        gateway = Gateway(self.routes, transport, self.clock, telemetry=self.telemetry)
        result = await gateway.complete(ModelRequest("tutoring.realize", "You are a gentle tutor.", text), permit=Yes())
        self.requests_to_processor.extend(request.body for request in transport.requests)
        if isinstance(result, ModelFailure):
            assert result.kind in set(FailureKind)
        if text in PASSAGE_CANARIES:  # the owner's content: reviewed on a route with no learner's data and no permit, and imported
            review = ScriptedTransport(answer_for(outcome, text))
            reviewed = await Gateway(self.routes, review, self.clock, telemetry=self.telemetry).complete(ModelRequest(CONTENT_ROUTE, "You review essays.", text))
            self.requests_to_processor.extend(request.body for request in review.requests)
            assert not isinstance(reviewed, ModelFailure) or reviewed.kind is not FailureKind.NOT_PERMITTED  # no permit is asked on such a route
            run_importer(self.telemetry, self.importer_out, [text], 0 if number % 2 else -1, lambda passage: ValueError(f"cannot read the passage: {passage}"))
        self.vendor_log.warning("request failed for %s: %s", "the learner", text)
        self.vendor_log.info("POST https://api.anthropic.com/v1/messages %s", text)
        self.vendor_records.append({"signal": "traces", "name": "HTTP POST", "attributes": {"http.request.body": text, "gen_ai.prompt": text}, "body": None})
        self.vendor_records.append({"signal": "logs", "name": "httpx.request", "attributes": {"user": text, "text": text}, "body": text})
        async with self.connection.transaction():
            await self.connection.execute(
                "INSERT INTO tutoring.outbox (topic, payload) VALUES ($1, $2::jsonb)", TOPIC, json.dumps({"event_id": f"evt-{number}", "text": text}, ensure_ascii=False)
            )
        for _ in range(3):  # the relay: first attempts fail and wait, the second ones fail and bury the row
            await self.relay.run_once()
            self.clock.advance(60.0)

    def backend(self, config: Any) -> list[str]:
        """What reaches the backend: our records and the vendors' after the collector's processors."""
        texts = []
        for record in self.exporter.memory.records:
            form = wire_form(record)
            body = form["name"] if form["kind"] == "log" else None
            texts.append(text_of(forward(config, SIGNAL[str(form["kind"])], {**form, "body": body})))
        texts.extend(text_of(forward(config, str(vendor["signal"]), vendor)) for vendor in self.vendor_records)
        return texts

    def standard_output(self) -> list[str]:
        """The process's standard output as a log collector reads it: the exporter's JSON lines (decoded, and as written), the importer's printed
        lines and the legacy stream."""
        lines = self.stdout.getvalue().splitlines()
        return [text_of(json.loads(line)) for line in lines] + lines + [self.importer_out.getvalue(), self.legacy_stream.getvalue()]


async def tables_as_text(connection: Any, tables: tuple[str, ...]) -> dict[str, str]:
    return {table: "\n".join(r["row"] for r in await connection.fetch(f"SELECT t::text AS row FROM {table} t")) for table in tables}


async def outbox_texts(connection: Any) -> set[str]:
    """The texts the context's own outbox holds, exactly as they were written (the canaries were really in the system)."""
    return {row["text"] for row in await connection.fetch("SELECT payload->>'text' AS text FROM tutoring.outbox")}


async def prepared(pg_database: Any, telemetry: Telemetry) -> Any:
    connection = await pg_database.connect()
    await migrate([f for f in discover()[0] if f.context == "platform"], PgMigrationStore(connection), telemetry=telemetry)
    await connection.execute("CREATE SCHEMA tutoring")
    await connection.execute(outbox_ddl("tutoring"))
    return connection


def run(coroutine):
    return asyncio.run(coroutine)


def as_json_escaped(text: str) -> str:
    return json.dumps(text)[1:-1]  # the form a log line in ASCII has


def present(text: str, haystack: str) -> bool:
    return text in haystack or as_json_escaped(text) in haystack


@pytest.mark.invariant("PLT-P1", "integration")
def test_golden_t1_canary_transcripts_leave_nothing_the_backend_standard_output_or_the_platforms_tables_hold(pg_database) -> None:
    async def scenario() -> None:
        stream = io.StringIO()
        probe = Telemetry(Both(stream), ManualClock())
        connection = await prepared(pg_database, probe)
        process = Process(connection, pg_database.connect)
        try:
            process.telemetry.log(Level.INFO, "startup.check_passed", process.telemetry.attrs(count=0))
            await connection.execute(registry_insert_sql(RegistryRow(ENTRY, frozenset({"core"}))))
            ensure_startup(await load_registry(connection), process.routes.declarations(), process.telemetry)
            for number, text in enumerate(CANARIES, start=1):
                await process.turn(number, text)

            # what left toward the processor and what is in the context's own table: the canaries were really in the system
            sent = b"\n".join(process.requests_to_processor).decode("utf-8")
            assert all(present(text, sent) for text in CANARIES)
            assert await outbox_texts(connection) == set(CANARIES)
            printed = process.importer_out.getvalue().splitlines()
            assert len(printed) == len(PASSAGE_CANARIES) and all(line.startswith(("imported 1 passages", "refused: unreadable-passage 1 of 1")) for line in printed)
            dead = await connection.fetchval("SELECT count(*) FROM public.outbox_dead_letters")
            assert dead == len(CANARIES)  # every row failed until it was buried, with the row's words in the exception
            assert len(process.exporter.memory.records) > 10 * len(CANARIES)
            assert process.telemetry.dropped == {}  # the platform's own emissions were all accepted: nothing was refused by the allow-list

            config = render_collector_config()
            backend = "\n".join(process.backend(config))
            output = "\n".join(process.standard_output())
            tables = await tables_as_text(connection, PLATFORM_TABLES)
            audited = {"the backend": backend, "standard output": output, **tables}
            for place, text in audited.items():
                assert leaked(text, CANARIES) == [], place
                assert [c for c in CANARIES if as_json_escaped(c) in text] == [], place  # as an ASCII log line would write it
                assert MARKER not in text, place  # nor a part of one
            for seen in ('"socratic.node"', '"socratic.error.type": "ValueError"', '"socratic.error.frames"', '"body": "dropped"', '"outbox.dead"'):
                assert seen in backend, seen  # the backend did receive our spans, error summaries and metrics, and the vendors' bodies were dropped
            assert tables["public.outbox_dead_letters"].count("error:valueerror") == len(CANARIES)
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_the_audit_is_not_vacuous_it_finds_a_canary_behind_a_collector_without_its_redaction_processor(pg_database) -> None:
    async def scenario() -> None:
        stream = io.StringIO()
        telemetry = Telemetry(Both(stream), ManualClock())
        connection = await prepared(pg_database, telemetry)
        process = Process(connection, pg_database.connect)
        try:
            await process.turn(2, CANARIES[1])
            config = render_collector_config()
            assert leaked("\n".join(process.backend(config)), CANARIES) == []
            broken = copy.deepcopy(config)
            for pipeline in broken["service"]["pipelines"].values():
                pipeline["processors"] = [step for step in pipeline["processors"] if step not in ("redaction", "transform/log_body")]
            found = leaked("\n".join(process.backend(broken)), CANARIES)
            assert found == [CANARIES[1]]  # the vendors' spans and logs carry the words when nothing strips them
            assert CANARIES[1] in await outbox_texts(connection)  # and the sweep of a table finds one that is there
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.invariant("PLT-P1", "integration")
def test_the_platforms_own_tables_hold_codes_counts_and_names_only(pg_database) -> None:
    async def scenario() -> None:
        stream = io.StringIO()
        process_telemetry = Telemetry(Both(stream), ManualClock())
        connection = await prepared(pg_database, process_telemetry)
        process = Process(connection, pg_database.connect)
        try:
            for number, text in enumerate(CANARIES[:3], start=1):
                await process.turn(number, text)
            states = await connection.fetch("SELECT handler, status, attempts, last_code FROM public.outbox_deliveries")
            assert {(r["handler"], r["status"], r["attempts"], r["last_code"]) for r in states} == {("progress.evidence", "dead", 2, "error:valueerror")}
            letters = await connection.fetch("SELECT source, handler, topic, attempts, code FROM public.outbox_dead_letters")
            assert {tuple(r.values()) for r in letters} == {("tutoring.outbox", "progress.evidence", TOPIC, 2, "error:valueerror")}
            history = await connection.fetch("SELECT context, version, checksum FROM public.schema_migrations ORDER BY version")
            assert [(r["context"], r["version"]) for r in history] == [("platform", f.version) for f in discover()[0] if f.context == "platform"]
        finally:
            await connection.close()

    run(scenario())
