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


class EndToEndTest(unittest.TestCase):
    """A one-function project with one evidence test: a mutant that changes the answer is killed, one that does not survives."""

    def build(self, root: Path) -> None:
        (root / "src" / "toy").mkdir(parents=True)
        (root / "src" / "toy" / "__init__.py").write_text("")
        (root / "src" / "toy" / "core.py").write_text("def double(x):\n    return x * 2\n")
        (root / "tests").mkdir()
        (root / "tests" / "conftest.py").write_text((rm.ROOT / "tests" / "conftest.py").read_text())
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


if __name__ == "__main__":
    unittest.main()
