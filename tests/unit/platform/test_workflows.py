"""The three workflows of `.github/workflows/` (specs/009-platform T003, T004, FR-PLT-2): what they run, and what they must never do. The
release workflow is a gate check only: no deploy step, no environment, no secret, no write permission (the owner approves a deploy, and that
job is T041)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
if not WORKFLOWS.is_dir() or not (ROOT / "tools" / "gate.py").exists():  # a mutation working copy holds `src` and `tests` only
    pytest.skip("the workflows and tools/gate.py are not in this copy of the repository", allow_module_level=True)
NAMES = ("change-gate", "nightly", "release")
ALLOWED_ACTIONS = {"actions/checkout", "actions/setup-python", "actions/setup-node"}
FORBIDDEN = re.compile(r"deploy|docker\s+(?:push|login)|kubectl|terraform|gcloud|\baws\b|helm\s|ssh\s|scp\s|curl[^\n]*\|\s*(?:ba)?sh", re.IGNORECASE)

_spec = importlib.util.spec_from_file_location("arkacademy_gate_for_workflows", ROOT / "tools" / "gate.py")
assert _spec is not None and _spec.loader is not None
gate: Any = importlib.util.module_from_spec(_spec)
sys.modules["arkacademy_gate_for_workflows"] = gate
_spec.loader.exec_module(gate)


def load(name: str) -> dict[str, Any]:
    document = yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    document["triggers"] = document.pop(True, document.pop("on", None))  # YAML 1.1 reads the key `on` as true
    return document


def steps_of(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


def text_of(name: str) -> str:
    return (WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8")


def test_the_three_workflows_exist_and_parse() -> None:
    assert sorted(p.stem for p in WORKFLOWS.glob("*.yml")) == sorted(NAMES)
    for name in NAMES:
        assert load(name)["jobs"], name


@pytest.mark.parametrize("name", NAMES)
def test_no_workflow_deploys_names_an_environment_reads_a_secret_or_may_write(name: str) -> None:
    workflow, text = load(name), text_of(name)
    assert workflow["permissions"] == {"contents": "read"}
    for job_name, job in workflow["jobs"].items():
        assert "environment" not in job, job_name
        assert "permissions" not in job, job_name  # none may widen the read-only token
        assert "services" not in job and "container" not in job, job_name
    assert "secrets" not in text.replace("reads a secret", "").replace("read a secret", "") and "GITHUB_TOKEN" not in text
    assert "environment:" not in text and "id-token" not in text
    commands = "\n".join(str(step.get("run", "")) + " " + str(step.get("name", "")) for step in steps_of(workflow))
    assert FORBIDDEN.search(commands) is None, FORBIDDEN.search(commands)


@pytest.mark.parametrize("name", NAMES)
def test_actions_are_the_few_we_use_pinned_to_a_version_tag(name: str) -> None:
    used = [str(step["uses"]) for step in steps_of(load(name)) if "uses" in step]
    assert used and all(re.fullmatch(r"(actions/[a-z-]+)@v\d+", u) and u.split("@")[0] in ALLOWED_ACTIONS for u in used), used


@pytest.mark.parametrize("name", NAMES)
def test_an_input_or_a_matrix_value_reaches_a_script_only_through_the_environment(name: str) -> None:
    for step in steps_of(load(name)):
        assert "${{" not in str(step.get("run", "")), step.get("name")  # no expression is pasted into a script


def test_the_change_gate_runs_on_every_push_to_main_and_every_pull_request_and_calls_the_gate() -> None:
    workflow = load("change-gate")
    assert workflow["triggers"] == {"push": {"branches": ["main"]}, "pull_request": None}
    commands = [str(step.get("run", "")) for step in workflow["jobs"]["gate"]["steps"]]
    assert any("tools/gate.py" in c and '--base "$BASE"' in c for c in commands)
    assert any("postgresql-16" in c for c in commands) and any("npm ci --prefix web" in c for c in commands)
    assert any("unittest discover -s tools -p 'test_*.py'" in c for c in commands)  # the tools' own tests, by name as well as in the gate
    assert "BASE" in workflow["env"] and "pull_request.base.sha" in workflow["env"]["BASE"]
    assert workflow["jobs"]["gate"]["timeout-minutes"] <= 60 and workflow["jobs"]["mutation"]["timeout-minutes"] <= 180
    mutation = [str(step.get("run", "")) for step in workflow["jobs"]["mutation"]["steps"]]
    assert any("tools/gate.py" in c and "--only mutation" in c for c in mutation)


def test_the_change_gate_uses_the_frozen_lock_file_and_python_312() -> None:
    for name in ("change-gate", "nightly"):
        text = text_of(name)
        assert "uv sync --frozen --extra dev" in text and 'python-version: "3.12"' in text and "uv run --frozen" in text


def test_the_nightly_runs_the_deep_gate_on_every_context_and_mutation_on_each_context_and_the_shared_kernel() -> None:
    workflow = load("nightly")
    assert set(workflow["triggers"]) == {"schedule", "workflow_dispatch"}
    assert re.fullmatch(r"\d+ \d+ \* \* \*", workflow["triggers"]["schedule"][0]["cron"])  # once a day
    deep = [str(step.get("run", "")) for step in workflow["jobs"]["deep"]["steps"]]
    assert any("tools/gate.py --all-contexts --profile deep" in c for c in deep)
    matrix = workflow["jobs"]["mutation"]["strategy"]["matrix"]["context"]
    assert set(matrix) == set(gate.CONTEXTS) | {"shared"} and len(matrix) == len(set(matrix))
    assert workflow["jobs"]["mutation"]["strategy"]["fail-fast"] is False
    built = {p.parent.name for p in (ROOT / "src" / "arkacademy").glob("*/domain")}
    assert built <= set(matrix), "a context with a domain package is not in the nightly mutation run"
    run = [str(step.get("run", "")) for step in workflow["jobs"]["mutation"]["steps"] if "run_mutmut" in str(step.get("run", ""))]
    assert run and '"$CONTEXT"' in run[0] and "--ephemeral" in run[0]


def test_the_release_workflow_is_started_by_hand_and_only_checks_the_verdict() -> None:
    workflow = load("release")
    assert set(workflow["triggers"]) == {"workflow_dispatch"}
    inputs = workflow["triggers"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"digest", "verdict_path", "accept_unsigned"}
    assert inputs["accept_unsigned"]["default"] is False and inputs["accept_unsigned"]["type"] == "boolean"  # a safe default: the owner opts in
    assert list(workflow["jobs"]) == ["release-gate"]
    runs = [str(step["run"]) for step in workflow["jobs"]["release-gate"]["steps"] if "run" in step]
    assert runs == ['python3 tools/gate.py --check-verdict "$VERDICT_PATH" --digest "$DIGEST" $UNSIGNED']
    env = next(step["env"] for step in workflow["jobs"]["release-gate"]["steps"] if "env" in step)
    assert set(env) == {"DIGEST", "VERDICT_PATH", "UNSIGNED"} and "--accept-unsigned" in env["UNSIGNED"]
