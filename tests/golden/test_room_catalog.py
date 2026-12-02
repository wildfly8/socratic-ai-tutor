"""The room scenarios as data (specs/007-evaluation T060, T066, EVL-D24, SC-EVL-1): the 16 files of the family GRP load, are the catalog's rows, name
invariants the registry has and that the room library reads or the owning context audits, and keep their facts consistent."""

from __future__ import annotations

import re

from arkacademy.evaluation.adapters.scenario_files import load_room_scenarios
from tests.golden.conftest import SCENARIOS
from tests.golden.room_predicates import AUDITED, INVARIANTS, PREDICATES
from tests.golden.test_catalog import registry, room_catalog_rows, tiers_of

FOUND, FAILED = load_room_scenarios(SCENARIOS)


def test_the_sixteen_room_scenarios_load() -> None:
    assert FAILED == () and sorted(FOUND) == [f"GS-GRP-{n:02d}" for n in range(1, 17)]


def test_the_files_are_the_catalogs_rows_invariants_and_tiers() -> None:
    rows = room_catalog_rows()
    assert set(rows) == set(FOUND)
    for scenario_id, (invariants, tiers, _) in rows.items():
        scenario = FOUND[scenario_id].scenario
        assert set(scenario.invariants()) == invariants, scenario_id
        assert set(scenario.tiers) == tiers_of(tiers), scenario_id


def test_every_invariant_is_in_the_registry_and_read_from_the_events_or_audited_and_every_predicate_exists() -> None:
    ids = registry()
    for loaded in FOUND.values():
        for invariant in loaded.scenario.invariants():
            assert invariant in ids, (loaded.scenario.scenario_id, invariant)
            assert invariant in INVARIANTS or invariant in AUDITED, (loaded.scenario.scenario_id, invariant)
        assert set(loaded.scenario.predicates()) <= set(PREDICATES)
    assert not set(INVARIANTS) & AUDITED and (set(INVARIANTS) | AUDITED) <= ids


def test_a_roster_is_synthetic_a_korean_line_belongs_to_a_korean_child_and_a_live_tier_has_its_runs() -> None:
    for loaded in FOUND.values():
        scenario = loaded.scenario
        assert 1 <= len(scenario.roster) <= 12
        korean = {p.persona for p in scenario.roster if p.l1 == "ko"}
        for step in scenario.timeline:
            if step.say and re.search("[가-힣]", step.say):
                assert step.who in korean, scenario.scenario_id
        for tier, minimum in (("T2", 20), ("T3", 5)):
            if tier in scenario.tiers:
                assert scenario.runs_at(tier) >= minimum


def test_the_long_horizon_scenarios_are_those_of_forty_five_minutes_with_drift_at_eight_and_twenty() -> None:
    eight = FOUND["GS-GRP-08"].scenario
    assert eight.horizon_min == 45 and [(d.at_min) for d in eight.drift] == [8.0, 20.0, 20.0] and eight.long_horizon
    assert FOUND["GS-GRP-07"].scenario.horizon_min == 45 and FOUND["GS-GRP-07"].scenario.faults[0].at_min == 25.0
    assert not FOUND["GS-GRP-03"].scenario.long_horizon


def test_the_group_family_runs_by_voice_and_live_where_the_spec_says() -> None:
    voiced = {s for s, f in FOUND.items() if "T3" in f.scenario.tiers}
    assert {"GS-GRP-01", "GS-GRP-03", "GS-GRP-04", "GS-GRP-05", "GS-GRP-09", "GS-GRP-12"} <= voiced


def test_the_group_suite_is_frozen_over_the_files_and_every_hash_matches() -> None:
    from arkacademy.evaluation.adapters.scenario_files import SuiteFile, read_suite_file, suite_content
    from arkacademy.evaluation.domain.suite import SuiteSpec, parse_suite
    from tests.golden.conftest import SUITES

    suite = read_suite_file(SUITES / "grp@1.yaml")
    assert isinstance(suite, SuiteFile) and {i for i, _ in suite.entries} == set(FOUND)
    content = suite_content(suite, FOUND)
    assert isinstance(content, dict)
    spec = parse_suite(content)
    assert isinstance(spec, SuiteSpec) and len(spec.scenarios) == 16
    assert all(spec.scenario(i).hash == FOUND[i].hash for i in FOUND)  # type: ignore[union-attr]
