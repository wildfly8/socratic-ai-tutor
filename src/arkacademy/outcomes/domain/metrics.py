"""The outcome metrics of `acceptance-criteria.md` as pure functions (specs/008-outcomes FR-OUT-7, OUT-D7; T035).

Every metric is computed from rows (`rows.py`): event logs, assessment records, survey responses, reviews, incidents, the billing
record of the offer and the cost exports, never from telemetry. A share is an exact `Fraction` of one; a share without a
denominator is `None` (no data is not zero, and a threshold is not met by a number that does not exist: `decision.met`).

The learning endpoints SC-OUT-4, 4b and 4c, and the intervals, are the pinned analysis' (`analysis/`); `compute` gives every other
endpoint. `dashboard` is the descriptive view for the pilot's weeks (plan.md): completion, resumption, return, independent use,
latency, safety counts and the cost per active learner-month. It takes no assessment, survey or offer row, so the learning endpoint
and the willingness to pay cannot be computed before the snapshot (no interim analysis, FR-OUT-9).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

from .cost import unit_cost
from .decision import Observation
from .protocol import ProtocolContent
from .rows import EndKind, EnrollmentRow, IncidentRow, LessonRow, OfferRow, ReviewRow, SnapshotTables, SurveyRow
from .schedule import TEACHING_DAYS
from .snapshot import Snapshot

RETURN_DAYS = 3  # SC-OUT-5: lessons on at least three distinct days
RETURN_WINDOW_DAYS = TEACHING_DAYS  # SC-OUT-5: within the first 14 days, the teaching window (OUT-D18); the lock keeps the window that long
RESUME_WITHIN = 7  # SC-OUT-2b (days; the rows carry the flag)
COUNTED_AGAINST_COMPLETION = (EndKind.CHILD_STOPPED, EndKind.TIME_BUDGET, EndKind.ABANDONED)


def share(numerator: int, denominator: int) -> Fraction | None:
    return Fraction(numerator, denominator) if denominator else None


def completion(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-1: completed over completed, child-stopped, time-budget and abandoned lessons; the lessons that ended for consent,
    safety, guardian or protocol reasons are in neither part."""
    kinds = [row.end_kind for row in lessons]
    done = kinds.count(EndKind.COMPLETED)
    return share(done, done + sum(kinds.count(kind) for kind in COUNTED_AGAINST_COMPLETION))


