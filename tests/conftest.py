"""pytest configuration shared by every suite.

`--invariant ID` selects the tests marked `@pytest.mark.invariant("ID", kind)`, which is how `tools/run_mutants.py`
checks that a curated mutant of an invariant is killed by that invariant's own evidence (constitution III).

Hypothesis profiles: `default` for development, `ci` for the gate, `mutants` (derandomized, so that a mutant that
survives once survives every time) for the mutant runs, `deep` (5000 examples) for the nightly's long job and for
one-off hunts (`HYPOTHESIS_PROFILE=deep pytest tests/property/<context>`; 009-platform T048).
"""

from __future__ import annotations

import os

import pytest

pytest_plugins = ["tests.pg"]  # the throwaway PostgreSQL fixtures: pg_server, pg_database

try:
    from hypothesis import HealthCheck, settings
except ImportError:  # the mutant runner's own tests use this file in a project that has no Hypothesis
    settings = None
else:
    settings.register_profile("default", max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    settings.register_profile("ci", max_examples=500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    settings.register_profile("deep", max_examples=5000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    settings.register_profile(
        "mutants", max_examples=200, deadline=None, derandomize=True, database=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--invariant", action="store", default=None, metavar="ID",
                     help="run only the tests marked as evidence for this invariant, e.g. VOX-I1")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    wanted = config.getoption("--invariant")
    if not wanted:
        return
    kept, dropped = [], []
    for item in items:
        ids = {marker.args[0] for marker in item.iter_markers("invariant") if marker.args}
        (kept if wanted in ids else dropped).append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
