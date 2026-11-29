#!/usr/bin/env python3
"""Run the curated mutants of the Invariant Evidence Standard (constitution, principle III).

Every `tests/mutants/<ID>/mu-<n>.patch` is applied to a throwaway copy of the repository and the tests marked as
evidence for `<ID>` (`pytest --invariant <ID>`, see `tests/conftest.py`) are run against it. A mutant is KILLED when those
tests fail, SURVIVED when they pass (the evidence is too weak: the build fails), and BROKEN when the patch does not apply
or the tests cannot run (a defect of the mutant). The unmodified copy must pass first.

    python3 tools/run_mutants.py                 # every mutant
    python3 tools/run_mutants.py --only VOX-I1   # one invariant's mutants (repeatable)

Standard library only; it runs pytest with the interpreter that runs it (or `--python`).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATCH_NAME = re.compile(r"mu-(\d+)\.patch$")
COPIED = ("src", "tests", "pyproject.toml")
IGNORED = shutil.ignore_patterns("__pycache__", ".hypothesis", ".pytest_cache", "*.pyc", "mutants")


@dataclass(frozen=True)
class Outcome:
    mutant: str
    verdict: str  # KILLED, SURVIVED or BROKEN
    detail: str = ""


def discover(root: Path, only: set[str] | None = None) -> list[tuple[str, Path]]:
    """Every (mutant name, patch) under `tests/mutants`, in a stable order."""
    found = []
    base = root / "tests" / "mutants"
    for patch in sorted(base.glob("*/mu-*.patch"), key=lambda p: (p.parent.name, int(PATCH_NAME.search(p.name)[1]))):
        invariant = patch.parent.name
        if only is None or invariant in only:
            found.append((f"{invariant}/{patch.stem}", patch))
    return found


def classify(returncode: int) -> str:
    """pytest exits 1 when tests fail (the mutant is caught), 0 when they all pass; anything else is a broken run."""
    return {1: "KILLED", 0: "SURVIVED"}.get(returncode, "BROKEN")


def evidence_files(root: Path, invariant: str) -> list[str]:
    """The test modules (relative paths) that carry the marker of `invariant`. Only these are collected for its mutants: a module
    that does not collect in another context (a half-written build) must not stop every baseline."""
    marker = re.compile(r"invariant\(\s*[\"']" + re.escape(invariant) + r"[\"']")
    return [path.relative_to(root).as_posix() for path in sorted((root / "tests").rglob("test_*.py"))
            if marker.search(path.read_text(encoding="utf-8", errors="ignore"))]


def pytest_run(workdir: Path, invariant: str, python: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, HYPOTHESIS_PROFILE="mutants", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--invariant", invariant,
         *(evidence_files(workdir, invariant) or ["tests"])],
        cwd=workdir, env=env, capture_output=True, text=True, timeout=600,
    )


def copy_project(root: Path, destination: Path) -> None:
    for name in COPIED:
        source = root / name
        if source.is_dir():
            shutil.copytree(source, destination / name, ignore=IGNORED)
        elif source.exists():
            shutil.copy2(source, destination / name)


def run_mutant(root: Path, name: str, patch: Path, python: str) -> Outcome:
    invariant = name.split("/")[0]
    with tempfile.TemporaryDirectory(prefix="mutant-") as tmp:
        workdir = Path(tmp)
        copy_project(root, workdir)
        applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch.resolve())], cwd=workdir,
                                 capture_output=True, text=True)
        if applied.returncode != 0:
            return Outcome(name, "BROKEN", "the patch does not apply: " + applied.stderr.strip().splitlines()[-1])
        result = pytest_run(workdir, invariant, python)
        verdict = classify(result.returncode)
        tail = (result.stdout.strip().splitlines() or [""])[-1]
        return Outcome(name, verdict, tail if verdict != "KILLED" else _first_failure(result.stdout))


def _first_failure(output: str) -> str:
    for line in output.splitlines():
        if line.startswith("FAILED") or line.startswith("ERROR"):
            return line.split(" - ")[0].replace("FAILED ", "")
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--only", action="append", default=[], metavar="ID", help="an invariant id, e.g. VOX-I1")
    parser.add_argument("--python", default=sys.executable, help="interpreter with the project's dev dependencies")
    args = parser.parse_args(argv)
    args.python = os.path.abspath(args.python)  # not resolved: a virtual environment's interpreter is a link

    mutants = discover(args.root, set(args.only) or None)
    if not mutants:
        print("no mutant patches found")
        return 1
    for invariant in sorted({name.split("/")[0] for name, _ in mutants}):  # the evidence must pass before it is trusted
        with tempfile.TemporaryDirectory(prefix="baseline-") as tmp:
            copy_project(args.root, Path(tmp))
            baseline = pytest_run(Path(tmp), invariant, args.python)
            if baseline.returncode != 0:
                print(f"the unmodified tests of {invariant} do not pass:\n{baseline.stdout[-1500:]}")
                return 2
    outcomes = []
    for name, patch in mutants:
        outcome = run_mutant(args.root, name, patch, args.python)
        outcomes.append(outcome)
        print(f"{outcome.verdict:9} {outcome.mutant:14} {outcome.detail}")
    killed = sum(o.verdict == "KILLED" for o in outcomes)
    print(f"\n{killed}/{len(outcomes)} mutants killed")
    return 0 if killed == len(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
