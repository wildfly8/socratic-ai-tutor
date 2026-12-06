"""Architecture rules of the constitution, as tests: import contracts, a stdlib-only domain, permissive licences."""

from __future__ import annotations

import ast
import importlib.metadata as metadata
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.platform.domain.licences import (
    FORBIDDEN,
    PERMISSIVE,
    REQUIRED_FIELDS,
    Distribution,
    check_licences,
    normalise,
    refused,
    requirement_name,
)

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "socratic_ai_tutor"


def test_import_linter_contracts_hold() -> None:
    executable = Path(sys.executable).with_name("lint-imports")
    if not executable.exists():
        pytest.skip("import-linter is not installed (uv sync --extra dev)")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))  # this checkout's code, not an installed copy of it
    result = subprocess.run([str(executable)], cwd=ROOT, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stdout + result.stderr


def _imports(path: Path) -> list[tuple[int, str | None]]:
    """(relative level, module) of every import in a file; level 0 is absolute."""
    found: list[tuple[int, str | None]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((0, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.level, node.module))
    return found


def test_a_domain_package_imports_only_the_standard_library_and_the_shared_kernel() -> None:
    offences = []
    for path in SRC.glob("*/domain/**/*.py"):
        for level, module in _imports(path):
            top = (module or "").split(".")[0]
            if level == 0 and (top in sys.stdlib_module_names or module == "socratic_ai_tutor.shared" or (module or "").startswith("socratic_ai_tutor.shared.")):
                continue
            if level == 1:  # a sibling inside the same domain package
                continue
            offences.append(f"{path.relative_to(ROOT)}: imports {'.' * level}{module}")
    assert offences == [], "\n".join(offences)


def test_the_domain_scan_finds_the_voice_domain() -> None:
    assert list(SRC.glob("voice/domain/connection.py")), "the scan would pass vacuously"


def test_a_vendor_client_is_imported_only_by_an_adapter() -> None:
    offences = []
    for path in SRC.rglob("*.py"):
        if "adapters" in path.relative_to(SRC).parts:
            continue
        for level, module in _imports(path):
            if level == 0 and (module or "").split(".")[0] in {"httpx", "httpcore", "requests", "aiohttp", "websockets"}:
                offences.append(f"{path.relative_to(ROOT)}: imports {module}")
    assert offences == [], "\n".join(offences)


# --- Dependency Rule 4: shipped dependencies have permissive licences, with one named exception list (PLT-D38) ----------------
# The rule itself (the patterns, the entries' checks, each failure) is `platform/domain/licences.py`, tested over invented metadata in
# `tests/unit/platform/test_licences.py`. What is read here is the real closure, from the installed metadata, and the real list.


def _config() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _runtime_closure(root_names: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    queue = list(root_names)
    while queue:
        name = normalise(queue.pop())
        if name in seen:
            continue
        try:
            requires = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        seen[name] = None
        queue.extend(requirement_name(requirement) for requirement in requires if "extra ==" not in requirement)
    return list(seen)


def _licence_of(name: str) -> str:
    info = metadata.metadata(name)
    parts = [info.get("License-Expression") or "", info.get("License") or ""]
    parts += [c for c in info.get_all("Classifier") or [] if c.startswith("License ::")]
    return " | ".join(p for p in parts if p)


def _installed(root_names: list[str]) -> list[Distribution]:
    """The runtime closure of the roots, each distribution with its licence text and the distributions it requires (extras left out)."""
    return [
        Distribution(
            name,
            _licence_of(name),
            frozenset(requirement_name(r) for r in metadata.requires(name) or [] if "extra ==" not in r),
        )
        for name in _runtime_closure(root_names)
    ]


def _roots() -> list[str]:
    return [requirement_name(requirement) for requirement in _config()["project"]["dependencies"]]


def _exceptions() -> list[dict[str, Any]]:
    return list(_config()["tool"]["socratic_ai_tutor"]["gate"]["licence_exceptions"])


def test_every_shipped_dependency_has_a_permissive_licence() -> None:
    closure = _installed(_roots())
    licences = {d.name: d.licence for d in closure}
    problems = check_licences(closure, _exceptions())
    shown = [f"{problem}: {licences.get(problem.split(':')[1], '') or 'no licence information'}" for problem in problems]
    assert problems == (), "dependencies outside Dependency Rule 4 and its named exceptions (PLT-D38):\n" + "\n".join(shown)


def test_the_closure_is_not_empty_so_the_licence_check_is_not_vacuous() -> None:
    names = {d.name for d in _installed(_roots())}
    assert {"httpx", "fastapi", "langgraph", "langgraph-checkpoint-postgres", "psycopg", "psycopg-pool", "langchain-core", "langsmith"} <= names
    assert len(names) >= 40


def test_the_rule_refuses_exactly_the_two_distributions_that_the_list_names() -> None:
    """SC-PLT-12: the gate passes on the real closure with exactly the two listed exceptions: these are the only two that it refuses."""
    assert refused(_installed(_roots())) == {"psycopg", "psycopg-pool"}
    assert {normalise(entry["distribution"]) for entry in _exceptions()} == {"psycopg", "psycopg-pool"}


def test_the_named_exception_list_holds_the_two_entries_of_the_decision_and_nothing_else() -> None:
    """PLT-D38: the list is the owner's decision (2026-12-03) for the `psycopg` family, not an agent's to widen: a third entry, a
    changed licence, parent or decision fails here until the owner's decision and the constitution say so."""
    entries = _exceptions()
    assert [(e["distribution"], e["licence"], e["parent"], e["decision"]) for e in entries] == [
        ("psycopg", "LGPL-3.0-only", "langgraph-checkpoint-postgres", "PLT-D38"),
        ("psycopg-pool", "LGPL-3.0-only", "langgraph-checkpoint-postgres", "PLT-D38"),
    ]
    for entry in entries:
        assert sorted(entry) == sorted(REQUIRED_FIELDS)
        assert "not distributed" in entry["reason"] and "unmodified" in entry["reason"]
        assert "legal review" in entry["review_condition"] and "owner's own deployments" in entry["review_condition"]
    assert not any(FORBIDDEN.search(entry["licence"]) for entry in entries)  # a GPL or AGPL licence is never on the list


def test_the_licence_check_would_catch_the_azure_speech_sdk() -> None:
    sdk = "License :: Other/Proprietary License"  # azure-cognitiveservices-speech 1.53.1 (checked 2026-11-28)
    assert FORBIDDEN.search(sdk) and not PERMISSIVE.search(sdk)
    closure = [Distribution("app", "MIT", frozenset({"azure-cognitiveservices-speech"})), Distribution("azure-cognitiveservices-speech", sdk)]
    assert check_licences(closure, []) == ("unlisted:azure-cognitiveservices-speech",)
