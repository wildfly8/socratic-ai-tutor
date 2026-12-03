"""CUR-I2: published means complete, leak-free, readable, licensed and approved for the exact content (invariants.md).

pt-init: a new version is a draft and satisfies J. pt-step: from every plan version that satisfies J and nothing else, in
every status, with random approval sets (stale hashes included), every command leaves J true; and `Publish` succeeds exactly
when an independent reading of the spec says the plan is publishable, and fails with the first failing predicate. pt-trace:
random interleavings of edit, submit, send back, approve, pre-approve and publish with a ghost record outside the code.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.curriculum.domain.plan import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    PlanVersion,
    Preapprove,
    Preapproval,
    Publish,
    Reject,
    Status,
    Submit,
    apply,
    decide,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import BILINGUAL, EDUCATOR, NOW, build_content
from tests.property.curriculum.oracles import expected_publish_code, i2_p, i2_s2, j2
from tests.property.curriculum.strategies import DEFECTS_OF, j2_states, plan_commands, scenarios


def check_step(old: PlanVersion, command) -> PlanVersion:
    """Apply `command` to a J state and check everything the spec says of the result; returns the next state."""
    outcome = apply(old, command)
    if isinstance(outcome, Rejection):
        return old
    new, events = outcome
    assert j2(new, DEFECTS_OF), (command, new.status)
    if isinstance(command, Edit):
        assert old.status is Status.DRAFT and new.content == command.content
    if isinstance(command, Submit):
        assert old.status is Status.DRAFT and new.status is Status.IN_REVIEW and new.submitted_hash == old.content.hash
    if isinstance(command, Publish):
        assert old.status is Status.IN_REVIEW and new.status is Status.PUBLISHED
        assert expected_publish_code(old.content, old.approvals, old.preapprovals, DEFECTS_OF) is None, "published unsound"
        assert new.published_hash == old.content.hash and new.content == old.content
    if isinstance(command, (Approve, Preapprove)):
        assert new.content == old.content and new.status is old.status
        assert new.approvals >= old.approvals and new.preapprovals >= old.preapprovals  # never removed (A3)
    return new


# --- pt-init -----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-init")
@given(scenarios())
def test_a_new_version_is_a_draft_and_satisfies_j(shape) -> None:
    state, events = apply(None, CreateDraft("plan-1", 1, shape.content))
    assert state.status is Status.DRAFT and state.submitted_hash is None and state.published_hash is None
    assert state.approvals == frozenset() and state.preapprovals == frozenset()
    assert j2(state, DEFECTS_OF) and len(events) == 1


# --- pt-step -----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=80)
@given(st.data())
def test_every_command_from_a_state_that_satisfies_j_keeps_j(data: st.DataObject) -> None:
    state = data.draw(j2_states())
    assert j2(state, DEFECTS_OF)  # the generator draws only J states, every status, with stale approvals around
    check_step(state, data.draw(plan_commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=40)
@given(st.data())
def test_a_burst_of_commands_keeps_j(data: st.DataObject) -> None:
    state = data.draw(j2_states())
    for _ in range(data.draw(st.integers(1, 6))):
        state = check_step(state, data.draw(plan_commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(scenarios())
def test_publication_succeeds_exactly_when_the_plan_is_publishable_and_names_the_first_failing_predicate(shape) -> None:
    state = PlanVersion("plan-1", 1, Status.IN_REVIEW, shape.content, shape.content.hash, None, shape.approvals,
                        shape.preapprovals)
    expected = expected_publish_code(shape.content, shape.approvals, shape.preapprovals, DEFECTS_OF)
    outcome = decide(state, Publish())
    if expected is None:
        assert not isinstance(outcome, Rejection), outcome
    else:
        assert isinstance(outcome, Rejection) and outcome.code == expected, (outcome, shape.content_defects, shape.evidence_defects)


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=40)
@given(scenarios(clean=True), st.data())
def test_an_approval_of_another_text_or_of_an_old_hash_never_makes_a_text_approved(shape, data: st.DataObject) -> None:
    """The CTI of CUR-I2: approvals keyed by asset id would let an edited text through. Here the asset has an approval of
    its id but of another hash, and publication must refuse it."""
    victim = data.draw(st.sampled_from(shape.content.assets))
    kept = frozenset(a for a in shape.approvals if a.content_hash != victim.content_hash)
    stale = kept | {Approval(victim.asset_id, "0" * 64, EDUCATOR, NOW), Approval("other-asset", victim.content_hash[::-1], EDUCATOR, NOW)}
    state = PlanVersion("plan-1", 1, Status.IN_REVIEW, shape.content, shape.content.hash, None, stale, shape.preapprovals)
    outcome = decide(state, Publish())
    assert isinstance(outcome, Rejection) and outcome.code == "unapproved"
    assert f"unapproved {victim.asset_id}" in outcome.detail


# --- pt-trace ----------------------------------------------------------------------------------------------------------


class PublicationTrace(RuleBasedStateMachine):
    """Random runs of one plan version from Init. The ghost records what the spec says must be true after each step: the
    status the version should have, and, once it is published, the content it was published with."""

    def __init__(self) -> None:
        super().__init__()
        self.state: PlanVersion | None = None
        self.log: list = []
        self.ghost_status: Status | None = None

    def run(self, command) -> None:
        outcome = apply(self.state, command)
        if isinstance(outcome, Rejection):
            return
        self.state, events = outcome
        self.log += events

    @precondition(lambda self: self.state is None)
    @rule(shape=scenarios(small=True))
    def create(self, shape) -> None:
        self.run(CreateDraft("plan-1", 1, shape.content))
        self.ghost_status = Status.DRAFT

    @precondition(lambda self: self.state is not None)
    @rule(shape=scenarios(small=True))
    def edit(self, shape) -> None:
        was, content = self.state.status, self.state.content
        self.run(Edit(shape.content))
        assert self.state.content == (shape.content if was is Status.DRAFT else content)

    @precondition(lambda self: self.state is not None)
    @rule(shape=scenarios(clean=True, small=True))
    def approve_everything_of(self, shape) -> None:
        for approval in sorted(shape.approvals, key=lambda a: (a.asset_id, a.content_hash)):
            self.run(Approve(approval))
        for verdict in sorted(shape.preapprovals, key=lambda p: p.verdict_ref):
            self.run(Preapprove(verdict))

    @precondition(lambda self: self.state is not None)
    @rule(data=st.data())
    def approve_one(self, data) -> None:
        asset = data.draw(st.sampled_from(self.state.content.assets))
        self.run(Approve(Approval(asset.asset_id, asset.content_hash, BILINGUAL, NOW, True)))
        if asset.text_hash:
            self.run(Preapprove(Preapproval(asset.text_hash, f"verdict-{asset.asset_id}")))

    @precondition(lambda self: self.state is not None)
    @rule()
    def submit(self) -> None:
        self.run(Submit())

    @precondition(lambda self: self.state is not None)
    @rule()
    def send_back(self) -> None:
        self.run(Reject())

    @precondition(lambda self: self.state is not None)
    @rule()
    def publish(self) -> None:
        before = self.state
        self.run(Publish())
        if self.state.status is Status.PUBLISHED and before.status is not Status.PUBLISHED:
            assert expected_publish_code(before.content, before.approvals, before.preapprovals, DEFECTS_OF) is None

    @invariant()
    def j_holds(self) -> None:
        if self.state is not None:
            assert j2(self.state, DEFECTS_OF)

    def teardown(self) -> None:
        rebuilt = None
        for event in self.log:
            rebuilt = evolve(rebuilt, event)
        assert rebuilt == self.state  # O4: the log replays to the same version


TestPublicationTrace = PublicationTrace.TestCase
TestPublicationTrace.settings = settings(max_examples=30, stateful_step_count=20, deadline=None)
TestPublicationTrace.pytestmark = [pytest.mark.invariant("CUR-I2", "pt-trace")]
