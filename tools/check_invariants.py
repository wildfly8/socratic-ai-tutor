#!/usr/bin/env python3
"""Traceability gate of the Invariant Evidence Standard (constitution, principle III).

Artifact mode (the default) checks the specs:

* every invariant section of ``specs/*/invariants.md`` has every element of
  ``.specify/templates/invariant-template.md``: Kind, Enforced by, P, CTI, S, J, the proof obligations O1-O5, and the
  evidence (``pt-init``, ``pt-step``, ``pt-trace``, at least two curated mutants, unit, integration, golden, formal);
* a ``CTI: none`` entry has ``S: none`` and ``J: P``; any other entry has a strengthening and ``J: P ∧ ...``;
* invariant ids carry their context's code, are numbered without gaps, and agree with the registry of
  ``specs/README.md``, with the "Aggregates and invariants" table of their ``spec.md`` and with a task in ``tasks.md``;
* every invariant id, golden scenario id and decision label referenced anywhere in the specs exists, and decision labels
  are defined once;
* every golden scenario's hard assertions name existing invariants;
* every relation between two contexts appears in both specs.

Code mode (``--code``) also checks the tests: every invariant has tests marked
``@pytest.mark.invariant("<ID>", "<kind>")`` for the kinds pt-init, pt-step, pt-trace, unit and integration, and a patch
``tests/mutants/<ID>/mu-<n>.patch`` for every curated mutant its entry lists. ``--only VOX,TUT`` restricts that check to
the listed contexts' invariants, because code is built one context at a time.

Standard library only. Exit status 0 when everything holds, 1 otherwise.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_FIELDS = ("Kind", "Enforced by", "P", "CTI", "S", "J", "Proof", "Evidence")
REQUIRED_PROOF = ("Init (O1)", "Consecution (O2)", "Implication (O3)", "Rehydration and upcasting (O4, O5)")
REQUIRED_EVIDENCE = ("Property", "Mutants", "Unit", "Integration", "Golden", "Formal")
CODE_KINDS = ("pt-init", "pt-step", "pt-trace", "unit", "integration")

HEADER = re.compile(r"^### (?P<id>[A-Z]{3}-[IP]\d+) · (?P<title>\S.*?)\s*$")
TOP_FIELD = re.compile(r"^- \*\*(?P<name>[^*]+)\*\*:\s?(?P<rest>.*)$")
SUB_FIELD = re.compile(r"^  - \*(?P<name>[^*]+)\*:\s?(?P<rest>.*)$")
CODE_LINE = re.compile(r"\*\*Code\*\*:\s*([A-Z]{3})\b")
GOLDEN_REF = re.compile(r"\bGS-[A-Z]+-\d{2}\b")
MARKER = re.compile(r"""invariant\(\s*["'](?P<id>[A-Z]{3}-[IP]\d+)["']\s*,\s*["'](?P<kind>[a-z-]+)["']\s*\)""")
CONTEXT_REF = re.compile(r"`(\d{3}-[a-z0-9-]+)`")


@dataclass
class Invariant:
    id: str
    title: str
    context: str
    path: Path
    line: int
    fields: dict[str, str] = field(default_factory=dict)
    subs: dict[tuple[str, str], str] = field(default_factory=dict)

    def mutants(self) -> list[str]:
        found = re.findall(re.escape(self.id) + r"/mu-(\d+)", self.subs.get(("Evidence", "Mutants"), ""))
        return sorted(set(found), key=int)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)

    def error(self, where: Path | str, message: str) -> None:
        self.errors.append(f"{where}: {message}")


def contexts(root: Path) -> dict[str, tuple[str, Path]]:
    """Map each context directory name to (code, spec path)."""
    result: dict[str, tuple[str, Path]] = {}
    for spec in sorted((root / "specs").glob("[0-9][0-9][0-9]-*/spec.md")):
        match = CODE_LINE.search(spec.read_text(encoding="utf-8"))
        if match:
            result[spec.parent.name] = (match.group(1), spec)
    return result


