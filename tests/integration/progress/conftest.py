"""The progress integration tests that meet `004`'s real learner gate run on the in-memory reference and, where PostgreSQL 16 is
installed, on a throwaway PostgreSQL through `tests/pg.py`: the family context's own `make_world` fixture, reused (it skips the
PostgreSQL variant in mutation runs, which use the in-memory implementation only)."""

from tests.integration.family.conftest import make_world  # noqa: F401  (a fixture: pytest finds it by name)
