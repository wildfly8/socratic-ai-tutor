"""What `008` consumes of `011-facilitation` (specs/011-facilitation contracts/class-events.md; specs/008-outcomes OUT-D30, T062, T063): a class's stream as
`011`'s real codec writes it, read by `adapters/facilitation.py` into the class session of the exposure index and the class-level row. The class is driven
with `011`'s own factories (synthetic children, nicknames and words). The adapter must read the shapes the codec publishes and nothing else."""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from arkacademy.facilitation.contracts import encode_event
from arkacademy.facilitation.domain import TeacherActionKind
from arkacademy.facilitation.domain.events import ClassEnded, DriftCleared, DriftSignalled, ParticipantRemoved
from arkacademy.facilitation.domain.values import DriftKind, EndReason, RemoveReason
from arkacademy.outcomes.adapters.facilitation import ClassEventRow, ClassStreamError, decode_stream, session_fact, summary
from arkacademy.outcomes.domain.class_metrics import class_gini
from tests.property.facilitation.factories import BASE, Class, at, make_plan, running


def with_items(children: int = 3) -> Class:
    plan = make_plan()
    plan = dataclasses.replace(plan, phases=tuple(dataclasses.replace(p, items=("w-00", "w-01") if p.phase_id == "act1" else ("w-02",) if p.phase_id == "act2" else ())
                                                  for p in plan.phases))
    return running(children, plan)


def rows(events) -> list[ClassEventRow]:
    out = []
    for event in events:
        encoded = encode_event(event)
        out.append(ClassEventRow(encoded.type_ref, encoded.cmd_id, encoded.at, encoded.payload))
    return out


def ended(c: Class, seconds: float, n: int = 900):
    return ClassEnded(f"cmd-{n}", at(seconds), EndReason.COMPLETED)


def test_the_class_session_is_the_plans_words_the_roster_with_its_times_and_the_held_out_set_given() -> None:
    c = with_items(3)
    c.advance(60)
    removed = ParticipantRemoved("cmd-800", at(100), "c2", RemoveReason.LEFT)
    fact = session_fact("class-synthetic-1", rows([*c.log, removed]), frozenset({"w-09"}))
    assert fact.words == {"w-00", "w-01", "w-02"} and fact.concealed == {"w-09"} and fact.class_id == "class-synthetic-1"
    assert fact.closed_at is None and fact.started_at == next(e for e in c.log if e.type_ref == "ClassStarted@v1").started_at
    assert [p.child_id for p in fact.roster] == ["c1", "c2", "c3"]
    assert next(p for p in fact.roster if p.child_id == "c2").left_at == at(100)
    assert all(p.joined_at >= fact.started_at for p in fact.roster)
    done = session_fact("class-synthetic-1", rows([*c.log, ended(c, 200)]))
    assert done.closed_at == at(200) and done.concealed == frozenset()  # nothing is given as concealed: conservative


def test_a_stream_that_is_not_a_class_that_started_is_refused_with_a_fixed_reason() -> None:
    c = with_items(1)
    with pytest.raises(ClassStreamError) as bad:
        session_fact("k", rows(c.log[1:]))  # no ClassOpened
    assert bad.value.reason == "not_opened"
    with pytest.raises(ClassStreamError) as early:
        session_fact("k", rows([e for e in c.log if e.type_ref != "ClassStarted@v1"]))
    assert early.value.reason == "not_started"
    with pytest.raises(ClassStreamError) as unknown:
        decode_stream([ClassEventRow("Nothing@v1", "cmd-1", BASE, {"secret": "x"})])
    assert unknown.value.reason == "unknown_type" and "secret" not in str(unknown.value) and "secret" not in repr(ClassEventRow("a@v1", "c", BASE, {"secret": "x"}))
    with pytest.raises(ClassStreamError) as malformed:
        decode_stream([ClassEventRow("ClassStarted@v1", "cmd-1", BASE, {})])
    assert malformed.value.reason == "malformed"
    with pytest.raises(ClassStreamError) as running_class:
        summary("k", rows(c.log), arm="A")
    assert running_class.value.reason == "not_ended"


def test_the_class_row_counts_turns_drift_commands_and_alerts_from_the_stream() -> None:
    c = with_items(3)
    c.advance(10)
    c.ok_speech("main", "u1", "c1")
    c.credit("main", "c1", "u1")
    c.advance(1)
    c.ok_speech("main", "u2", "c1")
    c.credit("main", "c1", "u2")
    c.advance(1)
    c.ok_speech("main", "u3", "c2")
    c.credit("main", "c2", "u3")
    c.teacher(TeacherActionKind.SKIP)
    start = next(e for e in c.log if e.type_ref == "ClassStarted@v1").started_at
    extra = [DriftSignalled("cmd-801", start + timedelta(seconds=100), "main", DriftKind.OFF_TOPIC), DriftCleared("cmd-802", start + timedelta(seconds=160), "main"),
             DriftSignalled("cmd-803", start + timedelta(seconds=1000), "main", DriftKind.OFF_TOPIC),  # still open when the class ends
             ParticipantRemoved("cmd-804", start + timedelta(seconds=300), "c3", RemoveReason.LEFT),
             ClassEnded("cmd-805", start + timedelta(seconds=1200), EndReason.COMPLETED)]
    row = summary("class-synthetic-1", rows([*c.log, *extra]), arm="A", floor_yield_ms=[300], invitation_ms=[900, 1100], alerts_resolved=5,
                  privacy_incidents=1, critical_failures=2)
    assert row.turns == (("c1", 2), ("c2", 1)) and class_gini(row) == class_gini(row)  # c3 left: not eligible
    assert row.session_s == 1200 and row.reanchor_s == (60, 200) and row.on_plan_s == 1200 - 260
    assert row.teacher_commands == 1 and row.hand_backs == 0 and row.alerts == 0 and row.alerts_resolved == 0  # resolved is capped by the alerts
    assert (row.floor_yield_ms, row.invitation_ms, row.privacy_incidents, row.critical_failures, row.arm) == ((300,), (900, 1100), 1, 2, "A")
    closed = summary("k", rows([*c.log, ended(c, 100)]), arm=None)
    assert closed.reanchor_s == () and closed.on_plan_s == closed.session_s


def test_drift_that_outlasts_the_class_is_clipped_to_the_session() -> None:
    c = with_items(1)
    start = next(e for e in c.log if e.type_ref == "ClassStarted@v1").started_at
    extra = [DriftSignalled("cmd-801", start - timedelta(seconds=0), "main", DriftKind.OFF_TOPIC), DriftSignalled("cmd-802", start, "other", DriftKind.OFF_TOPIC),
             ClassEnded("cmd-803", start + timedelta(seconds=100), EndReason.TIME_BUDGET)]
    row = summary("k", rows([*c.log, *extra]), arm="B")
    assert row.session_s == 100 and row.on_plan_s == 0 and row.reanchor_s == (100, 100)