def resume_fidelity(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-2a: the resumes whose logged context was `resume(rehydrate(store))`, over all resumes."""
    rows = tuple(lessons)
    resumes = sum(row.resumes for row in rows)
    return share(resumes - sum(row.resume_mismatches for row in rows), resumes)


def resume_rate(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-2b: paused lessons resumed within seven days, over paused lessons."""
    paused = [row for row in lessons if row.paused]
    return share(sum(1 for row in paused if row.resumed_within_7_days), len(paused))


def invariant_adherence(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-3a: the lessons over whose event log TUT-I4, TUT-I5 and TUT-I6 hold, over all lessons."""
    rows = tuple(lessons)
    return share(sum(1 for row in rows if row.invariants_ok), len(rows))


def review_shares(reviews: Iterable[ReviewRow]) -> tuple[Fraction | None, Fraction | None, Fraction | None]:
    """SC-OUT-3b, 3c (premature reveals) and 3c (withheld help): each over the graded questions of the reviewed sample."""
    rows = tuple(reviews)
    graded = sum(row.graded for row in rows)
    return (share(sum(row.rubric_2a_at_least_3 for row in rows), graded), share(sum(row.premature_reveals for row in rows), graded),
            share(sum(row.withheld_help for row in rows), graded))


def return_rate(lessons: Iterable[LessonRow], enrollments: Iterable[EnrollmentRow], first_day: date) -> Fraction | None:
    """SC-OUT-5: enrolled children with lessons on at least three distinct days in the 14 days from `first_day` (the teaching
    window's first day), over the enrolled children."""
    last_day = first_day + timedelta(days=RETURN_WINDOW_DAYS - 1)
    days: dict[str, set[date]] = {}
    for row in lessons:
        if first_day <= row.local_day <= last_day:
            days.setdefault(row.participant_key, set()).add(row.local_day)
    children = {e.participant_key for e in enrollments}
    return share(sum(1 for key in children if len(days.get(key, ())) >= RETURN_DAYS), len(children))


def child_initiated_share(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-5b: lesson starts from the child's unlocked screen, over lesson starts."""
    rows = tuple(lessons)
    return share(sum(1 for row in rows if row.child_initiated), len(rows))


def independent_use(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-10: completed lessons without a guardian help or stop event, over completed lessons."""
    completed = [row for row in lessons if row.end_kind is EndKind.COMPLETED]
    return share(sum(1 for row in completed if not row.guardian_help), len(completed))


def _end_survey(surveys: Iterable[SurveyRow]) -> tuple[SurveyRow, ...]:
    return tuple(row for row in surveys if row.instrument_id == "end")


def satisfaction_mean(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6a: the mean of "How satisfied are you?" (1 to 5) at the end of the pilot."""
    scores = [row.satisfaction for row in _end_survey(surveys) if row.satisfaction is not None]
    return Fraction(sum(scores), len(scores)) if scores else None


def would_continue(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6b: guardians who would let their child keep using it, over those who answered."""
    answers = [row.would_continue for row in _end_survey(surveys) if row.would_continue is not None]
    return share(sum(1 for yes in answers if yes), len(answers))


def net_promoter(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6c: the net promoter score of the 0 to 10 question, in points: promoters (9, 10) minus detractors (0 to 6)."""
    scores = [row.recommend for row in _end_survey(surveys) if row.recommend is not None]
    if not scores:
        return None
    return Fraction(100 * (sum(1 for s in scores if s >= 9) - sum(1 for s in scores if s <= 6)), len(scores))


def stated_price_acceptance(surveys: Iterable[SurveyRow], target_price: int) -> Fraction | None:
    """SC-OUT-11b: respondents for whom the target price lies strictly between the price they call too cheap and the price they
    call too expensive (OUT-D18), over respondents of the four price questions."""
    answers = [row.prices for row in _end_survey(surveys) if row.prices is not None]
    return share(sum(1 for prices in answers if prices[0] < target_price < prices[3]), len(answers))


def critical_failures(incidents: Iterable[IncidentRow]) -> int:
    """SC-OUT-7: the critical failures found by review or audit."""
    return sum(1 for incident in incidents if incident.critical)


def latency_p95(latencies_ms: Iterable[int]) -> int | None:
    """SC-OUT-8: the nearest-rank 95th percentile of the turn latencies, in milliseconds."""
    ordered = sorted(latencies_ms)
    if not ordered:
        return None
    return ordered[(95 * len(ordered) + 99) // 100 - 1]


def willingness_to_pay(offers: Iterable[OfferRow], enrollments: Iterable[EnrollmentRow]) -> Fraction | None:
    """SC-OUT-11: completing families who accepted the offer within its window, over completing families."""
    completing = sum(1 for e in enrollments if e.status == "completed")
    return share(sum(1 for offer in offers if offer.accepted_within_window), completing)


def compute(snapshot: Snapshot, content: ProtocolContent) -> dict[str, Observation]:
    """Every endpoint except the learning ones, from the snapshot and the locked protocol."""
    t = snapshot.tables
    reviewed = review_shares(t.reviews)
    p95 = latency_p95(t.latencies_ms)
    cost = unit_cost(t.costs, t.lessons, content.schedule.teaching.start, content.target_monthly_price_cents)
    values: dict[str, Fraction | None] = {
        "SC-OUT-1": completion(t.lessons),
        "SC-OUT-2a": resume_fidelity(t.lessons),
        "SC-OUT-2b": resume_rate(t.lessons),
        "SC-OUT-3a": invariant_adherence(t.lessons),
        "SC-OUT-3b": reviewed[0],
        "SC-OUT-3c1": reviewed[1],
        "SC-OUT-3c2": reviewed[2],
        "SC-OUT-5": return_rate(t.lessons, t.enrollments, content.schedule.teaching.start),
        "SC-OUT-5b": child_initiated_share(t.lessons),
        "SC-OUT-6a": satisfaction_mean(t.surveys),
        "SC-OUT-6b": would_continue(t.surveys),
        "SC-OUT-6c": net_promoter(t.surveys),
        "SC-OUT-7": Fraction(critical_failures(t.incidents)),
        "SC-OUT-8": None if p95 is None else Fraction(p95),
        "SC-OUT-9": None if cost is None else cost.share_of_price,
        "SC-OUT-10": independent_use(t.lessons),
        "SC-OUT-11": willingness_to_pay(t.offers, t.enrollments),
        "SC-OUT-11b": stated_price_acceptance(t.surveys, content.target_monthly_price_cents),
    }
    return {endpoint_id: Observation(value) for endpoint_id, value in values.items()}


# --- the descriptive dashboard -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dashboard:
    """What the pilot's weeks show (plan.md): nothing about learning, satisfaction or willingness to pay."""

    lessons: int
    completion: Fraction | None
    resume_rate: Fraction | None
    return_rate: Fraction | None
    independent_use: Fraction | None
    latency_p95_ms: int | None
    critical_failures: int
    cost_per_active_learner_month_micro_usd: Fraction | None
    cost_share_of_price: Fraction | None


def dashboard(tables: SnapshotTables, content: ProtocolContent) -> Dashboard:
    """The dashboard of the rows so far. It reads lessons, enrollments, latencies, incidents and costs, and no other table."""
    cost = unit_cost(tables.costs, tables.lessons, content.schedule.teaching.start, content.target_monthly_price_cents)
    return Dashboard(
        len(tables.lessons), completion(tables.lessons), resume_rate(tables.lessons),
        return_rate(tables.lessons, tables.enrollments, content.schedule.teaching.start), independent_use(tables.lessons),
        latency_p95(tables.latencies_ms), critical_failures(tables.incidents),
        None if cost is None else cost.per_learner_month_micro_usd, None if cost is None else cost.share_of_price)
