"""The scoped connection's rules for a thread schema, as pure decisions (specs/009-platform PLT-D40 (3), T133, T129; PLT-P2 S6, A12).

The connection that a lease hands to LangGraph's saver is the application's role, scoped to one learner for the lease only, with `search_path`
set to the registered thread schema alone (the library names its tables unqualified). What is decided without a database: the options
that open it, the statements that scope it, and the startup check's reading of the role.
"""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.domain.roles import CROSS_LEARNER, ROLES
from socratic_ai_tutor.platform.domain.scoped import APP_LEARNER
from socratic_ai_tutor.platform.domain.thread_schema import (
    APPLICATION_ROLE,
    ROLE_FACTS_SQL,
    SCOPE_SQL,
    StartupFacts,
    connection_options,
    startup_problems,
    thread_schema,
)

pytestmark = pytest.mark.invariant("PLT-P2", "unit")  # S6 and A12: the lease, the thread schema, the lint and the scan of `setup()` are evidence of the invariant


def facts(**overrides: object) -> StartupFacts:
    base: dict[str, object] = {"superuser": False, "bypass_rls": False, "application_role": True, "search_path": "tutoring_cp"}
    base.update(overrides)
    return StartupFacts(**base)  # type: ignore[arg-type]


def test_the_scope_is_set_for_the_transaction_only() -> None:
    assert SCOPE_SQL == "SELECT set_config(%s, %s, true)"  # the third argument: local to the transaction (A12)


def test_the_application_role_is_a_role_of_the_registry_and_not_a_cross_learner_one() -> None:
    assert APPLICATION_ROLE == "socratic_ai_tutor_app" and APPLICATION_ROLE in ROLES and APPLICATION_ROLE not in CROSS_LEARNER


def test_the_setting_a_lease_makes_is_the_learners_name_in_the_one_constant() -> None:
    assert APP_LEARNER == "app.learner_id"


def test_only_a_registered_thread_schema_is_one() -> None:
    assert thread_schema("tutoring_cp") == "tutoring_cp"
    for name in ("tutoring", "public", "", "tutoring_cp2", "TUTORING_CP", "tutoring_cp,public", "tutoring_cp; DROP SCHEMA public"):
        with pytest.raises(ValueError, match="^not a registered thread schema$"):
            thread_schema(name)


def test_the_connection_options_set_the_search_path_to_the_schema_alone() -> None:
    assert connection_options("tutoring_cp") == "-c search_path=tutoring_cp"
    with pytest.raises(ValueError, match="^not a registered thread schema$"):
        connection_options("public")


def test_the_role_facts_are_read_for_the_current_user_with_the_application_role_as_the_one_parameter() -> None:
    assert ROLE_FACTS_SQL.count("%s") == 1
    for needle in ("rolsuper", "rolbypassrls", "pg_has_role(current_user, %s, 'USAGE')", "current_setting('search_path')", "rolname = current_user"):
        assert needle in ROLE_FACTS_SQL


def test_a_connection_of_the_application_role_with_the_schema_alone_on_its_path_has_no_problem() -> None:
    assert startup_problems(facts(), "tutoring_cp") == ()


@pytest.mark.parametrize(
    ("overrides", "problems"),
    [
        ({"superuser": True}, ("superuser",)),
        ({"bypass_rls": True}, ("bypass-rls",)),
        ({"application_role": False}, ("not-the-application-role",)),
        ({"search_path": '"$user", public'}, ("search-path",)),
        ({"search_path": "tutoring_cp, public"}, ("search-path",)),
        ({"search_path": ""}, ("search-path",)),
        ({"superuser": True, "bypass_rls": True, "application_role": False, "search_path": "public"},
         ("superuser", "bypass-rls", "not-the-application-role", "search-path")),
    ],
)
def test_each_way_the_connection_is_unsafe_is_named(overrides: dict[str, object], problems: tuple[str, ...]) -> None:
    assert startup_problems(facts(**overrides), "tutoring_cp") == problems


def test_the_search_path_is_compared_with_the_schema_asked_for() -> None:
    assert startup_problems(facts(search_path="other_cp"), "tutoring_cp") == ("search-path",)
    assert startup_problems(facts(search_path="tutoring_cp"), "tutoring_cp") == ()
