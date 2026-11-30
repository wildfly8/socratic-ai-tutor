"""`006-voice` takes its processor and gate types from `004-family` (specs/004-family contracts/gate-port.md, "Replacing the stand-ins";
INTEGRATION 1, 2026-11-29). Until then `application/ports.py` carried stand-ins for `ProcessorEntry`, `ProcessorPermit`, `GateToken`
and `AudioGate`; what is pinned here is that they are gone, that the names are the family's own classes, that voice's typed failures
stay voice's (one family of failures that the gateway handles alike), and that the family's token is built the way the test gate of
voice builds it."""

from __future__ import annotations

import dataclasses

import pytest

from arkacademy.family.contracts import AudioGate, GateToken, ProcessorEntry, ProcessorPermit
from arkacademy.family.contracts import ProcessorNotPermitted as FamilyNotPermitted
from arkacademy.voice.adapters import audio_store, azure_speech
from arkacademy.voice.application import ports as voice_ports
from arkacademy.voice.application.ports import AudioNotPermitted, GateUnavailable, ProcessorNotPermitted, SpeechError
from tests.fixtures.family.world import AZURE


def test_the_names_that_voice_used_to_stand_in_for_are_the_family_classes() -> None:
    assert voice_ports.GateToken is GateToken and voice_ports.ProcessorEntry is ProcessorEntry
    assert voice_ports.AudioGate is AudioGate
    assert audio_store.AudioGate is AudioGate and azure_speech.ProcessorEntry is ProcessorEntry
    for cls in (GateToken, ProcessorEntry):
        assert cls.__module__.startswith("arkacademy.family.contracts"), "a class that is not the family's carries the name"
        assert dataclasses.is_dataclass(cls)


def test_the_permit_a_vendor_adapter_is_given_is_the_family_protocol_and_the_gate_token_satisfies_it() -> None:
    permit: ProcessorPermit = GateToken(True, frozenset({"core"}), 1, frozenset({AZURE.hash}))
    assert permit.permits(AZURE) is True  # one argument, as the protocol declares it; the purpose defaults to a lesson
    assert GateToken(True, frozenset({"core"}), 1).permits(AZURE) is False  # a bare token built as voice's test gate does: nothing accepted


def test_a_token_built_the_way_voices_test_gate_builds_it_is_a_token_that_has_nothing_to_expire() -> None:
    token = GateToken(True, frozenset({"audio"}), 7)  # `FakeGate.transaction` of `tests/fakes_voice.py`: consent, scopes, epoch
    assert (token.consent_granted, token.scopes, token.consent_epoch) == (True, frozenset({"audio"}), 7)
    assert token.bound is False and token.current is True and token.child_id is None


def test_voices_failures_are_its_own_and_the_refusals_of_the_gate_and_of_the_consent_are_speech_errors() -> None:
    assert issubclass(ProcessorNotPermitted, SpeechError) and issubclass(GateUnavailable, SpeechError)
    assert not issubclass(ProcessorNotPermitted, FamilyNotPermitted) and not issubclass(FamilyNotPermitted, SpeechError)
    assert ProcessorNotPermitted.__module__ == "arkacademy.voice.application.ports" == GateUnavailable.__module__
    assert issubclass(AudioNotPermitted, Exception) and not issubclass(AudioNotPermitted, SpeechError)  # the audio store's own refusal


@pytest.mark.parametrize("name", ["ProcessorEntry", "ProcessorPermit", "GateToken", "AudioGate"])
def test_no_stand_in_class_is_defined_in_the_voice_ports(name: str) -> None:
    owner = getattr(voice_ports, name)
    assert owner.__module__.startswith("arkacademy.family.contracts"), f"{name} is defined in voice again"
