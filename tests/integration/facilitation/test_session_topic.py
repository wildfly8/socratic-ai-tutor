"""The `facilitation.session` topic as `008` folds it (specs/011-facilitation contracts/class-events.md; 008 OUT-D30): the payloads of a
class's stream decode with this context's codec into `008`'s class session and class summary, carry the frozen held-out words, and carry no
word or nickname of any child. Synthetic data only."""

from __future__ import annotations

import json
from datetime import datetime

from arkacademy.facilitation.contracts import TOPIC_SESSION, session_payload
from arkacademy.facilitation.domain import EndClass
from arkacademy.facilitation.domain.values import EndReason
from arkacademy.outcomes.adapters.facilitation import ClassEventRow, session_fact, summary
from tests.integration.facilitation.app_harness import CLASS, World


def topic_rows(world: World) -> list[dict[str, object]]:
    return [session_payload(cid, i, row) for i, (topic, cid, row) in enumerate(world.store.outbox) if topic == TOPIC_SESSION]


def as_008(payloads: list[dict[str, object]]) -> list[ClassEventRow]:
    return [ClassEventRow(str(p["type_ref"]), str(p["cmd_id"]), datetime.fromisoformat(str(p["at"])), p["payload"]) for p in payloads]


def test_the_session_topic_folds_into_008s_class_session_and_summary_and_names_no_child_word() -> None:
    world = World()
    world.clock.advance(600)
    world.committer.apply(CLASS, EndClass("end-1", world.s.epoch, world.clock.now(), EndReason.TEACHER_ENDED))
    payloads = topic_rows(world)
    assert len(payloads) == len(world.store.rows[CLASS]) and payloads[0]["event_id"] == f"{CLASS}:0"
    text = json.dumps(payloads, default=str)
    assert all(f"Kid{i}" not in text for i in (1, 2, 3))  # a nickname is a child's datum; the topic carries the pseudonymous id
    rows = as_008(payloads)
    fact = session_fact(CLASS, rows)
    assert {p.child_id for p in fact.roster} == {"c1", "c2", "c3"} and fact.closed_at is not None
    done = summary(CLASS, rows, arm=None)
    assert done.session_s == 600 and done.on_plan_s <= done.session_s


def test_the_opened_class_carries_the_frozen_held_out_words_in_its_session_row() -> None:
    world = World()
    opened = topic_rows(world)[0]
    assert opened["type_ref"] == "ClassOpened@v1" and opened["payload"]["held_out"] == []  # type: ignore[index]