def parse_invariants(path: Path, context: str) -> list[Invariant]:
    lines = path.read_text(encoding="utf-8").splitlines()
    found: list[Invariant] = []
    current: Invariant | None = None
    top: str | None = None
    sub: str | None = None
    for number, line in enumerate(lines, start=1):
        header = HEADER.match(line)
        if header:
            current = Invariant(header["id"], header["title"], context, path, number)
            found.append(current)
            top = sub = None
            continue
        if current is None:
            continue
        if line.startswith("## ") or line.startswith("### ") or line.strip() == "---":
            current = None
            continue
        top_match = TOP_FIELD.match(line)
        if top_match:
            top, sub = top_match["name"].strip(), None
            current.fields[top] = top_match["rest"].strip()
            continue
        sub_match = SUB_FIELD.match(line)
        if sub_match and top:
            sub = sub_match["name"].strip()
            current.subs[(top, sub)] = sub_match["rest"].strip()
            continue
        if line.startswith("  ") and top and line.strip():
            if sub:
                current.subs[(top, sub)] += " " + line.strip()
            else:
                current.fields[top] += " " + line.strip()
    return found


def check_entry(inv: Invariant, code: str, golden: set[str] | None, report: Report) -> None:
    where = f"{inv.path}:{inv.line} {inv.id}"
    if not inv.id.startswith(code + "-"):
        report.error(where, f"id does not carry the context code {code}")
    for name in REQUIRED_FIELDS:
        if not inv.fields.get(name, "").strip() and name not in ("Proof", "Evidence"):
            report.error(where, f"missing or empty **{name}**")
        if name in ("Proof", "Evidence") and name not in inv.fields:
            report.error(where, f"missing **{name}**")
    kind = inv.fields.get("Kind", "")
    expected = "aggregate" if "-I" in inv.id else "process"
    if kind and not kind.startswith(expected):
        report.error(where, f"**Kind** must start with '{expected}' for an id of this kind")
    cti = inv.fields.get("CTI", "").strip()
    strengthening = inv.fields.get("S", "").strip()
    j = inv.fields.get("J", "").strip()
    if cti.startswith("none"):
        if not cti.startswith("none:") or len(cti) < len("none: ") + 20:
            report.error(where, "**CTI** 'none' must say why P is inductive ('none: P is inductive because ...')")
        if strengthening != "none":
            report.error(where, "**CTI** is none, so **S** must be 'none'")
        if j != "P":
            report.error(where, "**CTI** is none, so **J** must be 'P'")
    elif cti:
        if strengthening.lower().startswith("none"):
            report.error(where, "a CTI is given, so **S** must strengthen P")
        if not j.startswith("P ∧"):
            report.error(where, "a CTI is given, so **J** must be 'P ∧ ...'")
    for name in REQUIRED_PROOF:
        if not inv.subs.get(("Proof", name), "").strip():
            report.error(where, f"proof obligation *{name}* missing or empty")
    for name in REQUIRED_EVIDENCE:
        if ("Evidence", name) not in inv.subs:
            report.error(where, f"evidence *{name}* missing")
    prop = inv.subs.get(("Evidence", "Property"), "")
    for kind_name in ("pt-init", "pt-step", "pt-trace"):
        if f"{inv.id}/{kind_name}" not in prop:
            report.error(where, f"*Property* does not name {inv.id}/{kind_name}")
    if len(inv.mutants()) < 2:
        report.error(where, "*Mutants* must name at least two curated mutants <ID>/mu-n")
    for name in ("Unit", "Integration"):
        text = inv.subs.get(("Evidence", name), "").strip()
        if not text or text.lower().startswith("n/a"):
            report.error(where, f"*{name}* evidence is required (not n/a)")
    if golden is not None:
        for ref in GOLDEN_REF.findall(inv.subs.get(("Evidence", "Golden"), "")):
            if ref not in golden:
                report.error(where, f"*Golden* names unknown scenario {ref}")


