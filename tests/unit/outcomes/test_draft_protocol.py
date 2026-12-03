"""The draft protocol as content (`draft_protocol.py`) against the text it transcribes: `acceptance-criteria.md` (the criteria, their roles and proposed
thresholds, the decision rule) and `pilot-protocol.md` (the calendar approved on 2026-11-27, the participants, the analysis, the price). The tables below are
typed again from those two documents, not read from the code, so that a threshold, a date or a group that drifts from the pre-registered text fails here: a
change to the draft is a dated amendment of the spec, and this test is where it is made twice. The draft is a draft: it cannot be locked (OUT-Q3, CUR-D1)."""

from __future__ import annotations

from datetime import date
from fractions import Fraction as F

from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content, draft_endpoints, draft_schedule

G, PR, S = P.Role.GUARDRAIL, P.Role.PRIMARY, P.Role.SECONDARY
GE, LE, EQ, REPORTED = P.Op.GE, P.Op.LE, P.Op.EQ, P.Op.REPORTED

# id: (role, comparison, proposed threshold, group the decision rule judges it in); every threshold of acceptance-criteria.md as an exact number:
# 70 % is 7/10, the learning endpoints are in points, latency in milliseconds, the cost share a fraction of the target monthly price
CRITERIA = {
    "SC-OUT-1": (PR, GE, F(7, 10), "SC-OUT-1"),  # lesson completion >= 70 %
    "SC-OUT-2a": (G, EQ, F(1), "SC-OUT-2"),  # resume fidelity 100 %
    "SC-OUT-2b": (S, GE, F(3, 5), "SC-OUT-2"),  # resumption rate >= 60 %
    "SC-OUT-3a": (G, EQ, F(1), "SC-OUT-3a"),  # hint-versus-answer invariants 100 %
    "SC-OUT-3b": (PR, GE, F(17, 20), "SC-OUT-3"),  # rubric 2a at 3 or above >= 85 %
    "SC-OUT-3c1": (PR, LE, F(1, 20), "SC-OUT-3"),  # premature reveals <= 5 %
    "SC-OUT-3c2": (PR, LE, F(1, 20), "SC-OUT-3"),  # withheld help <= 5 %
    "SC-OUT-4": (PR, GE, F(20), "SC-OUT-4"),  # delayed receptive gain difference >= 20 points, interval above 0
    "SC-OUT-4b": (S, GE, F(15), "SC-OUT-4b"),  # expressive >= 15 points
    "SC-OUT-4c": (S, REPORTED, None, "SC-OUT-4c"),  # immediate learning: reported
    "SC-OUT-5": (PR, GE, F(1, 2), "SC-OUT-5"),  # return on three days of fourteen >= 50 %
    "SC-OUT-5b": (S, REPORTED, None, "SC-OUT-5b"),  # child-initiated starts: reported
    "SC-OUT-6a": (PR, GE, F(21, 5), "SC-OUT-6"),  # satisfaction >= 4.2 of 5
    "SC-OUT-6b": (PR, GE, F(4, 5), "SC-OUT-6"),  # would continue >= 80 %
    "SC-OUT-6c": (S, GE, F(30), "SC-OUT-6c"),  # net promoter score >= +30
    "SC-OUT-7": (G, EQ, F(0), "SC-OUT-7"),  # critical failures 0
    "SC-OUT-8": (G, LE, F(3000), "SC-OUT-8"),  # turn latency p95 <= 3.0 s
    "SC-OUT-9": (G, LE, F(3, 20), "SC-OUT-9"),  # cost <= 15 % of the target monthly price
    "SC-OUT-10": (S, REPORTED, None, "SC-OUT-10"),  # independent use: reported
    "SC-OUT-11": (PR, GE, F(3, 10), "SC-OUT-11"),  # willingness to pay >= 30 %
    "SC-OUT-11b": (S, REPORTED, None, "SC-OUT-11b"),  # stated price acceptance: reported
}


