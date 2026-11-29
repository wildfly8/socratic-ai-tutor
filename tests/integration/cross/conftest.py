"""The cross-context scenarios run on the in-memory reference of `004`'s gate and, where PostgreSQL 16 is installed, on a throwaway
PostgreSQL through `tests/pg.py` (`stack`): the family context's gate and storage, the progress store, and the other swapped contexts
around them. Mutation runs use the in-memory variant only."""

from __future__ import annotations

import os

import pytest

from tests.integration.cross.rig import Stack, build


@pytest.fixture(params=["memory", "pg"])
def stack(request) -> Stack:
    if request.param == "pg":
        if os.environ.get("HYPOTHESIS_PROFILE") == "mutants":
            pytest.skip("mutation runs use the in-memory implementation; the PostgreSQL variants run in the normal suite")
        built = build("pg", request.getfixturevalue("pg_database"))  # skips when PostgreSQL 16 is not installed
    else:
        built = build("memory")
    try:
        yield built
    finally:
        built.close()
