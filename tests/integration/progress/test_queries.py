"""The due-review query and the progress view through the application layer (FR-LRN-4; LRN-I3 integration): what `001-tutoring`'s
session assembly reads, over the in-memory store with a fake learner gate."""

from __future__ import annotations

from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.contracts import ConceptRef
from socratic_ai_tutor.progress.application.ports import ReadOnlyTransaction
from socratic_ai_tutor.progress.application.queries import ProgressQueries, concept_progress
from socratic_ai_tutor.progress.contracts import ConceptProgress, ProgressView
from socratic_ai_tutor.progress.domain.concept import ConceptSnapshot, ConceptState
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.progress.fakes import DELETED, NONE, REVOKED
from tests.integration.progress.harness import World, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import BASE, LEARNER, at, evidence_lists, explained, independent, supported, unverified


async def seed(world: World, *records, learner: str = LEARNER) -> None:
    for record in records:
        await world.consumer.handle(evidence_row(record, learner=learner))


def queries(world: World, hours: float) -> ProgressQueries:
    clock = ManualClock(BASE)
    clock.advance(hours * 3600)
    return ProgressQueries(world.uow, clock)


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_due_reviews_are_the_concepts_whose_next_review_time_has_come_most_overdue_first_at_most_two() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, supported("evt-1", 0, concept="c-dog"), supported("evt-2", 1, concept="c-calm"),
                   explained("evt-3", 2, concept="c-brave"), independent("evt-4", 3, concept="c-moon"))  # moon: box 2, due at hour 27
        assert await queries(world, 2).due_reviews(LEARNER) == [ConceptRef("c-dog"), ConceptRef("c-calm")]
        assert await queries(world, 2).due_reviews(LEARNER, 3) == [ConceptRef("c-dog"), ConceptRef("c-calm"), ConceptRef("c-brave")]
        assert await queries(world, 2).due_reviews(LEARNER, 0) == []
        assert [r.concept_id for r in await queries(world, 100).due_reviews(LEARNER, 10)] == ["c-dog", "c-calm", "c-brave", "c-moon"]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_concept_is_due_at_the_very_time_and_not_before() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, independent("evt-1", 1))  # box 2: next review one day after hour 1
        assert await queries(world, 24.99).due_reviews(LEARNER) == []
        assert await queries(world, 25).due_reviews(LEARNER) == [ConceptRef("c-modus-ponens")]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_inquiry_and_version_are_those_of_the_last_evidence_whatever_the_arrival_order() -> None:
    async def scenario() -> None:
        for order in (0, 1):
            world = World()
            records = [supported("evt-1", 0, inquiry="inq-logic", version=1), independent("evt-2", 1, inquiry="inq-argument", version=4)]
            await seed(world, *(records if order == 0 else records[::-1]))
            view = await queries(world, 100).progress_view(LEARNER)
            assert [(c.inquiry_id, c.inquiry_version) for c in view.concepts] == [("inq-argument", 4)]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_learner_with_no_progress_has_nothing_due_and_an_empty_view() -> None:
    async def scenario() -> None:
        world = World()
        assert await queries(world, 100).due_reviews("learner-synthetic-9") == []
        assert await queries(world, 100).progress_view("learner-synthetic-9") == ProgressView("learner-synthetic-9", ())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
