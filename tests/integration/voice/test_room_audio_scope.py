"""VOX-I3 integration for room audio (006-voice T054, VOX-D28): a shared segment racing the revocation of one of its holders against a class
gate with the lock semantics of `004` FAM-P1 (the share lock of every holder, taken in ascending id order; a change of consent takes a
child's lock exclusively), in memory. The variant against `004`'s real class gate and PostgreSQL waits for that gate (FAM-D29, FAM-D32)."""

from __future__ import annotations

import threading

import pytest

from arkacademy.voice.adapters.room_audio_store import RoomAudioStore, room_audio_store_for
from arkacademy.voice.application.ports import AudioNotPermitted
from arkacademy.voice.domain.audio import RoomAudioSegment
from arkacademy.voice.domain.room import RosterEntry
from tests.fakes_room import FakeClassGate, FakeRoomObjects
from tests.fakes_voice import FakeGate
from tests.integration.voice.room_rig import RoomRig


def make_world(holders=("ben", "cho", "dae")):
    gates = {name: FakeGate({"core", "audio", "group_session"}) for name in holders}
    class_gate = FakeClassGate(gates)
    objects = FakeRoomObjects(class_gate, holders)
    return gates, class_gate, objects, RoomAudioStore(class_gate, objects)


def segment(index: int, holders) -> RoomAudioSegment:
    return RoomAudioSegment("class-synthetic", "room-conn-synthetic", "dev-1", index, b"\x00\x00", float(index), tuple(sorted(holders)))


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_revocation_by_one_holder_racing_shared_writes_leaves_no_write_after_its_commit_and_never_deadlocks() -> None:
    gates, _class_gate, objects, store = make_world()
    started = threading.Event()

    def writer(holders) -> None:
        for index in range(300):
            started.set()
            try:
                store.write(segment(index, holders))
            except AudioNotPermitted:
                continue

    threads = [threading.Thread(target=writer, args=(h,)) for h in (("ben", "cho", "dae"), ("dae", "cho"), ("cho",), ("dae", "ben"))]
    for thread in threads:
        thread.start()
    started.wait()
    gates["cho"].change(revoke="audio")  # takes cho's lock exclusively: a write either commits before it or sees it
    committed_at_revoke = len(objects.puts)
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive(), "a writer waits for a lock for ever: the locks were not taken in ascending order"
    # every write names cho or not: the ones that do cannot come after the revocation; the others (ben and dae alone) may
    after = objects.puts[committed_at_revoke:]
    assert all("/children/cho/" not in "/" + p.key for p in after), "audio of cho was written after his revocation committed"
    assert all(p.in_transaction for p in objects.puts)
    assert objects.puts, "the writers wrote nothing at all: the race did not happen"


@pytest.mark.invariant("VOX-I3", "integration")
def test_every_copy_is_inside_the_gates_transaction_and_a_scope_given_back_writes_again() -> None:
    gates, class_gate, objects, store = make_world()
    store.write(segment(0, ("ben", "cho", "dae")))
    gates["dae"].change(revoke="audio")
    with pytest.raises(AudioNotPermitted):
        store.write(segment(1, ("ben", "cho", "dae")))
    store.write(segment(2, ("ben", "cho")))  # a segment that dae's voice is not in
    gates["dae"].change(grant="audio")
    store.write(segment(3, ("ben", "cho", "dae")))
    indexes = sorted({p.key.rsplit("/", 1)[-1] for p in objects.puts})
    assert indexes == ["0", "2", "3"] and all((p.in_transaction and p.granted_for_every_holder) or p.key.endswith("/2") for p in objects.puts)
    assert class_gate.transactions == [("ben", "cho", "dae")] * 2 + [("ben", "cho"), ("ben", "cho", "dae")]


@pytest.mark.invariant("VOX-I3", "integration")
def test_the_januarys_room_keeps_no_audio_at_all_whoever_speaks() -> None:
    rig = RoomRig((RosterEntry("ann", "child", True), RosterEntry("cho", "child", True, "dev-1"), RosterEntry("dae", "child", True, "dev-1"),
                   RosterEntry("teacher-1", "teacher", True)))
    rig.publish("trk-ann", "audio", "ann")
    rig.publish("trk-dev", "audio", "dev-1")
    rig.publish("trk-teacher", "audio", "teacher-1")
    _gates, class_gate, objects, _ = make_world(("ann", "cho", "dae"))
    sink = room_audio_store_for(class_gate, objects, retention_allowed=False)
    for track in ("trk-ann", "dev-1", "trk-teacher"):
        _, effects = rig.runner.room.write_audio(track)
        for effect in effects:
            if hasattr(effect, "holders"):
                sink.write(RoomAudioSegment("class-synthetic", "room-conn-synthetic", effect.track_id, 0, b"\x00\x00", 0.0, effect.holders))
    assert objects.puts == [] and class_gate.transactions == []
