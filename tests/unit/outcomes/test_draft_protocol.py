"""The draft protocol as content (`draft_protocol.py`) against the text it transcribes: `acceptance-criteria.md` (the criteria, their roles and proposed
thresholds, the decision rule) and `pilot-protocol.md` (the relative calendar, the participants, the analysis, the price). The tables below are typed
again from those two documents, not read from the code, so that a threshold, a day or a group that drifts from the pre-registered text fails here: a
change to the draft is a dated amendment of the spec, and this test is where it is made twice. The draft is a draft: it cannot be locked (OUT-Q3, CUR-D1)."""

from __future__ import annotations

from fractions import Fraction as F

from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.claims import ItemSets, QuestionsPerClaim
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content, draft_endpoints, draft_schedule
from socratic_ai_tutor.outcomes.domain.schedule import DayWindow

G, PR, S = P.Role.GUARDRAIL, P.Role.PRIMARY, P.Role.SECONDARY
GE, LE, EQ, REPORTED = P.Op.GE, P.Op.LE, P.Op.EQ, P.Op.REPORTED

# id: (role, comparison, proposed threshold, group the decision rule judges it in); every threshold of acceptance-criteria.md as an exact number:
# 70 % is 7/10, the learning endpoints are in points, latency in milliseconds, the cost share a fraction of the owner's target monthly price
CRITERIA = {
    "SC-OUT-1": (PR, GE, F(7, 10), "SC-OUT-1"),  # session completion >= 70 %
    "SC-OUT-2a": (G, EQ, F(1), "SC-OUT-2"),  # resume fidelity 100 %
    "SC-OUT-2b": (S, GE, F(3, 5), "SC-OUT-2"),  # resumption rate >= 60 %
    "SC-OUT-3a": (G, EQ, F(1), "SC-OUT-3a"),  # answer-timing invariants 100 %
    "SC-OUT-3b": (PR, GE, F(17, 20), "SC-OUT-3"),  # rubric 2a at 3 or above >= 85 %
    "SC-OUT-3c1": (PR, LE, F(1, 20), "SC-OUT-3"),  # premature explanations <= 5 %
    "SC-OUT-3c2": (PR, LE, F(1, 20), "SC-OUT-3"),  # withheld help <= 5 %
    "SC-OUT-4": (PR, GE, F(20), "SC-OUT-4"),  # delayed gain difference on `choice` questions >= 20 points, interval above 0
    "SC-OUT-4b": (S, GE, F(15), "SC-OUT-4b"),  # the same on `explain` questions >= 15 points
    "SC-OUT-4c": (S, REPORTED, None, "SC-OUT-4c"),  # immediate learning: reported
    "SC-OUT-5": (PR, GE, F(1, 2), "SC-OUT-5"),  # return on three distinct days of fourteen >= 50 %
    "SC-OUT-6a": (PR, GE, F(21, 5), "SC-OUT-6"),  # satisfaction >= 4.2 of 5
    "SC-OUT-6b": (PR, GE, F(4, 5), "SC-OUT-6"),  # would continue >= 80 %
    "SC-OUT-6c": (S, GE, F(30), "SC-OUT-6c"),  # net promoter score >= +30
    "SC-OUT-7": (G, EQ, F(0), "SC-OUT-7"),  # critical failures 0
    "SC-OUT-8": (G, LE, F(3000), "SC-OUT-8"),  # turn latency p95 <= 3.0 s
    "SC-OUT-9": (G, LE, F(1), "SC-OUT-9"),  # cost <= an owner-defined share of the target price: the draft holds the whole price, the weakest bound
    "SC-OUT-10": (S, REPORTED, None, "SC-OUT-10"),  # independent articulation: reported
}
# SC-OUT-5b, SC-OUT-11 and SC-OUT-11b are withdrawn or reserved (OUT-D12, 2026-12-03): the draft has no endpoint of those names


