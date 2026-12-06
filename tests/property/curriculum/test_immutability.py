"""CUR-I3: published content never changes (specs/003-curriculum invariants.md).

pt-init: no version is published at the start, and publishing sets `published_hash` to the hash of the content as it stands. pt-step: from every
published or retired version that satisfies J, every command (an edit, an approval, a submission, a second publication, a fork, a retirement, every
other) leaves its content, its published hash and its time as they were: there is no way back to draft, a retirement changes the status only, and a
fork writes another version (`forked_draft`: the same content and authorship, a later number, none of the approvals). pt-trace: random catalogs of
versions of one inquiry (new drafts, forks, publications and retirements in any order), with a ghost record of what each version was when it was
published.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approve,
    CreateDraft,
    Edit,
    Fork,
    Forked,
    InquiryVersion,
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
from tests.property.curriculum import oracles
from tests.property.curriculum.builders import INQUIRY_ID, NOW, build_content, full_evidence
from tests.property.curriculum.steps import check_step, in_review, j
from tests.property.curriculum.strategies import commands, contents, j2_states, scenarios, stale_approval

FROZEN = (Status.PUBLISHED, Status.RETIRED)


def published_version(content, version: int = 1) -> InquiryVersion:
    """The version a content becomes by the whole of the workflow: in review with all its evidence, then published."""
    return apply(in_review(content, *full_evidence(content), version=version), Publish(NOW))[0]


# --- pt-init -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I3", "pt-init")
@given(contents())
def test_no_version_is_published_at_the_start_and_publication_freezes_the_hash_of_the_content(content) -> None:
    draft, _ = apply(None, CreateDraft(INQUIRY_ID, 1, content))
    assert draft.status is Status.DRAFT and draft.published_hash is None and draft.published_at is None and oracles.j3(draft)
    state = published_version(content)
    assert state.status is Status.PUBLISHED and state.published_hash == content.hash == state.content_hash and state.published_at == NOW
    assert oracles.j3(state)


# --- pt-step -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I3", "pt-step")
@given(st.data())
def test_every_command_leaves_a_published_or_retired_version_as_it_was(data) -> None:
    state = data.draw(j2_states((Status.PUBLISHED, Status.RETIRED)))
    assert oracles.j3(state)
    command = data.draw(commands(state))
    new = check_step(state, command)
    assert new.content == state.content and new.published_hash == state.published_hash and new.published_at == state.published_at
    assert new.status in FROZEN and oracles.j3(new)
    if new != state:  # the one thing that may change: a published version is retired
        assert isinstance(command, Retire) and state.status is Status.PUBLISHED and new.status is Status.RETIRED


@pytest.mark.invariant("CUR-I3", "pt-step")
@given(j2_states((Status.PUBLISHED, Status.RETIRED)), scenarios())
def test_each_kind_of_command_from_a_frozen_version_is_refused_but_a_retirement_and_a_fork(state, scenario) -> None:
    approval_of_a_unit = Approve(stale_approval(state.content.units[0].unit_id))
    refused = {
        "edit": Edit(scenario.content), "approve": approval_of_a_unit, "preapprove": Preapprove(next(iter(full_evidence(state.content)[1]))),
        "submit": Submit(), "reject": Reject(), "publish": Publish(NOW), "create": CreateDraft(state.inquiry_id, state.version, state.content),
    }
    codes = {"edit": "not_draft", "approve": "not_open", "preapprove": "not_open", "submit": "not_draft", "reject": "not_in_review",
             "publish": "not_in_review", "create": "exists"}
    for kind, command in refused.items():
        outcome = apply(state, command)
        assert isinstance(outcome, Rejection) and outcome.code == codes[kind], kind
    assert isinstance(apply(state, Fork(state.version)), Rejection) and isinstance(apply(state, Fork(state.version - 1)), Rejection)
    assert apply(state, Retire()).code == "not_published" if state.status is Status.RETIRED else apply(state, Retire())[0].status is Status.RETIRED


@pytest.mark.invariant("CUR-I3", "pt-step")
@given(j2_states((Status.PUBLISHED, Status.RETIRED)), st.integers(1, 5))
def test_a_fork_is_a_new_draft_with_the_content_and_the_authorship_and_none_of_the_approvals(state, step) -> None:
    number = state.version + step
    outcome = apply(state, Fork(number))
    assert not isinstance(outcome, Rejection)
    after, events = outcome
    assert after == state and len(events) == 1 and isinstance(events[0], Forked)  # the source is untouched
    draft = forked_draft(state, events[0])
    assert (draft.inquiry_id, draft.version, draft.status) == (state.inquiry_id, number, Status.DRAFT)
    assert draft.content == state.content and draft.authorship == state.authorship
    assert draft.approvals == frozenset() and draft.preapprovals == frozenset()
    assert draft.submitted_hash is None and draft.published_hash is None and draft.published_at is None
    assert oracles.j2(draft) and oracles.j3(draft)


@pytest.mark.invariant("CUR-I3", "pt-step")
@given(j2_states((Status.DRAFT, Status.IN_REVIEW)), st.integers(0, 3))
def test_a_version_that_is_not_published_or_retired_cannot_be_forked(state, number) -> None:
    assert apply(state, Fork(state.version + number)).code == "cannot_fork"


@pytest.mark.invariant("CUR-I3", "pt-step")
@given(contents())
def test_a_retired_version_does_not_come_back_and_keeps_every_approval(content) -> None:
    published = published_version(content)
    retired = check_step(published, Retire())
    assert retired.status is Status.RETIRED and retired.approvals == published.approvals and retired.preapprovals == published.preapprovals
    for command in (Edit(content), Submit(), Reject(), Publish(NOW), Retire()):
        assert isinstance(apply(retired, command), Rejection)


# --- pt-trace ----------------------------------------------------------------------------------------------------------------------------


class ImmutabilityTrace(RuleBasedStateMachine):
    """Random catalogs of the versions of one inquiry. `ghost` holds each version as the oracle says it is; `frozen` is the record of the content,
    the hash and the time of every version at the moment it was published; `base` and `events` rebuild each version from its first state (O4)."""

    def __init__(self) -> None:
        super().__init__()
        self.versions: dict[int, InquiryVersion] = {}
        self.ghost: dict[int, InquiryVersion] = {}
        self.frozen: dict[int, tuple] = {}
        self.base: dict[int, InquiryVersion | None] = {}
        self.events: dict[int, list] = {}

    @rule(scenario=scenarios())
    def new_draft(self, scenario) -> None:
        number = max(self.versions, default=0) + 1
        state, events = apply(None, CreateDraft(INQUIRY_ID, number, scenario.content))
        self.versions[number], self.base[number], self.events[number] = state, None, list(events)
        self.ghost[number] = InquiryVersion(INQUIRY_ID, number, Status.DRAFT, scenario.content, state.authorship)

    @precondition(lambda self: bool(self.versions))
    @rule(data=st.data())
    def apply_a_command(self, data) -> None:
        number = data.draw(st.sampled_from(sorted(self.versions)))
        self.step(number, data.draw(commands(self.versions[number])))

    @precondition(lambda self: bool(self.versions))
    @rule(data=st.data(), content=contents())
    def write_a_good_inquiry_and_publish_it(self, data, content) -> None:
        number = data.draw(st.sampled_from(sorted(self.versions)))
        self.step(number, Edit(content))
        for unit_approval in sorted(full_evidence(content)[0], key=lambda a: a.unit_id):
            self.step(number, Approve(unit_approval))
        for verdict in sorted(full_evidence(content)[1], key=lambda v: v.text_hash):
            self.step(number, Preapprove(verdict))
        self.step(number, Submit())
        self.step(number, Publish(NOW))

    @precondition(lambda self: any(state.status in FROZEN for state in self.versions.values()))
    @rule(data=st.data())
    def fork_or_retire_a_frozen_version(self, data) -> None:
        number = data.draw(st.sampled_from(sorted(n for n, state in self.versions.items() if state.status in FROZEN)))
        if data.draw(st.booleans()):
            self.step(number, Retire())
            return
        new_number = max(self.versions) + 1
        source, ghost = self.versions[number], self.ghost[number]
        outcome = apply(source, Fork(new_number))
        assert not isinstance(outcome, Rejection)
        draft = forked_draft(source, outcome[1][0])
        self.versions[new_number], self.base[new_number], self.events[new_number] = draft, draft, []
        self.ghost[new_number] = InquiryVersion(INQUIRY_ID, new_number, Status.DRAFT, ghost.content, ghost.authorship)
        assert outcome[0] == source  # the source version is as it was

    def step(self, number: int, command) -> None:
        expected = oracles.expected_step(self.ghost[number], command)
        outcome = apply(self.versions[number], command)
        if isinstance(expected, str):
            assert isinstance(outcome, Rejection) and outcome.code == expected, (command, outcome, expected)
            return
        assert not isinstance(outcome, Rejection), (command, outcome)
        self.versions[number] = outcome[0]
        self.events[number] += outcome[1]
        was = self.ghost[number]
        self.ghost[number] = expected
        if was.status is Status.IN_REVIEW and expected.status is Status.PUBLISHED:  # the record of what the version was when it was published
            self.frozen[number] = (was.content, was.content.hash, command.at)

    @invariant()
    def a_published_version_is_what_it_was_when_it_was_published(self) -> None:
        for number, state in self.versions.items():
            assert state == self.ghost[number]
            assert oracles.j3(state)
            if number in self.frozen:
                content, digest, at = self.frozen[number]
                assert state.status in FROZEN  # never back to draft
                assert state.content == content and state.content.hash == digest == state.published_hash and state.published_at == at
            else:
                assert state.status not in FROZEN and state.published_hash is None

    @invariant()
    def the_events_rebuild_every_version(self) -> None:
        for number, state in self.versions.items():
            rebuilt = self.base[number]
            for event in self.events[number]:
                rebuilt = evolve(rebuilt, event)
            assert rebuilt == state


TestImmutabilityTrace = ImmutabilityTrace.TestCase
TestImmutabilityTrace.settings = settings(max_examples=60, stateful_step_count=25, deadline=None)
TestImmutabilityTrace.pytestmark = [pytest.mark.invariant("CUR-I3", "pt-trace")]


def test_the_content_a_trace_publishes_is_the_content_the_builders_made() -> None:
    """A guard on the generators: the contents of this file are really publishable, so the trace has something to freeze."""
    assert published_version(build_content(2)).status is Status.PUBLISHED
    assert oracles.oracle_first_failure(build_content(3, order=[2, 0, 1]), INQUIRY_ID, *full_evidence(build_content(3, order=[2, 0, 1]))) is None
    assert j(published_version(build_content(1)))
