"""The draft of `specs/008-outcomes/class-pilot-design.md` as class protocol content (T060, OUT-D30, OUT-D32).

A design for the owner's decision, not a locked protocol: every threshold is a proposal (`ratified` is false), and the word sets and
the list of classes are for Ark Academy's educators, the recorded seed and the number of classes the owner states to decide
(OUT-Q15), so they are empty. `ClassProtocolContent.lock_problems()` therefore lists problems for this content and `Lock` refuses
it, whoever says the word.

Units: gains are percentage points, shares are fractions of one, latencies are milliseconds at the 95th percentile (`009` PLT-D29's
budget: a floor yield within 800 ms, an invitation within 2.5 s when model-worded).
"""

from __future__ import annotations

from fractions import Fraction

from .class_protocol import AdmissionRule, ClassProtocolContent
from .protocol import AnalysisPlan
from .words import WordSets


def draft_admission_rule() -> AdmissionRule:
    return AdmissionRule(
        min_gain_difference=Fraction(10), interval_floor=Fraction(0), turn_equity_margin=Fraction(0), max_privacy_incidents=0,
        max_critical_failures=0, max_floor_yield_p95_ms=800, max_invitation_p95_ms=2500, max_disruption_worsening=Fraction(0),
        min_guardian_opt_in=Fraction(7, 10), requires_capability_benchmark=True, ratified=False)


def draft_class_content() -> ClassProtocolContent:
    return ClassProtocolContent(
        version=1,
        word_sets=WordSets(),  # Ark Academy's educators choose the words (003 CUR-D1)
        randomization=(),  # generated with a recorded seed from the owner's list of classes and locked with the protocol
        randomization_seed=0,
        target_classes=0,  # OUT-Q15: the number of classes limits the precision, and the owner states which are available
        admission=draft_admission_rule(),
        analysis=AnalysisPlan(estimator="two-stage-cluster-bootstrap-v1", seed=2027, draws=2000, interval_percent=95),
    )
