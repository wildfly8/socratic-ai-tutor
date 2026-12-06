"""The fold F of one concept (invariants.md "The model", LRN-D1 to LRN-D3, LRN-D14, LRN-D15): the concrete examples the spec names.

Each rule of F has its example here, and each boundary (the cap of box 5, two sessions on two days, the confidence) its pair of
cases.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.progress.domain.concept import (
    BOX_INTERVAL_DAYS,
    MAX_BOX,
    UNSEEN,
    Articulation,
    ConceptSnapshot,
    ConceptState,
    Confidence,
    confidence,
    fold,
    step,
)
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome
from tests.property.progress.strategies import at, explained, independent, local_day_of, supported, unverified

IND, U, S, X = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.EXPLAINED


def after(*records: Evidence) -> ConceptSnapshot:
    concept = UNSEEN
    for record in records:
        concept = step(concept, record)
    return concept


def test_the_unseen_concept_has_no_state_box_or_schedule() -> None:
    assert ConceptSnapshot() == UNSEEN
    assert (UNSEEN.state, UNSEEN.box, UNSEEN.last_at, UNSEEN.next_at, UNSEEN.last_key) == (ConceptState.UNSEEN, None, None, None, None)
    assert UNSEEN.indep_sessions == frozenset() and UNSEEN.indep_days == frozenset()
    assert UNSEEN.last_articulation is None and UNSEEN.last_inquiry is None


def test_the_intervals_are_zero_one_two_four_and_seven_days_for_boxes_one_to_five() -> None:
    assert BOX_INTERVAL_DAYS == (0, 1, 2, 4, 7) and MAX_BOX == 5


def test_the_states_and_the_articulations_have_the_names_of_the_model() -> None:
    assert [s.value for s in ConceptState] == ["Unseen", "Met", "Practicing", "Understood"]
    assert [a.value for a in Articulation] == ["Independent", "Supported", "Explained"]
    assert [c.value for c in Confidence] == ["none", "low", "high"]


# --- meeting a concept ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", [U, S, X])
def test_a_record_that_does_not_put_the_concept_into_words_makes_an_unseen_concept_met_in_box_one_due_at_once(outcome: Outcome) -> None:
    concept = step(UNSEEN, Evidence("evt-1", "c-modus-ponens", "sess-1", "inq-logic", 3, "claim-2", outcome, at(2), local_day_of(at(2))))
    assert concept.state is ConceptState.MET and concept.box == 1
    assert concept.last_at == concept.next_at == at(2)  # box 1 has a zero-day interval
    assert concept.last_key == (at(2), "evt-1", "c-modus-ponens") and concept.last_inquiry == ("inq-logic", 3)
    assert concept.indep_sessions == frozenset() and concept.indep_days == frozenset()


def test_the_first_independent_record_makes_a_concept_practicing_in_box_two_due_in_a_day() -> None:
    concept = after(independent("evt-1", 1))
    assert (concept.state, concept.box) == (ConceptState.PRACTICING, 2)
    assert concept.last_at == at(1) and concept.next_at == at(1) + timedelta(days=1)
    assert concept.last_articulation is Articulation.INDEPENDENT
    assert concept.indep_sessions == frozenset({"sess-1"}) and concept.indep_days == frozenset({local_day_of(at(1))})


def test_the_inquiry_of_a_concept_is_that_of_its_last_record() -> None:
    concept = after(supported("evt-1", 0, inquiry="inq-a", version=1), independent("evt-2", 1, inquiry="inq-b", version=4))
    assert concept.last_inquiry == ("inq-b", 4)
    assert step(concept, unverified("evt-3", 2, inquiry="inq-c", version=2)).last_inquiry == ("inq-c", 2)


# --- LRN-I2: understanding takes two sessions on two days ----------------------------------------------------------------


def test_two_independent_records_in_two_sessions_on_one_day_do_not_make_the_concept_understood() -> None:
    concept = after(independent("e1", 1, session="sess-1"), independent("e2", 2, session="sess-2"))
    assert concept.state is ConceptState.PRACTICING
    assert len(concept.indep_sessions) == 2 and len(concept.indep_days) == 1


def test_two_independent_records_in_one_session_on_two_days_do_not_make_the_concept_understood() -> None:
    # a session that runs past midnight: one session, two local days
    concept = after(independent("e1", 23, session="sess-1"), independent("e2", 25, session="sess-1"))
    assert len(concept.indep_days) == 2 and len(concept.indep_sessions) == 1
    assert concept.state is ConceptState.PRACTICING


def test_independent_records_in_two_sessions_on_two_days_make_the_concept_understood() -> None:
    concept = after(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"))
    assert concept.state is ConceptState.UNDERSTOOD and concept.box == 3
    assert len(concept.indep_sessions) == 2 and len(concept.indep_days) == 2


def test_the_two_counts_are_both_needed_whichever_record_comes_second() -> None:
    # three sessions on one day, then one more session on the next day: understood only at the fourth record
    records = [independent(f"e{n}", n, session=f"sess-{n}") for n in (1, 2, 3)]
    assert after(*records).state is ConceptState.PRACTICING
    assert after(*records, independent("e4", 25, session="sess-4")).state is ConceptState.UNDERSTOOD


def test_a_doubtful_record_does_not_count_toward_understanding() -> None:
    concept = after(independent("e1", 1, session="sess-1"), unverified("e2", 25, session="sess-2"))
    assert concept.state is ConceptState.PRACTICING
    assert concept.indep_sessions == frozenset({"sess-1"}) and concept.indep_days == frozenset({local_day_of(at(1))})
    assert concept.last_articulation is Articulation.INDEPENDENT


def test_an_unverified_record_on_an_understood_concept_neither_demotes_nor_changes_the_box() -> None:
    understood = after(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"))
    concept = step(understood, unverified("e3", 49, session="sess-3"))
    assert (concept.state, concept.box, concept.last_articulation) == (ConceptState.UNDERSTOOD, 3, Articulation.INDEPENDENT)
    assert concept.indep_sessions == understood.indep_sessions and concept.indep_days == understood.indep_days
    assert concept.last_at == at(49) and concept.next_at == at(49) + timedelta(days=2)  # the schedule step still runs
    assert concept.last_key == (at(49), "e3", "c-modus-ponens")


def test_a_supported_record_demotes_an_understood_concept_and_keeps_its_box() -> None:
    understood = after(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"))
    concept = step(understood, supported("e3", 49, session="sess-3"))
    assert (concept.state, concept.box, concept.last_articulation) == (ConceptState.PRACTICING, 3, Articulation.SUPPORTED)
    assert concept.indep_sessions == understood.indep_sessions  # a supported record is not independent evidence


def test_an_explained_record_demotes_an_understood_concept_and_resets_the_box() -> None:
    understood = after(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"))
    concept = step(understood, explained("e3", 49))
    assert (concept.state, concept.box, concept.last_articulation) == (ConceptState.PRACTICING, 1, Articulation.EXPLAINED)
    assert concept.next_at == at(49)  # box 1: due again at once
    assert concept.indep_sessions == understood.indep_sessions and concept.indep_days == understood.indep_days


def test_an_understood_concept_that_is_put_into_words_independently_again_is_understood_again() -> None:
    concept = after(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"), explained("e3", 49),
                    independent("e4", 73, session="sess-3"))
    assert concept.state is ConceptState.UNDERSTOOD and concept.box == 2


def test_a_concept_never_put_into_words_alone_stays_met_whatever_follows() -> None:
    for outcome in (S, X, U):
        concept = after(supported("e1", 0), Evidence("e2", "c-modus-ponens", "sess-1", "inq-logic", 1, "claim-1", outcome, at(1), local_day_of(at(1))))
        assert concept.state is ConceptState.MET, outcome


def test_a_supported_record_after_an_independent_one_leaves_the_concept_practicing_in_the_same_box() -> None:
    concept = after(independent("e1", 1), supported("e2", 2))
    assert concept.state is ConceptState.PRACTICING and concept.box == 2


def test_an_explained_record_after_an_independent_one_leaves_the_concept_practicing_in_box_one() -> None:
    concept = after(independent("e1", 1), explained("e2", 2))
    assert concept.state is ConceptState.PRACTICING and concept.box == 1


# --- LRN-D15: the confidence ----------------------------------------------------------------------------------------------


def test_the_confidence_is_none_for_an_unseen_concept_and_low_for_one_with_only_unverified_evidence() -> None:
    assert confidence(UNSEEN) is Confidence.NONE
    assert confidence(after(unverified("e1", 1))) is Confidence.LOW
    assert after(unverified("e1", 1)).last_articulation is None


@pytest.mark.parametrize("records,expected", [
    ([independent("e1", 1)], Confidence.HIGH),
    ([independent("e1", 1), unverified("e2", 2)], Confidence.HIGH),
    ([independent("e1", 1), supported("e2", 2)], Confidence.LOW),
    ([independent("e1", 1), explained("e2", 2)], Confidence.LOW),
    ([explained("e1", 1), independent("e2", 2)], Confidence.HIGH),
    ([supported("e1", 1)], Confidence.LOW),
])
def test_the_confidence_is_high_exactly_when_the_latest_verified_record_is_independent(records: list[Evidence], expected: Confidence) -> None:
    assert confidence(after(*records)) is expected


# --- LRN-I3: boxes and the schedule ----------------------------------------------------------------------------------------


def test_six_independent_records_stay_in_box_five_and_the_interval_is_seven_days() -> None:
    concept = after(*[independent(f"evt-{n}", n) for n in range(1, 7)])
    assert concept.box == 5 and concept.next_at == concept.last_at + timedelta(days=7)


@pytest.mark.parametrize("records,box,days", [(0, 1, 0), (1, 2, 1), (2, 3, 2), (3, 4, 4), (4, 5, 7)])
def test_the_interval_of_each_box(records: int, box: int, days: int) -> None:
    concept = after(supported("evt-0", 0), *[independent(f"evt-{n}", n) for n in range(1, records + 1)])
    assert concept.box == box
    assert concept.next_at - concept.last_at == timedelta(days=days)


def test_the_next_review_time_comes_from_the_new_box_not_the_old_one() -> None:
    concept = after(supported("evt-0", 0), independent("evt-1", 1))  # box 1 -> 2
    assert concept.next_at == at(1) + timedelta(days=1)
    reset = step(after(*[supported("evt-0", 0)] + [independent(f"evt-{n}", n) for n in range(1, 5)]), explained("evt-9", 9))
    assert reset.box == 1 and reset.next_at == at(9)  # from box 5 back to box 1: not seven days


def test_an_explained_record_resets_to_box_one_whatever_the_box_was() -> None:
    concept = after(supported("evt-0", 0), *[independent(f"evt-{n}", n) for n in range(1, 5)])
    assert concept.box == 5
    assert step(concept, explained("evt-9", 9)).box == 1


@pytest.mark.parametrize("outcome", [S, U])
def test_supported_and_unverified_records_keep_the_box(outcome: Outcome) -> None:
    concept = after(supported("evt-0", 0), independent("evt-1", 1), independent("evt-2", 2))
    assert concept.box == 3
    assert step(concept, Evidence("evt-3", "c-modus-ponens", "sess-1", "inq-logic", 1, "claim-1", outcome, at(3), local_day_of(at(3)))).box == 3


@pytest.mark.parametrize("outcome,state,box,articulation", [
    (IND, ConceptState.PRACTICING, 2, Articulation.INDEPENDENT),
    (U, ConceptState.MET, 1, None),
    (S, ConceptState.MET, 1, Articulation.SUPPORTED),
    (X, ConceptState.MET, 1, Articulation.EXPLAINED),
])
def test_the_first_record_of_an_unseen_concept_is_first_a_meeting(outcome: Outcome, state: ConceptState, box: int,
                                                                  articulation: Articulation | None) -> None:
    concept = step(UNSEEN, Evidence("evt-1", "c-modus-ponens", "sess-1", "inq-logic", 1, "claim-1", outcome, at(4), local_day_of(at(4))))
    assert (concept.state, concept.box, concept.last_articulation) == (state, box, articulation)
    assert concept.last_at == at(4) and concept.next_at == at(4) + timedelta(days=BOX_INTERVAL_DAYS[box - 1])


# --- the fold --------------------------------------------------------------------------------------------------------------


def test_the_fold_of_nothing_is_the_unseen_concept() -> None:
    assert fold([]) == UNSEEN


def test_the_fold_puts_the_records_in_canonical_order_whatever_the_order_given() -> None:
    records = [supported("e1", 0), independent("e2", 1, session="sess-1"), independent("e3", 25, session="sess-2")]
    expected = after(*records)
    for order in ([2, 1, 0], [1, 0, 2], [2, 0, 1], [0, 2, 1]):
        assert fold([records[i] for i in order]) == expected


def test_records_with_the_same_time_are_ordered_by_their_event_id_not_by_arrival() -> None:
    first_in_order = independent("evt-a", 5)
    second_in_order = explained("evt-b", 5)
    forward = fold([first_in_order, second_in_order])
    backward = fold([second_in_order, first_in_order])
    assert forward == backward
    assert forward.box == 1 and forward.last_articulation is Articulation.EXPLAINED  # evt-a, then evt-b
    assert forward.last_key == (at(5), "evt-b", "c-modus-ponens")


def test_the_fold_takes_any_iterable_and_leaves_it_alone() -> None:
    records = [independent("evt-2", 1), supported("evt-1", 0)]
    assert fold(iter(records)) == fold(tuple(records)) and [r.event_id for r in records] == ["evt-2", "evt-1"]


def test_a_snapshot_that_was_met_but_has_no_box_is_refused_not_guessed() -> None:
    # not reachable through `step` (the first step of F gives every seen concept box 1); the snapshots of a store are rebuilt, not trusted
    with pytest.raises(ValueError, match="^a concept that has been met has a box$"):
        step(ConceptSnapshot(state=ConceptState.MET), independent("evt-1", 0))
