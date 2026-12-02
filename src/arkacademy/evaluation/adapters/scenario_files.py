"""Reading the golden scenarios and suites from their YAML files (specs/007-evaluation T010; contracts/scenario-format.md).

`tests/golden/scenarios/<family>/<id>.yaml` holds one scenario each; `tests/golden/suites/<name>@<version>.yaml` lists a suite's
scenario ids and the content hashes they were frozen under. The hash of a scenario is the SHA-256 of the canonical JSON of its parsed
data, so reformatting a file changes nothing and editing it changes the hash: a suite whose listed hash no longer matches its
scenario is refused (EVL-I1: a version a run references never changes; a changed scenario is a new suite version).

Reading is total: a file that cannot be read, is not YAML, repeats a key or holds a value JSON cannot hold gives typed errors
that name the file and the schema's paths, never what the file says (a scenario may hold a Korean line or a persona's words).
PyYAML (MIT) is used with its safe loader only; no type stubs are installed for it, so its import carries a `type: ignore` until
the platform's mypy configuration has an override for `yaml`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from arkacademy.evaluation.domain.canonical import content_hash, is_json
from arkacademy.evaluation.domain.reader import Invalid, Reader, SpecError, join
from arkacademy.evaluation.domain.room_scenario import RoomScenario, parse_room_scenario
from arkacademy.evaluation.domain.scenario import Scenario, parse_scenario
from arkacademy.evaluation.domain.suite import SCENARIO_ID, SHA256, parse_suite


@dataclass(frozen=True)
class LoadedScenario:
    scenario: Scenario
    hash: str
    path: Path


@dataclass(frozen=True)
class LoadError:
    """Why a file could not be loaded: the file's name and the typed errors, no content."""

    file: str
    errors: tuple[SpecError, ...]

    def __str__(self) -> str:
        return f"{self.file}: " + ", ".join(str(e) for e in self.errors)


class _Loader(yaml.SafeLoader):
    """The safe loader, refusing a key that appears twice in one mapping (PyYAML keeps the last and says nothing)."""


