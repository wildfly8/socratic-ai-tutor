"""`LearnerProgress`: the aggregate of invariants.md (ApplyEvidence, ApplySession, Purge, due reviews, claims resolved, rehydration)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.progress.domain.concept import UNSEEN, ConceptState, fold
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.progress import (
    AppliedEvidence,
    AppliedSession,
    ApplyResult,
    DueConcept,
    LearnerProgress,
)
from tests.property.progress.strategies import (
    LEARNER,
    at,
    evidence,
    explained,
    independent,
    progress_of,
    session_fact,
    supported,
    unverified,
)

IND = Outcome.INDEPENDENT


def test_a_new_learner_has_nothing() -> None:
    state = LearnerProgress(LEARNER)
    assert (state.learner_id, state.version, state.reports) == (LEARNER, 0, ())
    assert dict(state.evidence) == {} and dict(state.sessions) == {} and dict(state.concepts) == {}
    assert state.concept("c-modus-ponens") == UNSEEN and state.due(at(0), 2) == () and dict(state.resolved_claims()) == {}


@pytest.mark.parametrize("bad", ["", "has space", None, 5])
def test_a_learner_id_is_a_short_identifier(bad: object) -> None:
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        LearnerProgress(bad)  # type: ignore[arg-type]


def test_the_collections_of_a_state_cannot_be_changed_in_place() -> None:
    state = progress_of(independent("evt-1"), session_fact("close-1"))
    for collection in (state.evidence, state.sessions, state.concepts):
        with pytest.raises(TypeError):
            collection["x"] = None  # type: ignore[index]


def test_applying_new_evidence_records_it_with_its_version_and_folds_the_concept() -> None:
    first, second = supported("evt-1", 0), independent("evt-2", 1)
    state, result = LearnerProgress(LEARNER).apply_evidence(first)
    assert result is ApplyResult.APPLIED and state.version == 1
    state, result = state.apply_evidence(second)
    assert result is ApplyResult.APPLIED and state.version == 2
    assert dict(state.evidence) == {("evt-1", "c-modus-ponens"): AppliedEvidence(first, 1),
                                    ("evt-2", "c-modus-ponens"): AppliedEvidence(second, 2)}
    assert state.concept("c-modus-ponens") == fold([first, second])
    assert state.concepts["c-modus-ponens"].state is ConceptState.PRACTICING


def test_the_original_state_is_untouched_by_an_application() -> None:
    before = LearnerProgress(LEARNER)
    after, _ = before.apply_evidence(independent("evt-1"))
    assert before.version == 0 and dict(before.evidence) == {} and after is not before


def test_a_duplicate_changes_nothing_and_is_reported() -> None:
    state = progress_of(supported("evt-1", 0), independent("evt-2", 1))
    again, result = state.apply_evidence(independent("evt-2", 1))
    assert result is ApplyResult.DUPLICATE and again is state


def test_the_same_key_with_other_content_changes_nothing_and_is_a_conflict() -> None:
    state = progress_of(supported("evt-1", 0), independent("evt-2", 1))
    again, result = state.apply_evidence(explained("evt-2", 1))
    assert result is ApplyResult.CONFLICT and again is state
    assert state.evidence[("evt-2", "c-modus-ponens")].evidence.outcome is IND


def test_a_conflict_is_any_difference_of_the_record() -> None:
    state = progress_of(independent("evt-2", 1))
    for other in (independent("evt-2", 2), independent("evt-2", 1, session="sess-9"), independent("evt-2", 1, inquiry="inq-other"),
                  independent("evt-2", 1, version=2), independent("evt-2", 1, claim="claim-9"), unverified("evt-2", 1)):
        assert state.apply_evidence(other)[1] is ApplyResult.CONFLICT


def test_two_concepts_of_one_event_are_two_records_with_their_own_versions() -> None:
    a, b = independent("evt-1", 1, concept="c-a"), independent("evt-1", 1, concept="c-b")
    state = progress_of(a, b)
    assert state.version == 2 and set(state.evidence) == {("evt-1", "c-a"), ("evt-1", "c-b")}
    assert state.apply_evidence(a)[1] is ApplyResult.DUPLICATE and state.apply_evidence(b)[1] is ApplyResult.DUPLICATE
    assert sorted(state.concepts) == ["c-a", "c-b"]


# --- LRN-I1: order independence ------------------------------------------------------------------------------------------


def test_a_late_record_that_precedes_an_earlier_articulation_is_folded_before_it() -> None:
    late_first = supported("evt-1", 0)
    state = progress_of(independent("evt-2", 5), late_first)  # the earlier record arrives after the later one
    assert state.concept("c-modus-ponens") == fold([late_first, independent("evt-2", 5)])
    assert state.concept("c-modus-ponens").last_key == (at(5), "evt-2", "c-modus-ponens")
    assert state.concept("c-modus-ponens").last_at == at(5)


def test_two_records_with_the_same_time_give_the_same_state_in_either_arrival_order() -> None:
    first, second = independent("evt-a", 5), explained("evt-b", 5)
    forward, backward = progress_of(first, second), progress_of(second, first)
    assert forward.concepts == backward.concepts
    assert forward.concept("c-modus-ponens").box == 1
    assert forward.concept("c-modus-ponens").last_key == (at(5), "evt-b", "c-modus-ponens")


def test_the_last_key_after_a_late_record_stays_the_maximum_key() -> None:
    state = progress_of(independent("evt-2", 5), supported("evt-1", 0))
    assert state.concept("c-modus-ponens").last_key == (at(5), "evt-2", "c-modus-ponens")
    state, _ = state.apply_evidence(independent("evt-3", 3))  # between the two: again a late record
    assert state.concept("c-modus-ponens").last_key == (at(5), "evt-2", "c-modus-ponens")
    state, _ = state.apply_evidence(supported("evt-4", 9))  # later than everything: the incremental path
    assert state.concept("c-modus-ponens").last_key == (at(9), "evt-4", "c-modus-ponens")
    assert state.concept("c-modus-ponens") == fold([record.evidence for record in state.evidence.values()])


def test_a_record_equal_in_time_to_the_last_one_but_later_by_id_takes_the_incremental_path() -> None:
    state = progress_of(independent("evt-a", 5))
    state, _ = state.apply_evidence(explained("evt-b", 5))
    assert state.concept("c-modus-ponens").last_key == (at(5), "evt-b", "c-modus-ponens") and state.concept("c-modus-ponens").box == 1


def test_concepts_do_not_touch_each_other() -> None:
    state = progress_of(supported("evt-1", 0), supported("evt-2", 1, concept="c-fallacy"), independent("evt-3", 2, concept="c-fallacy"))
    assert state.concept("c-modus-ponens").box == 1 and state.concept("c-fallacy").box == 2
    assert sorted(state.concepts) == ["c-fallacy", "c-modus-ponens"]


def test_progress_is_kept_per_concept_across_inquiries_and_their_versions() -> None:
    state = progress_of(supported("evt-1", 0, inquiry="inq-a", version=1), independent("evt-2", 1, inquiry="inq-b", version=2))
    concept = state.concept("c-modus-ponens")
    assert concept.box == 2 and concept.last_inquiry == ("inq-b", 2)


# --- the claims resolved ---------------------------------------------------------------------------------------------------


def test_the_claims_resolved_are_the_distinct_pairs_of_inquiry_and_claim_whatever_the_outcome() -> None:
    state = progress_of(
        independent("e1", 0, inquiry="inq-a", claim="c1"), explained("e2", 1, inquiry="inq-a", claim="c1", concept="c-other"),
        supported("e3", 2, inquiry="inq-a", claim="c2"), unverified("e4", 3, inquiry="inq-b", claim="c1"))
    assert dict(state.resolved_claims()) == {"inq-a": frozenset({"c1", "c2"}), "inq-b": frozenset({"c1"})}


def test_the_versions_of_an_inquiry_resolve_into_one_set_of_claims() -> None:
    state = progress_of(independent("e1", 0, inquiry="inq-a", claim="c1", version=1), independent("e2", 1, inquiry="inq-a", claim="c2", version=2))
    assert dict(state.resolved_claims()) == {"inq-a": frozenset({"c1", "c2"})}


# --- session facts ----------------------------------------------------------------------------------------------------------


def test_applying_a_session_fact_is_set_semantics_like_evidence() -> None:
    fact = session_fact("close-1", seconds=540)
    state, result = LearnerProgress(LEARNER).apply_session(fact)
    assert result is ApplyResult.APPLIED and state.version == 1 and dict(state.sessions) == {"close-1": AppliedSession(fact, 1)}
    again, result = state.apply_session(fact)
    assert result is ApplyResult.DUPLICATE and again is state
    conflicting, result = state.apply_session(session_fact("close-1", seconds=541))
    assert result is ApplyResult.CONFLICT and conflicting is state


def test_evidence_and_session_facts_share_one_gapless_version() -> None:
    state = progress_of(independent("evt-1"), session_fact("close-1"), independent("evt-2", 1), session_fact("close-2", hours=2))
    assert state.version == 4
    versions = sorted([a.seq for a in state.evidence.values()] + [a.seq for a in state.sessions.values()])
    assert versions == [1, 2, 3, 4]


def test_a_session_fact_does_not_touch_any_concept() -> None:
    state = progress_of(independent("evt-1"))
    after, _ = state.apply_session(session_fact("close-1"))
    assert after.concepts == state.concepts and dict(after.resolved_claims()) == dict(state.resolved_claims())


# --- as_of, rehydration, purge --------------------------------------------------------------------------------------------


def test_as_of_keeps_what_was_applied_up_to_that_version_and_recomputes_the_concepts() -> None:
    state = progress_of(independent("evt-2", 5), session_fact("close-1"), supported("evt-1", 0), independent("evt-3", 9))
    earlier = state.as_of(2)
    assert earlier.version == 2 and sorted(earlier.evidence) == [("evt-2", "c-modus-ponens")] and sorted(earlier.sessions) == ["close-1"]
    assert earlier.concept("c-modus-ponens") == fold([independent("evt-2", 5)])
    assert state.as_of(4) == replace(state, reports=())
    assert state.as_of(0) == LearnerProgress(LEARNER)


def test_as_of_refuses_a_version_the_learner_has_not_reached() -> None:
    state = progress_of(independent("evt-1"))
    for bad in (-1, 2, True, 1.0, None):
        with pytest.raises(ValueError, match="^as_of is a version this learner has reached$"):
            state.as_of(bad)  # type: ignore[arg-type]


def test_rehydration_recomputes_the_snapshot_from_the_stored_records() -> None:
    state = progress_of(independent("evt-2", 5), session_fact("close-1"), supported("evt-1", 0), independent("evt-3", 30, session="sess-2"))
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.sessions.values())
    assert rebuilt == state  # O4: replaying what is stored yields the stored state
    assert LearnerProgress.rehydrate(LEARNER, reversed(list(state.evidence.values())), state.sessions.values()) == state


def test_rehydration_keeps_the_stored_reports_in_their_order() -> None:
    state, first = progress_of(independent("evt-1")).render_report()
    state, second = state.apply_evidence(independent("evt-2", 1))[0].render_report()
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.sessions.values(), [first, second])
    assert rebuilt.reports == (first, second) and rebuilt == state
    assert LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.sessions.values()).reports == ()


def test_rehydration_of_nothing_is_a_new_learner() -> None:
    assert LearnerProgress.rehydrate(LEARNER, [], []) == LearnerProgress(LEARNER)


def test_rehydration_refuses_versions_that_are_not_gapless_and_unique() -> None:
    first, second = AppliedEvidence(independent("evt-1"), 1), AppliedEvidence(independent("evt-2", 1), 3)
    with pytest.raises(ValueError, match="^the stored versions are not 1 to n without gaps or repeats$"):
        LearnerProgress.rehydrate(LEARNER, [first, second], [])
    with pytest.raises(ValueError, match="^the stored versions are not 1 to n without gaps or repeats$"):
        LearnerProgress.rehydrate(LEARNER, [first], [AppliedSession(session_fact("close-1"), 1)])
    with pytest.raises(ValueError, match="^the stored records repeat an event and a concept$"):
        LearnerProgress.rehydrate(LEARNER, [first, AppliedEvidence(independent("evt-1", 2), 2)], [])
    with pytest.raises(ValueError, match="^the stored records repeat a session fact$"):
        LearnerProgress.rehydrate(LEARNER, [], [AppliedSession(session_fact("close-1"), 1), AppliedSession(session_fact("close-1", seconds=1), 2)])


def test_purge_returns_the_learner_to_the_beginning_reports_included() -> None:
    state = progress_of(independent("evt-1"), session_fact("close-1"))
    state, _ = state.render_report()
    purged = state.purge()
    assert purged == LearnerProgress(LEARNER) and purged.reports == ()
    again, result = purged.apply_evidence(independent("evt-1"))  # a redelivery after a purge is new again here: the gate stops it
    assert result is ApplyResult.APPLIED and again.version == 1


# --- due reviews (FR-LRN-4) ---------------------------------------------------------------------------------------------


def test_a_concept_is_due_when_its_next_review_time_has_come() -> None:
    state = progress_of(supported("evt-1", 0), independent("evt-2", 1))  # box 2: due at hour 25
    assert state.due(at(24.99), 2) == ()
    assert state.due(at(25), 2) == (DueConcept("c-modus-ponens", at(25)),)  # the boundary: due at the very time
    assert state.due(at(1000), 2) == (DueConcept("c-modus-ponens", at(25)),)


def test_due_concepts_come_most_overdue_first_ties_by_concept_and_at_most_the_limit() -> None:
    state = progress_of(
        supported("evt-1", 3, concept="c-dog"), supported("evt-2", 1, concept="c-calm"), supported("evt-3", 1, concept="c-brave"),
        supported("evt-4", 2, concept="c-moon"),
    )
    now = at(10)
    assert [c.concept_id for c in state.due(now, 10)] == ["c-brave", "c-calm", "c-moon", "c-dog"]
    assert [c.concept_id for c in state.due(now, 2)] == ["c-brave", "c-calm"]
    assert [c.concept_id for c in state.due(now, 1)] == ["c-brave"] and state.due(now, 0) == ()


def test_due_refuses_a_negative_limit_and_a_time_that_is_not_utc() -> None:
    state = progress_of(independent("evt-1"))
    for bad in (-1, True, 1.5, None):
        with pytest.raises(ValueError, match="^limit is a non-negative integer$"):
            state.due(at(1), bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^now is a UTC time$"):
        state.due(at(1).replace(tzinfo=None), 2)


def test_understood_concepts_are_reviewed_too() -> None:
    state = progress_of(independent("evt-2", 1, session="sess-1"), independent("evt-3", 25, session="sess-2"))
    assert state.concept("c-modus-ponens").state is ConceptState.UNDERSTOOD
    assert state.due(at(25) + timedelta(days=2), 2) == (DueConcept("c-modus-ponens", at(25) + timedelta(days=2)),)


def test_the_evidence_helper_builds_what_the_aggregate_applies() -> None:
    record = evidence("evt-1", Outcome.SUPPORTED, concept="c-x", session="sess-2", hours=3, inquiry="inq-y", version=2, claim="claim-z")
    assert (record.event_id, record.concept_id, record.session_id, record.inquiry_id, record.inquiry_version, record.claim_id) == \
        ("evt-1", "c-x", "sess-2", "inq-y", 2, "claim-z")
    assert record.occurred_at == at(3) and record.outcome is Outcome.SUPPORTED