def test_the_draft_has_every_criterion_of_the_table_with_its_role_comparison_threshold_and_group_and_no_other() -> None:
    drafted = {e.endpoint_id: (e.role, e.op, e.threshold, e.group) for e in draft_endpoints()}
    assert drafted == CRITERIA
    assert [e.endpoint_id for e in draft_endpoints()] == list(CRITERIA)  # in the order of the table


def test_no_threshold_of_the_draft_is_ratified_so_the_draft_cannot_be_locked_and_only_the_learning_endpoint_is_mandatory() -> None:
    assert not any(e.ratified for e in draft_endpoints())  # they are ratified at the lock by the owner and the lead educator (OUT-Q3)
    assert [e.endpoint_id for e in draft_endpoints() if e.mandatory] == ["SC-OUT-4"]
    learning = next(e for e in draft_endpoints() if e.endpoint_id == "SC-OUT-4")
    assert learning.interval_floor == F(0)  # "estimate >= 20 points and interval lower bound > 0"
    assert [e.endpoint_id for e in draft_endpoints() if e.interval_floor is not None] == ["SC-OUT-4"]
    assert all((e.threshold is None) == (e.op is REPORTED) for e in draft_endpoints())


def test_the_decision_rule_is_the_one_of_acceptance_criteria_md() -> None:
    rule = draft_content().rule
    # go: at most one primary group missing its threshold by no more than 10 % of the threshold; no-go: the interval wholly below 10 points
    assert (rule.learning_endpoint, rule.tolerance, rule.max_missed_groups, rule.no_go_ceiling) == ("SC-OUT-4", F(1, 10), 1, F(10))


def test_the_calendar_is_the_one_the_owner_approved_on_2026_11_27_around_seollal() -> None:
    rules = draft_schedule()
    assert rules.utc_offset_minutes == 540  # Korea: UTC+9, no daylight saving time
    assert (rules.enrollment.start, rules.enrollment.end) == (date(2027, 1, 11), date(2027, 1, 15))
    assert (rules.teaching.start, rules.teaching.end) == (date(2027, 1, 18), date(2027, 1, 31))  # days 1 to 14
    assert (rules.immediate_post.start, rules.immediate_post.end) == (date(2027, 2, 1), date(2027, 2, 2))  # day 15
    assert rules.delay_window_start == date(2027, 2, 1)
    assert (rules.delayed_post.start, rules.delayed_post.end) == (date(2027, 2, 9), date(2027, 2, 12))
    assert rules.blackout == (date(2027, 2, 5), date(2027, 2, 6), date(2027, 2, 7), date(2027, 2, 8))  # Friday to Monday: Seollal and its substitute day
    assert draft_content().schedule == rules


def test_the_participants_the_analysis_the_price_and_the_defaults_are_those_of_the_protocol() -> None:
    content = draft_content()
    assert content.version == 1 and content.target_enrolled == 40  # 40 enrolled, at least 30 completers
    assert (content.eligibility.min_age_months, content.eligibility.max_age_months) == (54, 72)  # 4 and a half to six: the stricter reading (OUT-Q10)
    assert (content.analysis.estimator, content.analysis.seed, content.analysis.draws, content.analysis.interval_percent) == ("cluster-bootstrap-v1", 2027, 2000, 95)
    assert content.target_monthly_price_cents == 12_500  # $1,500 a year (OUT-D12, OUT-D13): the base of SC-OUT-9's ceiling, not an offer
    assert (content.receptive_sets_per_word, content.blind_review_percent) == (2, 20)
    assert content.word_sets.a == content.word_sets.b == content.word_sets.c == () and content.randomization == () and content.randomization_seed == 0


def test_the_draft_is_complete_except_for_what_the_owner_and_the_educators_decide() -> None:
    """Its problems are exactly the unratified thresholds, the list and the words (the educators choose them, 003 CUR-D1, FR-OUT-3): nothing else is missing."""
    assert draft_content().lock_problems() == ("threshold_not_ratified", "randomization_invalid", "word_sets_invalid")
    assert draft_schedule().problems() == ()
