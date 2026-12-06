"""VOX-I3 against `004`'s real learner gate (specs/006-voice T022b; specs/004-family FAM-P1): the audio store over `GateService.audio_gate`,
on the in-memory reference and on a throwaway PostgreSQL 16 (the family context's `make_world`, `tests/integration/voice/conftest.py`),
with an object store that records what the gate said at the very moment of each write.

The store opens a gate transaction for every write and reads the scope in it (S1): the write is made inside the transaction, which
holds the gate row shared, so a change of consent, which takes the row exclusively, either commits before the write and the write sees
it, or waits for the write. Until this task the same claims were tested against a fake gate with the same lock semantics."""

from __future__ import annotations

import itertools
import threading
import time
from contextlib import contextmanager

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion, RevokeConsent, UpdateConsent
from socratic_ai_tutor.voice.adapters.audio_store import audio_store_for
from socratic_ai_tutor.voice.application.ports import AudioNotPermitted
from socratic_ai_tutor.voice.domain.audio import RETENTION_DAYS, AudioSegment
from tests.fixtures.family.world import LEARNER, SHOWN, World

CORE_AND_AUDIO = frozenset({"core", "audio"})


class RecordingObjects:
    """The object store of `009`: every `put` records, with a sequence number, what the gate's committed row said at that moment, and
    whether the gate row was held by someone else's lock request (a change of consent that may not wait is refused for a lock)."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.puts: list[tuple[int, str, bool, bool, int]] = []  # (sequence, key, audio granted now, row locked, expiry in days)
        self.sequence = itertools.count(1)
        self._lock = threading.Lock()

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        gate = self.world.gate(LEARNER)  # the committed row, read without a lock
        granted = gate.consent.value == "granted" and "audio" in gate.scopes
        locked = self._locked_out()
        with self._lock:
            self.puts.append((next(self.sequence), key, granted, locked, expires_in_days))

    def _locked_out(self) -> bool:
        try:
            self.world.command(LEARNER, UpdateConsent(CORE_AND_AUDIO, SHOWN, frozenset()))
        except LockTimeout:
            return True
        return False


class SpyGate:
    """The family's `AudioGate` for the learner, and every token it handed out."""

    def __init__(self, world: World) -> None:
        self._gate = world.gates.audio_gate(LEARNER)
        self.tokens: list = []

    @contextmanager
    def transaction(self):
        with self._gate.transaction() as token:
            self.tokens.append(token)
            yield token


def consenting_world(make_world, scopes: frozenset[str] = CORE_AND_AUDIO) -> World:
    world = make_world()
    world.granted_learner(scopes=scopes, disclosure=SHOWN)
    return world


def segment(index: int) -> AudioSegment:
    return AudioSegment("session-synthetic-1", "conn-synthetic-1", index, b"\x00\x00", float(index))


def revoke(world: World, command=None) -> int:
    with world.begin(30, LEARNER) as tx:  # waits for every transaction that holds the gate row, as a guardian's change does
        world.gates.apply(tx, LEARNER, command or RevokeConsent())
    return 0


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_write_is_made_inside_the_gate_transaction_that_holds_the_row_shared_and_sees_the_scope_as_committed(make_world) -> None:
    world = consenting_world(make_world)
    objects, gate = RecordingObjects(world), SpyGate(world)
    store = audio_store_for(gate, objects, granted_at_connect=True)  # type: ignore[arg-type]
    store.write(segment(0))
    ((_sequence, key, granted, locked, expiry),) = objects.puts
    assert (key, granted, expiry) == ("audio/session-synthetic-1/conn-synthetic-1/0", True, RETENTION_DAYS)
    assert locked is True, "the object was written outside the gate's transaction: a change of consent got through meanwhile"
    (token,) = gate.tokens
    assert token.consent_granted and token.scopes == CORE_AND_AUDIO and token.bound and token.learner_id == LEARNER
    assert token.current is False, "the token outlived the write's transaction"
    assert objects._locked_out() is False  # and the row is free again


@pytest.mark.invariant("VOX-I3", "integration")
def test_every_write_asks_the_gate_again_and_a_scope_taken_away_and_given_back_is_followed_at_once(make_world) -> None:
    world = consenting_world(make_world)
    objects, gate = RecordingObjects(world), SpyGate(world)
    store = audio_store_for(gate, objects, granted_at_connect=True)  # type: ignore[arg-type]
    store.write(segment(0))
    world.command(LEARNER, UpdateConsent(frozenset({"core"}), SHOWN, frozenset()))  # the guardian turns audio off in the middle of the lesson
    with pytest.raises(AudioNotPermitted, match="^the audio scope is not granted$"):
        store.write(segment(1))
    world.command(LEARNER, UpdateConsent(CORE_AND_AUDIO, SHOWN, frozenset()))
    store.write(segment(2))
    assert [key.rsplit("/", 1)[1] for _, key, *_ in objects.puts] == ["0", "2"] and all(granted for _, _, granted, *_ in objects.puts)
    assert len(gate.tokens) == 3 and len({id(token) for token in gate.tokens}) == 3  # a token for each write, never one for two


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_revocation_a_deletion_and_a_consent_without_the_audio_scope_refuse_every_write(make_world) -> None:
    for how in ("revoked", "deleted", "never granted audio"):
        world = consenting_world(make_world, CORE_AND_AUDIO if how != "never granted audio" else frozenset({"core"}))
        objects = RecordingObjects(world)
        store = audio_store_for(SpyGate(world), objects, granted_at_connect=True)  # type: ignore[arg-type]
        if how == "revoked":
            revoke(world)
        elif how == "deleted":
            revoke(world, RequestDeletion())
        with pytest.raises(AudioNotPermitted):
            store.write(segment(0))
        assert objects.puts == [], f"audio was written for a consent that was {how}"


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_learner_the_gate_does_not_know_is_refused_too(make_world) -> None:
    world = make_world()
    stranger = SpyGate(world)  # no gate row for this learner: the token permits nothing
    stranger._gate = world.gates.audio_gate("learner-synthetic-9")
    objects = RecordingObjects(world)
    with pytest.raises(AudioNotPermitted):
        audio_store_for(stranger, objects, granted_at_connect=True).write(segment(0))  # type: ignore[arg-type]
    assert objects.puts == []


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_revocation_racing_audio_writes_in_threads_leaves_no_write_after_its_commit(make_world) -> None:
    world = consenting_world(make_world)
    objects = RecordingObjects(world)
    store = audio_store_for(world.gates.audio_gate(LEARNER), objects, granted_at_connect=True)
    ended: list[int] = []

    def writer(offset: int) -> None:
        for index in range(20_000):  # a writer goes on until the revocation reaches it
            try:
                store.write(segment(offset + index))
            except AudioNotPermitted:
                ended.append(offset)
                return

    threads = [threading.Thread(target=writer, args=(offset,), daemon=True) for offset in (0, 100_000)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + 30
    while len(objects.puts) < 3 and time.monotonic() < deadline:
        time.sleep(0.001)  # the writers are in full swing
    revoke(world)  # takes the gate row exclusively: a write either commits before it or sees the revocation
    committed_at = next(objects.sequence)  # every write that was made before the revocation's commit has a smaller number
    for thread in threads:
        thread.join(60)
    assert sorted(ended) == [0, 100_000], "a writer was not refused after the revocation"
    assert len(objects.puts) >= 3, "the race did not happen: nothing was written before the revocation"
    assert [put for put in objects.puts if put[0] > committed_at] == [], "audio was written after the revocation committed"
    assert all(granted and locked for _, _, granted, locked, _ in objects.puts), "a write saw no scope, or was made outside the transaction"
