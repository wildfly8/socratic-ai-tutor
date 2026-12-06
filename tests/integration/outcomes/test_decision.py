"""OUT-I5 through the whole stack: a pilot run through the real services, frozen into a snapshot, analysed by the real pinned package `analysis/`
and decided on the owner's word; the analysis run twice (and in two processes) gives the same numbers; the dashboard shows only what the
pilot's weeks may show (specs/008-outcomes invariants.md, Integration; FR-OUT-7, FR-OUT-9)."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from datetime import date
from fractions import Fraction
from pathlib import Path

import pytest

from socratic_ai_tutor.outcomes.adapters.pinned_analysis import PinnedAnalysis
from socratic_ai_tutor.outcomes.application.decision_service import pipeline
from socratic_ai_tutor.outcomes.application.ports import decision_stream
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import metrics as M
from socratic_ai_tutor.outcomes.domain.canonical import to_jsonable
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import CostRow, IncidentRow
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import lesson_fact
from tests.integration.outcomes.harness import World, person, run
from tests.integration.outcomes.pilot import run_pilot
from tests.property.outcomes.strategies import at, owner

try:
    import analysis as analysis_package
except ImportError:  # the package lives outside `src`; a mutation run's copy carries `src` and `tests` only
    analysis_package = None

needs_analysis = pytest.mark.skipif(analysis_package is None, reason="the pinned analysis package is not on the path")
WORD = owner(OwnerAction.ISSUE_DECISION, "owner-msg-9")


@needs_analysis
@pytest.mark.invariant("OUT-I5", "integration")
def test_a_pilot_runs_through_the_real_services_and_the_real_analysis_to_a_decision_that_recomputes() -> None:
    async def scenario() -> None:
        world = World(analysis=PinnedAnalysis())
        await run_pilot(world)
        snapshot = await world.decisions.freeze()
        assert isinstance(snapshot, Snapshot) and snapshot.verify()
        issued = await world.decisions.issue(snapshot.hash, WORD)
        assert isinstance(issued, D.Decision), issued
        numbers = dict(issued.numbers)
        hundred = D.Observation(Fraction(100), Fraction(100), Fraction(100))
        # every learner gained 100 points over the held-out claims, on the delayed test (`choice`, then `explain`) and on the immediate post-test
        assert numbers["SC-OUT-4"] == numbers["SC-OUT-4b"] == numbers["SC-OUT-4c"] == hundred
        assert numbers["SC-OUT-6a"].value == 5 and numbers["SC-OUT-6b"].value == 1 and numbers["SC-OUT-6c"].value == 100  # from the survey rows
        assert numbers["SC-OUT-8"].value == 1200 and numbers["SC-OUT-7"].value == 0 and numbers["SC-OUT-10"].value == 1
        assert numbers["SC-OUT-1"].value == 1 and numbers["SC-OUT-5"].value == 1 and numbers["SC-OUT-2a"].value == 1
        assert numbers["SC-OUT-9"].value == Fraction(1, 4)  # ten dollars over four learner-months, against a price of ten dollars
        assert numbers["SC-OUT-2b"].value is None  # no session was paused: a share without a denominator is no number, not zero
        assert issued.outcome == D.RuleOutcome(D.Result.GO, (), (), True)
        assert issued.snapshot_hash == snapshot.hash and issued.analysis_digest and issued.owner_ref == "owner-msg-9"
        assert await world.decisions.verify() is True
        # a late incident is later data: it changes no snapshot and no decision
        world.facts.incident_rows[person(1)] = [IncidentRow(True)]
        later = await world.decisions.freeze()
        assert later.hash != snapshot.hash and (await world.decisions.verify()) is True
        refusal = await world.decisions.issue(later.hash, WORD)
        assert refusal == Rejection("decision_exists", "a decision is never changed")
        assert await world.decisions.issue(snapshot.hash, WORD) == issued  # a repeat of the same issue returns the decision

    run(scenario())


@needs_analysis
@pytest.mark.invariant("OUT-I5", "integration")
def test_the_analysis_run_twice_on_the_same_snapshot_gives_identical_outputs_in_and_out_of_process() -> None:
    async def scenario() -> None:
        world = World(analysis=PinnedAnalysis())
        await run_pilot(world)
        snapshot = await world.decisions.freeze()
        protocol = await world.protocol.current()
        request = D.AnalysisInput(snapshot, protocol.content, D.derive_seed(protocol.content, snapshot.hash))
        analysis = PinnedAnalysis()
        first, second = analysis.run(request), analysis.run(request)
        assert first == second and analysis.report(request) == analysis.report(request)
        assert pipeline(analysis)(request) == pipeline(analysis)(request)
        # in two other processes with other hash seeds: the same JSON, byte for byte
        root = Path(analysis_package.__file__).resolve().parent.parent
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import analysis; request = json.load(sys.stdin); "
                "print(json.dumps(analysis.run(request['tables'], request['plan'], request['seed']), sort_keys=True))")
        payload = json.dumps({"tables": to_jsonable(snapshot.tables), "seed": request.seed,
                              "plan": {"estimator": protocol.content.analysis.estimator, "draws": protocol.content.analysis.draws,
                                       "interval_percent": protocol.content.analysis.interval_percent}})
        outputs = [subprocess.run([sys.executable, "-c", code, str(root)], input=payload, capture_output=True, text=True, check=True,
                                  env={**os.environ, "PYTHONHASHSEED": seed}).stdout.strip() for seed in ("1", "424242")]
        assert outputs[0] == outputs[1] == json.dumps(analysis.report(request), sort_keys=True)

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_the_decision_rests_on_the_owners_word_the_snapshot_it_names_and_a_reproducible_analysis() -> None:
    async def scenario() -> None:
        world = World()
        await run_pilot(world)
        snapshot = await world.decisions.freeze()
        assert await world.decisions.issue(snapshot.hash, None) == Rejection("owner_word_required", "an acceptance decision is the owner's")
        assert await world.decisions.issue("no-such-snapshot", WORD) == Rejection("unknown_snapshot", "no snapshot has this name")
        assert await world.decisions.verify() is None  # nothing decided yet
        protocol = await world.protocol.current()
        assert world.store.peek(decision_stream(protocol.locked_hash)) == []  # a refusal wrote nothing

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_the_snapshot_holds_participant_keys_and_scored_rows_and_never_a_learner_or_a_word_a_learner_said() -> None:
    async def scenario() -> None:
        world = World()
        keys = await run_pilot(world)
        snapshot = await world.decisions.freeze()
        text = json.dumps(to_jsonable(snapshot.tables))
        assert "learner-synthetic" not in text and all(key in text for key in keys)  # pseudonymous rows only
        assert "I would say" not in text and "I do not know" not in text and "first element" not in text  # no transcript, no word a learner said
        t = snapshot.tables
        assert len(t.enrollments) == 4 and len(t.assessments) == 4 * 3 * 18  # four learners, three tests, eighteen items each
        assert {r.test for r in t.assessments} == {"pre", "post", "delayed"} and {r.condition for r in t.assessments} == {"taught", "held_out"}
        assert {r.format for r in t.assessments} == {"choice", "explain"} and {r.claim for r in t.assessments} >= {"inq-a1/c1", "inq-b2/c1"}
        assert len(t.surveys) == 4 and t.offers == ()  # the offer is dormant: nobody was asked, nothing is exported

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_the_dashboard_shows_the_descriptive_metrics_and_cannot_show_learning_or_satisfaction() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(2)
        for n in (1, 2):
            world.facts.lesson_facts[person(n)] = [lesson_fact("completed", started_at=at(days=day), independent=2, supported=1, explained=1)
                                                   for day in (3, 5, 9)] + [lesson_fact("learner_stopped", started_at=at(days=10))]
            world.facts.latency_samples[person(n)] = [500, 2000]
        world.costs.rows = [CostRow("lesson", "model-vendor", "model", 1_000_000, date(2027, 1, 20))]
        world.go_to(at(days=12))  # the cost window runs from the first enrollment day to today
        view = await world.exporter.dashboard()
        assert isinstance(view, M.Dashboard)
        assert (view.lessons, view.completion, view.return_rate, view.latency_p95_ms, view.critical_failures) == (8, Fraction(3, 4), Fraction(1), 2000, 0)
        assert (view.independent_articulation, view.explained_share, view.resume_rate) == (Fraction(2, 3), Fraction(1, 4), None)
        assert view.cost_per_active_learner_month_micro_usd == Fraction(500_000) and view.cost_share_of_price == Fraction(1, 20)
        assert {f.name for f in dataclasses.fields(M.Dashboard)} == {
            "lessons", "completion", "resume_rate", "return_rate", "independent_articulation", "explained_share", "latency_p95_ms",
            "critical_failures", "cost_per_active_learner_month_micro_usd", "cost_share_of_price"}  # no learning endpoint, no satisfaction (FR-OUT-9)
        unlocked = World()
        assert await unlocked.exporter.dashboard() == Rejection("protocol_not_locked", "a snapshot is taken under the locked protocol")
        assert await unlocked.exporter.export() == Rejection("protocol_not_locked", "a snapshot is taken under the locked protocol")

    run(scenario())


@pytest.mark.invariant("OUT-I5", "integration")
def test_nothing_is_decided_or_verified_before_the_protocol_is_locked() -> None:
    async def scenario() -> None:
        world = World()
        assert await world.decisions.verify() is None
        assert await world.decisions.issue("no-such-snapshot", WORD) == Rejection("protocol_not_locked", "a decision rests on the locked protocol")
        await world.protocol.draft(world.content)  # drafted is not locked
        assert await world.decisions.verify() is None
        assert await world.decisions.issue("no-such-snapshot", WORD) == Rejection("protocol_not_locked", "a decision rests on the locked protocol")

    run(scenario())
