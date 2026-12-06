"""PLT-P1 for the turn graph: a real LangGraph graph with a pause for the learner's answer, its state in PostgreSQL, and everything that leaves the
process audited (specs/009-platform T127, PLT-P1 S4, A11; SC-PLT-2; specs/001-tutoring T160, T163).

What runs, with no double of the library: a `StateGraph` of stub nodes whose state holds the learner's utterance, a passage of an essay (the owner's
content) and the learner's answer; `interrupt()` in the node that asks and `Command(resume=...)` to answer it; each node run through a wrapper that emits
the span `graph.node` and nothing else (the node's label and the session's id; a pause for the learner is control flow and not a failure); the saver is
LangGraph's own `PostgresSaver` on the platform's scoped connection, every operation of it in a lease of the learner (`LeasedSaver`, the shape of the
checkpointer adapter that `001` writes), on the real tables of `tutoring_cp`; the libraries' loggers are left at their defaults. Two learners run through
one pool, each with canaries of her own (in English and in accented Latin).

What is audited: the backend (every exported record after the collector's processors, simulated from the rendered configuration), the process's standard
output and error and its log records, and the platform's own tables. None holds a canary, in the form it was written, as JSON escapes it, or in part. The
checkpoint tables are the exception that is the point: they hold the learner's own canaries, in all three tables, and the sweep finds none in a row of
another learner. A node that raises a validation error that echoes an input value (as pydantic's does) reaches the exporter as a summary (the type of the
error and the names of the functions it passed), and the words that the exception holds stay in the learner's own checkpoint rows. The audit is shown to
see a canary that is planted on standard output and in a log record.

NOT built here: the same audit with a real collector in a container (as `test_telemetry_redaction.py`: the configuration is rendered and its effect
simulated), and the model gateway's part of a turn (a stub node stands in for the call).
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field, ValidationError

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter, JsonLinesExporter
from socratic_ai_tutor.platform.adapters.pg_catalog import SweepFinding, sweep
from socratic_ai_tutor.platform.adapters.pg_scoped_connection import ThreadConnection, open_thread_leases
from socratic_ai_tutor.platform.application.telemetry import Record, Telemetry
from socratic_ai_tutor.platform.application.thread_lease import PooledThreadLeases
from socratic_ai_tutor.platform.domain.collector import render_collector_config
from socratic_ai_tutor.platform.domain.telemetry import Level, wire_form
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.platform.checkpoint_pg import CheckpointDeployment, deployed
from tests.integration.platform.checkpoint_pg import emptied as emptied_deployment
from tests.pg import PgServer
from tests.property.platform.oracles import forward, leaked, text_of
from tests.property.platform.strategies import Node
from tests.property.platform.system import SIGNAL

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use in-memory doubles; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("PLT-P1", "integration"),
]

MARKER = "ZQ11"
WORDS = {
    "learner-a": {
        "utterance": "ZQ1101 I want to eat a brave apple, and the plum tree is mine",
        "passage": 'ZQ1102 Suppose a promise is made in a hurry and kept at a cost: "I said I would, so I will" is a reason.',
        "answer": "ZQ1103 Voilà un café crème, très déçu, señor Núñez",
    },
    "learner-b": {
        "utterance": "ZQ1111 dinosaurs and how they became birds, said the pupil",
        "passage": "ZQ1112 Inquiry: when is a definition a discovery and when is it a decision?",
        "answer": "ZQ1113 Because a chain of reasons is only as strong as its weakest link",
    },
}
EVERY_CANARY = [text for words in WORDS.values() for text in words.values()]
PLATFORM_TABLES = ("public.outbox_deliveries", "public.outbox_dead_letters", "public.schema_migrations", "public.processor_registry")
NODE_LABELS = {Node.UNDERSTAND.value, Node.GUARD_IN.value, Node.DECIDE_MOVE.value, Node.REALIZE.value}


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    return emptied_deployment(deployment)


# --- the checkpointer's shape: every operation of the library in a lease of the learner --------------------------------------------


class LeasedSaver(BaseCheckpointSaver[str]):
    """Each operation of LangGraph's own `PostgresSaver` runs on the connection of a lease for one learner (the shape of `001`'s adapter, T163)."""

    def __init__(self, leases: PooledThreadLeases[ThreadConnection], scope: LearnerScope) -> None:
        super().__init__()
        self._leases, self._scope = leases, scope

    def _run(self, name: str, *args: Any, **kwargs: Any) -> Any:
        with self._leases.lease(self._scope) as connection:
            result = getattr(PostgresSaver(connection), name)(*args, **kwargs)
            return list(result) if name == "list" else result  # a generator would outlive the lease

    def get_tuple(self, config: Any) -> Any:
        return self._run("get_tuple", config)

    def list(self, config: Any, *, filter: Any = None, before: Any = None, limit: Any = None) -> Iterator[Any]:
        return iter(self._run("list", config, filter=filter, before=before, limit=limit))

    def put(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        return self._run("put", config, checkpoint, metadata, new_versions)

    def put_writes(self, config: Any, writes: Sequence[tuple[str, Any]], task_id: str, task_path: str = "") -> None:
        self._run("put_writes", config, writes, task_id, task_path)

    def delete_thread(self, thread_id: str) -> None:
        self._run("delete_thread", thread_id)

    def get_next_version(self, current: Any, channel: Any) -> Any:
        return PostgresSaver.get_next_version(self, current, channel)  # type: ignore[arg-type]


# --- the graph: stub nodes, each run through the wrapper that emits `graph.node` only ---------------------------------------------------


class TurnState(TypedDict, total=False):
    utterance: str
    passage: str
    answer: str
    words: list[str]
    reply: str


class Utterance(BaseModel):
    """A validated input: its error message echoes the value that failed, as pydantic's does."""

    text: str = Field(max_length=5)


