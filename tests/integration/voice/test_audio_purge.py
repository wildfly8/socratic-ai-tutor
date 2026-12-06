"""A learner's retained audio is part of the deletion manifest (specs/006-voice FR-VOX-12, VOX-D21; specs/004-family FAM-D10, FR-FAM-7):
every object is written under the learner's own prefix, and `AudioPurgeTarget` (schema `audio`) removes that prefix and nothing else,
idempotently, and only when the learner's gate says `Deleted` (the same guard as `progress`: a purge on the word of a message alone would
destroy a learner's audio). On the in-memory reference and on a throwaway PostgreSQL 16 (the family context's `make_world`)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.voice.adapters.audio_store import AudioPurgeTarget, LearnerObjectStore, PurgeRefused, audio_store_for
from socratic_ai_tutor.voice.domain.audio import RETENTION_DAYS, AudioSegment
from tests.fixtures.family.world import LEARNER, OTHER_LEARNER, SHOWN, World
from tests.integration.voice.harness import InMemoryObjects

CORE_AND_AUDIO = frozenset({"core", "audio"})


def segment(index: int = 0) -> AudioSegment:
    return AudioSegment("session-synthetic-1", "conn-synthetic-1", index, b"\x00\x00", float(index))


def world_of_two(make_world) -> World:
    world = make_world()
    world.granted_learner(LEARNER, scopes=CORE_AND_AUDIO, disclosure=SHOWN)
    world.granted_learner(OTHER_LEARNER, scopes=CORE_AND_AUDIO, disclosure=SHOWN)
    return world


def write_for(world: World, objects: InMemoryObjects, learner: str, *indexes: int) -> None:
    store = audio_store_for(world.gates.audio_gate(learner), LearnerObjectStore(objects, learner), granted_at_connect=True)
    for index in indexes:
        store.write(segment(index))


def test_every_object_is_written_under_the_prefix_of_its_own_learner_and_the_key_and_the_retention_are_kept(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, LEARNER, 0)
    write_for(world, objects, OTHER_LEARNER, 7)
    assert objects.keys() == sorted([
        f"learners/{LEARNER}/audio/session-synthetic-1/conn-synthetic-1/0",
        f"learners/{OTHER_LEARNER}/audio/session-synthetic-1/conn-synthetic-1/7",
    ])
    assert set(days for _, days in objects.items.values()) == {RETENTION_DAYS}


def test_a_learner_id_that_could_reach_into_another_learners_prefix_is_refused_before_anything_is_written() -> None:
    objects = InMemoryObjects()
    for bad in ("", "learner/other", "../x", "x" * 101, "a b"):
        with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
            LearnerObjectStore(objects, bad)
    assert objects.keys() == []


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_deleted_learners_audio_is_purged_and_the_siblings_stays_and_a_second_purge_changes_nothing(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, LEARNER, 0, 1, 2)
    write_for(world, objects, OTHER_LEARNER, 0, 1)
    world.command(LEARNER, RequestDeletion())
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    assert target.schema == "audio"
    target.purge(LEARNER)
    assert objects.keys() == [f"learners/{OTHER_LEARNER}/audio/session-synthetic-1/conn-synthetic-1/{n}" for n in (0, 1)]
    target.purge(LEARNER)  # idempotent: the job may call it again after it has finished
    assert len(objects.keys()) == 2


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_removes_nothing(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, LEARNER, 0)
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    with pytest.raises(PurgeRefused, match="^granted$"):
        target.purge(LEARNER)  # a message that said so is not enough: the gate decides
    world.command(LEARNER, RevokeConsent())
    with pytest.raises(PurgeRefused, match="^revoked$"):
        target.purge(LEARNER)  # a revocation purges nothing: a deletion does
    with pytest.raises(PurgeRefused, match="^none$"):
        target.purge("learner-synthetic-9")  # no gate: nothing to purge for
    assert len(objects.keys()) == 1


def test_a_purge_for_an_id_that_is_no_id_is_refused_whatever_the_gate_says(make_world) -> None:
    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, LEARNER, 0)
    target = AudioPurgeTarget(objects, world.gates.audio_gate)
    for bad in ("", "learner/", "learners/", "x" * 101):
        with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
            target.purge(bad)
    assert len(objects.keys()) == 1


@pytest.mark.invariant("VOX-I3", "integration")
def test_audio_written_after_a_deletion_is_refused_so_nothing_that_was_purged_comes_back(make_world) -> None:
    from socratic_ai_tutor.voice.application.ports import AudioNotPermitted

    world, objects = world_of_two(make_world), InMemoryObjects()
    write_for(world, objects, LEARNER, 0)
    world.command(LEARNER, RequestDeletion())
    AudioPurgeTarget(objects, world.gates.audio_gate).purge(LEARNER)
    with pytest.raises(AudioNotPermitted):
        write_for(world, objects, LEARNER, 1)
    assert objects.keys() == []
