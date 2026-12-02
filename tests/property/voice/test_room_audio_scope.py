"""VOX-I3 for room audio (006-voice invariants.md, T054, VOX-D28): a room segment is written only with the `audio` scope of every child
whose voice it may carry, in the write's own transaction, and never from a teacher's track.

The holders come from the room's roster through `RoomConnection.write_audio`; the oracle is the fake object store, which records for
every write what every holder's gate said at that very moment (P) and whether it was inside the class gate's transaction (S1).
"""

from __future__ import annotations

import contextlib

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.voice.adapters.room_audio_store import NullRoomAudioStore, RoomAudioStore, room_audio_store_for
from arkacademy.voice.application.ports import AudioNotPermitted
from arkacademy.voice.domain.audio import RoomAudioSegment
from arkacademy.voice.domain.room import Refused, RosterEntry, TrackKind, WriteAudio
from tests.fakes_room import FakeClassGate, FakeRoomObjects
from tests.fakes_voice import FakeGate
from tests.property.voice.room_strategies import CHILDREN, new_room

SCOPES = st.sets(st.sampled_from(["core", "audio", "group_session", "research"]))
operations = st.sampled_from(["write_own", "write_shared", "write_teacher", "write_shared", "revoke", "grant", "consent_off", "consent_on"])
ROSTER = (
    RosterEntry("ann", "child", True), RosterEntry("ben", "child", True, "dev-1"), RosterEntry("cho", "child", True, "dev-1"),
    RosterEntry("dae", "child", True, "dev-1"), RosterEntry("teacher-1", "teacher", True),
)


def classroom():
    room, _ = new_room().opened(1, 0.8, ROSTER)
    for track_id, kind, owner in (("trk-ann", TrackKind.OWN, "ann"), ("dev-1", TrackKind.SHARED, None), ("trk-teacher", TrackKind.TEACHER, None)):
        room, _ = room.track_started(track_id, kind, owner)
    return room


def world(scopes: dict[str, set[str]], consent: dict[str, bool]):
    gates = {name: FakeGate(scopes[name], consent=consent[name]) for name in CHILDREN}
    class_gate = FakeClassGate(gates)
    objects = FakeRoomObjects(class_gate, ())
    return gates, class_gate, objects, RoomAudioStore(class_gate, objects)


def p(objects: FakeRoomObjects) -> bool:
    return all(put.granted_for_every_holder for put in objects.puts)


def s1(objects: FakeRoomObjects) -> bool:
    return all(put.in_transaction for put in objects.puts)


def segment_for(effect: WriteAudio, index: int) -> RoomAudioSegment:
    return RoomAudioSegment("class-synthetic", "room-conn-synthetic", effect.track_id, index, b"\x01\x00" * 8, 2.5, effect.holders)


def perform(operation: str, room, gates, objects, store, index: int) -> None:
    if operation.startswith("write_"):
        track = {"write_own": "trk-ann", "write_shared": "dev-1", "write_teacher": "trk-teacher"}[operation]
        _, effects = room.write_audio(track)
        if track == "trk-teacher":
            assert [type(e) for e in effects] == [Refused], "a teacher's track has holders"
            return
        (effect,) = effects
        objects.holders = effect.holders
        with contextlib.suppress(AudioNotPermitted):
            store.write(segment_for(effect, index))
    elif operation == "revoke":
        gates["ben"].change(revoke="audio")  # one holder of the shared track turns the scope off
    elif operation == "grant":
        gates["ben"].change(grant="audio")
    elif operation == "consent_off":
        gates["cho"].change(consent=False)
    elif operation == "consent_on":
        gates["cho"].change(consent=True)


# --- pt-init ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I3", "pt-init")
@given(st.lists(SCOPES, min_size=4, max_size=4), st.lists(st.booleans(), min_size=4, max_size=4))
def test_a_new_room_store_has_written_nothing(scopes, consent) -> None:
    gates, class_gate, objects, _store = world(dict(zip(CHILDREN, scopes, strict=True)), dict(zip(CHILDREN, consent, strict=True)))
    assert objects.puts == [] and class_gate.transactions == [] and all(g.transactions == 0 for g in gates.values())
    assert isinstance(room_audio_store_for(class_gate, objects, retention_allowed=False), NullRoomAudioStore)
    assert isinstance(room_audio_store_for(class_gate, objects, retention_allowed=True), RoomAudioStore)


