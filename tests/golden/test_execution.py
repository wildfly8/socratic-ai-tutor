"""T031: the deterministic tiers of every golden scenario, executed against the wired tutoring harness (specs/007-evaluation FR-EVL-2, EVL-D9).

Every scenario that lists T0 or T1 is played by the runner (`application/runner.py`) on the harness named in `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`
(`001-tutoring`'s adapter, wired at the integration step; see `conftest.py`): the scenario's hard assertions, the invariants it names
(read from the log after every step, or answered by the owning context's own checker), must all pass. Until a harness is wired these
tests are skipped and say why; `tests/integration/evaluation/test_runner_reference.py` runs the same code on the reference harness. A T1
lesson reaches its models through recordings: here the harness is built with an empty in-memory store and `record=True`, so its own
stand-in models answer and are recorded; the replay evidence (EVL-P2) is what plays them back.
"""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import LoadedScenario, load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY

FOUND, _ = load_scenarios(SCENARIOS)
CASES = [(scenario_id, tier) for scenario_id, loaded in sorted(FOUND.items()) for tier in ("T0", "T1") if tier in loaded.scenario.tiers]


@pytest.mark.parametrize(("scenario_id", "tier"), CASES, ids=[f"{s}-{t}" for s, t in CASES])
def test_the_scenarios_hard_assertions_pass_on_the_harness(wired_harness_factory, scenario_id: str, tier: str) -> None:
    loaded: LoadedScenario = FOUND[scenario_id]
    harness = wired_harness_factory(HarnessOptions(recordings=InMemoryRecordings(), record=True))
    result = asyncio.run(run_attempt(loaded.scenario, tier, 0, harness=harness, library=LIBRARY, learner=ScriptedLearner(tier),
                                     clock=ManualClock(), ids=SequentialIds("id")))
    failed = [f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed]
    assert not failed, f"{scenario_id} at {tier} failed {failed}; log around the first failure: {list(result.excerpt)}; replay from {result.checkpoint_id}"
