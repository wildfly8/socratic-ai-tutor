"""The row-level security lint: a table that holds a learner's or a guardian's rows must be locked to them (specs/009-platform PLT-P2
S2, PLT-D12, PLT-D17).

A table is *learner data* when it has a column that names a learner (`learner_id`) or a guardian (`guardian_id`). Such a
table must have row-level security enabled **and forced** (so that its owner does not bypass it either), at least one policy that ties
the rows to the transaction's learner or guardian (`app.learner_id`, `app.guardian_id`), and no policy that opens rows without that tie,
except a read or a delete for one of the *cross-learner* roles of `roles.py` (the purge, the notifier, the reviewer: they work across
learners by design). A policy `USING (true)` therefore does not protect a table: it is refused as an open policy. Otherwise the
migration that made the table is refused.

A policy that also reads a setting other than the learner's or the guardian's (`current_setting('app.role')`) is a notice, not an error
(`setting-bypass`): a transaction can set any `app.*` setting, so rows opened by one are open to every statement of the application that
says so, while a database role cannot be claimed by SQL. Cross-learner work belongs to the roles of `roles.py` (PLT-D16, PLT-Q9).

A *thread schema* is a schema of tables that a library keys by a free-text thread id (`tutoring_cp`, LangGraph's checkpoint tables,
PLT-D39): learner data whether or not the library names a learner. A table of such a schema that has no learner column (`LEARNER_COLUMNS`)
is refused (`no-learner-column`), so that a later migration or a later release of the library cannot add a table that the policies, the
purge and the sweep could not find the learner of; the named exemptions (`THREAD_SCHEMAS`) hold version numbers only. A table that has the
column is held to the rules above like any other.

`lint_tables` reads facts about the tables, which the PostgreSQL adapter takes from the catalog after the migration ran inside its
transaction, so a policy made by dynamic SQL counts and a policy made by a later statement of the same migration counts too. Whether
a policy is tied to a scope is read from the text of its expressions (`pg_get_expr`): the lint sees that the scope is mentioned, not
what the logic does with it; the integration tests that connect as the application's role are the evidence of that.

`KNOWN_GAPS` was the reviewed list of learner-data tables that predate the lint and had no policy yet, each with the context that owed it
and why. It is empty since `004-family`'s migration protects its tables (T046): every learner-data table is refused until it is protected.
The `exemptions` argument of `lint_tables` stays for a caller with a reason, and an exemption that no longer applies is still reported
(`stale-exemption`).

Pure: no database here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .roles import CROSS_LEARNER

__all__ = [
    "KNOWN_GAPS",
    "LEARNER_COLUMNS",
    "NOTICE_CODES",
    "SCOPE_COLUMNS",
    "THREAD_SCHEMAS",
    "Finding",
    "PolicyFacts",
    "TableFacts",
    "errors_of",
    "has_learner_column",
    "is_learner_data",
    "lint_tables",
    "other_settings",
    "policy_is_scoped",
]

LEARNER_COLUMNS: frozenset[str] = frozenset({"learner_id"})
"""The columns that name a learner: the one list of the learner column's name, which the lint, the sweep and the thread-schema rule read."""
SCOPE_COLUMNS: frozenset[str] = LEARNER_COLUMNS | {"guardian_id"}
"""The columns that name whose rows a table holds, a learner's or a guardian's: what makes a table learner data (`is_learner_data`)."""
SCOPE_SETTINGS = ("app.learner_id", "app.guardian_id")
COMMANDS = frozenset({"all", "select", "insert", "update", "delete"})
NOTICE_CODES = frozenset({"stale-exemption", "setting-bypass"})
_SETTING = re.compile(r"current_setting\(\s*'(app\.[A-Za-z0-9_]+)'")


def policy_is_scoped(using: str | None, check: str | None) -> bool:
    """Whether every expression of a policy (`USING` and `WITH CHECK`, as text) mentions the learner or guardian setting. A policy
    with no expression at all is not tied to anything."""
    expressions = [expression for expression in (using, check) if expression is not None]
    return bool(expressions) and all(any(setting in expression for setting in SCOPE_SETTINGS) for expression in expressions)


def other_settings(using: str | None, check: str | None) -> tuple[str, ...]:
    """The `app.*` settings, other than the learner's and the guardian's, that a policy's expressions read (sorted)."""
    found = {name for expression in (using, check) if expression is not None for name in _SETTING.findall(expression)}
    return tuple(sorted(found - set(SCOPE_SETTINGS)))


