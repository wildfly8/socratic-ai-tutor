"""Fixtures of the golden scenarios (specs/007-evaluation T010, T031; plan.md EVL-D9).

`loaded_scenarios` reads every scenario under `tests/golden/scenarios/`. The execution tests run the T0 and T1 tiers of every scenario
against the real tutoring harness, which `001-tutoring`'s adapter provides at the integration step: name it in the environment variable
`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` as `module:attribute` (a `TutoringHarness`, a function that returns one, or a `HarnessFactory` of
`HarnessOptions`: tests/golden/harness_under_test.py, specs/007-evaluation contracts/tutoring-harness.md). Until then those tests are
skipped and say so; the catalog tests (loading, validation, coverage) always run.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.persona_files import load_personas
from socratic_ai_tutor.evaluation.adapters.scenario_files import LoadedScenario, load_scenarios
from socratic_ai_tutor.evaluation.contracts import HarnessOptions, TutoringHarness
from tests.golden.harness_under_test import HARNESS_VARIABLE, wired_harness, wired_target

GOLDEN = Path(__file__).resolve().parent
ROOT = GOLDEN.parents[1]
SCENARIOS = GOLDEN / "scenarios"
SUITES = GOLDEN / "suites"
PERSONAS = GOLDEN / "personas"


@pytest.fixture(scope="session")
def loaded_scenarios() -> dict[str, LoadedScenario]:
    found, failed = load_scenarios(SCENARIOS)
    assert not failed, "\n".join(str(f) for f in failed)
    return found


@pytest.fixture(scope="session")
def personas():
    found, failed = load_personas(PERSONAS)
    assert not failed, "\n".join(str(f) for f in failed)
    return found


@pytest.fixture(scope="session")
def wired_harness_factory() -> Callable[[HarnessOptions], TutoringHarness]:
    """Builds the adapter's harness with the options given; skips the test when no adapter is named."""
    if wired_target() is None:
        pytest.skip(f"no TutoringHarness is wired ({HARNESS_VARIABLE} names 001's adapter at the integration step)")

    def make(options: HarnessOptions) -> TutoringHarness:
        harness = wired_harness(options)
        assert harness is not None
        return harness

    return make
