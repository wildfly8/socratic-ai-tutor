"""What the PostgreSQL catalog says about tables, for the row-level security lint, and the canary sweep of a release
(specs/009-platform PLT-P2 S2, PLT-D12; GS-PRIV-02).

`read_table_facts` is the lint's input. `sweep` is the canary harness's search: given canary strings that were written as one child's
values, it looks for them in every table of the database and says where a child's canary appears in a row of another child, or in a
table that names no child. It needs a role that sees every row (a superuser or `BYPASSRLS`); it reports table names, column names
and child ids (pseudonymous), never the canary or the row.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from arkacademy.platform.domain.rls import CHILD_COLUMNS, PolicyFacts, TableFacts, other_settings, policy_is_class_scoped, policy_is_scoped
from arkacademy.platform.domain.roles import RoleFacts

__all__ = ["SweepFinding", "read_role_facts", "read_table_facts", "sweep"]

_TABLES = """
SELECT n.nspname AS schema_name, c.relname AS table_name, c.relrowsecurity AS enabled, c.relforcerowsecurity AS forced,
       ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
              WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum) AS columns
  FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'
 ORDER BY 1, 2
"""

_POLICIES = """
SELECT n.nspname AS schema_name, c.relname AS table_name, p.polname::text AS name, p.polcmd::text AS command,
       ARRAY(SELECT r.rolname::text FROM pg_catalog.pg_roles r WHERE r.oid = ANY (p.polroles) ORDER BY 1) AS roles,
       pg_catalog.pg_get_expr(p.polqual, p.polrelid) AS using_expr, pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid) AS check_expr
  FROM pg_catalog.pg_policy p
  JOIN pg_catalog.pg_class c ON c.oid = p.polrelid JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
 ORDER BY 1, 2, 3
"""
_COMMANDS = {"r": "select", "a": "insert", "w": "update", "d": "delete", "*": "all"}
_ROLES = """
SELECT rolname::text AS name, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication
  FROM pg_catalog.pg_roles WHERE rolname = ANY ($1::text[]) ORDER BY 1
"""


async def read_table_facts(connection: Any) -> list[TableFacts]:
    policies: dict[tuple[str, str], list[PolicyFacts]] = {}
    for r in await connection.fetch(_POLICIES):
        policies.setdefault((r["schema_name"], r["table_name"]), []).append(
            PolicyFacts(r["name"], _COMMANDS[r["command"]], frozenset(r["roles"]), policy_is_scoped(r["using_expr"], r["check_expr"]),
                        other_settings(r["using_expr"], r["check_expr"]), policy_is_class_scoped(r["using_expr"], r["check_expr"]))
        )
    return [
        TableFacts(r["schema_name"], r["table_name"], frozenset(r["columns"]), bool(r["enabled"]), bool(r["forced"]),
                   tuple(policies.get((r["schema_name"], r["table_name"]), ())))
        for r in await connection.fetch(_TABLES)
    ]


async def read_role_facts(connection: Any, names: Sequence[str]) -> list[RoleFacts]:
    return [
        RoleFacts(r["name"], bool(r["rolsuper"]), bool(r["rolbypassrls"]), bool(r["rolcreaterole"]), bool(r["rolcreatedb"]),
                  bool(r["rolreplication"]))
        for r in await connection.fetch(_ROLES, list(names))
    ]


@dataclass(frozen=True)
class SweepFinding:
    table: str
    column: str | None  # the table's child column, or None when it has none
    canary_owner: str  # the child the canary was written for
    row_child: str | None  # the child the row belongs to, or None

    @property
    def foreign(self) -> bool:
        """A canary of one child in a row of another child, or in a table that names no child."""
        return self.row_child != self.canary_owner


def _child_column(columns: frozenset[str]) -> str | None:
    for name in ("child_id", "learner_id"):
        if name in columns:
            return name
    return None


async def sweep(connection: Any, canaries: Mapping[str, Sequence[str]]) -> list[SweepFinding]:
    """Every row, of every table, that holds one of `canaries` (`child -> strings`), as findings. Whether a finding is a leak is
    `SweepFinding.foreign`: the canary of child X is expected in rows of X and nowhere else."""
    found: list[SweepFinding] = []
    for table in await read_table_facts(connection):
        column = _child_column(table.columns)
        select = f'"{column}"::text' if column and column in CHILD_COLUMNS else "NULL::text"
        for owner, strings in canaries.items():
            for canary in strings:
                rows = await connection.fetch(
                    f'SELECT DISTINCT {select} AS row_child FROM "{table.schema}"."{table.table}" t WHERE t::text LIKE $1',
                    "%" + canary.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",
                )
                found.extend(SweepFinding(table.name, column, owner, r["row_child"]) for r in rows)
    return found
