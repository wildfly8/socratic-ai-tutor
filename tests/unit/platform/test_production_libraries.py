"""The production check's lists against the environment variables that the locked libraries read (specs/009-platform T129, PLT-D40; PLT-P1 S4, A11).

LangGraph brings LangChain's core and LangSmith's client with it, and those read the environment to turn a tracer, an export route, a callback
handler or a remote endpoint on (`LANGSMITH_TRACING`, `LANGCHAIN_API_KEY`, ...). `platform.domain.production` stops a staging or pilot process
that sets one. The re-read of T129 is this test: it scans the installed sources of every distribution of the closure that does the reading,
by their syntax trees, for each environment variable that they name in a call that reads one, and fails for a variable that is in neither a
forbidden list nor the table of inert ones below, so that a change of the pins (`uv.lock`) is a re-read and not a hope. Each variable that
turns something on is then shown to stop a pilot process, by name, in a test of its own.

What the scan reads: the literal name in `os.environ.get`, `os.environ[...]`, `os.getenv`, `get_env_var` and `is_env_var_truish` of LangSmith
(which look in the `LANGSMITH_` and then the `LANGCHAIN_` namespace), `env_var_is_set`, `from_env`; the names that LangSmith keeps in a
variable called `*_envvar_name`; and an f-string name, which is a prefix loop (`f"{prefix}_API_KEY"`, three prefixes). What it cannot read: a
name built any other way, and files: LangSmith's client also takes its key and endpoint from a profile file (`~/.langsmith/config.json`, or
the one that `LANGSMITH_CONFIG_FILE` names), which no environment check sees; the images carry none (T040's job to keep so). A configuration
that the platform reads itself (`OTEL_EXPORTER_OTLP_*`, the platform's own exporter) is not forbidden: LangSmith reads it only on its
OpenTelemetry route, which is.
"""

from __future__ import annotations

import ast
import importlib.metadata as metadata
from functools import lru_cache
from pathlib import Path

import pytest

from socratic_ai_tutor.platform.domain.production import (
    ENV_VAR,
    FORBIDDEN_LEVELS,
    FORBIDDEN_PRESENT,
    FORBIDDEN_TRUTHY,
    validate_environment,
)

DISTRIBUTIONS = (
    "langgraph", "langgraph-checkpoint", "langgraph-checkpoint-postgres", "langgraph-prebuilt", "langgraph-sdk",
    "langchain-core", "langsmith", "psycopg", "psycopg-pool",
)
NAMESPACES = ("LANGSMITH", "LANGCHAIN")  # the order in which `langsmith.utils.get_env_var` looks
PREFIXES = ("LANGGRAPH", "LANGSMITH", "LANGCHAIN")  # the prefix loop of `langgraph_sdk`'s API key
NAMESPACED_READERS = frozenset({"get_env_var", "is_env_var_truish"})
LITERAL_READERS = frozenset({"env_var_is_set", "getenv", "from_env", "get_from_env", "get_from_dict_or_env"})


