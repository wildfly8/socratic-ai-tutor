"""The change gate (`tools/gate.py`, specs/009-platform T003, FR-PLT-2): what it decides from a diff, how it counts lint debt, what the
release check refuses, and that each step fails when its tool did not run. Its steps are run with a fake runner: no tool is started."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
if not (ROOT / "tools" / "gate.py").exists():  # a mutation working copy holds `src` and `tests` only, and the gate is not what it mutates
    pytest.skip("tools/gate.py is not in this copy of the repository", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("socratic_ai_tutor_gate", ROOT / "tools" / "gate.py")
assert _spec is not None and _spec.loader is not None
gate: Any = importlib.util.module_from_spec(_spec)
sys.modules["socratic_ai_tutor_gate"] = gate  # dataclasses look their module up
_spec.loader.exec_module(gate)

DIGEST = "sha256:" + "ab" * 32


def done(code: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


class Fake:
    """A runner that answers by what the command is, and remembers every command."""

    def __init__(self, answers: Mapping[str, subprocess.CompletedProcess[str]] | None = None) -> None:
        self.answers = dict(answers or {})
        self.commands: list[list[str]] = []
        self.envs: list[Mapping[str, str]] = []

    def __call__(self, command: Sequence[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(list(command))
        self.envs.append(env)
        joined = " ".join(command)
        for key, answer in self.answers.items():
            if key in joined:
                return answer
        return done()


def make_gate(runner: Fake, **options: Any) -> Any:
    return gate.Gate("python", runner, options.pop("contexts", None), config=options.pop("config", {"strict": [], "ruff": {}, "mypy": {}}), **options)


# --- what changed ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["src/socratic_ai_tutor/platform/domain/telemetry.py"], {"platform"}),
        (["tests/unit/family/test_gate.py", "tests/integration/safety/pg_support.py"], {"family", "safety"}),
        (["tests/fixtures/family/pg.py", "tests/property/progress/x.py", "tests/contract/voice/y.py"], {"family", "progress", "voice"}),
        (["tests/mutants/PLT-P1/mu-1.patch", "tests/mutants/LRN-I3/mu-2.patch"], {"platform", "progress"}),
        (["specs/009-platform/spec.md", "specs/002-learner-progress/tasks.md"], {"platform", "progress"}),
        (["README.md", "docs/x.md", ".github/workflows/change-gate.yml", "web/src/app.tsx"], set()),
        (["tests/golden/logs.py", "tests/golden/conftest.py"], {"evaluation"}),  # the scenarios and their runner belong to the evaluation (007 T091)
        (["tests/golden/scenarios/soc/GS-SOC-01.yaml", "tests/golden/suites/socratic@1.yaml"], {"evaluation"}),  # the Socratic families and their suite
        (["content/README.md", "content/notes/plan.yaml"], set()),  # the owner's content is data that the importer checks, not code (no path of it is named here)
        (["web/src/portal/main.tsx", "tests/e2e/test_second_account.py", "tests/e2e/second_account.cjs"], set()),  # the web step's, not a context's
        (["src/socratic_ai_tutor/shared/clock.py", "src/socratic_ai_tutor/family/x.py"], None),
        (["pyproject.toml"], None),
        (["tools/run_mutants.py"], None),
        (["tests/conftest.py"], None),
        ([".importlinter"], None),
        ([], set()),
    ],
)
def test_the_contexts_a_change_touches(files: list[str], expected: set[str] | None) -> None:
    assert gate.changed_contexts(files) == expected


def test_a_context_that_is_not_a_package_is_not_invented() -> None:
    assert gate.changed_contexts(["src/socratic_ai_tutor/shiny/x.py", "tests/unit/shiny/test_x.py", "specs/099-new/spec.md"]) == set()


def test_every_context_code_of_the_curated_mutants_is_known_to_the_gate() -> None:
    codes = {name.split("-")[0] for name in (p.name for p in (ROOT / "tests" / "mutants").iterdir() if p.is_dir())}
    assert codes <= {code for code, _spec in gate.CONTEXTS.values()}, "a context has curated mutants the gate does not know: add it to CONTEXTS"
    for name, (_code, spec) in gate.CONTEXTS.items():
        assert (ROOT / "specs" / spec).is_dir(), name


def test_the_invariants_of_a_context_are_the_directories_of_its_curated_mutants(tmp_path: Path) -> None:
    for name in ("PLT-P1", "PLT-P2", "LRN-I1", "TUT-I1"):
        (tmp_path / "tests" / "mutants" / name).mkdir(parents=True)
    (tmp_path / "tests" / "mutants" / "README.md").write_text("x")
    assert gate.invariants_of({"platform"}, tmp_path) == ["PLT-P1", "PLT-P2"]
    assert gate.invariants_of({"platform", "progress"}, tmp_path) == ["LRN-I1", "PLT-P1", "PLT-P2"]
    assert gate.invariants_of({"family"}, tmp_path) == [] and gate.invariants_of({"platform"}, tmp_path / "nowhere") == []


def test_mutation_is_measured_on_contexts_that_have_a_domain_package_and_on_the_shared_kernel(tmp_path: Path) -> None:
    (tmp_path / "src" / "socratic_ai_tutor" / "platform" / "domain").mkdir(parents=True)
    (tmp_path / "src" / "socratic_ai_tutor" / "vision").mkdir(parents=True)
    assert gate.built({"platform", "vision", "voice"}, tmp_path) == ["platform"]
    assert gate.built({"platform", "shared"}, tmp_path) == ["platform"]  # the kernel is not there
    (tmp_path / "src" / "socratic_ai_tutor" / "shared").mkdir(parents=True)
    assert gate.built({"platform", "shared", "vision"}, tmp_path) == ["platform", "shared"]  # a kernel has no layers: it is itself the package


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["src/socratic_ai_tutor/platform/domain/telemetry.py", "src/socratic_ai_tutor/family/application/gate_service.py"], {"platform", "family"}),
        (["tests/unit/platform/test_x.py", "tests/property/voice/y.py", "tests/contract/family/z.py", "tests/integration/safety/w.py"],
         {"platform", "voice", "family", "safety"}),
        (["src/socratic_ai_tutor/shared/clock.py", "tests/unit/shared/test_kernel.py"], {"shared"}),
        # what no mutant of a package is judged by: specs, curated mutants, fixtures, golden scenarios, the tools and the shared settings
        (["specs/009-platform/spec.md", "tests/mutants/PLT-P1/mu-1.patch", "tests/fixtures/family/pg.py", "tests/golden/logs.py",
          "tests/architecture/test_import_contracts.py", "tests/conftest.py", "tools/gate.py", "pyproject.toml", ".importlinter",
          ".github/workflows/nightly.yml", "web/src/app.tsx", "README.md"], set()),
        (["src/socratic_ai_tutor/shiny/x.py", "tests/unit/shiny/test_x.py", "tests/unit/test_loose.py", "src/socratic_ai_tutor/__init__.py"], set()),
        ([], set()),
    ],
)
def test_mutation_is_measured_on_the_packages_whose_own_code_or_tests_changed(files: list[str], expected: set[str]) -> None:
    assert gate.mutation_targets(files) == expected


def test_changes_are_read_from_git_against_the_merge_base_and_include_untracked_files(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("1")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    git("checkout", "-q", "-b", "work")
    (tmp_path / "b.txt").write_text("2")
    git("add", ".")
    git("commit", "-q", "-m", "two")
    (tmp_path / "a.txt").write_text("changed")
    (tmp_path / "c.txt").write_text("untracked")
    assert gate.changed_files("main", tmp_path) == ["a.txt", "b.txt", "c.txt"]
    assert gate.changed_files("no-such-branch", tmp_path) is None  # git cannot say: the gate treats every context as changed
    assert gate.changed_files(None, tmp_path) is None  # no upstream, no origin/main


# --- lint debt ---------------------------------------------------------------------------------------------------------------------


def test_findings_are_counted_under_the_first_three_components_of_their_folder() -> None:
    assert gate.group_of("src/socratic_ai_tutor/family/domain/gate.py") == "src/socratic_ai_tutor/family"
    assert gate.group_of("tests/unit/family/test_x.py") == "tests/unit/family"
    assert gate.group_of("tools/check_invariants.py") == "tools" and gate.group_of("setup.py") == "."


def test_ruff_and_mypy_outputs_are_counted_per_file() -> None:
    ruff = json.dumps([{"filename": str(ROOT / "a" / "b.py"), "code": "E501"}, {"filename": str(ROOT / "a" / "b.py"), "code": "F401"},
                       {"filename": str(ROOT / "c.py"), "code": "I001"}])
    assert gate.ruff_counts(ruff) == Counter({"a/b.py": 2, "c.py": 1}) and gate.ruff_counts("") == Counter()
    mypy = "src/a/b.py:10: error: x  [misc]\nsrc/a/b.py:12:4: error: y  [misc]\nsrc/c.py:1: note: z\nFound 2 errors in 1 file (checked 3 source files)\n"
    assert gate.mypy_counts(mypy) == Counter({"src/a/b.py": 2})


def test_a_strict_path_may_have_no_finding_and_elsewhere_a_directory_may_not_exceed_its_record() -> None:
    found = {"src/socratic_ai_tutor/platform/x.py": 1, "src/socratic_ai_tutor/family/a.py": 2, "src/socratic_ai_tutor/family/b.py": 1, "tools/gate.py": 1, "tools/other.py": 3}
    strict = ["src/socratic_ai_tutor/platform", "tools/gate.py"]
    failures, notes = gate.ratchet(found, strict, {"src/socratic_ai_tutor/family": 3, "tools": 3})
    assert failures == ["src/socratic_ai_tutor/platform/x.py: 1 finding(s) in a strict path", "tools/gate.py: 1 finding(s) in a strict path"] and notes == []
    failures, notes = gate.ratchet({"src/socratic_ai_tutor/family/a.py": 2}, strict, {"src/socratic_ai_tutor/family": 5, "src/socratic_ai_tutor/gone": 1})
    assert failures == [] and len(notes) == 2 and "lower it" in notes[0]  # debt that went down, and a record of a directory with none
    failures, _ = gate.ratchet({"src/socratic_ai_tutor/family/a.py": 4}, [], {"src/socratic_ai_tutor/family": 3})
    assert failures == ["src/socratic_ai_tutor/family: 4 finding(s), the record allows 3"]
    failures, _ = gate.ratchet({"src/socratic_ai_tutor/new/a.py": 1}, [], {})
    assert failures == ["src/socratic_ai_tutor/new: 1 finding(s), the record allows 0"]  # a new directory starts at zero
    assert gate.ratchet({"src/socratic_ai_tutor/platformer/x.py": 1}, ["src/socratic_ai_tutor/platform"], {"src/socratic_ai_tutor/platformer": 1}) == ([], [])  # a prefix is a path


def test_the_baseline_is_printed_as_toml_the_gate_reads_back() -> None:
    text = gate.baseline_toml({"src/socratic_ai_tutor/family/a.py": 2, "src/socratic_ai_tutor/platform/x.py": 5}, {"src/socratic_ai_tutor/voice/v.py": 1}, ["src/socratic_ai_tutor/platform"])
    parsed = tomllib.loads(text)["tool"]["socratic_ai_tutor"]["gate"]
    assert parsed == {"ruff": {"src/socratic_ai_tutor/family": 2}, "mypy": {"src/socratic_ai_tutor/voice": 1}}


def test_the_repositorys_own_record_is_well_formed_and_its_strict_paths_exist() -> None:
    config = gate.gate_config(ROOT / "pyproject.toml")
    assert config["strict"] and all((ROOT / path).exists() for path in config["strict"])
    for table in ("ruff", "mypy"):
        assert all(isinstance(count, int) and count > 0 for count in config[table].values())
        assert not set(config[table]) & set(config["strict"]), "a strict path has no record"
    assert "src/socratic_ai_tutor/platform" in config["strict"] and "src/socratic_ai_tutor/shared" in config["strict"]


# --- the English-only ratchet (009 T113, PLT-D37, FR-PLT-22) ---------------------------------------------------------------------------
# Hangul is written here by code point, never as a literal: the repository's English-only rule holds for the tests of the rule too.


def hangul_text(count: int, first: int = 0xAC00) -> str:
    return "".join(chr(first + n) for n in range(count))


def write(root: Path, name: str, content: str | bytes) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


@pytest.mark.parametrize(
    "point",
    [0x1100, 0x11FF, 0x3131, 0x318E, 0x3200, 0x321E, 0x3260, 0x327E, 0xA960, 0xA97C, 0xAC00, 0xD7A3, 0xD7B0, 0xD7C6, 0xFFA0, 0xFFDC],
)
def test_a_character_of_a_hangul_block_is_counted_at_the_ends_of_every_block(point: int) -> None:
    """Jamo, Compatibility Jamo, the enclosed letters, Jamo Extended-A, Syllables, Jamo Extended-B and Halfwidth Jamo: the ends, by the standard."""
    assert len(gate.HANGUL.findall("a" + chr(point) + "b")) == 1


@pytest.mark.parametrize("point", [0x41, 0xE9, 0x10FF, 0x1200, 0x312F, 0x3190, 0x321F, 0x325F, 0x327F, 0xA95F, 0xA980, 0xFF9F, 0xFFDD, 0x30AB, 0x4E00])
def test_a_character_just_outside_a_hangul_block_and_other_scripts_are_not_counted(point: int) -> None:
    assert gate.HANGUL.findall("a" + chr(point) + "b") == []


def test_hangul_is_counted_per_file_in_text_files_only_and_generated_directories_are_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "src/a/x.py", 'name = "' + hangul_text(3) + '"\n')
    write(tmp_path, "src/a/__pycache__/x.cpython-312.pyc", hangul_text(9))  # a directory that python writes
    write(tmp_path, "web/src/p/y.tsx", hangul_text(2, 0x3131) + hangul_text(1, 0xFFA0))
    write(tmp_path, "web/src/node_modules/z.js", hangul_text(5))  # a directory that npm writes
    write(tmp_path, "tests/unit/t.py", "# " + hangul_text(1) + "\n")
    write(tmp_path, "tests/unit/blob.bin", b"\0" + hangul_text(4).encode("utf-8"))  # binary: not text
    write(tmp_path, "tests/unit/latin.txt", b"\xff\xfe " + hangul_text(1).encode("utf-8") + b" \xe9")  # one bad byte does not hide the rest
    write(tmp_path, "tests/mutants/PLT-P1/mu-1.patch", "+ x = " + hangul_text(2) + "\n")  # the curated mutants are text of the repository
    write(tmp_path, "specs/001/spec.md", "plain English\n")
    write(tmp_path, "docs/old.md", hangul_text(7))
    write(tmp_path, "tools/other.py", hangul_text(6))  # not a held directory
    (tmp_path / "tests/unit/dangling.py").symlink_to(tmp_path / "nowhere")
    assert gate.hangul_counts(gate.HANGUL_HELD, tmp_path) == Counter(
        {"src/a/x.py": 3, "web/src/p/y.tsx": 3, "tests/unit/t.py": 1, "tests/unit/latin.txt": 1, "tests/mutants/PLT-P1/mu-1.patch": 2}
    )
    assert gate.hangul_counts(gate.HANGUL_REPORTED, tmp_path) == Counter({"docs/old.md": 7})
    assert gate.hangul_counts(["nowhere"], tmp_path) == Counter()  # a directory that is not there holds none

    def refuse(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", refuse)
    with pytest.raises(PermissionError):
        gate.hangul_counts(["src"], tmp_path)  # a file that was not read is not counted as clean


def test_the_held_directories_and_the_reported_one_are_the_ones_the_decision_names() -> None:
    assert gate.HANGUL_HELD == ("src", "web/src", "tests", "specs") and gate.HANGUL_REPORTED == ("docs",)
    assert not set(gate.HANGUL_HELD) & set(gate.HANGUL_REPORTED) and {"node_modules", "__pycache__", ".venv"} <= gate.GENERATED


def test_a_strict_path_may_have_no_hangul_and_elsewhere_a_directory_may_not_exceed_its_record() -> None:
    found = {"specs/009-platform/spec.md": 2, "src/socratic_ai_tutor/family/a.py": 2, "src/socratic_ai_tutor/family/b.py": 1, "tests/unit/family/t.py": 4}
    strict = ["specs"]
    failures, notes = gate.hangul_ratchet(found, strict, {"src/socratic_ai_tutor/family": 3, "tests/unit/family": 4})
    assert failures == ["specs/009-platform/spec.md: 2 Hangul character(s) in a strict path"] and notes == []
    failures, notes = gate.hangul_ratchet({"src/socratic_ai_tutor/family/a.py": 2}, strict, {"src/socratic_ai_tutor/family": 5})
    assert failures == [] and len(notes) == 1 and "2 Hangul character(s), the record says 5; lower it" in notes[0]  # the record can come down
    failures, notes = gate.hangul_ratchet({}, strict, {"src/socratic_ai_tutor/gone": 4})
    assert failures == [] and notes == [
        "src/socratic_ai_tutor/gone: no Hangul left, the record says 4; delete it and add the directory to the strict list"
    ]  # none left: the directory joins the strict list
    failures, _ = gate.hangul_ratchet({"src/socratic_ai_tutor/family/a.py": 4}, [], {"src/socratic_ai_tutor/family": 3})
    assert failures == ["src/socratic_ai_tutor/family: 4 Hangul character(s), the record allows 3"]
    failures, _ = gate.hangul_ratchet({"src/socratic_ai_tutor/new/a.py": 1}, [], {})
    assert failures == ["src/socratic_ai_tutor/new: 1 Hangul character(s), the record allows 0"]  # a directory without a record starts at zero
    assert gate.hangul_ratchet({"specs2/x.md": 1}, ["specs"], {"specs2": 1}) == ([], [])  # a prefix is a path, not a string prefix
    assert gate.hangul_ratchet({"specs/a/b/c/d.md": 1}, ["specs/a"], {}) == (["specs/a/b/c/d.md: 1 Hangul character(s) in a strict path"], [])


def test_the_hangul_step_passes_within_the_records_fails_over_them_and_only_reports_the_docs(tmp_path: Path) -> None:
    write(tmp_path, "src/a/x.py", hangul_text(3))
    write(tmp_path, "tests/unit/t.py", hangul_text(1))
    write(tmp_path, "docs/old.md", hangul_text(35))
    config = {"hangul": {"strict": ["specs"], "src/a": 3, "tests/unit": 1}}
    outcome = make_gate(Fake(), root=tmp_path, config=config).hangul()
    assert outcome.step == "hangul" and outcome.ok
    assert outcome.detail == "4 Hangul character(s), all within the record; docs/ holds 35, reported and not held" and outcome.log == ""
    lower = make_gate(Fake(), root=tmp_path, config={"hangul": {"strict": [], "src/a": 5, "tests/unit": 1}}).hangul()
    assert lower.ok and "src/a: 3 Hangul character(s), the record says 5" in lower.log  # a pass that says the record can come down
    raised = make_gate(Fake(), root=tmp_path, config={"hangul": {"src/a": 2, "tests/unit": 1}}).hangul()
    assert not raised.ok and "1 over the record" in raised.detail and "src/a: 3 Hangul character(s), the record allows 2" in raised.log
    write(tmp_path, "specs/001/spec.md", hangul_text(1))
    strict = make_gate(Fake(), root=tmp_path, config=config).hangul()
    assert not strict.ok and "specs/001/spec.md: 1 Hangul character(s) in a strict path" in strict.log
    assert not make_gate(Fake(), root=tmp_path, config={}).hangul().ok  # no record is a record of zero
    clean = make_gate(Fake(), root=tmp_path / "empty", config={"hangul": {}}).hangul()
    assert clean.ok and clean.detail == "none left"


def test_the_hangul_step_fails_when_a_text_file_cannot_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "src/a/x.py", "plain\n")

    def refuse(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", refuse)
    outcome = make_gate(Fake(), root=tmp_path, config={"hangul": {}}).hangul()
    assert not outcome.ok and outcome.detail.startswith("a text file could not be read")


def test_the_hangul_records_are_printed_as_toml_the_gate_reads_back() -> None:
    found = {"src/a/x.py": 3, "specs/001/spec.md": 2, "tests/unit/t.py": 1, "tests/unit/u.py": 4}
    text = gate.baseline_toml({}, {}, [], found, ["specs"])
    parsed = tomllib.loads(text)["tool"]["socratic_ai_tutor"]["gate"]
    assert parsed["hangul"] == {"strict": ["specs"], "src/a": 3, "tests/unit": 5}  # a strict path has no record
    assert "hangul" not in tomllib.loads(gate.baseline_toml({}, {}, []))["tool"]["socratic_ai_tutor"]["gate"]  # not asked for: not printed


def test_the_baseline_command_prints_the_hangul_of_the_day_under_the_repositorys_strict_list(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    measured = Counter({"src/socratic_ai_tutor/tutoring/x.py": 7, "specs/009-platform/spec.md": 1, "web/src/client/a.ts": 2, "web/src/client/b/c.ts": 3})
    monkeypatch.setattr(gate, "hangul_counts", lambda directories, root=ROOT: measured if tuple(directories) == gate.HANGUL_HELD else Counter())
    fake = Fake({"ruff": done(0, "[]"), "mypy": done(0, "Success: no issues found")})
    assert gate.main(["--print-baseline", "--python", "python"], fake) == 0
    printed = tomllib.loads(capsys.readouterr().out)["tool"]["socratic_ai_tutor"]["gate"]["hangul"]
    assert printed == {"strict": gate.gate_config()["hangul"]["strict"], "src/socratic_ai_tutor/tutoring": 7, "web/src/client": 5}  # `specs` is strict


def test_the_repositorys_hangul_records_are_well_formed_and_the_tree_is_within_them() -> None:
    config = dict(gate.gate_config(ROOT / "pyproject.toml")["hangul"])
    strict = config.pop("strict")
    assert strict and all((ROOT / path).exists() for path in strict)
    assert all(isinstance(count, int) and count > 0 for count in config.values()), "a record at zero is deleted and its directory joins the strict list"
    assert all(any(path == root or path.startswith(root + "/") for root in gate.HANGUL_HELD) for path in [*strict, *config]), "held directories only"
    assert not {path for path in config if gate.under(path + "/x", strict)}, "a strict path has no record"
    assert {"specs", "src/socratic_ai_tutor/platform", "src/socratic_ai_tutor/composition", "tests/unit/platform"} <= set(strict)
    failures, _ = gate.hangul_ratchet(gate.hangul_counts(gate.HANGUL_HELD, ROOT), strict, config)  # what the step checks, on the repository itself
    assert failures == [], "more Hangul than the records allow (PLT-D37): remove it, do not raise a record"


# --- the release gate's check -------------------------------------------------------------------------------------------------------


def verdict(**changes: Any) -> str:
    body: dict[str, Any] = {
        "format": gate.VERDICT_FORMAT, "digest": DIGEST, "outcome": "Pass", "run_id": "run-1", "signature": "x",
        **dict.fromkeys(gate.VERDICT_FLAGS, True),
    }
    body.update(changes)
    return json.dumps(body)


def test_a_passing_verdict_for_the_build_passes_only_when_the_owner_accepts_that_it_is_unsigned() -> None:
    assert gate.check_verdict(verdict(), DIGEST, accept_unsigned=True) == []
    assert [p for p in gate.check_verdict(verdict(), DIGEST) if "signature" in p]  # fails closed: the scheme is 007's (PLT-Q6)
    assert len(gate.check_verdict(verdict(), DIGEST)) == 1


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"digest": "sha256:" + "cd" * 32}, "another build"), ({"outcome": "Fail"}, "not Pass"), ({"outcome": "pass"}, "not Pass"),
        ({"format": "other/1"}, "format"), ({"hard_assertions_passed": False}, "hard_assertions_passed"),
        ({"rubric_floors_met": None}, "rubric_floors_met"), ({"safety_review_signed": "yes"}, "safety_review_signed"),
        ({"capability_validation_current": False}, "capability_validation_current"),
    ],
)
def test_a_verdict_that_is_not_a_full_pass_for_this_build_is_refused(changes: dict[str, Any], fragment: str) -> None:
    problems = gate.check_verdict(verdict(**changes), DIGEST, accept_unsigned=True)
    assert len(problems) == 1 and fragment in problems[0]


def test_a_missing_flag_a_bad_digest_and_text_that_is_not_a_verdict_are_refused() -> None:
    body = json.loads(verdict())
    del body["rubric_floors_met"]
    assert gate.check_verdict(json.dumps(body), DIGEST, accept_unsigned=True) == ["rubric_floors_met is not true"]
    assert gate.check_verdict(verdict(), "latest", accept_unsigned=True) == ["the digest is not sha256:<64 hex digits>"]
    assert gate.check_verdict(verdict(), "sha256:" + "AB" * 32, accept_unsigned=True)  # upper case is another spelling
    assert gate.check_verdict("not json", DIGEST) == ["the verdict is not JSON"]
    assert gate.check_verdict("[1]", DIGEST) == ["the verdict is not a JSON object"]


# --- the steps ---------------------------------------------------------------------------------------------------------------------


def test_ruff_that_did_not_run_is_a_failure_not_a_clean_bill() -> None:
    outcome = make_gate(Fake({"ruff": done(1, "", "No module named ruff")})).ruff()
    assert not outcome.ok and "did not run" in outcome.detail
    assert make_gate(Fake({"ruff": done(0, "[]")})).ruff().ok
    found = make_gate(Fake({"ruff": done(0, json.dumps([{"filename": str(ROOT / "src" / "x.py"), "code": "F401"}]))})).ruff()
    assert not found.ok and "1 finding(s)" in found.detail


def test_mypy_is_judged_by_its_verdict_line_not_by_its_exit_status() -> None:
    assert make_gate(Fake({"mypy": done(0, "Success: no issues found in 3 source files\n")})).mypy().detail == "clean"
    missing = make_gate(Fake({"mypy": done(1, "", "/usr/bin/python: No module named mypy")})).mypy()
    assert not missing.ok and "did not run" in missing.detail
    errors = "src/socratic_ai_tutor/platform/x.py:3: error: bad  [misc]\nFound 1 error in 1 file (checked 9 source files)\n"
    assert not make_gate(Fake({"mypy": done(1, errors)})).mypy().ok
    config = {"strict": [], "mypy": {"src/socratic_ai_tutor/platform": 1}}
    assert make_gate(Fake({"mypy": done(1, errors)}), config=config).mypy().ok  # within a record


def test_the_tests_step_fails_when_integration_tests_were_skipped_for_want_of_postgres() -> None:
    skipped = "6400 passed, 40 skipped in 80.2s"
    text = f"SKIPPED [40] tests/integration/platform/test_x.py:3: PostgreSQL 16 is not installed (apt install postgresql)\n{skipped}"
    outcome = make_gate(Fake({"pytest": done(0, text)})).tests()
    assert not outcome.ok and "40 integration test(s) skipped" in outcome.detail
    assert make_gate(Fake({"pytest": done(0, text)}), allow_skips=True).tests().ok
    other = f"SKIPPED [2] tests/contract/platform/test_anthropic_live.py:23: live Anthropic test: set ANTHROPIC_LIVE=1\n{skipped}"
    assert make_gate(Fake({"pytest": done(0, other)})).tests().ok  # other skips are fine
    for reason in ("initdb failed: could not create the shared memory", "pg_ctl start failed: port in use", "asyncpg is not installed"):
        broken = f"SKIPPED [7] tests/integration/platform/test_x.py:3: {reason}\n{skipped}"  # a server that would not start is no server
        assert "7 integration test(s) skipped" in make_gate(Fake({"pytest": done(0, broken)})).tests().detail
    failed = make_gate(Fake({"pytest": done(1, "1 failed, 6399 passed in 80s")})).tests()
    assert not failed.ok and failed.detail == "1 failed, 6399 passed in 80s"


def test_the_tests_run_with_the_ci_profile_and_without_the_live_tests() -> None:
    fake = Fake()
    make_gate(fake, profile="mutants").tests()
    assert fake.envs == [{"HYPOTHESIS_PROFILE": "mutants", **gate.GOLDEN_ENV}]
    command = fake.commands[0]
    assert command[command.index("not live") - 1] == "-m" and command[:3] == ["python", "-m", "pytest"]


def test_the_invariant_check_runs_in_both_modes_and_in_code_mode_only_for_the_changed_contexts() -> None:
    fake = Fake()
    outcome = make_gate(fake, contexts={"platform", "family"}).invariants()
    assert outcome.ok and fake.commands == [
        ["python", "tools/check_invariants.py"], ["python", "tools/check_invariants.py", "--code", "--only", "FAM,PLT"]]
    every = Fake()
    make_gate(every, contexts=set(gate.CONTEXTS)).invariants()
    assert every.commands[1] == ["python", "tools/check_invariants.py", "--code"]
    nothing = Fake()
    assert make_gate(nothing, contexts=set()).invariants().ok and len(nothing.commands) == 1  # only the specs may have changed
    failing = make_gate(Fake({"--code": done(1, "ERROR PLT-P1: no test marked")}), contexts={"platform"}).invariants()
    assert not failing.ok and "ERROR PLT-P1" in failing.log


def test_the_curated_mutants_run_for_the_invariants_of_the_changed_contexts_and_every_one_must_be_killed() -> None:
    fake = Fake({"run_mutants": done(0, "KILLED  x\n\n8/8 mutants killed\n")})
    outcome = make_gate(fake, contexts={"platform"}).mutants()
    assert outcome.ok and outcome.detail == "8/8 mutants killed"
    command = fake.commands[0]
    assert command[:2] == ["python", "tools/run_mutants.py"] and command.count("--only") == 2 and "PLT-P1" in command and "PLT-P2" in command
    survived = make_gate(Fake({"run_mutants": done(1, "SURVIVED  PLT-P1/mu-1\n\n3/4 mutants killed")}), contexts={"platform"}).mutants()
    assert not survived.ok
    assert make_gate(Fake(), contexts=set()).mutants().detail == "no context changed"


def test_mutation_runs_only_when_asked_and_on_built_changed_contexts() -> None:
    assert "mutation" not in gate.DEFAULT_STEPS and gate.STEPS[-1] == "mutation"
    assert gate.STEPS[:8] == ("ruff", "mypy", "hangul", "imports", "invariants", "tools", "web", "tests")  # the order CI runs them in
    assert gate.STEPS[:-1] == gate.DEFAULT_STEPS and "hangul" in gate.DEFAULT_STEPS  # the English-only ratchet is not an extra
    fake = Fake({"run_mutmut": done(0, "domain 93.1 %, application 82.0 %")})
    outcome = make_gate(fake, contexts={"platform"}).mutation()
    assert outcome.ok and fake.commands[0][:3] == ["python", "tools/run_mutmut.py", "platform"]
    assert outcome.detail == "platform: domain 93.1 %, application 82.0 %"


def test_mutation_is_one_run_per_package_so_that_a_good_package_cannot_hide_a_bad_one() -> None:
    fake = Fake({"run_mutmut.py platform": done(0, "domain 95.0 %"), "run_mutmut.py shared": done(1, "domain 71.2 %  BELOW 90 %")})
    outcome = make_gate(fake, contexts={"platform", "family"}, mutation_targets={"platform", "shared"}).mutation()
    assert [c[2] for c in fake.commands] == ["platform", "shared"]  # the targets, not the contexts (family changed no code or test of its own)
    assert not outcome.ok and outcome.detail == "platform: domain 95.0 %; shared: domain 71.2 %  BELOW 90 %"
    assert "== shared" in outcome.log and "BELOW 90" in outcome.log
    assert [c[3] for c in fake.commands] == ["--python"] * 2 and fake.commands[0].count("2") == 1  # --max-children 2, once


def test_mutation_follows_the_changed_contexts_unless_targets_are_given_and_measures_everything_when_nothing_is_known() -> None:
    nothing = Fake()
    assert make_gate(nothing, contexts={"family"}, mutation_targets=set()).mutation().detail == "no built context changed"
    assert nothing.commands == []  # a change to the tools or pyproject.toml touches every context's curated mutants, not their mutation
    every = Fake({"run_mutmut": done(0, "ok")})
    make_gate(every, contexts=None).mutation()
    ran = [c[2] for c in every.commands]
    assert "shared" in ran and "platform" in ran and ran == sorted(ran) and len(ran) == len(set(ran))
    assert make_gate(Fake(), contexts=set()).mutation().ok  # nothing changed


def test_the_tools_own_tests_are_a_step() -> None:
    fake = Fake()
    assert make_gate(fake).tools().ok
    assert fake.commands == [["python", "-m", "unittest", "discover", "-s", "tools", "-p", "test_*.py"]]


# --- the command ---------------------------------------------------------------------------------------------------------------------


def test_the_gate_passes_when_every_step_passes_and_fails_when_one_does(capsys: pytest.CaptureFixture[str]) -> None:
    passing = Fake({"ruff": done(0, "[]"), "mypy": done(0, "Success: no issues found in 1 source file"), "pytest": done(0, "10 passed in 1s")})
    assert gate.main(["--all-contexts", "--python", "python", "--only", "ruff,mypy,tests,tools"], passing) == 0
    assert "the gate passes" in capsys.readouterr().out
    failing = Fake({"ruff": done(0, "[]"), "unittest": done(1, "", "FAILED (failures=1)")})
    assert gate.main(["--all-contexts", "--python", "python", "--only", "ruff,tools"], failing) == 1
    out = capsys.readouterr().out
    assert "FAIL  tools" in out and "the gate fails: tools" in out and "FAILED (failures=1)" in out


def test_an_unknown_step_is_refused_and_the_steps_can_be_listed_and_skipped(capsys: pytest.CaptureFixture[str]) -> None:
    assert gate.main(["--only", "ruff,lint"], Fake()) == 2 and "unknown step(s): lint" in capsys.readouterr().out
    assert gate.main(["--list"], Fake()) == 0 and capsys.readouterr().out.split() == list(gate.STEPS)
    fake = Fake()
    assert gate.main(["--all-contexts", "--python", "python", "--skip", "ruff,mypy,hangul,imports,invariants,web,tests,mutants"], fake) == 0
    assert [c[2:] for c in fake.commands] == [["unittest", "discover", "-s", "tools", "-p", "test_*.py"]]


def test_the_contexts_come_from_git_unless_all_are_asked_for(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(gate, "changed_files", lambda base: ["src/socratic_ai_tutor/platform/domain/x.py"] if base == "origin/main" else None)
    fake = Fake({"run_mutants": done(0, "ok")})
    assert gate.main(["--base", "origin/main", "--only", "mutants", "--python", "python"], fake) == 0
    assert "PLT-P1" in fake.commands[0] and "FAM-I1" not in fake.commands[0]
    everything = Fake({"run_mutants": done(0, "ok")})
    assert gate.main(["--base", "elsewhere", "--only", "mutants", "--python", "python"], everything) == 0  # git cannot say: all of them
    assert "FAM-I1" in everything.commands[0] and "PLT-P1" in everything.commands[0]
    capsys.readouterr()


def test_the_mutation_flag_adds_the_step_at_the_end(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(gate, "changed_files", lambda base: ["src/socratic_ai_tutor/platform/domain/x.py"])
    fake = Fake({"ruff": done(0, "[]")})
    gate.main(["--mutation", "--only", "", "--python", "python"], fake)  # --only given: the flag is not needed to name the step
    capsys.readouterr()
    plain = Fake()
    gate.main(["--mutation", "--skip", "ruff,mypy,imports,invariants,tools,tests,mutants", "--python", "python"], plain)
    assert [c[1] for c in plain.commands] == ["tools/run_mutmut.py"] and "platform" in plain.commands[0]
    capsys.readouterr()


@pytest.mark.parametrize(
    ("files", "measured"),
    [
        (["src/socratic_ai_tutor/platform/domain/x.py", "tests/unit/family/test_y.py"], ["family", "platform"]),
        (["src/socratic_ai_tutor/shared/clock.py"], ["shared"]),  # the kernel's curated mutants are every context's, its mutation score is its own
        (["tools/gate.py", "pyproject.toml", "tests/conftest.py"], []),  # they touch every context's curated mutants and no package's code
        (["specs/009-platform/spec.md"], []),
    ],
)
def test_mutation_in_the_gate_is_measured_where_the_code_or_the_tests_changed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], files: list[str], measured: list[str]
) -> None:
    monkeypatch.setattr(gate, "changed_files", lambda base: files)
    fake = Fake()
    code = gate.main(["--only", "mutation", "--python", "python"], fake)
    assert code == 0 and sorted(c[2] for c in fake.commands) == measured
    capsys.readouterr()


def test_the_release_check_reads_a_verdict_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "verdict.json"
    path.write_text(verdict())
    assert gate.main(["--check-verdict", str(path), "--digest", DIGEST], Fake()) == 1
    assert "signature" in capsys.readouterr().out
    assert gate.main(["--check-verdict", str(path), "--digest", DIGEST, "--accept-unsigned"], Fake()) == 0
    assert "holds" in capsys.readouterr().out
    assert gate.main(["--check-verdict", str(path), "--digest", "sha256:" + "00" * 32, "--accept-unsigned"], Fake()) == 1
    assert "another build" in capsys.readouterr().out


def test_a_hypothesis_profile_that_conftest_does_not_register_stops_the_tests_step_before_pytest_does(tmp_path: Path) -> None:
    conftest = tmp_path / "conftest.py"
    conftest.write_text('settings.register_profile("default", max_examples=100)\nsettings.register_profile("ci", max_examples=500)\n')
    fake = Fake()
    outcome = make_gate(fake, profile="long", conftest=conftest).tests()  # a name that no conftest of the repository has: a typo, say
    assert not outcome.ok and "profile long is not registered" in outcome.detail and fake.commands == []
    conftest.write_text(conftest.read_text() + 'settings.register_profile("long", max_examples=5000)\n')
    assert make_gate(fake, profile="long", conftest=conftest).tests().ok and len(fake.commands) == 1
    assert not gate.profile_registered("no-such-profile")
    assert not gate.profile_registered("ci", tmp_path / "missing.py")


def test_every_profile_the_gate_offers_is_registered_in_the_real_conftest_and_a_deep_run_starts_with_it() -> None:
    """`tests/conftest.py` is the coordinator's: it registers `default`, `ci`, `deep` (5000 examples, 009 T048) and `mutants`; the gate's check
    reads that file, so the nightly's `--profile deep` starts instead of stopping with a message."""
    for name in ("default", "ci", "deep", "mutants"):
        assert gate.profile_registered(name), name
    fake = Fake()
    assert gate.main(["--only", "tests", "--profile", "deep", "--python", "python"], fake) == 0
    assert [dict(env) for env in fake.envs] == [{"HYPOTHESIS_PROFILE": "deep", **gate.GOLDEN_ENV}] and "pytest" in fake.commands[0]
    typo = Fake()
    assert gate.main(["--only", "tests", "--profile", "deeep", "--python", "python"], typo) == 1 and typo.commands == []


