"""The scoped connection's rules for a thread schema, as pure decisions (specs/009-platform PLT-D40 (3), T133, T129; PLT-P2 S6, A12).

LangGraph's PostgreSQL saver runs its SQL on a connection it is given, with its table names unqualified. The platform opens that connection
(`adapters/pg_scoped_connection.py`) as the application's role, with `search_path` set to the registered thread schema alone, and scopes it
to one learner for one lease: a transaction around the library's operation whose first statement is
`set_config('app.learner_id', learner, true)`, which lasts for that transaction and no longer, so that a connection that serves two learners
in turn carries nothing of the first into the second. What is decided here, without a database: which schema may be named, the options that
open the connection, the statements, and what the startup check makes of the role. A superuser or a role with `BYPASSRLS` bypasses
row-level security whatever the tables say, so a scope would filter nothing; a role that is not the application's matches no policy; a
`search_path` that is not the schema alone would send the library's SQL elsewhere.

Pure: the standard library, `roles` and `rls`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .rls import THREAD_SCHEMAS
from .roles import ROLES

__all__ = [
    "APPLICATION_ROLE", "ROLE_FACTS_SQL", "SCOPE_SQL", "StartupFacts", "connection_options", "startup_problems", "thread_schema",
]

APPLICATION_ROLE = "socratic_ai_tutor_app"
assert APPLICATION_ROLE in ROLES

SCOPE_SQL = "SELECT set_config(%s, %s, true)"
"""The statement that scopes a lease's transaction: the third argument makes the setting local to the transaction (A12)."""

ROLE_FACTS_SQL = (
    "SELECT r.rolsuper, r.rolbypassrls, pg_has_role(current_user, %s, 'USAGE') AS application_role, "
    "current_setting('search_path') AS search_path FROM pg_roles r WHERE r.rolname = current_user"
)
"""What the startup check reads about the connection: the role's powers, whether it has the application role's privileges (the parameter),
and the `search_path` it runs with."""


@dataclass(frozen=True)
class StartupFacts:
    superuser: bool
    bypass_rls: bool
    application_role: bool
    search_path: str


def thread_schema(name: str) -> str:
    """`name` if it is a registered thread schema (`domain.rls.THREAD_SCHEMAS`): it is put into a connection option, so only these pass."""
    if name not in THREAD_SCHEMAS:
        raise ValueError("not a registered thread schema")
    return name


def connection_options(schema: str) -> str:
    """The libpq `options` that open a connection whose `search_path` is the thread schema alone."""
    return f"-c search_path={thread_schema(schema)}"


def startup_problems(facts: StartupFacts, schema: str) -> tuple[str, ...]:
    """Why the connection is not safe to hand to the library, as codes in a fixed order; empty when it is."""
    problems: list[str] = []
    if facts.superuser:
        problems.append("superuser")
    if facts.bypass_rls:
        problems.append("bypass-rls")
    if not facts.application_role:
        problems.append("not-the-application-role")
    if facts.search_path != schema:
        problems.append("search-path")
    return tuple(problems)
