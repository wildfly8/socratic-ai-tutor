"""The family contract against the stand-ins that `006-voice` carries until it imports it (voice `application/ports.py`).

`GateToken`, `ProcessorEntry`, `ProcessorPermit` and `AudioGate` keep their names and field names, in order, so that voice
switches to the family types by changing imports only; the family token adds fields (all with defaults) and `permits`.
"""

from __future__ import annotations

import typing
from dataclasses import MISSING, asdict, fields

import pytest

from arkacademy.family.contracts import AudioGate, GateToken, ProcessorEntry, ProcessorPermit, entry_hash
from arkacademy.voice.adapters.audio_store import audio_store_for
from arkacademy.voice.application import ports as voice_ports
from arkacademy.voice.application.ports import AudioNotPermitted
from arkacademy.voice.domain.audio import AudioSegment
from tests.fixtures.family.world import AZURE, CHILD, World


def names(cls: type) -> list[str]:
    return [f.name for f in fields(cls)]


def test_the_family_processor_entry_has_the_voice_entrys_fields_in_the_same_order() -> None:
    assert names(ProcessorEntry)[: len(names(voice_ports.ProcessorEntry))] == names(voice_ports.ProcessorEntry)
    assert names(ProcessorEntry) == ["processor", "legal_entity", "region", "endpoints", "purpose", "data_categories"]
    voice_entry = voice_ports.ProcessorEntry("Azure AI Speech", "Microsoft", "koreacentral", ("a",), "p", ("c",))
    assert ProcessorEntry(**asdict(voice_entry)) == ProcessorEntry("Azure AI Speech", "Microsoft", "koreacentral", ("a",), "p", ("c",))


def test_the_family_token_permits_voices_own_entry_objects_until_voice_imports_the_family_class() -> None:
    voice_entry = voice_ports.ProcessorEntry("Azure AI Speech", "Microsoft", "koreacentral", ("a.example",), "p", ("c",))
    family_entry = ProcessorEntry("Azure AI Speech", "Microsoft", "koreacentral", ("a.example",), "p", ("c",))
    assert entry_hash(voice_entry) == family_entry.hash
    token = GateToken(True, frozenset({"core"}), 1, frozenset({family_entry.hash}))
    assert token.permits(voice_entry) is True  # the gateway passes the family token with voice's own entry for now
    moved = voice_ports.ProcessorEntry("Azure AI Speech", "Microsoft", "japaneast", ("a.example",), "p", ("c",))
    assert token.permits(moved) is False


def test_the_family_token_starts_with_the_voice_tokens_fields_and_adds_only_fields_with_defaults() -> None:
    mine, theirs = fields(GateToken), fields(voice_ports.GateToken)
    assert [f.name for f in mine[: len(theirs)]] == [f.name for f in theirs]
    extras = mine[len(theirs):]
    assert [f.name for f in extras] == ["disclosure", "child_id", "tx", "consent_status"]
    assert all(f.default is not MISSING or f.default_factory is not MISSING for f in extras)
    assert GateToken(True, frozenset({"audio"}), 7) == GateToken(consent_granted=True, scopes=frozenset({"audio"}), consent_epoch=7)
    hints = typing.get_type_hints(GateToken)
    assert hints["consent_granted"] is bool and hints["consent_epoch"] is int


def test_a_token_built_the_way_voices_fake_gate_builds_it_works_as_a_permit() -> None:
    token = GateToken(True, frozenset({"core"}), 1)  # voice's FakeGate: GateToken(consent, frozenset(scopes), epoch)
    assert token.consent_granted and token.consent_epoch == 1 and token.permits(AZURE) is False  # nothing accepted yet
    permit: ProcessorPermit = GateToken(True, frozenset({"core"}), 1, frozenset({AZURE.hash}))
    assert permit.permits(AZURE) is True  # one argument, as voice's adapters call it


def test_the_family_gate_serves_voices_audio_store_unchanged() -> None:
    world = World()
    world.granted_child(scopes=frozenset({"core", "audio"}))

    class Objects:
        puts: list = []

        def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
            self.puts.append((key, expires_in_days))

    objects = Objects()
    gate: AudioGate = world.gates.audio_gate(CHILD)
    store = audio_store_for(gate, objects, granted_at_connect=True)  # type: ignore[arg-type]
    store.write(AudioSegment("session-synthetic-1", "conn-synthetic-1", 0, b"\x00\x00", 0.0))
    assert len(objects.puts) == 1 and objects.puts[0][1] == 30


def test_the_audio_store_stops_writing_when_the_guardian_takes_the_scope_away_or_revokes() -> None:
    from arkacademy.family.domain.child_gate import RevokeConsent, UpdateConsent

    world = World()
    world.granted_child(scopes=frozenset({"core", "audio"}))
    puts: list = []

    class Objects:
        def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
            puts.append(key)

    store = audio_store_for(world.gates.audio_gate(CHILD), Objects(), granted_at_connect=True)  # type: ignore[arg-type]
    segment = AudioSegment("session-synthetic-1", "conn-synthetic-1", 0, b"\x00\x00", 0.0)
    store.write(segment)
    world.command(CHILD, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    with pytest.raises(AudioNotPermitted):
        store.write(segment)
    world.command(CHILD, UpdateConsent(frozenset({"core", "audio"}), frozenset(), frozenset()))
    store.write(segment)
    world.command(CHILD, RevokeConsent())
    with pytest.raises(AudioNotPermitted):
        store.write(segment)
    assert len(puts) == 2
