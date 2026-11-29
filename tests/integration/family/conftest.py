"""The integration tests of the family context run against the in-memory reference implementation and, where PostgreSQL 16
is installed, against a throwaway PostgreSQL through `tests/pg.py` (the gate's `FOR SHARE` / `FOR UPDATE` co-transactions
on the real server). `make_world(**kwargs)` builds a `tests.fixtures.family.world.World` over the backend of the variant;
the PostgreSQL variants share one database per test and empty it before each world.

Mutation runs (`HYPOTHESIS_PROFILE=mutants`, `tools/run_mutants.py`, `tools/run_mutmut.py`) use the in-memory variants only:
a PostgreSQL server per test would multiply their cost, and what they measure (the domain and the application) does not
depend on the storage.
"""

from __future__ import annotations

import os

import pytest

from tests.fixtures.family.world import World


@pytest.fixture(params=["memory", "pg"])
def make_world(request):
    if request.param == "memory":
        return lambda **kwargs: World(**kwargs)
    if os.environ.get("HYPOTHESIS_PROFILE") == "mutants":
        pytest.skip("mutation runs use the in-memory implementation; the PostgreSQL variants run in the normal suite")
    database = request.getfixturevalue("pg_database")  # skips when PostgreSQL 16 is not installed
    from tests.fixtures.family.pg import pg_storage

    storage = pg_storage(database)  # the application's login: no superuser, forced row-level security
    request.addfinalizer(storage.close)

    def factory(**kwargs):
        storage.reset()
        return World(storage=storage, **kwargs)

    return factory
