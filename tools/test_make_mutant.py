"""Tests of the mutant writer: one deliberate change, a patch that applies, and clear refusals."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_mutant as mm  # noqa: E402

SOURCE = "def f(x):\n    if x > 0:\n        return x\n    return -x\n"


class MakeMutantTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "m.py").write_text(SOURCE)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_writes_a_patch_that_applies(self) -> None:
        patch = mm.make(self.root, "TOY-I1/mu-1", "src/m.py", "x > 0", "x >= 0")
        self.assertEqual(patch, self.root / "tests" / "mutants" / "TOY-I1" / "mu-1.patch")
        text = patch.read_text()
        self.assertIn("--- a/src/m.py", text)
        self.assertIn("-    if x > 0:", text)
        self.assertIn("+    if x >= 0:", text)
        self.assertTrue(mm.applies(self.root, patch))

    def test_refuses_what_is_not_one_deliberate_change(self) -> None:
        for name, old, new, message in [
            ("TOY-I1/mu-1", "x", "y", "occurs 4 times"),  # `x` appears more than once
            ("TOY-I1/mu-1", "absent", "y", "occurs 0 times"),
            ("TOY-I1/mu-1", "x > 0", "x > 0", "changes nothing"),
            ("toy/1", "x > 0", "x >= 0", "named <invariant id>/mu-<n>"),
        ]:
            with self.assertRaises(ValueError) as caught:
                mm.make(self.root, name, "src/m.py", old, new)
            self.assertIn(message, str(caught.exception))

    def test_command_line(self) -> None:
        self.assertEqual(mm.main(["--root", str(self.root), "TOY-I1/mu-2", "src/m.py", "--old", "return -x", "--new", "return x"]), 0)
        self.assertTrue((self.root / "tests" / "mutants" / "TOY-I1" / "mu-2.patch").exists())
        self.assertEqual(mm.main(["--root", str(self.root), "TOY-I1/mu-3", "src/m.py", "--old", "nope", "--new", "x"]), 1)

    def test_multi_line_text_from_files(self) -> None:
        old, new = self.root / "old.txt", self.root / "new.txt"
        old.write_text("    if x > 0:\n        return x\n")
        new.write_text("    if x > 0:\n        return x + 1\n")
        self.assertEqual(mm.main(["--root", str(self.root), "TOY-I1/mu-4", "src/m.py", "--old-file", str(old), "--new-file", str(new)]), 0)


if __name__ == "__main__":
    unittest.main()
