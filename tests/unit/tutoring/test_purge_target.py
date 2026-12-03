"""T097 (specs/001-tutoring; specs/004-family T110, FR-FAM-7, FAM-D10, TUT-D14): the tutoring entry of the deletion manifest over the in-memory
reference. A deleted child's events, session index rows, checkpoints and outbox rows are gone; a sibling's stay; a second call finds
nothing; a purge on any word but `Deleted` deletes nothing. Synthetic children only."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import pytest

from socratic_ai_tutor.family.contracts import CHILD_DATA_SCHEMAS, PurgeRefused
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.purge import TutoringPurgeTarget, payload_names
from socratic_ai_tutor.tutoring.application.service import Started
from socratic_ai_tutor.tutoring.testing.world import CHILD, SESSION, TutoringWorld

SIBLING = "child-synthetic-2"
SIBLING_SESSION = "session-synthetic-2"


@dataclass
class Gate:
    deleted: set[str] = field(default_factory=set)

    def is_deleted(self, child_id: str) -> bool:
        return child_id in self.deleted


def two_children() -> TutoringWorld:
    world = TutoringWorld()
    assert isinstance(asyncio.run(world.start()), Started)
    assert isinstance(asyncio.run(world.start(SIBLING_SESSION, SIBLING)), Started)
    for child, session in ((CHILD, SESSION), (SIBLING, SIBLING_SESSION)):
        world.checkpoints.save(LearnerScope(child), session, {"node": "ingest", "words": "synthetic"})  # type: ignore[arg-type]
    return world


def target(world: TutoringWorld, gate: Gate) -> TutoringPurgeTarget:
    return TutoringPurgeTarget(gate, world.store, world.checkpoints)


def held(world: TutoringWorld, child: str, session: str) -> tuple[int, int, int, int]:
    outbox = sum(1 for r in world.store.outbox if payload_names(r.payload, child))
    return (len(world.store.events_of(session)), sum(1 for r in world.store.index_rows() if r.learner_id == child),
            sum(1 for key in world.checkpoints.sessions() if key[0] == child), outbox)


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_target_is_the_manifest_entry_of_the_tutoring_schema() -> None:
    assert target(TutoringWorld(), Gate()).schema == "tutoring" and "tutoring" in CHILD_DATA_SCHEMAS


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_deleted_childs_lessons_are_gone_from_every_table_and_the_siblings_stay() -> None:
    world = two_children()
    before = held(world, SIBLING, SIBLING_SESSION)
    assert all(count > 0 for count in held(world, CHILD, SESSION)) and all(count > 0 for count in before)
    purge = target(world, Gate({CHILD}))
    purge.purge(CHILD)
    assert held(world, CHILD, SESSION) == (0, 0, 0, 0)
    assert held(world, SIBLING, SIBLING_SESSION) == before
    assert world.store.sessions() == (SIBLING_SESSION,)


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_second_purge_finds_nothing_and_changes_nothing() -> None:
    world = two_children()
    purge = target(world, Gate({CHILD}))
    purge.purge(CHILD)
    sibling = held(world, SIBLING, SIBLING_SESSION)
    outbox = len(world.store.outbox)
    purge.purge(CHILD)
    assert held(world, SIBLING, SIBLING_SESSION) == sibling and len(world.store.outbox) == outbox


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize("child", [CHILD, "no one", "", "a/b", "x" * 101])
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_the_id_is_an_id(child: str) -> None:
    world = two_children()
    purge = target(world, Gate({"someone-else"}))
    before = (held(world, CHILD, SESSION), held(world, SIBLING, SIBLING_SESSION))
    with pytest.raises(PurgeRefused) as refused:
        purge.purge(child)
    assert str(refused.value) in {"not_deleted", "invalid"}
    assert (held(world, CHILD, SESSION), held(world, SIBLING, SIBLING_SESSION)) == before


def test_the_refusal_names_why_in_a_fixed_word() -> None:
    purge = target(TutoringWorld(), Gate())
    with pytest.raises(PurgeRefused, match="^invalid$"):
        purge.purge("a b")
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        purge.purge(CHILD)


def test_a_target_without_a_store_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one store"):
        TutoringPurgeTarget(Gate())


def test_the_outbox_is_searched_by_the_childs_id_wherever_it_is() -> None:
    assert payload_names({"a": [{"b": CHILD}]}, CHILD) and payload_names(["x", {"y": ("z", CHILD)}], CHILD)
    assert not payload_names({CHILD: "key only"}, CHILD) and not payload_names({"a": 1, "b": None}, CHILD)
    assert not payload_names({"a": CHILD + "-2"}, CHILD)
