"""Mutants of the family migration's row-level-security part, made from its own text (not a test module: `test_postgres_rls_sweep.py`
runs them, `test_postgres_rls.py` has the probes that must catch each).

The hand-written mutants of `test_postgres_rls.py` are the ones somebody thought of. These are every one the text offers: for each
statement after the marker `-- Row-level security, 1`

- an `ALTER TABLE ... ENABLE` or `FORCE ROW LEVEL SECURITY` is dropped;
- a policy is dropped, or its `USING` or its `WITH CHECK` is opened to `true`, or its scope is swapped (`app.learner_id` for
  `app.guardian_id` and back), or its `TO` clause is lost, or `socratic_ai_tutor_app` joins it, or `FOR SELECT` becomes `FOR ALL`, or the guard
  against a setting that was reset (`NULLIF`) or the `missing_ok` of `current_setting` is taken out;
- a `GRANT` or `REVOKE` is dropped, a privilege of a grant is removed, a privilege it lacks is added (`INSERT`, `UPDATE`, `DELETE`,
  `TRUNCATE`, `REFERENCES`, `TRIGGER`), PUBLIC is added to it, or a column grant is made table-wide.

A mutant that no probe could notice is not generated: a policy whose `WITH CHECK` is its `USING` loses the `WITH CHECK` and nothing
changes (PostgreSQL then checks new rows with `USING`); an expression that is already `true` is not opened; `socratic_ai_tutor_app` joins a
policy it is already in only in name; the guard against a reset setting, and the `TO` clause, of the policies of `guardians` and
`learners` are redundant, because their sub-select reads `households` under that table's own policy, which has the guard and is for the
application's role alone (a role that the policy of `households` does not name sees no household through it, whoever else the policy
of `guardians` names). Each of these is stated where the rule is applied, so that a reader can disagree with it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MARKER = "-- Row-level security, 1"
MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "family" / "adapters" / "migrations" / "0001_family.sql"
EXTRA_PRIVILEGES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
SETTING = "NULLIF(current_setting('app.guardian_id', true), '')"


@dataclass(frozen=True)
class Mutant:
    kind: str  # the category: what was done to the statement
    subject: str  # which statement
    sql: str = ""  # the whole migration with the change

    @property
    def name(self) -> str:
        return f"{self.kind}: {self.subject}"


def balanced(text: str, opening: int) -> int:
    """The index just after the parenthesis that closes the one at `opening`."""
    depth = 0
    for index in range(opening, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if depth == 0:
            return index + 1
    raise ValueError("unbalanced parentheses")


def clause(statement: str, keyword: str) -> tuple[int, int] | None:
    """The span of `KEYWORD (...)` in a statement, or None."""
    found = re.search(keyword + r"\s*\(", statement)
    return None if found is None else (found.start(), balanced(statement, statement.index("(", found.start())))


def statements(text: str) -> list[str]:
    """The text cut after each `;` that ends a line (this part of the migration has no function bodies)."""
    return [part + "\n" for part in re.split(r"(?<=;)\n", text) if part.strip()]


def code_of(statement: str) -> str:
    return "\n".join(line for line in statement.splitlines() if not line.lstrip().startswith("--")).strip()


def generate(sql: str | None = None) -> list[Mutant]:
    """Every mutant of the migration's row-level-security part, in the order of the text."""
    text = MIGRATION.read_text(encoding="utf-8") if sql is None else sql
    head, _, tail = text.partition(MARKER)
    parts = statements(MARKER + tail)
    found: list[Mutant] = []

    for index, statement in enumerate(parts):
        code = code_of(statement)
        if not code:
            continue
        lead = statement[: statement.index(code)]  # the comment above it stays

        def mutated(kind: str, subject: str, replacement: str | None, index: int = index, lead: str = lead) -> None:
            pieces = list(parts)
            pieces[index] = "" if replacement is None else lead + replacement + "\n"
            found.append(Mutant(kind, subject, head + "".join(pieces)))

        alter = re.match(r"ALTER TABLE (\S+) (ENABLE|FORCE) ROW LEVEL SECURITY;", code)
        if alter:
            mutated(f"drop {alter[2]}", alter[1], None)
            continue
        policy = re.match(r"CREATE POLICY (\w+) ON (\S+)", code)
        if policy:
            _policy_mutants(code, f"{policy[1]} ON {policy[2]}", mutated)
            continue
        grant = re.match(r"(GRANT|REVOKE) (.*?) ON (.*?) (TO|FROM) ([^;]*);", code, re.S)
        if grant:
            _grant_mutants(code, " ".join(code.split())[:100], grant, mutated)
    return found


