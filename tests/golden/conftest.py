"""Fixtures of the golden scenarios (specs/007-evaluation T010, T031; plan.md EVL-D9).

`loaded_scenarios` reads every scenario under `tests/golden/scenarios/`. The execution tests run the T0 and T1 tiers of every scenario
against the real tutoring harness, which `001-tutoring`'s adapter provides at the integration step: name it in the environment variable
`ARKACADEMY_GOLDEN_HARNESS` as `module:attribute` (a `TutoringHarness`, or a no-argument function returning one). Until then those
tests are skipped and say so; the catalog tests (loading, validation, coverage) always run.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest

from arkacademy.evaluation.adapters.persona_files import load_personas
from arkacademy.evaluation.adapters.scenario_files import LoadedScenario, load_scenarios

GOLDEN = Path(__file__).resolve().parent
ROOT = GOLDEN.parents[1]
SCENARIOS = GOLDEN / "scenarios"
SUITES = GOLDEN / "suites"
PERSONAS = GOLDEN / "personas"
HARNESS_VARIABLE = "ARKACADEMY_GOLDEN_HARNESS"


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
def golden_harness():
    target = os.environ.get(HARNESS_VARIABLE)
    if not target:
        pytest.skip(f"no TutoringHarness is wired ({HARNESS_VARIABLE} names 001's adapter at the integration step)")
    module_name, _, attribute = target.partition(":")
    value = getattr(importlib.import_module(module_name), attribute)
    return value() if callable(value) and not hasattr(value, "open") else value
