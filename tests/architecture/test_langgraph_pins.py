"""The pins of LangGraph and its drivers, and what the closure must not hold (specs/009-platform PLT-D40 (1), (2), FR-PLT-25, T121).

`langgraph`, `langgraph-checkpoint-postgres`, `psycopg` and `psycopg-pool` join `[project] dependencies` at exact versions (`==`: an
upgrade is an edit of the pin and of `uv.lock` together, which then passes the licence gate and the catalog-equivalence test of the
checkpoint schema), the lock holds the same versions, and the installed packages are the locked ones. No extra of `psycopg` is used
and no wheel that carries libpq: libpq is the operating system's (`psycopg` is the pure-Python implementation). `langchain-core` and
`langsmith` are in the closure because LangGraph requires them; no other LangChain package is (no model, tool or prompt wrapper).
"""

from __future__ import annotations

import importlib.metadata as metadata
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.platform.domain.licences import normalise, requirement_name

ROOT = Path(__file__).resolve().parents[2]
PINNED = ("langgraph", "langgraph-checkpoint-postgres", "psycopg", "psycopg-pool")
EXACT = re.compile(r"^(?P<name>[A-Za-z0-9_.-]+)==(?P<version>\d+(?:\.\d+)+)$")
LIBPQ_WHEELS = ("psycopg-binary", "psycopg-c")
ALLOWED_LANGCHAIN = {"langchain-core", "langchain-protocol"}


def _config() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _lock() -> dict[str, Any]:
    return tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))


def _pins() -> dict[str, str]:
    found: dict[str, str] = {}
    for line in _config()["project"]["dependencies"]:
        if requirement_name(line) in PINNED:
            match = EXACT.match(line.strip())
            assert match, f"{line!r} is not an exact pin (name==version)"
            found[normalise(match["name"])] = match["version"]
    return found


def test_the_four_packages_are_pinned_exactly_in_the_project_dependencies() -> None:
    assert sorted(_pins()) == sorted(PINNED)


def test_no_extra_of_psycopg_is_asked_for() -> None:
    dependencies = _config()["project"]["dependencies"]
    assert not [line for line in dependencies if "[" in line and requirement_name(line) in PINNED], dependencies
    assert not [line for line in dependencies if requirement_name(line) in LIBPQ_WHEELS]


def test_the_lock_holds_exactly_the_pins() -> None:
    locked = {normalise(p["name"]): p["version"] for p in _lock()["package"]}
    assert {name: locked.get(name) for name in PINNED} == _pins()


def test_the_lock_records_the_pins_as_the_projects_requirements() -> None:
    root = next(p for p in _lock()["package"] if p["name"] == "socratic-ai-tutor")
    required = {normalise(r["name"]): r for r in root["metadata"]["requires-dist"]}
    for name, version in _pins().items():
        assert required[name]["specifier"] == f"=={version}" and "extra" not in required[name], name


def test_the_lock_has_no_wheel_that_carries_libpq() -> None:
    names = {normalise(p["name"]) for p in _lock()["package"]}
    assert not names & set(LIBPQ_WHEELS), "libpq is the operating system's (PLT-D40): no psycopg[binary], no psycopg-c"


@pytest.mark.parametrize("name", PINNED)
def test_the_installed_package_is_the_locked_one(name: str) -> None:
    assert metadata.version(name) == _pins()[name], f"{name}: run `uv sync --frozen --extra dev` (the environment is not the lock)"


def test_psycopg_is_the_pure_python_implementation_over_the_operating_systems_libpq() -> None:
    names = {normalise(d.metadata["Name"]) for d in metadata.distributions() if d.metadata["Name"]}
    assert not names & set(LIBPQ_WHEELS)
    import psycopg

    assert psycopg.pq.__impl__ == "python"
    assert psycopg.pq.version() >= 160000  # PostgreSQL 16's client library (the CI's postgresql-16 package, the images' libpq5)


def test_the_closure_has_no_langchain_package_but_the_core_that_langgraph_requires_and_no_model_wrapper() -> None:
    locked = {normalise(p["name"]) for p in _lock()["package"]}
    langchain = {name for name in locked if name.startswith("langchain")}
    assert langchain == ALLOWED_LANGCHAIN, langchain
    assert not locked & {"langchain", "langchain-community", "langchain-openai", "langchain-anthropic", "langchain-text-splitters"}
    assert not locked & {"openai", "anthropic", "tiktoken"}  # a model wrapper's own client (the gateway's httpx adapter is the only caller of a model)


def test_langgraph_requires_the_core_and_the_core_requires_langsmith() -> None:
    requires = {name: {requirement_name(r) for r in metadata.requires(name) or [] if "extra ==" not in r}
                for name in ("langgraph", "langgraph-checkpoint", "langchain-core", "langgraph-checkpoint-postgres")}
    assert "langchain-core" in requires["langgraph-checkpoint"] | requires["langgraph"] | requires["langgraph-checkpoint-postgres"]
    assert "langsmith" in requires["langchain-core"]
    assert {"psycopg", "psycopg-pool"} <= requires["langgraph-checkpoint-postgres"]  # why both are on the licence list
