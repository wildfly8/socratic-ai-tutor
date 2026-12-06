"""The import contracts of LangGraph, `psycopg` and LangChain, each shown to fail on a planted import (specs/009-platform PLT-D40 (2), FR-PLT-4, T128).

`.importlinter` holds the contracts and `test_import_contracts.py::test_import_linter_contracts_hold` runs them on the real tree. What this
file adds is the proof that they are not vacuous: a miniature tree with the module names of the decision (the tutoring graph modules and
checkpointer adapter that `001` writes, the platform's scoped-connection module) is built with the allowed imports, each contract of the
real file is run alone on it, and then on it with one planted import, which must break exactly that contract. The tree's configuration is
cut from the real file (the sections by name), so an edit of a contract there is what is tested here.

`include_external_packages` squashes an external package to its top-level name, so what the contracts cannot say, which submodule of an
allowed package may be imported (`langgraph.checkpoint.postgres`, `langchain_core.runnables` and only for `RunnableConfig`) and that no
package whose name starts with `langchain` is imported, is a scan of the source here (`offences`), with its own planted controls.
"""

from __future__ import annotations

import ast
import configparser
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "socratic_ai_tutor"
PACKAGE = "socratic_ai_tutor"

GRAPH = ("tutoring/application/graph", "tutoring/application/nodes", "tutoring/application/turn_state", "tutoring/application/parallel")
CHECKPOINTER = "tutoring/adapters/checkpointer"
SCOPED = "platform/adapters/pg_scoped_connection"
LANGGRAPH_PLACES = (*GRAPH, CHECKPOINTER)
CONNECTION_PLACES = (CHECKPOINTER, SCOPED)

CONTRACTS = (
    "vendors-only-in-adapters",
    "langgraph-not-in-domains-contracts-or-shared",
    "langgraph-only-in-tutoring",
    "psycopg-only-in-the-connection-modules",
    "no-langchain-and-no-langsmith",
)

LINT_IMPORTS = Path(sys.executable).with_name("lint-imports")
pytestmark = pytest.mark.skipif(not LINT_IMPORTS.exists(), reason="import-linter is not installed (uv sync --extra dev)")


def _dotted(place: str) -> str:
    return f"{PACKAGE}." + place.replace("/", ".")


def real_config() -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    config.read(ROOT / ".importlinter", encoding="utf-8")
    return config


def values(section: str, option: str) -> list[str]:
    raw = real_config()[f"importlinter:contract:{section}"].get(option, "")
    return [line.strip() for line in raw.splitlines() if line.strip()]


# --- the contracts as written -----------------------------------------------------------------------------------------------


def test_every_contract_of_the_decision_is_in_the_file() -> None:
    sections = {name.removeprefix("importlinter:contract:") for name in real_config().sections()}
    assert set(CONTRACTS) <= sections


def test_langgraph_left_the_vendor_list_and_psycopg_and_its_pool_are_on_it() -> None:
    forbidden = values("vendors-only-in-adapters", "forbidden_modules")
    assert "langgraph" not in forbidden
    assert {"psycopg", "psycopg_pool", "asyncpg", "httpx", "anthropic"} <= set(forbidden)
    assert values("vendors-only-in-adapters", "source_modules") == [
        f"{PACKAGE}.*.domain", f"{PACKAGE}.*.application", f"{PACKAGE}.*.contracts", f"{PACKAGE}.shared",
    ]


def test_langgraph_stays_out_of_the_pure_layers_with_no_exception() -> None:
    assert values("langgraph-not-in-domains-contracts-or-shared", "forbidden_modules") == ["langgraph"]
    assert values("langgraph-not-in-domains-contracts-or-shared", "source_modules") == [
        f"{PACKAGE}.*.domain", f"{PACKAGE}.*.contracts", f"{PACKAGE}.shared",
    ]
    assert values("langgraph-not-in-domains-contracts-or-shared", "ignore_imports") == []


def test_the_langgraph_contract_names_the_graph_modules_and_the_checkpointer_and_nothing_else() -> None:
    assert values("langgraph-only-in-tutoring", "source_modules") == [PACKAGE]
    assert values("langgraph-only-in-tutoring", "forbidden_modules") == ["langgraph"]
    assert sorted(values("langgraph-only-in-tutoring", "ignore_imports")) == sorted(f"{_dotted(p)} -> langgraph" for p in LANGGRAPH_PLACES)