def understand(state: TurnState) -> dict[str, Any]:
    return {"words": [state["utterance"]]}


def ask(state: TurnState) -> dict[str, Any]:
    answer = interrupt({"question": state["passage"], "heard": state["utterance"]})  # the pause: the learner's answer is the resume value
    return {"answer": answer, "words": [*state["words"], answer]}


def decide(state: TurnState) -> dict[str, Any]:
    return {"reply": "Tell me more."}


def decide_and_fail(state: TurnState) -> dict[str, Any]:
    Utterance(text=state["utterance"])  # a validation error whose message holds the learner's words
    return {"reply": "unreachable"}


def realize(state: TurnState) -> dict[str, Any]:
    return {"reply": f"You said: {state['answer']}"}


def observed(telemetry: Telemetry, node: Node, session: str, body: Callable[[TurnState], dict[str, Any]]) -> Callable[[TurnState], dict[str, Any]]:
    """The node wrapper: the span `graph.node` with the node's label and the session's id, and nothing of the state. A pause for the learner's answer
    (`GraphBubbleUp`) is control flow, not an error, so the span of the node that pauses ends ok."""

    def run(state: TurnState) -> dict[str, Any]:
        scope = telemetry.span("graph.node", telemetry.attrs(node=node, session_id=session), node=node.value)
        scope.__enter__()
        try:
            update = body(state)
        except GraphBubbleUp:
            scope.__exit__(None, None, None)
            raise
        except BaseException as error:
            scope.__exit__(type(error), error, error.__traceback__)
            raise
        scope.__exit__(None, None, None)
        return update

    return run


def compiled(telemetry: Telemetry, saver: BaseCheckpointSaver[str], session: str, *, fail: bool = False) -> Any:
    graph = StateGraph(TurnState)
    graph.add_node("understand", observed(telemetry, Node.UNDERSTAND, session, understand))
    graph.add_node("ask", observed(telemetry, Node.GUARD_IN, session, ask))
    graph.add_node("decide", observed(telemetry, Node.DECIDE_MOVE, session, decide_and_fail if fail else decide))
    graph.add_node("realize", observed(telemetry, Node.REALIZE, session, realize))
    graph.add_edge(START, "understand")
    graph.add_edge("understand", "ask")
    graph.add_edge("ask", "decide")
    graph.add_edge("decide", "realize")
    graph.add_edge("realize", END)
    return graph.compile(checkpointer=saver)


# --- the process and its audit -------------------------------------------------------------------------------------------------------


class Both:
    """The exporter of a process: records kept for the test, and the JSON lines a log collector would read from standard output."""

    def __init__(self, stream: io.StringIO) -> None:
        self.memory = InMemoryExporter()
        self.lines = JsonLinesExporter(stream)

    def export(self, record: Record) -> None:
        self.memory.export(record)
        self.lines.export(record)


