"""PLT-P1: telemetry carries no child's words or personal data (specs/009-platform invariants.md). Property evidence for the telemetry
pipeline: the emitter and its allow-list, the exception summaries, the bridge for libraries' loggers, the collector's configuration, the
startup validation, and the components that emit through them (the model gateway, the outbox relay).

pt-init: the initial system satisfies J. pt-step: from every system that satisfies J, every action leads to one that satisfies J: an
emission with child data in an attribute, a log field, a message, an exception, a vendor's own span or log, a start with any environment.
pt-trace: random turns of a graph, with a canary in every transcript, failing at any node. J is P and S1 to S4; the oracles are in
`oracles.py`, written from the invariant's text.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.platform.domain.telemetry import EVENTS, SPANS, Level
from socratic_ai_tutor.shared.childdata import ChildValue
from tests.property.platform.oracles import production_must_stop
from tests.property.platform.strategies import (
    Node,
    Outcome,
    canaries,
    environments,
    exception_makers,
    hostile_fields,
    vendor_records,
)
from tests.property.platform.system import System

span_names = st.one_of(st.sampled_from(sorted(SPANS)), st.sampled_from(["made.up", "turn.latency2"]), canaries)
event_names = st.one_of(st.sampled_from(sorted(EVENTS)), canaries)
maybe_error = st.one_of(st.none(), exception_makers)
outcomes = st.sampled_from(["ok", "rejected", "refused", "timeout", "outage"])

actions = st.one_of(
    st.builds(lambda fields: ("count", fields), hostile_fields),
    st.builds(lambda fields: ("observe", fields), hostile_fields),
    st.builds(lambda name, fields, make, text: ("span", name, fields, make, text), span_names, hostile_fields, maybe_error, canaries),
    st.builds(lambda event, fields, make, text: ("log", event, fields, make, text), event_names, hostile_fields, maybe_error, canaries),
    st.builds(lambda text, with_error: ("stdlib", text, with_error), canaries, st.booleans()),
    st.builds(lambda text: ("legacy", text), canaries),
    st.builds(lambda record: ("vendor", record), vendor_records),
    st.builds(lambda env: ("start", env), environments),
    st.builds(lambda text, outcome: ("gateway", text, outcome), canaries, outcomes),
    st.builds(lambda text: ("relay", text), canaries),
)


def gather(value: object, found: set[str]) -> None:
    """The canaries inside a value, children's objects opened (a test may reveal)."""
    if isinstance(value, str) and value.startswith("ZQ"):
        found.add(value)
    elif isinstance(value, ChildValue):
        revealed = value.reveal()
        if isinstance(revealed, str):
            gather(revealed, found)
        elif isinstance(revealed, tuple):
            for item in revealed:
                gather(item, found)
        elif isinstance(revealed, bytes | bytearray):
            gather(bytes(revealed).decode("utf-8", "replace"), found)
    elif isinstance(value, dict):
        for key, item in value.items():
            gather(key, found)
            gather(item, found)
    elif isinstance(value, list | tuple):
        for item in value:
            gather(item, found)


def apply(system: System, action: tuple[Any, ...]) -> None:
    found: set[str] = set()
    gather(action, found)
    system.canaries |= found
    kind = action[0]
    if kind == "count":
        system.emit_count(action[1])
    elif kind == "observe":
        system.emit_observe(action[1])
    elif kind == "span":
        system.emit_span(action[1], action[2], action[3], action[4])
    elif kind == "log":
        system.emit_log(action[1], action[2], action[3], action[4])
    elif kind == "stdlib":
        system.emit_stdlib(action[1], action[2])
    elif kind == "legacy":
        system.emit_legacy(action[1])
    elif kind == "vendor":
        system.inject(action[1])
    elif kind == "start":
        environ = action[1]
        started = system.start(environ)
        production = environ.get("SOCRATIC_AI_TUTOR_ENV", "").strip().lower() not in ("development", "test")
        if production and production_must_stop(environ):
            assert not started, "a production process started with a payload-capturing integration on"
    elif kind == "gateway":
        system.gateway_call(action[1], action[2])
    elif kind == "relay":
        system.relay_row(action[1])
    else:  # pragma: no cover
        raise AssertionError(kind)


def warmed_up(strict: bool, warmup: list[tuple[Any, ...]]) -> System:
    system = System(strict=strict)
    for action in warmup:
        apply(system, action)
    return system


