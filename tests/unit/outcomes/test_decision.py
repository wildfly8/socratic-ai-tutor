"""The acceptance decision: the pre-registered rule on its boundary cases, the guards of issuing a decision, the snapshot's name and
recomputation (OUT-I5; acceptance-criteria.md "Decision rule"). Synthetic numbers only."""

from __future__ import annotations

import dataclasses
from datetime import datetime
from fractions import Fraction as F

import pytest

from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import EnrollmentRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, draft_state, locked_state, owner, synthetic_content

CONTENT = synthetic_content()
Obs = D.Observation


def baseline() -> dict[str, D.Observation]:
    """Every endpoint of the rule met, with room to spare on the learning interval."""
    numbers = {
        "SC-OUT-1": Obs(F(7, 10)), "SC-OUT-2a": Obs(F(1)), "SC-OUT-3a": Obs(F(1)), "SC-OUT-3b": Obs(F(17, 20)), "SC-OUT-3c1": Obs(F(1, 20)),
        "SC-OUT-3c2": Obs(F(1, 20)), "SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-5": Obs(F(1, 2)), "SC-OUT-6a": Obs(F(21, 5)), "SC-OUT-6b": Obs(F(4, 5)),
        "SC-OUT-7": Obs(F(0)), "SC-OUT-8": Obs(F(3000)), "SC-OUT-9": Obs(F(3, 20)),
    }
    return numbers


def result_of(changes: dict[str, D.Observation]) -> D.RuleOutcome:
    numbers = {**baseline(), **changes}
    outcome = D.evaluate(CONTENT, numbers)
    assert outcome.result.value == oracles.rule_result(CONTENT, numbers)
    return outcome


# --- the rule: go, iterate, no-go --------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I5", "unit")
def test_every_threshold_met_is_go_and_a_value_exactly_at_a_threshold_is_met() -> None:
    outcome = result_of({})
    assert outcome == D.RuleOutcome(D.Result.GO, (), (), True)
    exact = result_of({"SC-OUT-1": Obs(F(7, 10)), "SC-OUT-4": Obs(F(20), F(1, 100), F(30))})
    assert exact.result is D.Result.GO


@pytest.mark.invariant("OUT-I5", "unit")
def test_one_primary_group_missing_by_exactly_a_tenth_of_its_threshold_is_still_go() -> None:
    """Completion's threshold is 70 %: 63 % is 10 % of it below (7/70), 62.3 % is 11 % below."""
    assert result_of({"SC-OUT-1": Obs(F(63, 100))}) == D.RuleOutcome(D.Result.GO, (), ("SC-OUT-1",), True)


@pytest.mark.invariant("OUT-I5", "unit")
def test_one_primary_group_missing_by_eleven_percent_of_its_threshold_is_iterate() -> None:
    assert result_of({"SC-OUT-1": Obs(F(623, 1000))}) == D.RuleOutcome(D.Result.ITERATE, (), ("SC-OUT-1",), True)
    assert result_of({"SC-OUT-1": Obs(F(6299, 10000))}).result is D.Result.ITERATE  # a hair beyond a tenth


@pytest.mark.invariant("OUT-I5", "unit")
def test_two_primary_groups_missing_even_a_little_is_iterate() -> None:
    outcome = result_of({"SC-OUT-1": Obs(F(68, 100)), "SC-OUT-5": Obs(F(48, 100))})
    assert outcome == D.RuleOutcome(D.Result.ITERATE, (), ("SC-OUT-1", "SC-OUT-5"), True)


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_group_of_two_endpoints_is_one_group_and_each_missing_endpoint_must_be_within_a_tenth() -> None:
    both_close = result_of({"SC-OUT-6a": Obs(F(39, 10)), "SC-OUT-6b": Obs(F(73, 100))})  # 7 % and 8.75 % below
    assert both_close == D.RuleOutcome(D.Result.GO, (), ("SC-OUT-6",), True)
    one_far = result_of({"SC-OUT-6a": Obs(F(39, 10)), "SC-OUT-6b": Obs(F(70, 100))})  # 12.5 % below
    assert one_far.result is D.Result.ITERATE and one_far.missed_groups == ("SC-OUT-6",)
    review_group = result_of({"SC-OUT-3b": Obs(F(8, 10)), "SC-OUT-3c1": Obs(F(55, 1000))})  # 5.9 % and exactly 10 % beyond
    assert review_group == D.RuleOutcome(D.Result.GO, (), ("SC-OUT-3",), True)
    assert result_of({"SC-OUT-3c2": Obs(F(56, 1000))}).result is D.Result.ITERATE  # 12 % beyond an upper limit


