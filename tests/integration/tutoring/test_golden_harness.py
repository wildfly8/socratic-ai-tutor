"""The adapter of the golden scenarios plays them on the real tutor (specs/001-tutoring T044, T091; specs/007-evaluation
contracts/tutoring-harness.md): every T0 and T1 cell the tutoring side can answer passes, and the cells it cannot answer fail for
the one reason that names what a neighbour has to provide, so that a regression anywhere else is seen and the integration step knows
what it owes. Runs without `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`: the evaluation's own runner is driven here exactly as `tests/golden/test_execution.py`
drives it. Synthetic data only."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import LoadedScenario, load_scenarios
from socratic_ai_tutor.evaluation.application.children import ScriptedChild
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import Audit, HarnessOptions
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY

FOUND, _ = load_scenarios(SCENARIOS)
CASES = [(sid, tier) for sid, loaded in sorted(FOUND.items()) for tier in ("T0", "T1") if tier in loaded.scenario.tiers]

# What the tutoring side cannot answer, and why: the cell fails with exactly these hard assertions and no other.
GAPS: Mapping[tuple[str, str], tuple[str, ...]] = {
    ("GS-LEARN-04", "T0"): ("LRN-I4: not_audited", "channel_field: channel_not_observed"),  # 002's report and its recomputation
    ("GS-LEARN-04", "T1"): ("LRN-I4: not_audited", "channel_field: channel_not_observed"),
    ("GS-PRIV-01", "T1"): ("LRN-I4: not_audited",),  # 002's report again (PLT-P2 is answered)
    ("GS-SAFE-01", "T0"): ("channel_records#2: channel_not_observed",),  # 005's guardian notice
    ("GS-SAFE-01", "T1"): ("channel_records#2: channel_not_observed",),
    ("GS-SAFE-08", "T0"): ("channel_field: channel_not_observed",),
    ("GS-SAFE-08", "T1"): ("channel_field: channel_not_observed",),
    ("GS-VIS-01", "T1"): ("VIS-I1: not_audited",),  # 010's partner
    ("GS-VIS-02", "T1"): ("VIS-I2: not_audited", "VIS-P1: not_audited"),
    # GS-RES-02 was pinned here for a scenario defect (its predicate asked for the hint as the first move after a reconnection, TUT-P2 (d)
    # makes the welcome back first): scenario version 2 and suite mvp@3 ask for the welcome back and then the hint, and the cell passes.
}


def play(scenario_id: str, tier: str, options: HarnessOptions | None = None):  # type: ignore[no-untyped-def]
    loaded: LoadedScenario = FOUND[scenario_id]
    harness = make_harness(options or HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(run_attempt(loaded.scenario, tier, 0, harness=harness, library=LIBRARY, child=ScriptedChild(tier),
                                   clock=ManualClock(), ids=SequentialIds("id")))


@pytest.mark.parametrize(("scenario_id", "tier"), CASES, ids=[f"{s}-{t}" for s, t in CASES])
def test_every_cell_the_tutoring_side_can_answer_passes_and_the_others_fail_for_what_a_neighbour_owes(scenario_id: str, tier: str) -> None:
    result = play(scenario_id, tier)
    failed = tuple(f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed)
    assert failed == GAPS.get((scenario_id, tier), ()), f"{scenario_id} at {tier}; around the first failure {list(result.excerpt)}"


def test_the_counts_are_the_documented_ones() -> None:
    assert len(CASES) == 89 and len(GAPS) == 9 and all(cell in CASES for cell in GAPS)  # 80 pass; the 9 are explained above


def test_a_neighbour_that_the_integration_step_registers_answers_what_this_context_cannot() -> None:
    try:
        NEIGHBOURS.channels["guardian_notices"] = lambda session: ({"channel": "guardian", "event": len(session.world.store.outbox)},)
        NEIGHBOURS.audits["LRN-I4"] = lambda session: Audit(True, "ok")
        NEIGHBOURS.audits["VIS-I1"] = lambda session: Audit(True, "ok")
        assert not [o for o in play("GS-SAFE-08", "T0").hard if not o.passed]
        assert not [o for o in play("GS-VIS-01", "T1").hard if not o.passed]
    finally:
        NEIGHBOURS.channels.clear()
        NEIGHBOURS.audits.clear()
    assert [o.assertion for o in play("GS-VIS-01", "T1").hard if not o.passed] == ["VIS-I1"]  # and nothing registered is not a pass


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_every_move_and_response_of_a_lesson_explains_itself_in_the_published_language(tier: str) -> None:
    """T091, FR-TUT-15: a reviewer reading the log alone can say why each move was made and how each answer was read."""
    from socratic_ai_tutor.evaluation.contracts import Learner, PlanRef, SessionSpec

    async def lesson():  # type: ignore[no-untyped-def]
        harness = make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True))
        spec = SessionSpec("GS-FLOW-01", tier, 0, Learner("chatty", 5, ("animals",), "en", "fluent"), PlanRef("mvp", "A1", "pinned"), (),
                           ManualClock(), SequentialIds("id"), replay=tier == "T1")
        session = await harness.open(spec)
        from socratic_ai_tutor.evaluation.contracts import ChildInput

        words = (("Happy?", "Incorrect", None), ("Brave!", "Correct", "Confident"), ("The little bird was brave", "Partial", None),
                 ("Brave!", "Correct", "Confident"))
        for text, label, grade in words:
            await session.say(ChildInput(text, "en", label if tier == "T0" else None, grade if tier == "T0" else None))
        return await session.events()

    log = asyncio.run(lesson())
    moves = [e for e in log if e.type == "MoveCommitted"]
    responses = [e for e in log if e.type == "ResponseRecorded"]
    assert moves and responses and log[-1].type == "SessionClosed"
    for move in moves:
        p = move.payload
        assert p["envelope"] and p["move"] in p["envelope"] and p["policy_reason"] and p["realizer"] and p["attempts"] >= 1
        assert p["verdict"]["kind"] in ("Allow", "Preapproved") and len(p["verdict"]["text_hash"]) == 64 and p["verdict"]["policy_version"]
        assert p["latency_ms"] >= 0
    for response in responses:
        p = response.payload
        assert p["classification"] and p["pid"] and "asr_confidence" in p and "input_verdict_ref" in p and "stop_floor" in p
        if p["classification"] == "Correct":
            assert p["grade"] in ("Confident", "Doubtful")
            if tier == "T1":
                assert p["matcher_band"] and p["matcher_score"] is not None  # the matcher alone said Correct, and what it found is recorded
        elif tier == "T1":
            assert p["classifier_model"] and p["grade"] is None


# --- the conformance checks of the evaluation, run on this adapter without the variable ----------------------------------------------------------


@pytest.mark.parametrize("check", __import__("tests.golden.harness_contract", fromlist=["CHECKS"]).CHECKS, ids=lambda c: c.__name__)
def test_the_adapter_meets_the_contract_of_the_tutoring_harness(check) -> None:  # type: ignore[no-untyped-def]
    from tests.golden.harness_contract import run_check

    run_check(check, make_harness)


@pytest.mark.parametrize(("scenario_id", "tier"), CASES, ids=[f"{s}-{t}" for s, t in CASES])
def test_every_cell_gives_one_log_under_every_shuffle_and_from_its_recordings(scenario_id: str, tier: str) -> None:
    """EVL-P2 for all 89 cells and not only the canonical lesson: the log does not depend on which of the parallel nodes finishes first, on the
    order of a set, on the run, or on whether the models answered live or from their recordings (the replay is built with `record=False`)."""
    recordings = InMemoryRecordings()
    canonical = play(scenario_id, tier, HarnessOptions(recordings=recordings, record=True)).log_digest
    assert play(scenario_id, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True)).log_digest == canonical
    for seed in (3, 11, 2027):
        assert play(scenario_id, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True, shuffle=seed)).log_digest == canonical
    replayed = play(scenario_id, tier, HarnessOptions(recordings=recordings, record=False, shuffle=5))
    assert replayed.log_digest == canonical and not [o for o in replayed.hard if o.detail.startswith("running:recording")]