def check_numbering(invariants: list[Invariant], report: Report) -> None:
    by_prefix: dict[str, list[int]] = {}
    for inv in invariants:
        prefix, number = inv.id[:5], int(inv.id[5:])
        by_prefix.setdefault(prefix, []).append(number)
    for prefix, numbers in sorted(by_prefix.items()):
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            report.error(prefix, f"ids are not numbered 1..n without gaps or duplicates: {sorted(numbers)}")


def table_rows(text: str, heading: str) -> list[list[str]]:
    """Rows of the first table after a heading line that starts with ``heading``."""
    rows: list[list[str]] = []
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith(heading))
    except StopIteration:
        return rows
    in_table = False
    for line in lines[start + 1:]:
        if line.startswith("#"):
            break
        if line.startswith("|"):
            in_table = True
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            rows.append(cells)
        elif in_table and line.strip():
            break
    return rows[1:] if rows else rows  # drop the header row


def golden_catalog(root: Path, inv_ids: set[str], codes: set[str], report: Report) -> set[str] | None:
    catalogs = sorted((root / "specs").glob("*/golden-scenarios.md"))
    if not catalogs:
        return None
    ids: set[str] = set()
    inv_ref = re.compile(r"\b(?:%s)-[IP]\d+\b" % "|".join(sorted(codes))) if codes else None
    for catalog in catalogs:
        for line in catalog.read_text(encoding="utf-8").splitlines():
            if not line.startswith("| GS-"):
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            scenario = cells[0]
            if scenario in ids:
                report.error(catalog, f"golden scenario {scenario} defined twice")
            ids.add(scenario)
            if inv_ref and len(cells) >= 4:
                for ref in inv_ref.findall(cells[3]):
                    if ref not in inv_ids:
                        report.error(catalog, f"{scenario}'s hard assertions name unknown invariant {ref}")
    return ids


def scanned_files(root: Path) -> list[Path]:
    files = sorted((root / "specs").rglob("*.md"))
    for extra in ("docs", ):
        files += sorted((root / extra).rglob("*.md")) if (root / extra).exists() else []
    for single in (".specify/memory/constitution.md", "README.md", "AGENTS.md"):
        if (root / single).exists():
            files.append(root / single)
    return files


def check_references(root: Path, codes: set[str], inv_ids: set[str], golden: set[str] | None, report: Report) -> None:
    if not codes:
        return
    alternatives = "|".join(sorted(codes))
    inv_ref = re.compile(r"\b(?:%s)-[IP]\d+\b" % alternatives)
    decision_ref = re.compile(r"\b(?:%s)-D\d+\b" % alternatives)
    decision_def = re.compile(r"^\|\s*((?:%s)-D\d+)\s*\|" % alternatives)
    defined: dict[str, Path] = {}
    for spec_dir in sorted((root / "specs").glob("[0-9][0-9][0-9]-*")):
        for name in ("spec.md", "plan.md"):
            path = spec_dir / name
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                match = decision_def.match(line)
                if match:
                    label = match.group(1)
                    if label in defined:
                        report.error(path, f"decision {label} defined twice (also in {defined[label]})")
                    defined[label] = path
    for path in scanned_files(root):
        text = path.read_text(encoding="utf-8")
        for ref in sorted(set(inv_ref.findall(text))):
            if ref not in inv_ids:
                report.error(path, f"refers to unknown invariant {ref}")
        for ref in sorted(set(decision_ref.findall(text))):
            if ref not in defined:
                report.error(path, f"refers to undefined decision {ref}")
        if golden is not None:
            for ref in sorted(set(GOLDEN_REF.findall(text))):
                if ref not in golden:
                    report.error(path, f"refers to unknown golden scenario {ref}")


