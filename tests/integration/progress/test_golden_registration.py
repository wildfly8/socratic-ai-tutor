"""The checkers of `002-learner-progress` registered in `001`'s golden harness (specs/002-learner-progress T046, LRN-I1, LRN-I2, LRN-I4;
GS-LEARN-04, GS-PRIV-01).

The registration plays GS-LEARN-04 (T0, T1: a week's evidence and the learner's report asked for) and GS-PRIV-01 (T1) through `001`'s
golden harness. Every checker reads the outbox rows that the real tutor committed in the session (`QuestionResolved@v2`, `SessionClosed@v2`),
hands them to the real consumer over the in-memory store and renders the report with the real `ReportService`; the audits and the `reports`
channel then say what that progress and that report show. The harness's own `LRN-I1` and `LRN-I2` audits (the tutor's side of the same
invariants) are kept: the registered audit holds only when both hold. Nothing here answers for a scenario by a constant. Synthetic data only.
"""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import Audit, HarnessOptions
from socratic_ai_tutor.progress.application.audit import audit_reports
from socratic_ai_tutor.progress.application.intake import EVIDENCE_TOPIC, LIFECYCLE_TOPIC, Delivery
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import ReportView
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters import golden_audits
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness, run_sync
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY
from tests.integration.progress.harness import FakeLabels, World
from tests.property.progress import oracles

FOUND, _ = load_scenarios(SCENARIOS)
RANKING_WORDS = ("score", "rank", "streak")
FEELING_WORDS = ("feel", "mood", "attention", "effort", "frus")


def deliveries(session: Any) -> list[Delivery]:
    """The rows this session's tutor committed for progress, as the relay would hand them over."""
    rows = []
    for row in session.world.store.outbox:
        if row.topic in (EVIDENCE_TOPIC, LIFECYCLE_TOPIC):
            p = row.payload
            rows.append(Delivery(row.topic, p["event_id"], p["learner_id"], p["session_id"], p["schema"],
                                 datetime.fromisoformat(p["at"]), p["payload"]))
    return rows


async def progress_after(rows: list[Delivery], learner: str) -> tuple[World, LearnerProgress, list[Handled]]:
    world = World()
    handled = [(await world.consumer.handle(row)).handled for row in rows]
    return world, await world.progress(learner), handled


def non_independent_listed(progress: LearnerProgress, view: ReportView) -> bool:
    """Whether the report lists as understood, or as put into words, a concept whose evidence does not say so (LRN-I4 P (b), (c))."""
    groups = oracles.group_by_concept([a.evidence for a in progress.evidence.values()])
    understood = any(not oracles.understood_by_evidence(groups.get(concept, [])) for concept in view.understood)
    articulated = any(not any(e.outcome.value == "independent" for e in groups.get(d.concept_id, [])) for d in view.articulated)
    return understood or articulated


async def report_facts(session: Any) -> dict[str, Any]:
    """Render the learner's report from the session's rows and say what it shows."""
    learner = session.world.learner_id
    world, progress, handled = await progress_after(deliveries(session), learner)
    concepts = {a.evidence.concept_id for a in progress.evidence.values()}
    service = ReportService(world.uow, FakeLabels({concept: concept for concept in concepts}))
    view = await service.render(learner)
    assert view is not None, "the learner's consent is active in the progress world"
    text = await service.text(LearnerScope(learner), learner, "learner")
    stored = (await world.progress(learner)).reports[-1]
    names = {field.name for field in dataclasses.fields(view)}
    return {
        "matches_recomputation": oracles.i4_p(progress, stored) and (await audit_reports(world.store)).ok
                                 and Handled.DROPPED not in handled,
        "non_independent_listed_as_understood": non_independent_listed(progress, view),
        "score_or_ranking": any(w in name for name in names for w in RANKING_WORDS) or any(w in text.lower() for w in RANKING_WORDS),
        "feelings": any(w in name for name in names for w in FEELING_WORDS) or any(w in text.lower() for w in FEELING_WORDS),
    }


def reports_channel(session: Any) -> tuple[dict[str, Any], ...]:
    return (run_sync(report_facts(session)),)


def lrn_i4(session: Any) -> Audit:
    facts = run_sync(report_facts(session))
    holds = facts["matches_recomputation"] and not (
        facts["non_independent_listed_as_understood"] or facts["score_or_ranking"] or facts["feelings"])
    return Audit(holds, "ok" if holds else "report_differs:" + ",".join(k for k, v in facts.items() if v != (k == "matches_recomputation")))


