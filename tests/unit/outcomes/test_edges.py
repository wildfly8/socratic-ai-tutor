"""The edges of the outcomes domain that the aggregate tests pass over: the boundaries of a number, the whole state that an event leaves (its version and
its time), the identity a value is rebuilt with, the order a collection is kept in, and the guards that each of several conditions must be able to trip
alone. Each case was found by mutation testing the domain (plan.md, "As built and measurements"): a state or a boundary that no test compared whole.
Synthetic data only."""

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
from socratic_ai_tutor.outcomes.domain.canonical import canonical, to_jsonable
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger, SessionFact
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import EnrollmentRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import answer_for, at, choice_item, explain_item, locked_state, owner, synthetic_content

WHO = "learner-synthetic-1"

# --- the exposure index ------------------------------------------------------------------------------------------------------------


def test_a_session_is_named_by_an_id_and_the_refusal_says_what_was_not_one() -> None:
    with pytest.raises(ValueError, match="^a session id is a short identifier$"):
        SessionFact("not an id")


def test_the_ledger_keeps_its_sessions_in_the_order_of_their_ids_however_they_arrive_and_however_they_are_updated() -> None:
    ledger = ExposureLedger()
    claims = frozenset({ClaimKey("inq-a1", "c1")})
    for session_id in ("lesson-c", "lesson-a", "lesson-b"):
        ledger, _ = ledger.started(session_id, claims, frozenset(), at())
    assert [s.session_id for s in ledger.sessions] == ["lesson-a", "lesson-b", "lesson-c"]
    ledger, _ = ledger.closed("lesson-b", at(hours=1))
    ledger, _ = ledger.closed("lesson-d", at(hours=2))  # a close that arrives before its start is a session of its own
    assert [s.session_id for s in ledger.sessions] == ["lesson-a", "lesson-b", "lesson-c", "lesson-d"]
    assert [s.closed_at for s in ledger.sessions] == [None, at(hours=1), None, at(hours=2)]


# --- the metrics -----------------------------------------------------------------------------------------------------------------


def test_the_nearest_rank_95th_percentile_of_a_hundred_and_five_latencies_is_the_hundredth() -> None:
    """ceil(0.95 * 105) = 100: a divisor of 101 instead of 100 would give the 99th. The ranks of other sizes, worked by hand."""
    assert M.latency_p95(range(1, 106)) == 100
    assert M.latency_p95(range(105, 0, -1)) == 100  # not of the order they come in
    assert M.latency_p95(range(1, 101)) == 95 and M.latency_p95(range(1, 21)) == 19 and M.latency_p95([700]) == 700 and M.latency_p95([]) is None
    assert M.latency_p95([1000, 2000]) == 2000 and M.latency_p95(range(1, 11)) == 10 and M.latency_p95(range(1, 22)) == 20


# --- the offer's record (dormant) ------------------------------------------------------------------------------------------------------


def test_an_offer_is_rebuilt_from_its_record_with_the_learner_it_was_made_to() -> None:
    made, closes = at(days=29), at(days=36)
    offer = O.fold([O.OfferRecorded(WHO, "terms-1", made, closes, "owner-msg-5")])
    assert offer == O.Offer(WHO, "terms-1", made, closes, "owner-msg-5", O.OfferStatus.OPEN, None, None)
    accepted = O.fold([O.OfferRecorded(WHO, "terms-1", made, closes, "owner-msg-5"), O.AcceptanceImported("billing-1", at(days=30))])
    assert accepted is not None
    assert (accepted.learner_id, accepted.status, accepted.resolved_at, accepted.billing_ref) == (WHO, O.OfferStatus.ACCEPTED, at(days=30), "billing-1")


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
    assert locked is not None
    assert (locked.protocol_id, locked.version, locked.content, locked.locked_ref) == ("pilot-synthetic", 3, edited, "owner-msg-1")
    amended = P.fold([*log, P.ProtocolLocked(P.content_hash(edited), "owner-msg-1", at()), P.ProtocolAmended(date(2027, 1, 20), "a holiday moved a day", False)])
    assert amended is not None
    assert amended.version == 4 and amended.amendments == (P.Amendment(date(2027, 1, 20), "a holiday moved a day", False),)
    twice = P.fold([*log, P.ProtocolLocked(P.content_hash(edited), "owner-msg-1", at()), P.ProtocolAmended(date(2027, 1, 20), "one", False),
                    P.ProtocolAmended(date(2027, 1, 21), "two", False), P.ProtocolClosed(at(days=40))])
    assert twice is not None
    assert twice.version == 6 and [a.reason for a in twice.amendments] == ["one", "two"] and twice.status is P.Status.CLOSED


# --- the snapshot ------------------------------------------------------------------------------------------------------------------


def test_a_snapshot_keeps_the_time_it_was_taken_as_a_note_and_not_as_part_of_its_name() -> None:
    tables = SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),))
    one, other = Snapshot.build("hash-p", at(days=30), tables), Snapshot.build("hash-p", at(days=31), tables)
    assert (one.taken_at, other.taken_at) == (at(days=30), at(days=31)) and one.hash == other.hash


# --- the decision ------------------------------------------------------------------------------------------------------------------