def check_registry(root: Path, invariants: list[Invariant], report: Report) -> None:
    readme = root / "specs" / "README.md"
    if not readme.exists():
        report.error(readme, "missing (the invariant registry lives there)")
        return
    rows = table_rows(readme.read_text(encoding="utf-8"), "## Invariant registry")
    registry: dict[str, tuple[str, str]] = {}
    for cells in rows:
        match = re.search(r"[A-Z]{3}-[IP]\d+", cells[0])
        if not match:
            continue
        if match.group(0) in registry:
            report.error(readme, f"registry lists {match.group(0)} twice")
        registry[match.group(0)] = (cells[1] if len(cells) > 1 else "", cells[2] if len(cells) > 2 else "")
    defined = {inv.id: inv for inv in invariants}
    for missing in sorted(set(defined) - set(registry)):
        report.error(readme, f"registry lacks {missing}")
    for extra in sorted(set(registry) - set(defined)):
        report.error(readme, f"registry lists {extra}, which no invariants.md defines")
    for inv_id, (context, kind) in sorted(registry.items()):
        if inv_id in defined:
            if defined[inv_id].context not in context:
                report.error(readme, f"registry gives {inv_id} the context '{context}', it is defined in {defined[inv_id].context}")
            expected = "aggregate" if "-I" in inv_id else "process"
            if kind != expected:
                report.error(readme, f"registry gives {inv_id} the kind '{kind}', expected '{expected}'")


def check_context_tables(root: Path, ctx_map: dict[str, tuple[str, Path]], invariants: list[Invariant], report: Report) -> None:
    for context, (_, spec) in sorted(ctx_map.items()):
        mine = {inv.id for inv in invariants if inv.context == context}
        rows = table_rows(spec.read_text(encoding="utf-8"), "### Aggregates and invariants")
        listed = set()
        for cells in rows:
            for cell in cells[:2]:
                match = re.fullmatch(r"[A-Z]{3}-[IP]\d+", cell)
                if match:
                    listed.add(match.group(0))
        for missing in sorted(mine - listed):
            report.error(spec, f"'Aggregates and invariants' lacks {missing}")
        for extra in sorted(listed - mine):
            report.error(spec, f"'Aggregates and invariants' lists {extra}, which {context}/invariants.md does not define")
        tasks = spec.parent / "tasks.md"
        if mine and not tasks.exists():
            report.error(tasks, "missing")
            continue
        if mine:
            task_text = task_blocks(tasks.read_text(encoding="utf-8"))
            for inv_id in sorted(mine):
                if not re.search(r"\b%s\b" % re.escape(inv_id), task_text):
                    report.error(tasks, f"no task names {inv_id} (its evidence must be a task)")


def task_blocks(text: str) -> str:
    """The text of the task items (a ``- [ ]`` or ``- [x]`` line and its indented continuation lines)."""
    keep: list[str] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"^- \[[ xX]\] ", line):
            inside = True
            keep.append(line)
        elif inside and line.startswith("  ") and line.strip():
            keep.append(line)
        else:
            inside = False
    return "\n".join(keep)


def check_relations(ctx_map: dict[str, tuple[str, Path]], report: Report) -> None:
    referenced: dict[str, set[str]] = {}
    for context, (_, spec) in ctx_map.items():
        rows = table_rows(spec.read_text(encoding="utf-8"), "## 2. Relations")
        referenced[context] = {ref for cells in rows for ref in CONTEXT_REF.findall(cells[0])} - {context}
    for context, others in sorted(referenced.items()):
        for other in sorted(others):
            if other not in referenced:
                report.error(ctx_map[context][1], f"relation to unknown context {other}")
            elif context not in referenced[other]:
                report.error(ctx_map[other][1], f"lacks the mirror row of {context}'s relation to {other}")


def patch_problem(root: Path, patch: Path) -> str | None:
    """Why `patch` cannot be applied to the sources under `root` (the command `tools/run_mutants.py` uses), or None when it can. A
    patch is made against the source of its day: a later edit of its file leaves a mutant BROKEN. Without `git` nothing is checked."""
    if shutil.which("git") is None:
        return None
    result = subprocess.run(["git", "apply", "--check", "--whitespace=nowarn", str(patch.resolve())], cwd=root,
                            capture_output=True, text=True)
    if result.returncode == 0:
        return None
    return (result.stderr.strip().splitlines() or ["git apply refused it"])[-1][:160]


