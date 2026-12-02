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

from arkacademy.safety.domain.categories import GUARDIAN_CHANNELS, Channel, EscalationCategory, Severity
from arkacademy.safety.domain.incident import (
    Close,
    GuardianNotified,
    IncidentClosed,
    IncidentReviewed,
    IncidentState,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    MarkTeacherAlerted,
    MarkTeacherAlertFailed,
    NotificationFailed,
    Open,
    OpenClass,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
    TeacherAlertFailed,
    TeacherAlerted,
    decide,
    evolve,
    fold,
)
from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Rejection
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
    assert (new.class_id, new.room_id) == (state.class_id, state.room_id)  # a class-level incident never gains a child
    # the teacher alert's outcome, once recorded, is never erased or replaced (SAF-2026-12-02)
    if state.teacher_alerted_at is not None or state.teacher_failed_at is not None:
        assert (new.teacher_alerted_at, new.teacher_failed_at, new.teacher_failure) == (
            state.teacher_alerted_at, state.teacher_failed_at, state.teacher_failure)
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


@pytest.mark.invariant("SAF-I3", "pt-init")
def test_a_new_class_incident_satisfies_j3_of_its_kind() -> None:  # SAF-2026-12-02
    for opening in (_attributed_opening(), _class_opening()):
        state = evolve(None, decide(None, opening)[0])
        assert j3(state) and state.status is IncidentStatus.OPEN and state.version == 1 and state.class_id is not None
        assert state.teacher_alerted_at is None and state.teacher_failed_at is None and state.reviewer is None
    assert evolve(None, decide(None, _class_opening())[0]).child_id is None  # the class-level incident has no child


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


def _lesson_opening():
    return _open(NOW)


def _attributed_opening():
    return Open("inc-3", "evt-3", "child-3", "class-3", "v-3", EscalationCategory.ABUSE, "ko", NOW, class_id="class-3", room_id="main")


def _class_opening():
    return OpenClass("inc-4", "evt-4", "class-4", "b1", "v-4", EscalationCategory.DISTRESS, None, NOW)


class IncidentTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost is the log of events `decide` produced, kept outside the aggregate. The three kinds of incident
    (a lesson's, an attributed class incident and a class-level one) run the same rules: a command that does not fit the kind is refused."""

    opening = staticmethod(_lesson_opening)

    def __init__(self) -> None:
        super().__init__()
        self.state: IncidentState | None = evolve(None, decide(None, self.opening())[0])
        self.log = list(decide(None, self.opening()))
        self.severities = [self.state.severity]

    def _do(self, command) -> None:
        outcome = decide(self.state, command)
        assert isinstance(outcome, Rejection) is not accepts(self.state, command)
        if isinstance(outcome, Rejection):
            return
        for event in outcome:
            self.state = evolve(self.state, event)
            self.log.append(event)
        self.severities.append(self.state.severity)

    @rule(channel=st.sampled_from(GUARDIAN_CHANNELS), at=times)
    def notified(self, channel, at) -> None:
        self._do(MarkNotified(channel, at))

    @rule(at=times)
    def notify_failed(self, at) -> None:
        self._do(MarkNotifyFailed("attempts_exhausted", at))

    @rule(at=times)
    def teacher_alerted(self, at) -> None:
        self._do(MarkTeacherAlerted(at))

    @rule(at=times)
    def teacher_alert_failed(self, at) -> None:
        self._do(MarkTeacherAlertFailed("attempts_exhausted", at))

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
    def a_closed_incident_was_told_then_reviewed_by_a_named_reviewer_then_closed(self) -> None:
        if self.state.status is IncidentStatus.CLOSED:
            kinds = [type(e) for e in self.log]
            guardian = [i for i, k in enumerate(kinds) if k in (GuardianNotified, NotificationFailed)]
            teacher = [i for i, k in enumerate(kinds) if k in (TeacherAlerted, TeacherAlertFailed)]
            reviewed = [i for i, k in enumerate(kinds) if k is IncidentReviewed]
            closed = [i for i, k in enumerate(kinds) if k is IncidentClosed]
            assert len(reviewed) == 1 and len(closed) == 1 and reviewed[0] < closed[0]
            assert (len(guardian) == 1 and guardian[0] < reviewed[0]) is (self.state.child_id is not None)  # a child owes a notice
            assert (len(teacher) == 1 and teacher[0] < reviewed[0]) is (self.state.class_id is not None)  # a class owes a teacher alert
            assert is_valid_id(self.log[reviewed[0]].reviewer)

    @invariant()
    def severity_never_decreased(self) -> None:
        assert self.severities == sorted(self.severities)


class AttributedIncidentTrace(IncidentTrace):
    opening = staticmethod(_attributed_opening)


class ClassIncidentTrace(IncidentTrace):
    opening = staticmethod(_class_opening)


TestIncidentTrace = IncidentTrace.TestCase
TestIncidentTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                             suppress_health_check=list(HealthCheck))  # a trace is a long run: fewer examples than a step
TestIncidentTrace.pytestmark = [pytest.mark.invariant("SAF-I3", "pt-trace")]
for _machine in (AttributedIncidentTrace, ClassIncidentTrace):
    _case = _machine.TestCase
    _case.settings = TestIncidentTrace.settings
    _case.pytestmark = [pytest.mark.invariant("SAF-I3", "pt-trace")]
TestAttributedIncidentTrace, TestClassIncidentTrace = AttributedIncidentTrace.TestCase, ClassIncidentTrace.TestCase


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