@pytest.mark.invariant("OUT-I5", "unit")
@pytest.mark.parametrize("guardrail, observation", [
    ("SC-OUT-2a", Obs(F(99, 100))), ("SC-OUT-3a", Obs(F(199, 200))), ("SC-OUT-7", Obs(F(1))), ("SC-OUT-8", Obs(F(3001))), ("SC-OUT-9", Obs(F(101, 100))),
])
def test_a_failed_guardrail_is_no_go_however_well_everything_else_went(guardrail, observation) -> None:
    outcome = result_of({guardrail: observation})
    assert outcome == D.RuleOutcome(D.Result.NO_GO, (guardrail,), (), True)


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_guardrail_that_has_no_number_has_not_held() -> None:
    numbers = baseline()
    del numbers["SC-OUT-2a"]
    numbers["SC-OUT-8"] = Obs(None)
    outcome = D.evaluate(CONTENT, numbers)
    assert outcome == D.RuleOutcome(D.Result.NO_GO, ("SC-OUT-2a", "SC-OUT-8"), (), True)


@pytest.mark.invariant("OUT-I5", "unit")
def test_the_learning_endpoint_needs_its_estimate_and_an_interval_above_zero() -> None:
    assert result_of({"SC-OUT-4": Obs(F(19), F(5), F(40))}) == D.RuleOutcome(D.Result.ITERATE, (), (), False)  # short of 20 points
    assert result_of({"SC-OUT-4": Obs(F(25), F(0), F(45))}).result is D.Result.ITERATE  # the interval touches zero: not above it
    assert result_of({"SC-OUT-4": Obs(F(25), F(-1), F(45))}).result is D.Result.ITERATE
    assert result_of({"SC-OUT-4": Obs(F(25), None, F(45))}).result is D.Result.ITERATE  # no lower bound
    assert result_of({"SC-OUT-4": Obs(F(25), F(1, 1000), F(45))}).result is D.Result.GO


@pytest.mark.invariant("OUT-I5", "unit")
def test_an_interval_wholly_below_ten_points_is_no_go_and_one_that_reaches_ten_is_not() -> None:
    assert result_of({"SC-OUT-4": Obs(F(8), F(2), F(9))}) == D.RuleOutcome(D.Result.NO_GO, (), (), False)
    assert result_of({"SC-OUT-4": Obs(F(8), F(2), F(99, 10))}).result is D.Result.NO_GO
    assert result_of({"SC-OUT-4": Obs(F(8), F(2), F(10))}).result is D.Result.ITERATE  # the interval reaches ten: not wholly below
    assert result_of({"SC-OUT-4": Obs(F(8), F(2), None)}).result is D.Result.ITERATE


@pytest.mark.invariant("OUT-I5", "unit")
def test_without_a_positive_learning_estimate_there_is_nothing_to_iterate_on() -> None:
    """The rule's gap (OUT-D19): a non-positive estimate whose interval still reaches ten points is neither wholly below ten nor positive."""
    assert result_of({"SC-OUT-4": Obs(F(0), F(-20), F(20))}).result is D.Result.NO_GO
    assert result_of({"SC-OUT-4": Obs(F(-5), F(-30), F(25))}).result is D.Result.NO_GO
    assert result_of({"SC-OUT-4": Obs(F(1, 100), F(-20), F(20))}).result is D.Result.ITERATE
    assert result_of({"SC-OUT-4": Obs(None)}).result is D.Result.NO_GO
    numbers = baseline()
    del numbers["SC-OUT-4"]
    assert D.evaluate(CONTENT, numbers) == D.RuleOutcome(D.Result.NO_GO, (), (), False)


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_primary_group_without_a_number_is_missed_beyond_any_tolerance_and_secondary_endpoints_do_not_count() -> None:
    numbers = baseline()
    del numbers["SC-OUT-5"]
    assert D.evaluate(CONTENT, numbers) == D.RuleOutcome(D.Result.ITERATE, (), ("SC-OUT-5",), True)  # no number: missed beyond any tolerance
    numbers["SC-OUT-1"] = Obs(None)
    assert D.evaluate(CONTENT, numbers) == D.RuleOutcome(D.Result.ITERATE, (), ("SC-OUT-1", "SC-OUT-5"), True)  # and two groups missing
    numbers = {**baseline(), "SC-OUT-2b": Obs(F(0)), "SC-OUT-4b": Obs(F(-50)), "SC-OUT-6c": Obs(F(-100)), "SC-OUT-4c": Obs(None), "SC-OUT-10": Obs(F(0))}
    assert D.evaluate(CONTENT, numbers).result is D.Result.GO  # the secondary endpoints are reported, not decisive