@pytest.mark.parametrize("status", [REVOKED, DELETED, NONE])
def test_nothing_is_served_for_a_learner_whose_consent_is_not_active(status: str) -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, independent("evt-1", 0, claim="claim-1"))
        await world.gate.change(LEARNER, status=status)
        assert await queries(world, 100).due_reviews(LEARNER) == []
        assert await queries(world, 100).progress_view(LEARNER) == ProgressView(LEARNER, ())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_queries_read_one_snapshot_and_take_neither_lock_nor_write() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, independent("evt-1", 0))
        locks = world.gate.share_locks_taken
        await queries(world, 100).due_reviews(LEARNER)
        await queries(world, 100).progress_view(LEARNER)
        assert world.gate.share_locks_taken == locks  # read-only transactions: no share lock
        async with world.store.begin(LEARNER, read_only=True) as tx:
            with pytest.raises(ReadOnlyTransaction, match="read-only"):
                await tx.save(await tx.load())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_progress_view_lists_every_concept_with_its_state_confidence_box_and_schedule_and_the_claims_resolved() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, supported("evt-1", 0, concept="c-brave"), independent("evt-2", 1, concept="c-brave", session="sess-1"),
                   independent("evt-3", 25, concept="c-brave", session="sess-2"),  # two sessions on two days
                   explained("evt-4", 2, concept="c-calm", inquiry="inq-argument", version=2, claim="claim-2"),
                   unverified("evt-5", 3, concept="c-moon", claim="claim-3"))
        view = await queries(world, 100).progress_view(LEARNER)
        assert view == ProgressView(LEARNER, (
            ConceptProgress("c-brave", "inq-logic", 1, "Understood", "high", 3, at(25), at(25) + timedelta(days=2)),
            ConceptProgress("c-calm", "inq-argument", 2, "Met", "low", 1, at(2), at(2)),
            ConceptProgress("c-moon", "inq-logic", 1, "Met", "low", 1, at(3), at(3))),
            {"inq-logic": ("claim-1", "claim-3"), "inq-argument": ("claim-2",)})
        assert view.met() == {"c-brave", "c-calm", "c-moon"} and view.understood() == {"c-brave"}
        concept = view.concept("c-calm")
        assert concept is not None and concept.state == "Met" and view.concept("c-dog") is None
        assert view.for_curriculum().met_concepts == {"c-brave", "c-calm", "c-moon"}
        assert dict(view.for_curriculum().resolved_claims) == {"inq-logic": {"claim-1", "claim-3"}, "inq-argument": {"claim-2"}}

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_claim_with_evidence_counts_as_resolved_whatever_the_outcome_and_once() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, unverified("evt-1", 0, claim="claim-1"), explained("evt-2", 1, claim="claim-1"),
                   supported("evt-3", 2, claim="claim-2", inquiry="inq-argument"))
        view = await queries(world, 100).progress_view(LEARNER)
        assert dict(view.resolved_claims) == {"inq-logic": ("claim-1",), "inq-argument": ("claim-2",)}

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
@settings(max_examples=40)
@given(evidence_lists(max_size=8), st.sampled_from([0, 5, 30, 55, 80, 200]))
def test_the_due_query_returns_exactly_the_concepts_with_a_next_review_time_not_after_now(records, hours: float) -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, *records)
        by_concept = oracles.records_by_concept(await world.progress())
        expected = sorted((oracles.expected_concept(group)["next_at"], concept) for concept, group in by_concept.items())  # type: ignore[index]
        due = [concept for next_at, concept in expected if next_at <= at(hours)]
        got = await queries(world, hours).due_reviews(LEARNER, 100)
        assert [r.concept_id for r in got] == due

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
@settings(max_examples=40)
@given(evidence_lists(max_size=8))
def test_the_progress_view_is_what_the_oracles_say_of_the_evidence(records) -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, *records)
        view = await queries(world, 0).progress_view(LEARNER)
        groups = oracles.group_by_concept(records)
        assert [c.concept_id for c in view.concepts] == sorted(groups)
        for concept in view.concepts:
            expected = oracles.expected_concept(groups[concept.concept_id])
            assert expected is not None
            assert (concept.state, concept.box, concept.last_at, concept.next_review_at, (concept.inquiry_id, concept.inquiry_version)) == (
                expected["state"], expected["box"], expected["last_at"], expected["next_at"], expected["last_inquiry"])
            assert concept.confidence == ("high" if oracles.confident_by_evidence(groups[concept.concept_id]) else "low")
        assert {inquiry: set(claims) for inquiry, claims in view.resolved_claims.items()} == oracles.resolved_claims_of(records)
        assert all(list(claims) == sorted(claims) for claims in view.resolved_claims.values())

    run(scenario())


@pytest.mark.parametrize("missing", ["last_inquiry", "box", "last_at", "next_at"])
def test_a_snapshot_with_no_inquiry_or_no_schedule_is_not_a_concept_with_evidence_and_is_not_published(missing: str) -> None:
    # no state the fold reaches has one of these without the others; the guard is what keeps a corrupt snapshot out of the view
    whole = {"last_inquiry": ("inq-logic", 3), "box": 2, "last_at": BASE, "next_at": BASE + timedelta(days=1)}
    published = concept_progress("c-a", ConceptSnapshot(state=ConceptState.MET, **whole))
    assert (published.inquiry_id, published.inquiry_version, published.box) == ("inq-logic", 3, 2)
    with pytest.raises(ValueError, match="^a concept with evidence has an inquiry and a schedule$"):
        concept_progress("c-a", ConceptSnapshot(state=ConceptState.MET, **{**whole, missing: None}))