def test_the_psycopg_contract_names_the_checkpointer_and_the_scoped_connection_module_and_nothing_else() -> None:
    assert values("psycopg-only-in-the-connection-modules", "source_modules") == [PACKAGE]
    assert {"psycopg", "psycopg_pool"} <= set(values("psycopg-only-in-the-connection-modules", "forbidden_modules"))
    assert sorted(values("psycopg-only-in-the-connection-modules", "ignore_imports")) == sorted(
        f"{_dotted(p)} -> {name}" for p in CONNECTION_PLACES for name in ("psycopg", "psycopg_pool")
    )


def test_the_langchain_contract_lets_langchain_core_in_only_where_the_graph_is_and_nothing_of_langsmith() -> None:
    forbidden = values("no-langchain-and-no-langsmith", "forbidden_modules")
    assert {"langchain", "langchain_core", "langchain_community", "langchain_openai", "langchain_anthropic", "langsmith"} <= set(forbidden)
    assert sorted(values("no-langchain-and-no-langsmith", "ignore_imports")) == sorted(f"{_dotted(p)} -> langchain_core" for p in LANGGRAPH_PLACES)


@pytest.mark.parametrize("name", CONTRACTS[1:])
def test_a_contract_that_names_an_external_package_looks_at_direct_imports_of_the_whole_source(name: str) -> None:
    assert real_config()[f"importlinter:contract:{name}"]["type"] == "forbidden"
    assert real_config()[f"importlinter:contract:{name}"]["allow_indirect_imports"] == "True"


# --- the miniature tree ------------------------------------------------------------------------------------------------------

TREE_FILES = (
    "tutoring/domain/__init__", "tutoring/contracts/__init__", "tutoring/application/__init__", "tutoring/application/service",
    "tutoring/adapters/__init__", "tutoring/adapters/memory", "platform/domain/__init__", "platform/contracts/__init__",
    "platform/application/__init__", "platform/adapters/__init__", "platform/adapters/pg_costs", "progress/domain/__init__",
    "progress/application/__init__", "progress/adapters/__init__", "shared/__init__", *LANGGRAPH_PLACES, SCOPED,
)

ALLOWED = {
    "tutoring/application/graph": "from langgraph.graph import StateGraph\nfrom langchain_core.runnables import RunnableConfig\n",
    "tutoring/application/nodes": "from langgraph.types import interrupt\nfrom langchain_core.runnables import RunnableConfig\n",
    "tutoring/application/turn_state": "from langgraph.graph.message import add_messages\n",
    "tutoring/application/parallel": "import langgraph.types\n",
    CHECKPOINTER: (
        "from langgraph.checkpoint.postgres import PostgresSaver\nimport psycopg\nfrom psycopg_pool import ConnectionPool\n"
        "from langchain_core.runnables import RunnableConfig\nfrom socratic_ai_tutor.platform.contracts import scope\n"
    ),
    SCOPED: "import psycopg\nfrom psycopg_pool import ConnectionPool\n",
    "tutoring/application/service": "import json\n",
    "platform/adapters/pg_costs": "import asyncpg\n",
}


def build_tree(base: Path, planted: dict[str, str] | None = None) -> Path:
    tree = base / "tree"
    for place in TREE_FILES:
        path = tree / PACKAGE / f"{place}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ALLOWED.get(place, ""), encoding="utf-8")
    (tree / PACKAGE / "__init__.py").write_text("", encoding="utf-8")
    for place, line in (planted or {}).items():
        path = tree / PACKAGE / f"{place}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(path.read_text(encoding="utf-8") if path.exists() else "", encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    for directory in [tree / PACKAGE, *(d for d in (tree / PACKAGE).rglob("*") if d.is_dir())]:  # every directory a package
        (directory / "__init__.py").touch()
    return tree