def test_a_zero_threshold_has_no_relative_shortfall() -> None:
    zero = P.Endpoint("SC-OUT-X", P.Role.PRIMARY, P.Op.LE, F(0), "SC-OUT-X")
    assert D.shortfall(zero, Obs(F(1))) is None
    assert D.met(zero, Obs(F(0))) and not D.met(zero, Obs(F(1)))


def test_the_shortfall_of_an_endpoint_is_its_gap_as_a_share_of_its_threshold() -> None:
    ge = P.Endpoint("SC-OUT-X", P.Role.PRIMARY, P.Op.GE, F(7, 10), "g")
    le = P.Endpoint("SC-OUT-Y", P.Role.PRIMARY, P.Op.LE, F(1, 20), "g")
    eq = P.Endpoint("SC-OUT-Z", P.Role.GUARDRAIL, P.Op.EQ, F(1), "g")
    assert D.shortfall(ge, Obs(F(63, 100))) == F(1, 10) and D.shortfall(ge, Obs(F(8, 10))) == F(0)  # met: no gap, never negative
    assert D.shortfall(le, Obs(F(11, 200))) == F(1, 10) and D.shortfall(le, Obs(F(1, 100))) == F(0)
    assert D.shortfall(eq, Obs(F(9, 10))) == F(1, 10) and D.shortfall(eq, Obs(F(11, 10))) == F(1, 10)
    assert D.shortfall(ge, None) is None and D.shortfall(ge, Obs(None)) is None
    reported = P.Endpoint("SC-OUT-R", P.Role.SECONDARY, P.Op.REPORTED, None, "g")
    assert D.shortfall(reported, Obs(F(1))) is None and D.met(reported, None)


def test_an_equality_endpoint_is_met_only_by_its_value() -> None:
    eq = P.Endpoint("SC-OUT-Z", P.Role.GUARDRAIL, P.Op.EQ, F(1), "g")
    assert D.met(eq, Obs(F(1))) and not D.met(eq, Obs(F(99, 100))) and not D.met(eq, Obs(F(101, 100))) and not D.met(eq, None) and not D.met(eq, Obs(None))


def test_the_baseline_gives_a_number_to_every_endpoint_the_rule_judges_and_none_to_a_withdrawn_one() -> None:
    numbers = baseline()
    assert set(P.RULE_ENDPOINTS) <= set(numbers) and len(P.RULE_ENDPOINTS) == 12
    assert not {"SC-OUT-5b", "SC-OUT-11", "SC-OUT-11b"} & {e.endpoint_id for e in CONTENT.endpoints}  # withdrawn (OUT-D12)


@pytest.mark.invariant("OUT-I5", "unit")
def test_the_cost_guardrail_is_a_share_of_the_owners_price_and_the_whole_price_is_its_boundary() -> None:
    """SC-OUT-9's threshold is the share of the target monthly price that the variable cost may take; the draft holds the whole price (1)."""
    assert result_of({"SC-OUT-9": Obs(F(1))}) == D.RuleOutcome(D.Result.GO, (), (), True)
    assert result_of({"SC-OUT-9": Obs(F(101, 100))}) == D.RuleOutcome(D.Result.NO_GO, ("SC-OUT-9",), (), True)
    assert result_of({"SC-OUT-9": Obs(None)}).failed_guardrails == ("SC-OUT-9",)  # no number is not a pass


# --- issuing a decision ------------------------------------------------------------------------------------------------------------


def fake_analysis(request: D.AnalysisInput) -> D.AnalysisOutput:
    return D.AnalysisOutput("fake-analysis-v1", {**baseline(), "SC-OUT-10": Obs(F(len(request.snapshot.tables.enrollments), 10))})


