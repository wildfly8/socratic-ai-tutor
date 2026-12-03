"""A child's retained audio is part of the deletion manifest (specs/006-voice FR-VOX-12, VOX-D21; specs/004-family FAM-D10, FR-FAM-7):
every object is written under the child's own prefix, and `AudioPurgeTarget` (schema `audio`) removes that prefix and nothing else,
idempotently, and only when the child's gate says `Deleted` (the same guard as `progress`: a purge on the word of a message alone would
destroy a child's audio). On the in-memory reference and on a throwaway PostgreSQL 16 (the family context's `make_world`)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.domain.child_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.voice.adapters.audio_store import AudioPurgeTarget, ChildObjectStore, PurgeRefused, audio_store_for
from socratic_ai_tutor.voice.domain.audio import RETENTION_DAYS, AudioSegment
from tests.fixtures.family.world import CHILD, OTHER_CHILD, SHOWN, World
from tests.integration.voice.harness import InMemoryObjects

CORE_AND_AUDIO = frozenset({"core", "audio"})


def segment(index: int = 0) -> AudioSegment:
    return AudioSegment("session-synthetic-1", "conn-synthetic-1", index, b"\x00\x00", float(index))


def world_of_two(make_world) -> World:
    world = make_world()
    world.granted_child(CHILD, scopes=CORE_AND_AUDIO, disclosure=SHOWN)
    world.granted_child(OTHER_CHILD, scopes=CORE_AND_AUDIO, disclosure=SHOWN)
    return world


def write_for(world: World, objects: InMemoryObjects, child: str, *indexes: int) -> None:
    store = audio_store_for(world.gates.audio_gate(child), ChildObjectStore(objects, child), granted_at_connect=True)
    for index in indexes:
        store.write(segment(index))


def test_every_object_is_written_under_the_prefix_of_its_own_child_and_the_key_and_the_retention_are_kept(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, CHILD, 0)
    write_for(world, objects, OTHER_CHILD, 7)
    assert objects.keys() == sorted([
        f"children/{CHILD}/audio/session-synthetic-1/conn-synthetic-1/0",
        f"children/{OTHER_CHILD}/audio/session-synthetic-1/conn-synthetic-1/7",
    ])
    assert set(days for _, days in objects.items.values()) == {RETENTION_DAYS}


def test_a_child_id_that_could_reach_into_another_childs_prefix_is_refused_before_anything_is_written() -> None:
    objects = InMemoryObjects()
    for bad in ("", "child/other", "../x", "x" * 101, "a b"):
        with pytest.raises(ValueError, match="^a child id is a short identifier$"):
            ChildObjectStore(objects, bad)
    assert objects.keys() == []


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_deleted_childs_audio_is_purged_and_the_siblings_stays_and_a_second_purge_changes_nothing(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, CHILD, 0, 1, 2)
    write_for(world, objects, OTHER_CHILD, 0, 1)
    world.command(CHILD, RequestDeletion())
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    assert target.schema == "audio"
    target.purge(CHILD)
    assert objects.keys() == [f"children/{OTHER_CHILD}/audio/session-synthetic-1/conn-synthetic-1/{n}" for n in (0, 1)]
    target.purge(CHILD)  # idempotent: the job may call it again after it has finished
    assert len(objects.keys()) == 2


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_removes_nothing(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, CHILD, 0)
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    with pytest.raises(PurgeRefused, match="^granted$"):
        target.purge(CHILD)  # a message that said so is not enough: the gate decides
    world.command(CHILD, RevokeConsent())
    with pytest.raises(PurgeRefused, match="^revoked$"):
        target.purge(CHILD)  # a revocation purges nothing: a deletion does
    with pytest.raises(PurgeRefused, match="^none$"):
        target.purge("child-synthetic-9")  # no gate: nothing to purge for
    assert len(objects.keys()) == 1


def test_a_purge_for_an_id_that_is_no_id_is_refused_whatever_the_gate_says(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, CHILD, 0)
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    for bad in ("", "child/", "children/", "x" * 101):
        with pytest.raises(ValueError, match="^a child id is a short identifier$"):
            target.purge(bad)
    assert len(objects.keys()) == 1


@pytest.mark.invariant("VOX-I3", "integration")
def test_audio_written_after_a_deletion_is_refused_so_nothing_that_was_purged_comes_back(make_world) -> None:
    from socratic_ai_tutor.voice.application.ports import AudioNotPermitted

    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, CHILD, 0)
    world.command(CHILD, RequestDeletion())
    AudioPurgeTarget(objects, world.gates.audio_gate).purge(CHILD)
    with pytest.raises(AudioNotPermitted):
        write_for(world, objects, CHILD, 1)
    assert objects.keys() == []
