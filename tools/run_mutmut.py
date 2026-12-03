#!/usr/bin/env python3
"""Mutation score of a context's domain and application packages (constitution III), in a copy of the repository.

    python3 tools/run_mutmut.py voice
    python3 tools/run_mutmut.py family safety --max-children 2 --show

The constitution asks for a kill score of at least 90 % on `*/domain` and 80 % on application code. The run happens in a copy
(`src`, `tests`, `pyproject.toml`), so that several contexts can be measured at the same time and nothing is left in the
working tree. A mutant that times out counts as detected. The exit status is 1 when a layer is below its threshold. It needs
`mutmut` in the interpreter that runs it (or `--python`).

The copy is kept between runs, in `~/.cache/socratic_ai_tutor-mutmut/<contexts>` (or `--workdir`; `SOCRATIC_AI_TUTOR_MUTMUT_CACHE` moves
the cache): a run that was killed (a restart of the machine, a limit) RESUMES where it stopped, only the functions whose source
changed are mutated and tested again, and the survivors of earlier runs are tested again against the current tests (mutmut
remembers a result and does not do that by itself). `--fresh` starts over; `--ephemeral` uses a throwaway directory.

Standard library only.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import filecmp
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRUNE_DIRS = frozenset({"__pycache__", ".hypothesis", ".pytest_cache", "mutants", ".mutmut-cache"})  # never copied, never deleted
CACHE = Path(os.environ.get("SOCRATIC_AI_TUTOR_MUTMUT_CACHE") or Path.home() / ".cache" / "socratic_ai_tutor-mutmut")
RETEST_CHUNK = 40  # survivors named on one command line
RESULT = re.compile(r"^\s*(?P<name>\S+): (?P<state>[a-z][a-z ]*)$")
DETECTED = {"killed", "timeout"}


class WorkdirBusy(Exception):
    """Another run holds this working copy."""


@contextlib.contextmanager
def locked(workdir: Path) -> Iterator[None]:
    """Hold the working copy for this run: two runs in one copy would corrupt mutmut's records."""
    workdir.mkdir(parents=True, exist_ok=True)
    with open(workdir / ".run.lock", "w", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WorkdirBusy(str(workdir)) from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def workdir_for(contexts: Sequence[str], base: Path = CACHE) -> Path:
    """The stable working copy of a set of contexts: the same names (in any order) give the same directory."""
    return base / "+".join(sorted(re.sub(r"[^A-Za-z0-9_.-]", "_", c) for c in contexts))


def sync_tree(src: Path, dst: Path) -> None:
    """Make `dst` equal to `src` without touching what did not change. mutmut mutates a file again only when it is newer
    than its mutant, so an unchanged file keeps its time and a changed one gets the time of now (even when the source file is
    older than the copy it replaces, as a restored file is). Names in `PRUNE_DIRS` and compiled files are neither copied nor
    deleted."""
    wanted: set[Path] = set()
    for here, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in PRUNE_DIRS]
        for name in files:
            if name.endswith(".pyc"):
                continue
            source = Path(here, name)
            relative = source.relative_to(src)
            wanted.add(relative)
            target = dst / relative
            if not target.is_file() or not filecmp.cmp(source, target, shallow=False):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                os.utime(target, None)
    if not dst.is_dir():
        return
    for here, dirs, files in os.walk(dst, topdown=False):
        base = Path(here)
        if PRUNE_DIRS & set(base.relative_to(dst).parts):
            continue
        for name in files:
            if not name.endswith(".pyc") and (base / name).relative_to(dst) not in wanted:
                (base / name).unlink()
        if base != dst and not any(base.iterdir()):
            base.rmdir()


def refresh_data_files(work: Path) -> list[Path]:
    """mutmut copies a non-Python file of its source paths (a `.sql`, a catalog) into `mutants/` once and never again (`copy_src_dir` skips
    a target that exists), so a changed one stays stale there and the tests read the old file. Copy the changed ones over, drop the ones
    that left the source; returns what was copied. `.py` files are mutmut's own and are not touched."""
    refreshed: list[Path] = []
    copy = work / "mutants" / "src"
    if not copy.is_dir():
        return refreshed
    for here, _dirs, files in os.walk(copy):
        for name in files:
            if name.endswith((".py", ".pyc")):
                continue
            target = Path(here, name)
            source = work / "src" / target.relative_to(copy)
            if not source.is_file():
                target.unlink()
            elif not filecmp.cmp(source, target, shallow=False):
                shutil.copy2(source, target)
                refreshed.append(source.relative_to(work))
    return refreshed


