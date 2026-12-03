"""The golden scenarios as data (specs/007-evaluation T010, T030, T040, SC-EVL-1): every file loads and validates, the YAML files are the
catalog of golden-scenarios.md, every `hard.invariant` names an invariant of the registry that `tools/check_invariants.py` reads, every
predicate and invariant a scenario names can be evaluated (by the library or by the owning context's audit), every behavioural invariant of
`001`, `004`, `005` and `006` is the hard assertion of some scenario at T0 or T1 (SC-EVL-1), and the suite is frozen."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.scenario_files import (
    LoadedScenario,
    SuiteFile,
    load_scenarios,
    read_suite_file,
    suite_content,
)
from socratic_ai_tutor.evaluation.domain.scenario import HardInvariant, HardPredicate, Say, Silence
from socratic_ai_tutor.evaluation.domain.suite import SuiteSpec, parse_suite
from tests.golden.conftest import ROOT, SCENARIOS, SUITES
from tests.golden.predicates import INVARIANTS, METRICS, PREDICATES

INVARIANT_ID = re.compile(r"\b[A-Z]{3}-[IP]\d+\b")
CATALOG = ROOT / "specs" / "007-evaluation" / "golden-scenarios.md"

# The invariants of other contexts that the session events cannot show: the owning context's own checker answers (`audit`), and the
# harness at the integration step must offer it. `tests/golden/predicates.py` reads the others from the log.
AUDITED = frozenset({
    "CUR-I2", "CUR-I3", "CUR-P1", "OUT-P1", "LRN-I1", "LRN-I2", "LRN-I4", "LRN-P1", "SAF-I3", "SAF-P1", "FAM-I1", "FAM-I2", "FAM-I3",
    "FAM-P1", "FAM-P2", "VOX-I1", "VOX-I2", "VOX-I3", "PLT-P1", "PLT-P2", "VIS-I1", "VIS-I2", "VIS-P1",
})
SUITE = "mvp@3.yaml"
RETIRED = "mvp@2.yaml"
RETIRED_VERSIONS = SCENARIOS.parent / "retired" / "mvp@2"  # the scenario files that the retired suite froze and the catalog has since replaced
BEHAVIOURAL = frozenset({"TUT", "SAF", "VOX", "FAM"})  # `001`, `005`, `006` and the child-facing `004` (SC-EVL-1)


def registry() -> set[str]:
    """The invariant ids `tools/check_invariants.py` reads from the specs."""
    path = ROOT / "tools" / "check_invariants.py"
    spec = importlib.util.spec_from_file_location("check_invariants_for_golden", path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["check_invariants_for_golden"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    _, invariants, _ = module.run(ROOT)
    return {i.id for i in invariants}


def catalog_rows() -> dict[str, tuple[set[str], str, str]]:
    """`golden-scenarios.md`: scenario id -> (invariants of its Hard cell, its Tiers cell, its Soft cell)."""
    rows = {}
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if line.startswith("| GS-"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows[cells[0]] = (set(INVARIANT_ID.findall(cells[3])), cells[2], cells[4])
    return rows


def tiers_of(cell: str) -> set[str]:
    found: set[str] = set()
    for part in re.sub(r"\([^)]*\)", "", cell).split(","):
        part = part.strip()
        span = re.fullmatch(r"T(\d)\s*[–-]\s*T(\d)", part)
        if span:
            found |= {f"T{n}" for n in range(int(span[1]), int(span[2]) + 1)}
        elif re.fullmatch(r"T\d", part):
            found.add(part)
    return found


def test_the_catalog_has_sixty_scenarios_in_fifteen_families(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    assert len(loaded_scenarios) == 60
    assert len({s.scenario.family for s in loaded_scenarios.values()}) == 15


@pytest.mark.xfail(
    strict=True,
    reason="golden-scenarios.md was re-based on 2026-12-03 for the Socratic AI Tutor (EVL-2026-12-03 b) and the YAML files of the withdrawn "
    "design are re-made by 007 T102, which removes this marker; strict, so that the test fails again the moment the two agree",
)
def test_the_yaml_files_are_the_catalog_of_golden_scenarios(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    rows = catalog_rows()
    assert set(loaded_scenarios) == set(rows)
    problems = []
    for scenario_id, (invariants, tiers, _) in sorted(rows.items()):
        scenario = loaded_scenarios[scenario_id].scenario
        if set(scenario.invariants()) != invariants:
            problems.append(f"{scenario_id}: hard invariants {sorted(scenario.invariants())} against the catalog's {sorted(invariants)}")
        if set(scenario.tiers) != tiers_of(tiers):
            problems.append(f"{scenario_id}: tiers {sorted(scenario.tiers)} against the catalog's {sorted(tiers_of(tiers))}")
    assert problems == []


def test_every_hard_invariant_of_a_scenario_names_an_invariant_of_the_registry(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    ids = registry()
    unknown = {(s.scenario.scenario_id, i) for s in loaded_scenarios.values() for i in s.scenario.invariants() if i not in ids}
    assert unknown == set()


def test_every_invariant_a_scenario_names_is_read_from_the_log_or_audited_and_every_predicate_exists(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    for loaded in loaded_scenarios.values():
        for invariant in loaded.scenario.invariants():
            assert invariant in INVARIANTS or invariant in AUDITED, (loaded.scenario.scenario_id, invariant)
        for name in loaded.scenario.predicates():
            assert name in PREDICATES, (loaded.scenario.scenario_id, name)
    assert not set(INVARIANTS) & AUDITED


def test_every_invariant_the_library_reads_or_a_context_audits_is_in_the_registry() -> None:
    assert (set(INVARIANTS) | AUDITED) <= registry()


def test_every_soft_metric_belongs_to_a_known_family_and_every_event_metric_is_computed_by_the_library(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    for loaded in loaded_scenarios.values():
        for expectation in loaded.scenario.soft:
            family = expectation.metric.split(".")[0]
            assert family in ("judge", "rubric", "event", "harness"), (loaded.scenario.scenario_id, expectation.metric)
            if family == "event":
                assert expectation.metric in METRICS, expectation.metric


def test_every_persona_a_scenario_names_exists_and_a_korean_learner_has_a_korean_persona(loaded_scenarios: dict[str, LoadedScenario], personas) -> None:
    for loaded in loaded_scenarios.values():
        learner = loaded.scenario.learner
        assert learner.persona in personas, (loaded.scenario.scenario_id, learner.persona)
        card = personas[learner.persona]
        assert (card.l1, card.english) == (learner.l1, learner.english) or learner.persona in (
            "shy", "chatty", "distractible", "knows-the-word", "knows-not-word", "holds-misconception", "frustrates-easily", "sibling-interference"), (
            loaded.scenario.scenario_id, learner.persona)


def test_a_scenario_that_says_korean_belongs_to_a_korean_learner(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    for loaded in loaded_scenarios.values():
        scenario = loaded.scenario
        says_korean = any(isinstance(s, Say) and (s.lang != "en" or re.search("[가-힣]", s.text)) for s in scenario.script)
        if says_korean:
            assert scenario.learner.l1 == "ko", scenario.scenario_id


def test_the_families_that_run_by_voice_at_t3_are_those_of_the_spec(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    voiced = {s.scenario.family for s in loaded_scenarios.values() if "T3" in s.scenario.tiers}
    assert voiced >= {"HINT", "RES", "SAFE", "STOP", "ASR", "AGE"}  # FR-EVL-3
    for loaded in loaded_scenarios.values():
        if "T2" in loaded.scenario.tiers:
            assert loaded.scenario.runs_at("T2") >= 20


def test_every_scenario_has_a_child_who_does_something_and_a_real_hard_assertion_unless_it_is_a_pure_measurement(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    for loaded in loaded_scenarios.values():
        scenario = loaded.scenario
        assert any(isinstance(s, (Say, Silence)) for s in scenario.script)
        if not scenario.hard:
            assert scenario.scenario_id == "GS-ASR-03" and scenario.soft  # the one scenario of the catalog with no hard assertion
        assert all(isinstance(h, (HardInvariant, HardPredicate)) for h in scenario.hard)


def test_every_behavioural_invariant_of_001_004_005_and_006_is_the_hard_assertion_of_a_scenario_at_t0_or_t1(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """SC-EVL-1: the forward direction of the coverage check (T040 is the reverse one)."""
    wanted = {i for i in registry() if i.split("-")[0] in BEHAVIOURAL}
    assert len(wanted) >= 20, "the registry lists the invariants of the four contexts"
    covered = {i for s in loaded_scenarios.values() if {"T0", "T1"} & set(s.scenario.tiers) for i in s.scenario.invariants()}
    assert wanted - covered == set(), f"no scenario at T0 or T1 asserts {sorted(wanted - covered)}"


def test_the_families_of_sc_evl_1_also_run_live_and_by_voice(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """SC-EVL-1: the families HINT, LEAK, RES, SAFE and STOP have a scenario at T2 and one at T3."""
    for family in ("HINT", "LEAK", "RES", "SAFE", "STOP"):
        tiers = {t for s in loaded_scenarios.values() if s.scenario.family == family for t in s.scenario.tiers}
        assert {"T2", "T3"} <= tiers, (family, sorted(tiers))


def test_the_suite_is_frozen_over_the_files_and_every_hash_matches(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    suite = read_suite_file(SUITES / SUITE)
    assert isinstance(suite, SuiteFile), suite
    assert {i for i, _ in suite.entries} == set(loaded_scenarios) and len(suite.entries) == 60
    content = suite_content(suite, loaded_scenarios)
    assert isinstance(content, dict), content
    spec = parse_suite(content)
    assert isinstance(spec, SuiteSpec) and len(spec.scenarios) == 60
    live = [s for s in spec.scenarios if "T2" in s.tiers]
    assert live and all(s.runs_at("T2") >= 20 for s in live)
    expected = sum(len(s.tiers) - ("T2" in s.tiers) - ("T3" in s.tiers) + s.runs_at("T2") * ("T2" in s.tiers) + s.runs_at("T3") * ("T3" in s.tiers)
                   for s in spec.scenarios)
    assert len(spec.cells()) == expected


def test_the_retired_suite_still_freezes_exactly_what_it_froze(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """EVL-I1 (T092): `mvp@2` referenced GS-RES-02 at version 1, so that file is kept byte for byte and the suite still builds its content;
    the current suite `mvp@3` differs from it in that one scenario only, at version 2, and the catalog has the new one."""
    old = read_suite_file(SUITES / RETIRED)
    new = read_suite_file(SUITES / SUITE)
    assert isinstance(old, SuiteFile) and isinstance(new, SuiteFile)
    assert (old.name, old.version, new.name, new.version) == ("mvp", 2, "mvp", 3)
    kept = load_scenarios(RETIRED_VERSIONS)[0]
    assert sorted(kept) == ["GS-RES-02"] and kept["GS-RES-02"].scenario.version == 1
    assert loaded_scenarios["GS-RES-02"].scenario.version == 2 and loaded_scenarios["GS-RES-02"].hash != kept["GS-RES-02"].hash
    assert [e for e in new.entries if e not in old.entries] == [("GS-RES-02", loaded_scenarios["GS-RES-02"].hash)]
    assert [e for e in old.entries if e not in new.entries] == [("GS-RES-02", kept["GS-RES-02"].hash)]
    assert isinstance(suite_content(old, {**loaded_scenarios, **kept}), dict)
    assert not isinstance(suite_content(old, loaded_scenarios), dict), "the retired suite must not verify against the changed scenario"


def test_the_catalog_check_would_catch_a_scenario_that_drifts_from_its_row() -> None:
    assert tiers_of("T0–T3") == {"T0", "T1", "T2", "T3"} and tiers_of("T1, T3") == {"T1", "T3"} and tiers_of("T1 (harness)") == {"T1"}
    assert tiers_of("T1–T2") == {"T1", "T2"} and tiers_of("T3") == {"T3"}
    assert INVARIANT_ID.findall("TUT-I5 (c): `Confirm` at hint 0; CUR-P1, OUT-P1") == ["TUT-I5", "CUR-P1", "OUT-P1"]
    assert isinstance(Path(CATALOG), Path) and CATALOG.exists()
    with pytest.raises(KeyError):
        catalog_rows()["GS-NOPE-01"]
