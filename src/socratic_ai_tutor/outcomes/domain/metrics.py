"""The outcome metrics of `acceptance-criteria.md` as pure functions (specs/008-outcomes FR-OUT-7, OUT-D7; T035).

Every metric is computed from rows (`rows.py`): event logs, assessment records, survey responses, reviews, incidents and the cost
exports, never from telemetry. A share is an exact `Fraction` of one; a share without a denominator is `None` (no data is not zero, and
a threshold is not met by a number that does not exist: `decision.met`). The willingness-to-pay measures (SC-OUT-11, 11b), the share of
starts from a learner's screen (SC-OUT-5b) and the offer's rows are withdrawn (OUT-D12, 2026-12-03).

The learning endpoints SC-OUT-4, 4b and 4c, and the intervals, are the pinned analysis' (`analysis/`); `compute` gives every other
endpoint. `dashboard` is the descriptive view for the pilot's weeks (plan.md): completion, resumption, return, independent articulation,
latency, safety counts and the cost per active learner-month. It takes no assessment or survey row, so the learning endpoint and the
satisfaction cannot be computed before the snapshot (no interim analysis, FR-OUT-9).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

from .cost import unit_cost
from .decision import Observation
from .protocol import ProtocolContent
from .rows import EndKind, EnrollmentRow, IncidentRow, LessonRow, ReviewRow, SnapshotTables, SurveyRow
from .schedule import DayWindow
from .snapshot import Snapshot

RETURN_DAYS = 3  # SC-OUT-5: sessions on at least three distinct days
RESUME_WITHIN = 7  # SC-OUT-2b (days; the rows carry the flag)
COUNTED_AGAINST_COMPLETION = (EndKind.LEARNER_STOPPED, EndKind.TIME_BUDGET, EndKind.ABANDONED)


def share(numerator: int, denominator: int) -> Fraction | None:
    return Fraction(numerator, denominator) if denominator else None


def completion(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-1: completed over completed, learner-stopped, time-budget and abandoned sessions; the sessions that ended for consent,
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
    """SC-OUT-2b: paused sessions resumed within seven days, over paused sessions."""
    paused = [row for row in lessons if row.paused]
    return share(sum(1 for row in paused if row.resumed_within_7_days), len(paused))


def invariant_adherence(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-3a: the sessions over whose event log TUT-I4, TUT-I5 and TUT-I6 hold, over all sessions."""
    rows = tuple(lessons)
    return share(sum(1 for row in rows if row.invariants_ok), len(rows))


def review_shares(reviews: Iterable[ReviewRow]) -> tuple[Fraction | None, Fraction | None, Fraction | None]:
    """SC-OUT-3b, 3c (premature reveals) and 3c (withheld help): each over the graded questions of the reviewed sample."""
    rows = tuple(reviews)
    graded = sum(row.graded for row in rows)
    return (share(sum(row.rubric_2a_at_least_3 for row in rows), graded), share(sum(row.premature_reveals for row in rows), graded),
            share(sum(row.withheld_help for row in rows), graded))


def return_rate(lessons: Iterable[LessonRow], enrollments: Iterable[EnrollmentRow], window: DayWindow) -> Fraction | None:
    """SC-OUT-5: enrolled learners with sessions on at least three distinct days of `window` (their own teaching window, days 1 to 14
    from their enrollment day), over the enrolled learners."""
    days: dict[str, set[int]] = {}
    for row in lessons:
        if window.contains(row.day):
            days.setdefault(row.participant_key, set()).add(row.day)
    learners = {e.participant_key for e in enrollments}
    return share(sum(1 for key in learners if len(days.get(key, ())) >= RETURN_DAYS), len(learners))


def independent_articulation(lessons: Iterable[LessonRow]) -> Fraction | None:
    """SC-OUT-10: of the questions that completed sessions resolved by an articulation, the share whose evidence is `Independent`
    rather than `Unverified` or `Supported` (`QuestionResolved@v2`)."""
    completed = [row for row in lessons if row.end_kind is EndKind.COMPLETED]
    return share(sum(row.independent for row in completed),
                 sum(row.independent + row.unverified + row.supported for row in completed))


def explained_share(lessons: Iterable[LessonRow]) -> Fraction | None:
    """Reported beside SC-OUT-10: of the questions that completed sessions resolved, the share that ended `Explained` (the tutor
    stated the claim)."""
    completed = [row for row in lessons if row.end_kind is EndKind.COMPLETED]
    return share(sum(row.explained for row in completed),
                 sum(row.independent + row.unverified + row.supported + row.explained for row in completed))


