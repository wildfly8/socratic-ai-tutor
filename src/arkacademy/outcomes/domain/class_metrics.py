"""The class pilot's outcome measures and the admission rule as pure functions (specs/008-outcomes FR-OUT-15, OUT-D30, OUT-D32; T063).

Every measure is computed from `ClassSummary` rows, the shape of a class that `011-facilitation`'s class events give (ids, counts,
codes and times: no word of any child, no transcript, no audio); a child is a pseudonymous id. A share is an exact `Fraction`; a
measure without a denominator is `None` (no data is not zero, and `admit` does not count a threshold as met by a number that does
not exist). Nothing is a float.

`dashboard` is the descriptive view of the weeks of the pilot (no learning endpoint, no interim analysis, FR-OUT-9). `admit` is
OUT-D32's rule over the numbers the pinned analysis and the snapshot give: it says, criterion by criterion, whether Lumi may enter
classes beyond the pilot, and a criterion whose number is missing is not met. It is a rule, not a decision: the decision and any
real class are the owner's (OUT-D24).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction

from arkacademy.shared.ids import require_id

from .class_protocol import AdmissionRule
from .metrics import latency_p95, share
from .words import ARMS

SECONDS_PER_HOUR = 3600


@dataclass(frozen=True)
class ClassSummary:
    """One class session as the measures need it. `turns` is the attributed turns of each eligible child (zeros included), by
    pseudonymous id;
    the times are seconds, the latencies milliseconds; `arm` is the set Lumi facilitated (none for a class not in the study)."""

    class_id: str
    arm: str | None
    turns: tuple[tuple[str, int], ...]
    session_s: int
    on_plan_s: int
    reanchor_s: tuple[int, ...]
    teacher_commands: int
    hand_backs: int
    alerts: int
    alerts_resolved: int
    floor_yield_ms: tuple[int, ...]
    invitation_ms: tuple[int, ...]
    privacy_incidents: int = 0
    critical_failures: int = 0

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        for child, count in self.turns:
            require_id(child, "a child id")
            if count < 0:
                raise ValueError("turns are counted from zero")
        counts = (self.session_s, self.on_plan_s, self.teacher_commands, self.hand_backs, self.alerts, self.alerts_resolved,
                  self.privacy_incidents, self.critical_failures, *self.reanchor_s, *self.floor_yield_ms, *self.invitation_ms)
        if min(counts) < 0 or self.on_plan_s > self.session_s or self.alerts_resolved > self.alerts:
            raise ValueError("a class summary counts from zero, on-plan time is within the session and resolved alerts within alerts")
        if self.arm is not None and self.arm not in ARMS:
            raise ValueError("the arm is A or B")


def gini(turns: Iterable[int]) -> Fraction | None:
    """The Gini coefficient of attributed turns over the eligible children (FR-OUT-15): 0 when every child has the same, near 1
    when one child has
    them all; none for no child or for no turn at all (equity of nothing is not measured)."""
    values = sorted(turns)
    total = sum(values)
    if not values or not total:
        return None
    n = len(values)
    return Fraction(sum((2 * rank - n - 1) * value for rank, value in enumerate(values, start=1)), n * total)


def class_gini(summary: ClassSummary) -> Fraction | None:
    return gini(count for _, count in summary.turns)


def mean_gini(summaries: Iterable[ClassSummary]) -> Fraction | None:
    """The mean over the classes that have a Gini (a class with no turn has none and is left out)."""
    values = [g for g in (class_gini(s) for s in summaries) if g is not None]
    return Fraction(sum(values, Fraction(0)), len(values)) if values else None


def on_plan_ratio(summaries: Iterable[ClassSummary]) -> Fraction | None:
    """The time on the plan over the time of the sessions, summed over the classes."""
    rows = tuple(summaries)
    return share(sum(s.on_plan_s for s in rows), sum(s.session_s for s in rows))


def median_reanchor_s(summaries: Iterable[ClassSummary]) -> int | None:
    """The nearest-rank median of the seconds from a drift signal to the room being back on the plan, over every episode."""
    ordered = sorted(t for s in summaries for t in s.reanchor_s)
    return ordered[(50 * len(ordered) + 99) // 100 - 1] if ordered else None


def per_class_hour(count_of: str, summaries: Iterable[ClassSummary]) -> Fraction | None:
    """`teacher_commands` or `hand_backs` (or `alerts`) per hour of class time."""
    rows = tuple(summaries)
    return share(sum(getattr(s, count_of) for s in rows) * SECONDS_PER_HOUR, sum(s.session_s for s in rows))


def alert_resolution(summaries: Iterable[ClassSummary]) -> Fraction | None:
    rows = tuple(summaries)
    return share(sum(s.alerts_resolved for s in rows), sum(s.alerts for s in rows))


@dataclass(frozen=True)
class ClassDashboard:
    """The descriptive data of the class pilot's weeks: no learning endpoint and nothing a decision could read early."""

    classes: int
    on_plan_ratio: Fraction | None
    mean_gini: Fraction | None
    median_reanchor_s: int | None
    teacher_commands_per_hour: Fraction | None
    hand_backs_per_hour: Fraction | None
    alerts: int
    alert_resolution: Fraction | None
    floor_yield_p95_ms: int | None
    invitation_p95_ms: int | None
    privacy_incidents: int
    critical_failures: int