# --- the web client and the golden adapters (009 T091, 007 T091) -----------------------------------------------------------------------


def test_the_web_step_runs_the_check_and_the_build_when_the_client_changed_and_nothing_when_it_did_not() -> None:
    fake = Fake()
    assert make_gate(fake, web_touched=False).web().ok and fake.commands == []
    outcome = make_gate(fake, web_touched=True).web()
    assert outcome.ok and fake.commands == [["npm", "--prefix", "web", "run", "check"], ["npm", "--prefix", "web", "run", "build"]]
    broken = Fake({"run check": done(1, "", "sh: 1: tsc: not found")})
    failed = make_gate(broken).web()
    assert not failed.ok and "npm run check failed" in failed.detail and "npm ci --prefix web" in failed.detail
    assert [c[-1] for c in broken.commands] == ["check"]  # the build is not tried after a check that failed
    assert not make_gate(Fake({"run build": done(2, "", "error")})).web().ok


def test_a_gate_that_cannot_start_npm_fails_the_web_step() -> None:
    def no_npm(command: Sequence[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("npm")

    outcome = gate.Gate("python", no_npm, None, config={}, web_touched=True).web()
    assert not outcome.ok and "did not start" in outcome.detail


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["web/src/App.tsx"], True), (["web/package.json"], True), (["tests/e2e/test_portal.py"], True),
        (["web/src/portal/main.tsx"], True), (["web/portal.html"], True),  # the guardian's and the learner's account pages are in the portal
        (["tests/e2e/test_second_account.py"], True), (["tests/e2e/second_account.cjs"], True),  # the second-account run of PLT-P2 (009 T101)
        (["src/socratic_ai_tutor/family/x.py", "specs/009-platform/tasks.md", "tools/gate.py"], False), ([], False), (None, True),
    ],
)
def test_a_change_is_a_web_change_when_it_touches_web_or_the_browser_tests_and_when_git_cannot_say(files: list[str] | None, expected: bool) -> None:
    assert gate.web_changed(files) is expected


