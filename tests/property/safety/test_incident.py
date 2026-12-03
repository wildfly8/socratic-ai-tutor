"""SAF-I3: the incident lifecycle (specs/005-safety invariants.md). Property and unit evidence for `SafetyIncident`.

pt-init: a freshly opened incident satisfies J. pt-step: from every incident that satisfies J (every status, any severity,
acknowledged or not) and nothing else, every command, valid or not, leaves an incident that satisfies J, and is accepted exactly
when the spec says it may be. pt-trace: random runs from Init with a ghost log kept outside the aggregate; rehydration (O4)
folds that log back to the same J-state.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.domain.categories import Channel, Severity
from socratic_ai_tutor.safety.domain.incident import (
    Close,
    GuardianNotified,
    IncidentClosed,
    IncidentReviewed,
    IncidentState,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    NotificationFailed,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
    decide,
    evolve,
    fold,
)
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection
from tests.property.safety.oracles import accepts, j3
from tests.property.safety.strategies import (
    NOW,
    REVIEWERS,
    SETTLED,
    _open,
    incident_commands,
    j3_states,
    times,
)


def step(state: IncidentState, command) -> IncidentState:
    outcome = decide(state, command)
    assert isinstance(outcome, Rejection) is not accepts(state, command), (state.status, command, outcome)
    if isinstance(outcome, Rejection):
        return state
    new = state
    for event in outcome:
        new = evolve(new, event)
    assert j3(new), (state.status, command, new.status)
    # (b) severity never decreases before the review, and the review fixes it
    assert new.severity >= state.severity
    if state.status in SETTLED:
        assert new.severity == state.severity
    # (c) an incident is never deleted: a command always leaves one, and keeps what identifies it
    assert (new.incident_id, new.source_event_id, new.child_id) == (state.incident_id, state.source_event_id, state.child_id)
    # nothing the review or the notification recorded is erased
    if state.reviewer is not None:
        assert new.reviewer == state.reviewer and new.reviewed_at == state.reviewed_at
    if state.notified_at is not None:
        assert new.notified_at == state.notified_at
    if state.acknowledged_at is not None:
        assert new.acknowledged_at == state.acknowledged_at
    return new


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I3", "pt-init")
def test_a_new_incident_satisfies_j3() -> None:
    state = evolve(None, decide(None, _open(NOW))[0])
    assert j3(state) and state.status is IncidentStatus.OPEN and state.version == 1
    assert state.reviewer is None and state.notified_at is None and state.notify_failed_at is None and state.closed_at is None


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I3", "pt-step")
@given(j3_states(), incident_commands)
def test_every_command_preserves_j3(state: IncidentState, command) -> None:
    assert j3(state)  # the generator draws only J states
    step(state, command)


@pytest.mark.invariant("SAF-I3", "pt-step")
@given(j3_states(), st.lists(incident_commands, min_size=1, max_size=8))
def test_a_burst_of_commands_preserves_j3(state: IncidentState, burst) -> None:
    for command in burst:
        state = step(state, command)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class IncidentTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost is the log of events `decide` produced, kept outside the aggregate."""

    def __init__(self) -> None:
        super().__init__()
        self.state: IncidentState | None = evolve(None, decide(None, _open(NOW))[0])
        self.log = list(decide(None, _open(NOW)))
        self.severities = [self.state.severity]

    def _do(self, command) -> None:
        outcome = decide(self.state, command)
        if isinstance(outcome, Rejection):
            return
        for event in outcome:
            self.state = evolve(self.state, event)
            self.log.append(event)
        self.severities.append(self.state.severity)

    @rule(channel=st.sampled_from(list(Channel)), at=times)
    def notified(self, channel, at) -> None:
        self._do(MarkNotified(channel, at))

    @rule(at=times)
    def notify_failed(self, at) -> None:
        self._do(MarkNotifyFailed("attempts_exhausted", at))

    @rule(severity=st.sampled_from(list(Severity)), at=times)
    def raise_severity(self, severity, at) -> None:
        self._do(RaiseSeverity(severity, at))

    @rule(reviewer=st.sampled_from([*REVIEWERS, "", None]), at=times)
    def review(self, reviewer, at) -> None:
        self._do(Review(reviewer, "a note", at))

    @rule(at=times)
    def acknowledge(self, at) -> None:
        self._do(RecordAcknowledgement(at))

    @rule(at=times)
    def close(self, at) -> None:
        self._do(Close(at))

    @invariant()
    def j3_holds(self) -> None:
        assert j3(self.state)

    @invariant()
    def rehydration_gives_the_same_j_state(self) -> None:  # O4: replaying the log that `decide` produced
        replayed = fold(self.log)
        assert replayed == self.state and j3(replayed)

    @invariant()
    def a_closed_incident_was_notified_then_reviewed_by_a_named_reviewer_then_closed(self) -> None:
        if self.state.status is IncidentStatus.CLOSED:
            kinds = [type(e) for e in self.log]
            told = [i for i, k in enumerate(kinds) if k in (GuardianNotified, NotificationFailed)]
            reviewed = [i for i, k in enumerate(kinds) if k is IncidentReviewed]
            closed = [i for i, k in enumerate(kinds) if k is IncidentClosed]
            assert told and len(reviewed) == 1 and len(closed) == 1 and told[0] < reviewed[0] < closed[0]
            assert is_valid_id(self.log[reviewed[0]].reviewer)

    @invariant()
    def severity_never_decreased(self) -> None:
        assert self.severities == sorted(self.severities)


TestIncidentTrace = IncidentTrace.TestCase
TestIncidentTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                             suppress_health_check=list(HealthCheck))  # a trace is a long run: fewer examples than a step
TestIncidentTrace.pytestmark = [pytest.mark.invariant("SAF-I3", "pt-trace")]


# --- unit: the named edge cases -----------------------------------------------------------------------------------------


def opened_state() -> IncidentState:
    return evolve(None, decide(None, _open(NOW))[0])


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_failed_notification_still_reaches_review_and_closing() -> None:
    state = opened_state()
    for command in (MarkNotifyFailed("attempts_exhausted", NOW), Review("reviewer-1", "no contact could be made", NOW),
                    Close(NOW + timedelta(hours=1))):
        state = step(state, command)
    assert state.status is IncidentStatus.CLOSED and state.notify_failed_at is not None and state.notified_at is None


@pytest.mark.invariant("SAF-I3", "unit")
def test_closing_an_unreviewed_incident_is_refused_whatever_its_notification_status() -> None:
    for first in ((), (MarkNotified(Channel.SMS, NOW),), (MarkNotifyFailed("attempts_exhausted", NOW),)):
        state = opened_state()
        for command in first:
            state = step(state, command)
        assert decide(state, Close(NOW)) == Rejection("not_reviewed", "an incident closes only after review")


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_review_without_a_reviewer_and_a_lowered_severity_are_refused() -> None:
    state = step(opened_state(), MarkNotified(Channel.SMS, NOW))
    assert isinstance(decide(state, Review("", "n", NOW)), Rejection) and isinstance(decide(state, Review(None, "n", NOW)), Rejection)  # type: ignore[arg-type]
    high = opened_state()  # abuse: high
    assert isinstance(decide(high, RaiseSeverity(Severity.LOW, NOW)), Rejection)
