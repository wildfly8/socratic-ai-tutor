"""The services implement the Protocols that other contexts import: same members, same parameters (names and order)."""

from __future__ import annotations

import inspect
import typing

import pytest

from arkacademy.family.application.entitlement import EntitlementService
from arkacademy.family.application.gate_service import BoundGate, BoundHolders, GateService
from arkacademy.family.application.household_service import HouseholdService
from arkacademy.family.contracts import (
    AudioGate,
    ChildGate,
    ClassRosterGate,
    EntitlementQuery,
    GuardianContacts,
    MultiAudioGate,
    MultiChildGate,
    ScopeIssuer,
)


def parameters(function) -> list[str]:
    return [name for name in inspect.signature(function).parameters if name != "self"]


@pytest.mark.parametrize(
    ("protocol", "implementation"),
    [(ChildGate, GateService), (AudioGate, BoundGate), (ScopeIssuer, HouseholdService), (GuardianContacts, HouseholdService),
     (EntitlementQuery, EntitlementService), (MultiChildGate, GateService), (ClassRosterGate, GateService),
     (MultiAudioGate, BoundHolders)],
)
def test_the_implementation_has_every_member_of_the_protocol_with_the_same_parameters(protocol, implementation) -> None:
    members = sorted(typing.get_protocol_members(protocol))
    assert members, "an empty protocol proves nothing"
    for name in members:
        assert hasattr(implementation, name), f"{implementation.__name__} lacks {name}"
        assert parameters(getattr(implementation, name)) == parameters(getattr(protocol, name)), name


def test_the_gate_protocol_is_the_one_001_tutoring_calls() -> None:
    assert typing.get_protocol_members(ChildGate) == {"acquire_for_start", "check_for_commit", "set_safety_block", "release", "token",
                                                      "acquire_class_lease", "check_for_class"}
    # `check_for_commit` takes the consent epoch the lesson started under, which `001`'s ports.md does not list yet (FAM-I1 (d), FAM-P1)
    assert parameters(ChildGate.check_for_commit) == ["tx", "child_id", "session_id", "consent_epoch_at_start"]


def test_the_class_audio_gate_has_the_shape_that_006_voice_declares() -> None:
    from arkacademy.family.application.gate_service import ClassAudioGateService
    from arkacademy.voice.application.room_ports import ClassAudioGate

    assert parameters(ClassAudioGateService.transaction) == parameters(ClassAudioGate.transaction) == ["child_ids"]