@dataclass(frozen=True)
class PolicyFacts:
    name: str
    command: str  # all, select, insert, update or delete
    roles: frozenset[str] = frozenset()  # empty: every role (PUBLIC)
    scoped: bool = True  # tied to `app.learner_id` or `app.guardian_id` in every expression
    other_settings: tuple[str, ...] = ()  # other `app.*` settings the expressions read: rows a statement can open by setting one

    def __post_init__(self) -> None:
        if self.command not in COMMANDS:
            raise ValueError("a policy applies to all, select, insert, update or delete")

    @property
    def may_be_open(self) -> bool:
        """A policy that is not tied to a scope is acceptable only for reading or deleting, and only for cross-learner roles."""
        return self.command in ("select", "delete") and bool(self.roles) and self.roles <= CROSS_LEARNER


@dataclass(frozen=True)
class TableFacts:
    schema: str
    table: str
    columns: frozenset[str]
    rls_enabled: bool
    rls_forced: bool
    policies: tuple[PolicyFacts, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.schema}.{self.table}"

    def violations(self) -> tuple[str, ...]:
        """How the table falls short of what a learner-data table needs (empty when it does not)."""
        if not self.rls_enabled:
            return ("rls-not-enabled",)
        if not self.rls_forced:
            return ("rls-not-forced",)
        found = [f"open-policy:{policy.name}" for policy in self.policies if not policy.scoped and not policy.may_be_open]
        if not any(policy.scoped for policy in self.policies):
            found.append("no-policy")
        return tuple(found)

    @property
    def protected(self) -> bool:
        return not self.violations()

    def setting_bypasses(self) -> tuple[str, ...]:
        """The policies that read a setting other than the scope's (`setting-bypass` notices): rows that any statement can open."""
        return tuple(policy.name for policy in self.policies if policy.other_settings)


@dataclass(frozen=True)
class Finding:
    table: str
    # errors: rls-not-enabled, rls-not-forced, no-policy, open-policy:<name>, no-learner-column
    # notices: stale-exemption, setting-bypass:<name>
    code: str

    @property
    def is_error(self) -> bool:
        return self.code.split(":")[0] not in NOTICE_CODES


KNOWN_GAPS: Mapping[str, str] = MappingProxyType({})
"""No table is exempt: the ten tables of `004-family` that were listed here since PLT-2026-11-28 are locked by its migration (forced
row-level security and scoped policies), which the platform's migrator accepted with no exemption (PLT-2026-11-30, T046). The name stays
because `tests/integration/family/test_postgres_rls.py` still imports it; delete it with that import."""


THREAD_SCHEMAS: Mapping[str, frozenset[str]] = MappingProxyType({"tutoring_cp": frozenset({"checkpoint_migrations"})})
"""The thread schemas (PLT-D39): each with the tables that are exempt from the learner column, because they hold no learner's data.
`checkpoint_migrations` holds the library's version numbers only. A new schema, or a new exemption, is a reviewed edit here."""


def is_learner_data(table: TableFacts) -> bool:
    return not SCOPE_COLUMNS.isdisjoint(table.columns)


def has_learner_column(table: TableFacts) -> bool:
    """Whether the table names a learner (not only a guardian): what a table of a thread schema must do."""
    return not LEARNER_COLUMNS.isdisjoint(table.columns)


def lint_tables(
    tables: Iterable[TableFacts], exemptions: Mapping[str, str] = KNOWN_GAPS, thread_schemas: Mapping[str, frozenset[str]] = THREAD_SCHEMAS
) -> tuple[Finding, ...]:
    """What is wrong with the tables, in order of table name: a learner-data table without protection is an error, and so is a table of a
    thread schema that has no learner column (`no-learner-column`, first for its table); an exemption that no longer applies, and a policy
    that a setting other than the scope's opens, are notices."""
    found: list[Finding] = []
    for table in sorted(tables, key=lambda t: t.name):
        exempt = table.name in exemptions
        if table.schema in thread_schemas and table.table not in thread_schemas[table.schema] and not has_learner_column(table):
            found.append(Finding(table.name, "no-learner-column"))
        if not is_learner_data(table):
            if exempt:
                found.append(Finding(table.name, "stale-exemption"))
            continue
        found.extend(Finding(table.name, f"setting-bypass:{name}") for name in table.setting_bypasses())
        problems = table.violations()
        if not problems:
            if exempt:
                found.append(Finding(table.name, "stale-exemption"))
            continue
        if not exempt:
            found.extend(Finding(table.name, problem) for problem in problems)
    return tuple(found)


def errors_of(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    return tuple(finding for finding in findings if finding.is_error)
