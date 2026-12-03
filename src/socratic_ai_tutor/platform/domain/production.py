"""Startup validation of a process's environment: no payload-capturing integration in production (specs/009-platform PLT-P1 S4, A2).

A tracing or logging integration that records what a model was asked and what it said would put a child's words in a vendor's
backend. In staging and in the pilot such a setting stops the process at startup (`ProductionConfigError`); the codes it carries
name the variable, never its value. A process that does not say which environment it runs in is treated as the pilot: unknown means
strict. Development and test machines may use these tools with synthetic data.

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

FORBIDDEN_PRESENT: tuple[str, ...] = (
    "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGFUSE_SECRET_KEY", "HELICONE_API_KEY", "TRACELOOP_API_KEY", "LOGFIRE_TOKEN",
)
"""Credentials of tracing vendors: configured at all means the integration can run."""

FORBIDDEN_LEVELS: Mapping[str, frozenset[str]] = {
    "ANTHROPIC_LOG": frozenset({"info", "debug"}),
    "HTTPX_LOG_LEVEL": frozenset({"debug", "trace"}),
}
"""SDK and client log levels that print requests and responses."""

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
