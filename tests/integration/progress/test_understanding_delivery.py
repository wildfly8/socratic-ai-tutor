"""LRN-I2 through the application layer: understanding from deliveries of `001`'s `QuestionResolved@v2` rows, in any order, with the
`evidence` that intake reads as published (a hedged articulation is not an independent one: GS-ASR-04; independent articulations in
two sessions on two days: GS-LEARN-03). Synthetic data only."""

from __future__ import annotations

import itertools

import pytest

from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.domain.concept import Articulation, ConceptSnapshot, ConceptState, confidence
from socratic_ai_tutor.progress.domain.evidence import Outcome
from tests.integration.progress.harness import World, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import event_records, explained, independent, supported, unverified

CONCEPT = "c-modus-ponens"
HIGH, LOW, NONE = "high", "low", "none"


async def concept_after(*records, concept: str = CONCEPT) -> ConceptSnapshot:
    world = World()
    for record in records:
        await world.consumer.handle(evidence_row(record))
    state = await world.progress()
    assert oracles.j2(state) and oracles.i2_converse(state)  # the state satisfies J of LRN-I2 and holds back nothing the evidence shows
    return state.concept(concept)


@pytest.mark.invariant("LRN-I2", "integration")
def test_independent_articulations_in_two_sessions_on_two_days_make_the_concept_understood_whatever_the_delivery_order() -> None:
    async def scenario() -> None:
        records = [supported("e1", 0), independent("e2", 1, session="sess-1"), independent("e3", 25, session="sess-2")]
        for order in itertools.permutations(records):
            snapshot = await concept_after(*order)
            assert snapshot.state is ConceptState.UNDERSTOOD and confidence(snapshot).value == HIGH, [r.event_id for r in order]

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_two_independent_articulations_in_one_session_or_on_one_day_are_not_understanding() -> None:
    async def scenario() -> None:
        one_session = [independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-1")]
        one_day = [independent("e1", 1, session="sess-1"), independent("e2", 2, session="sess-2")]
        for records in (one_session, one_day):
            for order in itertools.permutations(records):
                assert (await concept_after(*order)).state is ConceptState.PRACTICING, [r.event_id for r in order]

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_a_hedged_articulation_published_as_unverified_never_counts_toward_understanding() -> None:
    async def scenario() -> None:
        records = [independent("e1", 1, session="sess-1"), unverified("e2", 25, session="sess-2")]
        for order in itertools.permutations(records):
            snapshot = await concept_after(*order)
            assert snapshot.state is ConceptState.PRACTICING, [r.event_id for r in order]
            assert snapshot.indep_sessions == {"sess-1"}  # the hedged one is not among the independent articulations
        row = evidence_row(unverified("e2", 25, session="sess-2"))  # what 001 publishes: articulated, with a doubtful grade
        assert row.payload["grade"] == "Doubtful" and row.payload["outcome"] == "Articulated" and row.payload["evidence"] == "Unverified"
        world = World()
        assert (await world.consumer.handle(row)).handled is Handled.APPLIED
        assert (await world.progress()).evidence[("e2", CONCEPT)].evidence.outcome is Outcome.UNVERIFIED

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_an_unverified_record_neither_promotes_nor_demotes_nor_lowers_the_confidence() -> None:
    async def scenario() -> None:
        understood = [independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")]
        for order in itertools.permutations([*understood, unverified("e3", 49, session="sess-3")]):
            snapshot = await concept_after(*order)
            assert snapshot.state is ConceptState.UNDERSTOOD and confidence(snapshot).value == HIGH, [r.event_id for r in order]
        only_unverified = await concept_after(unverified("e1", 1), unverified("e2", 25, session="sess-2"))
        assert only_unverified.state is ConceptState.MET and only_unverified.last_articulation is None
        assert confidence(only_unverified).value == LOW and only_unverified.box == 1  # met, never articulated: low, and the box did not move

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_an_explanation_or_supported_articulation_dated_last_demotes_and_a_later_independent_one_restores() -> None:
    async def scenario() -> None:
        base = [supported("e0", 0), independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")]
        for later, articulation in ((explained("e3", 49), Articulation.EXPLAINED), (supported("e3", 49), Articulation.SUPPORTED)):
            assert (await concept_after(*base)).state is ConceptState.UNDERSTOOD
            demoted = await concept_after(*base, later)
            assert demoted.state is ConceptState.PRACTICING and demoted.last_articulation is articulation and confidence(demoted).value == LOW
            assert (await concept_after(later, *base)).state is ConceptState.PRACTICING  # delivered first, dated last
            again = independent("e4", 73, session="sess-3")
            assert (await concept_after(*base, later, again)).state is ConceptState.UNDERSTOOD
            assert (await concept_after(again, later, *reversed(base))).state is ConceptState.UNDERSTOOD

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_the_concepts_of_one_resolved_question_are_understood_independently_of_each_other() -> None:
    async def scenario() -> None:
        world = World()
        first = event_records("e1", Outcome.INDEPENDENT, ("c-modus-ponens", "c-valid-argument"), session="sess-1", hours=1)
        second = event_records("e2", Outcome.INDEPENDENT, ("c-modus-ponens",), session="sess-2", hours=25)
        from tests.integration.progress.harness import event_row
        for event in (first, second):
            await world.consumer.handle(event_row(list(event)))
        state = await world.progress()
        assert oracles.j2(state) and oracles.i2_converse(state)
        assert state.concept("c-modus-ponens").state is ConceptState.UNDERSTOOD  # two sessions on two days
        assert state.concept("c-valid-argument").state is ConceptState.PRACTICING  # one session

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_a_concept_that_was_only_explained_is_met_with_a_low_confidence_and_one_that_was_never_met_has_none() -> None:
    async def scenario() -> None:
        explained_only = await concept_after(explained("e1", 1))
        assert explained_only.state is ConceptState.MET and explained_only.last_articulation is Articulation.EXPLAINED
        assert confidence(explained_only).value == LOW
        world = World()
        assert confidence((await world.progress()).concept("c-never-met")).value == NONE

    run(scenario())
