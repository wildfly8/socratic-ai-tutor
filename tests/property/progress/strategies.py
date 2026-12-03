"""Factories and generators for the progress context's evidence (specs/002-learner-progress T010).

Everything is synthetic: invented item ids, session ids and times. Times are hours after `BASE` (a Monday, 09:00 in
Seoul); `local_day_of` is the rule intake applies (the learner's zone, Asia/Seoul for the pilot), here as a fixed +09:00
offset so that no tz database is needed.

`j1_progresses` draws states that satisfy the strengthened invariant J of LRN-I1 and nothing else (every other field is
arbitrary: the order of arrival, the lesson facts); the oracles that decide whether a state satisfies J live in `oracles.py`, written from the
spec's text independently of the implementation (docs/implementing-a-context.md, `pt-step`).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from hypothesis import strategies as st

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.progress.domain.report import ReportPeriod

UTC = timezone.utc
KST = timezone(timedelta(hours=9))
BASE = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)  # a Monday; 09:00 in Seoul
LEARNER = "child-synthetic-1"

ITEMS = ("item-brave", "item-calm", "item-dog", "item-moon")
SESSIONS = ("sess-1", "sess-2", "sess-3", "sess-4")
RECALL_OUTCOMES = (Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED)
INTRODUCTION_OUTCOMES = (Outcome.ANSWERED, Outcome.REVEALED)


def at(hours: float = 0) -> datetime:
    return BASE + timedelta(hours=hours)


def local_day_of(when: datetime) -> date:
    return when.astimezone(KST).date()


def evidence(event_id: str = "evt-1", kind: Kind = Kind.INTRODUCTION, outcome: Outcome | None = None, *,
             item: str = "item-brave", session: str = "sess-1", hours: float = 0, version: int = 1) -> Evidence:
    if outcome is None:
        outcome = Outcome.ANSWERED if kind is Kind.INTRODUCTION else Outcome.INDEPENDENT
    when = at(hours)
    return Evidence(event_id, session, item, version, kind, outcome, when, local_day_of(when))


def intro(event_id: str = "evt-1", hours: float = 0, outcome: Outcome = Outcome.ANSWERED, **keywords) -> Evidence:
    return evidence(event_id, Kind.INTRODUCTION, outcome, hours=hours, **keywords)


def recall(event_id: str = "evt-2", outcome: Outcome = Outcome.INDEPENDENT, hours: float = 0, **keywords) -> Evidence:
    return evidence(event_id, Kind.RECALL, outcome, hours=hours, **keywords)


def lesson(event_id: str = "life-1", *, hours: float = 0, session: str = "sess-1", completed: bool = True,
           seconds: int = 600) -> LessonFact:
    when = at(hours)
    return LessonFact(event_id, session, when, local_day_of(when), completed, seconds)


def progress_of(*records: Evidence | LessonFact, learner: str = LEARNER) -> LearnerProgress:
    """A learner's progress after applying the records in the order given."""
    state = LearnerProgress(learner)
    for record in records:
        state, _ = state.apply_lesson(record) if isinstance(record, LessonFact) else state.apply_evidence(record)
    return state


# --- generators ------------------------------------------------------------------------------------------------------

EVENT_NUMBERS = st.integers(0, 40)
HOURS = st.sampled_from([0, 0, 1, 5, 14, 15, 24, 24.5, 30, 39, 48, 49, 72, 96, 120])  # ties and day boundaries are common
KINDS_AND_OUTCOMES = st.one_of(
    st.tuples(st.just(Kind.INTRODUCTION), st.sampled_from(INTRODUCTION_OUTCOMES)),
    st.tuples(st.just(Kind.RECALL), st.sampled_from(RECALL_OUTCOMES)),
)


@st.composite
def evidence_records(draw, event_id: str | None = None) -> Evidence:
    kind, outcome = draw(KINDS_AND_OUTCOMES)
    number = draw(EVENT_NUMBERS)
    return evidence(event_id or f"evt-{number:02d}", kind, outcome, item=draw(st.sampled_from(ITEMS)),
                    session=draw(st.sampled_from(SESSIONS)), hours=draw(HOURS), version=draw(st.integers(1, 3)))


def evidence_lists(*, min_size: int = 0, max_size: int = 10):
    """Records with distinct event ids, in arrival order."""
    return st.lists(evidence_records(), min_size=min_size, max_size=max_size, unique_by=lambda e: e.event_id)


@st.composite
def lesson_facts(draw, event_id: str | None = None) -> LessonFact:
    number = draw(st.integers(0, 12))
    return lesson(event_id or f"life-{number:02d}", hours=draw(HOURS), session=draw(st.sampled_from(SESSIONS)),
                  completed=draw(st.booleans()), seconds=draw(st.sampled_from([0, 59, 60, 61, 300, 540, 719, 720])))


def lesson_lists(*, max_size: int = 5):
    return st.lists(lesson_facts(), max_size=max_size, unique_by=lambda f: f.event_id)


@st.composite
def periods(draw) -> ReportPeriod | None:
    if draw(st.booleans()):
        return None
    start = date(2027, 1, 18) + timedelta(days=draw(st.integers(-1, 3)))
    return ReportPeriod(start, start + timedelta(days=draw(st.integers(0, 6))))


# --- states satisfying J (built from the oracles, not from the implementation's fold) ----------------------------------------


@st.composite
def j1_progresses(draw, *, min_records: int = 0, max_records: int = 8) -> LearnerProgress:
    """A state satisfying J of LRN-I1 and nothing else: random evidence and lesson facts in a random arrival order, every word
    the oracle's F of its records, every other field arbitrary (reachable or not)."""
    from tests.property.progress import oracles

    records = draw(evidence_lists(min_size=min_records, max_size=max_records))
    lessons = draw(lesson_lists())
    return oracles.build_j1_state(LEARNER, draw(st.permutations(records)), lessons)