def _name_of(node: ast.expr) -> str | None:
    """The environment variable that an argument names: its literal, or the pattern of an f-string with `*` for what is formatted in."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else "*" for part in node.values)  # type: ignore[arg-type,misc]
    return None


def _is_environ(node: ast.expr) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (isinstance(node, ast.Name) and node.id == "environ")


def _spelled_out(name: str | None) -> bool:
    """A name that has letters of its own: `f"{namespace}_{name}"` (`*_*`) is the generic reader that `get_env_var` is made of, not a name."""
    return name is not None and any(character.isalpha() for character in name)


def environment_reads(source: str) -> set[tuple[str, bool]]:
    """`(name, namespaced)` for each environment variable that `source` reads by a name it spells out; `namespaced` for a bare name that
    LangSmith looks up in both of its namespaces."""
    found: set[tuple[str, bool]] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and node.args:
            function = node.func
            reader = function.attr if isinstance(function, ast.Attribute) else function.id if isinstance(function, ast.Name) else ""
            from_environ = reader == "get" and isinstance(function, ast.Attribute) and _is_environ(function.value)
            if reader in NAMESPACED_READERS or reader in LITERAL_READERS or from_environ:
                name = _name_of(node.args[0])
                if name is not None and _spelled_out(name):
                    found.add((name, reader in NAMESPACED_READERS))
        elif isinstance(node, ast.Subscript) and _is_environ(node.value):
            name = _name_of(node.slice)
            if name is not None and _spelled_out(name):
                found.add((name, False))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.endswith("envvar_name"):
                    name = _name_of(node.value)
                    if name is not None and _spelled_out(name):
                        found.add((name, True))  # LangSmith keeps a bare name here and reads it through its namespaced reader
    return found


def effective(name: str, namespaced: bool) -> list[str]:
    """The variables that a read of `name` can mean."""
    if namespaced:
        return [f"{namespace}_{name}" for namespace in NAMESPACES]
    if name.startswith("*_"):
        return [f"{prefix}{name[1:]}" for prefix in PREFIXES]
    return [name]


@lru_cache(maxsize=1)
def library_reads() -> dict[str, set[str]]:
    """Every environment variable that the installed distributions of the closure read, and which of them read it."""
    reads: dict[str, set[str]] = {}
    for distribution in DISTRIBUTIONS:
        installed = metadata.distribution(distribution)
        for file in installed.files or []:
            if file.suffix != ".py":
                continue
            try:
                source = Path(str(installed.locate_file(file))).read_text(encoding="utf-8")
                names = environment_reads(source)
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
            for name, namespaced in names:
                for variable in effective(name, namespaced):
                    reads.setdefault(variable, set()).add(distribution)
    return reads


# --- the scan finds what it must, and nothing else --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import os\nx = os.environ.get('A_ONE')\n", {("A_ONE", False)}),
        ("import os\nx = os.getenv('B_TWO', 'd')\n", {("B_TWO", False)}),
        ("import os\nx = os.environ['C_THREE']\n", {("C_THREE", False)}),
        ("from os import environ\nx = environ.get('D_FOUR')\n", {("D_FOUR", False)}),
        ("x = get_env_var('FIVE')\ny = ls_utils.get_env_var('SIX', default='')\n", {("FIVE", True), ("SIX", True)}),
        ("x = is_env_var_truish('SEVEN')\n", {("SEVEN", True)}),
        ("x = env_var_is_set('EIGHT_X')\n", {("EIGHT_X", False)}),
        ("mode_envvar_name = 'NINE'\nother_envvar_name = 'TEN'\n", {("NINE", True), ("TEN", True)}),
        ("import os\nx = os.getenv(f'{prefix}_API_KEY')\n", {("*_API_KEY", False)}),
        ("x = from_env('ELEVEN_X')\n", {("ELEVEN_X", False)}),
    ],
)
def test_the_scan_finds_each_way_that_a_library_names_an_environment_variable(source: str, expected: set[tuple[str, bool]]) -> None:
    assert environment_reads(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "x = settings.get('NOT_ENV')\ny = {'a': 1}.get('B')\n",  # a mapping that is not the environment
        "import os\nx = os.environ.get(name)\ny = os.getenv(compute())\n",  # no literal to read
        "x = get_env_var(name)\nenvvar = 'LOOSE'\nname_envvar_name = compute()\n",
        "import os\nx = os.environ.get()\ny = os.getenv()\n",
        "import os\ndef reader(name):\n    return os.environ.get(f'{namespace}_{name}')\n",  # the generic reader that get_env_var is made of
    ],
)
def test_the_scan_passes_code_that_names_no_variable(source: str) -> None:
    assert environment_reads(source) == set()


def test_a_bare_name_that_langsmith_looks_up_means_both_of_its_namespaces_and_a_prefix_loop_means_three() -> None:
    assert effective("TRACING_V2", True) == ["LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2"]
    assert effective("*_API_KEY", False) == ["LANGGRAPH_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"]
    assert effective("LANGCHAIN_HANDLER", False) == ["LANGCHAIN_HANDLER"]


def test_the_scan_reads_the_installed_libraries_and_finds_the_variables_that_matter() -> None:
    reads = library_reads()
    assert len(reads) >= 60, "the scan would pass vacuously"
    for name, reader in {
        "LANGSMITH_TRACING": "langsmith", "LANGCHAIN_TRACING_V2": "langsmith", "LANGSMITH_TRACING_V2": "langsmith", "LANGSMITH_OTEL_ENABLED": "langsmith",
        "LANGCHAIN_TRACING": "langchain-core", "LANGCHAIN_HANDLER": "langchain-core", "LANGSMITH_ENDPOINT": "langsmith",
        "LANGCHAIN_API_KEY": "langsmith", "LANGGRAPH_API_KEY": "langgraph-sdk", "LANGCHAIN_LOG": "langsmith",
        "LANGGRAPH_STRICT_MSGPACK": "langgraph-checkpoint", "LANGGRAPH_AES_KEY": "langgraph-checkpoint", "PGHOST": "psycopg",
    }.items():
        assert reader in reads.get(name, set()), f"{name} was not found in {reader}"


# --- every variable that the libraries read is classified ------------------------------------------------------------------------

INERT: dict[str, str] = {}


def inert(reason: str, *names: str, namespaced: bool = False) -> None:
    for name in names:
        for variable in effective(name, namespaced):
            INERT[variable] = reason


inert(
    "a tracer or client knob that does nothing while tracing, every remote setting and every credential are off",
    "ALLOW_UNPROCESSED_PAYLOADS", "BAGGAGE_ALLOWED_UPDATE_FIELDS", "BATCH_INGEST_SIZE_LIMIT", "DISABLE_RUN_COMPRESSION", "EXCLUDE_INPUTS_ON_PATCH",
    "FAILED_TRACES_DIR", "FAILED_TRACES_MAX_MB", "MAX_INGEST_MEMORY_BYTES", "OTEL_SPAN_TTL_SECONDS", "PROJECT", "RUN_COMPRESSION_LEVEL",
    "RUN_COMPRESSION_THREADS", "SESSION", "TRACING_QUEUE_MAX_SIZE", "TRACING_SAMPLING_RATE", "USE_DAEMON", "USE_PYO3_CLIENT", "WORKSPACE_ID",
    "SANDBOX_SSE_TIMEOUT_READ",
    namespaced=True,
)
inert("narrows what a tracer would capture", "HIDE_INPUTS", "HIDE_OUTPUTS", "HIDE_METADATA", namespaced=True)
inert("the library's own test tooling", "TEST_CACHE", "TEST_SUITE", "TEST_TRACKING", namespaced=True)
inert(
    "test tooling and a hosted-server name that the application never uses",
    "LANGSMITH_EXPERIMENT", "LANGSMITH_EXPERIMENT_METADATA", "PYTEST_XDIST_TESTRUNUID", "HOSTED_LANGSERVE_PROJECT_NAME",
)
inert(
    "a setting of LangSmith's remote API client, which cannot run without the key and the endpoint that are forbidden",
    "LANGCHAIN_CUSTOM_HEADERS", "LANGSMITH_TENANT_ID",
)
inert(
    "the standard OpenTelemetry exporter settings, which the platform's own exporter reads (T013b); LangSmith reads them only on the OpenTelemetry "
    "route, which is forbidden",
    "OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_HEADERS", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_SERVICE_NAME",
)
inert(
    "relaxes the check of a helper that the application does not call, or the build mode of a library's models",
    "LANGCHAIN_ENV", "GOOGLE_GENAI_USE_VERTEXAI", "DEFER_PYDANTIC_BUILD", "LC_OUTPUT_VERSION",
)
inert(
    "LangGraph's own settings, none of which sends anything anywhere: limits, a hardening to set (strict MessagePack) and the key of the "
    "encrypted serializer (a secret, never printed)",
    "LANGGRAPH_DEFAULT_RECURSION_LIMIT", "LANGGRAPH_DELTA_MAX_SUPERSTEPS_SINCE_SNAPSHOT", "LANGGRAPH_STRICT_MSGPACK", "LANGGRAPH_AES_KEY",
    "__LANGGRAPH_DEFER_LOOPBACK_TRANSPORT",
)
inert("the driver's connection defaults and implementation choice, which the platform's DSN and pins settle", "PGHOST", "PGHOSTADDR", "PGPORT",
      "PSYCOPG_IMPL", "PSYCOPG_WAIT_FUNC")


def forbidden() -> set[str]:
    return {*FORBIDDEN_TRUTHY, *FORBIDDEN_PRESENT, *FORBIDDEN_LEVELS}


def test_every_variable_that_the_locked_libraries_read_is_either_forbidden_in_production_or_classified_as_inert() -> None:
    unclassified = sorted(set(library_reads()) - forbidden() - set(INERT))
    assert unclassified == [], (
        "a release of the closure reads an environment variable that the production check has not classified (specs/009-platform T129): "
        "decide whether it turns tracing, an export route, a callback handler or a remote endpoint on; if it does, add it to the lists in "
        "platform/domain/production.py with its test, if not add it to INERT here with the reason: " + ", ".join(unclassified)
    )


def test_the_table_of_inert_variables_holds_only_what_the_libraries_read_and_nothing_that_is_forbidden() -> None:
    assert sorted(set(INERT) - set(library_reads())) == [], "an inert entry that no library reads any more: take it out"
    assert set(INERT) & forbidden() == set()


def stopping_value(name: str) -> str:
    if name in FORBIDDEN_TRUTHY:
        return "true"
    if name in FORBIDDEN_PRESENT:
        return "set"
    return sorted(FORBIDDEN_LEVELS[name])[0]


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("name", sorted(set(library_reads()) - set(INERT)))
def test_each_variable_that_a_locked_library_reads_to_turn_something_on_stops_a_pilot_process_and_a_staging_one(name: str) -> None:
    for environment in ("pilot", "staging"):
        assert validate_environment({ENV_VAR: environment, name: stopping_value(name)}) == (f"forbidden:{name}",), name
    assert validate_environment({ENV_VAR: "development", name: stopping_value(name)}) == ()


@pytest.mark.parametrize("name", sorted(INERT))
def test_an_inert_variable_does_not_stop_a_process(name: str) -> None:
    assert validate_environment({ENV_VAR: "pilot", name: "anything"}) == ()


def test_the_variables_of_the_decision_are_all_forbidden_by_name() -> None:
    """The ones that the issue was about, written out: `langsmith.utils.tracing_is_enabled` reads `TRACING_V2` and `TRACING` in both of its
    namespaces, so four names, and the plain tracer needs a key or an endpoint to send anything: all of them stop the process."""
    for name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
        assert name in FORBIDDEN_TRUTHY
    for name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGGRAPH_API_KEY", "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", "LANGSMITH_RUNS_ENDPOINTS"):
        assert name in FORBIDDEN_PRESENT
