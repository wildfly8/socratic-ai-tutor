"""VOX-I3 for room audio against `004`'s real class audio gate (specs/006-voice T054b; specs/004-family FAM-D29, FAM-D32, FAM-P1), on the
in-memory reference and on a throwaway PostgreSQL 16: `RoomAudioStore` over `GateService.class_audio_gate()`, with an object store that
records what every holder's committed gate said at the moment of each write. A shared segment takes one token per holder in one
transaction (the share locks in ascending id order, the transaction moving through each child's scope under forced row-level security);
a change of one holder's consent either commits before the write and the write sees it, or waits for the write."""

from __future__ import annotations

import threading
import time

import pytest

from arkacademy.family.domain.child_gate import UpdateConsent
from arkacademy.voice.adapters.room_audio_store import RoomAudioStore
from arkacademy.voice.application.ports import AudioNotPermitted
from arkacademy.voice.domain.audio import RoomAudioSegment
from tests.fixtures.family.world import SHOWN, World

CORE_AND_AUDIO = frozenset({"core", "audio"})
CORE = frozenset({"core"})
HOLDERS = ("child-a", "child-b", "child-c")


def segment(index: int, holders) -> RoomAudioSegment:
    return RoomAudioSegment("class-synthetic", "room-conn-synthetic", "dev-1", index, b"\x00\x00", float(index), tuple(sorted(holders)))


class Objects:
    """The object store the family-prefixed `ChildObjectStore` writes through: it keeps keys and the gate state at the write."""

    def __init__(self, world: World) -> None:
        self.world, self.puts = world, []
        self._lock = threading.Lock()

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        state = {c: "audio" in self.world.gate(c).scopes for c in HOLDERS}
        with self._lock:
            self.puts.append((key, state))


def room_world(make_world) -> tuple[World, RoomAudioStore, Objects]:
    world = make_world()
    for child in HOLDERS:
        world.granted_child(child, CORE_AND_AUDIO, disclosure=SHOWN)
    objects = Objects(world)
    return world, RoomAudioStore(world.gates.class_audio_gate(), objects), objects


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_shared_segment_is_written_with_one_token_per_holder_and_refused_when_one_holder_lacks_the_scope(make_world) -> None:
    world, store, objects = room_world(make_world)
    store.write(segment(0, HOLDERS))
    assert len(objects.puts) == len(HOLDERS)  # one copy under each holder's prefix
    world.command("child-b", UpdateConsent(CORE, SHOWN, frozenset()))  # the sibling's guardian takes the audio scope away
    with pytest.raises(AudioNotPermitted):
        store.write(segment(1, HOLDERS))
    assert len(objects.puts) == len(HOLDERS)  # nothing of the refused segment was written
    store.write(segment(2, ("child-a", "child-c")))  # a segment that child-b's voice is not in
    assert len(objects.puts) == 2 * len(HOLDERS) - 1


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_holder_without_a_gate_refuses_the_segment(make_world) -> None:
    _world, store, objects = room_world(make_world)
    with pytest.raises(AudioNotPermitted):
        store.write(segment(0, ("child-a", "child-nobody")))
    assert objects.puts == []


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_revocation_by_one_holder_racing_shared_writes_leaves_no_copy_of_their_voice_after_it_and_never_deadlocks(make_world) -> None:
    def one_round() -> None:
        world, store, objects = room_world(make_world)
        started = threading.Event()
        stop = threading.Event()
        errors: list[BaseException] = []

        def writer(holders) -> None:
            try:
                started.set()
                while not stop.is_set():
                    try:
                        store.write(segment(len(objects.puts), holders))
                    except AudioNotPermitted:
                        return
            except BaseException as problem:  # noqa: BLE001
                errors.append(problem)

        sets = (HOLDERS, ("child-c", "child-b"), ("child-a",), ("child-c", "child-a"))
        threads = [threading.Thread(target=writer, args=(h,), daemon=True) for h in sets]
        for thread in threads:
            thread.start()
        started.wait(10)
        time.sleep(0.01)
        committed: list[int] = []
        with world.begin(30, child_id="child-b") as tx:
            world.gates.apply(tx, "child-b", UpdateConsent(CORE, SHOWN, frozenset()))
            tx.after_commit(lambda _seq: committed.append(len(objects.puts)))
        time.sleep(0.02)
        stop.set()
        for thread in threads:
            thread.join(30)
            assert not thread.is_alive(), "a writer waits for a lock for ever: the locks were not taken in ascending order"
        assert errors == []
        after = objects.puts[committed[0]:]  # a write holds the shares until it commits, so these came after the revocation committed
        assert all("child-b" not in key for key, _ in after), "a copy of child-b's voice was written after the revocation committed"
        assert any("child-a" in key for key, _ in objects.puts)

    for _ in range(8):
        one_round()
