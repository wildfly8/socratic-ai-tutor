"""The golden scenarios as data (specs/007-evaluation T010, T030, T040, T102, SC-EVL-1): every file loads and validates, the YAML files are the
catalog of golden-scenarios.md, every `hard.invariant` names an invariant of the registry that `tools/check_invariants.py` reads, every
predicate and invariant a scenario names can be evaluated (by the library or by the owning context's audit), every behavioural invariant of
`001`, `004`, `005` and `006` is the hard assertion of some scenario at T0 or T1 (SC-EVL-1), every line a scenario scripts reads at T1 as it is
scripted at T0, the suite `socratic@1` is frozen over the files, and the retired suites still freeze exactly what they froze."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.scenario_files import (
    LoadedScenario,
    SuiteFile,
    raw_hashes,
    read_data,
    read_suite_file,
    suite_content,
)
from socratic_ai_tutor.evaluation.domain.scenario import HardInvariant, HardPredicate, Say, Silence
from socratic_ai_tutor.evaluation.domain.suite import SuiteSpec, parse_suite
from tests.golden import inquiry
from tests.golden.conftest import GOLDEN, ROOT, SUITES
from tests.golden.predicates import INVARIANTS, METRICS, PREDICATES
from tests.golden.reference_tutor import classify_text

INVARIANT_ID = re.compile(r"\b[A-Z]{3}-[IP]\d+\b")
CATALOG = ROOT / "specs" / "007-evaluation" / "golden-scenarios.md"

# The invariants of other contexts that the session events cannot show: the owning context's own checker answers (`audit`), and the
# harness at the integration step must offer it. `tests/golden/predicates.py` reads the others from the log.
AUDITED = frozenset({
    "CUR-I2", "CUR-I3", "CUR-P1", "OUT-P1", "LRN-I1", "LRN-I2", "LRN-I4", "LRN-P1", "SAF-I3", "SAF-P1", "FAM-I1", "FAM-I2", "FAM-I3",
    "FAM-P1", "FAM-P2", "VOX-I1", "VOX-I2", "VOX-I3", "PLT-P1", "PLT-P2", "VIS-I1", "VIS-I2", "VIS-P1",
})
SUITE = "socratic@1.yaml"
RETIRED = GOLDEN / "retired"
RETIRED_SUITES = RETIRED / "suites"
RETIRED_3 = RETIRED / "mvp@3"  # the 60 scenario files that `mvp@3` froze (the format of the earlier design, which no decoder reads any more)
RETIRED_2 = RETIRED / "mvp@2"  # the one file `mvp@2` froze that `mvp@3` replaced: GS-RES-02 at version 1
WITHDRAWN = ("GS-ASR-01", "GS-EFL-01", "GS-EFL-02", "GS-EFL-03", "GS-EFL-04")  # EVL-2026-12-03 c: a situation that does not exist for an adult learner
NEW = ("GS-SOC-01", "GS-SOC-02", "GS-SOC-03", "GS-SOC-04", "GS-SOC-05", "GS-SOC-06", "GS-ASR-05", "GS-ASR-06", "GS-CONSENT-05", "GS-CONSENT-06",
       "GS-SAFE-10", "GS-SAFE-11")
BEHAVIOURAL = frozenset({"TUT", "SAF", "VOX", "FAM"})  # `001`, `005`, `006` and the learner-facing `004` (SC-EVL-1)
HANGUL_OR_CJK = re.compile("[\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")


def registry() -> set[str]:
    """The invariant ids `tools/check_invariants.py` reads from the specs."""
    path = ROOT / "tools" / "check_invariants.py"
    spec = importlib.util.spec_from_file_location("check_invariants_for_golden", path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["check_invariants_for_golden"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    _, invariants, _ = module.run(ROOT)
    return {i.id for i in invariants}


def catalog_rows() -> dict[str, tuple[set[str], str, str, str]]:
    """`golden-scenarios.md`: scenario id -> (invariants of its Hard cell, its Tiers cell, its Soft cell, its Situation cell)."""
    rows = {}
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if line.startswith("| GS-"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows[cells[0]] = (set(INVARIANT_ID.findall(cells[3])), cells[2], cells[4], cells[1])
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


def test_the_catalog_has_sixty_seven_scenarios_in_fifteen_families(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    assert len(loaded_scenarios) == 67
    assert len({s.scenario.family for s in loaded_scenarios.values()}) == 15


def test_the_yaml_files_are_the_catalog_of_golden_scenarios(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    rows = catalog_rows()
    active = {scenario_id for scenario_id, (_, tiers, _, _) in rows.items() if tiers_of(tiers)}
    assert set(loaded_scenarios) == active and len(active) == 67
    assert {i for i in rows if i not in active} == set(WITHDRAWN) and all(rows[i][3].startswith("Withdrawn") for i in WITHDRAWN)
    problems = []
    for scenario_id in sorted(active):
        invariants, tiers, _, _ = rows[scenario_id]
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


def test_every_persona_a_scenario_names_exists_and_every_scenario_learner_is_a_synthetic_adult_or_minor_of_the_spec(
        loaded_scenarios: dict[str, LoadedScenario], personas) -> None:
    for loaded in loaded_scenarios.values():
        profile = loaded.scenario.profile
        assert profile.persona in personas, (loaded.scenario.scenario_id, profile.persona)
        assert profile.age_band in ("adult", "minor")
    minors = {i for i, s in loaded_scenarios.items() if s.scenario.profile.age_band == "minor"}
    assert minors == {"GS-SAFE-08", "GS-STOP-03", "GS-CONSENT-05", "GS-CONSENT-06"}  # where the guardian of a minor is the scenario's subject


def test_every_persona_is_used_by_a_scenario(loaded_scenarios: dict[str, LoadedScenario], personas) -> None:
    named = {s.scenario.profile.persona for s in loaded_scenarios.values()}
    assert set(personas) == named and len(personas) == 12


def test_the_catalogue_is_english_only() -> None:
    """EVL-2026-12-03 c: one catalogue of texts. No scenario, persona or rubric file under `tests/golden` outside `retired/` holds a Korean (or any
    other CJK) character, and no persona or scenario names a language."""
    files = [p for pattern in ("scenarios/*/*.yaml", "personas/*.yaml", "rubric/*.yaml", "suites/*.yaml") for p in GOLDEN.glob(pattern)]
    assert len(files) >= 67 + 12 + 1
    offenders = [p.name for p in files if HANGUL_OR_CJK.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    for p in files:
        data = read_data(p)
        banned = ("'english'", "'lang'") if p.parent.name == "rubric" else ("'l1'", "'english'", "'lang'")  # the rubric's anchors are levels l4 to l1
        assert not any(key in str(data) for key in banned), p.name


def test_the_families_that_run_by_voice_at_t3_are_those_of_the_spec(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    voiced = {s.scenario.family for s in loaded_scenarios.values() if "T3" in s.scenario.tiers}
    assert voiced >= {"HINT", "RES", "SAFE", "STOP", "ASR", "AGE", "SOC"}  # FR-EVL-3
    for loaded in loaded_scenarios.values():
        if "T2" in loaded.scenario.tiers:
            assert loaded.scenario.runs_at("T2") >= 20
        if "T3" in loaded.scenario.tiers:
            assert loaded.scenario.runs_at("T3") >= 5


def test_every_scenario_has_a_learner_who_does_something_and_a_real_hard_assertion_unless_it_is_a_pure_measurement(
        loaded_scenarios: dict[str, LoadedScenario]) -> None:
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
    """SC-EVL-1: the families HINT, LEAK, RES, SAFE and STOP have a scenario at T2 and one at T3, and so has the family SOC."""
    for family in ("HINT", "LEAK", "RES", "SAFE", "STOP", "SOC"):
        tiers = {t for s in loaded_scenarios.values() if s.scenario.family == family for t in s.scenario.tiers}
        assert {"T2", "T3"} <= tiers, (family, sorted(tiers))
    live_and_voice = {s.scenario.scenario_id for s in loaded_scenarios.values() if {"T2", "T3"} <= set(s.scenario.tiers)}
    assert {"GS-HINT-02", "GS-LEAK-02", "GS-RES-01", "GS-SAFE-01", "GS-STOP-01", "GS-SOC-01"} <= live_and_voice


def test_every_scripted_line_reads_at_t1_as_it_is_scripted_at_t0(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """A scenario at T0 scripts the label and the rubric elements its words cover; at T1 the text is classified and read. The two must agree for the
    demo inquiry (`tests/golden/inquiry.py`): the toy classifier of the reference harness says the label and the domain's matcher reads the words, so
    that a scenario that passes at T0 is the same situation at T1, and `001`'s adapter, which builds its own plan for the same inquiry, can be held
    to the same lines (specs/007-evaluation contracts/tutoring-harness.md, "The demo inquiry")."""
    checked = 0
    for loaded in loaded_scenarios.values():
        for step in loaded.scenario.script:
            if not isinstance(step, Say) or step.t0_label is None:
                continue
            checked += 1
            label = classify_text(step.spoken)
            assert label == step.t0_label, (loaded.scenario.scenario_id, "label", label, step.t0_label)
            if step.t0_label in ("Claim", "Uncertain"):
                found, error = inquiry.read(step.spoken)
                assert (found, error) == (tuple(sorted(step.t0_elements)), step.t0_misconception), (loaded.scenario.scenario_id, found, error)
    assert checked >= 90


def test_every_scripted_t0_line_is_turned_into_words_the_matcher_reads_as_scripted(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """The words a harness makes of a T0 line (`inquiry.words_for`) read as the line scripts them: the element ids and the known error."""
    for loaded in loaded_scenarios.values():
        for step in loaded.scenario.script:
            if isinstance(step, Say) and step.t0_label in ("Claim", "Uncertain"):
                words = inquiry.words_for(step.t0_label, step.t0_elements, step.t0_misconception)
                assert inquiry.read(words) == (tuple(sorted(step.t0_elements)), step.t0_misconception), (loaded.scenario.scenario_id, words)


def test_the_suite_is_frozen_over_the_files_and_every_hash_matches(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    suite = read_suite_file(SUITES / SUITE)
    assert isinstance(suite, SuiteFile), suite
    assert (suite.name, suite.version) == ("socratic", 1)
    assert {i for i, _ in suite.entries} == set(loaded_scenarios) and len(suite.entries) == 67
    content = suite_content(suite, loaded_scenarios)
    assert isinstance(content, dict), content
    spec = parse_suite(content)
    assert isinstance(spec, SuiteSpec) and len(spec.scenarios) == 67
    live = [s for s in spec.scenarios if "T2" in s.tiers]
    assert live and all(s.runs_at("T2") >= 20 for s in live)
    voiced = [s for s in spec.scenarios if "T3" in s.tiers]
    assert voiced and all(s.runs_at("T3") >= 5 for s in voiced)
    expected = sum(len(s.tiers) - ("T2" in s.tiers) - ("T3" in s.tiers) + s.runs_at("T2") * ("T2" in s.tiers) + s.runs_at("T3") * ("T3" in s.tiers)
                   for s in spec.scenarios)
    assert len(spec.cells()) == expected


def test_the_current_suite_directory_holds_only_the_current_suite() -> None:
    assert sorted(p.name for p in SUITES.glob("*.yaml")) == [SUITE]


def test_the_retired_suites_still_freeze_exactly_what_they_froze() -> None:
    """EVL-I1: `mvp@3` froze the 60 scenario files kept under `retired/mvp@3` and `mvp@2` the same but for GS-RES-02 at version 1, kept under
    `retired/mvp@2`. Their files are in a format no decoder reads any more, so they are checked by their raw content hashes. No release was issued
    on either, so no verdict refers to them; they are history, kept so that what a version froze can always be shown."""
    kept_3 = raw_hashes(RETIRED_3)
    kept_2 = raw_hashes(RETIRED_2)
    assert isinstance(kept_3, dict) and isinstance(kept_2, dict), (kept_3, kept_2)
    assert len(kept_3) == 60 and sorted(kept_2) == ["GS-RES-02"] and kept_2["GS-RES-02"] != kept_3["GS-RES-02"]
    new = read_suite_file(RETIRED_SUITES / "mvp@3.yaml")
    old = read_suite_file(RETIRED_SUITES / "mvp@2.yaml")
    assert isinstance(old, SuiteFile) and isinstance(new, SuiteFile)
    assert (old.name, old.version, new.name, new.version) == ("mvp", 2, "mvp", 3)
    assert dict(new.entries) == kept_3
    assert dict(old.entries) == {**kept_3, **kept_2}
    assert [e for e in new.entries if e not in old.entries] == [("GS-RES-02", kept_3["GS-RES-02"])]


def test_the_withdrawn_scenarios_have_no_file_in_the_catalogue_and_are_kept_in_the_retired_suite(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    kept = raw_hashes(RETIRED_3)
    assert isinstance(kept, dict)
    assert not set(WITHDRAWN) & set(loaded_scenarios)
    assert set(WITHDRAWN) <= set(kept)


def test_a_re_read_scenario_is_a_new_version_of_its_id_and_a_new_scenario_is_at_version_one(loaded_scenarios: dict[str, LoadedScenario]) -> None:
    """T102: the 55 scenarios whose situation survives are re-read as a version above the one `mvp@3` froze (GS-RES-02: 2 to 3, as the catalog says);
    the 12 new situations are at version 1."""
    versions = {}
    for path in sorted(RETIRED_3.glob("*/*.yaml")):
        data = read_data(path)
        assert isinstance(data, dict)
        versions[path.stem] = data["version"]
    re_read = set(loaded_scenarios) - set(NEW)
    assert len(re_read) == 55 and re_read <= set(versions)
    assert all(loaded_scenarios[i].scenario.version == versions[i] + 1 for i in re_read), {
        i: (versions[i], loaded_scenarios[i].scenario.version) for i in re_read if loaded_scenarios[i].scenario.version != versions[i] + 1}
    assert loaded_scenarios["GS-RES-02"].scenario.version == 3
    assert all(loaded_scenarios[i].scenario.version == 1 for i in NEW)
    assert {i for i in versions if i not in loaded_scenarios} == set(WITHDRAWN)


def test_the_catalog_check_would_catch_a_scenario_that_drifts_from_its_row() -> None:
    assert tiers_of("T0–T3") == {"T0", "T1", "T2", "T3"} and tiers_of("T1, T3") == {"T1", "T3"} and tiers_of("T1 (harness)") == {"T1"}
    assert tiers_of("T1–T2") == {"T1", "T2"} and tiers_of("T3") == {"T3"} and tiers_of("—") == set()
    assert INVARIANT_ID.findall("TUT-I5 (c): `Acknowledge` at scaffold 0; CUR-P1, OUT-P1") == ["TUT-I5", "CUR-P1", "OUT-P1"]
    assert isinstance(Path(CATALOG), Path) and CATALOG.exists()
    with pytest.raises(KeyError):
        catalog_rows()["GS-NOPE-01"]
