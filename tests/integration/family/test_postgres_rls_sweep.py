"""Every mutant that the text of the family migration's row-level-security part offers, against the probes of `test_postgres_rls.py`
(a real PostgreSQL 16, as a login that is no superuser; skipped where it is not installed; not run in mutation runs).

`rls_sweep.py` makes the mutants (a statement dropped, a policy opened or swapped, a privilege added or removed, ...; its docstring says
which ones are not made because no probe could notice them). Each runs under the worst database defaults (every new table open to
PUBLIC), so that the `REVOKE` of the migration is a statement the probes need too. By default one mutant of each kind runs, which keeps
the generator and every kind exercised in a few seconds; `FAMILY_RLS_SWEEP=all` runs all of them (255: two to four minutes, by the load of the machine):

    FAMILY_RLS_SWEEP=all PYTHONPATH=src .venv/bin/python -m pytest -q tests/integration/family/test_postgres_rls_sweep.py

A mutant that survives means a probe is missing: write the probe, not an exemption.
"""

from __future__ import annotations

import asyncio
import os

import pytest

from tests.integration.family.rls_sweep import MIGRATION, SPECIAL, Mutant, generate, sample
from tests.integration.family.test_postgres_rls import HOSTILE_DEFAULTS, probed

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants", reason="mutation runs use the in-memory implementation")

EVERY = generate()
CHOSEN = EVERY if os.environ.get("FAMILY_RLS_SWEEP") == "all" else sample(EVERY)


def test_the_sweep_makes_every_kind_of_mutant_from_the_migrations_own_text_and_each_one_changes_it() -> None:
    kinds = {mutant.kind for mutant in EVERY}
    assert {"drop ENABLE", "drop FORCE", "drop policy", "open USING", "open WITH CHECK", "learner scope for guardian scope",
            "guardian scope for learner scope", "no TO clause", "the application joins the policy", "FOR SELECT becomes FOR ALL",
            "no guard against a reset setting", "no missing_ok", "drop statement", "column grant made table-wide", "remove SELECT",
            "add PUBLIC", *SPECIAL} <= kinds
    original = MIGRATION.read_text(encoding="utf-8")
    assert all(mutant.sql != original for mutant in EVERY)
    assert len({mutant.name for mutant in EVERY}) == len(EVERY)  # one mutant for one change
    assert len(EVERY) > 150  # 11 tables, 19 policies and 20 statements of privileges: not a handful


def test_the_default_run_has_one_mutant_of_each_kind() -> None:
    assert len(sample(EVERY)) == len({mutant.kind for mutant in EVERY if mutant.kind in SPECIAL or not mutant.kind.startswith(("remove ", "add "))}) + 2


@pytest.mark.invariant("PLT-P2", "integration")
@pytest.mark.parametrize("mutant", CHOSEN, ids=lambda mutant: mutant.name)
def test_a_generated_mutant_of_the_migration_is_caught_by_a_probe(pg_database, mutant: Mutant) -> None:
    async def scenario() -> None:
        found = await probed(pg_database, mutant.sql, before=HOSTILE_DEFAULTS)
        assert any(found.values()), f"no probe noticed: {mutant.name}"

    asyncio.run(scenario())
