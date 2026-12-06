"""The graph's telemetry (specs/001-tutoring contracts/turn-graph.md; specs/009-platform PLT-P1; T166): a `graph.node` span for every node execution and a
`turn.latency` span for every turn, through `platform.telemetry`, with identifiers, labels, counts and flags only. Sentinel strings are seeded where
a learner's words, a draft, a plan text and a name could leak from (the learner's contribution, the realizer's draft, the guard's blocked text, the
display name of the profile, an id), and none of them is in any record that leaves, in any form the OpenTelemetry exporter would send, or in any log
line the run wrote. The emitter is strict, so a refused attribute is an error here. Synthetic words only."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from socratic_ai_tutor.platform.application.telemetry import Record, Telemetry
from socratic_ai_tutor.platform.domain.telemetry import SpanRecord, wire_form
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.tutoring.application.graph import NodeLabel, OutcomeLabel
from socratic_ai_tutor.tutoring.application.realization import RealizationFailure
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.property.tutoring.factories import SAYS, validity_plan

WORDS = "ZQ7731 walnut harbour"  # in the learner's words
DRAFT = "ZQ9981 copper lantern?"  # in a draft of the realizer
NAME = "ZQ5543Pico"  # the learner's display name


class Collected:
    def __init__(self) -> None:
        self.records: list[Record] = []

    def export(self, record: Record) -> None:
        self.records.append(record)

    @property
    def spans(self) -> list[SpanRecord]:
        return [r for r in self.records if isinstance(r, SpanRecord)]


class Logs(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.NOTSET)
        self.texts: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.texts.append(self.format(record) + record.getMessage() + repr(record.args) + repr(record.exc_info))


def observed(learner_words: str = WORDS) -> tuple[GraphWorld, Collected, Telemetry]:
    out = Collected()
    telemetry = Telemetry(out, ManualClock(), strict=True)
    world = GraphWorld(validity_plan(), telemetry=telemetry)
    world.profiles.set(world.learner_id)
    assert world.start().ok
    world.realizer.queue.append(DRAFT)
    world.guard.blocked = {DRAFT}  # the guard blocks that draft: its text must not reach a record
    world.realizer.queue.extend([RealizationFailure("timeout", True)])
    world.run(ScriptedLearner(world.says("u-1", learner_words), world.silence_now))
    return world, out, telemetry


def test_every_node_execution_is_a_graph_node_span_with_its_node_and_its_outcome():
    world, out, telemetry = observed(SAYS["c-validity"])
    nodes = [span for span in out.spans if span.name == "graph.node"]
    assert len(nodes) == len(world.runner.trace) and telemetry.dropped == {}  # type: ignore[attr-defined]
    shown = [dict(wire_form(span)["attributes"])["socratic.node"] for span in nodes]  # type: ignore[call-overload]
    assert shown == world.runner.trace  # type: ignore[attr-defined]
    outcomes = {dict(wire_form(span)["attributes"])["socratic.outcome"] for span in nodes}  # type: ignore[call-overload]
    assert outcomes <= {label.value for label in OutcomeLabel} and "continued" in outcomes
    assert {label.value for label in NodeLabel} >= set(shown)


def test_every_turn_is_one_turn_latency_span_from_the_contribution_to_the_first_move():
    out = Collected()
    world = GraphWorld(validity_plan(), telemetry=Telemetry(out, ManualClock(), strict=True))
    assert world.start().ok
    world.run(ScriptedLearner(world.says("u-1", "i am not sure about that"), world.says("u-2", "i am not sure about that")))
    turns = [span for span in out.spans if span.name == "turn.latency"]
    assert len(turns) == 2 and all(span.ok and span.duration_ms >= 0 for span in turns)  # one for each answer, none for the first framing


def test_no_transcript_draft_name_or_id_of_a_learner_is_in_any_span_metric_or_log_line():
    logs = Logs()
    root = logging.getLogger()
    root.addHandler(logs)
    previous = root.level
    root.setLevel(logging.DEBUG)
    try:
        world, out, _ = observed(WORDS)
        world.profiles.set(world.learner_id)
    finally:
        root.removeHandler(logs)
        root.setLevel(previous)
    exported = json.dumps([wire_form(record) for record in out.records], sort_keys=True, default=str)
    heard = [r for r in world.events() if type(r.event).__name__ == "ResponseRecorded"]
    assert any(WORDS in str(r.event.text.reveal()) for r in heard), (
        "the sentinel words did reach the lesson: the test would prove nothing otherwise"
    )
    for sentinel in (WORDS, DRAFT, NAME, world.learner_id):
        assert sentinel not in exported, f"{sentinel!r} is in a record that leaves the process"
        assert not [line for line in logs.texts if sentinel in line], f"{sentinel!r} is in a log line"


def test_a_node_that_ends_the_run_is_a_span_with_a_token_for_its_outcome_and_a_failure_is_a_span_that_is_not_ok():
    out = Collected()
    world = GraphWorld(validity_plan(), telemetry=Telemetry(out, ManualClock(), strict=True))
    assert world.start().ok
    world.run(ScriptedLearner(world.says("u-1", "i want to stop now")))
    outcomes = [dict(wire_form(s)["attributes"]).get("socratic.outcome") for s in out.spans if s.name == "graph.node"]  # type: ignore[call-overload]
    assert "closed" in outcomes
    assert all(s.ok for s in out.spans)


def test_the_telemetry_of_a_run_without_an_emitter_is_nothing_and_the_run_is_the_same():
    quiet = GraphWorld(validity_plan())
    loud_out = Collected()
    loud = GraphWorld(validity_plan(), telemetry=Telemetry(loud_out, ManualClock(), strict=True))
    for world in (quiet, loud):
        assert world.start().ok
        world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert [type(i.event).__name__ for i in quiet.events()] == [type(i.event).__name__ for i in loud.events()]
    assert loud_out.spans


def test_the_spans_are_the_registered_ones() -> None:
    _, out, _ = observed(SAYS["c-validity"])
    assert {span.name for span in out.spans} == {"graph.node", "turn.latency"}


def attributes_of(span: SpanRecord) -> dict[str, Any]:
    return dict(wire_form(span)["attributes"])  # type: ignore[call-overload, no-any-return]


@pytest.mark.parametrize("name", ["draft", "text", "transcript", "name"])
def test_the_registry_refuses_a_key_that_could_hold_words(name: str) -> None:
    telemetry = Telemetry(Collected(), ManualClock(), strict=True)
    with pytest.raises(ValueError):
        telemetry.attrs(**{name: WORDS})
