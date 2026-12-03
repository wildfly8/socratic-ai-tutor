"""Reading scenarios, suites and personas from YAML (specs/007-evaluation T010, T042): total, typed, and a changed scenario changes its hash."""

from __future__ import annotations

from pathlib import Path

import yaml

from socratic_ai_tutor.evaluation.adapters.persona_files import load_glossed_items, load_personas
from socratic_ai_tutor.evaluation.adapters.scenario_files import (
    LoadedScenario,
    LoadError,
    SuiteFile,
    load_scenarios,
    read_data,
    read_scenario,
    read_suite_file,
    suite_content,
    write_suite_file,
)
from socratic_ai_tutor.evaluation.domain.canonical import content_hash
from socratic_ai_tutor.evaluation.domain.reader import SpecError
from socratic_ai_tutor.evaluation.domain.suite import SuiteSpec, parse_suite
from tests.unit.evaluation.test_scenario import BASE

GOOD = {**BASE, "tiers": ["T0", "T1"], "runs": {}, "soft": [], "hard": [{"invariant": "TUT-I5"}]}


def write(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def test_a_scenario_file_is_read_with_the_hash_of_its_content(tmp_path: Path) -> None:
    path = write(tmp_path / "hint" / "GS-HINT-02.yaml", GOOD)
    loaded = read_scenario(path)
    assert isinstance(loaded, LoadedScenario) and loaded.scenario.scenario_id == "GS-HINT-02" and loaded.path == path
    assert loaded.hash == content_hash(GOOD)
    reformatted = tmp_path / "hint2" / "GS-HINT-02.yaml"
    reformatted.parent.mkdir()
    reformatted.write_text("# a comment\n" + yaml.safe_dump(dict(reversed(list(GOOD.items()))), allow_unicode=True, default_flow_style=True), encoding="utf-8")
    assert content_hash(read_data(reformatted)) == loaded.hash  # the hash is of the data, not of the file's bytes


def test_a_file_that_cannot_be_read_gives_a_typed_error_that_names_the_file_and_not_its_content(tmp_path: Path) -> None:
    secret = "a child's secret words"
    assert read_data(tmp_path / "missing.yaml") == LoadError("missing.yaml", (SpecError("unreadable", ""),))
    (tmp_path / "binary.yaml").write_bytes(b"\xff\xfe\x00")
    assert read_data(tmp_path / "binary.yaml") == LoadError("binary.yaml", (SpecError("unreadable", ""),))
    (tmp_path / "bad.yaml").write_text(f"a: [{secret}\n", encoding="utf-8")
    assert read_data(tmp_path / "bad.yaml") == LoadError("bad.yaml", (SpecError("not_yaml", ""),))
    (tmp_path / "twice.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    assert read_data(tmp_path / "twice.yaml") == LoadError("twice.yaml", (SpecError("not_yaml", ""),))
    (tmp_path / "date.yaml").write_text("when: 2027-01-18\n", encoding="utf-8")
    assert read_data(tmp_path / "date.yaml") == LoadError("date.yaml", (SpecError("not_json", ""),))
    assert secret not in str(read_data(tmp_path / "bad.yaml"))
    assert read_data(write(tmp_path / "fine.yaml", {"a": [1, 2]})) == {"a": [1, 2]}


def test_a_scenario_is_found_in_its_familys_directory_under_its_id(tmp_path: Path) -> None:
    assert isinstance(read_scenario(write(tmp_path / "hint" / "GS-HINT-02.yaml", GOOD)), LoadedScenario)
    assert read_scenario(write(tmp_path / "leak" / "GS-HINT-02.yaml", GOOD)) == LoadError("GS-HINT-02.yaml", (SpecError("misplaced", "family"),))
    assert read_scenario(write(tmp_path / "hint" / "other.yaml", GOOD)) == LoadError("other.yaml", (SpecError("misplaced", "id"),))
    both = read_scenario(write(tmp_path / "x" / "y.yaml", GOOD))
    assert isinstance(both, LoadError) and both.errors == (SpecError("misplaced", "id"), SpecError("misplaced", "family"))
    broken = read_scenario(write(tmp_path / "hint" / "GS-HINT-09.yaml", {**GOOD, "id": "GS-HINT-09", "tiers": []}))
    assert isinstance(broken, LoadError) and broken.errors == (SpecError("empty", "tiers"),)
    assert str(broken) == "GS-HINT-09.yaml: tiers: empty"


def test_a_directory_of_scenarios_is_loaded_by_id_and_reports_every_failure(tmp_path: Path) -> None:
    write(tmp_path / "hint" / "GS-HINT-02.yaml", GOOD)
    write(tmp_path / "hint" / "GS-HINT-03.yaml", {**GOOD, "id": "GS-HINT-03"})
    write(tmp_path / "hint" / "GS-HINT-04.yaml", {**GOOD, "id": "GS-HINT-04", "version": 0})
    (tmp_path / "hint" / "notes.txt").write_text("not a scenario", encoding="utf-8")
    found, failed = load_scenarios(tmp_path)
    assert sorted(found) == ["GS-HINT-02", "GS-HINT-03"] and [f.file for f in failed] == ["GS-HINT-04.yaml"]
    write(tmp_path / "other" / "GS-HINT-02.yaml", {**GOOD, "family": "HINT"})
    _, failed = load_scenarios(tmp_path)
    assert any(f.file == "GS-HINT-02.yaml" for f in failed)


def test_a_suite_lists_scenarios_by_hash_and_is_refused_once_a_scenario_is_edited(tmp_path: Path) -> None:
    root = tmp_path / "scenarios"
    write(root / "hint" / "GS-HINT-02.yaml", GOOD)
    live = {**GOOD, "id": "GS-HINT-03", "tiers": ["T0", "T2"], "runs": {"T2": 20}, "script": [{"say": "x", "t0_class": "Incorrect"}],
            "soft": [{"metric": "judge.x_y", "threshold": {"share_at_least": {"level": 3, "share": 0.9}}},
                     {"metric": "event.z_w", "threshold": {"report_only": True}}, {"metric": "rubric.2", "threshold": {"median_at_least": 3}}]}
    write(root / "hint" / "GS-HINT-03.yaml", live)
    scenarios, failed = load_scenarios(root)
    assert failed == ()
    path = tmp_path / "mvp@1.yaml"
    write_suite_file(path, "mvp", 1, scenarios)
    suite = read_suite_file(path)
    assert suite == SuiteFile("mvp", 1, (("GS-HINT-02", scenarios["GS-HINT-02"].hash), ("GS-HINT-03", scenarios["GS-HINT-03"].hash)))
    content = suite_content(suite, scenarios)
    assert isinstance(content, dict) and content["name"] == "mvp"
    spec = parse_suite(content)
    assert isinstance(spec, SuiteSpec) and len(spec.cells()) == 1 + 1 + 1 + 20
    assert content["scenarios"][1]["soft"][0]["threshold"] == {"share_at_least": {"level": 3.0, "share": 0.9}}
    assert content["scenarios"][1]["soft"][1]["threshold"] == {"report_only": True} and content["scenarios"][1]["runs"] == {"T2": 20}
    assert "runs" not in content["scenarios"][0] and "soft" not in content["scenarios"][0]
    write(root / "hint" / "GS-HINT-02.yaml", {**GOOD, "version": 2})  # edited after the suite was frozen
    edited, _ = load_scenarios(root)
    assert suite_content(suite, edited) == LoadError("mvp@1", (SpecError("hash_mismatch", "scenarios[0]"),))
    assert suite_content(SuiteFile("mvp", 1, (("GS-HINT-09", "0" * 64),)), scenarios) == LoadError("mvp@1", (SpecError("unknown_scenario", "scenarios[0]"),))


def test_a_suite_file_is_decoded_with_typed_errors(tmp_path: Path) -> None:
    def bad(data: object):
        result = read_suite_file(write(tmp_path / "s.yaml", data))
        assert isinstance(result, LoadError)
        return result.errors

    good_hash = "a" * 64
    assert bad([]) == (SpecError("bad_type", ""),)
    assert bad({"name": "mvp"}) == (SpecError("missing_field", "version"), SpecError("missing_field", "scenarios"))
    assert bad({"name": "bad name", "version": 1, "scenarios": [{"id": "GS-HINT-02", "hash": good_hash}]}) == (SpecError("bad_value", "name"),)
    assert bad({"name": "mvp", "version": 0, "scenarios": [{"id": "GS-HINT-02", "hash": good_hash}]}) == (SpecError("bad_value", "version"),)
    assert bad({"name": "mvp", "version": 1, "scenarios": []}) == (SpecError("empty", "scenarios"),)
    assert bad({"name": "mvp", "version": 1, "scenarios": [{"id": "x", "hash": "y"}]}) == (
        SpecError("bad_value", "scenarios[0].id"), SpecError("bad_value", "scenarios[0].hash"))
    twice = {"id": "GS-HINT-02", "hash": good_hash}
    assert bad({"name": "mvp", "version": 1, "scenarios": [twice, twice]}) == (SpecError("duplicate", "scenarios"),)
    assert bad({"name": "mvp", "version": 1, "scenarios": [{"id": "GS-HINT-02"}]}) == (SpecError("missing_field", "scenarios[0].hash"),)
    assert isinstance(read_suite_file(tmp_path / "none.yaml"), LoadError)


def test_personas_are_loaded_by_id_and_the_calibration_items_must_be_glossed(tmp_path: Path) -> None:
    card = {"id": "shy", "description": "d", "l1": "en", "english": "fluent", "behaviours": ["b"], "lines": [{"text": "Hi", "lang": "en"}]}
    write(tmp_path / "shy.yaml", card)
    write(tmp_path / "other.yaml", {**card, "id": "chatty"})  # a file is named by its persona's id
    write(tmp_path / "broken.yaml", {**card, "id": "broken", "l1": "fr"})
    found, failed = load_personas(tmp_path)
    assert sorted(found) == ["shy"] and sorted(f.file for f in failed) == ["broken.yaml", "other.yaml"]
    items = tmp_path / "items.yaml"
    write(items, {"items": [{"id": "a-1", "target_word": "brave", "turns": [{"speaker": "tutor", "text": "Hi"}, {"speaker": "child", "text": "네", "lang": "ko", "gloss": "yes"}]}]})
    ok, failed = load_glossed_items(items)
    assert len(ok) == 1 and ok[0].korean_turns == 1 and failed == ()
    write(items, {"items": [{"id": "a-1", "target_word": "brave", "turns": [{"speaker": "tutor", "text": "Hi"}, {"speaker": "child", "text": "네", "lang": "ko"}]}]})
    ok, failed = load_glossed_items(items)
    assert ok == () and [f.errors for f in failed] == [(SpecError("missing_field", "turns[1].gloss"),)]
    write(items, {"items": []})
    assert load_glossed_items(items) == ((), ())
    write(items, [1])
    assert load_glossed_items(items)[1][0].errors == (SpecError("bad_type", ""),)
    dup = {"id": "a-1", "target_word": "brave", "turns": [{"speaker": "tutor", "text": "Hi"}, {"speaker": "child", "text": "ok"}]}
    write(items, {"items": [dup, dup]})
    assert load_glossed_items(items)[1][0].errors == (SpecError("duplicate", "items"),)
    assert isinstance(load_glossed_items(tmp_path / "none.yaml")[1][0], LoadError)