# --- pt-step ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I3", "pt-step")
@given(st.lists(SCOPES, min_size=4, max_size=4), st.lists(st.booleans(), min_size=4, max_size=4), st.integers(0, 3), operations)
def test_every_input_preserves_j3_for_room_audio(scopes, consent, earlier, operation) -> None:
    gates, _class_gate, objects, store = world(dict(zip(CHILDREN, scopes, strict=True)), dict(zip(CHILDREN, consent, strict=True)))
    from tests.fakes_room import RoomPut

    objects.puts = [RoomPut(f"earlier-{i}", 2, True, True) for i in range(earlier)]
    assert p(objects) and s1(objects)
    perform(operation, classroom(), gates, objects, store, index=earlier)
    assert p(objects), objects.puts
    assert s1(objects)


@pytest.mark.invariant("VOX-I3", "pt-step")
@given(st.lists(SCOPES, min_size=4, max_size=4), st.lists(st.booleans(), min_size=4, max_size=4))
def test_the_holders_of_a_segment_come_from_the_roster(scopes, consent) -> None:
    """S3: an own track's holders are its owner, a shared track's are the children seated at the device, whatever their scopes; a
    teacher's track has none."""
    room = classroom()
    assert room.write_audio("trk-ann")[1] == (WriteAudio("trk-ann", ("ann",)),)
    assert room.write_audio("dev-1")[1] == (WriteAudio("dev-1", ("ben", "cho", "dae")),)
    assert room.write_audio("trk-teacher")[1] == (Refused("write_audio", "no child holds this track"),)


# --- pt-trace ---------------------------------------------------------------------------------------------------------------


class RoomAudioScopeTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.gates, self.class_gate, self.objects, self.store = world({n: {"core", "audio", "group_session"} for n in CHILDREN}, dict.fromkeys(CHILDREN, True))
        self.room = classroom()
        self.index = 0

    def _do(self, operation: str) -> None:
        before = len(self.objects.puts)
        self.index += 1
        perform(operation, self.room, self.gates, self.objects, self.store, self.index)
        if operation.startswith("write_") and operation != "write_teacher":
            holders = self.objects.holders
            if not all(self.class_gate.audio_granted_now(h) for h in holders):
                assert len(self.objects.puts) == before, "a write was committed without every holder's scope"

    @rule()
    def write_a_childs_own_audio(self) -> None:
        self._do("write_own")

    @rule()
    def write_the_shared_microphone(self) -> None:
        self._do("write_shared")

    @rule()
    def a_teacher_is_heard(self) -> None:
        self._do("write_teacher")

    @rule()
    def one_holder_revokes(self) -> None:
        self._do("revoke")

    @rule()
    def that_holder_allows_again(self) -> None:
        self._do("grant")

    @rule()
    def another_holders_consent_is_withdrawn(self) -> None:
        self._do("consent_off")

    @rule()
    def and_restored(self) -> None:
        self._do("consent_on")

    @invariant()
    def j3_holds(self) -> None:
        assert p(self.objects) and s1(self.objects)


TestRoomAudioScopeTrace = RoomAudioScopeTrace.TestCase
TestRoomAudioScopeTrace.pytestmark = [pytest.mark.invariant("VOX-I3", "pt-trace")]


# --- unit -------------------------------------------------------------------------------------------------------------------


def all_granted():
    return world({n: {"core", "audio", "group_session"} for n in CHILDREN}, dict.fromkeys(CHILDREN, True))