def run_contract(base: Path, name: str, planted: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """`lint-imports` with the one contract `name` of the real file, over the miniature tree with `planted` (module, line) added."""
    tree = build_tree(base, planted)
    real = real_config()
    cut = configparser.ConfigParser(interpolation=None)
    cut["importlinter"] = {"root_package": PACKAGE, "include_external_packages": "True"}
    cut[f"importlinter:contract:{name}"] = dict(real[f"importlinter:contract:{name}"])
    config = base / "contract.ini"
    with config.open("w", encoding="utf-8") as handle:
        cut.write(handle)
    env = {**os.environ, "PYTHONPATH": str(tree), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([str(LINT_IMPORTS), str(config)], cwd=base, capture_output=True, text=True, env=env, check=False)


@pytest.mark.parametrize("name", CONTRACTS)
def test_the_miniature_tree_with_only_the_allowed_imports_keeps_the_contract(tmp_path: Path, name: str) -> None:
    result = run_contract(tmp_path, name)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "KEPT" in result.stdout and "Contracts: 1 kept, 0 broken" in result.stdout


# (contract, module, planted line): the contract must break. The module is where the line is added.
PLANTED = [
    # langgraph outside the graph modules and the checkpointer: every other place of the source
    ("langgraph-only-in-tutoring", "tutoring/domain/planted", "import langgraph"),
    ("langgraph-only-in-tutoring", "tutoring/contracts/planted", "from langgraph.graph import StateGraph"),
    ("langgraph-only-in-tutoring", "shared/planted", "import langgraph.types"),
    ("langgraph-only-in-tutoring", "progress/application/planted", "from langgraph.types import Command"),
    ("langgraph-only-in-tutoring", "tutoring/application/service", "from langgraph.graph import StateGraph"),
    ("langgraph-only-in-tutoring", "tutoring/adapters/memory", "from langgraph.checkpoint.memory import InMemorySaver"),
    ("langgraph-only-in-tutoring", "platform/adapters/pg_costs", "import langgraph"),
    ("langgraph-only-in-tutoring", SCOPED, "import langgraph"),
    ("langgraph-only-in-tutoring", "tutoring/application/turn_driver", "from langgraph.types import Command"),  # a module the decision does not name
    # langgraph out of the pure layers, whatever the other contract allows
    ("langgraph-not-in-domains-contracts-or-shared", "tutoring/domain/planted", "import langgraph"),
    ("langgraph-not-in-domains-contracts-or-shared", "tutoring/contracts/planted", "from langgraph.graph import StateGraph"),
    ("langgraph-not-in-domains-contracts-or-shared", "progress/domain/planted", "import langgraph.types"),
    ("langgraph-not-in-domains-contracts-or-shared", "shared/planted", "from langgraph.types import Command"),
    # psycopg and its pool outside the two connection modules
    ("psycopg-only-in-the-connection-modules", "tutoring/application/graph", "import psycopg"),
    ("psycopg-only-in-the-connection-modules", "tutoring/application/service", "from psycopg import Connection"),
    ("psycopg-only-in-the-connection-modules", "tutoring/adapters/memory", "import psycopg"),
    ("psycopg-only-in-the-connection-modules", "tutoring/adapters/memory", "from psycopg_pool import ConnectionPool"),
    ("psycopg-only-in-the-connection-modules", "platform/adapters/pg_costs", "import psycopg"),
    ("psycopg-only-in-the-connection-modules", "platform/adapters/pg_costs", "import psycopg_pool"),
    ("psycopg-only-in-the-connection-modules", "progress/adapters/planted", "from psycopg.rows import dict_row"),
    ("psycopg-only-in-the-connection-modules", "shared/planted", "import psycopg"),
    ("psycopg-only-in-the-connection-modules", "tutoring/adapters/memory", "import psycopg_binary"),
    ("vendors-only-in-adapters", "tutoring/application/service", "import psycopg"),
    ("vendors-only-in-adapters", "tutoring/application/service", "import psycopg_pool"),
    ("vendors-only-in-adapters", "platform/application/planted", "from psycopg import Connection"),
    ("vendors-only-in-adapters", "tutoring/domain/planted", "import psycopg"),
    ("vendors-only-in-adapters", "tutoring/contracts/planted", "import asyncpg"),
    # LangChain and LangSmith
    ("no-langchain-and-no-langsmith", "tutoring/application/service", "from langchain_core.runnables import RunnableConfig"),
    ("no-langchain-and-no-langsmith", "platform/adapters/pg_costs", "import langchain_core"),
    ("no-langchain-and-no-langsmith", "tutoring/application/graph", "import langsmith"),
    ("no-langchain-and-no-langsmith", "tutoring/application/nodes", "from langsmith import traceable"),
    ("no-langchain-and-no-langsmith", CHECKPOINTER, "from langchain_openai import ChatOpenAI"),
    ("no-langchain-and-no-langsmith", "platform/adapters/pg_costs", "import langchain_community"),
    ("no-langchain-and-no-langsmith", "tutoring/domain/planted", "import langchain"),
    ("no-langchain-and-no-langsmith", "tutoring/application/graph", "from langchain_anthropic import ChatAnthropic"),
]


@pytest.mark.parametrize(("name", "module", "line"), PLANTED, ids=[f"{n}:{m}:{line}" for n, m, line in PLANTED])
def test_a_planted_import_breaks_the_contract(tmp_path: Path, name: str, module: str, line: str) -> None:
    result = run_contract(tmp_path, name, {module: line})
    assert result.returncode == 1 and "BROKEN" in result.stdout and "Contracts: 0 kept, 1 broken" in result.stdout, result.stdout + result.stderr


def test_every_contract_of_the_decision_is_broken_by_at_least_one_planted_import() -> None:
    assert {name for name, _, _ in PLANTED} == set(CONTRACTS)


# --- what the contracts cannot see: the scan of the source ---------------------------------------------------------------------


def _imported(source: str) -> list[tuple[str, tuple[str, ...]]]:
    """(module, names imported from it) of every absolute import of the source; `import a.b` is `("a.b", ())`."""
    found: list[tuple[str, tuple[str, ...]]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend((alias.name, ()) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.module, tuple(alias.name for alias in node.names)))
    return found


def offences(place: str, source: str) -> list[str]:
    """What the source of the module `place` (`tutoring/adapters/checkpointer`, no suffix) imports that PLT-D40 (2) forbids and that an external
    package squashed to its name hides from import-linter."""
    found = []
    for module, names in _imported(source):
        top = module.split(".")[0]
        if top == "langsmith":
            found.append(f"{module}: no LangSmith anywhere")
        elif top.startswith("langchain") and top != "langchain_core":
            found.append(f"{module}: no LangChain package but langchain_core")
        elif top == "langchain_core":
            if module != "langchain_core.runnables" or names != ("RunnableConfig",):
                found.append(f"{module} {', '.join(names)}: langchain_core only for `from langchain_core.runnables import RunnableConfig`".replace("  ", " "))
            elif place not in LANGGRAPH_PLACES:
                found.append(f"{module}: langchain_core only where the graph is")
        elif place not in CONNECTION_PLACES and (
            module == "langgraph.checkpoint.postgres"
            or module.startswith("langgraph.checkpoint.postgres.")
            or (module == "langgraph.checkpoint" and "postgres" in names)
        ):
            found.append(f"{module}: the PostgreSQL saver only in the checkpointer adapter")
    return found


def test_the_scan_of_the_real_source_finds_nothing_and_reads_the_whole_source() -> None:
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 300, "the scan would pass vacuously"
    found = []
    for path in files:
        place = path.relative_to(SRC).with_suffix("").as_posix()
        found += [f"{place}: {offence}" for offence in offences(place, path.read_text(encoding="utf-8"))]
    assert found == []


@pytest.mark.parametrize(
    ("place", "source"),
    [
        ("tutoring/application/graph", "from langgraph.checkpoint.postgres import PostgresSaver"),
        ("tutoring/application/graph", "import langgraph.checkpoint.postgres.aio"),
        ("tutoring/application/nodes", "from langgraph.checkpoint import postgres"),
        ("tutoring/application/service", "from langgraph.checkpoint.postgres.base import BasePostgresSaver"),
        ("platform/adapters/pg_costs", "from langgraph.checkpoint.postgres import PostgresSaver"),
        ("tutoring/application/graph", "from langchain_core.messages import HumanMessage"),
        ("tutoring/application/graph", "from langchain_core.runnables import RunnableLambda"),
        ("tutoring/application/graph", "from langchain_core.runnables import RunnableConfig, RunnableLambda"),
        ("tutoring/application/graph", "import langchain_core"),
        ("tutoring/application/graph", "import langchain_core.runnables"),
        ("tutoring/application/graph", "from langchain_core import runnables"),
        ("tutoring/application/service", "from langchain_core.runnables import RunnableConfig"),
        ("platform/adapters/pg_scoped_connection", "from langchain_core.runnables import RunnableConfig"),
        ("tutoring/adapters/checkpointer", "import langchain"),
        ("tutoring/adapters/checkpointer", "from langchain_postgres import PGVector"),
        ("tutoring/adapters/checkpointer", "from langchain_some_future_wrapper import Thing"),
        ("tutoring/application/graph", "import langsmith"),
        ("tutoring/application/graph", "from langsmith.run_helpers import traceable"),
    ],
)
def test_the_scan_catches_a_planted_import(place: str, source: str) -> None:
    assert offences(place, source), (place, source)


@pytest.mark.parametrize(
    ("place", "source"),
    [
        ("tutoring/adapters/checkpointer", "from langgraph.checkpoint.postgres import PostgresSaver"),
        ("platform/adapters/pg_scoped_connection", "import psycopg"),
        ("tutoring/application/graph", "from langchain_core.runnables import RunnableConfig"),
        ("tutoring/application/parallel", "from langgraph.types import Send"),
        ("tutoring/adapters/checkpointer", "from langchain_core.runnables import RunnableConfig"),
        ("tutoring/application/graph", "from langgraph.checkpoint.base import BaseCheckpointSaver"),
        ("tutoring/application/service", "from .ports import Ports\nfrom socratic_ai_tutor.shared import scope"),
        ("tutoring/application/service", "from .langchain_like import thing"),  # a relative import is not a package
    ],
)
def test_the_scan_lets_the_allowed_imports_through(place: str, source: str) -> None:
    assert offences(place, textwrap.dedent(source)) == []