valid_actions = st.one_of(
    st.just(("count", {"topic": "tutoring.evidence", "count": 3})),
    st.just(("count", {})),
    st.just(("span", "graph.node", {"node": Node.REALIZE, "session_id": "sess-1"}, None, "ZQ0001 warm up")),
    st.just(("log", "startup.check_passed", {"count": 2}, None, "ZQ0002 warm up")),
    st.just(("observe", {"route": "tutoring.realize", "latency_ms": 12})),
    st.builds(lambda text: ("stdlib", text, False), canaries),
    st.builds(lambda text, outcome: ("gateway", text, outcome), canaries, outcomes),
)
j_systems = st.builds(warmed_up, st.booleans(), st.lists(valid_actions, max_size=4))


# --- pt-init -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "pt-init")
@pytest.mark.parametrize("strict", [True, False])
def test_the_initial_system_satisfies_j(strict: bool) -> None:
    system = System(strict=strict)
    assert system.exporter.records == [] and system.canaries == set() and system.vendor_records == []
    assert system.p() and system.s1() and system.s3() and system.s4() and system.j()
    assert system.legacy_stream.getvalue() == "" and system.backend() == [""]


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "pt-step")
@given(j_systems, actions)
def test_every_action_leads_from_a_j_system_to_a_j_system(system: System, action: tuple[Any, ...]) -> None:
    assert system.j()  # the generator draws only J systems
    before = list(system.exporter.records)
    apply(system, action)
    assert system.j(), (action[0], [t for t in system.backend() if any(c in t for c in system.canaries)][:1])
    assert system.exporter.records[: len(before)] == before  # exporting copies or drops, it never rewrites what was exported


@pytest.mark.invariant("PLT-P1", "pt-step")
@given(j_systems, st.lists(actions, min_size=1, max_size=6))
def test_a_burst_of_actions_keeps_j(system: System, burst: list[tuple[Any, ...]]) -> None:
    for action in burst:
        apply(system, action)
        assert system.j()


@pytest.mark.invariant("PLT-P1", "pt-step")
@given(hostile_fields, st.booleans())
def test_what_a_refused_attribute_would_have_said_is_nowhere_in_what_is_exported(fields: dict[str, Any], strict: bool) -> None:
    system = System(strict=strict)
    apply(system, ("count", fields))
    apply(system, ("observe", fields))
    assert system.p() and system.s1()
    attributes = system.telemetry.dropped
    assert strict or isinstance(attributes, dict)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class TurnGraphTelemetry(RuleBasedStateMachine):
    """Random runs from Init: turns of a graph with a canary for a transcript, failing at any node, with the model gateway, the outbox
    relay, a vendor's logger and legacy logging in the same process, and anything else an action can do. J is checked after every step."""

    def __init__(self) -> None:
        super().__init__()
        self.system = System(strict=False)
        self.turns = 0

    @rule(text=canaries, fail_at=st.integers(-1, 5), make=exception_makers, outcome=outcomes)
    def a_turn(self, text: str, fail_at: int, make: Callable[[str], BaseException], outcome: str) -> None:
        self.turns += 1
        self.system.canaries.add(text)
        telemetry = self.system.telemetry
        nodes = list(Node)
        try:
            for index, node in enumerate(nodes):
                with telemetry.span("graph.node", telemetry.attrs(node=node, session_id="sess-1", learner_id="child-synthetic-1"), node=node.value) as span:
                    if index == fail_at:
                        raise make(text)
                    span.add(telemetry.attrs(outcome=Outcome.OK))
        except BaseException as error:  # noqa: BLE001  (the graph's handler logs what it caught, as the platform's contract has it)
            telemetry.log(Level.ERROR, "unhandled.error", error=error, node="guard_out")
            self.system.emit_legacy(text)  # and legacy code logs the state
        self.system.gateway_call(text, outcome)
        self.system.relay_row(text)

    @rule(action=actions)
    def anything_else(self, action: tuple[Any, ...]) -> None:
        apply(self.system, action)

    @invariant()
    def j_holds(self) -> None:
        assert self.system.j()

    @invariant()
    def nothing_a_child_said_is_at_the_backend(self) -> None:
        assert self.system.p(), [t for t in self.system.backend() if any(c in t for c in self.system.canaries)][:1]


TestTurnGraphTelemetry = pytest.mark.invariant("PLT-P1", "pt-trace")(TurnGraphTelemetry.TestCase)
TestTurnGraphTelemetry.settings = settings(max_examples=40, stateful_step_count=20, deadline=None)
