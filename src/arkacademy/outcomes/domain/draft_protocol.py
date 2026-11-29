"""The draft protocol of `specs/008-outcomes/pilot-protocol.md` and `acceptance-criteria.md`, as protocol content (T030).

This is the owner's draft, not a locked protocol, and the code treats it as unlocked in two ways: every threshold is *proposed*
(OUT-Q3: they are ratified at the lock by the owner and the lead educator), so no endpoint is ratified; and the word sets and the
randomization list are for Ark Academy's educators and the recorded seed to decide (`003` CUR-D1, FR-OUT-3), so they are empty.
`ProtocolContent.lock_problems()` therefore lists problems for this content, and `Lock` refuses it, whoever says the word: locking
the real protocol means the owner ratifying the thresholds, the educators supplying the words and the list, and then the owner's
word (`owner.py`), none of which this repository does.

Units (`protocol.py`): shares are fractions of one, the learning endpoints are percentage points, latency is in milliseconds.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from .protocol import AnalysisPlan, DecisionRule, Eligibility, Endpoint, Op, ProtocolContent, Role
from .schedule import DateWindow, ScheduleRules
from .words import WordSets


def draft_schedule() -> ScheduleRules:
    """The calendar the owner approved on 2026-11-27 (OUT-Q5); the Seollal substitute holiday is still to be confirmed."""
    return ScheduleRules(
        utc_offset_minutes=540,
        enrollment=DateWindow(date(2027, 1, 11), date(2027, 1, 15)),
        teaching=DateWindow(date(2027, 1, 18), date(2027, 1, 31)),
        immediate_post=DateWindow(date(2027, 2, 1), date(2027, 2, 2)),
        delay_window_start=date(2027, 2, 1),
        delayed_post=DateWindow(date(2027, 2, 9), date(2027, 2, 12)),
        blackout=(date(2027, 2, 5), date(2027, 2, 6), date(2027, 2, 7), date(2027, 2, 8)),
    )


def draft_endpoints() -> tuple[Endpoint, ...]:
    """SC-OUT-1 to SC-OUT-11 with their proposed thresholds, none of them ratified."""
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
        Endpoint("SC-OUT-5b", S, Op.REPORTED, None, "SC-OUT-5b"),
        Endpoint("SC-OUT-6a", P, Op.GE, Fraction(21, 5), "SC-OUT-6"),
        Endpoint("SC-OUT-6b", P, Op.GE, Fraction(4, 5), "SC-OUT-6"),
        Endpoint("SC-OUT-6c", S, Op.GE, Fraction(30), "SC-OUT-6c"),
        Endpoint("SC-OUT-7", G, Op.EQ, Fraction(0), "SC-OUT-7"),
        Endpoint("SC-OUT-8", G, Op.LE, Fraction(3000), "SC-OUT-8"),
        Endpoint("SC-OUT-9", G, Op.LE, Fraction(3, 20), "SC-OUT-9"),
        Endpoint("SC-OUT-10", S, Op.REPORTED, None, "SC-OUT-10"),
        Endpoint("SC-OUT-11", P, Op.GE, Fraction(3, 10), "SC-OUT-11"),
        Endpoint("SC-OUT-11b", S, Op.REPORTED, None, "SC-OUT-11b"),
    )


def draft_content() -> ProtocolContent:
    return ProtocolContent(
        version=1,
        eligibility=Eligibility(min_age_months=54, max_age_months=72),  # 4½ to 6 years: the stricter reading (OUT-Q10)
        schedule=draft_schedule(),
        word_sets=WordSets(),  # Ark Academy's educators choose the words (003 CUR-D1)
        randomization=(),  # generated with a recorded seed and locked with the protocol (FR-OUT-3)
        randomization_seed=0,
        endpoints=draft_endpoints(),
        rule=DecisionRule(learning_endpoint="SC-OUT-4", tolerance=Fraction(1, 10), max_missed_groups=1, no_go_ceiling=Fraction(10)),
        analysis=AnalysisPlan(estimator="cluster-bootstrap-v1", seed=2027, draws=2000, interval_percent=95),
        target_enrolled=40,
        target_monthly_price_cents=12_500,  # $1,500 a year (OUT-D12, OUT-D13): the base of SC-OUT-9's ceiling, not an offer
    )
