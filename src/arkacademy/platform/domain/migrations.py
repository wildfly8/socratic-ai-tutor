"""Per-context SQL migrations: names, checksums, the plan of what to apply, and the check for destructive statements
(specs/009-platform FR-PLT-9, PLT-D9).

Each context keeps its migrations in `src/arkacademy/<context>/adapters/migrations/NNNN_name.sql`, numbered from 0001 without gaps.
The platform's migrator applies them, one transaction each, and records each in the history with the checksum of its text. A
migration that was applied is never edited (its checksum would change) and never skipped (a gap or a version below the newest applied
one is refused): a change to what was applied is a new migration. Migrations are additive (PLT-D9): a statement that destroys data
(`DROP TABLE`, `DROP SCHEMA`, `DROP COLUMN`, `TRUNCATE`, `DELETE FROM`) needs a line `-- destructive-approved: <LABEL>` naming the
dated amendment of the owning context that approved it.

Pure: no database and no files here; the adapters read the files and run the SQL.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

__all__ = [
    "CONTEXT_ORDER", "ROLE_DDL_GAPS", "Applied", "MigrationFile", "Plan", "Problem", "approval_of", "checksum_of", "destructive",
    "parse_name", "plan", "role_statements", "strip_sql",
]

CONTEXT_ORDER: tuple[str, ...] = (
    "platform", "family", "curriculum", "tutoring", "progress", "safety", "voice", "evaluation", "outcomes", "vision",
)
"""The order contexts migrate in: the platform's own tables first, then the contexts by their dependencies on one another's
schemas (the child gate of `family` is read by the others); within a context, by version."""

_NAME = re.compile(r"(?P<version>[0-9]{4})_(?P<name>[a-z][a-z0-9_]{0,63})\.sql")
_APPROVAL = re.compile(r"^--[ \t]*destructive-approved:[ \t]*([A-Z]{3}-[0-9]{4}-[0-9]{2}-[0-9]{2}[a-z]?)[ \t]*$", re.MULTILINE)
_DESTRUCTIVE = (
    ("drop-table", re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE)),
    ("drop-schema", re.compile(r"\bDROP\s+SCHEMA\b", re.IGNORECASE)),
    ("drop-column", re.compile(r"\bDROP\s+COLUMN\b", re.IGNORECASE)),
    ("truncate", re.compile(r"(?:^|;|\b(?:BEGIN|THEN|ELSE|LOOP))\s*TRUNCATE\b", re.IGNORECASE)),  # a statement, not `BEFORE TRUNCATE ON`
    ("delete-from", re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE)),
)
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_DO_STATEMENT = re.compile(r"\s*DO\b", re.IGNORECASE)
_ENDS_IN_EXECUTE = re.compile(r"\bEXECUTE\s*$", re.IGNORECASE)
_ROLE_DDL = (
    ("create-role", re.compile(r"\bCREATE\s+(?:ROLE|USER|GROUP)\b", re.IGNORECASE)),
    ("alter-role", re.compile(r"\bALTER\s+(?:ROLE|USER|GROUP)\b", re.IGNORECASE)),
    ("drop-role", re.compile(r"\bDROP\s+(?:ROLE|USER|GROUP|OWNED)\b", re.IGNORECASE)),
    ("set-role", re.compile(
        r"\b(?:SET\s+(?:LOCAL\s+|SESSION\s+)?(?:ROLE|SESSION\s+AUTHORIZATION)|RESET\s+(?:ROLE|SESSION\s+AUTHORIZATION))\b", re.IGNORECASE
    )),
)
_GRANT_OR_REVOKE = re.compile(r"(?:GRANT|REVOKE)\b", re.IGNORECASE)
_ON = re.compile(r"\bON\b", re.IGNORECASE)


def parse_name(filename: str) -> tuple[int, str]:
    """`0001_family.sql` is version 1, named `family`; anything else is not a migration's name."""
    found = _NAME.fullmatch(filename)
    if found is None or int(found["version"]) < 1:
        raise ValueError("a migration is named NNNN_name.sql, numbered from 0001")
    return int(found["version"]), found["name"]


