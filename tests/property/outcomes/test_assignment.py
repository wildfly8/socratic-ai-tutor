"""OUT-I3: the assignment of a set is the locked list's entry for a never-reused sequence number, and never changes (specs/008-outcomes
invariants.md).

pt-init: a register opened under a locked protocol satisfies J. pt-step: from every register that satisfies J (cohorts of any size
with withdrawn and completed learners) and nothing else, every command, valid or not, leaves a register that satisfies J, is accepted
exactly when the spec says, and changes no assignment. pt-trace: random runs from Init with a ghost record of every number handed
out and the arm it was given; rehydration (O4) folds the log back to the same register.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.protocol import ProtocolState
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import (
    at,
    contents,
    locked_state,
    pilot_states,
    register_commands,
    registers_for,
    synthetic_content,
    valid_enroll_commands,
)


def locked_protocols():
    return contents().map(locked_state)


def step(register: E.EnrollmentRegister | None, command, protocol: ProtocolState) -> E.EnrollmentRegister | None:
    outcome = E.decide(register, command, protocol)
    assert (not isinstance(outcome, Rejection)) is oracles.accepts_register(register, command, protocol), (command, outcome)
    if isinstance(outcome, Rejection):
        return register
    new = register
    for event in outcome:
        new = E.evolve(new, event)
    assert new is not None
    arms = protocol.content.randomization
    assert oracles.j3(new, arms) and oracles.milestones_ok(new), (command, new)
    if register is not None:
        # (a) no command changes an assignment, a number, a learner or a participant key
        for before, after in zip(register.enrollments, new.enrollments, strict=False):
            assert (before.seq, before.arm, before.learner_id, before.participant_key) == (after.seq, after.arm, after.learner_id, after.participant_key)
        assert len(new.enrollments) in (len(register.enrollments), len(register.enrollments) + 1)
        if isinstance(command, E.Enroll) and outcome:
            added = new.enrollments[-1]
            assert added.seq == register.next_seq and added.arm == arms[register.next_seq - 1] and new.next_seq == register.next_seq + 1
    return new


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I3", "pt-init")
@given(locked_protocols())
def test_a_new_register_satisfies_j3(protocol: ProtocolState) -> None:
    register = E.fold([E.RegisterOpened("register-synthetic", protocol.locked_hash)])
    assert register is not None and oracles.j3(register, protocol.content.randomization)
    assert register.enrollments == () and register.next_seq == 1 and register.protocol_hash == protocol.locked_hash
    assert E.decide(None, E.OpenRegister("register-synthetic"), protocol) == (E.RegisterOpened("register-synthetic", protocol.locked_hash),)


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I3", "pt-step")
@given(locked_protocols(), st.data())
def test_every_command_preserves_j3(protocol: ProtocolState, data: st.DataObject) -> None:
    register = data.draw(registers_for(protocol))
    assert oracles.j3(register, protocol.content.randomization) and oracles.milestones_ok(register)  # only J states are drawn
    step(register, data.draw(register_commands(register)), protocol)


@pytest.mark.invariant("OUT-I3", "pt-step")
@given(locked_protocols(), st.data(), st.lists(st.data(), min_size=1, max_size=10))
def test_a_burst_of_commands_preserves_j3(protocol: ProtocolState, data: st.DataObject, steps: list) -> None:
    register = data.draw(registers_for(protocol))
    for each in steps:
        register = step(register, each.draw(register_commands(register)), protocol)


@pytest.mark.invariant("OUT-I3", "pt-step")
@given(pilot_states(), st.data())
def test_every_command_on_any_protocol_and_register_preserves_j3_when_there_is_a_register(pilot, data: st.DataObject) -> None:
    protocol, register = pilot
    if register is None:
        return
    new = step(register, data.draw(register_commands(register)), protocol)
    assert new is not None and oracles.j3(new, protocol.content.randomization)


@pytest.mark.invariant("OUT-I3", "pt-step")
@given(locked_protocols(), st.data())
def test_a_withdrawn_learners_number_is_never_given_again(protocol: ProtocolState, data: st.DataObject) -> None:
    """The mutant that counts only the active learners hands out a number twice once somebody has withdrawn."""
    register = data.draw(registers_for(protocol, max_size=6))
    for command in [E.Withdraw(e.learner_id, "owner_decision", at(days=30)) for e in register.enrollments]:
        register = step(register, command, protocol)
    seqs_before = [e.seq for e in register.enrollments]
    new = step(register, data.draw(valid_enroll_commands(register)), protocol)
    seqs_after = [e.seq for e in new.enrollments]
    if len(seqs_after) > len(seqs_before):
        assert seqs_after == [*seqs_before, len(seqs_before) + 1] and len(set(seqs_after)) == len(seqs_after)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class AssignmentTrace(RuleBasedStateMachine):
    """Random runs from Init: enrollments (valid and not), withdrawals, windows and completions. The ghost record, kept outside the
    aggregate, is every (number, arm, learner) handed out when it was handed out."""

    def __init__(self) -> None:
        super().__init__()
        self.protocol = locked_state(synthetic_content(blocks=("ABBA", "BAAB", "AABB", "ABAB", "BBAA", "BABA") * 3, target=24))
        self.register = E.fold([E.RegisterOpened("register-synthetic", self.protocol.locked_hash)])
        self.log: list = [E.RegisterOpened("register-synthetic", self.protocol.locked_hash)]
        self.ghost: list[tuple[int, str, str]] = []

    @rule(data=st.data())
    def a_command(self, data) -> None:
        command = data.draw(register_commands(self.register))
        outcome = E.decide(self.register, command, self.protocol)
        assert (not isinstance(outcome, Rejection)) is oracles.accepts_register(self.register, command, self.protocol)
        if isinstance(outcome, Rejection):
            return
        for event in outcome:
            self.log.append(event)
            self.register = E.evolve(self.register, event)
            if isinstance(event, E.Enrolled):
                self.ghost.append((event.seq, event.arm, event.learner_id))

    @precondition(lambda self: self.register.enrollments)
    @rule(data=st.data())
    def somebody_withdraws(self, data) -> None:
        person = data.draw(st.sampled_from([e.learner_id for e in self.register.enrollments]))
        outcome = E.decide(self.register, E.Withdraw(person, "owner_decision", at(days=30)), self.protocol)
        if not isinstance(outcome, Rejection):
            for event in outcome:
                self.log.append(event)
                self.register = E.evolve(self.register, event)

    @invariant()
    def j3_holds(self) -> None:
        assert oracles.j3(self.register, self.protocol.content.randomization) and oracles.milestones_ok(self.register)

    @invariant()
    def every_number_handed_out_is_still_the_same_learners_with_the_same_arm(self) -> None:
        assert [(e.seq, e.arm, e.learner_id) for e in self.register.enrollments] == self.ghost
        assert [seq for seq, _, _ in self.ghost] == list(range(1, len(self.ghost) + 1))  # consecutive, never reused

    @invariant()
    def each_completed_block_of_four_has_two_of_each_arm(self) -> None:
        arms = [arm for _, arm, _ in self.ghost]
        for start in range(0, len(arms) - len(arms) % 4, 4):
            assert sorted(arms[start:start + 4]) == ["A", "A", "B", "B"]

    @invariant()
    def rehydration_gives_the_same_register(self) -> None:
        assert E.fold(self.log) == self.register


TestAssignmentTrace = AssignmentTrace.TestCase
TestAssignmentTrace.pytestmark = [pytest.mark.invariant("OUT-I3", "pt-trace")]