def check_code(root: Path, invariants: list[Invariant], report: Report, only: frozenset[str] | None = None) -> None:
    tests = root / "tests"
    if not tests.is_dir():
        report.error(tests, "code mode needs the tests directory")
        return
    marked: dict[str, set[str]] = {}
    for path in tests.rglob("*.py"):
        for match in MARKER.finditer(path.read_text(encoding="utf-8")):
            marked.setdefault(match["id"], set()).add(match["kind"])
    for inv in invariants:
        if only is not None and inv.id[:3] not in only:
            continue
        kinds = marked.get(inv.id, set())
        for kind in CODE_KINDS:
            if kind not in kinds:
                report.error(inv.id, f"no test marked invariant('{inv.id}', '{kind}')")
        for number in inv.mutants():
            patch = tests / "mutants" / inv.id / f"mu-{number}.patch"
            if not patch.exists():
                report.error(inv.id, f"curated mutant patch missing: {patch.relative_to(root)}")
            elif (why := patch_problem(root, patch)) is not None:
                report.error(inv.id, f"curated mutant patch does not apply: {patch.relative_to(root)}: {why}")


def run(root: Path, code_mode: bool = False, only: frozenset[str] | None = None
        ) -> tuple[Report, list[Invariant], dict[str, tuple[str, Path]]]:
    report = Report()
    ctx_map = contexts(root)
    if not ctx_map:
        report.error(root / "specs", "no context specs with a **Code** line found")
        return report, [], ctx_map
    invariants: list[Invariant] = []
    for context, (code, spec) in sorted(ctx_map.items()):
        path = spec.parent / "invariants.md"
        if path.exists():
            invariants.extend(parse_invariants(path, context))
    seen: dict[str, Invariant] = {}
    for inv in invariants:
        if inv.id in seen:
            report.error(f"{inv.path}:{inv.line}", f"{inv.id} defined twice (also {seen[inv.id].path}:{seen[inv.id].line})")
        seen[inv.id] = inv
    codes = {code for code, _ in ctx_map.values()}
    inv_ids = set(seen)
    golden = golden_catalog(root, inv_ids, codes, report)
    for inv in invariants:
        check_entry(inv, ctx_map[inv.context][0], golden, report)
    check_numbering(invariants, report)
    check_registry(root, invariants, report)
    check_context_tables(root, ctx_map, invariants, report)
    check_references(root, codes, inv_ids, golden, report)
    check_relations(ctx_map, report)
    if code_mode:
        check_code(root, invariants, report, only)
    return report, invariants, ctx_map


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="repository root (default: the parent of tools/)")
    parser.add_argument("--code", action="store_true", help="also check test markers and curated-mutant patches")
    parser.add_argument("--list", action="store_true", help="list the invariants found")
    parser.add_argument("--only", default="", metavar="CODES",
                        help="with --code: check only these contexts' invariants, e.g. VOX or VOX,TUT")
    args = parser.parse_args(argv)
    only = frozenset(code.strip() for code in args.only.split(",") if code.strip()) or None
    if only is not None and not args.code:
        parser.error("--only needs --code")
    report, invariants, ctx_map = run(args.root, args.code, only)
    if args.list:
        for inv in invariants:
            print(f"{inv.id:8} {inv.context:22} {inv.title}  (mutants: {len(inv.mutants())})")
    if report.errors:
        for error in report.errors:
            print(f"ERROR {error}")
        print(f"\n{len(report.errors)} problem(s) found.")
        return 1
    aggregates = sum(1 for inv in invariants if "-I" in inv.id)
    mutants = sum(len(inv.mutants()) for inv in invariants)
    print(f"OK: {len(invariants)} invariants ({aggregates} aggregate, {len(invariants) - aggregates} process) in "
          f"{len(ctx_map)} contexts; every proof element, property kind, curated mutant set ({mutants} mutants), "
          f"unit and integration evidence, registry row, context table row and task present; references, golden "
          f"scenarios, decision labels and mirrored relations consistent" + ("; test markers and patches present." if args.code else "."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