class Collect(logging.Handler):
    """Every log record of the process, whatever logger it came from, at the levels that the loggers emit by default."""

    def __init__(self) -> None:
        super().__init__(level=logging.NOTSET)
        self.texts: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.texts.append(self.format(record) + "\n" + record.getMessage() + "\n" + repr(record.args) + "\n" + repr(record.exc_info))


class Process:
    def __init__(self, deployment: CheckpointDeployment) -> None:
        self.deployment = deployment
        self.stream = io.StringIO()
        self.exporter = Both(self.stream)
        self.telemetry = Telemetry(self.exporter, ManualClock(), strict=False)
        self.logs = Collect()

    def backend(self) -> str:
        """What reaches the backend: our records after the collector's processors, read from the rendered configuration."""
        config = render_collector_config()
        texts = []
        for record in self.exporter.memory.records:
            form = wire_form(record)
            body = form["name"] if form["kind"] == "log" else None
            texts.append(text_of(forward(config, SIGNAL[str(form["kind"])], {**form, "body": body})))
        return "\n".join(texts)

    def places(self, out: str, err: str) -> dict[str, str]:
        """Everything that leaves the process, by where it goes (the platform's tables are read as text, one row per line)."""
        lines = self.stream.getvalue().splitlines()
        found = {
            "the backend": self.backend(),
            "the exporter's JSON lines": "\n".join(lines + [text_of(json.loads(line)) for line in lines]),
            "standard output": out,
            "standard error": err,
            "the log records": "\n".join(self.logs.texts),
        }
        with self.deployment.owner() as owner:
            for table in PLATFORM_TABLES:
                found[table] = "\n".join(row["text"] for row in owner.execute(f"SELECT t::text AS text FROM {table} t"))
        return found


@contextmanager
def running(d: CheckpointDeployment) -> Iterator[tuple[Process, PooledThreadLeases[ThreadConnection]]]:
    process = Process(d)
    logging.getLogger().addHandler(process.logs)
    leases = open_thread_leases(d.app_dsn, min_size=1, max_size=3, timeout=15)
    try:
        yield process, leases
    finally:
        leases.close()
        logging.getLogger().removeHandler(process.logs)


def swept(d: CheckpointDeployment, canaries: dict[str, list[str]]) -> list[SweepFinding]:
    async def run() -> list[SweepFinding]:
        connection = await d.database.connect()
        try:
            return await sweep(connection, canaries)
        finally:
            await connection.close()

    return asyncio.run(run())


def a_lesson(process: Process, leases: PooledThreadLeases[ThreadConnection], learner: str, number: int, *, fail: bool = False) -> Any:
    """One turn of the learner's lesson: it runs to the pause, the learner answers, and it runs to its end (or to the node that fails)."""
    words, session = WORDS[learner], f"sess-synthetic-{number}"
    graph = compiled(process.telemetry, LeasedSaver(leases, LearnerScope(LearnerId(learner))), session, fail=fail)
    config = {"configurable": {"thread_id": session}}
    graph.invoke({"utterance": words["utterance"], "passage": words["passage"]}, config)
    paused = graph.get_state(config)
    assert paused.next == ("ask",) and paused.values["utterance"] == words["utterance"]  # paused on the question, with the learner's words in its state
    assert [task.interrupts[0].value["question"] for task in paused.tasks] == [words["passage"]]
    graph.invoke(Command(resume=words["answer"]), config)
    return graph, config


def audited(process: Process, out: str, err: str, canaries: list[str] = EVERY_CANARY) -> None:
    for place, text in process.places(out, err).items():
        assert leaked(text, canaries) == [], place
        assert MARKER not in text, place  # nor a part of one


# --- the tests -----------------------------------------------------------------------------------------------------------------------


