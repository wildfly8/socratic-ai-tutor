"""VOX-I3: audio retention follows the current scope (006-voice invariants.md).

The oracle is the fake object store, which records for every write what the gate said at that very moment: P holds
exactly when no write was made while the `audio` scope (with consent) was not granted, and S1 when every write was made
inside a gate transaction.
"""

from __future__ import annotations

import contextlib

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.voice.adapters.audio_store import NullAudioStore, audio_store_for
from socratic_ai_tutor.voice.application.ports import AudioNotPermitted
from socratic_ai_tutor.voice.domain.audio import AudioSegment
from tests.fakes_voice import FakeGate, FakeObjectStore, PutRecord

SCOPES = st.sets(st.sampled_from(["core", "audio", "research"]))
segments = st.builds(
    AudioSegment,
    session_id=st.just("session-synthetic"),
    connection_id=st.just("conn-synthetic"),
    index=st.integers(0, 50),
    pcm16=st.binary(min_size=2, max_size=64).map(lambda b: b[: len(b) // 2 * 2] or b"\x00\x00"),
    captured_at=st.floats(0, 1e6),
)
operations = st.sampled_from(
    ["write", "write", "revoke_audio", "grant_audio", "revoke_consent", "grant_consent", "reconnect"]
)


def p(objects: FakeObjectStore) -> bool:
    return all(put.granted for put in objects.puts)


def s1(objects: FakeObjectStore) -> bool:
    return all(put.in_transaction for put in objects.puts)


def s2(store, objects: FakeObjectStore, gate: FakeGate, granted_at_connect: bool) -> bool:
    """A connection whose scope was not granted at connect holds the null store, which writes nothing."""
    return granted_at_connect or isinstance(store, NullAudioStore)


def perform(operation: str, segment: AudioSegment, gate: FakeGate, objects: FakeObjectStore, store, granted: bool):
    """Apply one input; returns the connection's store and whether it was granted at connect."""
    if operation == "write":
        with contextlib.suppress(AudioNotPermitted):
            store.write(segment)
    elif operation == "revoke_audio":
        gate.change(revoke="audio")
    elif operation == "grant_audio":
        gate.change(grant="audio")
    elif operation == "revoke_consent":
        gate.change(consent=False)
    elif operation == "grant_consent":
        gate.change(consent=True)
    elif operation == "reconnect":
        granted = gate.audio_granted_now()
        store = audio_store_for(gate, objects, granted_at_connect=granted)
    return store, granted


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I3", "pt-init")
@given(SCOPES, st.booleans())
def test_a_new_store_has_written_nothing(scopes: set[str], consent: bool) -> None:
    gate = FakeGate(scopes, consent=consent)
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=gate.audio_granted_now())
    assert objects.puts == [] and gate.transactions == 0
    assert p(objects) and s1(objects) and s2(store, objects, gate, gate.audio_granted_now())


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I3", "pt-step")
@given(SCOPES, st.booleans(), st.booleans(), st.integers(0, 4), operations, segments)
def test_every_input_preserves_j3(scopes, consent, granted_at_connect, earlier_writes, operation, segment) -> None:
    """From any gate, any connection-time scope and any history of earlier writes that satisfies J, any input keeps J."""
    gate = FakeGate(scopes, consent=consent)
    objects = FakeObjectStore(gate)
    objects.puts = [PutRecord(f"earlier-{i}", 2, 30, True, True) for i in range(earlier_writes)]
    # the connection's store: real only if the scope was granted at connect (S2 relates the two)
    store = audio_store_for(gate, objects, granted_at_connect=granted_at_connect)
    assert p(objects) and s1(objects) and s2(store, objects, gate, granted_at_connect)

    store, granted_at_connect = perform(operation, segment, gate, objects, store, granted_at_connect)
    assert p(objects), objects.puts
    assert s1(objects)
    assert s2(store, objects, gate, granted_at_connect)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class AudioScopeTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.gate = FakeGate({"core", "audio"})
        self.objects = FakeObjectStore(self.gate)
        self.granted_at_connect = True
        self.store = audio_store_for(self.gate, self.objects, granted_at_connect=True)

    def _do(self, operation: str, segment: AudioSegment | None = None) -> None:
        segment = segment or AudioSegment("session-synthetic", "conn-synthetic", 0, b"\x00\x00", 0.0)
        before = len(self.objects.puts)
        self.store, self.granted_at_connect = perform(operation, segment, self.gate, self.objects, self.store,
                                                      self.granted_at_connect)
        if operation == "write" and not self.gate.audio_granted_now():
            assert len(self.objects.puts) == before, "a write was committed without the scope"

    @rule(segment=segments)
    def write(self, segment: AudioSegment) -> None:
        self._do("write", segment)

    @rule()
    def guardian_removes_audio(self) -> None:
        self._do("revoke_audio")

    @rule()
    def guardian_allows_audio(self) -> None:
        self._do("grant_audio")

    @rule()
    def consent_withdrawn(self) -> None:
        self._do("revoke_consent")

    @rule()
    def consent_restored(self) -> None:
        self._do("grant_consent")

    @rule()
    def the_tablet_reconnects(self) -> None:
        self._do("reconnect")

    @invariant()
    def j3_holds(self) -> None:
        assert p(self.objects) and s1(self.objects)
        assert s2(self.store, self.objects, self.gate, self.granted_at_connect)


TestAudioScopeTrace = AudioScopeTrace.TestCase
TestAudioScopeTrace.pytestmark = [pytest.mark.invariant("VOX-I3", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------


def segment(index: int = 0) -> AudioSegment:
    return AudioSegment("session-synthetic", "conn-synthetic", index, b"\x01\x00" * 8, 1.5)


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_granted_scope_stores_the_segment_with_a_thirty_day_expiry() -> None:
    gate = FakeGate({"core", "audio"})
    objects = FakeObjectStore(gate)
    audio_store_for(gate, objects, granted_at_connect=True).write(segment(7))
    (put,) = objects.puts
    assert put.expires_in_days == 30 and put.granted and put.in_transaction
    assert "session-synthetic" in put.key and "conn-synthetic" in put.key and put.key.endswith("7")


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_scope_removed_mid_lesson_stops_the_writes_at_once() -> None:
    gate = FakeGate({"core", "audio"})
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=True)
    store.write(segment(0))
    gate.change(revoke="audio")
    with pytest.raises(AudioNotPermitted):
        store.write(segment(1))
    assert [put.key.rsplit("/", 1)[-1] for put in objects.puts] == ["0"]


@pytest.mark.invariant("VOX-I3", "unit")
def test_withdrawn_consent_stops_the_writes_even_though_the_scope_is_listed() -> None:
    gate = FakeGate({"core", "audio"})
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=True)
    gate.change(consent=False)
    with pytest.raises(AudioNotPermitted):
        store.write(segment())
    assert objects.puts == []


@pytest.mark.invariant("VOX-I3", "unit")
def test_every_write_asks_the_gate_again() -> None:
    gate = FakeGate({"core", "audio"})
    store = audio_store_for(gate, FakeObjectStore(gate), granted_at_connect=True)
    for index in range(3):
        store.write(segment(index))
    assert gate.transactions == 3


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_connection_without_the_scope_never_constructs_the_real_store() -> None:
    gate = FakeGate({"core"})
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=False)
    assert isinstance(store, NullAudioStore)
    store.write(segment())
    assert objects.puts == [] and gate.transactions == 0


@pytest.mark.invariant("VOX-I3", "unit")
def test_a_scope_granted_after_connect_does_not_turn_a_null_store_into_a_real_one() -> None:
    gate = FakeGate({"core"})
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=False)
    gate.change(grant="audio")
    store.write(segment())
    assert objects.puts == []  # a new connection picks the grant up


@pytest.mark.invariant("VOX-I3", "unit")
def test_the_store_does_not_accept_a_forged_token_argument() -> None:
    gate = FakeGate({"core"})
    store = audio_store_for(gate, FakeObjectStore(gate), granted_at_connect=True)
    with pytest.raises(TypeError):
        store.write(segment(), token="granted")  # type: ignore[call-arg]