def dashboard(summaries: Sequence[ClassSummary]) -> ClassDashboard:
    return ClassDashboard(
        len(summaries), on_plan_ratio(summaries), mean_gini(summaries), median_reanchor_s(summaries),
        per_class_hour("teacher_commands", summaries), per_class_hour("hand_backs", summaries), sum(s.alerts for s in summaries),
        alert_resolution(summaries), latency_p95(t for s in summaries for t in s.floor_yield_ms),
        latency_p95(t for s in summaries for t in s.invitation_ms), sum(s.privacy_incidents for s in summaries),
        sum(s.critical_failures for s in summaries))


# --- the admission rule (OUT-D32) ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AdmissionEvidence:
    """The numbers the rule reads, as the analysis and the snapshot give them; none is a guess (a missing one is `None`)."""

    gain_difference: Fraction | None  # points: Lumi's set minus the teacher's, delayed receptive gain
    gain_interval_low: Fraction | None  # the lower bound of its cluster-adjusted 95 % interval
    gini_lumi: Fraction | None
    gini_control: Fraction | None
    privacy_incidents: int | None
    critical_failures: int | None
    floor_yield_p95_ms: int | None
    invitation_p95_ms: int | None
    disruption_lumi: Fraction | None  # the teachers' rating of disruption, higher is worse
    disruption_control: Fraction | None
    guardian_opt_in: Fraction | None
    capability_benchmark_passed: bool | None  # `007` EVL-D27 for the exact room configuration


CRITERIA = ("capability_benchmark", "gain_difference", "gain_interval", "turn_equity", "privacy", "safety", "floor_latency",
            "invitation_latency",
            "disruption", "guardian_opt_in")


@dataclass(frozen=True)
class AdmissionVerdict:
    """`met` says for each criterion of `CRITERIA` whether the evidence meets it; `admitted` is true only when all do."""

    met: tuple[tuple[str, bool], ...]

    @property
    def admitted(self) -> bool:
        return all(ok for _, ok in self.met)

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(name for name, ok in self.met if not ok)


def admit(rule: AdmissionRule, evidence: AdmissionEvidence) -> AdmissionVerdict:
    e = evidence
    results = (
        ("capability_benchmark", e.capability_benchmark_passed is True or not rule.requires_capability_benchmark),
        ("gain_difference", e.gain_difference is not None and e.gain_difference >= rule.min_gain_difference),
        ("gain_interval", e.gain_interval_low is not None and e.gain_interval_low > rule.interval_floor),
        ("turn_equity", e.gini_lumi is not None and e.gini_control is not None and e.gini_lumi <= e.gini_control + rule.turn_equity_margin),
        ("privacy", e.privacy_incidents is not None and e.privacy_incidents <= rule.max_privacy_incidents),
        ("safety", e.critical_failures is not None and e.critical_failures <= rule.max_critical_failures),
        ("floor_latency", e.floor_yield_p95_ms is not None and e.floor_yield_p95_ms <= rule.max_floor_yield_p95_ms),
        ("invitation_latency", e.invitation_p95_ms is not None and e.invitation_p95_ms <= rule.max_invitation_p95_ms),
        ("disruption", e.disruption_lumi is not None and e.disruption_control is not None
         and e.disruption_lumi <= e.disruption_control + rule.max_disruption_worsening),
        ("guardian_opt_in", e.guardian_opt_in is not None and e.guardian_opt_in >= rule.min_guardian_opt_in),
    )
    return AdmissionVerdict(results)