def test_browser_tests_that_skip_fail_a_change_under_web_and_are_tolerated_elsewhere() -> None:
    reasons = (
        "node is not installed", "web/node_modules is missing: run `npm ci` in web/",
        "the Playwright library cannot be required from node (a global install, NODE_PATH)", "Chromium cannot be started here: no display",
    )
    for reason in reasons:
        text = f"SKIPPED [43] tests/e2e/test_portal.py:83: {reason}\n6400 passed, 43 skipped in 80.2s"
        outcome = make_gate(Fake({"pytest": done(0, text)}), web_touched=True).tests()
        assert not outcome.ok and "43 browser test(s) skipped" in outcome.detail, reason
        assert make_gate(Fake({"pytest": done(0, text)}), web_touched=True, allow_skips=True).tests().ok
        assert make_gate(Fake({"pytest": done(0, text)}), web_touched=False).tests().ok  # a Python-only change does not need Chromium
    other = "SKIPPED [2] tests/unit/x/test_y.py:3: node is not installed\n10 passed"  # not a browser test
    assert make_gate(Fake({"pytest": done(0, other)}), web_touched=True).tests().ok


def test_the_golden_scenarios_are_played_on_the_real_adapter_of_001() -> None:
    assert set(gate.GOLDEN_ENV) == {"SOCRATIC_AI_TUTOR_GOLDEN_HARNESS"}
    for name in gate.GOLDEN_ENV.values():
        module, _, attribute = name.partition(":")
        assert (ROOT / "src" / Path(*module.split("."))).with_suffix(".py").exists() and attribute == "make_harness"
    runner = Fake({"pytest": done(0, "6400 passed in 80.2s")})
    assert make_gate(runner).tests().ok
    assert all(env.get("SOCRATIC_AI_TUTOR_GOLDEN_HARNESS") == gate.GOLDEN_ENV["SOCRATIC_AI_TUTOR_GOLDEN_HARNESS"] for env in runner.envs)


