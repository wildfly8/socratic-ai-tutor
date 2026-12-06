"""No workflow publishes the package or an image (specs/009-platform PLT-D38, FR-PLT-23, T122, T132).

The review condition of the licence exception for the `psycopg` family: any distribution of the application, its images or its source
to anyone outside the owner's own deployments needs legal review first. The part of it that a machine can check is that nothing in
`.github/workflows/` publishes: no upload to PyPI or another package index, no push of an image to a registry, no release with
files attached. The release workflow checks a verdict and says so; deploying is a separate job with the owner's approval (T041).

`PUBLISHING` is the detector. Its negative controls are planted lines that it must catch, so that a pattern that matches nothing cannot
pass for a clean repository.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
if not WORKFLOWS.is_dir():  # a mutation working copy holds `src` and `tests` only
    pytest.skip("the workflows are not in this copy of the repository", allow_module_level=True)

PUBLISHING = re.compile(
    r"uv\s+publish|(?:twine|poetry|flit|hatch|pdm)\s+(?:upload|publish)|pypa/gh-action-pypi-publish|upload\.pypi\.org|test\.pypi\.org"
    r"|docker\s+(?:image\s+)?push|docker\s+buildx\s+build[^\n]*--push|docker/build-push-action|(?:podman|buildah|crane|oras|skopeo)\s+(?:push|copy)"
    r"|ghcr\.io|docker\.io|quay\.io|public\.ecr\.aws|gcr\.io|azurecr\.io|pkg\.dev"
    r"|gh\s+release\s+(?:create|upload)|softprops/action-gh-release|actions/create-release|actions/upload-release-asset"
    r"|npm\s+publish|cargo\s+publish|gem\s+push",
    re.IGNORECASE,
)
PUBLISHING_PERMISSIONS = ("packages", "id-token", "contents", "attestations", "deployments")

PLANTED = [
    "uv publish --token $PYPI_TOKEN",
    "python -m twine upload dist/*",
    "twine upload dist/*",
    "poetry publish --build",
    "hatch publish",
    "- uses: pypa/gh-action-pypi-publish@release/v1",
    "docker push ghcr.io/owner/socratic-ai-tutor:latest",
    "docker image push registry.example/x",
    "docker buildx build --platform linux/amd64 --push -t x .",
    "- uses: docker/build-push-action@v6",
    "skopeo copy docker-archive:x docker://docker.io/owner/x",
    "crane push image.tar quay.io/owner/x",
    "gh release create v1 dist/*",
    "- uses: softprops/action-gh-release@v2",
    "url: https://upload.pypi.org/legacy/",
    "npm publish",
]


def load(name: str) -> dict[str, Any]:
    document = yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    document["triggers"] = document.pop(True, document.pop("on", None))  # YAML 1.1 reads the key `on` as true
    return document


def workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.y*ml"))


@pytest.mark.parametrize("line", PLANTED)
def test_the_detector_catches_a_planted_publishing_line(line: str) -> None:
    assert PUBLISHING.search(line), line


@pytest.mark.parametrize(
    "line",
    ["uv sync --frozen --extra dev", "uv lock --check", "python3 tools/gate.py --check-verdict x --digest y", "uses: actions/checkout@v4",
     "uses: actions/setup-python@v5", "docker build -t x .", "docker compose up -d", "pip install build", "npm ci"],
)
def test_the_detector_does_not_flag_what_the_workflows_do_run(line: str) -> None:
    assert PUBLISHING.search(line) is None, line


def test_there_are_workflows_to_read_so_the_scan_is_not_vacuous() -> None:
    assert [p.name for p in workflow_files()] == ["change-gate.yml", "nightly.yml", "release.yml"]


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_no_workflow_publishes_the_package_or_an_image(path: Path) -> None:
    found = [m.group(0) for m in PUBLISHING.finditer(path.read_text(encoding="utf-8"))]
    assert found == [], f"{path.name} publishes ({found}): any distribution needs legal review first (PLT-D38)"


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_no_workflow_has_a_permission_that_publishing_needs(path: Path) -> None:
    workflow = load(path.stem)
    granted = {name: level for name, level in (workflow.get("permissions") or {}).items() if level != "read"}
    assert granted == {}, path.name
    for name, job in workflow["jobs"].items():
        assert not set(job.get("permissions") or {}) & set(PUBLISHING_PERMISSIONS), f"{path.name}: {name}"


def test_the_release_workflow_is_started_by_hand_alone_so_that_a_tag_or_a_release_publishes_nothing() -> None:
    triggers = load("release")["triggers"]
    assert set(triggers) == {"workflow_dispatch"}


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_no_workflow_runs_on_a_tag_or_a_release_event(path: Path) -> None:
    triggers = load(path.stem)["triggers"]
    assert "release" not in triggers and "registry_package" not in triggers, path.name
    assert "tags" not in (triggers.get("push") or {}) and "tags-ignore" not in (triggers.get("push") or {}), path.name