def _policy_mutants(code: str, subject: str, mutated) -> None:
    mutated("drop policy", subject, None)
    using, check = clause(code, "USING"), clause(code, "WITH CHECK")
    if using and code[using[0]:using[1]].replace(" ", "") != "USING(true)":
        mutated("open USING", subject, code[: using[0]] + "USING (true)" + code[using[1]:])
    if check and code[check[0]:check[1]].replace(" ", "") != "WITHCHECK(true)":
        mutated("open WITH CHECK", subject, code[: check[0]] + "WITH CHECK (true)" + code[check[1]:])
    if using and check and " ".join(code[using[0]:using[1]].split())[len("USING"):] != " ".join(code[check[0]:check[1]].split())[len("WITH CHECK"):]:
        mutated("no WITH CHECK", subject, code[: check[0]].rstrip() + code[check[1]:])
    if "app.learner_id" in code:
        mutated("learner scope for guardian scope", subject, code.replace("app.learner_id", "app.guardian_id"))
    if "app.guardian_id" in code:
        mutated("guardian scope for learner scope", subject, code.replace("app.guardian_id", "app.learner_id"))
    roles = re.search(r" TO ([a-z_]+(?:, [a-z_]+)*)", code)
    if roles:
        if "FROM family.households" not in code:  # the sub-select of the other two is made under the policy of `households`
            mutated("no TO clause", subject, code[: roles.start()] + code[roles.end():])
        if "socratic_ai_tutor_app" not in roles[1]:
            mutated("the application joins the policy", subject, code[: roles.start()] + f" TO socratic_ai_tutor_app, {roles[1]}" + code[roles.end():])
    if " FOR SELECT" in code:
        mutated("FOR SELECT becomes FOR ALL", subject, code.replace(" FOR SELECT", " FOR ALL", 1))
    if SETTING in code and "FROM family.households" not in code:
        mutated("no guard against a reset setting", subject, code.replace(SETTING, "current_setting('app.guardian_id', true)"))
    if ", true)" in code:
        mutated("no missing_ok", subject, code.replace(", true)", ")"))


def _grant_mutants(code: str, subject: str, grant: re.Match[str], mutated) -> None:
    mutated("drop statement", subject, None)
    verb, privileges, objects, _, roles = grant.groups()
    if verb != "GRANT":
        return
    if "(" in privileges:  # a column grant: made table-wide
        mutated("column grant made table-wide", subject, f"GRANT {privileges.split('(')[0].strip()} ON {objects} TO {roles};")
        return
    if privileges == "USAGE":
        return
    listed = [privilege.strip() for privilege in privileges.split(",")]
    if len(listed) > 1:
        for privilege in listed:
            rest = ", ".join(other for other in listed if other != privilege)
            mutated(f"remove {privilege}", subject, f"GRANT {rest} ON {objects} TO {roles};")
    for extra in EXTRA_PRIVILEGES:
        if extra not in listed:
            mutated(f"add {extra}", subject, f"GRANT {privileges}, {extra} ON {objects} TO {roles};")
    mutated("add PUBLIC", subject, f"GRANT {privileges} ON {objects} TO {roles}, PUBLIC;")


SPECIAL = ("add TRUNCATE", "add REFERENCES", "add TRIGGER", "add PUBLIC")  # privileges that no DML probe would show


def sample(mutants: list[Mutant]) -> list[Mutant]:
    """The first mutant of every kind (the removals of a privilege and the additions of one are a kind each, except `SPECIAL`): what
    runs by default, so that the generator and every kind of mutant stay exercised."""
    first: dict[str, Mutant] = {}
    for mutant in mutants:
        kind = mutant.kind if mutant.kind in SPECIAL or not mutant.kind.startswith(("remove ", "add ")) else mutant.kind.split()[0]
        first.setdefault(kind, mutant)
    return list(first.values())
