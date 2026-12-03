"""Tests of the mutation-score tool's own logic (the mutmut run itself is exercised by the contexts' evidence)."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mutmut as rm  # noqa: E402

RESULTS = """\
    socratic_ai_tutor.toy.domain.core.xǁThingǁf__mutmut_1: killed
    socratic_ai_tutor.toy.domain.core.xǁThingǁf__mutmut_2: survived
    socratic_ai_tutor.toy.domain.core.xǁThingǁf__mutmut_3: timeout
    socratic_ai_tutor.toy.application.run.x_g__mutmut_1: killed
    socratic_ai_tutor.toy.application.run.x_g__mutmut_2: no tests
    socratic_ai_tutor.toy.application.run.x_g__mutmut_3: not checked
"""


class RunMutmutTest(unittest.TestCase):
    def test_parse_counts_detected_mutants_per_layer(self) -> None:
        self.assertEqual(rm.parse(RESULTS), {"domain": {"detected": 2, "total": 3}, "application": {"detected": 1, "total": 3}})

    def test_survivors_exclude_detected_and_unchecked(self) -> None:
        self.assertEqual(rm.survivors(RESULTS), ["socratic_ai_tutor.toy.domain.core.xǁThingǁf__mutmut_2", "socratic_ai_tutor.toy.application.run.x_g__mutmut_2"])

    def test_verdict_applies_the_constitution_thresholds(self) -> None:
        layers = {"domain": {"detected": 90, "total": 100}, "application": {"detected": 79, "total": 100}}
        ok, lines = rm.verdict(layers, 90.0, 80.0)
        self.assertFalse(ok)
        self.assertIn("BELOW 80 %", lines[0])  # application sorts first
        self.assertTrue(rm.verdict({"domain": {"detected": 90, "total": 100}, "application": {"detected": 80, "total": 100}}, 90.0, 80.0)[0])
        self.assertTrue(rm.verdict({"other": {"detected": 0, "total": 5}}, 90.0, 80.0)[0])  # a layer with no threshold

    def test_replace_section_replaces_or_appends(self) -> None:
        section = '[tool.mutmut]\nsource_paths = ["src/"]\n'
        with_old = '[project]\nname = "x"\n\n[tool.mutmut]\nonly_mutate = ["old"]\n\n[tool.other]\na = 1\n'
        replaced = rm.replace_section(with_old, section)
        self.assertNotIn("old", replaced)
        self.assertIn("[tool.other]", replaced)
        self.assertEqual(replaced.count("[tool.mutmut]"), 1)
        self.assertEqual(rm.replace_section('[project]\nname = "x"\n', section).count("[tool.mutmut]"), 1)

    def test_section_needs_tests_and_names_the_contexts_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests = Path(tmp)
            with self.assertRaises(ValueError):
                rm.mutmut_section(["toy"], tests)
            (tests / "unit" / "toy").mkdir(parents=True)
            (tests / "property" / "toy").mkdir(parents=True)
            text = rm.mutmut_section(["toy"], tests)
            self.assertIn('"src/socratic_ai_tutor/toy/domain/*"', text)
            self.assertIn('"src/socratic_ai_tutor/toy/application/*"', text)
            self.assertIn('"tests/unit/toy"', text)
            self.assertNotIn("integration", text)


class SyncTreeTest(unittest.TestCase):
    """`sync_tree` keeps a persistent working copy equal to the repository's tree without touching what did not change: mutmut
    re-mutates a file only when it is newer than its mutant, so an unchanged file must keep its time."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.src, self.dst = Path(self._tmp.name) / "src", Path(self._tmp.name) / "dst"
        self.src.mkdir()

    def write(self, root: Path, name: str, text: str) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_copies_new_files_and_leaves_ignored_names_out(self) -> None:
        self.write(self.src, "pkg/a.py", "a")
        self.write(self.src, "pkg/__pycache__/a.cpython-313.pyc", "x")
        self.write(self.src, "pkg/b.pyc", "x")
        self.write(self.src, ".hypothesis/examples/e", "x")
        self.write(self.src, "mutants/m.py", "x")
        rm.sync_tree(self.src, self.dst)
        found = sorted(p.relative_to(self.dst).as_posix() for p in self.dst.rglob("*") if p.is_file())
        self.assertEqual(found, ["pkg/a.py"])

    def test_an_unchanged_file_keeps_its_time_and_a_changed_one_is_newer_than_before(self) -> None:
        source = self.write(self.src, "a.py", "one")
        self.write(self.src, "b.py", "two")
        rm.sync_tree(self.src, self.dst)
        old = time.time() - 3600
        for name in ("a.py", "b.py"):
            os.utime(self.dst / name, (old, old))
        source.write_text("one, changed", encoding="utf-8")
        os.utime(source, (old - 100, old - 100))  # even a source whose time is older than the copy (a restored file) counts as changed
        rm.sync_tree(self.src, self.dst)
        self.assertEqual((self.dst / "a.py").read_text(encoding="utf-8"), "one, changed")
        self.assertGreater((self.dst / "a.py").stat().st_mtime, old + 1000)
        self.assertEqual(int((self.dst / "b.py").stat().st_mtime), int(old))

    def test_prunes_files_and_empty_directories_that_left_the_source_but_keeps_ignored_state(self) -> None:
        self.write(self.src, "keep/a.py", "a")
        self.write(self.src, "gone/b.py", "b")
        rm.sync_tree(self.src, self.dst)
        self.write(self.dst, "mutants/state", "results")  # mutmut's own output lives next to the copied trees
        self.write(self.dst, "keep/__pycache__/x.pyc", "x")
        (self.src / "gone" / "b.py").unlink()
        (self.src / "gone").rmdir()
        rm.sync_tree(self.src, self.dst)
        self.assertFalse((self.dst / "gone").exists())
        self.assertTrue((self.dst / "keep" / "a.py").exists())
        self.assertEqual((self.dst / "mutants" / "state").read_text(encoding="utf-8"), "results")