def test_a_graph_that_pauses_for_the_learner_and_resumes_leaves_no_canary_outside_the_learners_own_checkpoint_rows(
    emptied: CheckpointDeployment, capfd: pytest.CaptureFixture[str]
) -> None:
    loggers = ("langgraph", "psycopg", "psycopg.pool", "langchain_core", "httpx", "langsmith")
    defaults = {name: logging.getLogger(name).level for name in loggers}  # the libraries' loggers as the libraries leave them
    with running(emptied) as (process, leases):
        for number, learner in enumerate(WORDS, start=1):
            graph, config = a_lesson(process, leases, learner, number)
            done = graph.get_state(config)
            assert done.next == () and done.values["reply"] == f"You said: {WORDS[learner]['answer']}"  # the whole turn ran, to the end
        out, err = capfd.readouterr()
    assert {name: logging.getLogger(name).level for name in loggers} == defaults  # and nothing here raised them
    records = [wire_form(record) for record in process.exporter.memory.records]
    spans = [form for form in records if form["kind"] == "span"]
    assert {form["name"] for form in records} == {"graph.node"} and len(spans) >= 8  # the wrapper emits this span and nothing else
    assert {form["attributes"]["socratic.node"] for form in spans} == NODE_LABELS and all(form["ok"] for form in spans)  # the pause is not a failure
    assert process.telemetry.dropped == {}
    audited(process, out, err)
    assert '"socratic.node"' in process.backend()  # the backend did receive the spans: the audit looked at something

    owners = {learner: list(words.values()) for learner, words in WORDS.items()}
    findings = swept(emptied, owners)
    assert [f for f in findings if f.foreign] == [], "a learner's words are in a row of another learner"
    assert {(f.canary_owner, f.row_learner) for f in findings} == {("learner-a", "learner-a"), ("learner-b", "learner-b")}
    for learner in WORDS:  # the words are in all three tables, in the learner's own rows
        assert {f.table for f in findings if f.canary_owner == learner} == {
            "tutoring_cp.checkpoints", "tutoring_cp.checkpoint_blobs", "tutoring_cp.checkpoint_writes"
        }


def test_a_node_that_raises_a_validation_error_with_the_learners_words_reaches_the_exporter_as_a_summary(
    emptied: CheckpointDeployment, capfd: pytest.CaptureFixture[str]
) -> None:
    words = WORDS["learner-a"]
    utterance = "ZQ1121 my plum tree"  # short: pydantic shows an input of 50 characters or fewer whole, and the middle of a longer one is cut
    with running(emptied) as (process, leases):
        session = "sess-synthetic-1"
        graph = compiled(process.telemetry, LeasedSaver(leases, LearnerScope(LearnerId("learner-a"))), session, fail=True)
        config = {"configurable": {"thread_id": session}}
        graph.invoke({"utterance": utterance, "passage": words["passage"]}, config)
        with pytest.raises(ValidationError) as raised:
            graph.invoke(Command(resume=words["answer"]), config)
        assert utterance in str(raised.value)  # the exception does echo the input: the case is real
        process.telemetry.log(Level.ERROR, "unhandled.error", error=raised.value, node="decide_move")  # what a caller that catches it reports
        out, err = capfd.readouterr()
    failed = [form for form in map(wire_form, process.exporter.memory.records) if form["kind"] == "span" and not form["ok"]]
    assert len(failed) == 1 and failed[0]["attributes"]["socratic.node"] == "decide_move"
    assert failed[0]["attributes"]["socratic.error.type"] == "ValidationError"  # the summary: the type and the names of the functions it passed
    assert set(failed[0]["attributes"]) <= {"socratic.node", "socratic.session_id", "socratic.error.type", "socratic.error.frames", "socratic.error.node"}
    audited(process, out, err, [utterance, words["passage"], words["answer"]])
    findings = swept(emptied, {"learner-a": [utterance]})
    assert [f for f in findings if f.foreign] == [] and {f.table for f in findings} >= {"tutoring_cp.checkpoint_writes"}  # her own rows hold the error


def test_the_audit_is_not_vacuous_it_finds_a_canary_that_is_printed_or_logged(emptied: CheckpointDeployment, capfd: pytest.CaptureFixture[str]) -> None:
    canary = WORDS["learner-a"]["utterance"]
    with running(emptied) as (process, leases):
        a_lesson(process, leases, "learner-a", 1)
        print(canary)  # a node that prints the learner's words
        logging.getLogger("langgraph").warning("the state was %s", canary)  # a library's logger at its default level
        out, err = capfd.readouterr()
    places = process.places(out, err)
    found = {place for place, text in places.items() if leaked(text, [canary])}
    assert "standard output" in found and "the log records" in found
    assert found <= {"standard output", "the log records", "standard error"}  # and nowhere else: the backend and the tables are still clean
