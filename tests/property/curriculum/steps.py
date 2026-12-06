"""Helpers the CUR-I2, CUR-I3 and CUR-P1 property tests share: an inquiry version in review, J of the two aggregates and the check of one
command against the oracle of what it must do (`oracles.expected_step`)."""

from __future__ import annotations

from socratic_ai_tutor.curriculum.domain.content import Authorship
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryContent, InquiryVersion, Status, UnitAuthor, apply
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum import oracles
from tests.property.curriculum.builders import INQUIRY_ID


def persons(content: InquiryContent) -> tuple[UnitAuthor, ...]:
    """The authorship of a content every unit of which a person wrote."""
    return tuple(UnitAuthor(unit.unit_id, Authorship.PERSON) for unit in content.units)


def in_review(content: InquiryContent, approvals, verdicts, version: int = 1) -> InquiryVersion:
    """A version in review, submitted with its current hash, holding the given approvals and verdicts."""
    return InquiryVersion(INQUIRY_ID, version, Status.IN_REVIEW, content, persons(content), submitted_hash=content.hash,
                          approvals=approvals, preapprovals=verdicts)


def j(state: InquiryVersion) -> bool:
    """J of CUR-I2 and CUR-I3 for one version."""
    return oracles.j2(state) and oracles.j3(state)


def check_step(state: InquiryVersion, command) -> InquiryVersion:
    """Apply `command`; the result must be what the oracle says, J must hold and no approval or verdict may be lost (A3). Returns the new version."""
    expected = oracles.expected_step(state, command)
    outcome = apply(state, command)
    if isinstance(expected, str):
        assert isinstance(outcome, Rejection) and outcome.code == expected, (command, outcome, expected)
        return state
    assert not isinstance(outcome, Rejection), (command, outcome)
    new, events = outcome
    assert new == expected, (command, new, expected)
    assert len(events) == 1
    assert j(new), command
    assert state.approvals <= new.approvals and state.preapprovals <= new.preapprovals
    return new