def _mapping(loader: _Loader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    keys = [loader.construct_object(key, deep=deep) for key, _ in node.value]
    if len(keys) != len(set(map(repr, keys))):
        raise yaml.constructor.ConstructorError(None, None, "a key is repeated", node.start_mark)
    return loader.construct_mapping(node, deep)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def read_data(path: Path) -> Any | LoadError:
    """The plain data of a YAML file, or a typed error: unreadable, not YAML, a repeated key, or not plain JSON."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return LoadError(path.name, (SpecError("unreadable", ""),))
    try:
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError:
        return LoadError(path.name, (SpecError("not_yaml", ""),))
    if not is_json(data):
        return LoadError(path.name, (SpecError("not_json", ""),))
    return data


ROOM_FAMILY_DIR = "grp"


@dataclass(frozen=True)
class LoadedRoomScenario:
    scenario: RoomScenario
    hash: str
    path: Path


def read_room_scenario(path: Path) -> LoadedRoomScenario | LoadError:
    data = read_data(path)
    if isinstance(data, LoadError):
        return data
    scenario = parse_room_scenario(data)
    if isinstance(scenario, Invalid):
        return LoadError(path.name, scenario.errors)
    errors: list[SpecError] = []
    if path.stem != scenario.scenario_id:
        errors.append(SpecError("misplaced", "id"))
    if path.parent.name != ROOM_FAMILY_DIR:
        errors.append(SpecError("misplaced", "family"))
    if errors:
        return LoadError(path.name, tuple(errors))
    return LoadedRoomScenario(scenario, content_hash(data), path)


def load_room_scenarios(root: Path) -> tuple[dict[str, LoadedRoomScenario], tuple[LoadError, ...]]:
    """Every room scenario under `root/grp/` by id, and every file that failed."""
    found: dict[str, LoadedRoomScenario] = {}
    failed: list[LoadError] = []
    for path in sorted((root / ROOM_FAMILY_DIR).glob("*.yaml")):
        loaded = read_room_scenario(path)
        if isinstance(loaded, LoadError):
            failed.append(loaded)
        elif loaded.scenario.scenario_id in found:
            failed.append(LoadError(path.name, (SpecError("duplicate", "id"),)))
        else:
            found[loaded.scenario.scenario_id] = loaded
    return found, tuple(failed)


def read_scenario(path: Path) -> LoadedScenario | LoadError:
    data = read_data(path)
    if isinstance(data, LoadError):
        return data
    scenario = parse_scenario(data)
    if isinstance(scenario, Invalid):
        return LoadError(path.name, scenario.errors)
    errors: list[SpecError] = []
    if path.stem != scenario.scenario_id:
        errors.append(SpecError("misplaced", "id"))  # a scenario's file is named by its id
    if path.parent.name != scenario.family.lower():
        errors.append(SpecError("misplaced", "family"))  # and lives in its family's directory
    if errors:
        return LoadError(path.name, tuple(errors))
    return LoadedScenario(scenario, content_hash(data), path)


def load_scenarios(root: Path) -> tuple[dict[str, LoadedScenario], tuple[LoadError, ...]]:
    """Every scenario under `root` (`<family>/<id>.yaml`) by id, and every file that failed. An id found twice is an error."""
    found: dict[str, LoadedScenario] = {}
    failed: list[LoadError] = []
    for path in sorted(root.glob("*/*.yaml")):
        if path.parent.name == ROOM_FAMILY_DIR:
            continue  # room scenarios have a decoder of their own (`load_room_scenarios`)
        loaded = read_scenario(path)
        if isinstance(loaded, LoadError):
            failed.append(loaded)
        elif loaded.scenario.scenario_id in found:
            failed.append(LoadError(path.name, (SpecError("duplicate", "id"),)))
        else:
            found[loaded.scenario.scenario_id] = loaded
    return found, tuple(failed)


# --- suites -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SuiteFile:
    name: str
    version: int
    entries: tuple[tuple[str, str], ...]  # (scenario id, content hash), in order


def read_suite_file(path: Path) -> SuiteFile | LoadError:
    data = read_data(path)
    if isinstance(data, LoadError):
        return data
    reader = Reader()
    body = reader.obj(data, "", required=("name", "version", "scenarios"))
    entries: list[tuple[str, str]] = []
    name = version = None
    if body is not None:
        name = reader.text(body["name"], "name", pattern=r"[A-Za-z0-9_.-]{1,60}") if "name" in body else None
        version = reader.integer(body["version"], "version", minimum=1) if "version" in body else None
        raw_scenarios = (reader.items(body["scenarios"], "scenarios", min_items=1, max_items=500) or []) if "scenarios" in body else []
        for index, raw in enumerate(raw_scenarios):
            item = reader.obj(raw, join("scenarios", index), required=("id", "hash"))
            if item is None or "id" not in item or "hash" not in item:
                continue
            scenario_id = reader.text(item["id"], join(join("scenarios", index), "id"), pattern=SCENARIO_ID)
            digest = reader.text(item["hash"], join(join("scenarios", index), "hash"), pattern=SHA256)
            if scenario_id is not None and digest is not None:
                entries.append((scenario_id, digest))
        reader.unique([i for i, _ in entries], "scenarios")
    if reader.errors or name is None or version is None:
        return LoadError(path.name, tuple(reader.errors))
    return SuiteFile(name, version, tuple(entries))


def suite_content(suite: SuiteFile, scenarios: Mapping[str, Any]) -> dict[str, Any] | LoadError:
    """The content of the frozen `suite` artifact for a suite file: each listed scenario with its hash, tiers, run counts and soft
    expectations, read from the scenario itself. A scenario the suite lists but the directory lacks, or whose content no longer has
    the listed hash, is refused; the result must be a suite the decoder reads."""
    errors: list[SpecError] = []
    listed: list[dict[str, Any]] = []
    for index, (scenario_id, digest) in enumerate(suite.entries):
        loaded = scenarios.get(scenario_id)
        if loaded is None:
            errors.append(SpecError("unknown_scenario", join("scenarios", index)))
            continue
        if loaded.hash != digest:
            errors.append(SpecError("hash_mismatch", join("scenarios", index)))  # edited after the suite was frozen: a new suite version
            continue
        scenario = loaded.scenario
        entry: dict[str, Any] = {"id": scenario_id, "hash": digest, "tiers": list(scenario.tiers)}
        if scenario.runs:
            entry["runs"] = dict(scenario.runs)
        if scenario.soft:
            entry["soft"] = [{"metric": e.metric, "threshold": _threshold_data(e)} for e in scenario.soft]
        listed.append(entry)
    if errors:
        return LoadError(f"{suite.name}@{suite.version}", tuple(errors))
    content = {"name": suite.name, "scenarios": listed}
    checked = parse_suite(content)
    if isinstance(checked, Invalid):
        return LoadError(f"{suite.name}@{suite.version}", checked.errors)
    return content


def _threshold_data(expectation: Any) -> dict[str, Any]:
    threshold = expectation.threshold
    if threshold.kind == "share_at_least":
        return {"share_at_least": {"level": threshold.level, "share": threshold.value}}
    if threshold.kind == "report_only":
        return {"report_only": True}
    return {threshold.kind: threshold.value}


def write_suite_file(path: Path, name: str, version: int, scenarios: Mapping[str, LoadedScenario]) -> None:
    """Freeze the current content of `scenarios` as a suite file (listing every id and its hash, in id order)."""
    lines = [f"name: {name}", f"version: {version}", "scenarios:"]
    for scenario_id in sorted(scenarios):
        lines.append(f"  - {{id: {scenario_id}, hash: {scenarios[scenario_id].hash}}}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
