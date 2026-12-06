"""T097 (specs/001-tutoring; specs/004-family T110, FR-FAM-7, FAM-D10, TUT-D14): the tutoring entry of the deletion manifest over the in-memory
reference. A deleted learner's events, session index rows and outbox rows are gone; a sibling's stay; a second call finds
nothing; a purge on any word but `Deleted` deletes nothing. Synthetic learners only."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS, PurgeRefused
from socratic_ai_tutor.tutoring.adapters.memory import MemoryStore
from socratic_ai_tutor.tutoring.adapters.purge import TutoringPurgeTarget, payload_names
from socratic_ai_tutor.tutoring.testing.world import LEARNER_ID as LEARNER
from socratic_ai_tutor.tutoring.testing.world import SESSION_ID as SESSION
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import validity_plan

SIBLING = "learner-synthetic-2"
SIBLING_SESSION = "session-synthetic-2"


@dataclass
class Gate:
    deleted: set[str] = field(default_factory=set)

    def is_deleted(self, learner_id: str) -> bool:
        return learner_id in self.deleted


def two_learners() -> MemoryStore:
    """Two learners' lessons in one store, as in production's one schema."""
    store = MemoryStore()
    for number, (learner, session) in enumerate(((LEARNER, SESSION), (SIBLING, SIBLING_SESSION)), start=1):
        assert TutoringWorld(validity_plan(), session_id=session, learner_id=learner, store=store, event_prefix=f"event-{number}").start().ok
    return store


def target(store: MemoryStore, gate: Gate) -> TutoringPurgeTarget:
    return TutoringPurgeTarget(gate, store)


def held(store: MemoryStore, learner: str, session: str) -> tuple[int, int, int]:
    outbox = sum(1 for r in store.outbox if payload_names(r.payload, learner))
    return (len(store.events_of(session)), sum(1 for r in store.index_rows() if r.learner_id == learner), outbox)


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_target_is_the_manifest_entry_of_the_tutoring_schema() -> None:
    assert target(MemoryStore(), Gate()).schema == "tutoring" and "tutoring" in LEARNER_DATA_SCHEMAS


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_deleted_learners_lessons_are_gone_from_every_table_and_the_siblings_stay() -> None:
    store = two_learners()
    before = held(store, SIBLING, SIBLING_SESSION)
    assert all(count > 0 for count in held(store, LEARNER, SESSION)) and all(count > 0 for count in before)
    purge = target(store, Gate({LEARNER}))
    purge.purge(LEARNER)
    assert held(store, LEARNER, SESSION) == (0, 0, 0)
    assert held(store, SIBLING, SIBLING_SESSION) == before
    assert store.sessions() == (SIBLING_SESSION,)


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_second_purge_finds_nothing_and_changes_nothing() -> None:
    store = two_learners()
    purge = target(store, Gate({LEARNER}))
    purge.purge(LEARNER)
    sibling = held(store, SIBLING, SIBLING_SESSION)
    outbox = len(store.outbox)
    purge.purge(LEARNER)
    assert held(store, SIBLING, SIBLING_SESSION) == sibling and len(store.outbox) == outbox


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize("learner", [LEARNER, "no one", "", "a/b", "x" * 101])
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_the_id_is_an_id(learner: str) -> None:
    store = two_learners()
    purge = target(store, Gate({"someone-else"}))
    before = (held(store, LEARNER, SESSION), held(store, SIBLING, SIBLING_SESSION))
    with pytest.raises(PurgeRefused) as refused:
        purge.purge(learner)
    assert str(refused.value) in {"not_deleted", "invalid"}
    assert (held(store, LEARNER, SESSION), held(store, SIBLING, SIBLING_SESSION)) == before


def test_the_refusal_names_why_in_a_fixed_word() -> None:
    purge = target(MemoryStore(), Gate())
    with pytest.raises(PurgeRefused, match="^invalid$"):
        purge.purge("a b")
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        purge.purge(LEARNER)


def test_a_target_without_a_store_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one store"):
        TutoringPurgeTarget(Gate())


def test_the_outbox_is_searched_by_the_learners_id_wherever_it_is() -> None:
    assert payload_names({"a": [{"b": LEARNER}]}, LEARNER) and payload_names(["x", {"y": ("z", LEARNER)}], LEARNER)
    assert not payload_names({LEARNER: "key only"}, LEARNER) and not payload_names({"a": 1, "b": None}, LEARNER)
    assert not payload_names({"a": LEARNER + "-2"}, LEARNER)
