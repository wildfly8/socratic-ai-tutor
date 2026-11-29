"""Dependency Rule 4 for the talk screen's npm closure (006-voice T035; constitution, Dependency Rules).

`web/tools/check-licences.mjs` walks the installed packages of `web/` (production and development) and fails on a licence
outside MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, 0BSD, CC0-1.0, BlueOak-1.0.0, MPL-2.0 and Python-2.0, and on a
licence that is unknown. These tests run it on the real install and on invented packages that it must refuse.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
CHECKER = WEB / "tools" / "check-licences.mjs"
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
needs_install = pytest.mark.skipif(not (WEB / "node_modules").is_dir(), reason="web/node_modules is missing: run `npm ci` in web/")


def run_checker(*arguments: str) -> subprocess.CompletedProcess[str]:
    assert NODE is not None
    return subprocess.run([NODE, str(CHECKER), *arguments], capture_output=True, text=True, timeout=120)


def package(root: Path, name: str, manifest: dict | None) -> None:
    folder = root / "node_modules" / name
    folder.mkdir(parents=True)
    if manifest is not None:
        (folder / "package.json").write_text(json.dumps({"name": name, "version": "1.0.0", **manifest}), encoding="utf-8")


@needs_node
@needs_install
def test_every_package_installed_for_the_talk_screen_has_a_licence_the_constitution_allows() -> None:
    result = run_checker("--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["problems"] == []
    assert report["packages"] > 50, "the walk would pass vacuously"
    assert "MIT" in report["licences"]


@needs_node
@needs_install
def test_the_checker_prints_a_summary_a_person_can_read() -> None:
    result = run_checker()
    assert result.returncode == 0
    assert "ok: every licence is on the list" in result.stdout
    assert "MIT" in result.stdout


@needs_node
def test_the_checker_passes_each_licence_on_the_list_and_refuses_everything_else(tmp_path: Path) -> None:
    allowed = {
        "mit": {"license": "MIT"},
        "apache": {"license": "Apache-2.0"},
        "bsd2": {"license": "BSD-2-Clause"},
        "bsd3": {"license": "BSD-3-Clause"},
        "isc": {"license": "ISC"},
        "zero-bsd": {"license": "0BSD"},
        "cc0": {"license": "CC0-1.0"},
        "blue-oak": {"license": "BlueOak-1.0.0"},
        "mpl": {"license": "MPL-2.0"},
        "python": {"license": "Python-2.0"},
        "dual": {"license": "(MIT OR GPL-3.0)"},
        "exception": {"license": "Apache-2.0 WITH LLVM-exception"},
        "legacy-object": {"license": {"type": "MIT", "url": "https://example.test"}},
        "legacy-list": {"licenses": [{"type": "MIT"}, {"type": "GPL-2.0"}]},
    }
    refused = {
        "gpl": {"license": "GPL-3.0"},
        "agpl": {"license": "AGPL-3.0-only"},
        "lgpl": {"license": "LGPL-3.0"},
        "both": {"license": "(MIT AND GPL-3.0)"},
        "creative-commons": {"license": "CC-BY-4.0"},
        "proprietary": {"license": "SEE LICENSE IN LICENSE.txt"},
        "unlicensed": {"license": "UNLICENSED"},
        "bsd-alone": {"license": "BSD"},
        "invented": {"license": "Apache2"},
        "broken": {"license": "MIT OR"},
        "none": {},
        "number": {"license": 7},
    }
    for name, manifest in {**allowed, **refused}.items():
        package(tmp_path, name, manifest)
    package(tmp_path, "@scope/scoped-gpl", {"license": "GPL-3.0"})  # a scoped package
    package(tmp_path / "node_modules" / "mit", "nested-gpl", {"license": "GPL-3.0"})  # a copy nested inside another package
    (tmp_path / "node_modules" / "no-manifest").mkdir()  # a folder that is not a package is not one

    result = run_checker("--root", str(tmp_path), "--json")
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert {p["name"] for p in report["problems"]} == {*refused, "@scope/scoped-gpl", "nested-gpl"}
    assert report["packages"] == len(allowed) + len(refused) + 2
    assert not {p["name"] for p in report["problems"]} & set(allowed)
    for problem in report["problems"]:
        assert problem["reason"] in {"the licence is not on the list", "the licence is not an SPDX expression", "no licence is declared"}

    human = run_checker("--root", str(tmp_path))
    assert human.returncode == 1
    assert "NOT ALLOWED gpl@1.0.0: GPL-3.0" in human.stderr
    assert "outside Dependency Rule 4" in human.stdout


@needs_node
def test_the_checker_says_so_when_nothing_is_installed(tmp_path: Path) -> None:
    result = run_checker("--root", str(tmp_path))
    assert result.returncode == 2
    assert "npm ci" in result.stderr


@needs_node
def test_the_checker_is_not_fooled_by_a_link_that_leads_back(tmp_path: Path) -> None:
    package(tmp_path, "outer", {"license": "MIT"})
    (tmp_path / "node_modules" / "outer" / "node_modules").mkdir()
    (tmp_path / "node_modules" / "outer" / "node_modules" / "loop").symlink_to(tmp_path / "node_modules" / "outer", target_is_directory=True)
    result = run_checker("--root", str(tmp_path), "--json")
    assert result.returncode == 0
    assert json.loads(result.stdout)["packages"] == 1


def test_the_list_of_licences_is_the_constitutions_permissive_list() -> None:
    source = CHECKER.read_text(encoding="utf-8")
    block = source[source.index("export const ALLOWED"): source.index("]);", source.index("export const ALLOWED"))]
    listed = {line.strip().strip("',") for line in block.splitlines()[1:]}
    assert listed == {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0", "BlueOak-1.0.0", "MPL-2.0", "Python-2.0"}
    # constitution, Dependency Rule 4: MIT, Apache-2.0, BSD, ISC, PSF, MPL-2.0; no GPL or AGPL in shipped code
    assert not any("GPL" in licence for licence in listed)
