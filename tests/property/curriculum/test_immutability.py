"""CUR-I3: published content never changes (invariants.md).

pt-init: no version is published at the start. pt-step: from every version that satisfies J (a published or retired version
holds the content it was published with), every command leaves it as it was: no edit, no way back to draft, a fork writes a
different version. pt-trace: random catalogs of versions of one plan, with a ghost record of what each published version
looked like when it was published.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.curriculum.domain.plan import (
    Approve,
    CreateDraft,
    Edit,
    Fork,
    Forked,
    PlanVersion,
    Preapprove,
    Publish,
    Reject,
    Retire,
    Status,
    Submit,
    apply,
    evolve,
    forked_draft,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.oracles import i3_p
from tests.property.curriculum.strategies import j2_states, plan_commands, scenarios

FROZEN = (Status.PUBLISHED, Status.RETIRED)


def check_step(old: PlanVersion, command) -> PlanVersion:
    outcome = apply(old, command)
    if isinstance(outcome, Rejection):
        return old
    new, events = outcome
    assert i3_p(new)
    if old.status in FROZEN:
        assert new.status in FROZEN, "a published version went back"
        assert new.content == old.content and new.content.hash == old.content.hash and new.published_hash == old.published_hash
        assert not isinstance(command, Edit), "a published version was edited"
        assert new.plan_id == old.plan_id and new.version == old.version
    if isinstance(command, Fork):
        (event,) = events
        assert isinstance(event, Forked) and new == old, "a fork changed its source"
        draft = forked_draft(old, event)
        assert draft.status is Status.DRAFT and draft.version == command.new_version > old.version
        assert draft.content == old.content and draft.published_hash is None and draft.submitted_hash is None
    return new


@pytest.mark.invariant("CUR-I3", "pt-init")
@given(scenarios())
def test_no_version_is_published_at_the_start(shape) -> None:
    state, _ = apply(None, CreateDraft("plan-1", 1, shape.content))
    assert state.status is Status.DRAFT and state.published_hash is None and i3_p(state)


@pytest.mark.invariant("CUR-I3", "pt-step")
@settings(max_examples=80)
@given(st.data())
def test_every_command_leaves_a_published_or_retired_version_as_it_was(data: st.DataObject) -> None:
    state = data.draw(j2_states())
    assert i3_p(state)
    check_step(state, data.draw(plan_commands(state)))


@pytest.mark.invariant("CUR-I3", "pt-step")
@settings(max_examples=40)
@given(st.data())
def test_a_burst_of_commands_never_changes_what_was_published(data: st.DataObject) -> None:
    state = data.draw(j2_states())
    for _ in range(data.draw(st.integers(1, 8))):
        state = check_step(state, data.draw(plan_commands(state)))


@pytest.mark.invariant("CUR-I3", "pt-step")
@settings(max_examples=40)
@given(st.data())
def test_no_command_edits_or_reopens_a_frozen_version(data: st.DataObject) -> None:
    state = data.draw(j2_states().filter(lambda s: s.status in FROZEN))
    other = data.draw(scenarios())
    for command in (Edit(other.content), Submit(), Reject(), Publish(), CreateDraft(state.plan_id, state.version, other.content)):
        assert isinstance(apply(state, command), Rejection), command
    assert isinstance(apply(state, Fork(state.version)), Rejection)
    if state.status is Status.RETIRED:
        assert isinstance(apply(state, Retire()), Rejection) and isinstance(apply(state, Fork(state.version + 1)), Rejection)


class CatalogTrace(RuleBasedStateMachine):
    """Versions of one plan. `frozen` is the ghost: for each version that was published, the content it had then."""

    def __init__(self) -> None:
        super().__init__()
        self.versions: dict[int, PlanVersion] = {}
        self.origins: dict[int, PlanVersion | None] = {}  # where a version's log starts: nothing, or the draft a fork made
        self.logs: dict[int, list] = {}
        self.frozen: dict[int, object] = {}

    def run(self, version: int, command) -> None:
        outcome = apply(self.versions.get(version), command)
        if isinstance(outcome, Rejection):
            return
        self.versions[version], events = outcome
        self.origins.setdefault(version, None)
        self.logs.setdefault(version, []).extend(events)
        if isinstance(command, Publish):
            self.frozen[version] = self.versions[version].content
        if isinstance(command, Fork):
            self.fork_into(self.versions[version], events[0])

    def fork_into(self, source: PlanVersion, event: Forked) -> None:
        if event.new_version in self.versions:
            return
        draft = forked_draft(source, event)
        self.versions[event.new_version] = self.origins[event.new_version] = draft
        self.logs[event.new_version] = []

    @precondition(lambda self: len(self.versions) < 4)
    @rule(shape=scenarios(clean=True, small=True), version=st.integers(1, 6))
    def start(self, shape, version) -> None:
        if version in self.versions:
            return
        self.run(version, CreateDraft("plan-1", version, shape.content))
        for approval in sorted(shape.approvals, key=lambda a: (a.asset_id, a.content_hash)):
            self.run(version, Approve(approval))
        for verdict in sorted(shape.preapprovals, key=lambda p: p.verdict_ref):
            self.run(version, Preapprove(verdict))

    @precondition(lambda self: self.versions)
    @rule(data=st.data())
    def command(self, data: st.DataObject) -> None:
        version = data.draw(st.sampled_from(sorted(self.versions)))
        command = data.draw(st.one_of(
            st.just(Submit()), st.just(Reject()), st.just(Publish()), st.just(Retire()),
            st.builds(Fork, st.integers(1, 7)), scenarios(small=True).map(lambda s: Edit(s.content))))
        self.run(version, command)

    @invariant()
    def published_content_is_what_it_was_when_published(self) -> None:
        for version, state in self.versions.items():
            assert i3_p(state)
            if version in self.frozen:
                assert state.status in FROZEN and state.content == self.frozen[version]

    def teardown(self) -> None:
        for version, state in self.versions.items():
            rebuilt = self.origins[version]
            for event in self.logs[version]:
                rebuilt = evolve(rebuilt, event)
            assert rebuilt == state  # O4: the log replays to the same version


TestCatalogTrace = CatalogTrace.TestCase
TestCatalogTrace.settings = settings(max_examples=30, stateful_step_count=20, deadline=None)
TestCatalogTrace.pytestmark = [pytest.mark.invariant("CUR-I3", "pt-trace")]
