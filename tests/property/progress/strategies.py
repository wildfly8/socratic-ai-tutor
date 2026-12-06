"""Factories and generators for the progress context's evidence (specs/002-learner-progress T052).

Everything is synthetic: invented concept ids, inquiries, sessions and times. Times are hours after `BASE`, a Monday at 00:00 in
the test zone `ZONE` (a fixed offset of minus eight hours, so that no tz database is needed); `local_day_of` is the rule intake
applies in a learner's zone. The hours the generators draw include the instants around the local midnights, because two
independent articulations count toward understanding only on two different local days (LRN-D2).

`j1_progresses` draws states that satisfy the strengthened invariant J of LRN-I1 and nothing else (every other field is
arbitrary: the order of arrival, the session facts); the oracles that decide whether a state satisfies J live in `oracles.py`,
written from the spec's text independently of the implementation (docs/implementing-a-context.md, `pt-step`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from hypothesis import strategies as st

from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.progress.domain.report import ReportPeriod

ZONE = timezone(timedelta(hours=-8), "PST")
BASE = datetime(2027, 1, 18, 8, 0, tzinfo=UTC)  # a Monday; 00:00 in ZONE
LEARNER = "learner-synthetic-1"

CONCEPTS = ("c-modus-ponens", "c-valid-argument", "c-sound-argument", "c-fallacy")
SESSIONS = ("sess-1", "sess-2", "sess-3", "sess-4")
INQUIRIES = ("inq-logic", "inq-argument")
CLAIMS = ("claim-1", "claim-2", "claim-3")
OUTCOMES = (Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.EXPLAINED)


def at(hours: float = 0) -> datetime:
    return BASE + timedelta(hours=hours)


def local_day_of(when: datetime) -> date:
    return when.astimezone(ZONE).date()


def evidence(event_id: str = "evt-1", outcome: Outcome = Outcome.INDEPENDENT, *, concept: str = "c-modus-ponens",
             session: str = "sess-1", hours: float = 0, inquiry: str = "inq-logic", version: int = 1,
             claim: str = "claim-1") -> Evidence:
    when = at(hours)
    return Evidence(event_id, concept, session, inquiry, version, claim, outcome, when, local_day_of(when))


def independent(event_id: str = "evt-1", hours: float = 0, **keywords: object) -> Evidence:
    return evidence(event_id, Outcome.INDEPENDENT, hours=hours, **keywords)  # type: ignore[arg-type]


def unverified(event_id: str = "evt-1", hours: float = 0, **keywords: object) -> Evidence:
    return evidence(event_id, Outcome.UNVERIFIED, hours=hours, **keywords)  # type: ignore[arg-type]


def supported(event_id: str = "evt-1", hours: float = 0, **keywords: object) -> Evidence:
    return evidence(event_id, Outcome.SUPPORTED, hours=hours, **keywords)  # type: ignore[arg-type]


def explained(event_id: str = "evt-1", hours: float = 0, **keywords: object) -> Evidence:
    return evidence(event_id, Outcome.EXPLAINED, hours=hours, **keywords)  # type: ignore[arg-type]


def event_records(event_id: str, outcome: Outcome, concepts: tuple[str, ...], *, session: str = "sess-1", hours: float = 0,
                  inquiry: str = "inq-logic", version: int = 1, claim: str = "claim-1") -> tuple[Evidence, ...]:
    """The records of one `QuestionResolved@v2`: one for each concept of its claim, sharing everything else."""
    return tuple(evidence(event_id, outcome, concept=concept, session=session, hours=hours, inquiry=inquiry, version=version,
                          claim=claim) for concept in concepts)


def session_fact(event_id: str = "close-1", *, hours: float = 0, session: str = "sess-1", completed: bool = True,
                 seconds: int = 600) -> SessionFact:
    when = at(hours)
    return SessionFact(event_id, session, when, local_day_of(when), completed, seconds)


def progress_of(*records: Evidence | SessionFact, learner: str = LEARNER) -> LearnerProgress:
    """A learner's progress after applying the records in the order given."""
    state = LearnerProgress(learner)
    for record in records:
        state, _ = state.apply_session(record) if isinstance(record, SessionFact) else state.apply_evidence(record)
    return state


