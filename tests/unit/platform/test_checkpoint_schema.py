"""No module of the application creates the checkpoint tables (specs/009-platform PLT-D39 (3), PLT-D40, T123; PLT-P2 S6).

LangGraph's saver can make its own tables (`setup()`, `asetup()`, and `from_conn_string`, which opens a connection of its own as whatever login
the string names). The application never does: its role has no DDL right, the migrator makes the tables (`0003_tutoring_cp.sql`, with the
learner column and the policies the library does not know), and a connection is the platform's scoped one. This scan of every module of the
source finds a call or a reference to any of those names on anything, in a module that imports LangGraph, psycopg or its pool; the one place that
calls `setup()` is `tests/integration/platform/test_checkpoint_schema_pg.py`, on a scratch schema, to compare the library's tables with the
migration's. The scan is shown to find each form on planted source, and to pass on code that merely has similar names.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant("PLT-P2", "unit")  # S6 and A12: the lease, the thread schema, the lint and the scan of `setup()` are evidence of the invariant

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "socratic_ai_tutor"
FORBIDDEN = {"setup", "asetup", "from_conn_string", "afrom_conn_string"}
DRIVERS = ("langgraph", "psycopg", "psycopg_pool", "psycopg_binary", "psycopg_c")


def imports_a_driver(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        if any(name.split(".")[0] in DRIVERS for name in names):
            return True
    return False


def library_ddl_uses(source: str) -> list[str]:
    """Where `source` uses one of the library's table-making entry points, as `line: what`; none for a module that imports no driver."""
    tree = ast.parse(source)
    if not imports_a_driver(tree):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN:
            found.append(f"{node.lineno}: .{node.attr}")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in FORBIDDEN
        ):
            found.append(f"{node.lineno}: getattr(..., {node.args[1].value!r})")
    return found


def test_no_module_of_the_source_makes_the_checkpoint_tables_or_opens_the_librarys_own_connection() -> None:
    offences = []
    scanned = 0
    for path in sorted(SRC.rglob("*.py")):
        scanned += 1
        offences += [f"{path.relative_to(ROOT)}:{use}" for use in library_ddl_uses(path.read_text(encoding="utf-8"))]
    assert scanned > 100, "the scan would pass vacuously"
    assert offences == [], "the application must not make the checkpoint tables or open the library's own connection:\n" + "\n".join(offences)


def test_the_scan_reads_the_module_that_imports_the_driver() -> None:
    connection_module = SRC / "platform" / "adapters" / "pg_scoped_connection.py"
    tree = ast.parse(connection_module.read_text(encoding="utf-8"))
    assert imports_a_driver(tree), "the scan would skip the one module that opens connections"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from langgraph.checkpoint.postgres import PostgresSaver\nsaver = PostgresSaver(conn)\nsaver.setup()\n", ["3: .setup"]),
        ("from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver\nasync def f(c):\n    await AsyncPostgresSaver(c).asetup()\n", ["3: .asetup"]),
        ("from langgraph.checkpoint.postgres import PostgresSaver\nwith PostgresSaver.from_conn_string(dsn) as s:\n    pass\n", ["2: .from_conn_string"]),
        ("import psycopg\nsetup = saver.setup\n", ["2: .setup"]),
        ("import psycopg_pool\nrun(saver.setup)\n", ["2: .setup"]),
        ("import langgraph\ngetattr(saver, 'setup')()\n", ["2: getattr(..., 'setup')"]),
        ("from langgraph.graph import StateGraph\nx.a.setup()\ny.afrom_conn_string(dsn)\n", ["2: .setup", "3: .afrom_conn_string"]),
    ],
)
def test_the_scan_finds_each_way_of_reaching_the_librarys_table_making(source: str, expected: list[str]) -> None:
    assert library_ddl_uses(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "import psycopg\ndef setup():\n    pass\nsetup_logging()\nobject.setup_done = 1\n",  # a name that merely starts alike, and a definition
        "from langgraph.graph import StateGraph\ng = StateGraph(dict)\ng.compile()\n",
        "x.setup()\n",  # no driver imported: not this rule's business
        "import psycopg\ngetattr(saver, 'put')\n",
    ],
)
def test_the_scan_passes_code_that_only_has_similar_names(source: str) -> None:
    assert library_ddl_uses(source) == []
