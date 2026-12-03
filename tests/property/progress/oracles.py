"""Independent oracles for LRN-I1 to LRN-I4: the predicates and the fold of invariants.md written from the spec's text, not
from the code (docs/implementing-a-context.md, `pt-step`).

Nothing here imports `step`, `fold` or `build_report`. `expected_word` follows the bullet list of "The model" in
invariants.md one line at a time, with plain strings and dictionaries; `to_snapshot` turns its answer into the aggregate's
value so that a J-state can be built from the spec alone, without running the implementation's fold.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from datetime import date, datetime, timedelta

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, Outcome
from socratic_ai_tutor.progress.domain.progress import AppliedEvidence, AppliedLesson, LearnerProgress
from socratic_ai_tutor.progress.domain.report import DatedItem, GuardianReport, ReportPeriod
from socratic_ai_tutor.progress.domain.word import LastRecall, WordSnapshot, WordState

INTERVAL_DAYS = {1: 0, 2: 1, 3: 2, 4: 4, 5: 7}  # "interval = [0, 1, 2, 4, 7] days for boxes 1-5"


def canonical(records) -> list[Evidence]:
    """"Canonical order: evidence sorted by (occurredAt, eventId)"."""
    return sorted(records, key=lambda e: (e.occurred_at, e.event_id))


def expected_word(records) -> dict | None:
    """F over E_w in canonical order, by the text of invariants.md; None for a word with no evidence ("Unseen")."""
    state, box = "Unseen", None
    sessions: set[str] = set()
    days: set[date] = set()
    last_recall = last_at = next_at = last_key = last_version = None
    for e in canonical(records):
        if state == "Unseen":  # "(if Unseen, first as an introduction)"; "Introduction: if Unseen -> Introduced, box := 1"
            state, box = "Introduced", 1
        if e.kind is Kind.RECALL:
            if e.outcome is Outcome.INDEPENDENT:
                sessions.add(e.session_id)
                days.add(e.local_day)
                box = min(box + 1, 5)
                last_recall = "Independent"
                state = "Mastered" if len(sessions) >= 2 and len(days) >= 2 else "Practicing"
            elif e.outcome is Outcome.SUPPORTED:
                last_recall = "Supported"
                state = "Practicing" if sessions else "Introduced"
            elif e.outcome is Outcome.FAILED:
                last_recall = "Failed"
                box = 1
                state = "Practicing" if sessions else "Introduced"
            # Unverified: "box, state and lastRecall unchanged"
        last_at = e.occurred_at
        next_at = last_at + timedelta(days=INTERVAL_DAYS[box])
        last_key = (e.occurred_at, e.event_id)
        last_version = e.item_version
    if state == "Unseen":
        return None
    return dict(state=state, box=box, last_at=last_at, next_at=next_at, indep_sessions=frozenset(sessions),
                indep_days=frozenset(days), last_recall=last_recall, last_key=last_key, last_version=last_version)


def to_snapshot(expected: dict) -> WordSnapshot:
    return WordSnapshot(
        state=WordState(expected["state"]), box=expected["box"], last_at=expected["last_at"], next_at=expected["next_at"],
        indep_sessions=expected["indep_sessions"], indep_days=expected["indep_days"],
        last_recall=LastRecall(expected["last_recall"]) if expected["last_recall"] else None,
        last_key=expected["last_key"], last_version=expected["last_version"])


def as_dict(word: WordSnapshot) -> dict:
    return dict(state=word.state.value, box=word.box, last_at=word.last_at, next_at=word.next_at,
                indep_sessions=word.indep_sessions, indep_days=word.indep_days,
                last_recall=word.last_recall.value if word.last_recall else None, last_key=word.last_key,
                last_version=word.last_version)


def records_by_item(progress: LearnerProgress) -> dict[str, list[Evidence]]:
    grouped: dict[str, list[Evidence]] = defaultdict(list)
    for applied in progress.evidence.values():
        grouped[applied.evidence.item_id].append(applied.evidence)
    return dict(grouped)


def build_j1_state(learner_id: str, records: list[Evidence], lessons=()) -> LearnerProgress:
    """A state satisfying J of LRN-I1 and nothing more, built from the spec's fold: the records get versions 1, 2, ... in the
    order given (an arbitrary arrival order) and every word is the oracle's F of its records."""
    evidence = {e.event_id: AppliedEvidence(e, number) for number, e in enumerate(records, start=1)}
    lesson_facts = {f.event_id: AppliedLesson(f, len(records) + number) for number, f in enumerate(lessons, start=1)}
    words = {item: to_snapshot(expected_word(group)) for item, group in _group(records).items()}
    return LearnerProgress(learner_id, len(records) + len(lessons), evidence, lesson_facts, words)