def mixed(index: int = 0) -> RoomAudioSegment:
    return RoomAudioSegment("class-synthetic", "room-conn-synthetic", "dev-1", index, b"\x01\x00" * 8, 1.5, ("ben", "cho", "dae"))


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_shared_segment_is_written_once_per_holder_under_each_holders_own_prefix_with_every_scope_granted() -> None:
    _gates, class_gate, objects, store = all_granted()
    objects.holders = ("ben", "cho", "dae")
    store.write(mixed(3))
    assert class_gate.transactions == [("ben", "cho", "dae")]
    assert [put.key for put in objects.puts] == [f"children/{c}/audio/room/class-synthetic/room-conn-synthetic/dev-1/3" for c in ("ben", "cho", "dae")]
    assert all(put.in_transaction and put.granted_for_every_holder for put in objects.puts)


@pytest.mark.invariant("VOX-I3", "unit")
def test_one_holder_without_the_scope_refuses_the_whole_write_even_if_the_device_owner_has_it() -> None:
    """The CTI: a shared segment written under the scope of the one child the device is assigned to while another has it off."""
    for revoked in ("ben", "cho", "dae"):
        gates, _, objects, store = all_granted()
        gates[revoked].change(revoke="audio")
        objects.holders = ("ben", "cho", "dae")
        with pytest.raises(AudioNotPermitted, match="^the audio scope is not granted for every child the segment may carry$"):
            store.write(mixed())
        assert objects.puts == []
    gates, _class_gate, objects, store = all_granted()
    gates["dae"].change(consent=False)
    with pytest.raises(AudioNotPermitted):
        store.write(mixed())


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_holder_without_a_gate_or_a_missing_token_refuses_the_write() -> None:
    _gates, _class_gate, objects, store = all_granted()
    stranger = RoomAudioSegment("c", "r", "dev-1", 0, b"\x01\x00", 0.0, ("ben", "zed"))  # a child the class gate does not know
    with pytest.raises(AudioNotPermitted):
        store.write(stranger)

    class ShortGate:
        def transaction(self, child_ids):
            from contextlib import nullcontext

            return nullcontext(())  # fewer tokens than holders

    with pytest.raises(AudioNotPermitted):
        RoomAudioStore(ShortGate(), objects).write(mixed())
    assert objects.puts == []


@pytest.mark.invariant("VOX-I3", "unit")
def test_every_write_asks_the_class_gate_again_and_a_scope_given_back_writes_again() -> None:
    gates, class_gate, objects, store = all_granted()
    objects.holders = ("ben", "cho", "dae")
    store.write(mixed(0))
    gates["cho"].change(revoke="audio")
    with pytest.raises(AudioNotPermitted):
        store.write(mixed(1))
    gates["cho"].change(grant="audio")
    store.write(mixed(2))
    assert len(class_gate.transactions) == 3 and len(objects.puts) == 6


@pytest.mark.invariant("VOX-I3", "unit")
def test_the_januarys_rooms_get_the_null_store_which_never_writes_or_asks_the_gate() -> None:
    _gates, class_gate, objects, _ = all_granted()
    null = room_audio_store_for(class_gate, objects, retention_allowed=False)
    null.write(mixed())
    assert objects.puts == [] and class_gate.transactions == []


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_room_segment_has_holders_in_ascending_order_and_never_shows_its_audio() -> None:
    for holders in ((), ("cho", "ben"), ("ben", "ben")):
        with pytest.raises(ValueError, match="^a segment has holders, in ascending order, each once$"):
            RoomAudioSegment("c", "r", "t", 0, b"\x01\x00", 0.0, holders)
    with pytest.raises(ValueError, match="^a segment belongs to a class, a room connection and a track$"):
        RoomAudioSegment("", "r", "t", 0, b"\x01\x00", 0.0, ("a",))
    with pytest.raises(ValueError, match="^index is a non-negative integer$"):
        RoomAudioSegment("c", "r", "t", -1, b"\x01\x00", 0.0, ("a",))
    with pytest.raises(ValueError, match="^16-bit PCM has a positive, even number of bytes$"):
        RoomAudioSegment("c", "r", "t", 0, b"\x01", 0.0, ("a",))
    with pytest.raises(ValueError, match="^captured_at is a finite time$"):
        RoomAudioSegment("c", "r", "t", 0, b"\x01\x00", float("nan"), ("a",))
    assert repr(mixed()) == "RoomAudioSegment(room='room-conn-synthetic', track='dev-1', index=0, holders=3, bytes=16)"
