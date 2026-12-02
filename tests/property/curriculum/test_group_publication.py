"""CUR-I2 for a group plan (specs/003-curriculum invariants.md, CUR-2026-12-02): published means well-formed, leak-free along its phases (by the pair
(phase, move)), complete, readable, licensed and approved for the exact content, with an approved teacher guide.

pt-init: a new group version is a draft and satisfies J. pt-step: from every group plan version that satisfies J and nothing else, in every status, with
random approval sets (stale hashes included), every command leaves J true; and `Publish` succeeds exactly when an independent reading of the spec says the
plan is publishable, and fails with the first failing predicate (the defects are injected by construction, so the answer is known without the code). pt-trace:
random interleavings of edit, submit, send back, approve, pre-approve and publish over group plans with a ghost record outside the code (the log replays).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.curriculum.domain.group import GroupPlanContent
from arkacademy.curriculum.domain.plan import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Fork,
    PlanVersion,
    Preapprove,
    Preapproval,
    Publish,
    Reject,
    Retire,
    Status,
    Submit,
    apply,
    decide,
    evolve,
)
from arkacademy.shared.result import Rejection
from tests.property.curriculum.builders import BILINGUAL, EDUCATOR, NOW
from tests.property.curriculum.group_builders import (
    GROUP_DEFECTS,
    GROUP_EVIDENCE_DEFECTS,
    defective,
    expected_group_code,
)

DEFECTS_OF_GROUP: dict[str, tuple[str, ...]] = {}  # content hash -> the content defects injected into it (the ghost record)
TWINS = ("A", "B")


@dataclass(frozen=True)
class Shape:
    content: GroupPlanContent
    approvals: frozenset
    preapprovals: frozenset
    content_defects: tuple[str, ...]
    evidence_defects: tuple[str, ...]


@lru_cache(maxsize=None)
def shape(twin: str, content_defects: tuple[str, ...], evidence_defects: tuple[str, ...]) -> Shape:
    content, evidence = defective(twin, content_defects, evidence_defects)
    DEFECTS_OF_GROUP[content.hash] = content_defects
    return Shape(content, evidence[0], evidence[1], content_defects, evidence_defects)


@st.composite
def shapes(draw: st.DrawFn, *, clean: bool = False) -> Shape:
    twin = draw(st.sampled_from(TWINS))
    if clean:
        return shape(twin, (), ())
    content = tuple(sorted(draw(st.lists(st.sampled_from(sorted(GROUP_DEFECTS)), max_size=2, unique=True))))
    evidence = tuple(sorted(draw(st.lists(st.sampled_from(sorted(GROUP_EVIDENCE_DEFECTS)), max_size=2, unique=True))))
    return shape(twin, content, evidence)


def publishable(content, approvals, preapprovals) -> bool:
    return expected_group_code(content, approvals, preapprovals, DEFECTS_OF_GROUP[content.hash]) is None


def p_group(state: PlanVersion) -> bool:
    """P: published or retired means complete, leak-free, readable, licensed and approved for the exact content."""
    return state.status not in (Status.PUBLISHED, Status.RETIRED) or publishable(state.content, state.approvals, state.preapprovals)


def s2_group(state: PlanVersion) -> bool:
    return state.status is Status.DRAFT or state.content.hash == state.submitted_hash


def j_group(state: PlanVersion) -> bool:
    return p_group(state) and s2_group(state)


@st.composite
def j_states(draw: st.DrawFn) -> PlanVersion:
    """A group plan version in any status that satisfies J and nothing more: a published or retired version holds a publishable plan with at least its
    evidence (stale approvals may be there too); drafts and versions in review hold anything."""
    status = draw(st.sampled_from(list(Status)))
    version = draw(st.integers(1, 4))
    hex64 = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
    if status in (Status.PUBLISHED, Status.RETIRED):
        clean = draw(shapes(clean=True))
        stale = frozenset(draw(st.lists(st.builds(Approval, st.just("stale-asset"), hex64, st.just(EDUCATOR), st.just(NOW)), max_size=3)))
        return PlanVersion("group-1", version, status, clean.content, clean.content.hash, clean.content.hash,
                           clean.approvals | stale, clean.preapprovals)
    any_shape = draw(shapes())
    content = any_shape.content
    return PlanVersion("group-1", version, status, content, content.hash if status is Status.IN_REVIEW else draw(st.none() | hex64),
                       draw(st.none() | hex64), any_shape.approvals, any_shape.preapprovals)


@st.composite
def commands(draw: st.DrawFn, state: PlanVersion) -> object:
    other = draw(shapes())
    asset = draw(st.sampled_from(list(state.content.assets) + list(other.content.assets)))
    approval = st.builds(Approval, st.just(asset.asset_id), st.one_of(st.just(asset.content_hash), st.just("0" * 64)),
                         st.sampled_from([EDUCATOR, BILINGUAL]), st.just(NOW), st.booleans())
    verdict = st.builds(Preapproval, st.one_of(st.just(asset.text_hash or "1" * 64), st.just("2" * 64)), st.just("verdict-x"))
    return draw(st.one_of(
        st.just(Edit(other.content)), st.just(Submit()), st.just(Reject()), st.just(Publish()), st.just(Retire()),
        st.builds(Fork, st.integers(state.version - 1, state.version + 3)), st.builds(Approve, approval), st.builds(Preapprove, verdict),
        st.just(CreateDraft(state.plan_id, state.version, other.content))))


def check_step(old: PlanVersion, command) -> PlanVersion:
    outcome = apply(old, command)
    if isinstance(outcome, Rejection):
        return old
    new, _ = outcome
    assert j_group(new), (command, new.status)
    if isinstance(command, Edit):
        assert old.status is Status.DRAFT and new.content == command.content
    if isinstance(command, Submit):
        assert old.status is Status.DRAFT and new.status is Status.IN_REVIEW and new.submitted_hash == old.content.hash
    if isinstance(command, Publish):
        assert old.status is Status.IN_REVIEW and new.status is Status.PUBLISHED
        assert publishable(old.content, old.approvals, old.preapprovals), "published unsound"
        assert new.published_hash == old.content.hash and new.content == old.content
    if isinstance(command, (Approve, Preapprove)):
        assert new.content == old.content and new.status is old.status
        assert new.approvals >= old.approvals and new.preapprovals >= old.preapprovals  # never removed (A3)
    return new


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-init")
@given(shapes())
def test_a_new_group_version_is_a_draft_and_satisfies_j(any_shape: Shape) -> None:
    state, events = apply(None, CreateDraft("group-1", 1, any_shape.content))
    assert state.status is Status.DRAFT and state.submitted_hash is None and state.published_hash is None
    assert state.approvals == frozenset() and state.preapprovals == frozenset()
    assert j_group(state) and len(events) == 1


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=80)
@given(st.data())
def test_every_command_from_a_state_that_satisfies_j_keeps_j(data: st.DataObject) -> None:
    state = data.draw(j_states())
    assert j_group(state)  # the generator draws only J states, every status, with stale approvals around
    check_step(state, data.draw(commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=40)
@given(st.data())
def test_a_burst_of_commands_keeps_j(data: st.DataObject) -> None:
    state = data.draw(j_states())
    for _ in range(data.draw(st.integers(1, 6))):
        state = check_step(state, data.draw(commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(shapes())
def test_publication_succeeds_exactly_when_the_group_plan_is_publishable_and_names_the_first_failing_predicate(any_shape: Shape) -> None:
    content = any_shape.content
    state = PlanVersion("group-1", 1, Status.IN_REVIEW, content, content.hash, None, any_shape.approvals, any_shape.preapprovals)
    expected = expected_group_code(content, any_shape.approvals, any_shape.preapprovals, any_shape.content_defects)
    outcome = decide(state, Publish())
    if expected is None:
        assert not isinstance(outcome, Rejection), outcome
    else:
        assert isinstance(outcome, Rejection) and outcome.code == expected, (outcome, any_shape.content_defects, any_shape.evidence_defects)


@pytest.mark.invariant("CUR-I2", "pt-step")
@pytest.mark.parametrize("name", sorted(n for n, (code, _) in GROUP_DEFECTS.items() if code == "incomplete"))
@pytest.mark.parametrize("twin", TWINS)
def test_each_group_defect_alone_blocks_publication_and_nothing_else_does(twin: str, name: str) -> None:
    """The unit cases of the extension: a leaking praise move listed in an elicitation phase, a `{word}` of a concealed item, no guide, a ladder with
    no hand-back, a nickname in a praise move, a close that is not last, a budget over the class's, a persona name in a move, a 13-word sentence, a missing
    cue, a pair prompt outside a breakout, a missing safe script and a slot that differs between the languages: each blocks, with the code `incomplete`."""
    one = shape(twin, (name,), ())
    state = PlanVersion("group-1", 1, Status.IN_REVIEW, one.content, one.content.hash, None, one.approvals, one.preapprovals)
    outcome = decide(state, Publish())
    assert isinstance(outcome, Rejection) and outcome.code == "incomplete", (name, outcome)
    clean = shape(twin, (), ())
    ok = PlanVersion("group-1", 1, Status.IN_REVIEW, clean.content, clean.content.hash, None, clean.approvals, clean.preapprovals)
    assert not isinstance(decide(ok, Publish()), Rejection)


@pytest.mark.invariant("CUR-I2", "pt-step")
@settings(max_examples=40)
@given(shapes(clean=True), st.data())
def test_an_approval_of_another_text_or_of_an_old_hash_never_makes_a_group_text_approved(clean: Shape, data: st.DataObject) -> None:
    """The CTI of CUR-I2 for a group plan's texts: an asset with an approval of its id but of another hash is not approved."""
    victim = data.draw(st.sampled_from(clean.content.assets))
    kept = frozenset(a for a in clean.approvals if a.content_hash != victim.content_hash)
    stale = kept | {Approval(victim.asset_id, "0" * 64, EDUCATOR, NOW), Approval("other-asset", victim.content_hash[::-1], EDUCATOR, NOW)}
    state = PlanVersion("group-1", 1, Status.IN_REVIEW, clean.content, clean.content.hash, None, stale, clean.preapprovals)
    outcome = decide(state, Publish())
    assert isinstance(outcome, Rejection) and outcome.code == "unapproved" and f"unapproved {victim.asset_id}" in outcome.detail