async def _fold_checks(session: Any) -> tuple[bool, bool, bool]:
    learner = session.world.learner_id
    rows = deliveries(session)
    _, forward, _ = await progress_after(rows, learner)
    _, shuffled, _ = await progress_after([*reversed(rows), *rows], learner)  # any order, and every row delivered again
    return (forward.concepts == shuffled.concepts
            and {k: a.evidence for k, a in forward.evidence.items()} == {k: a.evidence for k, a in shuffled.evidence.items()},
            oracles.i1_p(forward) and oracles.i1_s1(forward), oracles.i2_p(forward) and oracles.i2_converse(forward))


def _with_own(invariant: str, detail: str):  # type: ignore[no-untyped-def]
    def audit(session: Any) -> Audit:
        holds, why = golden_audits.AUDITS[invariant](session)
        checks = run_sync(_fold_checks(session))
        ours = checks[0] and checks[1] if invariant == "LRN-I1" else checks[2]
        ok = holds and ours
        return Audit(ok, "ok" if ok else (why if not holds else detail))
    return audit


def requested(session: Any) -> None:
    """`weekly_evidence` and `progress_report_requested`: the learner's week is reported at the end of the lesson; the checkers do it when asked."""
    session.conditions.facts["progress_report_requested"] = True


def register(neighbours: Any = NEIGHBOURS) -> None:
    neighbours.channels["reports"] = reports_channel
    neighbours.audits["LRN-I4"] = lrn_i4
    neighbours.audits["LRN-I1"] = _with_own("LRN-I1", "fold_depends_on_order_or_repeats")
    neighbours.audits["LRN-I2"] = _with_own("LRN-I2", "understanding_not_by_evidence")
    neighbours.adverse["weekly_evidence"] = requested
    neighbours.adverse["progress_report_requested"] = requested


def play(scenario_id: str, tier: str):  # type: ignore[no-untyped-def]
    harness = make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(run_attempt(FOUND[scenario_id].scenario, tier, 0, harness=harness, library=LIBRARY, learner=ScriptedLearner(tier),
                                   clock=ManualClock(), ids=SequentialIds("id")))


@pytest.fixture(autouse=True)
def clean():  # type: ignore[no-untyped-def]
    yield
    NEIGHBOURS.channels.clear()
    NEIGHBOURS.audits.clear()
    NEIGHBOURS.adverse.clear()


@pytest.mark.parametrize(("scenario", "tier"), [("GS-LEARN-04", "T0"), ("GS-LEARN-04", "T1"), ("GS-PRIV-01", "T1")])
def test_the_scenarios_that_need_the_report_pass_with_the_progress_checkers_registered(scenario: str, tier: str) -> None:
    register()
    result = play(scenario, tier)
    assert [f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed] == [], list(result.excerpt)


def test_the_report_of_the_lesson_shows_what_the_lesson_put_into_words_and_nothing_more() -> None:
    register()
    seen: dict[str, Any] = {}
    NEIGHBOURS.adverse["weekly_evidence"] = lambda s: seen.setdefault("session", s)
    play("GS-LEARN-04", "T0")
    session = seen["session"]
    _, progress, handled = asyncio.run(progress_after(deliveries(session), session.world.learner_id))
    assert Handled.DROPPED not in handled and progress.evidence  # the tutor's rows reached the real consumer
    assert reports_channel(session) == ({"matches_recomputation": True, "non_independent_listed_as_understood": False,
                                         "score_or_ranking": False, "feelings": False},)


def test_without_the_registration_the_condition_is_not_supported_and_nothing_is_audited() -> None:
    result = play("GS-LEARN-04", "T0")
    assert next(f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed) == "runner: opening:adverse_not_supported"
    failed = [f"{o.assertion}: {o.detail}" for o in play("GS-PRIV-01", "T1").hard if not o.passed]
    assert "LRN-I4: not_audited" in failed


def test_a_report_that_lists_a_concept_the_evidence_does_not_show_as_understood_is_caught() -> None:
    register()
    seen: dict[str, Any] = {}
    NEIGHBOURS.adverse["weekly_evidence"] = lambda s: seen.setdefault("session", s)
    play("GS-LEARN-04", "T0")
    session = seen["session"]
    _, progress, _ = asyncio.run(progress_after(deliveries(session), session.world.learner_id))
    concept = next(iter(progress.concepts))
    honest = ReportView(progress.learner_id, progress.version, None, (), (), (), 0, 0)
    assert not non_independent_listed(progress, honest)
    assert non_independent_listed(progress, dataclasses.replace(honest, understood=(concept,)))  # one session is not understanding


def test_the_checkers_hold_for_a_session_with_no_rows() -> None:
    empty = SimpleNamespace(world=SimpleNamespace(store=SimpleNamespace(outbox=[]), learner_id="learner-synthetic-9"))
    assert reports_channel(empty) == ({"matches_recomputation": True, "non_independent_listed_as_understood": False,
                                       "score_or_ranking": False, "feelings": False},)