def checksum_of(sql: str) -> str:
    """SHA-256 of the text with Unix line ends, so that a checkout with other line ends is the same migration."""
    return hashlib.sha256(sql.replace("\r\n", "\n").encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MigrationFile:
    context: str
    version: int
    name: str
    sql: str = field(repr=False)
    checksum: str = ""

    def __post_init__(self) -> None:
        if not self.checksum:
            object.__setattr__(self, "checksum", checksum_of(self.sql))

    @classmethod
    def make(cls, context: str, filename: str, sql: str) -> MigrationFile:
        version, name = parse_name(filename)
        return cls(context, version, name, sql)

    @property
    def key(self) -> tuple[str, int]:
        return self.context, self.version


@dataclass(frozen=True)
class Applied:
    """A row of the history: what was applied, and the checksum of its text then."""

    context: str
    version: int
    name: str
    checksum: str


@dataclass(frozen=True)
class Problem:
    code: str  # unknown-context, duplicate-version, gap, changed, renamed, missing-file, out-of-order
    context: str
    version: int | None = None

    def text(self) -> str:
        return f"{self.code}:{self.context}" + ("" if self.version is None else f":{self.version}")


@dataclass(frozen=True)
class Plan:
    pending: tuple[MigrationFile, ...]
    problems: tuple[Problem, ...]


def plan(files: Iterable[MigrationFile], applied: Iterable[Applied], order: Sequence[str] = CONTEXT_ORDER) -> Plan:
    """What to apply, in order, and what is wrong with the files or the history; with any problem nothing may be applied."""
    found = list(files)
    done = {(a.context, a.version): a for a in applied}
    problems: list[Problem] = []
    by_context: dict[str, list[MigrationFile]] = {}
    for item in found:
        if item.context not in order:
            problems.append(Problem("unknown-context", item.context, item.version))
        by_context.setdefault(item.context, []).append(item)
    for context, items in by_context.items():
        versions = sorted(item.version for item in items)
        for number in sorted({v for v in versions if versions.count(v) > 1}):
            problems.append(Problem("duplicate-version", context, number))
        if sorted(set(versions)) != list(range(1, len(set(versions)) + 1)):
            problems.append(Problem("gap", context))
    on_disk = {item.key: item for item in found}
    for key, record in done.items():
        current = on_disk.get(key)
        if current is None:
            problems.append(Problem("missing-file", record.context, record.version))
        elif current.name != record.name:
            problems.append(Problem("renamed", record.context, record.version))
        elif current.checksum != record.checksum:
            problems.append(Problem("changed", record.context, record.version))
    newest: dict[str, int] = {}
    for context, version in done:
        newest[context] = max(newest.get(context, 0), version)
    pending = [item for item in found if item.key not in done]
    for item in pending:
        if item.version < newest.get(item.context, 0):
            problems.append(Problem("out-of-order", item.context, item.version))
    rank = {context: number for number, context in enumerate(order)}
    pending.sort(key=lambda item: (rank.get(item.context, len(rank)), item.context, item.version))
    return Plan(tuple(pending), tuple(sorted(set(problems), key=lambda p: (p.code, p.context, p.version or 0))))


# --- destructive statements ----------------------------------------------------------------------------------------------


def _runs_when_applied(so_far: str) -> bool:
    """Whether a dollar-quoted body that starts after `so_far` is run when the migration is applied: the body of a `DO` statement, or the
    text an `EXECUTE` runs. The body of a function or a procedure, or a string, is not run, only stored."""
    statement = so_far.rsplit(";", 1)[-1]
    return _DO_STATEMENT.match(statement) is not None or _ENDS_IN_EXECUTE.search(statement) is not None


def strip_sql(sql: str, *, skip_definitions: bool = False) -> str:
    """The SQL without comments, string literals and quoted identifiers, so that a statement's words can be searched. Dollar-quote
    delimiters go but the bodies stay: a PL/pgSQL block is code, and a `DROP TABLE` in a `DO` block is a `DROP TABLE`. With
    `skip_definitions` only the bodies that run when the migration is applied stay (`DO`, `EXECUTE`): the body of a function, which
    is stored and runs later, goes with the strings."""
    out: list[str] = []
    open_tags: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end
        elif sql.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            out.append(" ")
        elif ch in "'\"":
            escapes = ch == "'" and i > 0 and sql[i - 1] in "eE"
            i += 1
            while i < n:
                if escapes and sql[i] == "\\":
                    i += 2
                elif sql[i] == ch:
                    if sql.startswith(ch * 2, i):
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            out.append(" ")
        elif ch == "$" and (tag := _DOLLAR_TAG.match(sql, i)):
            i = tag.end()
            out.append(" ")
            if open_tags and open_tags[-1] == tag.group():  # the end of a body that was kept
                open_tags.pop()
            elif skip_definitions and not _runs_when_applied("".join(out)):
                close = sql.find(tag.group(), i)
                i = n if close < 0 else close + len(tag.group())
            else:
                open_tags.append(tag.group())
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def destructive(sql: str) -> tuple[str, ...]:
    """The kinds of data-destroying statement that applying `sql` runs, sorted: `drop-table`, `drop-schema`, `drop-column`, `truncate`,
    `delete-from`. The words in a function's body or in a trigger's event (`BEFORE TRUNCATE ON t`) are not statements that run."""
    code = strip_sql(sql, skip_definitions=True)
    return tuple(sorted(kind for kind, pattern in _DESTRUCTIVE if pattern.search(code)))


def approval_of(sql: str) -> str | None:
    """The label of the amendment that approved this migration's destructive statements, from its `-- destructive-approved:` line."""
    found = _APPROVAL.search(sql)
    return None if found is None else found.group(1)


# --- roles -----------------------------------------------------------------------------------------------------------------


def role_statements(sql: str) -> tuple[str, ...]:
    """The kinds of statement in `sql` that create, change or use a database role, sorted: `create-role`, `alter-role`, `drop-role`,
    `set-role`, and `grant-role` (a `GRANT` or `REVOKE` with no `ON`: a membership of one role in another). Roles belong to the
    platform's bootstrap (PLT-D16): a context's migration only grants on its own tables to roles that exist."""
    code = strip_sql(sql)
    found = {kind for kind, pattern in _ROLE_DDL if pattern.search(code)}
    for statement in code.split(";"):
        text = statement.strip()
        if _GRANT_OR_REVOKE.match(text) and not _ON.search(text):
            found.add("grant-role")
    return tuple(sorted(found))


ROLE_DDL_GAPS: Mapping[tuple[str, int], str] = MappingProxyType({
    ("safety", 1): (
        "005-safety's first migration creates the roles arkacademy_app, arkacademy_purge, arkacademy_notifier and "
        "arkacademy_reviewer; they come from the platform's bootstrap now, and the block that creates them goes (found by 009 T006, "
        "2026-11-29)"
    ),
})
"""Migrations that predate the rule and still contain role statements, by (context, version), each with the reason. It only shrinks: an
entry whose migration no longer has any is reported as a notice."""
