"""Architecture rules of the curriculum context that the import contracts do not carry (specs/003-curriculum T112, CUR-D31, CUR-Q13).

*Hermetic tests.* The owner's essays and the drafts made from them live in `content/` (proprietary, read-only input, exported by the owner or by
the coordinating session). No test of this context may read that directory or assume it is empty or absent: a test builds its own export and
its own files in `tmp_path` or under `tests/fixtures/curriculum`. The scan below fails when a module of the context, source or test, writes a
path that starts at `content/kb` or `content/inquiries`, or builds one with `Path("content") / ...`; the only allowance is the command line's
own default locations. A docstring and a comment may name the directory.

*The drafting step has no path to approval* (CUR-D31, invariants.md A4): `curriculum.adapters.drafter` and the modules it imports within the
context never reach the workflow, and the domain imports no model port.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "socratic_ai_tutor" / "curriculum"
TEST_DIRECTORIES = [ROOT / "tests" / kind / "curriculum" for kind in ("unit", "property", "integration", "contract")]
TEST_DIRECTORIES.append(ROOT / "tests" / "fixtures" / "curriculum")
THIS_FILE = Path(__file__).resolve()
PATH_CALLS = frozenset({"Path", "PurePath", "PurePosixPath", "join", "joinpath", "open"})
ROOTED = ("content" + "/kb", "content" + "/inquiries")  # written in two parts so that this file does not contain what it looks for
# what the command line itself may name: its default locations (the only place the context knows where the owner keeps its content)
ALLOWED = {
    ("src/socratic_ai_tutor/curriculum/adapters/cli.py", "content" + "/kb"),
    ("src/socratic_ai_tutor/curriculum/adapters/cli.py", "content" + "/inquiries/drafts"),
    # the command-line tests look for the default paths under a working directory that is an empty temporary one (a synthetic tree)
    ("tests/integration/curriculum/test_cli.py", "content"),
}


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                found.add(id(body[0].value))
    return found


def _name_of(func: ast.expr) -> str:
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def hard_coded_reads(source: str) -> list[str]:
    """The paths into `content/` that a source writes outside its docstrings: a string that starts with `content/kb` or `content/inquiries`
    (anywhere after a separator or a space too), or the bare name `content` given to `Path(...)`, `os.path.join` or the `/` operator."""
    tree = ast.parse(source)
    docstrings = _docstring_nodes(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            text = node.value.replace("\\", "/")
            if any(text.startswith(rooted) or f"/{rooted}" in text or f" {rooted}" in text for rooted in ROOTED):
                found.append(node.value)
        if isinstance(node, ast.Call) and _name_of(node.func) in PATH_CALLS:
            found += [arg.value for arg in node.args if isinstance(arg, ast.Constant) and arg.value == "content"]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            found += [side.value for side in (node.left, node.right) if isinstance(side, ast.Constant) and side.value == "content"]
    return found


# --- the detector ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("source", [
    'open("content/kb/essay.md")',
    'Path("content/inquiries/drafts")',
    'path = Path("content") / "kb"',
    'Path("a") / "content"',
    'os.path.join("content", "kb")',
    'root = r"/repo/content/kb"',
    'KB = "content\\\\kb"',
])
def test_the_detector_finds_a_hard_coded_read_of_the_content_directory(source: str) -> None:
    assert hard_coded_reads(source), source


@pytest.mark.parametrize("source", [
    '"""Reads content/kb/ when asked."""\nx = 1',
    'def f():\n    """The export in content/kb/ is the owner\'s."""\n    return 1',
    "# content/kb/ is read by the command line\nx = 1",
    'name = "content"\ncontent_hash = "abc"',
    'text = "the content of the essay"',
    'Path(tmp_path) / "kb"',
])
def test_the_detector_leaves_a_docstring_a_comment_and_the_word_content_alone(source: str) -> None:
    assert hard_coded_reads(source) == [], source


# --- the scan ----------------------------------------------------------------------------------------------------------------


def _modules() -> list[Path]:
    found = list(SRC.rglob("*.py"))
    for directory in TEST_DIRECTORIES:
        found += directory.rglob("*.py")
    return sorted(path.resolve() for path in found if path.resolve() != THIS_FILE)


def test_there_are_modules_to_scan() -> None:
    names = {path.name for path in _modules()}
    assert "cli.py" in names and "inquiry.py" in names


def test_no_module_of_the_context_hard_codes_a_read_of_the_content_directory() -> None:
    violations = []
    for path in _modules():
        relative = path.relative_to(ROOT).as_posix()
        for value in hard_coded_reads(path.read_text(encoding="utf-8")):
            if (relative, value) not in ALLOWED:
                violations.append(f"{relative}: {value!r}")
    assert violations == [], "a test or a module reads content/ directly: build a synthetic export in tmp_path instead"


def test_the_command_line_names_the_content_directory_only_in_its_two_default_constants() -> None:
    tree = ast.parse((SRC / "adapters" / "cli.py").read_text(encoding="utf-8"))
    docstrings = _docstring_nodes(tree)
    named = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings and "content" + "/" in node.value:
            named.append(node.value)
    assert sorted(named) == sorted(value for path, value in ALLOWED if path == "src/socratic_ai_tutor/curriculum/adapters/cli.py")
