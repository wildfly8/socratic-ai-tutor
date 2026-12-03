"""The edges of the outcomes domain that the aggregate tests pass over: the boundaries of a number, the whole state that an event leaves (its version and its
time), the identity a value is rebuilt with, the order a collection is kept in, and the guards that each of several conditions must be able to trip alone.
Each case was found by mutation testing the domain (plan.md, "As built and measurements"): a state or a boundary that no test compared whole. Synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from fractions import Fraction as F

import pytest

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import metrics as M
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.canonical import canonical, to_jsonable
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger, SessionFact
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import EndKind, EnrollmentRow, LessonRow, SnapshotTables, SurveyRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.outcomes.domain.words import WordRef
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import answer_for, at, locked_state, owner, receptive_item, synthetic_content

# --- the exposure index ------------------------------------------------------------------------------------------------------------


def test_a_lesson_is_named_by_an_id_and_the_refusal_says_what_was_not_one() -> None:
    with pytest.raises(ValueError, match="^a session id is a short identifier$"):
        SessionFact("not an id")


def test_the_ledger_keeps_its_lessons_in_the_order_of_their_ids_however_they_arrive_and_however_they_are_updated() -> None:
    ledger = ExposureLedger()
    for session_id in ("lesson-c", "lesson-a", "lesson-b"):
        ledger, _ = ledger.started(session_id, frozenset({"w-00"}), frozenset(), at())
    assert [s.session_id for s in ledger.sessions] == ["lesson-a", "lesson-b", "lesson-c"]
    ledger, _ = ledger.closed("lesson-b", at(hours=1))
    ledger, _ = ledger.closed("lesson-d", at(hours=2))  # a close that arrives before its start is a lesson of its own
    assert [s.session_id for s in ledger.sessions] == ["lesson-a", "lesson-b", "lesson-c", "lesson-d"]
    assert [s.closed_at for s in ledger.sessions] == [None, at(hours=1), None, at(hours=2)]


# --- the metrics -----------------------------------------------------------------------------------------------------------------


def survey_row(prices: tuple[int, int, int, int]) -> SurveyRow:
    return SurveyRow("p-1", "end", None, None, None, prices, None)


def test_the_stated_price_range_includes_the_target_when_it_lies_strictly_between_too_cheap_and_too_expensive_whatever_the_middle_answers_are() -> None:
    target = 12_500
    assert M.stated_price_acceptance([survey_row((1_000, 20_000, 25_000, 30_000))], target) == F(1)  # "cheap" above the target: the range is still 1 000 to 30 000
    assert M.stated_price_acceptance([survey_row((1_000, 2_000, 3_000, 12_501))], target) == F(1)
    assert M.stated_price_acceptance([survey_row((12_499, 13_000, 14_000, 15_000))], target) == F(1)
    assert M.stated_price_acceptance([survey_row((12_500, 13_000, 14_000, 15_000))], target) == F(0)  # too cheap is not below the target
    assert M.stated_price_acceptance([survey_row((1_000, 2_000, 3_000, 12_500))], target) == F(0)  # too expensive is not above it
    assert M.stated_price_acceptance([survey_row((20_000, 21_000, 22_000, 23_000))], target) == F(0)


def test_the_nearest_rank_95th_percentile_of_a_hundred_and_five_latencies_is_the_hundredth() -> None:
    """ceil(0.95 * 105) = 100: a divisor of 101 instead of 100 would give the 99th. The ranks of other sizes, worked by hand."""
    assert M.latency_p95(range(1, 106)) == 100
    assert M.latency_p95(range(105, 0, -1)) == 100  # not of the order they come in
    assert M.latency_p95(range(1, 101)) == 95 and M.latency_p95(range(1, 21)) == 19 and M.latency_p95([700]) == 700 and M.latency_p95([]) is None
    assert M.latency_p95([1000, 2000]) == 2000 and M.latency_p95(range(1, 11)) == 10 and M.latency_p95(range(1, 22)) == 20


def lesson(kind: str = "completed", **changes) -> LessonRow:
    base = dict(participant_key="p-1", local_day=date(2027, 1, 18), end_kind=EndKind(kind), child_initiated=True, paused=False,
                resumed_within_7_days=False, resumes=0, resume_mismatches=0, guardian_help=False, invariants_ok=True)
    return LessonRow(**{**base, **changes})


def test_the_dashboard_shows_the_resumption_rate_of_the_paused_lessons() -> None:
    tables = SnapshotTables(
        enrollments=(EnrollmentRow("p-1", "A", "typical", "active"),),
        lessons=(lesson(paused=True, resumed_within_7_days=True, resumes=1), lesson(paused=True), lesson(paused=True, resumed_within_7_days=True, resumes=1),
                 lesson()))
    assert M.dashboard(tables, synthetic_content()).resume_rate == F(2, 3)  # two of the three paused lessons were resumed within seven days


# --- the offer's record --------------------------------------------------------------------------------------------------------------


def test_an_offer_is_rebuilt_from_its_record_with_the_child_it_was_made_to() -> None:
    made, closes = at(days=29), at(days=36)
    offer = O.fold([O.OfferRecorded("child-synthetic-1", "terms-1", made, closes, "owner-msg-5")])
    assert offer == O.Offer("child-synthetic-1", "terms-1", made, closes, "owner-msg-5", O.OfferStatus.OPEN, None, None)
    accepted = O.fold([O.OfferRecorded("child-synthetic-1", "terms-1", made, closes, "owner-msg-5"), O.AcceptanceImported("billing-1", at(days=30))])
    assert (accepted.child_id, accepted.status, accepted.resolved_at, accepted.billing_ref) == ("child-synthetic-1", O.OfferStatus.ACCEPTED, at(days=30), "billing-1")


# --- the protocol -----------------------------------------------------------------------------------------------------------------


def test_the_analysis_plan_is_usable_from_one_draw_and_from_one_percent_to_ninety_nine() -> None:
    content = synthetic_content()

    def with_plan(**changes) -> tuple[str, ...]:
        return dataclasses.replace(content, analysis=dataclasses.replace(content.analysis, **changes)).lock_problems()

    for draws in (1, 2, 2000):
        assert with_plan(draws=draws) == ()
    for percent in (1, 50, 99):
        assert with_plan(interval_percent=percent) == ()
    for draws in (0, -1):
        assert with_plan(draws=draws) == ("analysis_invalid",)
    for percent in (0, 100, -5, 101):
        assert with_plan(interval_percent=percent) == ("analysis_invalid",)


@pytest.mark.parametrize("arms, usable", [
    (tuple("AABB"), True), (tuple("ABBX"), False), (tuple("XXBB"), False), (tuple("AAXX"), False), (tuple("ABAB"), True), (tuple("aabb"), False),
])
def test_a_block_holds_two_of_each_arm_and_nothing_else(arms, usable) -> None:
    assert P.balanced(arms, 4) is usable


def test_a_protocol_rebuilt_from_its_log_has_its_id_and_one_version_more_for_each_event() -> None:
    content = synthetic_content()
    edited = dataclasses.replace(content, version=2)
    log = [P.ProtocolDrafted("pilot-synthetic", content), P.ProtocolEdited(edited)]
    locked = P.fold([*log, P.ProtocolLocked(P.content_hash(edited), "owner-msg-1", at())])
    assert (locked.protocol_id, locked.version, locked.content, locked.locked_ref) == ("pilot-synthetic", 3, edited, "owner-msg-1")
    amended = P.fold([*log, P.ProtocolLocked(P.content_hash(edited), "owner-msg-1", at()), P.ProtocolAmended(date(2027, 1, 20), "a holiday moved a day", False)])
    assert amended.version == 4 and amended.amendments == (P.Amendment(date(2027, 1, 20), "a holiday moved a day", False),)
    twice = P.fold([*log, P.ProtocolLocked(P.content_hash(edited), "owner-msg-1", at()), P.ProtocolAmended(date(2027, 1, 20), "one", False),
                    P.ProtocolAmended(date(2027, 1, 21), "two", False), P.ProtocolClosed(at(days=40))])
    assert twice.version == 6 and [a.reason for a in twice.amendments] == ["one", "two"] and twice.status is P.Status.CLOSED


# --- the snapshot ------------------------------------------------------------------------------------------------------------------


def test_a_snapshot_keeps_the_time_it_was_taken_as_a_note_and_not_as_part_of_its_name() -> None:
    tables = SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),))
    one, other = Snapshot.build("hash-p", at(days=30), tables), Snapshot.build("hash-p", at(days=31), tables)
    assert (one.taken_at, other.taken_at) == (at(days=30), at(days=31)) and one.hash == other.hash


# --- the surveys ------------------------------------------------------------------------------------------------------------------


END = {"satisfaction": 4, "would_continue": True, "recommend": 8, "price_too_cheap": 1, "price_cheap": 2, "price_expensive": 3, "price_too_expensive": 4,
       "outside_exposure": False}


def test_the_smallest_price_is_one_and_an_open_answer_may_be_two_thousand_characters_long() -> None:
    assert S.validate(S.END, END) == ()  # prices of 1, 2, 3 and 4: the unit of the target price's currency
    assert S.validate(S.END, {**END, "open_feedback": "x" * 2000}) == ()
    assert S.validate(S.END, {**END, "open_feedback": "x" * 2001}) == ("open_feedback:invalid",)
    assert S.validate(S.END, {**END, "open_feedback": ""}) == ()


def test_the_analysis_row_reads_a_value_only_if_it_has_the_type_of_its_question() -> None:
    odd = {"satisfaction": True, "would_continue": 1, "recommend": "9", "outside_exposure": "yes", "price_too_cheap": 1, "price_cheap": 2,
           "price_expensive": 3, "price_too_expensive": 4}
    assert S.to_row("p-1", S.END, odd) == SurveyRow("p-1", "end", None, None, None, (1, 2, 3, 4), None)  # a boolean is not a number, a number is not a boolean
    assert S.to_row("p-1", S.END, {"would_continue": False, "outside_exposure": True, "recommend": 0}) == SurveyRow("p-1", "end", None, False, 0, None, True)


# --- the decision ------------------------------------------------------------------------------------------------------------------

CONTENT = synthetic_content()
PROTOCOL = locked_state(CONTENT)
Obs = D.Observation
GO = {"SC-OUT-1": Obs(F(7, 10)), "SC-OUT-2a": Obs(F(1)), "SC-OUT-3a": Obs(F(1)), "SC-OUT-3b": Obs(F(17, 20)), "SC-OUT-3c1": Obs(F(1, 20)),
      "SC-OUT-3c2": Obs(F(1, 20)), "SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-5": Obs(F(1, 2)), "SC-OUT-6a": Obs(F(21, 5)), "SC-OUT-6b": Obs(F(4, 5)),
      "SC-OUT-7": Obs(F(0)), "SC-OUT-8": Obs(F(3000)), "SC-OUT-9": Obs(F(3, 20)), "SC-OUT-11": Obs(F(3, 10))}


def test_an_endpoint_that_is_met_is_within_tolerance_even_when_its_threshold_is_zero_and_so_cannot_spoil_a_group_that_is_missed_by_a_little() -> None:
    """The distance of a met endpoint from a threshold of zero is no share of anything, but it is no miss: the group is judged by the endpoint that missed."""
    zero = dataclasses.replace(CONTENT, endpoints=tuple(dataclasses.replace(e, threshold=F(0)) if e.endpoint_id == "SC-OUT-6a" else e for e in CONTENT.endpoints))
    numbers = {**GO, "SC-OUT-6a": Obs(F(3)), "SC-OUT-6b": Obs(F(78, 100))}  # 6a is met (3 >= 0); 6b is 2.5 % below its threshold
    assert D.evaluate(zero, numbers) == D.RuleOutcome(D.Result.GO, (), ("SC-OUT-6",), True)


def constant_analysis(request: D.AnalysisInput) -> D.AnalysisOutput:
    """An analysis that cannot tell one snapshot from another: only the guards of `reproduces` can."""
    return D.AnalysisOutput("constant-analysis", dict(GO))


def test_each_of_the_three_references_of_a_decision_is_checked_on_its_own_when_the_analysis_cannot_tell_the_snapshots_apart() -> None:
    snapshot = Snapshot.build(PROTOCOL.locked_hash, at(days=30), SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),)))
    issued = D.decide(D.AcceptanceDecisions(), D.Issue(PROTOCOL, snapshot, constant_analysis, owner(OwnerAction.ISSUE_DECISION, "owner-msg-9"), at(days=40)))
    assert not isinstance(issued, Rejection)
    decision = issued[0].decision
    assert D.reproduces(decision, PROTOCOL, snapshot, constant_analysis)
    other_snapshot = Snapshot.build(PROTOCOL.locked_hash, at(days=41), SnapshotTables(enrollments=(EnrollmentRow("p-2", "B", "typical", "completed"),)))
    assert other_snapshot.verify() and not D.reproduces(decision, PROTOCOL, other_snapshot, constant_analysis)  # a snapshot with another name
    same_rule_other_protocol = locked_state(synthetic_content(version=2))  # the same rule, another version: another hash
    assert same_rule_other_protocol.locked_hash != PROTOCOL.locked_hash
    assert not D.reproduces(decision, same_rule_other_protocol, snapshot, constant_analysis)  # a protocol with another hash
    assert not D.reproduces(decision, PROTOCOL, dataclasses.replace(snapshot, tables=SnapshotTables()), constant_analysis)  # a snapshot that is not its name


# --- the register ------------------------------------------------------------------------------------------------------------------


def test_a_register_rebuilt_from_its_log_has_its_id_the_strata_it_was_given_and_one_version_more_for_each_event() -> None:
    opened = E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash)
    enrolled = E.Enrolled(1, "child-synthetic-1", "participant-1", "A", "speech_language_difference", 2, at(hours=-1), "owner-msg-1", at())
    register = E.fold([opened, enrolled])
    assert register.register_id == "register-synthetic" and register.protocol_hash == PROTOCOL.locked_hash and register.version == 2
    assert register.enrollments[0].stratum == "speech_language_difference" and register.next_seq == 2
    window = E.fold([opened, enrolled, E.DelayWindowOpened("child-synthetic-1", at(days=21))])
    assert window.version == 3 and window.enrollments[0].window_opened_at == at(days=21) and window.enrollments[0].stratum == "speech_language_difference"
    done = E.fold([opened, enrolled, E.DelayWindowOpened("child-synthetic-1", at(days=21)), E.EnrollmentCompleted("child-synthetic-1", at(days=29))])
    assert done.version == 4 and done.enrollments[0].status is E.EnrollmentStatus.COMPLETED and done.enrollments[0].ended_at == at(days=29)
    left = E.fold([opened, enrolled, E.Withdrawn("child-synthetic-1", "guardian", at(days=3))])
    assert left.version == 3 and left.enrollments[0].withdrawn_reason == "guardian"


# --- the assessment ------------------------------------------------------------------------------------------------------------------


def test_every_event_of_a_session_leaves_the_time_of_that_event_and_one_more_version() -> None:
    items = (receptive_item(0), receptive_item(1))
    clock = at(days=21)
    log: list[A.Event] = [A.Begun("assessment-synthetic-1", "child-synthetic-1", AssessmentKind.PRE, items, clock)]
    state = A.fold(log)
    assert (state.version, state.last_at) == (1, clock)

    def add(event: A.Event) -> None:
        nonlocal state
        log.append(event)
        state = A.evolve(state, event)
        assert (state.version, state.last_at) == (len(log), event.at if hasattr(event, "at") else None), event

    for index, item in enumerate(items):
        clock += timedelta(seconds=10)
        add(A.Prompted(index, item.prompt, clock))
        clock += timedelta(seconds=1)
        add(A.Repeated(index, item.prompt, clock))  # the one repeat that an item may have
        clock += timedelta(seconds=1)
        add(A.ResponseRecorded(answer_for(item, index), clock))
        clock += timedelta(seconds=1)
        add(A.Acknowledged(index, A.ack_text(index), clock))
    clock += timedelta(seconds=5)
    add(A.Ended(clock))
    assert state.status is A.Status.ENDED and A.fold(log) == state
    withdrawn = A.evolve(A.fold(log[:3]), A.Withdrawn("child_stopped", clock))
    assert (withdrawn.version, withdrawn.last_at, withdrawn.status) == (4, clock, A.Status.WITHDRAWN)


# --- the canonical form ----------------------------------------------------------------------------------------------------------------


def test_a_set_of_values_that_cannot_be_ordered_is_ordered_by_their_canonical_text() -> None:
    words = frozenset({WordRef("w-02", 1), WordRef("w-01", 2), WordRef("w-01", 1)})  # dataclasses: their JSON forms are objects, which have no order
    assert to_jsonable(words) == [{"item_id": "w-01", "version": 1}, {"item_id": "w-01", "version": 2}, {"item_id": "w-02", "version": 1}]
    assert canonical(words) == '[{"item_id":"w-01","version":1},{"item_id":"w-01","version":2},{"item_id":"w-02","version":1}]'
    assert canonical(frozenset({"b", "a"})) == '["a","b"]' and canonical(frozenset({2, 10, 1})) == "[1,10,2]"  # by text: "10" comes before "2"