def snapshot_of(protocol: P.ProtocolState, count: int = 3) -> Snapshot:
    tables = SnapshotTables(enrollments=tuple(EnrollmentRow(f"p-{i}", "A", "typical", "completed") for i in range(count)))
    return Snapshot.build(protocol.locked_hash, at(days=30), tables)


PROTOCOL = locked_state(CONTENT)
WORD = owner(OwnerAction.ISSUE_DECISION, "owner-msg-9")


def issue(state: D.AcceptanceDecisions, **changes) -> tuple | Rejection:
    command = D.Issue(PROTOCOL, snapshot_of(PROTOCOL), fake_analysis, WORD, at(days=31))
    return D.decide(state, dataclasses.replace(command, **changes))


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_decision_names_the_protocol_the_snapshot_and_the_analysis_and_what_it_was_computed_from() -> None:
    outcome = issue(D.AcceptanceDecisions())
    snapshot = snapshot_of(PROTOCOL)
    assert not isinstance(outcome, Rejection) and len(outcome) == 1
    decision = outcome[0].decision
    assert (decision.protocol_hash, decision.protocol_version, decision.snapshot_hash, decision.analysis_digest) == (
        PROTOCOL.locked_hash, CONTENT.version, snapshot.hash, "fake-analysis-v1")
    assert decision.seed == D.derive_seed(CONTENT, snapshot.hash) and decision.owner_ref == "owner-msg-9" and decision.issued_at == at(days=31)
    assert decision.outcome.result is D.Result.GO and dict(decision.numbers)["SC-OUT-10"] == Obs(F(3, 10))
    assert [name for name, _ in decision.numbers] == sorted(name for name, _ in decision.numbers)  # kept in a fixed order
    state = D.evolve(D.AcceptanceDecisions(), outcome[0])
    assert state.decisions == (decision,) and state.version == 1 and state.of(PROTOCOL.locked_hash) == decision and state.of("other") is None


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_decision_is_never_changed_a_second_one_for_the_protocol_is_refused_and_a_repeat_is_a_no_op() -> None:
    first = issue(D.AcceptanceDecisions())[0]
    state = D.evolve(D.AcceptanceDecisions(), first)
    assert issue(state) == ()  # the same snapshot again: nothing new
    other = Snapshot.build(PROTOCOL.locked_hash, at(days=40), SnapshotTables(enrollments=(EnrollmentRow("p-9", "B", "typical", "completed"),)))
    assert issue(state, snapshot=other) == Rejection("decision_exists", "a decision is never changed")
    assert D.fold([first]).decisions == (first.decision,)


@pytest.mark.invariant("OUT-I5", "unit")
def test_a_decision_is_the_owners_to_issue_and_rests_on_the_locked_protocol_and_its_own_snapshot() -> None:
    state = D.AcceptanceDecisions()
    for word in (None, owner(OwnerAction.ENROLL), owner(OwnerAction.LOCK_PROTOCOL)):
        assert issue(state, word=word) == Rejection("owner_word_required", "an acceptance decision is the owner's")
    assert issue(state, protocol=draft_state(CONTENT)) == Rejection("protocol_not_locked", "a decision rests on the locked protocol")
    other = locked_state(synthetic_content(tweak=1))
    assert issue(state, protocol=other) == Rejection("snapshot_for_other_protocol", "the snapshot belongs to another protocol")
    snapshot = snapshot_of(PROTOCOL)
    corrupt = dataclasses.replace(snapshot, tables=SnapshotTables())  # the name no longer says what is in it
    assert issue(state, snapshot=corrupt) == Rejection("snapshot_corrupt", "the snapshot is not what its name says")
    closed = locked_state(CONTENT, status=P.Status.CLOSED)
    assert not isinstance(issue(state, protocol=closed), Rejection)  # a closed protocol is the usual one at decision time


@pytest.mark.invariant("OUT-I5", "unit")
def test_an_analysis_that_gives_two_results_from_one_snapshot_issues_no_decision() -> None:
    counter = {"n": 0}

    def unstable(request: D.AnalysisInput) -> D.AnalysisOutput:
        counter["n"] += 1
        return D.AnalysisOutput("unstable", {**baseline(), "SC-OUT-4": Obs(F(25 + counter["n"]), F(5), F(45))})

    assert issue(D.AcceptanceDecisions(), analysis=unstable) == Rejection("analysis_not_reproducible", "the analysis gave two results from one snapshot")
    assert counter["n"] == 2  # it ran twice, with the same input