def _group(records: list[Evidence]) -> dict[str, list[Evidence]]:
    grouped: dict[str, list[Evidence]] = defaultdict(list)
    for e in records:
        grouped[e.item_id].append(e)
    return grouped


# --- LRN-I1 ------------------------------------------------------------------------------------------------------------------


def i1_p(progress: LearnerProgress) -> bool:
    """For every word w, σ(w) = F(E_w) in canonical order; a word with no evidence has no snapshot."""
    grouped = records_by_item(progress)
    if set(progress.words) != set(grouped):
        return False
    return all(as_dict(progress.words[item]) == expected_word(group) for item, group in grouped.items())


def i1_s1(progress: LearnerProgress) -> bool:
    """E holds each eventId once, and each record is stored under its own id."""
    return all(key == applied.evidence.event_id for key, applied in progress.evidence.items())


def i1_s2(progress: LearnerProgress) -> bool:
    """σ(w).lastKey = max{key(e) | e in E_w}."""
    return all(progress.words[item].last_key == max((e.occurred_at, e.event_id) for e in group)
               for item, group in records_by_item(progress).items())


def i1_versions(progress: LearnerProgress) -> bool:
    """The versions of the applied facts are exactly 1 .. version, each once (what a report's cut-off relies on)."""
    seqs = sorted([a.seq for a in progress.evidence.values()] + [a.seq for a in progress.lessons.values()])
    return seqs == list(range(1, progress.version + 1))


def j1(progress: LearnerProgress) -> bool:
    return i1_p(progress) and i1_s1(progress) and i1_s2(progress) and i1_versions(progress)


# --- LRN-I2 ------------------------------------------------------------------------------------------------------------------


def i2_p(progress: LearnerProgress) -> bool:
    """Mastered => E_w holds independent recalls from at least two distinct sessions on at least two distinct local days, and the
    latest recall of w in canonical order that is not Unverified is independent. Read from E_w alone."""
    for item, group in records_by_item(progress).items():
        if progress.words[item].state is not WordState.MASTERED:
            continue
        independent = [e for e in group if e.outcome is Outcome.INDEPENDENT]
        crossing = any(a.session_id != b.session_id and a.local_day != b.local_day
                       for a in independent for b in independent)
        verified = [e for e in canonical(group) if e.kind is Kind.RECALL and e.outcome is not Outcome.UNVERIFIED]
        if not (crossing and verified and verified[-1].outcome is Outcome.INDEPENDENT):
            return False
    return True


def mastered_by_evidence(group: list[Evidence]) -> bool:
    """The reading of P from E_w alone, and its converse (a consequence of the rule of LRN-D2): independent recalls in two sessions
    on two days exist and the latest recall that is not Unverified is independent."""
    independent = [e for e in group if e.outcome is Outcome.INDEPENDENT]
    crossing = any(a.session_id != b.session_id and a.local_day != b.local_day for a in independent for b in independent)
    verified = [e for e in canonical(group) if e.kind is Kind.RECALL and e.outcome is not Outcome.UNVERIFIED]
    return bool(crossing and verified and verified[-1].outcome is Outcome.INDEPENDENT)


def i2_converse(progress: LearnerProgress) -> bool:
    """Mastered exactly when the evidence supports it (soundness is P; completeness keeps a word from being held back)."""
    return all((progress.words[item].state is WordState.MASTERED) == mastered_by_evidence(group)
               for item, group in records_by_item(progress).items())


