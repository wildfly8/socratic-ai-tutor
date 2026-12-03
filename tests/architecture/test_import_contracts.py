"""Architecture rules of the constitution, as tests: import contracts, a stdlib-only domain, permissive licences."""

from __future__ import annotations

import ast
import importlib.metadata as metadata
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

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


# --- Dependency Rule 4: shipped dependencies have permissive licences ----------------------------------------------------

PERMISSIVE = re.compile(
    r"\b(MIT|Apache|BSD|ISC|PSF|Python Software Foundation|MPL|Mozilla Public|HPND|Unlicense|CC0|Zlib)\b", re.IGNORECASE
)
FORBIDDEN = re.compile(r"\b(AGPL|GPL|GNU General Public|GNU Affero|Proprietary|Commercial)\b", re.IGNORECASE)


def _runtime_closure(root_names: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    queue = [re.split(r"[\s;<>=!~\[(]", name, maxsplit=1)[0] for name in root_names]
    while queue:
        name = queue.pop().lower().replace("_", "-")
        if name in seen:
            continue
        try:
            requires = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        seen[name] = None
        for requirement in requires:
            if "extra ==" in requirement:
                continue
            queue.append(re.split(r"[\s;<>=!~\[(]", requirement, maxsplit=1)[0])
    return list(seen)


def _licence_of(name: str) -> str:
    info = metadata.metadata(name)
    parts = [info.get("License-Expression") or "", info.get("License") or ""]
    parts += [c for c in info.get_all("Classifier") or [] if c.startswith("License ::")]
    return " | ".join(p for p in parts if p)


def test_every_shipped_dependency_has_a_permissive_licence() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r"^dependencies = \[(.*?)\]", pyproject, re.DOTALL | re.MULTILINE)
    roots = re.findall(r'"([^"]+)"', block.group(1))
    problems = []
    for name in _runtime_closure(roots):
        licence = _licence_of(name)
        if FORBIDDEN.search(licence) or not PERMISSIVE.search(licence):
            problems.append(f"{name}: {licence or 'no licence information'}")
    assert problems == [], "dependencies outside Dependency Rule 4:\n" + "\n".join(problems)


def test_the_licence_check_would_catch_the_azure_speech_sdk() -> None:
    sdk = "License :: Other/Proprietary License"  # azure-cognitiveservices-speech 1.53.1 (checked 2026-11-28)
    assert FORBIDDEN.search(sdk) and not PERMISSIVE.search(sdk)
