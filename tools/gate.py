#!/usr/bin/env python3
"""The change gate (constitution, Quality Gates; specs/009-platform T003, FR-PLT-2, PLT-D3): what every change passes before it is pushed,
in the order CI runs it, from one command.

    python3 tools/gate.py                          # every step, for the contexts changed since the upstream branch
    python3 tools/gate.py --base origin/main       # changed since the merge base with this commit
    python3 tools/gate.py --only ruff,mypy         # some steps (--list shows them)
    python3 tools/gate.py --all-contexts           # the curated mutants of every context
    python3 tools/gate.py --mutation               # also mutmut on the changed contexts (slow; the nightly runs it on all of them)
    python3 tools/gate.py --print-baseline         # the lint debt as it stands now, as the TOML for pyproject.toml
    python3 tools/gate.py --check-verdict FILE --digest sha256:...    # the release gate's check (fails closed; see check_verdict)

The steps, in order: `ruff`; `mypy` (strict on the domain, application and contracts packages, the shared kernel and the platform:
pyproject.toml); `hangul` (the English-only ratchet, below); `imports` (import-linter: `.importlinter`); `invariants`
(`tools/check_invariants.py`, artifact and code modes);
`tools` (the tools' own tests); `web` (the web client: `npm run check`, which is `tsc`, vitest and the licence walk, then
`npm run build`, when `web/**` or `tests/e2e/**` changed or git cannot say);
`tests` (pytest, Hypothesis CI profile, integration tests against a real PostgreSQL: a run that skipped them for want of
PostgreSQL fails, `--allow-skips` lets a local run go on; so does a run of a change under `web/` whose browser tests
(`tests/e2e`) skipped for want of node, `web/node_modules`, Playwright or Chromium, and a run whose golden scenarios skipped for want of a
harness; the golden scenarios T0 and T1 are played on the real adapter of `001` through `GOLDEN_ENV`, as they are in the workflows);
`mutants` (`tools/run_mutants.py` on the invariants of the
changed contexts: every curated mutant must be killed); `mutation` (`tools/run_mutmut.py` on the changed contexts, with --mutation).

Lint debt. Ruff and mypy were not run on the contexts written before the gate existed, so their findings are recorded per directory in
`[tool.socratic_ai_tutor.gate]` of pyproject.toml: the `strict` paths may have none, any other directory may not have more than it has
recorded, and a directory that has fewer is reported so the record can come down. A new directory has a record of zero.

English only (PLT-D37, FR-PLT-22). The `hangul` step counts the Hangul characters of the text files under `src/`, `web/src`, `tests/` and
`specs/` per directory, the way the lint debt is counted, against `[tool.socratic_ai_tutor.gate.hangul]`: a directory may not have more
than it records, a path in that table's `strict` list may have none, and a record only goes down (the step says when one can come down and
when a directory at zero can join the strict list). `docs/`, which keeps the earlier product's proposal, is counted and reported, not held.

A change to the shared kernel, the tools, the test support, the import contracts or pyproject.toml touches every context: the curated
mutants of all of them run. When git cannot say what changed (no repository, no upstream), every context counts as changed: never less.
Mutation is narrower (hours, not minutes): mutmut runs on each package whose own code or tests changed, the shared kernel included, one
run per package; the nightly run measures them all.

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# package under src/socratic_ai_tutor -> (the code that prefixes the context's invariants, the context's spec directory)
CONTEXTS: Mapping[str, tuple[str, str]] = {
    "tutoring": ("TUT", "001-tutoring"),
    "progress": ("LRN", "002-learner-progress"),
    "curriculum": ("CUR", "003-curriculum"),
    "family": ("FAM", "004-family"),
    "safety": ("SAF", "005-safety"),
    "voice": ("VOX", "006-voice"),
    "evaluation": ("EVL", "007-evaluation"),
    "outcomes": ("OUT", "008-outcomes"),
    "platform": ("PLT", "009-platform"),
    "vision": ("VIS", "010-vision"),
}
# what, when it changes, touches every context
EVERYTHING = (
    "src/socratic_ai_tutor/shared/", "pyproject.toml", "uv.lock", ".importlinter", "tests/conftest.py", "tests/pg.py", "tests/support.py",
    "tests/architecture/", "tools/",
)
SHARED = "shared"  # the kernel `src/socratic_ai_tutor/shared`: mutation is measured on it as on a domain package
MUTMUT_TESTS = ("unit", "property", "contract", "integration")  # the test directories `tools/run_mutmut.py` runs per package
STEPS = ("ruff", "mypy", "hangul", "imports", "invariants", "tools", "web", "tests", "mutants", "mutation")
DEFAULT_STEPS = STEPS[:-1]  # `mutation` only when asked for
POSTGRES_SKIP = re.compile(
    r"SKIPPED \[(\d+)\][^\n]*(?:PostgreSQL 16 is not installed|asyncpg is not installed|initdb failed|pg_ctl start failed)"
)  # every skip of `tests/pg.py`: a server that could not be started is as good as no server
BROWSER_SKIP = re.compile(
    r"SKIPPED \[(\d+)\][^\n]*tests[/\\]e2e[^\n]*(?:node is not installed|web/node_modules is missing|Playwright library cannot be required"
    r"|Chromium cannot be started)"
)  # the browser tests of the web client's pages: tests that a missing Playwright or Chromium skips silently (009 T091)
GOLDEN_SKIP = re.compile(r"SKIPPED \[(\d+)\][^\n]*tests[/\\]golden[^\n]*no TutoringHarness is wired")
# the golden scenarios T0 and T1 that `tests/golden/conftest.py` skips when `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names nothing (007 T091):
# the gate sets it, so a skip means the setting was lost, and a gate that passes without playing them has not checked them
WEB_PREFIXES = ("web/", "tests/e2e/")  # a change here is a change of the web client (tsc, vitest, licences, build, browser tests)
HANGUL_RANGES = (
    (0x1100, 0x11FF), (0x3130, 0x318F), (0x3200, 0x321E), (0x3260, 0x327E),
    (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF), (0xFFA0, 0xFFDC),
)  # Jamo, Compatibility Jamo, the enclosed letters, Jamo Extended-A, Syllables, Jamo Extended-B, Halfwidth Jamo: the blocks of
# `shared/lexicon.py` (which is rebuilt without them, 009 T112) and the enclosed letters that NFKC turns into jamo; the gate keeps its own
# copy because it is standard library only
HANGUL = re.compile("[" + "".join(f"{chr(first)}-{chr(last)}" for first, last in HANGUL_RANGES) + "]")
HANGUL_HELD = ("src", "web/src", "tests", "specs")  # the directories held to a record (PLT-D37, FR-PLT-22)
HANGUL_REPORTED = ("docs",)  # counted and reported, never failed: `docs/` keeps the earlier product's proposal as history
GENERATED = frozenset(  # directories that tools write, not text of ours
    {"__pycache__", "node_modules", ".venv", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".hypothesis", "dist"}
)
GOLDEN_ENV: Mapping[str, str] = {
    "SOCRATIC_AI_TUTOR_GOLDEN_HARNESS": "socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness",
}  # the adapters the golden scenarios T0 and T1 are played on (007 T091); without them the runner plays the reference tutor only
MYPY_DONE = re.compile(r"^(?:Success: no issues found|Found \d+ errors? in)", re.MULTILINE)
MYPY_ERROR = re.compile(r"^(?P<file>[^:\n]+\.pyi?):\d+(?::\d+)?: error: ", re.MULTILINE)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
VERDICT_FORMAT = "socratic_ai_tutor.release-verdict/1"
VERDICT_FLAGS = ("hard_assertions_passed", "rubric_floors_met", "safety_review_signed", "capability_validation_current")


# --- what changed ------------------------------------------------------------------------------------------------------------------


def changed_contexts(files: Iterable[str]) -> set[str] | None:
    """The contexts a change touches (package names), or None when it touches all of them."""
    by_spec = {spec: name for name, (_code, spec) in CONTEXTS.items()}
    by_code = {code: name for name, (code, _spec) in CONTEXTS.items()}
    found: set[str] = set()
    for file in files:
        if file.startswith(EVERYTHING):
            return None
        parts = Path(file).parts
        if parts[:2] == ("tests", "golden"):  # the scenarios, their runner and their harness contract belong to the evaluation
            found.add("evaluation")
            continue
        if file.startswith("src/socratic_ai_tutor/") and len(parts) > 2 and parts[2] in CONTEXTS:
            found.add(parts[2])
        elif parts[0] == "tests" and len(parts) > 2 and parts[1] == "mutants":
            code = parts[2].split("-")[0]
            if code in by_code:
                found.add(by_code[code])
        elif parts[0] == "tests" and len(parts) > 2 and parts[2] in CONTEXTS:  # tests/<kind>/<context>/ and tests/fixtures/<context>/
            found.add(parts[2])
        elif parts[0] == "specs" and len(parts) > 1 and parts[1] in by_spec:
            found.add(by_spec[parts[1]])
    return found


def web_changed(files: Iterable[str] | None) -> bool:
    """Whether a change touches the web client (`web/`, the browser tests): unknown counts as yes, never less."""
    return files is None or any(file.startswith(WEB_PREFIXES) for file in files)


def mutation_targets(files: Iterable[str]) -> set[str]:
    """The packages whose own code or tests a change touches, which are the ones whose mutation score the change can move: a context
    (`src/socratic_ai_tutor/<context>/`, `tests/{unit,property,contract,integration}/<context>/`) or the shared kernel (`shared`). A
    change to what every context uses (`tools/`, `pyproject.toml`, the test support) names nobody here: the nightly run measures them
    all."""
    found: set[str] = set()
    for file in files:
        parts = Path(file).parts
        in_source = parts[:2] == ("src", "socratic_ai_tutor")
        in_tests = len(parts) > 1 and parts[0] == "tests" and parts[1] in MUTMUT_TESTS
        if len(parts) > 3 and (in_source or in_tests) and parts[2] in (*CONTEXTS, SHARED):
            found.add(parts[2])
    return found


def invariants_of(contexts: Iterable[str], root: Path = ROOT) -> list[str]:
    """The invariant ids that have curated mutants (`tests/mutants/<ID>/`) in these contexts."""
    codes = {CONTEXTS[name][0] for name in contexts}
    base = root / "tests" / "mutants"
    return sorted(d.name for d in base.iterdir() if d.is_dir() and d.name.split("-")[0] in codes) if base.is_dir() else []


def built(contexts: Iterable[str], root: Path = ROOT) -> list[str]:
    """Of these packages, the ones mutation is measured on: a context that has a domain package, and the shared kernel."""
    return sorted(
        name for name in contexts
        if (root / "src" / "socratic_ai_tutor" / name / ("" if name == SHARED else "domain")).is_dir()
    )


def profile_registered(name: str, conftest: Path = ROOT / "tests" / "conftest.py") -> bool:
    """Whether `tests/conftest.py` registers the Hypothesis profile `name` (an unregistered one makes pytest stop at start-up)."""
    text = conftest.read_text(encoding="utf-8") if conftest.exists() else ""
    return re.search(r"register_profile\(\s*[\"']" + re.escape(name) + r"[\"']", text) is not None


def git(args: Sequence[str], root: Path = ROOT) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def changed_files(base: str | None, root: Path = ROOT) -> list[str] | None:
    """The files that differ from the merge base with `base` (default: the upstream branch, else origin/main), in the working tree, and the
    untracked ones. None when git cannot say."""
    candidates = [base] if base else ["@{upstream}", "origin/main"]
    for candidate in candidates:
        point = git(["merge-base", candidate, "HEAD"], root)
        if point is None:
            continue
        diff = git(["diff", "--name-only", point.strip()], root)
        untracked = git(["ls-files", "--others", "--exclude-standard"], root)
        if diff is not None and untracked is not None:
            return sorted({*diff.split("\n"), *untracked.split("\n")} - {""})
    return None


# --- lint, with debt recorded ------------------------------------------------------------------------------------------------------


def group_of(file: str) -> str:
    """The directory a finding is counted under: the first three components of its folder (`src/socratic_ai_tutor/family`,
    `tests/unit/family`)."""
    return "/".join(Path(file).parent.parts[:3]) or "."


def ruff_counts(output: str, root: Path = ROOT) -> Counter[str]:
    """Findings per file from `ruff check --output-format json`."""
    counts: Counter[str] = Counter()
    for finding in json.loads(output or "[]"):
        counts[os.path.relpath(finding["filename"], root)] += 1
    return counts


def mypy_counts(output: str) -> Counter[str]:
    return Counter(match["file"] for match in MYPY_ERROR.finditer(output))


def ratchet(found: Mapping[str, int], strict: Sequence[str], baseline: Mapping[str, int]) -> tuple[list[str], list[str]]:
    """(failures, notes) for findings per file: any in a strict path fails; elsewhere a directory fails when it has more than its
    record, and a note says when it has fewer."""
    failures: list[str] = []
    notes: list[str] = []
    grouped: Counter[str] = Counter()
    for file, count in sorted(found.items()):
        if any(file == prefix or file.startswith(prefix.rstrip("/") + "/") for prefix in strict):
            failures.append(f"{file}: {count} finding(s) in a strict path")
        else:
            grouped[group_of(file)] += count
    for group in sorted(set(grouped) | set(baseline)):
        have, allowed = grouped.get(group, 0), baseline.get(group, 0)
        if have > allowed:
            failures.append(f"{group}: {have} finding(s), the record allows {allowed}")
        elif have < allowed:
            notes.append(f"{group}: {have} finding(s), the record says {allowed}; lower it in pyproject.toml")
    return failures, notes


def gate_config(pyproject: Path = ROOT / "pyproject.toml") -> dict[str, object]:
    return tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("socratic_ai_tutor", {}).get("gate", {})


def under(file: str, paths: Sequence[str]) -> bool:
    """Whether `file` is one of `paths` or lies below one of them."""
    return any(file == path or file.startswith(path.rstrip("/") + "/") for path in paths)


def baseline_toml(
    ruff: Mapping[str, int],
    mypy: Mapping[str, int],
    strict: Sequence[str],
    hangul: Mapping[str, int] | None = None,
    hangul_strict: Sequence[str] = (),
) -> str:
    """The `[tool.socratic_ai_tutor.gate]` tables for the lint debt that is not in a strict path and, when `hangul` (the characters per
    file) is given, for the Hangul that is not in a strict path of the `hangul` table."""

    def table(name: str, found: Mapping[str, int]) -> str:
        grouped: Counter[str] = Counter()
        for file, count in found.items():
            if not any(file == p or file.startswith(p.rstrip("/") + "/") for p in strict):
                grouped[group_of(file)] += count
        rows = "".join(f'"{group}" = {count}\n' for group, count in sorted(grouped.items()))
        return f"[tool.socratic_ai_tutor.gate.{name}]\n{rows}"

    text = table("ruff", ruff) + "\n" + table("mypy", mypy)
    if hangul is None:
        return text
    grouped: Counter[str] = Counter()
    for file, count in hangul.items():
        if not under(file, hangul_strict):
            grouped[group_of(file)] += count
    listed = "strict = [" + ", ".join(f'"{path}"' for path in hangul_strict) + "]\n" if hangul_strict else ""
    rows = "".join(f'"{group}" = {count}\n' for group, count in sorted(grouped.items()))
    return f"{text}\n[tool.socratic_ai_tutor.gate.hangul]\n{listed}{rows}"


# --- the English-only ratchet ------------------------------------------------------------------------------------------------------


def hangul_counts(directories: Iterable[str], root: Path = ROOT) -> Counter[str]:
    """Hangul characters per file, by path from `root`, in the text files under these directories: a file with a NUL byte is binary and
    is not read for text; generated directories (`GENERATED`) are not walked. A file that cannot be read raises `OSError`: a count
    that skipped it would be less than the truth."""
    counts: Counter[str] = Counter()
    for name in directories:
        for current, subdirectories, files in os.walk(root / name):
            subdirectories[:] = sorted(d for d in subdirectories if d not in GENERATED)
            for file in sorted(files):
                path = Path(current) / file
                if not path.is_file():  # a dangling link holds no text
                    continue
                data = path.read_bytes()
                if b"\0" in data[:8192]:
                    continue
                found = len(HANGUL.findall(data.decode("utf-8", errors="replace")))
                if found:
                    counts[path.relative_to(root).as_posix()] = found
    return counts


def hangul_ratchet(found: Mapping[str, int], strict: Sequence[str], record: Mapping[str, int]) -> tuple[list[str], list[str]]:
    """(failures, notes) for Hangul characters per file, as `ratchet` does it for lint findings (PLT-D22, PLT-D37): any in a strict path
    fails; elsewhere a directory fails when it has more than its record, and a note says when it has fewer (the record can come down) or
    none (the record goes and the directory joins the strict list)."""
    failures: list[str] = []
    notes: list[str] = []
    grouped: Counter[str] = Counter()
    for file, count in sorted(found.items()):
        if under(file, strict):
            failures.append(f"{file}: {count} Hangul character(s) in a strict path")
        else:
            grouped[group_of(file)] += count
    for group in sorted(set(grouped) | set(record)):
        have, allowed = grouped.get(group, 0), record.get(group, 0)
        if have > allowed:
            failures.append(f"{group}: {have} Hangul character(s), the record allows {allowed}")
        elif have == 0 and allowed:
            notes.append(f"{group}: no Hangul left, the record says {allowed}; delete it and add the directory to the strict list")
        elif have < allowed:
            notes.append(f"{group}: {have} Hangul character(s), the record says {allowed}; lower it in pyproject.toml")
    return failures, notes


# --- the release gate's check ------------------------------------------------------------------------------------------------------


def check_verdict(text: str, digest: str, *, accept_unsigned: bool = False) -> list[str]:
    """What is wrong with a release verdict for the build `digest` (EVL-P1, constitution Quality Gates: release gate); empty when it
    passes. The format is provisional (PLT-Q6: 007-evaluation owns it): a JSON object with `format`, `digest`, `outcome` ("Pass"), the four
    flags of `VERDICT_FLAGS` and a `signature`. The signature scheme is not defined yet, so a signed verdict cannot be verified here: the
    check fails closed unless the owner says `accept_unsigned` (an owner-only decision)."""
    if not DIGEST.fullmatch(digest):
        return ["the digest is not sha256:<64 hex digits>"]
    try:
        verdict = json.loads(text)
    except ValueError:
        return ["the verdict is not JSON"]
    if not isinstance(verdict, dict):
        return ["the verdict is not a JSON object"]
    problems: list[str] = []
    if verdict.get("format") != VERDICT_FORMAT:
        problems.append(f"the verdict's format is not {VERDICT_FORMAT}")
    if verdict.get("digest") != digest:
        problems.append("the verdict is for another build")
    if verdict.get("outcome") != "Pass":
        problems.append("the outcome is not Pass")
    problems.extend(f"{flag} is not true" for flag in VERDICT_FLAGS if verdict.get(flag) is not True)
    if not accept_unsigned:
        problems.append("the signature cannot be verified: its scheme is not defined (PLT-Q6); the owner may accept an unsigned verdict")
    return problems


# --- the steps ----------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    step: str
    ok: bool
    detail: str
    seconds: float = 0.0
    log: str = ""


Runner = Callable[[Sequence[str], Mapping[str, str]], "subprocess.CompletedProcess[str]"]


def run_command(command: Sequence[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), cwd=ROOT, capture_output=True, text=True, env={**os.environ, **env}, check=False)


def tool_of(python: str, name: str) -> str:
    """A console script installed beside the interpreter (a virtual environment's `bin`), else on the path."""
    beside = Path(python).parent / name
    return str(beside) if beside.exists() else (shutil.which(name) or name)


@dataclass
class Gate:
    python: str
    runner: Runner = run_command
    contexts: set[str] | None = None  # None: every context
    allow_skips: bool = False
    profile: str = "ci"
    config: Mapping[str, object] | None = None
    conftest: Path = ROOT / "tests" / "conftest.py"
    mutation_targets: set[str] | None = None  # the packages mutation is measured on; None: the changed contexts (every package if None too)
    web_touched: bool = True  # whether the web client changed (step `web`; browser tests that skip fail `tests`); True if unknown
    root: Path = ROOT  # where the step `hangul` reads the held directories

    def _config(self) -> Mapping[str, object]:
        return self.config if self.config is not None else gate_config()

    def _lint(self, step: str, command: Sequence[str], count: Callable[[str], Counter[str]]) -> Outcome:
        done = self.runner(command, {})
        out = done.stdout + done.stderr
        # ruff runs with --exit-zero, so a non-zero exit means it did not run; mypy ends with a verdict line when it ran
        ran = done.returncode == 0 if step == "ruff" else bool(MYPY_DONE.search(out))
        if not ran:
            return Outcome(step, False, f"{step} did not run (exit {done.returncode})", log=out[-2000:])
        config = self._config()
        strict = [str(p) for p in config.get("strict", [])]  # type: ignore[attr-defined]
        record = {str(k): int(v) for k, v in dict(config.get(step, {})).items()}  # type: ignore[call-overload]
        found = count(done.stdout if step == "ruff" else out)
        failures, notes = ratchet(found, strict, record)
        total = sum(found.values())
        if failures:
            return Outcome(step, False, f"{total} finding(s); {len(failures)} over the record", log="\n".join(failures + notes))
        return Outcome(step, True, f"{total} finding(s), all within the record" if total else "clean", log="\n".join(notes))

    def ruff(self) -> Outcome:
        return self._lint("ruff", [self.python, "-m", "ruff", "check", ".", "--output-format", "json", "--exit-zero"], ruff_counts)

    def mypy(self) -> Outcome:
        return self._lint("mypy", [self.python, "-m", "mypy"], mypy_counts)

    def _plain(self, step: str, command: Sequence[str], ok_text: str, env: Mapping[str, str] | None = None) -> Outcome:
        done = self.runner(command, env or {})
        text = (done.stdout + done.stderr).strip()
        return Outcome(step, done.returncode == 0, ok_text if done.returncode == 0 else f"exit {done.returncode}", log=text[-3000:])

    def hangul(self) -> Outcome:
        """The English-only ratchet (009 T113, PLT-D37, FR-PLT-22): Hangul characters in the text files of `src/`, `web/src`, `tests/` and
        `specs/`, per directory, against the records of `[tool.socratic_ai_tutor.gate.hangul]`; its `strict` list holds the directories
        that have none. `docs/` is counted and reported, never failed."""
        table = dict(self._config().get("hangul", {}))  # type: ignore[call-overload]
        strict = [str(path) for path in table.pop("strict", [])]
        record = {str(name): int(count) for name, count in table.items()}
        try:
            found = hangul_counts(HANGUL_HELD, self.root)
            history = sum(hangul_counts(HANGUL_REPORTED, self.root).values())
        except OSError as error:  # a file that was not read has not been counted
            return Outcome("hangul", False, f"a text file could not be read: {error}")
        failures, notes = hangul_ratchet(found, strict, record)
        total = sum(found.values())
        tail = f"; docs/ holds {history}, reported and not held" if history else ""
        if failures:
            detail = f"{total} Hangul character(s); {len(failures)} over the record{tail}"
            return Outcome("hangul", False, detail, log="\n".join(failures + notes))
        detail = (f"{total} Hangul character(s), all within the record" if total else "none left") + tail
        return Outcome("hangul", True, detail, log="\n".join(notes))

    def imports(self) -> Outcome:
        return self._plain("imports", [tool_of(self.python, "lint-imports")], "every contract kept")

    def invariants(self) -> Outcome:
        artifact = self._plain("invariants", [self.python, "tools/check_invariants.py"], "artifacts consistent")
        if self.contexts is not None and not self.contexts:
            return artifact  # nothing of the code changed
        every = self.contexts is None or set(self.contexts) == set(CONTEXTS)
        only = [] if every else ["--only", ",".join(sorted(CONTEXTS[c][0] for c in self.contexts or ()))]
        code = self._plain("invariants", [self.python, "tools/check_invariants.py", "--code", *only], "markers and patches present")
        detail = f"artifacts: {artifact.detail}; code: {code.detail}"
        return Outcome("invariants", artifact.ok and code.ok, detail, log=(artifact.log + "\n" + code.log).strip())

    def tools(self) -> Outcome:
        command = [self.python, "-m", "unittest", "discover", "-s", "tools", "-p", "test_*.py"]
        return self._plain("tools", command, "the tools' own tests pass")

    def web(self) -> Outcome:
        """The web client (009 T091, FR-PLT-2): `npm run check` (`tsc --noEmit`, vitest, the licence walk) and `npm run build` in `web/`,
        which builds every page of `web/*.html` (the talk screen and the portal; the learner's account and settings pages join the portal
        or add a page, and a test holds the pages and the build's inputs to one list). The browser tests run in the `tests` step, where a
        skip of them fails a change under `web/`."""
        if not self.web_touched:
            return Outcome("web", True, "web/ did not change")
        logs: list[str] = []
        for script in ("check", "build"):
            try:
                done = self.runner(["npm", "--prefix", "web", "run", script], {})
            except OSError as error:  # no npm on the path: a run that cannot check the client has not checked it
                return Outcome("web", False, f"npm run {script} did not start: {error}")
            text = (done.stdout + done.stderr).strip()
            if done.returncode != 0:
                hint = " (npm ci --prefix web)" if "node_modules" in text or "not found" in text else ""
                return Outcome("web", False, f"npm run {script} failed (exit {done.returncode}){hint}", log=text[-3000:])
            logs.append(text.splitlines()[-1] if text else "")
        return Outcome("web", True, "tsc, vitest, the licence walk and the build pass", log="\n".join(logs))

    def tests(self) -> Outcome:
        if not profile_registered(self.profile, self.conftest):
            detail = f"the Hypothesis profile {self.profile} is not registered in tests/conftest.py (009-platform T001)"
            return Outcome("tests", False, detail)
        command = [self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not live", "-rs", "--no-header"]
        done = self.runner(command, {"HYPOTHESIS_PROFILE": self.profile, **GOLDEN_ENV})
        text = (done.stdout + done.stderr).strip()
        skipped = sum(int(n) for n in POSTGRES_SKIP.findall(text))
        browser = sum(int(n) for n in BROWSER_SKIP.findall(text))
        golden = sum(int(n) for n in GOLDEN_SKIP.findall(text))
        last = text.splitlines()[-1] if text else ""
        if done.returncode != 0:
            return Outcome("tests", False, last or f"exit {done.returncode}", log=text[-3000:])
        if skipped and not self.allow_skips:
            detail = f"{skipped} integration test(s) skipped for want of PostgreSQL 16: install it, or --allow-skips"
            return Outcome("tests", False, detail, log=last)
        if browser and self.web_touched and not self.allow_skips:
            detail = f"{browser} browser test(s) skipped: a change under web/ needs node, npm ci --prefix web and Chromium"
            return Outcome("tests", False, detail, log=last)
        if golden and not self.allow_skips:
            detail = f"{golden} golden scenario test(s) skipped: no harness is wired (SOCRATIC_AI_TUTOR_GOLDEN_HARNESS, GOLDEN_ENV)"
            return Outcome("tests", False, detail, log=last)
        return Outcome("tests", True, last)

    def mutants(self) -> Outcome:
        if self.contexts is not None and not self.contexts:
            return Outcome("mutants", True, "no context changed")
        only = invariants_of(self.contexts or CONTEXTS)
        if not only:
            return Outcome("mutants", True, "the changed contexts have no curated mutants")
        arguments = [argument for id_ in only for argument in ("--only", id_)]
        done = self.runner([self.python, "tools/run_mutants.py", "--python", self.python, *arguments], {})
        text = (done.stdout + done.stderr).strip()
        return Outcome("mutants", done.returncode == 0, text.splitlines()[-1] if text else f"exit {done.returncode}", log=text[-3000:])

    def mutation(self) -> Outcome:
        """mutmut on each package that changed, one run each: the thresholds are per package, and a package that does well would hide
        one that does not if they were measured together."""
        targets = self.mutation_targets if self.mutation_targets is not None else self.contexts
        names = built([*CONTEXTS, SHARED] if targets is None else targets)  # everything counts as changed: the kernel too
        if not names:
            return Outcome("mutation", True, "no built context changed")
        results: list[str] = []
        logs: list[str] = []
        ok = True
        for name in names:
            done = self.runner([self.python, "tools/run_mutmut.py", name, "--python", self.python, "--max-children", "2"], {})
            text = (done.stdout + done.stderr).strip()
            ok = ok and done.returncode == 0
            results.append(f"{name}: " + (text.splitlines()[-1] if text else f"exit {done.returncode}"))
            logs.append(f"== {name}\n" + text[-1500:])
        return Outcome("mutation", ok, "; ".join(results), log="\n".join(logs)[-3000:])

    def run(self, steps: Sequence[str]) -> list[Outcome]:
        outcomes = []
        for step in steps:
            started = time.monotonic()
            result = getattr(self, step)()
            outcomes.append(Outcome(result.step, result.ok, result.detail, time.monotonic() - started, result.log))
        return outcomes


def report(outcomes: Sequence[Outcome], verbose: bool = False) -> str:
    lines = []
    for outcome in outcomes:
        lines.append(f"{'PASS' if outcome.ok else 'FAIL'}  {outcome.step:11} {outcome.seconds:7.1f}s  {outcome.detail}")
        if outcome.log and (verbose or not outcome.ok):
            lines.extend("      " + line for line in outcome.log.splitlines()[-40:])
    failed = [o.step for o in outcomes if not o.ok]
    lines.append("\nthe gate passes" if not failed else f"\nthe gate fails: {', '.join(failed)}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, runner: Runner = run_command) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--only", help="comma-separated steps to run (default: every step but mutation)")
    parser.add_argument("--skip", default="", help="comma-separated steps not to run")
    parser.add_argument("--list", action="store_true", help="print the steps and exit")
    parser.add_argument("--base", help="the commit the change is measured from (default: the upstream branch, else origin/main)")
    parser.add_argument("--all-contexts", action="store_true", help="act as if every context changed")
    parser.add_argument("--mutation", action="store_true", help="also run mutmut on the changed contexts")
    parser.add_argument("--allow-skips", action="store_true", help="do not fail when integration tests were skipped for want of PostgreSQL")
    parser.add_argument("--profile", default="ci", help="the Hypothesis profile of the tests step (ci, deep, default)")
    parser.add_argument("--python", default=sys.executable, help="interpreter with the project's dev dependencies")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--print-baseline", action="store_true")
    parser.add_argument("--check-verdict", metavar="FILE", help="check a release verdict instead of running the gate")
    parser.add_argument("--digest", help="the build digest the verdict must be pinned to (sha256:...)")
    parser.add_argument("--accept-unsigned", action="store_true", help="the owner accepts a verdict whose signature cannot be verified")
    args = parser.parse_args(argv)
    python = os.path.abspath(args.python)  # not resolved: a virtual environment's interpreter is a link

    if args.list:
        print("\n".join(STEPS))
        return 0
    if args.check_verdict:
        text = Path(args.check_verdict).read_text(encoding="utf-8")
        problems = check_verdict(text, args.digest or "", accept_unsigned=args.accept_unsigned)
        print("the release verdict holds" if not problems else "the release gate refuses:\n" + "\n".join(f"  {p}" for p in problems))
        return 0 if not problems else 1
    if args.print_baseline:
        strict = [str(p) for p in gate_config().get("strict", [])]  # type: ignore[attr-defined]
        ruff = runner([python, "-m", "ruff", "check", ".", "--output-format", "json", "--exit-zero"], {})
        mypy = runner([python, "-m", "mypy"], {})
        spoken = [str(path) for path in dict(gate_config().get("hangul", {})).get("strict", [])]  # type: ignore[call-overload,attr-defined]
        print(baseline_toml(ruff_counts(ruff.stdout), mypy_counts(mypy.stdout + mypy.stderr), strict, hangul_counts(HANGUL_HELD), spoken))
        return 0

    steps = [s for s in (args.only.split(",") if args.only else list(DEFAULT_STEPS)) if s and s not in args.skip.split(",")]
    if args.mutation and "mutation" not in steps and not args.only:
        steps.append("mutation")
    unknown = [s for s in steps if s not in STEPS]
    if unknown:
        print(f"unknown step(s): {', '.join(unknown)}; the steps are {', '.join(STEPS)}")
        return 2
    contexts: set[str] | None = None  # every context, unless git says which changed
    touched = True  # the web client, unless git says it did not change
    targets: set[str] | None = None  # the packages mutation is measured on: the ones whose own code or tests changed
    if not args.all_contexts:
        files = changed_files(args.base)
        touched = web_changed(files)
        contexts = None if files is None else changed_contexts(files)
        targets = None if files is None else mutation_targets(files)
    outcomes = Gate(python, runner, contexts, args.allow_skips, args.profile, mutation_targets=targets, web_touched=touched).run(steps)
    print(report(outcomes, args.verbose))
    return 0 if all(o.ok for o in outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
