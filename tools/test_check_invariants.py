"""Self-tests of tools/check_invariants.py: a valid fixture passes, and each rule catches its defect.

Run: python3 -m unittest discover -s tools -p "test_*.py"
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_invariants as ci  # noqa: E402

ALPHA_SPEC = """# Context: Alpha

**Spec**: `specs/001-alpha` · **Code**: ALP · **Kind**: bounded context (core)

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `002-beta` | Upstream | contract |

## 3. Current model

### Aggregates and invariants

| Aggregate or process | Invariant | Statement |
|---|---|---|
| `Thing` | ALP-I1 | stays |
| process | ALP-P1 | holds |

### Decisions in force

| Label | Decision | Why |
|---|---|---|
| ALP-D1 | do it | because |
"""

BETA_SPEC = """# Context: Beta

**Spec**: `specs/002-beta` · **Code**: BET · **Kind**: bounded context (supporting)

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-alpha` | Downstream (ALP-D1) | contract |
"""

ALPHA_INVARIANTS = """# Invariants: Alpha

### ALP-I1 · Stays

- **Kind**: aggregate (`Thing`)
- **Enforced by**: the guard
- **P**: it stays.
- **CTI**: none: P is inductive because every command keeps it as it is.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: holds at the start.
  - *Consecution (O2)*: every command keeps it.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `ALP-I1/pt-init`; `ALP-I1/pt-step` (generated states);
    `ALP-I1/pt-trace`
  - *Mutants*: `ALP-I1/mu-1` drop the guard; `ALP-I1/mu-2` invert it
  - *Unit*: the edge cases
  - *Integration*: a round trip through the store
  - *Golden*: GS-FLOW-01
  - *Formal*: n/a

---

### ALP-P1 · Holds

- **Kind**: process (alpha, beta)
- **Enforced by**: the protocol
- **P**: it holds.
- **CTI**: a stale cache lets a second writer in.
- **S**: **S1** the cache is fresh.
- **J**: P ∧ S1
- **Proof**:
  - *Init (O1)*: nothing yet.
  - *Consecution (O2)*: each step keeps P and S1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Evidence**:
  - *Property*: `ALP-P1/pt-init`; `ALP-P1/pt-step`; `ALP-P1/pt-trace`
  - *Mutants*: `ALP-P1/mu-1` skip the check; `ALP-P1/mu-2` cache forever
  - *Unit*: one case
  - *Integration*: a race against the database
  - *Golden*: n/a
  - *Formal*: n/a
"""

ALPHA_TASKS = """# Tasks

- [ ] T020 [P] ALP-I1 evidence: property suite and mutants
- [ ] T021 [P] the evidence of
  ALP-P1: property suite and mutants
"""

README = """# Specs

## Invariant registry

| Invariant | Context | Kind | Aggregate or process | Statement |
|---|---|---|---|---|
| ALP-I1 | 001-alpha | aggregate | `Thing` | stays |
| ALP-P1 | 001-alpha | process | alpha, beta | holds |
"""

GOLDEN = """# Golden

| Id | Situation | Tiers | Hard | Soft |
|---|---|---|---|---|
| GS-FLOW-01 | the flow | T0 | ALP-I1 | — |
"""


class CheckInvariantsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.write("specs/001-alpha/spec.md", ALPHA_SPEC)
        self.write("specs/001-alpha/invariants.md", ALPHA_INVARIANTS)
        self.write("specs/001-alpha/tasks.md", ALPHA_TASKS)
        self.write("specs/002-beta/spec.md", BETA_SPEC)
        self.write("specs/002-beta/golden-scenarios.md", GOLDEN)
        self.write("specs/README.md", README)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def replace(self, relative: str, old: str, new: str) -> None:
        path = self.root / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture lacks {old!r}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def errors(self, code: bool = False) -> list[str]:
        report, _, _ = ci.run(self.root, code)
        return report.errors

    def assertError(self, fragment: str, code: bool = False) -> None:
        errors = self.errors(code)
        self.assertTrue(any(fragment in e for e in errors), f"no error containing {fragment!r} in {errors}")

    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(self.errors(), [])

    def test_parses_wrapped_evidence(self) -> None:
        _, invariants, _ = ci.run(self.root)
        first = next(inv for inv in invariants if inv.id == "ALP-I1")
        self.assertIn("ALP-I1/pt-trace", first.subs[("Evidence", "Property")])
        self.assertEqual(first.mutants(), ["1", "2"])

    def test_missing_property_kind(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "`ALP-I1/pt-step` (generated states);", "")
        self.assertError("ALP-I1/pt-step")

    def test_missing_proof_obligation(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "  - *Consecution (O2)*: each step keeps P and S1.\n", "")
        self.assertError("Consecution (O2)")

    def test_cti_none_needs_no_strengthening(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "- **S**: none\n", "- **S**: **S1** something\n")
        self.assertError("**S** must be 'none'")

    def test_cti_needs_strengthening(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "- **J**: P ∧ S1", "- **J**: P")
        self.assertError("**J** must be 'P ∧ ...'")

    def test_one_curated_mutant_is_not_enough(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "; `ALP-I1/mu-2` invert it", "")
        self.assertError("at least two curated mutants")

    def test_integration_evidence_required(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "*Integration*: a race against the database",
                     "*Integration*: n/a")
        self.assertError("*Integration* evidence is required")

    def test_kind_must_match_id(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "- **Kind**: process (alpha, beta)", "- **Kind**: aggregate (x)")
        self.assertError("must start with 'process'")

    def test_registry_must_list_every_invariant(self) -> None:
        self.replace("specs/README.md", "| ALP-P1 | 001-alpha | process | alpha, beta | holds |\n", "")
        self.assertError("registry lacks ALP-P1")

    def test_context_table_must_list_every_invariant(self) -> None:
        self.replace("specs/001-alpha/spec.md", "| process | ALP-P1 | holds |\n", "")
        self.assertError("'Aggregates and invariants' lacks ALP-P1")

    def test_every_invariant_needs_a_task(self) -> None:
        self.replace("specs/001-alpha/tasks.md", "  ALP-P1: property suite and mutants\n", "  property suite\n")
        self.assertError("no task names ALP-P1")

    def test_unknown_golden_scenario(self) -> None:
        self.replace("specs/001-alpha/invariants.md", "*Golden*: GS-FLOW-01", "*Golden*: GS-FLOW-02")
        self.assertError("unknown scenario GS-FLOW-02")

    def test_golden_hard_assertion_names_existing_invariant(self) -> None:
        self.replace("specs/002-beta/golden-scenarios.md", "| T0 | ALP-I1 |", "| T0 | ALP-I7 |")
        self.assertError("unknown invariant ALP-I7")

    def test_unknown_invariant_reference(self) -> None:
        self.replace("specs/001-alpha/spec.md", "| ALP-D1 | do it | because |", "| ALP-D1 | do it | see ALP-P9 |")
        self.assertError("unknown invariant ALP-P9")

    def test_undefined_decision_reference(self) -> None:
        self.replace("specs/002-beta/spec.md", "Downstream (ALP-D1)", "Downstream (ALP-D2)")
        self.assertError("undefined decision ALP-D2")

    def test_relation_must_be_mirrored(self) -> None:
        self.replace("specs/002-beta/spec.md", "| `001-alpha` | Downstream (ALP-D1) | contract |", "| Partner | x | y |")
        self.assertError("lacks the mirror row")

    def test_numbering_without_gaps(self) -> None:
        for relative in ("specs/001-alpha/invariants.md", "specs/001-alpha/spec.md", "specs/001-alpha/tasks.md",
                         "specs/README.md"):
            path = self.root / relative
            path.write_text(path.read_text(encoding="utf-8").replace("ALP-P1", "ALP-P2"), encoding="utf-8")
        self.assertError("not numbered 1..n")

    PATCH = "--- a/src/alpha.py\n+++ b/src/alpha.py\n@@ -1 +1 @@\n-x = 1\n+x = {}\n"

    def test_code_mode_requires_markers_and_patches(self) -> None:
        kinds = ", ".join(f'invariant("ALP-I1", "{kind}")' for kind in ci.CODE_KINDS)
        self.write("tests/property/test_alpha.py", f"# markers: {kinds}\n")
        self.write("src/alpha.py", "x = 1\n")
        self.write("tests/mutants/ALP-I1/mu-1.patch", self.PATCH.format(2))
        self.write("tests/mutants/ALP-I1/mu-2.patch", self.PATCH.format(3))
        errors = self.errors(code=True)
        self.assertFalse(any("ALP-I1" in e for e in errors), errors)
        self.assertTrue(any("invariant('ALP-P1', 'pt-init')" in e for e in errors), errors)
        self.assertTrue(any("ALP-P1/mu-2.patch" in e for e in errors), errors)

    def test_code_mode_reports_a_curated_mutant_patch_that_no_longer_applies(self) -> None:
        """A patch is made against the source of its day: a later edit of the file (even a trimmed blank line at its end) can leave it
        unable to apply, and `run_mutants.py` would then call the mutant BROKEN. The checker says so before the runner does."""
        kinds = ", ".join(f'invariant("ALP-I1", "{kind}")' for kind in ci.CODE_KINDS)
        self.write("tests/property/test_alpha.py", f"# markers: {kinds}\n")
        self.write("src/alpha.py", "x = 1\n")
        self.write("tests/mutants/ALP-I1/mu-1.patch", self.PATCH.format(2))
        self.write("tests/mutants/ALP-I1/mu-2.patch", self.PATCH.format(3))
        self.assertFalse(any("does not apply" in e for e in self.errors(code=True)))
        self.write("src/alpha.py", "x = 7\n")  # the source moved on: both patches expect `x = 1`
        errors = [e for e in self.errors(code=True) if "does not apply" in e]
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(any("ALP-I1/mu-1.patch" in e for e in errors) and any("ALP-I1/mu-2.patch" in e for e in errors), errors)

    def test_an_empty_or_garbled_patch_does_not_apply(self) -> None:
        kinds = ", ".join(f'invariant("ALP-I1", "{kind}")' for kind in ci.CODE_KINDS)
        self.write("tests/property/test_alpha.py", f"# markers: {kinds}\n")
        self.write("src/alpha.py", "x = 1\n")
        self.write("tests/mutants/ALP-I1/mu-1.patch", "")
        self.write("tests/mutants/ALP-I1/mu-2.patch", "not a patch\n")
        self.assertEqual(len([e for e in self.errors(code=True) if "ALP-I1" in e and "does not apply" in e]), 2)

    def test_only_restricts_code_mode_to_the_listed_contexts(self) -> None:
        self.write("tests/property/test_alpha.py", "# no markers yet\n")
        errors = self.errors(code=True)
        self.assertTrue(any("ALP-I1" in e for e in errors), errors)
        report, _, _ = ci.run(self.root, True, frozenset({"BET"}))
        self.assertEqual(report.errors, [])
        report, _, _ = ci.run(self.root, True, frozenset({"ALP"}))
        self.assertEqual(report.errors, errors)
        with self.assertRaises(SystemExit):
            ci.main(["--root", str(self.root), "--only", "ALP"])
        self.assertEqual(ci.main(["--root", str(self.root), "--code", "--only", "BET"]), 0)


if __name__ == "__main__":
    unittest.main()
