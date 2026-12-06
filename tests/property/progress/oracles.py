"""Independent oracles for LRN-I1 to LRN-I4: the predicates and the fold of invariants.md written from the spec's text, not
from the code (docs/implementing-a-context.md, `pt-step`).

Nothing here imports `step`, `fold` or `build_report`. `expected_concept` follows the bullet list of "The model" in
invariants.md one line at a time, with plain strings and dictionaries; `to_snapshot` turns its answer into the aggregate's
value so that a J-state can be built from the spec alone, without running the implementation's fold. The predicates of
LRN-I2 (P (a) and (b)) and LRN-I4 (P (a) to (d)) read the evidence alone: they never look at a snapshot to say what the evidence
shows, only to compare it with that.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from datetime import date, datetime, timedelta

from socratic_ai_tutor.progress.domain.concept import Articulation, ConceptSnapshot, ConceptState
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome
from socratic_ai_tutor.progress.domain.progress import AppliedEvidence, AppliedSession, LearnerProgress
from socratic_ai_tutor.progress.domain.report import DatedConcept, ProgressReport, ReportPeriod

INTERVAL_DAYS = {1: 0, 2: 1, 3: 2, 4: 4, 5: 7}  # "interval = [0, 1, 2, 4, 7] days for boxes 1-5"


def key_of(e: Evidence) -> tuple[datetime, str, str]:
    """"key(e) = (occurredAt, eventId, concept)"."""
    return (e.occurred_at, e.event_id, e.concept_id)


def canonical(records) -> list[Evidence]:
    """"The fold F over E_c in canonical (key) order"."""
    return sorted(records, key=key_of)


def expected_concept(records) -> dict | None:
    """F over E_c in canonical order, by the text of invariants.md; None for a concept with no evidence ("Unseen")."""
    state, box = "Unseen", None
    sessions: set[str] = set()
    days: set[date] = set()
    last_articulation = last_at = next_at = last_key = last_inquiry = None
    for e in canonical(records):
        if state == "Unseen":  # "every step first: if Unseen -> Met, box := 1"
            state, box = "Met", 1
        if e.outcome is Outcome.INDEPENDENT:
            sessions.add(e.session_id)
            days.add(e.local_day)
            box = min(box + 1, 5)
            last_articulation = "Independent"
            state = "Understood" if len(sessions) >= 2 and len(days) >= 2 else "Practicing"
        elif e.outcome is Outcome.SUPPORTED:
            last_articulation = "Supported"
            state = "Practicing" if sessions else "Met"
        elif e.outcome is Outcome.EXPLAINED:
            last_articulation = "Explained"
            box = 1
            state = "Practicing" if sessions else "Met"
        # Unverified: "box, state and lastArticulation unchanged"; the schedule step below still runs
        last_at = e.occurred_at  # "every step last"
        next_at = last_at + timedelta(days=INTERVAL_DAYS[box])
        last_key = key_of(e)
        last_inquiry = (e.inquiry_id, e.inquiry_version)
    if state == "Unseen":
        return None
    return dict(state=state, box=box, last_at=last_at, next_at=next_at, indep_sessions=frozenset(sessions),
                indep_days=frozenset(days), last_articulation=last_articulation, last_key=last_key, last_inquiry=last_inquiry)


def to_snapshot(expected: dict) -> ConceptSnapshot:
    return ConceptSnapshot(
        state=ConceptState(expected["state"]), box=expected["box"], last_at=expected["last_at"], next_at=expected["next_at"],
        indep_sessions=expected["indep_sessions"], indep_days=expected["indep_days"],
        last_articulation=Articulation(expected["last_articulation"]) if expected["last_articulation"] else None,
        last_key=expected["last_key"], last_inquiry=expected["last_inquiry"])


def as_dict(concept: ConceptSnapshot) -> dict:
    return dict(state=concept.state.value, box=concept.box, last_at=concept.last_at, next_at=concept.next_at,
                indep_sessions=concept.indep_sessions, indep_days=concept.indep_days,
                last_articulation=concept.last_articulation.value if concept.last_articulation else None,
                last_key=concept.last_key, last_inquiry=concept.last_inquiry)


def records_by_concept(progress: LearnerProgress) -> dict[str, list[Evidence]]:
    return group_by_concept(a.evidence for a in progress.evidence.values())


def group_by_concept(records) -> dict[str, list[Evidence]]:
    grouped: dict[str, list[Evidence]] = defaultdict(list)
    for e in records:
        grouped[e.concept_id].append(e)
    return dict(grouped)


def build_j1_state(learner_id: str, records: list[Evidence], sessions=()) -> LearnerProgress:
    """A state satisfying J of LRN-I1 and nothing more, built from the spec's fold: the records get versions 1, 2, ... in the
    order given (an arbitrary arrival order) and every concept is the oracle's F of its records."""
    evidence = {(e.event_id, e.concept_id): AppliedEvidence(e, number) for number, e in enumerate(records, start=1)}
    facts = {f.event_id: AppliedSession(f, len(records) + number) for number, f in enumerate(sessions, start=1)}
    concepts = {concept: to_snapshot(expected_concept(group)) for concept, group in group_by_concept(records).items()}
    return LearnerProgress(learner_id, len(records) + len(facts), evidence, facts, concepts)