def test_the_draft_has_every_criterion_of_the_table_with_its_role_comparison_threshold_and_group_and_no_other() -> None:
    drafted = {e.endpoint_id: (e.role, e.op, e.threshold, e.group) for e in draft_endpoints()}
    assert drafted == CRITERIA
    assert [e.endpoint_id for e in draft_endpoints()] == list(CRITERIA)  # in the order of the table


def test_no_threshold_of_the_draft_is_ratified_so_the_draft_cannot_be_locked_and_only_the_learning_endpoint_is_mandatory() -> None:
    assert not any(e.ratified for e in draft_endpoints())  # they are ratified at the lock by the owner and the lead reviewer (OUT-Q3)
    assert [e.endpoint_id for e in draft_endpoints() if e.mandatory] == ["SC-OUT-4"]
    learning = next(e for e in draft_endpoints() if e.endpoint_id == "SC-OUT-4")
    assert learning.interval_floor == F(0)  # "estimate >= 20 points and interval lower bound > 0"
    assert [e.endpoint_id for e in draft_endpoints() if e.interval_floor is not None] == ["SC-OUT-4"]
    assert all((e.threshold is None) == (e.op is REPORTED) for e in draft_endpoints())


def test_the_decision_rule_is_the_one_of_acceptance_criteria_md() -> None:
    rule = draft_content().rule
    # go: at most one primary group missing its threshold by no more than 10 % of the threshold; no-go: the interval wholly below 10 points
    assert (rule.learning_endpoint, rule.tolerance, rule.max_missed_groups, rule.no_go_ceiling) == ("SC-OUT-4", F(1, 10), 1, F(10))


def test_the_calendar_is_relative_to_each_learners_enrollment_and_has_no_date_of_the_owners_yet() -> None:
    rules = draft_schedule()
    assert rules.utc_offset_minutes == 0  # the learners' day is the UTC day unless the owner decides otherwise
    assert rules.pre == DayWindow(0, 0)  # day 0: enrollment, onboarding, pre-test
    assert rules.teaching == DayWindow(1, 14)  # days 1 to 14
    assert rules.immediate_post == DayWindow(15, 15)  # day 15
    assert rules.delay_window_start == 15  # from day 15 until the delayed post-test: sessions of set C only
    assert rules.delayed_post == DayWindow(22, None)  # seven days after the window opens, at the earliest, and then open
    assert rules.enrollment is None and rules.blackout == ()  # the only dates are the owner's (OUT-Q5)
    assert draft_content().schedule == rules


def test_the_participants_the_analysis_the_price_and_the_defaults_are_those_of_the_protocol() -> None:
    content = draft_content()
    assert content.version == 1 and content.target_enrolled == 40  # about 40 enrolled, at least 30 completers
    assert content.eligibility.bands == ("adult",)  # 18 and over, declared; a minor only if the owner decides (OUT-Q10)
    assert (content.analysis.estimator, content.analysis.seed, content.analysis.draws, content.analysis.interval_percent) == ("cluster-bootstrap-v1", 2027, 2000, 95)
    assert content.target_monthly_price_cents is None  # the owner's (OUT-D13, OUT-Q4): until it is defined the protocol cannot be locked
    assert content.questions_per_claim == QuestionsPerClaim(choice=2, explain=1) and content.blind_review_percent == 20
    assert content.item_sets == ItemSets() and content.randomization == () and content.randomization_seed == 0


def test_the_draft_is_complete_except_for_what_the_owner_and_the_authors_decide() -> None:
    """Its problems are exactly the unratified thresholds, the list, the claims, the owner's enrollment days and the owner's price (the authors choose the
    claims, 003 CUR-D1, FR-OUT-3; the dates and the price are the owner's, OUT-Q4, OUT-Q5): nothing else is missing."""
    assert draft_content().lock_problems() == ("threshold_not_ratified", "randomization_invalid", "item_sets_invalid", "schedule_invalid",
                                               "price_invalid")
    assert draft_schedule().problems() == ("enrollment_days_missing",)