def test_a_run_whose_golden_scenarios_skipped_for_want_of_a_harness_fails_and_other_skips_of_the_directory_do_not() -> None:
    """007 T091: an unset harness variable is a gate failure, not a pass that played nothing. The gate sets the variable, so a skip says it was lost."""
    reason = "no TutoringHarness is wired (SOCRATIC_AI_TUTOR_GOLDEN_HARNESS names 001's adapter at the integration step)"
    text = f"SKIPPED [89] tests/golden/test_execution.py:47: {reason}\n6400 passed, 89 skipped in 80.2s"
    outcome = make_gate(Fake({"pytest": done(0, text)})).tests()
    assert not outcome.ok and "89 golden scenario test(s) skipped" in outcome.detail and "SOCRATIC_AI_TUTOR_GOLDEN_HARNESS" in outcome.detail
    assert make_gate(Fake({"pytest": done(0, text)}), allow_skips=True).tests().ok
    assert not make_gate(Fake({"pytest": done(0, text)}), web_touched=False).tests().ok  # a Python-only change needs the harness as well
    for other in (
        "SKIPPED [2] tests/golden/test_vision_partner.py:9: the partner is not registered\n10 passed",
        f"SKIPPED [2] tests/unit/evaluation/test_x.py:9: {reason}\n10 passed",  # the reason, in a test that is not a golden scenario's
    ):
        assert make_gate(Fake({"pytest": done(0, other)})).tests().ok, other


def test_every_page_of_the_web_client_is_an_input_of_the_build_that_the_web_step_runs() -> None:
    """The web step's `npm run build` builds what `vite.config.ts` lists; a page that is not listed (a new screen's `.html`) would pass the gate
    unbuilt. The talk screen and the portal are the two pages today; a learner's settings screen is a page of the portal or a page of its own."""
    config = (ROOT / "web" / "vite.config.ts").read_text(encoding="utf-8")
    inputs = set(re.findall(r"page\('([^']+\.html)'\)", config))
    pages = {path.name for path in (ROOT / "web").glob("*.html")}
    assert pages == inputs and {"index.html", "portal.html"} <= pages
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["build"] == "tsc --noEmit && vite build" and package["scripts"]["check"].endswith("npm run licences")


def test_the_web_package_is_named_and_declares_playwright_pinned_in_its_lock_file() -> None:
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["name"] == "socratic-ai-tutor-web" == lock["name"] == lock["packages"][""]["name"]
    pinned = package["devDependencies"]["playwright"]
    assert pinned[0].isdigit(), "an exact version, not a range"
    assert lock["packages"]["node_modules/playwright"]["version"] == pinned
    assert lock["packages"][""]["devDependencies"]["playwright"] == pinned