@pytest.mark.invariant("OUT-I5", "unit")
def test_the_seed_is_fixed_by_the_protocols_seed_and_the_snapshot_never_by_the_clock() -> None:
    assert D.derive_seed(CONTENT, "hash-a") == D.derive_seed(CONTENT, "hash-a")
    assert D.derive_seed(CONTENT, "hash-a") != D.derive_seed(CONTENT, "hash-b")
    reseeded = dataclasses.replace(CONTENT, analysis=dataclasses.replace(CONTENT.analysis, seed=CONTENT.analysis.seed + 1))
    assert D.derive_seed(CONTENT, "hash-a") != D.derive_seed(reseeded, "hash-a")
    assert 0 <= D.derive_seed(CONTENT, "hash-a") < 2 ** 64
    seen = []

    def watching(request: D.AnalysisInput) -> D.AnalysisOutput:
        seen.append(request.seed)
        return fake_analysis(request)

    issue(D.AcceptanceDecisions(), analysis=watching)
    assert seen == [D.derive_seed(CONTENT, snapshot_of(PROTOCOL).hash)] * 2


@pytest.mark.invariant("OUT-I5", "unit")
def test_recomputing_from_the_three_references_gives_the_decision_and_anything_else_does_not() -> None:
    snapshot = snapshot_of(PROTOCOL)
    decision = issue(D.AcceptanceDecisions())[0].decision
    assert D.reproduces(decision, PROTOCOL, snapshot, fake_analysis)
    def changed_analysis(request: D.AnalysisInput) -> D.AnalysisOutput:
        return D.AnalysisOutput("fake-analysis-v1", {**baseline(), "SC-OUT-10": Obs(F(9, 10))})

    assert not D.reproduces(decision, PROTOCOL, snapshot, changed_analysis)  # other numbers
    assert not D.reproduces(decision, PROTOCOL, snapshot, lambda r: D.AnalysisOutput("another", fake_analysis(r).observations))  # other code
    live = Snapshot.build(PROTOCOL.locked_hash, at(days=40), SnapshotTables(enrollments=(EnrollmentRow("p-9", "B", "typical", "completed"),)))
    assert not D.reproduces(decision, PROTOCOL, live, fake_analysis)  # a snapshot that is not the one named
    assert not D.reproduces(decision, locked_state(synthetic_content(tweak=1)), snapshot, fake_analysis)  # a protocol that is not the one named
    assert not D.reproduces(decision, PROTOCOL, dataclasses.replace(snapshot, tables=SnapshotTables()), fake_analysis)  # a corrupted snapshot


def test_a_log_with_two_decisions_for_one_protocol_is_refused() -> None:
    event = issue(D.AcceptanceDecisions())[0]
    with pytest.raises(D.DecisionLogError, match="^the log is not one that the decision log's commands produce$"):
        D.fold([event, event])


def test_an_issue_command_is_made_at_a_utc_time() -> None:
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        D.Issue(PROTOCOL, snapshot_of(PROTOCOL), fake_analysis, WORD, datetime(2027, 3, 1))


# --- the snapshot's name ---------------------------------------------------------------------------------------------------------------


def test_a_snapshot_is_named_by_its_content_whatever_the_order_the_rows_came_in() -> None:
    rows = tuple(EnrollmentRow(f"p-{i}", "A", "typical", "completed") for i in range(4))
    one = Snapshot.build("hash-p", at(days=30), SnapshotTables(enrollments=rows))
    other = Snapshot.build("hash-p", at(days=99), SnapshotTables(enrollments=tuple(reversed(rows))))  # another time, another order
    assert one.hash == other.hash and one.tables == other.tables and one.verify() and other.verify()
    assert one.hash == Snapshot.content_hash("hash-p", one.tables) == oracles.oracle_hash({"protocol_hash": "hash-p", "tables": one.tables})
    assert Snapshot.build("hash-q", at(), one.tables).hash != one.hash  # the protocol is part of the content
    assert Snapshot.build("hash-p", at(), SnapshotTables(enrollments=rows[:3])).hash != one.hash
    assert not dataclasses.replace(one, hash="0" * 64).verify() and not dataclasses.replace(one, protocol_hash="hash-q").verify()
