"""The family contract against what `006-voice` takes from it (voice `application/ports.py`).

Until INTEGRATION 1 (2026-11-29) voice carried stand-ins for `GateToken`, `ProcessorEntry`, `ProcessorPermit` and `AudioGate`, and these
tests pinned that they kept the family's names and fields, in order, so that voice could switch to the family types by changing imports
only. Voice now imports the family's own types (the table of `specs/004-family/contracts/gate-port.md`): what is pinned here is that, that
the family token keeps the three leading fields that voice's test gate builds it with (consent, scopes, epoch: every other field has a
default), and that the family gate serves voice's audio store. What voice owes the family beyond this is tested in
`tests/contract/voice/test_family_types.py`, `tests/integration/voice/` and `tests/integration/cross/`.
"""

from __future__ import annotations

import typing
from dataclasses import MISSING, fields

import pytest

from socratic_ai_tutor.family.contracts import AudioGate, GateToken, ProcessorEntry, ProcessorPermit
from socratic_ai_tutor.voice.adapters.audio_store import audio_store_for
from socratic_ai_tutor.voice.application import ports as voice_ports
from socratic_ai_tutor.voice.application.ports import AudioNotPermitted
from socratic_ai_tutor.voice.domain.audio import AudioSegment
from tests.fixtures.family.world import LEARNER, SPEECH, World


def test_voices_ports_are_the_family_types_and_no_longer_stand_ins() -> None:
    assert voice_ports.GateToken is GateToken and voice_ports.ProcessorEntry is ProcessorEntry
    assert voice_ports.AudioGate is AudioGate and voice_ports.ProcessorPermit is ProcessorPermit


def test_the_family_token_keeps_the_three_fields_voices_test_gate_builds_it_with_and_gives_every_other_field_a_default() -> None:
    declared = fields(GateToken)
    assert [f.name for f in declared[:3]] == ["consent_granted", "scopes", "consent_epoch"]
    extras = declared[3:]
    assert [f.name for f in extras] == ["disclosure", "learner_id", "tx", "consent_status", "band"]  # `band`: FAM-2026-12-03 b, after the others
    assert all(f.default is not MISSING or f.default_factory is not MISSING for f in extras)
    assert GateToken(True, frozenset({"audio"}), 7) == GateToken(consent_granted=True, scopes=frozenset({"audio"}), consent_epoch=7)
    hints = typing.get_type_hints(GateToken)
    assert hints["consent_granted"] is bool and hints["consent_epoch"] is int


def test_a_token_built_the_way_voices_fake_gate_builds_it_works_as_a_permit() -> None:
    token = GateToken(True, frozenset({"core"}), 1)  # voice's FakeGate: GateToken(consent, frozenset(scopes), epoch)
    assert token.consent_granted and token.consent_epoch == 1 and token.permits(SPEECH) is False  # nothing accepted yet
    permit: ProcessorPermit = GateToken(True, frozenset({"core"}), 1, frozenset({SPEECH.hash}))
    assert permit.permits(SPEECH) is True  # one argument, as voice's adapters call it


def test_the_family_gate_serves_voices_audio_store_unchanged() -> None:
    world = World()
    world.granted_learner(scopes=frozenset({"core", "audio"}))

    class Objects:
        def __init__(self) -> None:
            self.puts: list = []

        def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
            self.puts.append((key, expires_in_days))

    objects = Objects()
    gate: AudioGate = world.gates.audio_gate(LEARNER)
    store = audio_store_for(gate, objects, granted_at_connect=True)  # type: ignore[arg-type]
    store.write(AudioSegment("session-synthetic-1", "conn-synthetic-1", 0, b"\x00\x00", 0.0))
    assert len(objects.puts) == 1 and objects.puts[0][1] == 30


def test_the_audio_store_stops_writing_when_the_guardian_takes_the_scope_away_or_revokes() -> None:
    from socratic_ai_tutor.family.domain.learner_gate import RevokeConsent, UpdateConsent

    world = World()
    world.granted_learner(scopes=frozenset({"core", "audio"}))
    puts: list = []

    class Objects:
        def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
            puts.append(key)

    store = audio_store_for(world.gates.audio_gate(LEARNER), Objects(), granted_at_connect=True)  # type: ignore[arg-type]
    segment = AudioSegment("session-synthetic-1", "conn-synthetic-1", 0, b"\x00\x00", 0.0)
    store.write(segment)
    world.command(LEARNER, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    with pytest.raises(AudioNotPermitted):
        store.write(segment)
    world.command(LEARNER, UpdateConsent(frozenset({"core", "audio"}), frozenset(), frozenset()))
    store.write(segment)
    world.command(LEARNER, RevokeConsent())
    with pytest.raises(AudioNotPermitted):
        store.write(segment)
    assert len(puts) == 2