# --- LRN-I1 ------------------------------------------------------------------------------------------------------------------


def i1_p(progress: LearnerProgress) -> bool:
    """For every concept c, σ(c) = F(E_c) in canonical order; a concept with no evidence has no snapshot."""
    grouped = records_by_concept(progress)
    if set(progress.concepts) != set(grouped):
        return False
    return all(as_dict(progress.concepts[concept]) == expected_concept(group) for concept, group in grouped.items())


def i1_s1(progress: LearnerProgress) -> bool:
    """E holds each (eventId, concept) once, and each record is stored under its own key."""
    return all(key == (applied.evidence.event_id, applied.evidence.concept_id) for key, applied in progress.evidence.items())


def i1_s2(progress: LearnerProgress) -> bool:
    """σ(c).lastKey = max{key(e) | e in E_c}."""
    return all(progress.concepts[concept].last_key == max(key_of(e) for e in group)
               for concept, group in records_by_concept(progress).items())


def i1_versions(progress: LearnerProgress) -> bool:
    """The versions of the applied facts are exactly 1 .. version, each once (what a report's cut-off relies on)."""
    seqs = sorted([a.seq for a in progress.evidence.values()] + [a.seq for a in progress.sessions.values()])
    return seqs == list(range(1, progress.version + 1))


def j1(progress: LearnerProgress) -> bool:
    return i1_p(progress) and i1_s1(progress) and i1_s2(progress) and i1_versions(progress)


def resolved_claims_of(records) -> dict[str, frozenset[str]]:
    """"The claims resolved per inquiry: R(E) = {(inquiry, claim) | e in E}", grouped by the inquiry's id."""
    resolved: dict[str, set[str]] = defaultdict(set)
    for e in records:
        resolved[e.inquiry_id].add(e.claim_id)
    return {inquiry: frozenset(claims) for inquiry, claims in resolved.items()}


# --- LRN-I2 ------------------------------------------------------------------------------------------------------------------


def last_verified(group: list[Evidence]) -> Evidence | None:
    """The latest record of the concept in canonical order that is not Unverified."""
    verified = [e for e in canonical(group) if e.outcome is not Outcome.UNVERIFIED]
    return verified[-1] if verified else None


def two_sessions_on_two_days(group: list[Evidence]) -> bool:
    """Independent articulations from two distinct sessions on two distinct local days: two of them that share neither (the
    clarification of LRN-I2: the two counts say exactly this)."""
    independent = [e for e in group if e.outcome is Outcome.INDEPENDENT]
    return any(a.session_id != b.session_id and a.local_day != b.local_day for a in independent for b in independent)


def understood_by_evidence(group: list[Evidence]) -> bool:
    """P (a) read from E_c alone, and its converse (a consequence of the rule of LRN-D2): independent articulations in two
    sessions on two days exist and the latest record that is not Unverified is Independent."""
    latest = last_verified(group)
    return bool(two_sessions_on_two_days(group) and latest is not None and latest.outcome is Outcome.INDEPENDENT)


def confident_by_evidence(group: list[Evidence]) -> bool:
    """P (b) read from E_c alone: the latest record that is not Unverified is Independent (which means E_c holds an Independent
    record)."""
    latest = last_verified(group)
    return latest is not None and latest.outcome is Outcome.INDEPENDENT


def i2_p_a(progress: LearnerProgress) -> bool:
    """Understood => E_c holds independent articulations from two sessions on two days, and the latest record that is not
    Unverified is Independent."""
    return all(understood_by_evidence(group) for concept, group in records_by_concept(progress).items()
               if progress.concepts[concept].state is ConceptState.UNDERSTOOD)


def i2_p_b(progress: LearnerProgress) -> bool:
    """conf(σ(c)) = high => E_c holds an Independent record and the latest record that is not Unverified is Independent."""
    return all(confident_by_evidence(group) for concept, group in records_by_concept(progress).items()
               if confidence_value(progress.concepts[concept]) == "high")


def confidence_value(concept: ConceptSnapshot) -> str:
    """"conf(σ) = high if σ.lastArticulation = Independent, none if σ.state = Unseen, else low" (LRN-D15)."""
    if concept.state is ConceptState.UNSEEN:
        return "none"
    return "high" if concept.last_articulation is Articulation.INDEPENDENT else "low"


def i2_p(progress: LearnerProgress) -> bool:
    return i2_p_a(progress) and i2_p_b(progress)