# --- generators ------------------------------------------------------------------------------------------------------


EVENT_NUMBERS = st.integers(0, 40)
HOURS = st.sampled_from([0, 0, 1, 5, 14, 15, 23, 24, 24.5, 30, 39, 47, 48, 49, 72, 96, 120])  # ties and local midnights are common


@st.composite
def evidence_records(draw: st.DrawFn, event_id: str | None = None) -> Evidence:
    number = draw(EVENT_NUMBERS)
    return evidence(event_id or f"evt-{number:02d}", draw(st.sampled_from(OUTCOMES)), concept=draw(st.sampled_from(CONCEPTS)),
                    session=draw(st.sampled_from(SESSIONS)), hours=draw(HOURS), inquiry=draw(st.sampled_from(INQUIRIES)),
                    version=draw(st.integers(1, 3)), claim=draw(st.sampled_from(CLAIMS)))


def evidence_lists(*, min_size: int = 0, max_size: int = 10) -> st.SearchStrategy[list[Evidence]]:
    """Records with distinct (event, concept) keys, in arrival order: several of them may be records of one event."""
    return st.lists(evidence_records(), min_size=min_size, max_size=max_size, unique_by=lambda e: (e.event_id, e.concept_id))


@st.composite
def events(draw: st.DrawFn, event_id: str | None = None) -> tuple[Evidence, ...]:
    """One resolved question as the contract publishes it: one outcome, one session, one claim, one or more concepts."""
    number = draw(EVENT_NUMBERS)
    concepts = tuple(draw(st.lists(st.sampled_from(CONCEPTS), min_size=1, max_size=3, unique=True)))
    return event_records(event_id or f"evt-{number:02d}", draw(st.sampled_from(OUTCOMES)), concepts,
                         session=draw(st.sampled_from(SESSIONS)), hours=draw(HOURS), inquiry=draw(st.sampled_from(INQUIRIES)),
                         version=draw(st.integers(1, 3)), claim=draw(st.sampled_from(CLAIMS)))


@st.composite
def session_facts(draw: st.DrawFn, event_id: str | None = None) -> SessionFact:
    number = draw(st.integers(0, 12))
    return session_fact(event_id or f"close-{number:02d}", hours=draw(HOURS), session=draw(st.sampled_from(SESSIONS)),
                        completed=draw(st.booleans()), seconds=draw(st.sampled_from([0, 59, 60, 61, 300, 540, 719, 720])))


def session_fact_lists(*, max_size: int = 5) -> st.SearchStrategy[list[SessionFact]]:
    return st.lists(session_facts(), max_size=max_size, unique_by=lambda f: f.event_id)


@st.composite
def periods(draw: st.DrawFn) -> ReportPeriod | None:
    if draw(st.booleans()):
        return None
    start = date(2027, 1, 18) + timedelta(days=draw(st.integers(-1, 3)))
    return ReportPeriod(start, start + timedelta(days=draw(st.integers(0, 6))))


# --- states satisfying J (built from the oracles, not from the implementation's fold) ----------------------------------------


@st.composite
def j1_progresses(draw: st.DrawFn, *, min_records: int = 0, max_records: int = 8) -> LearnerProgress:
    """A state satisfying J of LRN-I1 and nothing else: random evidence and session facts in a random arrival order, every
    concept the oracle's F of its records, every other field arbitrary (reachable or not)."""
    from tests.property.progress import oracles

    records = draw(evidence_lists(min_size=min_records, max_size=max_records))
    facts = draw(session_fact_lists())
    return oracles.build_j1_state(LEARNER, draw(st.permutations(records)), facts)
