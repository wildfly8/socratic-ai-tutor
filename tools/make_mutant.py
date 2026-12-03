#!/usr/bin/env python3
"""Write a curated mutant of the Invariant Evidence Standard as a patch (constitution III; tools/run_mutants.py applies it).

    python3 tools/make_mutant.py VOX-I1/mu-2 src/socratic_ai_tutor/voice/application/runner.py \\
        --old-file /tmp/old.txt --new-file /tmp/new.txt

`--old` and `--new` take the text itself, `--old-file` and `--new-file` read it from a file (for several lines). The old
text must occur exactly once in the file: a mutant is one deliberate change. The patch goes to
`tests/mutants/<ID>/mu-<n>.patch` as a unified diff against the repository root; the command checks that it applies.

Standard library only.
"""
from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"^(?P<invariant>[A-Z]{3}-[IP]\d+)/mu-(?P<number>\d+)$")


def make(root: Path, name: str, file: str, old: str, new: str) -> Path:
    """Write `tests/mutants/<name>.patch` replacing `old` by `new` once in `file`; returns the patch's path."""
    if not NAME.fullmatch(name):
        raise ValueError("a mutant is named <invariant id>/mu-<n>, for example VOX-I1/mu-2")
    if old == new:
        raise ValueError("the mutant changes nothing")
    source = (root / file).read_text(encoding="utf-8")
    found = source.count(old)
    if found != 1:
        raise ValueError(f"the old text occurs {found} times in {file}; a mutant needs it exactly once")
    mutated = source.replace(old, new)
    diff = "".join(difflib.unified_diff(
        source.splitlines(True), mutated.splitlines(True), f"a/{file}", f"b/{file}", n=3))
    patch = root / "tests" / "mutants" / f"{name}.patch"
    patch.parent.mkdir(parents=True, exist_ok=True)
    patch.write_text(diff, encoding="utf-8")
    return patch


def applies(root: Path, patch: Path) -> bool:
    """Whether `git apply` accepts the patch on a copy of the file it changes."""
    with tempfile.TemporaryDirectory(prefix="mutant-check-") as tmp:
        for line in patch.read_text(encoding="utf-8").splitlines():
            if line.startswith("--- a/"):
                target = line[len("--- a/"):]
                (Path(tmp) / target).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / target).write_text((root / target).read_text(encoding="utf-8"), encoding="utf-8")
        return subprocess.run(["git", "apply", "--check", str(patch.resolve())], cwd=tmp, capture_output=True).returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", help="<invariant id>/mu-<n>")
    parser.add_argument("file", help="the source file, relative to the repository root")
    old = parser.add_mutually_exclusive_group(required=True)
    old.add_argument("--old")
    old.add_argument("--old-file", type=Path)
    new = parser.add_mutually_exclusive_group(required=True)
    new.add_argument("--new")
    new.add_argument("--new-file", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    old_text = args.old if args.old is not None else args.old_file.read_text(encoding="utf-8")
    new_text = args.new if args.new is not None else args.new_file.read_text(encoding="utf-8")
    try:
        patch = make(args.root, args.name, args.file, old_text, new_text)
    except ValueError as problem:
        print(f"ERROR {problem}")
        return 1
    if not applies(args.root, patch):
        print(f"ERROR {patch} does not apply")
        return 1
    print(patch.relative_to(args.root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