def i2_fold_lemma(progress: LearnerProgress) -> bool:
    """indepSessions and indepDays are exactly the sessions and days of the Independent recalls of E_w."""
    for item, group in records_by_item(progress).items():
        independent = [e for e in group if e.outcome is Outcome.INDEPENDENT]
        word = progress.words[item]
        if word.indep_sessions != {e.session_id for e in independent} or word.indep_days != {e.local_day for e in independent}:
            return False
        if word.state is WordState.MASTERED and not (len(word.indep_sessions) >= 2 and len(word.indep_days) >= 2):
            return False
    return True


def j2(progress: LearnerProgress) -> bool:
    return i2_p(progress) and j1(progress) and i2_fold_lemma(progress)


# --- LRN-I3 ------------------------------------------------------------------------------------------------------------------


def i3_p(progress: LearnerProgress) -> bool:
    """For every word with evidence, box in 1..5 and nextAt = lastAt + interval(box) >= lastAt; an unseen word has no box and no
    schedule."""
    for word in progress.words.values():
        if word.box not in INTERVAL_DAYS or word.last_at is None:
            return False
        if word.next_at != word.last_at + timedelta(days=INTERVAL_DAYS[word.box]) or word.next_at < word.last_at:
            return False
    unseen = progress.word("item-never-seen")
    return (unseen.box, unseen.last_at, unseen.next_at) == (None, None, None) and unseen.state is WordState.UNSEEN


def snapshot_i3(word: WordSnapshot) -> bool:
    """I3's P for one snapshot."""
    if word.state is WordState.UNSEEN:
        return (word.box, word.last_at, word.next_at) == (None, None, None)
    return (word.box in INTERVAL_DAYS and word.last_at is not None
            and word.next_at == word.last_at + timedelta(days=INTERVAL_DAYS[word.box]))


# --- LRN-I4 ------------------------------------------------------------------------------------------------------------------

ALLOWED_FIELDS = {"learner_id", "cut_off", "period", "met", "recalled", "mastered", "lessons_completed", "active_minutes"}


def i4_expected(progress: LearnerProgress, cut_off: int, period: ReportPeriod | None) -> dict:
    """Every field of the report, recomputed from E<=v and Life<=v by the text of P (a) to (c)."""
    evidence = [a.evidence for a in progress.evidence.values() if a.seq <= cut_off]
    lessons = [a.fact for a in progress.lessons.values() if a.seq <= cut_off]
    met: dict[str, date] = {}
    recalled: dict[str, date] = {}
    for e in canonical(evidence):
        met.setdefault(e.item_id, e.local_day)
        if e.outcome is Outcome.INDEPENDENT:
            recalled.setdefault(e.item_id, e.local_day)
    mastered = []
    for item, group in _group(evidence).items():
        expected = expected_word(group)
        if expected is not None and expected["state"] == "Mastered":
            mastered.append(item)
    counted = [f for f in lessons if period is None or period.start <= f.local_day <= period.end]
    return dict(
        learner_id=progress.learner_id, cut_off=cut_off, period=period,
        met=tuple(sorted((DatedItem(i, d) for i, d in met.items()), key=lambda x: (x.day, x.item_id))),
        recalled=tuple(sorted((DatedItem(i, d) for i, d in recalled.items()), key=lambda x: (x.day, x.item_id))),
        mastered=tuple(sorted(mastered)),
        lessons_completed=len([f for f in counted if f.completed]),
        active_minutes=sum(f.active_seconds for f in counted) // 60)


def i4_p(progress: LearnerProgress, report: GuardianReport) -> bool:
    """(a) to (d) for one report of this learner."""
    typed = {f.name for f in dataclasses.fields(report)}
    closed = typed == ALLOWED_FIELDS and all(
        isinstance(value, (str, int, date, tuple, ReportPeriod, type(None))) for value in vars(report).values())
    return closed and vars(report) == i4_expected(progress, report.cut_off, report.period)


def j4(progress: LearnerProgress) -> bool:
    """The state satisfies J of LRN-I4: S4.1 (sigma = F(E)) and every stored report states what E<=v and Life<=v show."""
    return j1(progress) and all(i4_p(progress, report) for report in progress.reports)