def i2_converse(progress: LearnerProgress) -> bool:
    """Understood exactly when the evidence supports it, and confident exactly when it supports that (soundness is P; completeness
    keeps a concept from being held back)."""
    return all((progress.concepts[concept].state is ConceptState.UNDERSTOOD) == understood_by_evidence(group)
               and (confidence_value(progress.concepts[concept]) == "high") == confident_by_evidence(group)
               for concept, group in records_by_concept(progress).items())


def i2_fold_lemma(progress: LearnerProgress) -> bool:
    """indepSessions and indepDays are exactly the sessions and days of the Independent records of E_c; lastArticulation is the
    outcome of the last record that is not Unverified (none if there is none); Understood needs both counts at 2."""
    for concept, group in records_by_concept(progress).items():
        independent = [e for e in group if e.outcome is Outcome.INDEPENDENT]
        snapshot = progress.concepts[concept]
        if snapshot.indep_sessions != {e.session_id for e in independent} or snapshot.indep_days != {e.local_day for e in independent}:
            return False
        latest = last_verified(group)
        if (snapshot.last_articulation.value if snapshot.last_articulation else None) != (latest.outcome.value.capitalize() if latest else None):
            return False
        if snapshot.state is ConceptState.UNDERSTOOD and not (len(snapshot.indep_sessions) >= 2 and len(snapshot.indep_days) >= 2):
            return False
    return True


def j2(progress: LearnerProgress) -> bool:
    return i2_p(progress) and j1(progress) and i2_fold_lemma(progress)


# --- LRN-I3 ------------------------------------------------------------------------------------------------------------------


def i3_p(progress: LearnerProgress) -> bool:
    """For every concept with evidence, box in 1..5 and nextAt = lastAt + interval(box) >= lastAt; an unseen concept has no box
    and no schedule."""
    for concept in progress.concepts.values():
        if not snapshot_i3(concept) or concept.state is ConceptState.UNSEEN:
            return False
    unseen = progress.concept("c-never-seen")
    return (unseen.box, unseen.last_at, unseen.next_at) == (None, None, None) and unseen.state is ConceptState.UNSEEN


def snapshot_i3(concept: ConceptSnapshot) -> bool:
    """I3's P for one snapshot."""
    if concept.state is ConceptState.UNSEEN:
        return (concept.box, concept.last_at, concept.next_at) == (None, None, None)
    return (concept.box in INTERVAL_DAYS and concept.last_at is not None
            and concept.next_at == concept.last_at + timedelta(days=INTERVAL_DAYS[concept.box])
            and concept.next_at >= concept.last_at)


# --- LRN-I4 ------------------------------------------------------------------------------------------------------------------

ALLOWED_FIELDS = {"learner_id", "cut_off", "period", "met", "articulated", "understood", "sessions_completed", "active_minutes"}


def i4_expected(progress: LearnerProgress, cut_off: int, period: ReportPeriod | None) -> dict:
    """Every field of the report, recomputed from E<=v and Life<=v by the text of P (a) to (c)."""
    evidence = [a.evidence for a in progress.evidence.values() if a.seq <= cut_off]
    facts = [a.fact for a in progress.sessions.values() if a.seq <= cut_off]
    met: dict[str, date] = {}
    articulated: dict[str, date] = {}
    for e in canonical(evidence):  # "each with the day of its first evidence"
        met.setdefault(e.concept_id, e.local_day)
        if e.outcome is Outcome.INDEPENDENT:
            articulated.setdefault(e.concept_id, e.local_day)
    understood = [concept for concept, group in group_by_concept(evidence).items() if understood_by_evidence(group)]
    counted = [f for f in facts if period is None or period.start <= f.local_day <= period.end]
    return dict(
        learner_id=progress.learner_id, cut_off=cut_off, period=period,
        met=tuple(sorted((DatedConcept(c, d) for c, d in met.items()), key=lambda x: (x.day, x.concept_id))),
        articulated=tuple(sorted((DatedConcept(c, d) for c, d in articulated.items()), key=lambda x: (x.day, x.concept_id))),
        understood=tuple(sorted(understood)),
        sessions_completed=len([f for f in counted if f.completed]),
        active_minutes=sum(f.active_seconds for f in counted) // 60)


def i4_p(progress: LearnerProgress, report: ProgressReport) -> bool:
    """(a) to (d) for one report of this learner."""
    typed = {f.name for f in dataclasses.fields(report)}
    closed = typed == ALLOWED_FIELDS and all(
        isinstance(value, (str, int, date, tuple, ReportPeriod, type(None))) for value in vars(report).values())
    return closed and vars(report) == i4_expected(progress, report.cut_off, report.period)


def j4(progress: LearnerProgress) -> bool:
    """The state satisfies J of LRN-I4: S4.1 (sigma = F(E)) and every stored report states what E<=v and Life<=v show."""
    return j1(progress) and all(i4_p(progress, report) for report in progress.reports)
