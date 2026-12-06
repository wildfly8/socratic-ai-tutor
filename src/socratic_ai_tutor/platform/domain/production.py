"""Startup validation of a process's environment: no payload-capturing integration in production (specs/009-platform PLT-P1 S4, A2).

A tracing or logging integration that records what a model was asked and what it said would put a learner's words in a vendor's
backend. In staging and in the pilot such a setting stops the process at startup (`ProductionConfigError`); the codes it carries
name the variable, never its value. A process that does not say which environment it runs in is treated as the pilot: unknown means
strict. Development and test machines may use these tools with synthetic data.

The lists were re-read for the closure that LangGraph brings (specs/009-platform T129, PLT-D40; langgraph 1.2.25, langchain-core 1.8.5,
langsmith 0.16.6, locked in `uv.lock`): every environment variable that those libraries read to turn tracing, an export route, a callback
handler or a remote endpoint on is in a list below, and `tests/unit/platform/test_production_libraries.py` scans the installed sources
and fails when a release reads one that is not classified, so that a change of the pins is a re-read.

Pure: the environment is passed in; nothing here reads `os.environ`.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum

__all__ = [
    "ENV_VAR", "FORBIDDEN_LEVELS", "FORBIDDEN_PRESENT", "FORBIDDEN_TRUTHY", "Environment", "ProductionConfigError",
    "environment_of", "require_safe_environment", "validate_environment",
]

ENV_VAR = "SOCRATIC_AI_TUTOR_ENV"


class Environment(Enum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PILOT = "pilot"

    @property
    def is_production(self) -> bool:
        return self in (Environment.STAGING, Environment.PILOT)


class ProductionConfigError(Exception):
    """A setting that must not exist in production does. `codes` name the variables (`forbidden:LANGSMITH_TRACING`)."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        super().__init__("forbidden settings in production: " + ", ".join(codes))
        self.codes = codes


FORBIDDEN_TRUTHY: tuple[str, ...] = (
    "LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGFUSE_ENABLED",
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
)
"""Switches that record prompts and completions when they are true."""

FORBIDDEN_TRUTHY += (
    "LANGSMITH_TRACING_V2",  # `langsmith.utils.tracing_is_enabled` reads TRACING_V2 and TRACING in both namespaces (LANGSMITH_, LANGCHAIN_)
    "LANGSMITH_OTEL_ENABLED", "LANGCHAIN_OTEL_ENABLED", "LANGSMITH_OTEL_ONLY", "LANGCHAIN_OTEL_ONLY",  # that tracer's OpenTelemetry route
)
"""Switches of LangSmith's tracer that the lists above did not name: the second spelling of the tracing switch and the export route through
OpenTelemetry (`langsmith.client._resolve_tracing_mode`)."""

FORBIDDEN_PRESENT: tuple[str, ...] = (
    "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGFUSE_SECRET_KEY", "HELICONE_API_KEY", "TRACELOOP_API_KEY", "LOGFIRE_TOKEN",
)
"""Credentials of tracing vendors: configured at all means the integration can run."""

FORBIDDEN_PRESENT += (
    "LANGGRAPH_API_KEY",  # `langgraph_sdk` and `langgraph.pregel.remote`: the credential of a remote agent server
    "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", "LANGSMITH_RUNS_ENDPOINTS", "LANGCHAIN_RUNS_ENDPOINTS", "LANGCHAIN_BASE_URL",  # run targets
    "LANGCHAIN_HANDLER",  # `langchain_core.callbacks.manager`: the retired v1 tracing handler, on for any value but a few false
    "LANGSMITH_PROFILE", "LANGSMITH_CONFIG_FILE",  # `langsmith._internal._profiles`: a profile file can hold the client's key and endpoint
)
"""Remote endpoints and handlers of the LangChain family: a process that names one is configured to send a run somewhere."""

FORBIDDEN_LEVELS: Mapping[str, frozenset[str]] = {
    "ANTHROPIC_LOG": frozenset({"info", "debug"}),
    "HTTPX_LOG_LEVEL": frozenset({"debug", "trace"}),
    "LANGCHAIN_LOG": frozenset({"info", "debug"}),  # `langsmith._utils._logs.setup_logging` turns its client's and httpx's request log on
    "LANGSMITH_TRACING_MODE": frozenset({"otel", "hybrid"}),  # the export routes of LangSmith's tracer that are not its own backend
    "LANGCHAIN_TRACING_MODE": frozenset({"otel", "hybrid"}),
}
"""SDK and client log levels that print requests and responses, and the tracer modes that export through OpenTelemetry."""

_TRUE = frozenset({"1", "true", "t", "yes", "y", "on"})


def environment_of(environ: Mapping[str, str]) -> Environment:
    """The environment the process says it runs in; missing or unknown is the pilot (fail closed)."""
    value = environ.get(ENV_VAR, "").strip().lower()
    for environment in Environment:
        if environment.value == value:
            return environment
    return Environment.PILOT


def validate_environment(environ: Mapping[str, str], environment: Environment | None = None) -> tuple[str, ...]:
    """The forbidden settings of `environ` in `environment` (default: the one it names), as sorted codes; none outside production."""
    environment = environment if environment is not None else environment_of(environ)
    if not environment.is_production:
        return ()
    found: list[str] = []
    for name in FORBIDDEN_TRUTHY:
        if environ.get(name, "").strip().lower() in _TRUE:
            found.append(f"forbidden:{name}")
    for name in FORBIDDEN_PRESENT:
        if environ.get(name, "").strip():
            found.append(f"forbidden:{name}")
    for name, levels in FORBIDDEN_LEVELS.items():
        if environ.get(name, "").strip().lower() in levels:
            found.append(f"forbidden:{name}")
    return tuple(sorted(found))


def require_safe_environment(environ: Mapping[str, str]) -> Environment:
    """Called by every process at startup: returns the environment, or raises `ProductionConfigError`."""
    environment = environment_of(environ)
    codes = validate_environment(environ, environment)
    if codes:
        raise ProductionConfigError(codes)
    return environment