CONTENT = synthetic_content()
PROTOCOL = locked_state(CONTENT)
Obs = D.Observation
GO = {"SC-OUT-1": Obs(F(7, 10)), "SC-OUT-2a": Obs(F(1)), "SC-OUT-3a": Obs(F(1)), "SC-OUT-3b": Obs(F(17, 20)), "SC-OUT-3c1": Obs(F(1, 20)),
      "SC-OUT-3c2": Obs(F(1, 20)), "SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-5": Obs(F(1, 2)), "SC-OUT-6a": Obs(F(21, 5)), "SC-OUT-6b": Obs(F(4, 5)),
      "SC-OUT-7": Obs(F(0)), "SC-OUT-8": Obs(F(3000)), "SC-OUT-9": Obs(F(3, 20))}


def test_an_endpoint_that_is_met_is_within_tolerance_even_when_its_threshold_is_zero_and_so_cannot_spoil_a_group_that_is_missed_by_a_little() -> None:
    """The distance of a met endpoint from a threshold of zero is no share of anything, but it is no miss: the group is judged by the endpoint that missed."""
    zero = dataclasses.replace(CONTENT, endpoints=tuple(dataclasses.replace(e, threshold=F(0)) if e.endpoint_id == "SC-OUT-6a" else e for e in CONTENT.endpoints))
    numbers = {**GO, "SC-OUT-6a": Obs(F(3)), "SC-OUT-6b": Obs(F(78, 100))}  # 6a is met (3 >= 0); 6b is 2.5 % below its threshold
    assert D.evaluate(zero, numbers) == D.RuleOutcome(D.Result.GO, (), ("SC-OUT-6",), True)


def constant_analysis(request: D.AnalysisInput) -> D.AnalysisOutput:
    """An analysis that cannot tell one snapshot from another: only the guards of `reproduces` can."""
    return D.AnalysisOutput("constant-analysis", dict(GO))


def test_each_of_the_three_references_of_a_decision_is_checked_on_its_own_when_the_analysis_cannot_tell_the_snapshots_apart() -> None:
    assert PROTOCOL.locked_hash is not None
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
    opened = E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash)  # type: ignore[arg-type]
    enrolled = E.Enrolled(1, WHO, "participant-1", "A", "speech_language_difference", 2, None, "owner-msg-1", at())
    register = E.fold([opened, enrolled])
    assert register is not None
    assert register.register_id == "register-synthetic" and register.protocol_hash == PROTOCOL.locked_hash and register.version == 2
    assert register.enrollments[0].stratum == "speech_language_difference" and register.next_seq == 2
    window = E.fold([opened, enrolled, E.DelayWindowOpened(WHO, at(days=15))])
    assert window is not None
    assert window.version == 3 and window.enrollments[0].window_opened_at == at(days=15) and window.enrollments[0].stratum == "speech_language_difference"
    done = E.fold([opened, enrolled, E.DelayWindowOpened(WHO, at(days=15)), E.EnrollmentCompleted(WHO, at(days=29))])
    assert done is not None
    assert done.version == 4 and done.enrollments[0].status is E.EnrollmentStatus.COMPLETED and done.enrollments[0].ended_at == at(days=29)
    left = E.fold([opened, enrolled, E.Withdrawn(WHO, "learner_stopped", at(days=3))])
    assert left is not None and left.version == 3 and left.enrollments[0].withdrawn_reason == "learner_stopped"


# --- the assessment ------------------------------------------------------------------------------------------------------------------


def test_every_event_of_a_session_leaves_the_time_of_that_event_and_one_more_version() -> None:
    items = (choice_item(0), explain_item(1))
    clock = at(days=21)
    log: list[A.Event] = [A.Begun("assessment-synthetic-1", WHO, AssessmentKind.PRE, items, clock)]
    state = A.fold(log)
    assert state is not None and (state.version, state.last_at) == (1, clock)

    def add(event: A.Event) -> None:
        nonlocal state
        log.append(event)
        state = A.evolve(state, event)
        assert (state.version, state.last_at) == (len(log), event.at), event  # type: ignore[union-attr]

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
    assert state is not None and state.status is A.Status.ENDED and A.fold(log) == state
    midway = A.fold(log[:3])
    assert midway is not None
    withdrawn = A.evolve(midway, A.Withdrawn("learner_stopped", clock))
    assert (withdrawn.version, withdrawn.last_at, withdrawn.status) == (4, clock, A.Status.WITHDRAWN)


# --- the canonical form ----------------------------------------------------------------------------------------------------------------


def test_a_set_of_values_that_cannot_be_ordered_is_ordered_by_their_canonical_text() -> None:
    claims = frozenset({ClaimKey("inq-b2", "c1"), ClaimKey("inq-a1", "c2"), ClaimKey("inq-a1", "c1")})  # dataclasses: their JSON forms are objects, which have no order
    expected = [{"claim_id": "c1", "inquiry_id": "inq-a1"}, {"claim_id": "c1", "inquiry_id": "inq-b2"}, {"claim_id": "c2", "inquiry_id": "inq-a1"}]
    assert to_jsonable(claims) == expected
    assert canonical(claims) == '[{"claim_id":"c1","inquiry_id":"inq-a1"},{"claim_id":"c1","inquiry_id":"inq-b2"},{"claim_id":"c2","inquiry_id":"inq-a1"}]'
    assert canonical(frozenset({"b", "a"})) == '["a","b"]' and canonical(frozenset({2, 10, 1})) == "[1,10,2]"  # by text: "10" comes before "2"
