"""The draft protocol of `specs/008-outcomes/pilot-protocol.md` and `acceptance-criteria.md`, as protocol content (T030, T101).

This is the owner's draft, not a locked protocol, and the code treats it as unlocked in four ways: every threshold is *proposed* (OUT-Q3:
they are ratified at the lock by the owner and the lead reviewer), so no endpoint is ratified; the item sets (the assessed claims, their
concealed terms and the inquiries of set C) and the randomization list are for the authors and the recorded seed to decide (OUT-Q13,
OUT-Q20, FR-OUT-3), so they are empty; the calendar is relative and has no dates, the enrollment days being the owner's (OUT-Q5); and
there is no target monthly price, which the owner defines (OUT-Q4). `ProtocolContent.lock_problems()` therefore lists problems for this
content, and `Lock` refuses it, whoever says the word: locking the real protocol means the owner ratifying the thresholds, defining the
dates and the price, the authors supplying the claims and the list, and then the owner's word (`owner.py`), none of which this
repository does.

Units (`protocol.py`): shares are fractions of one, the learning endpoints are percentage points, latency is in milliseconds. SC-OUT-9's
threshold is the share of the owner's target monthly price that the variable cost may take: the draft holds the whole price (1), the
weakest bound there is, only so that the endpoint has a value for the owner to re-set (OUT-D13; the earlier 15 % is withdrawn).
"""

from __future__ import annotations

from fractions import Fraction

from .claims import ItemSets, QuestionsPerClaim
from .protocol import AnalysisPlan, DecisionRule, Eligibility, Endpoint, Op, ProtocolContent, Role
from .schedule import ScheduleRules


def draft_schedule() -> ScheduleRules:
    """The relative calendar of FR-OUT-5 (day 0, days 1 to 14, day 15, the delayed test from day 22); the owner's dates are to come."""
    return ScheduleRules()


def draft_endpoints() -> tuple[Endpoint, ...]:
    """SC-OUT-1 to SC-OUT-10 as acceptance-criteria.md lists them (SC-OUT-5b, SC-OUT-11 and SC-OUT-11b are withdrawn), none ratified."""
    P, S, G = Role.PRIMARY, Role.SECONDARY, Role.GUARDRAIL
    return (
        Endpoint("SC-OUT-1", P, Op.GE, Fraction(7, 10), "SC-OUT-1"),
        Endpoint("SC-OUT-2a", G, Op.EQ, Fraction(1), "SC-OUT-2"),
        Endpoint("SC-OUT-2b", S, Op.GE, Fraction(3, 5), "SC-OUT-2"),
        Endpoint("SC-OUT-3a", G, Op.EQ, Fraction(1), "SC-OUT-3a"),
        Endpoint("SC-OUT-3b", P, Op.GE, Fraction(17, 20), "SC-OUT-3"),
        Endpoint("SC-OUT-3c1", P, Op.LE, Fraction(1, 20), "SC-OUT-3"),
        Endpoint("SC-OUT-3c2", P, Op.LE, Fraction(1, 20), "SC-OUT-3"),
        Endpoint("SC-OUT-4", P, Op.GE, Fraction(20), "SC-OUT-4", mandatory=True, interval_floor=Fraction(0)),
        Endpoint("SC-OUT-4b", S, Op.GE, Fraction(15), "SC-OUT-4b"),
        Endpoint("SC-OUT-4c", S, Op.REPORTED, None, "SC-OUT-4c"),
        Endpoint("SC-OUT-5", P, Op.GE, Fraction(1, 2), "SC-OUT-5"),
        Endpoint("SC-OUT-6a", P, Op.GE, Fraction(21, 5), "SC-OUT-6"),
        Endpoint("SC-OUT-6b", P, Op.GE, Fraction(4, 5), "SC-OUT-6"),
        Endpoint("SC-OUT-6c", S, Op.GE, Fraction(30), "SC-OUT-6c"),
        Endpoint("SC-OUT-7", G, Op.EQ, Fraction(0), "SC-OUT-7"),
        Endpoint("SC-OUT-8", G, Op.LE, Fraction(3000), "SC-OUT-8"),
        Endpoint("SC-OUT-9", G, Op.LE, Fraction(1), "SC-OUT-9"),
        Endpoint("SC-OUT-10", S, Op.REPORTED, None, "SC-OUT-10"),
    )


def draft_content() -> ProtocolContent:
    return ProtocolContent(
        version=1,
        eligibility=Eligibility(bands=("adult",)),  # volunteer adult learners; a minor only if the owner decides (OUT-Q10)
        schedule=draft_schedule(),
        item_sets=ItemSets(),  # the authors choose the claims and publish them (003); C is the inquiries taught and never assessed
        randomization=(),  # generated with a recorded seed and locked with the protocol (FR-OUT-3)
        randomization_seed=0,
        endpoints=draft_endpoints(),
        rule=DecisionRule(learning_endpoint="SC-OUT-4", tolerance=Fraction(1, 10), max_missed_groups=1, no_go_ceiling=Fraction(10)),
        analysis=AnalysisPlan(estimator="cluster-bootstrap-v1", seed=2027, draws=2000, interval_percent=95),
        target_enrolled=40,
        target_monthly_price_cents=None,  # the owner's (OUT-Q4): until it is defined the protocol cannot be locked
        questions_per_claim=QuestionsPerClaim(choice=2, explain=1),
    )