class RefreshDataFilesTest(unittest.TestCase):
    """mutmut copies a non-Python file into `mutants/` once: a changed `.sql` must reach that copy (a stale one made a run read 50 %)."""

    def test_a_changed_data_file_is_copied_into_mutants_and_one_that_left_is_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for base in ("src", "mutants/src"):
                (work / base / "pkg").mkdir(parents=True)
                (work / base / "pkg" / "a.sql").write_text("old", encoding="utf-8")
                (work / base / "pkg" / "b.sql").write_text("b", encoding="utf-8")
                (work / base / "pkg" / "m.py").write_text("mutated" if base.startswith("mutants") else "src", encoding="utf-8")
            (work / "src" / "pkg" / "a.sql").write_text("new", encoding="utf-8")
            (work / "src" / "pkg" / "b.sql").unlink()
            self.assertEqual(rm.refresh_data_files(work), [Path("src/pkg/a.sql")])
            self.assertEqual((work / "mutants/src/pkg/a.sql").read_text(encoding="utf-8"), "new")
            self.assertFalse((work / "mutants/src/pkg/b.sql").exists())
            self.assertEqual((work / "mutants/src/pkg/m.py").read_text(encoding="utf-8"), "mutated")  # mutmut's own file
            self.assertEqual(rm.refresh_data_files(work), [])
            self.assertEqual(rm.refresh_data_files(work / "none"), [])


class ResumeTest(unittest.TestCase):
    def test_the_working_copy_of_a_set_of_contexts_has_a_stable_name(self) -> None:
        base = Path("/cache")
        self.assertEqual(rm.workdir_for(["family"], base), base / "family")
        self.assertEqual(rm.workdir_for(["safety", "family"], base), base / "family+safety")  # order does not matter
        self.assertEqual(rm.workdir_for(["a/b", "c d"], base), base / "a_b+c_d")  # nothing outside the cache

    def test_only_survivors_recorded_before_this_run_are_retested(self) -> None:
        before = ("    socratic_ai_tutor.t.domain.m.x_f__mutmut_1: survived\n    socratic_ai_tutor.t.domain.m.x_f__mutmut_2: killed\n"
                  "    socratic_ai_tutor.t.domain.m.x_f__mutmut_3: no tests\n    socratic_ai_tutor.t.domain.m.x_f__mutmut_4: not checked\n")
        after = ("    socratic_ai_tutor.t.domain.m.x_f__mutmut_1: survived\n    socratic_ai_tutor.t.domain.m.x_f__mutmut_2: killed\n"
                 "    socratic_ai_tutor.t.domain.m.x_f__mutmut_3: killed\n    socratic_ai_tutor.t.domain.m.x_f__mutmut_4: survived\n")
        # mutant 3 was a survivor before and is killed now (the run re-tested it: nothing to do); 4 is a new survivor of this very run
        self.assertEqual(rm.stale_survivors(before, after), ["socratic_ai_tutor.t.domain.m.x_f__mutmut_1"])
        self.assertEqual(rm.stale_survivors("", after), [])

    def test_chunks_keep_command_lines_short(self) -> None:
        self.assertEqual(list(rm.chunks(list("abcde"), 2)), [["a", "b"], ["c", "d"], ["e"]])
        self.assertEqual(list(rm.chunks([], 3)), [])

    def test_a_working_copy_in_use_cannot_be_taken_twice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with rm.locked(Path(tmp)):
                with self.assertRaises(rm.WorkdirBusy):
                    with rm.locked(Path(tmp)):
                        pass
            with rm.locked(Path(tmp)):  # free again once released
                pass


class SharedKernelTest(unittest.TestCase):
    """The shared kernel (`socratic_ai_tutor.shared`) is measured like a domain package: it is what every context stands on."""

    def test_shared_modules_count_as_the_domain_layer(self) -> None:
        results = ("    socratic_ai_tutor.shared.lexicon.x_normalise__mutmut_1: killed\n"
                   "    socratic_ai_tutor.shared.ids.xǁUuid7Generatorǁnew__mutmut_2: survived\n"
                   "    socratic_ai_tutor.toy.application.run.x_g__mutmut_1: killed\n")
        self.assertEqual(rm.parse(results), {"domain": {"detected": 1, "total": 2}, "application": {"detected": 1, "total": 1}})

    def test_the_section_mutates_the_whole_kernel_and_runs_its_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests = Path(tmp)
            (tests / "unit" / "shared").mkdir(parents=True)
            (tests / "unit" / "toy").mkdir(parents=True)
            text = rm.mutmut_section(["shared", "toy"], tests)
            self.assertIn('"src/socratic_ai_tutor/shared/*"', text)
            self.assertIn('"src/socratic_ai_tutor/toy/domain/*"', text)
            self.assertNotIn("shared/domain", text)
            self.assertIn('"tests/unit/shared"', text)
            self.assertEqual(rm.workdir_for(["shared"], Path("/c")), Path("/c/shared"))


if __name__ == "__main__":
    unittest.main()
