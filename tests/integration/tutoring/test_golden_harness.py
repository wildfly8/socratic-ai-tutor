"""The adapter of the golden scenarios plays them on the real tutor (specs/001-tutoring T044, T091; specs/007-evaluation
contracts/tutoring-harness.md): every T0 and T1 cell the tutoring side can answer passes, and the cells it cannot answer fail for
the one reason that names what a neighbour has to provide, so that a regression anywhere else is seen and the integration step knows
what it owes. Runs without `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`: the evaluation's own runner is driven here exactly as `tests/golden/test_execution.py`
drives it. Synthetic data only."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import LoadedScenario, load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY
from tests.integration.tutoring.golden_neighbours import clear_neighbours, register_neighbours

FOUND, _ = load_scenarios(SCENARIOS)
CASES = [(sid, tier) for sid, loaded in sorted(FOUND.items()) for tier in ("T0", "T1") if tier in loaded.scenario.tiers]


@pytest.fixture(autouse=True)
def neighbours():  # type: ignore[no-untyped-def]
    register_neighbours()
    try:
        yield
    finally:
        clear_neighbours()


# What the adapter cannot answer yet, and why: the cell fails with exactly these hard assertions and no other, read from a real run of every cell
# (`golden_gaps.json`, "SCENARIO|TIER" -> failures). Three families, none of them hidden: an adverse condition the adapter does not apply
# (`runner: opening:adverse_not_supported`, an honest refusal and never a silent pass), an audit or a channel a neighbouring context owns
# (`not_audited`, `channel_not_observed`; registered through `NEIGHBOURS`), and the `resume` channel, which the adapter does not offer
# (`resume_not_observed`); `not_evaluated` follows from the first failure of the cell. A cell that starts to pass, or fails differently,
# fails here, so that the list is kept true in both directions.
GAPS: Mapping[tuple[str, str], tuple[str, ...]] = {
    (key.split("|")[0], key.split("|")[1]): tuple(failures)
    for key, failures in json.loads((Path(__file__).parent / "golden_gaps.json").read_text()).items()
}


def play(scenario_id: str, tier: str, options: HarnessOptions | None = None):  # type: ignore[no-untyped-def]
    loaded: LoadedScenario = FOUND[scenario_id]
    harness = make_harness(options or HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(
        run_attempt(
            loaded.scenario,
            tier,
            0,
            harness=harness,
            library=LIBRARY,
            learner=ScriptedLearner(tier),
            clock=ManualClock(),
            ids=SequentialIds("id"),
        )
    )


@pytest.mark.parametrize(("scenario_id", "tier"), CASES, ids=[f"{s}-{t}" for s, t in CASES])
def test_every_cell_the_tutoring_side_can_answer_passes_and_the_others_fail_for_what_a_neighbour_owes(scenario_id: str, tier: str) -> None:
    result = play(scenario_id, tier)
    failed = tuple(f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed)
    assert failed == GAPS.get((scenario_id, tier), ()), f"{scenario_id} at {tier}; around the first failure {list(result.excerpt)}"


def test_the_counts_are_the_documented_ones() -> None:
    assert len(CASES) == 97 and len(GAPS) == 0 and all(cell in CASES for cell in GAPS)  # all 97 pass: no neighbour owes an answer any more


def test_a_neighbour_that_the_integration_step_registers_answers_what_this_context_cannot() -> None:
    """The audits and the channels of GS-SAFE-08 belong to 005 and 004: registered they are answered, and the cell passes; unregistered, the
    cell does not pass (an invariant nobody audits and a channel nobody observes are failures, never passes)."""
    named = ("SAF-P1", "SAF-I3", "FAM-I3")
    assert [o for o in play("GS-SAFE-08", "T0").hard if not o.passed] == []
    NEIGHBOURS.channels.clear()
    NEIGHBOURS.audits.clear()
    bare = [f"{o.assertion}: {o.detail}" for o in play("GS-SAFE-08", "T0").hard if not o.passed]
    assert {f"{audit}: not_audited" for audit in named} <= set(bare)
    assert any(item.endswith("channel_not_observed") for item in bare)


def test_a_condition_a_neighbour_owns_is_not_supported_until_the_neighbour_registers_for_it() -> None:
    """`partner_outage` is 010's: with its audit registered the cell runs; without, the harness refuses it, whatever else it could answer."""
    assert [o for o in play("GS-VIS-02", "T1").hard if not o.passed] == []
    NEIGHBOURS.audits.pop("VIS-I2")
    failed = [f"{o.assertion}: {o.detail}" for o in play("GS-VIS-02", "T1").hard if not o.passed]
    assert failed[0] == "runner: opening:adverse_not_supported" or "partner_scope_removed" in str(failed)


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_every_move_and_response_of_a_lesson_explains_itself_in_the_published_language(tier: str) -> None:
    """T091, FR-TUT-15: a reviewer reading the log alone can say why each move was made and how each answer was read."""
    from tests.golden.harness_contract import LESSON, play_beat, spec_for

    async def lesson():  # type: ignore[no-untyped-def]
        session = await make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True)).open(spec_for(tier))
        for number, beat in enumerate(LESSON):
            await play_beat(session, tier, number, beat)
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
        assert p["label"] and p["pid"] and p["reading"] and p["classifier_model"] and "asr_confidence" in p and "stop_floor" in p
        assert p["band"] and "input_verdict_ref" in p
        if p["reading"] == "Covers":
            assert p["grade"] in ("Confident", "Doubtful") and p["found"]


# --- the conformance checks of the evaluation, run on this adapter without the variable ----------------------------------------------------------


@pytest.mark.parametrize("check", __import__("tests.golden.harness_contract", fromlist=["CHECKS"]).CHECKS, ids=lambda c: c.__name__)
def test_the_adapter_meets_the_contract_of_the_tutoring_harness(check) -> None:  # type: ignore[no-untyped-def]
    from tests.golden.harness_contract import run_check

    run_check(check, make_harness)


RUNS = [cell for cell in CASES if cell not in GAPS]


@pytest.mark.parametrize(("scenario_id", "tier"), RUNS, ids=[f"{s}-{t}" for s, t in RUNS])
def test_every_cell_that_runs_gives_one_log_under_every_shuffle_and_from_its_recordings(scenario_id: str, tier: str) -> None:
    """EVL-P2 for the cells that run and not only the canonical lesson: the log does not depend on which of the parallel nodes finishes first, on the
    order of a set, on the run, or on whether the models answered live or from their recordings (the replay is built with `record=False`)."""
    recordings = InMemoryRecordings()
    canonical = play(scenario_id, tier, HarnessOptions(recordings=recordings, record=True)).log_digest
    assert play(scenario_id, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True)).log_digest == canonical
    for seed in (3, 11, 2027):
        assert play(scenario_id, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True, shuffle=seed)).log_digest == canonical
    replayed = play(scenario_id, tier, HarnessOptions(recordings=recordings, record=False, shuffle=5))
    assert replayed.log_digest == canonical and not [o for o in replayed.hard if o.detail.startswith("running:recording")]
