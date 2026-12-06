"""OUT-I1: after the lock the protocol never changes, and enrollment needs the lock (specs/008-outcomes invariants.md).

pt-init: a drafted protocol satisfies J. pt-step: from every protocol that satisfies J (a draft, a locked or a closed protocol, with
amendments, with or without a register of enrolled learners) and nothing else, every command, valid or not, leaves a state that
satisfies J, and is accepted exactly when the spec says it may be. pt-trace: random runs from Init with a ghost record of the hash at
the lock; rehydration (O4) folds the log back to the same state.
"""

from __future__ import annotations

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import (
    at,
    contents,
    enroll_commands,
    owner,
    pilot_states,
    protocol_commands,
    protocol_states,
    registers_for,
    synthetic_content,
)


def apply(state: P.ProtocolState | None, command):
    outcome = P.decide(state, command)
    if isinstance(outcome, Rejection):
        return state, outcome
    new = state
    for event in outcome:
        new = P.evolve(new, event)
    return new, outcome


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I1", "pt-init")
@given(contents(lockable=False) | contents())
def test_a_drafted_protocol_satisfies_j1(content: P.ProtocolContent) -> None:
    state, outcome = apply(None, P.Draft("pilot-synthetic", content))
    assert state is not None and oracles.j1(state) and state.status is P.Status.DRAFT and state.content == content
    assert state.locked_hash is None and state.amendments == () and state.version == 1
    assert outcome == (P.ProtocolDrafted("pilot-synthetic", content),)


@pytest.mark.invariant("OUT-I1", "pt-init")
def test_the_draft_of_the_pilot_protocol_md_is_a_draft_that_cannot_be_locked() -> None:
    """The real protocol content stays a draft that the code treats as unlocked: unratified thresholds, no claims, no list, no price."""
    state, _ = apply(None, P.Draft("pilot-2027", draft_content()))
    assert state is not None and state.status is P.Status.DRAFT and oracles.j1(state)
    assert not oracles.lockable(state.content)
    outcome = P.decide(state, P.Lock(owner(OwnerAction.LOCK_PROTOCOL), at()))
    assert isinstance(outcome, Rejection) and outcome.code == "content_incomplete"


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


