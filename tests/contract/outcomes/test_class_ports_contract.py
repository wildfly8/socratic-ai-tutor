"""The class-pilot ports that this context asks of `011` (specs/008-outcomes contracts/ports.md): `ClassSessions` and `ClassSummaries`. Their fakes
are held to the contract a real implementation must pass: no class gives none, a class gives its facts by id, and nothing carries a child's words."""

from __future__ import annotations

import dataclasses

from arkacademy.outcomes.application.ports import ClassSessions, ClassSummaries
from arkacademy.outcomes.domain.class_exposure import ClassSessionFact, Presence
from tests.integration.outcomes.class_fakes import FakeClassSessions, FakeClassSummaries
from tests.integration.outcomes.harness import run
from tests.property.outcomes.strategies import at
from tests.unit.outcomes.test_class_pilot import summary


def test_the_class_session_port_gives_the_fact_of_a_class_or_nothing() -> None:
    fact = ClassSessionFact("k1", frozenset({"w-00"}), frozenset(), at(), None, (Presence("c1", at()),))
    port: ClassSessions = FakeClassSessions()
    port.facts["k1"] = fact  # type: ignore[attr-defined]
    assert run(port.session("k1")) == fact and run(port.session("k2")) is None
    assert {f.name for f in dataclasses.fields(ClassSessionFact)} == {"class_id", "words", "concealed", "started_at", "closed_at", "roster"}


def test_the_class_summary_port_gives_the_rows_of_the_classes_it_holds_in_the_order_asked() -> None:
    port: ClassSummaries = FakeClassSummaries([summary("k1"), summary("k2")])
    assert [r.class_id for r in run(port.summaries(["k2", "k9", "k1"]))] == ["k2", "k1"] and run(port.summaries([])) == ()
    fields = {f.name for f in dataclasses.fields(type(summary()))}
    assert not {"text", "transcript", "audio", "nickname", "guardian"} & fields  # counts, codes and times: no word of any child
