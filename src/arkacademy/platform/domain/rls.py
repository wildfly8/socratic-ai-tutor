"""The row-level security lint: a table that holds a child's or a guardian's rows must be locked to them (specs/009-platform PLT-P2
S2, PLT-D12, PLT-D17).

A table is *child data* when it has a column that names a child (`child_id`, `learner_id`) or a guardian (`guardian_id`). Such a
table must have row-level security enabled **and forced** (so that its owner does not bypass it either), at least one policy that ties
the rows to the transaction's child or guardian (`app.child_id`, `app.guardian_id`), and no policy that opens rows without that tie,
except a read or a delete for one of the *cross-child* roles of `roles.py` (the purge, the notifier, the reviewer: they work across
children by design). A policy `USING (true)` therefore does not protect a table: it is refused as an open policy. Otherwise the
migration that made the table is refused.

A policy that also reads a setting other than the child's or the guardian's (`current_setting('app.role')`) is a notice, not an error
(`setting-bypass`): a transaction can set any `app.*` setting, so rows opened by one are open to every statement of the application that
says so, while a database role cannot be claimed by SQL. Cross-child work belongs to the roles of `roles.py` (PLT-D16, PLT-Q9).

`lint_tables` reads facts about the tables, which the PostgreSQL adapter takes from the catalog after the migration ran inside its
transaction, so a policy made by dynamic SQL counts and a policy made by a later statement of the same migration counts too. Whether
a policy is tied to a scope is read from the text of its expressions (`pg_get_expr`): the lint sees that the scope is mentioned, not
what the logic does with it; the integration tests that connect as the application's role are the evidence of that.

`KNOWN_GAPS` is the reviewed list of child-data tables that predate the lint and have no policy yet, each with the context that owes
it and why. It only shrinks: a table in it that is protected is reported (`stale-exemption`), and a table not in it is refused.

Pure: no database here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .roles import CROSS_CHILD

__all__ = [
    "CHILD_COLUMNS", "KNOWN_GAPS", "NOTICE_CODES", "Finding", "PolicyFacts", "TableFacts", "errors_of", "is_child_data", "lint_tables",
    "other_settings", "policy_is_scoped",
]

CHILD_COLUMNS: frozenset[str] = frozenset({"child_id", "learner_id", "guardian_id"})
SCOPE_SETTINGS = ("app.child_id", "app.guardian_id")
COMMANDS = frozenset({"all", "select", "insert", "update", "delete"})
NOTICE_CODES = frozenset({"stale-exemption", "setting-bypass"})
_SETTING = re.compile(r"current_setting\(\s*'(app\.[A-Za-z0-9_]+)'")


def policy_is_scoped(using: str | None, check: str | None) -> bool:
    """Whether every expression of a policy (`USING` and `WITH CHECK`, as text) mentions the child or guardian setting. A policy
    with no expression at all is not tied to anything."""
    expressions = [expression for expression in (using, check) if expression is not None]
    return bool(expressions) and all(any(setting in expression for setting in SCOPE_SETTINGS) for expression in expressions)


def other_settings(using: str | None, check: str | None) -> tuple[str, ...]:
    """The `app.*` settings, other than the child's and the guardian's, that a policy's expressions read (sorted)."""
    found = {name for expression in (using, check) if expression is not None for name in _SETTING.findall(expression)}
    return tuple(sorted(found - set(SCOPE_SETTINGS)))


@dataclass(frozen=True)
class PolicyFacts:
    name: str
    command: str  # all, select, insert, update or delete
    roles: frozenset[str] = frozenset()  # empty: every role (PUBLIC)
    scoped: bool = True  # tied to `app.child_id` or `app.guardian_id` in every expression
    other_settings: tuple[str, ...] = ()  # other `app.*` settings the expressions read: rows a statement can open by setting one

    def __post_init__(self) -> None:
        if self.command not in COMMANDS:
            raise ValueError("a policy applies to all, select, insert, update or delete")

    @property
    def may_be_open(self) -> bool:
        """A policy that is not tied to a scope is acceptable only for reading or deleting, and only for cross-child roles."""
        return self.command in ("select", "delete") and bool(self.roles) and self.roles <= CROSS_CHILD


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
        """How the table falls short of what a child-data table needs (empty when it does not)."""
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
    code: str  # rls-not-enabled, rls-not-forced, no-policy, open-policy:<name>; notices: stale-exemption, setting-bypass:<name>

    @property
    def is_error(self) -> bool:
        return self.code.split(":")[0] not in NOTICE_CODES


_FAMILY_REASON = (
    "004-family owes it: the child gate is read FOR SHARE and written FOR UPDATE by the gate service across children (the lease "
    "sweep, the purge job, the notifier's lookups), and the roles that do so are not designed yet (found by 009 T014, 2026-11-28)"
)

KNOWN_GAPS: Mapping[str, str] = MappingProxyType({
    "family.guardians": _FAMILY_REASON,
    "family.children": _FAMILY_REASON,
    "family.child_gate": _FAMILY_REASON,
    "family.gate_ledger": _FAMILY_REASON,
    "family.gate_log": _FAMILY_REASON,
    "family.consent_records": _FAMILY_REASON,
    "family.entitlements": _FAMILY_REASON,
    "family.reconsent_requests": _FAMILY_REASON,
    "family.purge_jobs": _FAMILY_REASON,
    "family.purge_done": _FAMILY_REASON,
})


def is_child_data(table: TableFacts) -> bool:
    return not CHILD_COLUMNS.isdisjoint(table.columns)


def lint_tables(tables: Iterable[TableFacts], exemptions: Mapping[str, str] = KNOWN_GAPS) -> tuple[Finding, ...]:
    """What is wrong with the tables, in order of table name: a child-data table without protection is an error; an exemption
    that no longer applies, and a policy that a setting other than the scope's opens, are notices."""
    found: list[Finding] = []
    for table in sorted(tables, key=lambda t: t.name):
        exempt = table.name in exemptions
        if not is_child_data(table):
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
