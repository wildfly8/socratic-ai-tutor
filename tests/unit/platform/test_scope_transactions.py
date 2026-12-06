"""Transactions under a scope and the check that row-level security applies (specs/009-platform PLT-P2 S2, A3)."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.platform.application.scope import RlsNotEnforced, assert_rls_enforced, scoped_transaction
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.unit.platform.doubles import FakeConnection


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_transaction_sets_the_learners_setting_for_that_transaction_only_and_commits() -> None:
    connection = FakeConnection()

    async def scenario() -> None:
        async with scoped_transaction(connection, LearnerScope("learner-a1")) as inside:
            assert inside is connection and connection.open
            await inside.execute("SELECT 1")

    run(scenario())
    assert connection.log == [("begin",), ("execute", "SELECT set_config($1, $2, true)", "app.learner_id", "learner-a1"), ("execute", "SELECT 1"), ("commit",)]
    assert connection.outcome == "commit" and not connection.open


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_guardian_transaction_sets_the_guardians_setting() -> None:
    connection = FakeConnection()

    async def scenario() -> None:
        async with scoped_transaction(connection, GuardianScope("guardian-a1", frozenset({"learner-a1"}))):
            pass

    run(scenario())
    assert connection.log[1] == ("execute", "SELECT set_config($1, $2, true)", "app.guardian_id", "guardian-a1")


def test_a_transaction_that_raises_rolls_back_and_the_error_goes_on() -> None:
    connection = FakeConnection()

    async def scenario() -> None:
        async with scoped_transaction(connection, LearnerScope("learner-a1")):
            raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        run(scenario())
    assert connection.outcome == "rollback" and connection.log[-1] == ("rollback",)


def test_a_scope_that_is_not_one_opens_no_transaction() -> None:
    connection = FakeConnection()

    async def scenario() -> None:
        async with scoped_transaction(connection, "learner-a1"):  # type: ignore[arg-type]
            pass

    with pytest.raises(ScopeError):
        run(scenario())
    assert connection.log == []


@pytest.mark.parametrize("role", [{"rolsuper": False, "rolbypassrls": False}])
def test_a_role_that_row_level_security_applies_to_passes(role: dict[str, bool]) -> None:
    connection = FakeConnection(role)
    run(assert_rls_enforced(connection))
    assert connection.log == [("fetchrow", "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")]


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("role", [{"rolsuper": True, "rolbypassrls": False}, {"rolsuper": False, "rolbypassrls": True}, {"rolsuper": True, "rolbypassrls": True}, None])
def test_a_superuser_a_bypass_role_or_an_unknown_role_is_refused(role: dict[str, bool] | None) -> None:
    with pytest.raises(RlsNotEnforced, match="^the connection's role bypasses row-level security$"):
        run(assert_rls_enforced(FakeConnection(role)))