def chunks(items: Sequence[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(items), size):
        yield list(items[start:start + size])


def stale_survivors(before: str, after: str) -> list[str]:
    """The mutants that survived in an earlier run and still do: mutmut did not test them again, so they are tested against
    the tests of now. A survivor of this very run, or one that changed state, is already current."""
    earlier = set(survivors(before))
    return [name for name in survivors(after) if name in earlier]


def mutmut_section(contexts: list[str], tests_root: Path) -> str:
    """The `[tool.mutmut]` table that mutates the contexts' domain and application packages and runs their tests."""
    only = [f"src/socratic_ai_tutor/{c}/{layer}/*" if c != "shared" else "src/socratic_ai_tutor/shared/*"  # the kernel has no layers
            for c in contexts for layer in (("domain", "application") if c != "shared" else ("",))]
    kinds = ("unit", "property", "contract", "integration")
    tests = [f"tests/{k}/{c}" for c in contexts for k in kinds if (tests_root / k / c).is_dir()]
    if not tests:
        raise ValueError(f"no tests found for {', '.join(contexts)} under tests/{{unit,property,contract,integration}}/<context>")
    quoted = lambda items: "[" + ", ".join(f'"{i}"' for i in items) + "]"  # noqa: E731
    return ("[tool.mutmut]\n"
            'source_paths = ["src/"]\n'
            f"only_mutate = {quoted(only)}\n"
            f"pytest_add_cli_args_test_selection = {quoted(tests)}\n")


def replace_section(pyproject: str, section: str) -> str:
    """`pyproject` with its `[tool.mutmut]` table (if any) replaced by `section`."""
    return re.sub(r"\n?\[tool\.mutmut\].*?(?=\n\[|\Z)", "", pyproject, flags=re.DOTALL).rstrip() + "\n\n" + section


def parse(results: str) -> dict[str, dict[str, int]]:
    """Counts per layer (`domain`, `application`, ...) of detected and total mutants from `mutmut results --all true`."""
    layers: dict[str, dict[str, int]] = defaultdict(lambda: {"detected": 0, "total": 0})
    for line in results.splitlines():
        found = RESULT.match(line)
        if not found:
            continue
        parts = found["name"].split(".")
        if len(parts) < 4 or parts[0] != "socratic_ai_tutor":
            continue
        layer = "domain" if parts[1] == "shared" else parts[2]  # the shared kernel is measured as a domain package
        layers[layer]["total"] += 1
        layers[layer]["detected"] += found["state"] in DETECTED
    return dict(layers)


def survivors(results: str) -> list[str]:
    return [m["name"] for m in map(RESULT.match, results.splitlines()) if m and m["state"] not in DETECTED | {"not checked"}]


def verdict(layers: dict[str, dict[str, int]], domain_min: float, application_min: float) -> tuple[bool, list[str]]:
    lines, ok = [], True
    for layer in sorted(layers):
        killed, total = layers[layer]["detected"], layers[layer]["total"]
        score = 100.0 * killed / total if total else 100.0
        need = {"domain": domain_min, "application": application_min}.get(layer)
        flag = "" if need is None else ("  ok" if score >= need else f"  BELOW {need:.0f} %")
        ok = ok and (need is None or score >= need)
        lines.append(f"{layer:12} {killed:5} of {total:5} detected  {score:5.1f} %{flag}")
    return ok, lines


def mutmut(python: str, work: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([python, "-m", "mutmut", *args], cwd=work, env=env, capture_output=True, text=True)


def measure(args: argparse.Namespace, python: str, work: Path, resumed: bool) -> int:
    for name in ("src", "tests"):
        sync_tree(args.root / name, work / name)
    refresh_data_files(work)
    pyproject = (args.root / "pyproject.toml").read_text(encoding="utf-8")
    try:
        section = mutmut_section(args.contexts, work / "tests")
    except ValueError as problem:
        print(f"ERROR {problem}")
        return 2
    (work / "pyproject.toml").write_text(replace_section(pyproject, section), encoding="utf-8")
    (work / "mutants" / "mutmut-stats.json").unlink(missing_ok=True)  # which tests reach which function: rebuilt, the tests may have changed
    env = dict(os.environ, HYPOTHESIS_PROFILE="mutants", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    children = str(args.max_children)
    before = mutmut(python, work, env, "results", "--all", "true").stdout if resumed else ""
    run = mutmut(python, work, env, "run", "--max-children", children)
    results = mutmut(python, work, env, "results", "--all", "true").stdout
    stale = stale_survivors(before, results)
    for names in chunks(stale, RETEST_CHUNK):
        mutmut(python, work, env, "run", "--max-children", children, *names)
    if stale:
        results = mutmut(python, work, env, "results", "--all", "true").stdout
    layers = parse(results)
    if not layers:
        hint = f" (a working copy that a kill left unreadable: try --fresh; it is {work})" if resumed else ""
        print("ERROR mutmut produced no results" + hint + ":\n" + (run.stdout + run.stderr)[-1500:])
        return 2
    ok, lines = verdict(layers, args.domain_min, args.application_min)
    print("\n".join(lines))
    if resumed and stale:
        print(f"  ({len(stale)} earlier survivors were tested again against the current tests)")
    if args.show:
        for name in survivors(results):
            shown = mutmut(python, work, env, "show", name).stdout
            changes = [l for l in shown.splitlines() if l[:1] in "+-" and not l.startswith(("---", "+++"))]
            print(f"  survived {name.split('.', 3)[-1][:60]}: " + " ⟶ ".join(c.strip()[:100] for c in changes))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("contexts", nargs="+", help="package names under src/socratic_ai_tutor, e.g. voice family")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--python", default=sys.executable, help="interpreter with mutmut, pytest and hypothesis")
    parser.add_argument("--max-children", type=int, default=2)
    parser.add_argument("--domain-min", type=float, default=90.0)
    parser.add_argument("--application-min", type=float, default=80.0)
    parser.add_argument("--show", action="store_true", help="print every surviving mutant's diff")
    parser.add_argument("--workdir", type=Path, help="the kept working copy (default: ~/.cache/socratic_ai_tutor-mutmut/<contexts>)")
    parser.add_argument("--fresh", action="store_true", help="delete the kept working copy first")
    parser.add_argument("--ephemeral", action="store_true", help="use a throwaway directory instead of a kept one")
    args = parser.parse_args(argv)
    python = os.path.abspath(args.python)
    if args.ephemeral:
        with tempfile.TemporaryDirectory(prefix="mutmut-") as tmp:
            return measure(args, python, Path(tmp), resumed=False)
    work = (args.workdir or workdir_for(args.contexts)).resolve()
    if args.fresh and work.exists():
        shutil.rmtree(work)
    try:
        with locked(work):
            return measure(args, python, work, resumed=(work / "mutants").is_dir())
    except WorkdirBusy:
        print(f"ERROR another run holds {work}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
