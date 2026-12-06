"""CUR-I2: published means complete, leak-free, readable, in-house licensed and approved by a person (specs/003-curriculum invariants.md).

pt-init: a new version is a draft and satisfies J. pt-step: from inquiry versions of J in every status (random approval and verdict sets with stale
approvals mixed in, units of both authorships, contents with one defect of the catalogue or none), every command, valid or not, does what
`oracles.expected_step` says and leaves J true; a version in review is published exactly when the independent reading of the spec (`oracles`)
says every predicate holds, and refused with the first one that fails; every defect of the catalogue, in every role and at every position a term
is concealed, blocks publication. pt-trace: edit, approve, submit, reject, publish, retire and fork interleavings from a new draft, with a ghost
version that the oracle maintains, and the log of events replays to the same version (O4).
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import Authorship
from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Fork,
    InquiryVersion,
    Preapproval,
    Preapprove,
    Publish,
    Reject,
    Retire,
    Status,
    Submit,
    apply,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum import oracles
from tests.property.curriculum.builders import (
    INQUIRY_ID,
    NOW,
    REVIEWER,
    allowed_sayings,
    build_content,
    catalogue,
    evidence_defects,
    full_evidence,
    with_question,
)
from tests.property.curriculum.steps import check_step, in_review, j, persons
from tests.property.curriculum.strategies import authorships, commands, contents, evidence, j2_states, scenarios, stale_approval, titled

SHAPES = [(3, (2, 0, 1)), (2, (0, 1)), (1, (0,))]


# --- pt-init -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-init")
@given(scenarios(), st.data())
def test_a_new_version_is_a_draft_that_satisfies_j_whoever_wrote_its_units(scenario, data) -> None:
    content = scenario.content
    authors = data.draw(authorships(content))
    state, events = apply(None, CreateDraft(INQUIRY_ID, 1, content, authors))
    assert state.status is Status.DRAFT and state.approvals == frozenset() and state.preapprovals == frozenset()
    assert state.submitted_hash is None and state.published_hash is None and state.published_at is None
    assert j(state)
    assert state.authorship == tuple(sorted(authors, key=lambda author: author.unit_id))
    assert [event.type_ref for event in events] == ["DraftCreated@v1"]


@pytest.mark.invariant("CUR-I2", "pt-init")
@given(contents())
def test_a_draft_without_an_authorship_has_every_unit_written_by_a_person(content) -> None:
    state, _ = apply(None, CreateDraft(INQUIRY_ID, 1, content))
    assert {a.unit_id for a in state.authorship} == oracles.oracle_unit_ids(content)
    assert all(a.authorship is Authorship.PERSON and a.draft_ref is None for a in state.authorship)


@pytest.mark.invariant("CUR-I2", "pt-init")
@given(j2_states())
def test_a_version_that_exists_cannot_be_created_again(state) -> None:
    assert check_step(state, CreateDraft(state.inquiry_id, state.version, state.content)) == state


# --- pt-step -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(st.data())
def test_every_command_from_a_state_of_j_does_what_the_spec_says_and_keeps_j(data) -> None:
    state = data.draw(j2_states())
    assert j(state)  # the generator draws only states of J
    check_step(state, data.draw(commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(st.data())
def test_a_burst_of_commands_keeps_j(data) -> None:
    state = data.draw(j2_states())
    for _ in range(data.draw(st.integers(1, 6))):
        state = check_step(state, data.draw(commands(state)))


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(scenarios(), st.data())
def test_a_version_in_review_is_published_exactly_when_the_independent_reading_of_the_spec_says_so(scenario, data) -> None:
    """Any content (clean or with one defect) with any evidence (complete, short by one thing, or a random subset with stale approvals)."""
    content = scenario.content
    approvals, verdicts = data.draw(evidence(content), label="evidence")
    new = check_step(in_review(content, approvals, verdicts), Publish(NOW))
    expected_failure = oracles.oracle_first_failure(content, INQUIRY_ID, approvals, verdicts)
    assert (new.status is Status.PUBLISHED) == (expected_failure is None)


@pytest.mark.invariant("CUR-I2", "pt-step")
@pytest.mark.parametrize(("claims", "order"), SHAPES)
def test_every_defect_of_the_catalogue_blocks_publication_with_the_predicate_it_breaks(claims, order) -> None:
    """Every text role at every position a term is concealed (the principal form, an inflection and an alias of it), every missing text,
    rubric forms no concealed term covers, shared forms, bad options, readability, licence and provenance: each refused, none published."""
    base = build_content(claims, order=order)
    state = in_review(base, *full_evidence(base))
    assert apply(state, Publish(NOW))[0].status is Status.PUBLISHED  # the content without a defect publishes
    for defect in catalogue(base):
        content = defect.apply(base)
        outcome = apply(in_review(content, *full_evidence(content)), Publish(NOW))
        assert isinstance(outcome, Rejection) and outcome.code == defect.predicate, (defect.name, outcome)


@pytest.mark.invariant("CUR-I2", "pt-step")
@pytest.mark.parametrize(("claims", "order"), SHAPES)
def test_every_shortfall_of_the_evidence_blocks_publication_as_unapproved(claims, order) -> None:
    content = build_content(claims, order=order)
    for name, (approvals, verdicts) in evidence_defects(content).items():
        outcome = apply(in_review(content, approvals, verdicts), Publish(NOW))
        assert isinstance(outcome, Rejection) and outcome.code == "unapproved", name


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(contents(), st.data())
def test_a_unit_edited_after_its_approval_needs_a_new_approval_before_it_publishes(content, data) -> None:
    """The counter-example to approvals keyed by unit id: approved, edited in Draft, re-submitted. The old approval is for the old words."""
    approvals, verdicts = full_evidence(content)
    draft = InquiryVersion(INQUIRY_ID, 1, Status.DRAFT, content, persons(content), approvals=approvals, preapprovals=verdicts)
    question = data.draw(st.sampled_from(content.teaching), label="question")
    field = data.draw(st.sampled_from(["l1", "l2", "acknowledge"]), label="field")
    edited = with_question(content, question.question_id, **{field: getattr(question, field).rstrip(".?") + " again."})
    state = check_step(draft, Edit(edited))
    state = check_step(state, Submit())
    outcome = apply(state, Publish(NOW))
    assert isinstance(outcome, Rejection) and outcome.code == "unapproved"
    unit = next(u for u in state.content.units if u.unit_id == f"{question.question_id}.{field}")
    new_text = getattr(next(q for q in state.content.teaching if q.question_id == question.question_id), field)
    state = check_step(state, Approve(Approval(unit.unit_id, unit.hash, REVIEWER, NOW)))
    state = check_step(state, Preapprove(Preapproval(sha256_hex(new_text), "verdict-" + sha256_hex(new_text)[:16])))
    assert check_step(state, Publish(NOW)).status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(contents(), st.data())
def test_a_unit_approved_at_a_stale_hash_is_refused_when_it_is_approved_and_does_not_count_when_it_was_stored(content, data) -> None:
    unit = data.draw(st.sampled_from(content.units), label="unit")
    state = in_review(content, *full_evidence(content))
    assert apply(state, Approve(stale_approval(unit.unit_id))).code == "stale_hash"
    assert apply(state, Approve(Approval("no-such-unit", unit.hash, REVIEWER, NOW))).code == "unknown_unit"
    short = in_review(content, frozenset(a for a in state.approvals if a.unit_id != unit.unit_id) | {stale_approval(unit.unit_id)}, state.preapprovals)
    assert apply(short, Publish(NOW)).code == "unapproved"


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(contents(), st.data())
def test_a_concealed_term_said_where_it_may_be_said_publishes(content, data) -> None:
    saying, apply_saying = data.draw(st.sampled_from(allowed_sayings(content)), label="where")
    after = apply_saying(content)
    new = check_step(in_review(after, *full_evidence(after)), Publish(NOW))
    assert new.status is Status.PUBLISHED, saying


@pytest.mark.invariant("CUR-I2", "pt-step")
@given(contents(), st.data())
def test_who_drafted_a_unit_makes_no_difference_to_what_publishes_a_person_still_has_to_approve_it(content, data) -> None:
    authors = data.draw(authorships(content), label="authors")
    approvals, verdicts = full_evidence(content)
    drafted = InquiryVersion(INQUIRY_ID, 1, Status.IN_REVIEW, content, authors, submitted_hash=content.hash, approvals=approvals, preapprovals=verdicts)
    assert check_step(drafted, Publish(NOW)).status is Status.PUBLISHED
    unapproved = InquiryVersion(INQUIRY_ID, 1, Status.IN_REVIEW, content, authors, submitted_hash=content.hash, approvals=frozenset(),
                                preapprovals=verdicts)
    assert apply(unapproved, Publish(NOW)).code == "unapproved"


# --- pt-trace ----------------------------------------------------------------------------------------------------------------------------


class PublicationTrace(RuleBasedStateMachine):
    """Edit, approve, submit, reject, publish, retire and fork in any order from a new draft. `ghost` is the version as the oracle says it is;
    `log` is every event the implementation returned."""

    def __init__(self) -> None:
        super().__init__()
        self.state: InquiryVersion | None = None
        self.ghost: InquiryVersion | None = None
        self.log: list = []

    @initialize(scenario=scenarios(), data=st.data())
    def create(self, scenario, data) -> None:
        authors = data.draw(authorships(scenario.content))
        self.state, events = apply(None, CreateDraft(INQUIRY_ID, 1, scenario.content, authors))
        self.log += events
        self.ghost = InquiryVersion(INQUIRY_ID, 1, Status.DRAFT, scenario.content, tuple(sorted(authors, key=lambda a: a.unit_id)))

    def step(self, command) -> None:
        assert self.state is not None and self.ghost is not None
        expected = oracles.expected_step(self.ghost, command)
        outcome = apply(self.state, command)
        if isinstance(expected, str):
            assert isinstance(outcome, Rejection) and outcome.code == expected, (command, outcome, expected)
            return
        assert not isinstance(outcome, Rejection), (command, outcome)
        self.state, events = outcome
        self.log += events
        self.ghost = expected

    def approve_everything(self) -> None:
        assert self.state is not None
        for unit in self.state.content.units:
            self.step(Approve(Approval(unit.unit_id, unit.hash, REVIEWER, NOW)))
        for item in self.state.content.text_items:
            digest = sha256_hex(item.text)
            self.step(Preapprove(Preapproval(digest, f"verdict-{digest[:16]}")))

    @rule(scenario=scenarios())
    def edit(self, scenario) -> None:
        self.step(Edit(scenario.content))

    @rule(title=st.sampled_from(["A small change", "Another small change"]))
    def edit_the_title(self, title) -> None:
        assert self.state is not None
        self.step(Edit(titled(self.state.content, title)))

    @rule()
    def approve_every_unit_and_every_text(self) -> None:
        self.approve_everything()

    @rule(data=st.data())
    def approve_at_a_stale_hash(self, data) -> None:
        assert self.state is not None
        self.step(Approve(stale_approval(data.draw(st.sampled_from(self.state.content.units)).unit_id)))

    @rule()
    def submit(self) -> None:
        self.step(Submit())

    @rule()
    def send_back(self) -> None:
        self.step(Reject())

    @rule()
    def publish(self) -> None:
        self.step(Publish(NOW))

    @rule()
    def prepare_and_publish(self) -> None:
        self.approve_everything()
        self.step(Submit())
        self.approve_everything()
        self.step(Publish(NOW))

    @rule(content=contents())
    def write_a_good_inquiry_and_publish_it(self, content) -> None:
        """What a version that goes well does: a content that satisfies every check, approved unit by unit, submitted, approved again for anything
        the submission left, published. From a draft this publishes; from any other status the oracle says what is refused."""
        self.step(Edit(content))
        self.approve_everything()
        self.step(Submit())
        self.approve_everything()
        self.step(Publish(NOW))

    @rule()
    def retire(self) -> None:
        self.step(Retire())

    @precondition(lambda self: self.state is not None and self.state.status is Status.PUBLISHED)
    @rule()
    def retire_a_published_version(self) -> None:
        self.step(Retire())

    @rule()
    def fork(self) -> None:
        assert self.state is not None
        self.step(Fork(self.state.version + 1))

    @precondition(lambda self: self.state is not None and self.state.status in (Status.PUBLISHED, Status.RETIRED))
    @rule(data=st.data())
    def try_every_command_on_a_frozen_version(self, data) -> None:
        assert self.state is not None
        self.step(data.draw(commands(self.state)))

    @invariant()
    def j_holds_and_the_ghost_agrees(self) -> None:
        if self.state is None:
            return
        assert self.state == self.ghost
        assert j(self.state)

    @invariant()
    def the_log_replays_to_the_same_version(self) -> None:
        rebuilt = None
        for event in self.log:
            rebuilt = evolve(rebuilt, event)
        assert rebuilt == self.state


TestPublicationTrace = PublicationTrace.TestCase
TestPublicationTrace.settings = settings(max_examples=60, stateful_step_count=25, deadline=None)
TestPublicationTrace.pytestmark = [pytest.mark.invariant("CUR-I2", "pt-trace")]
