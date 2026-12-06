"""The services implement the Protocols that other contexts import: same members, same parameters (names and order)."""

from __future__ import annotations

import inspect
import typing

import pytest

from socratic_ai_tutor.family.application.entitlement import EntitlementService
from socratic_ai_tutor.family.application.gate_service import BoundGate, GateService
from socratic_ai_tutor.family.application.household_service import HouseholdService
from socratic_ai_tutor.family.contracts import (
    AudioGate,
    EntitlementQuery,
    LearnerGate,
    LearnerProfiles,
    NoticeContacts,
    ScopeIssuer,
)


def parameters(function) -> list[str]:
    return [name for name in inspect.signature(function).parameters if name != "self"]


@pytest.mark.parametrize(
    ("protocol", "implementation"),
    [(LearnerGate, GateService), (AudioGate, BoundGate), (ScopeIssuer, HouseholdService), (NoticeContacts, HouseholdService),
     (LearnerProfiles, HouseholdService),
     (EntitlementQuery, EntitlementService)],
)
def test_the_implementation_has_every_member_of_the_protocol_with_the_same_parameters(protocol, implementation) -> None:
    members = sorted(typing.get_protocol_members(protocol))
    assert members, "an empty protocol proves nothing"
    for name in members:
        assert hasattr(implementation, name), f"{implementation.__name__} lacks {name}"
        assert parameters(getattr(implementation, name)) == parameters(getattr(protocol, name)), name


def test_the_gate_protocol_is_the_one_001_tutoring_calls() -> None:
    assert typing.get_protocol_members(LearnerGate) == {"acquire_for_start", "check_for_commit", "set_safety_block", "release", "token"}
    # `check_for_commit` takes the consent epoch the lesson started under, which `001`'s ports.md does not list yet (FAM-I1 (d), FAM-P1)
    assert parameters(LearnerGate.check_for_commit) == ["tx", "learner_id", "session_id", "consent_epoch_at_start"]
