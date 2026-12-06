"""Tests of the mutant runner's own logic: discovery, classification and the end-to-end verdicts on a tiny project."""
from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mutants as rm  # noqa: E402


class DiscoverTest(unittest.TestCase):
    def test_discovery_is_ordered_numerically_and_filtered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("VOX-I1/mu-1", "VOX-I1/mu-10", "VOX-I1/mu-2", "TUT-I3/mu-1"):
                path = root / "tests" / "mutants" / f"{name}.patch"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            self.assertEqual([n for n, _ in rm.discover(root)],
                             ["TUT-I3/mu-1", "VOX-I1/mu-1", "VOX-I1/mu-2", "VOX-I1/mu-10"])
            self.assertEqual([n for n, _ in rm.discover(root, {"VOX-I1"})],
                             ["VOX-I1/mu-1", "VOX-I1/mu-2", "VOX-I1/mu-10"])

    def test_classification(self) -> None:
        self.assertEqual([rm.classify(c) for c in (1, 0, 2, 3, 4, 5)],
                         ["KILLED", "SURVIVED", "BROKEN", "BROKEN", "BROKEN", "BROKEN"])


class TimeoutTest(unittest.TestCase):
    def test_the_default_the_environment_and_the_flag_in_that_order_of_weakness(self) -> None:
        self.assertEqual(rm.timeout_seconds(None, {}), 1800.0)
        self.assertEqual(rm.timeout_seconds(None, {"MUTANT_TIMEOUT": "90"}), 90.0)
        self.assertEqual(rm.timeout_seconds(None, {"MUTANT_TIMEOUT": ""}), 1800.0)
        self.assertEqual(rm.timeout_seconds(5, {"MUTANT_TIMEOUT": "90"}), 5.0)  # the flag wins

    def test_a_timeout_that_is_not_a_positive_number_is_refused(self) -> None:
        for bad in ("soon", "0", "-3", "inf", "nan"):
            with self.assertRaises(ValueError, msg=bad):
                rm.timeout_seconds(None, {"MUTANT_TIMEOUT": bad})
        with self.assertRaises(ValueError):
            rm.timeout_seconds(0)

    def test_the_copy_holds_the_trees_the_tests_read_and_not_the_installed_packages(self) -> None:
        for name in ("src", "tests", "specs", "tools", "web", "pyproject.toml"):
            self.assertIn(name, rm.COPIED)
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "root", Path(tmp) / "out"
            for name in ("web/src/a.ts", "web/node_modules/x/y.js", "web/dist/b.js", "specs/001/spec.md", "tools/t.py", "src/p/m.py"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x")
            (root / "pyproject.toml").write_text("")
            out.mkdir()
            rm.copy_project(root, out)
            copied = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(copied, ["pyproject.toml", "specs/001/spec.md", "src/p/m.py", "tools/t.py", "web/src/a.ts"])


class EvidenceFilesTest(unittest.TestCase):
    """Only the test modules that carry an invariant's marker are collected for its mutants: a module that does not collect
    in another context (a half-written build) must not stop every baseline."""

    def write(self, root: Path, name: str, text: str) -> None:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_modules_that_mark_the_invariant_and_no_other(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "tests/unit/x/test_a.py", '@pytest.mark.invariant("ABC-I1", "unit")\ndef test_a(): ...\n')
            self.write(root, "tests/property/x/test_b.py", "@pytest.mark.invariant( 'ABC-I1' , 'pt-step')\ndef test_b(): ...\n")
            self.write(root, "tests/unit/y/test_c.py", '@pytest.mark.invariant("ABC-I10", "unit")\ndef test_c(): ...\n')  # a longer id
            self.write(root, "tests/unit/y/test_d.py", "def broken(:\n")  # does not even parse, and is for no invariant of ours
            self.write(root, "tests/unit/x/helper.py", 'invariant("ABC-I1"\n')  # not a test module
            self.assertEqual(rm.evidence_files(root, "ABC-I1"), ["tests/property/x/test_b.py", "tests/unit/x/test_a.py"])
            self.assertEqual(rm.evidence_files(root, "ABC-I10"), ["tests/unit/y/test_c.py"])
            self.assertEqual(rm.evidence_files(root, "ZZZ-I9"), [])

    def test_an_id_with_regex_characters_is_taken_literally(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "tests/unit/x/test_a.py", '@pytest.mark.invariant("AB.-I1", "unit")\n')
            self.assertEqual(rm.evidence_files(root, "AB.-I1"), ["tests/unit/x/test_a.py"])
            self.assertEqual(rm.evidence_files(root, "ABC-I1"), [])


class EndToEndTest(unittest.TestCase):
    """A one-function project with one evidence test: a mutant that changes the answer is killed, one that does not survives."""

    def build(self, root: Path) -> None:
        (root / "src" / "toy").mkdir(parents=True)
        (root / "src" / "toy" / "__init__.py").write_text("")
        (root / "src" / "toy" / "core.py").write_text("def double(x):\n    return x * 2\n")
        (root / "tests").mkdir()
        (root / "tests" / "__init__.py").write_text("")
        for name in ("conftest.py", "pg.py"):  # the repository's own conftest loads `tests.pg` as a plugin
            (root / "tests" / name).write_text((rm.ROOT / "tests" / name).read_text())
        (root / "tests" / "test_core.py").write_text(textwrap.dedent("""
            import pytest
            from toy.core import double

            @pytest.mark.invariant("TOY-I1", "unit")
            def test_double():
                assert double(3) == 6
        """))
        (root / "pyproject.toml").write_text(textwrap.dedent("""
            [tool.pytest.ini_options]
            pythonpath = ["src"]
            addopts = "--strict-markers"
            markers = ["invariant(id, kind): evidence"]
        """))

    def patch(self, root: Path, name: str, new_body: str) -> None:
        import difflib
        old = (root / "src" / "toy" / "core.py").read_text()
        diff = "".join(difflib.unified_diff(old.splitlines(True), new_body.splitlines(True),
                                            "a/src/toy/core.py", "b/src/toy/core.py"))
        path = root / "tests" / "mutants" / "TOY-I1" / f"{name}.patch"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(diff)

    def test_killed_survived_and_broken(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            self.patch(root, "mu-1", "def double(x):\n    return x + 2\n")  # changes 3 -> 5: killed
            self.patch(root, "mu-2", "def double(x):\n    return x + x\n")  # same answers: survives
            broken = root / "tests" / "mutants" / "TOY-I1" / "mu-3.patch"
            broken.write_text("--- a/src/toy/nothing.py\n+++ b/src/toy/nothing.py\n@@ -1 +1 @@\n-x\n+y\n")
            verdicts = {n: rm.run_mutant(root, n, p, sys.executable).verdict for n, p in rm.discover(root)}
            self.assertEqual(verdicts, {"TOY-I1/mu-1": "KILLED", "TOY-I1/mu-2": "SURVIVED", "TOY-I1/mu-3": "BROKEN"})

    def test_a_run_that_outlasts_its_timeout_is_a_timeout_not_broken_or_killed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            self.patch(root, "mu-1", "def double(x):\n    return x + 2\n")
            (name, patch), = rm.discover(root)
            outcome = rm.run_mutant(root, name, patch, sys.executable, timeout=0.01)
            self.assertEqual((outcome.verdict, outcome.mutant), ("TIMEOUT", "TOY-I1/mu-1"))
            self.assertIn("not a kill", outcome.detail)
            self.assertEqual(rm.run_mutant(root, name, patch, sys.executable).verdict, "KILLED")  # the same mutant with time enough


if __name__ == "__main__":
    unittest.main()