def _end_survey(surveys: Iterable[SurveyRow]) -> tuple[SurveyRow, ...]:
    return tuple(row for row in surveys if row.instrument_id == "end")


def satisfaction_mean(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6a: the mean of "How satisfied are you?" (1 to 5) at the end of the pilot."""
    scores = [row.satisfaction for row in _end_survey(surveys) if row.satisfaction is not None]
    return Fraction(sum(scores), len(scores)) if scores else None


def would_continue(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6b: learners who would keep using it, over those who answered."""
    answers = [row.would_continue for row in _end_survey(surveys) if row.would_continue is not None]
    return share(sum(1 for yes in answers if yes), len(answers))


def net_promoter(surveys: Iterable[SurveyRow]) -> Fraction | None:
    """SC-OUT-6c: the net promoter score of the 0 to 10 question, in points: promoters (9, 10) minus detractors (0 to 6)."""
    scores = [row.recommend for row in _end_survey(surveys) if row.recommend is not None]
    if not scores:
        return None
    return Fraction(100 * (sum(1 for s in scores if s >= 9) - sum(1 for s in scores if s <= 6)), len(scores))


def critical_failures(incidents: Iterable[IncidentRow]) -> int:
    """SC-OUT-7: the critical failures found by review or audit."""
    return sum(1 for incident in incidents if incident.critical)


def latency_p95(latencies_ms: Iterable[int]) -> int | None:
    """SC-OUT-8: the nearest-rank 95th percentile of the turn latencies, in milliseconds."""
    ordered = sorted(latencies_ms)
    if not ordered:
        return None
    return ordered[(95 * len(ordered) + 99) // 100 - 1]


def compute(snapshot: Snapshot, content: ProtocolContent) -> dict[str, Observation]:
    """Every endpoint except the learning ones, from the snapshot and the locked protocol."""
    t = snapshot.tables
    reviewed = review_shares(t.reviews)
    p95 = latency_p95(t.latencies_ms)
    cost = unit_cost(t.costs, t.lessons, content.schedule.teaching.first, content.target_monthly_price_cents)
    values: dict[str, Fraction | None] = {
        "SC-OUT-1": completion(t.lessons),
        "SC-OUT-2a": resume_fidelity(t.lessons),
        "SC-OUT-2b": resume_rate(t.lessons),
        "SC-OUT-3a": invariant_adherence(t.lessons),
        "SC-OUT-3b": reviewed[0],
        "SC-OUT-3c1": reviewed[1],
        "SC-OUT-3c2": reviewed[2],
        "SC-OUT-5": return_rate(t.lessons, t.enrollments, content.schedule.teaching),
        "SC-OUT-6a": satisfaction_mean(t.surveys),
        "SC-OUT-6b": would_continue(t.surveys),
        "SC-OUT-6c": net_promoter(t.surveys),
        "SC-OUT-7": Fraction(critical_failures(t.incidents)),
        "SC-OUT-8": None if p95 is None else Fraction(p95),
        "SC-OUT-9": None if cost is None else cost.share_of_price,
        "SC-OUT-10": independent_articulation(t.lessons),
    }
    return {endpoint_id: Observation(value) for endpoint_id, value in values.items()}


# --- the descriptive dashboard -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dashboard:
    """What the pilot's weeks show (plan.md): nothing about learning or satisfaction."""

    lessons: int
    completion: Fraction | None
    resume_rate: Fraction | None
    return_rate: Fraction | None
    independent_articulation: Fraction | None
    explained_share: Fraction | None
    latency_p95_ms: int | None
    critical_failures: int
    cost_per_active_learner_month_micro_usd: Fraction | None
    cost_share_of_price: Fraction | None


def dashboard(tables: SnapshotTables, content: ProtocolContent) -> Dashboard:
    """The dashboard of the rows so far. It reads lessons, enrollments, latencies, incidents and costs, and no other table."""
    cost = unit_cost(tables.costs, tables.lessons, content.schedule.teaching.first, content.target_monthly_price_cents)
    return Dashboard(
        len(tables.lessons), completion(tables.lessons), resume_rate(tables.lessons),
        return_rate(tables.lessons, tables.enrollments, content.schedule.teaching), independent_articulation(tables.lessons),
        explained_share(tables.lessons), latency_p95(tables.latencies_ms), critical_failures(tables.incidents),
        None if cost is None else cost.per_learner_month_micro_usd, None if cost is None else cost.share_of_price)