# --- pt-trace --------------------------------------------------------------------------------------------------------


class GroupPublicationTrace(RuleBasedStateMachine):
    """Random runs of one group plan version from Init. The ghost records what the spec says must be true after each step."""

    def __init__(self) -> None:
        super().__init__()
        self.state: PlanVersion | None = None
        self.log: list = []

    def run(self, command) -> None:
        outcome = apply(self.state, command)
        if isinstance(outcome, Rejection):
            return
        self.state, events = outcome
        self.log += events

    @precondition(lambda self: self.state is None)
    @rule(any_shape=shapes())
    def create(self, any_shape) -> None:
        self.run(CreateDraft("group-1", 1, any_shape.content))

    @precondition(lambda self: self.state is not None)
    @rule(any_shape=shapes())
    def edit(self, any_shape) -> None:
        was, content = self.state.status, self.state.content
        self.run(Edit(any_shape.content))
        assert self.state.content == (any_shape.content if was is Status.DRAFT else content)

    @precondition(lambda self: self.state is not None)
    @rule(clean=shapes(clean=True))
    def approve_everything_of(self, clean) -> None:
        for approval in sorted(clean.approvals, key=lambda a: (a.asset_id, a.content_hash)):
            self.run(Approve(approval))
        for verdict in sorted(clean.preapprovals, key=lambda p: p.verdict_ref):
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
            assert publishable(before.content, before.approvals, before.preapprovals)

    @invariant()
    def j_holds(self) -> None:
        if self.state is not None:
            assert j_group(self.state)

    def teardown(self) -> None:
        rebuilt = None
        for event in self.log:
            rebuilt = evolve(rebuilt, event)
        assert rebuilt == self.state  # O4: the log replays to the same version


TestGroupPublicationTrace = GroupPublicationTrace.TestCase
TestGroupPublicationTrace.settings = settings(max_examples=30, stateful_step_count=20, deadline=None)
TestGroupPublicationTrace.pytestmark = [pytest.mark.invariant("CUR-I2", "pt-trace")]