def check_protocol_step(old: P.ProtocolState, command, register: E.EnrollmentRegister | None = None) -> P.ProtocolState:
    new, outcome = apply(old, command)
    assert new is not None
    accepted = not isinstance(outcome, Rejection)
    assert accepted is oracles.accepts_protocol(old, command), (old.status, command, outcome)
    assert oracles.j1(new, register), (old.status, command, new.status)  # J holds, whatever the command was
    if old.status is not P.Status.DRAFT:  # (b) a locked or closed protocol never returns to a draft
        assert new.status is not P.Status.DRAFT
        assert new.content == old.content and new.locked_hash == old.locked_hash and new.locked_ref == old.locked_ref  # (a)
        assert new.amendments[:len(old.amendments)] == old.amendments  # (c) append-only
        assert all(a.affects_primary is False for a in new.amendments)
    return new


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(pilot_states(), protocol_commands())
def test_every_command_preserves_j1(pilot, command) -> None:
    protocol, register = pilot
    assert oracles.j1(protocol, register)  # the generator draws only J states
    check_protocol_step(protocol, command, register)


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(pilot_states(), st.lists(protocol_commands(), min_size=1, max_size=8))
def test_a_burst_of_commands_preserves_j1(pilot, burst) -> None:
    protocol, register = pilot
    for command in burst:
        protocol = check_protocol_step(protocol, command, register)


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(protocol_states(statuses=(P.Status.LOCKED, P.Status.CLOSED)), contents())
def test_no_edit_after_the_lock_whatever_it_changes(protocol: P.ProtocolState, content: P.ProtocolContent) -> None:
    """The mutant that lets thresholds be edited after the lock changes the content and so its hash."""
    outcome = P.decide(protocol, P.Edit(content))
    assert isinstance(outcome, Rejection) and outcome.code == "protocol_locked"


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(pilot_states(), st.data())
def test_every_enrollment_preserves_j1_and_needs_a_locked_protocol(pilot, data: st.DataObject) -> None:
    """(d): no enrollment exists while the protocol is a draft; and the guard of `Enroll` is exactly the spec's list."""
    protocol, register = pilot
    if register is None:
        if protocol.status is P.Status.DRAFT:  # an empty register may exist under a draft: no enrollment does
            register = None
        people = ()
    else:
        people = tuple(e.learner_id for e in register.enrollments)
    command = data.draw(enroll_commands(people))
    outcome = E.decide(register, command, protocol)
    assert (not isinstance(outcome, Rejection)) is oracles.accepts_enroll(register, command, protocol), (protocol.status, command, outcome)
    if not isinstance(outcome, Rejection):
        new = register
        for event in outcome:
            new = E.evolve(new, event)
        assert oracles.j1(protocol, new)
        assert protocol.status is P.Status.LOCKED  # an enrollment exists only under a locked protocol


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(protocol_states(statuses=(P.Status.CLOSED,)), st.data())
def test_a_closed_protocol_enrolls_nobody(protocol: P.ProtocolState, data: st.DataObject) -> None:
    register = data.draw(registers_for(protocol))
    command = data.draw(enroll_commands(tuple(e.learner_id for e in register.enrollments)))
    outcome = E.decide(register, command, protocol)
    assert isinstance(outcome, Rejection)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class ProtocolTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost record, kept outside the aggregate: the hash of the content the instant the lock happened,
    and the logs that `decide` produced, which `fold` must read back to the same states (O4)."""

    def __init__(self) -> None:
        super().__init__()
        self.state: P.ProtocolState | None = None
        self.register: E.EnrollmentRegister | None = None
        self.log: list = []
        self.register_log: list = []
        self.ghost_hash: str | None = None
        self.ghost_content: P.ProtocolContent | None = None
        self.ghost_left_draft = False
        self.ghost_amendments = 0

    def _protocol(self, command) -> None:
        outcome = P.decide(self.state, command)
        if isinstance(outcome, Rejection):
            return
        for event in outcome:
            self.log.append(event)
            self.state = P.evolve(self.state, event)
            if isinstance(event, P.ProtocolLocked) and self.ghost_hash is None:
                self.ghost_hash = oracles.oracle_hash(self.state.content)
                self.ghost_content = self.state.content
            if isinstance(event, P.ProtocolAmended):
                self.ghost_amendments += 1
        if self.state is not None and self.state.status is not P.Status.DRAFT:
            self.ghost_left_draft = True

    @precondition(lambda self: self.state is None)
    @rule(content=contents(lockable=False) | contents())
    def draft(self, content) -> None:
        self._protocol(P.Draft("pilot-synthetic", content))

    @precondition(lambda self: self.state is not None)
    @rule(content=contents(lockable=False) | contents())
    def edit(self, content) -> None:
        self._protocol(P.Edit(content))

    @precondition(lambda self: self.state is not None)
    @rule()
    def lock(self) -> None:
        self._protocol(P.Lock(owner(OwnerAction.LOCK_PROTOCOL), at()))

    @precondition(lambda self: self.state is not None)
    @rule(owner_word=st.sampled_from([None, "wrong"]))
    def lock_without_the_owners_word(self, owner_word) -> None:
        self._protocol(P.Lock(None if owner_word is None else owner(OwnerAction.ENROLL), at()))

    @precondition(lambda self: self.state is not None)
    @rule(affects=st.booleans())
    def amend(self, affects: bool) -> None:
        self._protocol(P.Amend(date(2027, 1, 20), "a holiday moved a day", affects_primary=affects))

    @precondition(lambda self: self.state is not None)
    @rule()
    def close(self) -> None:
        self._protocol(P.Close(at(40)))

    @precondition(lambda self: self.state is not None)
    @rule()
    def open_register(self) -> None:
        outcome = E.decide(self.register, E.OpenRegister("register-synthetic"), self.state)
        if not isinstance(outcome, Rejection):
            for event in outcome:
                self.register_log.append(event)
                self.register = E.evolve(self.register, event)

    @precondition(lambda self: self.register is not None)
    @rule(data=st.data())
    def enroll(self, data) -> None:
        command = data.draw(enroll_commands(tuple(e.learner_id for e in self.register.enrollments)))
        outcome = E.decide(self.register, command, self.state)
        assert (not isinstance(outcome, Rejection)) is oracles.accepts_enroll(self.register, command, self.state)
        if not isinstance(outcome, Rejection):
            for event in outcome:
                self.register_log.append(event)
                self.register = E.evolve(self.register, event)

    @invariant()
    def j1_holds(self) -> None:
        if self.state is not None:
            assert oracles.j1(self.state, self.register)

    @invariant()
    def the_hash_at_the_lock_is_the_hash_forever(self) -> None:
        if self.ghost_hash is not None:
            assert self.state.locked_hash == self.ghost_hash == oracles.oracle_hash(self.state.content)
            assert self.state.content == self.ghost_content

    @invariant()
    def a_protocol_that_left_the_draft_never_returns(self) -> None:
        if self.ghost_left_draft:
            assert self.state.status is not P.Status.DRAFT

    @invariant()
    def every_amendment_is_kept_and_none_touches_the_primary_decision(self) -> None:
        if self.state is not None:
            assert len(self.state.amendments) == self.ghost_amendments
            assert all(a.affects_primary is False for a in self.state.amendments)

    @invariant()
    def rehydration_gives_the_same_states(self) -> None:
        """O4: the logs that `decide` produced fold to the states they came from."""
        assert P.fold(self.log) == self.state
        assert E.fold(self.register_log) == self.register


TestProtocolTrace = ProtocolTrace.TestCase
TestProtocolTrace.pytestmark = [pytest.mark.invariant("OUT-I1", "pt-trace")]


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(contents(lockable=False))
def test_content_that_cannot_be_locked_is_refused_with_its_reasons(content: P.ProtocolContent) -> None:
    state, _ = apply(None, P.Draft("pilot-synthetic", content))
    outcome = P.decide(state, P.Lock(owner(OwnerAction.LOCK_PROTOCOL), at()))
    assert isinstance(outcome, Rejection) and outcome.code == "content_incomplete" and outcome.detail
    assert not oracles.lockable(content)


@pytest.mark.invariant("OUT-I1", "pt-step")
@given(contents())
def test_lockable_content_locks_to_the_hash_of_its_content(content: P.ProtocolContent) -> None:
    state, _ = apply(None, P.Draft("pilot-synthetic", synthetic_content(size=1)))
    state, _ = apply(state, P.Edit(content))
    locked, outcome = apply(state, P.Lock(owner(OwnerAction.LOCK_PROTOCOL, "owner-msg-9"), at()))
    assert locked.status is P.Status.LOCKED and locked.locked_hash == oracles.oracle_hash(content) and locked.locked_ref == "owner-msg-9"
    assert outcome == (P.ProtocolLocked(oracles.oracle_hash(content), "owner-msg-9", at()),)
