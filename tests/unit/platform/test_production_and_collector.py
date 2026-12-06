"""PLT-P1 S3 and S4: the collector keeps only the registry's keys, and a production process holds no payload-capturing integration."""

from __future__ import annotations

import copy
import json

import pytest

from socratic_ai_tutor.platform.domain.collector import (
    LOG_BODY,
    PIPELINES,
    REDACTION,
    check_collector_config,
    render_collector_config,
    to_text,
)
from socratic_ai_tutor.platform.domain.production import (
    ENV_VAR,
    FORBIDDEN_LEVELS,
    FORBIDDEN_PRESENT,
    FORBIDDEN_TRUTHY,
    Environment,
    ProductionConfigError,
    environment_of,
    require_safe_environment,
    validate_environment,
)
from socratic_ai_tutor.platform.domain.telemetry import WIRE_KEYS

SECRET = "sk-test-not-a-secret-123"


# --- S4: the environment ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [("development", Environment.DEVELOPMENT), ("test", Environment.TEST), ("staging", Environment.STAGING), ("pilot", Environment.PILOT),
     (" Pilot ", Environment.PILOT), ("STAGING", Environment.STAGING), ("", Environment.PILOT), ("prod", Environment.PILOT), ("devel", Environment.PILOT)],
)
def test_the_environment_is_named_by_the_variable_and_unknown_means_the_pilot(value: str, expected: Environment) -> None:
    assert environment_of({ENV_VAR: value}) is expected
    assert environment_of({}) is Environment.PILOT


def test_only_staging_and_the_pilot_are_production() -> None:
    assert [e for e in Environment if e.is_production] == [Environment.STAGING, Environment.PILOT]


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_switches_credentials_and_levels_that_stop_a_production_process_are_exactly_these() -> None:
    """The lists are written out here, not read from the module, because a parametrised test over the module's own list cannot see an entry
    that was taken out of it (PLT-P1/mu-4 removes one and the tests that iterate over what is left all pass)."""
    switches = (
        "LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGFUSE_ENABLED", "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
        "LANGSMITH_TRACING_V2", "LANGSMITH_OTEL_ENABLED", "LANGCHAIN_OTEL_ENABLED", "LANGSMITH_OTEL_ONLY", "LANGCHAIN_OTEL_ONLY",  # T129
    )
    credentials = (
        "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGFUSE_SECRET_KEY", "HELICONE_API_KEY", "TRACELOOP_API_KEY", "LOGFIRE_TOKEN",
        "LANGGRAPH_API_KEY", "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", "LANGSMITH_RUNS_ENDPOINTS", "LANGCHAIN_RUNS_ENDPOINTS",
        "LANGCHAIN_BASE_URL", "LANGCHAIN_HANDLER", "LANGSMITH_PROFILE", "LANGSMITH_CONFIG_FILE",  # T129
    )
    levels = {
        "ANTHROPIC_LOG": {"info", "debug"}, "HTTPX_LOG_LEVEL": {"debug", "trace"},
        "LANGCHAIN_LOG": {"info", "debug"}, "LANGSMITH_TRACING_MODE": {"otel", "hybrid"}, "LANGCHAIN_TRACING_MODE": {"otel", "hybrid"},  # T129
    }
    assert switches == FORBIDDEN_TRUTHY and credentials == FORBIDDEN_PRESENT
    assert {name: set(found) for name, found in FORBIDDEN_LEVELS.items()} == levels
    for name in switches:
        assert validate_environment({ENV_VAR: "pilot", name: "true"}) == (f"forbidden:{name}",)
    for name in credentials:
        assert validate_environment({ENV_VAR: "pilot", name: "x"}) == (f"forbidden:{name}",)
    for name, found in levels.items():
        for level in found:
            assert validate_environment({ENV_VAR: "pilot", name: level}) == (f"forbidden:{name}",)


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("name", FORBIDDEN_TRUTHY)
@pytest.mark.parametrize("truthy", ["1", "true", "TRUE", " yes ", "on", "t", "Y"])
def test_a_tracing_switch_that_is_on_stops_a_production_process(name: str, truthy: str) -> None:
    for environment in ("pilot", "staging"):
        env = {ENV_VAR: environment, name: truthy}
        assert validate_environment(env) == (f"forbidden:{name}",)
        with pytest.raises(ProductionConfigError) as raised:
            require_safe_environment(env)
        assert raised.value.codes == (f"forbidden:{name}",)
        assert str(raised.value) == f"forbidden settings in production: forbidden:{name}"  # the name, never the value


@pytest.mark.parametrize("name", FORBIDDEN_TRUTHY)
@pytest.mark.parametrize("falsy", ["", "0", "false", "no", "off", "maybe", "2"])
def test_a_tracing_switch_that_is_off_is_fine(name: str, falsy: str) -> None:
    assert validate_environment({ENV_VAR: "pilot", name: falsy}) == ()


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize("name", FORBIDDEN_PRESENT)
def test_the_credentials_of_a_tracing_vendor_stop_a_production_process_and_the_value_is_never_named(name: str) -> None:
    env = {ENV_VAR: "pilot", name: SECRET}
    assert validate_environment(env) == (f"forbidden:{name}",)
    with pytest.raises(ProductionConfigError) as raised:
        require_safe_environment(env)
    assert SECRET not in str(raised.value) and SECRET not in repr(raised.value.codes)
    assert validate_environment({ENV_VAR: "pilot", name: "  "}) == ()


@pytest.mark.parametrize(("name", "levels"), sorted((n, sorted(v)) for n, v in FORBIDDEN_LEVELS.items()))
def test_an_sdk_that_logs_requests_stops_a_production_process(name: str, levels: list[str]) -> None:
    for level in levels:
        assert validate_environment({ENV_VAR: "staging", name: level.upper()}) == (f"forbidden:{name}",)
    for level in ("warning", "error", "off", ""):
        assert validate_environment({ENV_VAR: "staging", name: level}) == ()


def test_every_problem_is_reported_in_one_sorted_list() -> None:
    env = {ENV_VAR: "pilot", "LANGSMITH_TRACING": "true", "HELICONE_API_KEY": SECRET, "ANTHROPIC_LOG": "debug", "PATH": "/usr/bin"}
    assert validate_environment(env) == ("forbidden:ANTHROPIC_LOG", "forbidden:HELICONE_API_KEY", "forbidden:LANGSMITH_TRACING")
    assert str(ProductionConfigError(("forbidden:A", "forbidden:B"))) == "forbidden settings in production: forbidden:A, forbidden:B"


@pytest.mark.parametrize("environment", ["development", "test"])
def test_development_and_test_may_use_these_tools_with_synthetic_data(environment: str) -> None:
    env = {ENV_VAR: environment, "LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": SECRET, "ANTHROPIC_LOG": "debug"}
    assert validate_environment(env) == () and require_safe_environment(env) is Environment(environment)


def test_an_environment_can_be_judged_as_another_one() -> None:
    env = {ENV_VAR: "development", "LANGSMITH_TRACING": "true"}
    assert validate_environment(env, Environment.PILOT) == ("forbidden:LANGSMITH_TRACING",)
    assert validate_environment({ENV_VAR: "pilot", "LANGSMITH_TRACING": "true"}, Environment.TEST) == ()


def test_a_clean_production_environment_starts() -> None:
    assert require_safe_environment({ENV_VAR: "pilot", "PATH": "/usr/bin", "ANTHROPIC_API_KEY": SECRET}) is Environment.PILOT


# --- S3: the collector ------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_the_rendered_configuration_keeps_only_the_registry_and_passes_its_own_check() -> None:
    config = render_collector_config()
    assert check_collector_config(config) == ()
    redaction = config["processors"][REDACTION]  # type: ignore[index]
    assert redaction["allow_all_keys"] is False and redaction["allowed_keys"] == sorted(WIRE_KEYS)
    for name in PIPELINES:
        steps = config["service"]["pipelines"][name]["processors"]  # type: ignore[index]
        assert REDACTION in steps and steps.index("memory_limiter") < steps.index(REDACTION) < steps.index("batch")
    assert LOG_BODY in config["service"]["pipelines"]["logs"]["processors"]  # type: ignore[index]
    assert config["exporters"] == {"otlphttp": {"endpoint": "${env:TELEMETRY_BACKEND_ENDPOINT}"}}


def test_the_text_is_json_which_is_yaml_and_round_trips() -> None:
    config = render_collector_config()
    text = to_text(config)
    assert text.endswith("\n") and json.loads(text) == config and text.isascii()
    assert check_collector_config(json.loads(text)) == ()


def test_a_chosen_allow_list_is_rendered_sorted_and_without_duplicates() -> None:
    config = render_collector_config(["socratic.node", "socratic.count", "socratic.node"])
    assert config["processors"][REDACTION]["allowed_keys"] == ["socratic.count", "socratic.node"]  # type: ignore[index]
    assert check_collector_config(config) == ()


def _without(config: dict[str, object], *path: str) -> dict[str, object]:
    changed = copy.deepcopy(config)
    cursor: dict[str, object] = changed
    for step in path[:-1]:
        cursor = cursor[step]  # type: ignore[assignment]
    del cursor[path[-1]]
    return changed


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_configuration_without_the_redaction_processor_is_refused() -> None:
    config = render_collector_config()
    assert "no-redaction-processor" in check_collector_config(_without(config, "processors", REDACTION))
    for name in PIPELINES:
        stripped = copy.deepcopy(config)
        stripped["service"]["pipelines"][name]["processors"].remove(REDACTION)  # type: ignore[index]
        assert check_collector_config(stripped) == (f"pipeline-without-redaction:{name}",)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda c: c["processors"][REDACTION].__setitem__("allow_all_keys", True), "allow-all-keys"),
        (lambda c: c["processors"][REDACTION].__delitem__("allow_all_keys"), "allow-all-keys"),
        (lambda c: c["processors"][REDACTION].__setitem__("allowed_keys", []), "no-allowed-keys"),
        (lambda c: c["processors"][REDACTION].__setitem__("allowed_keys", "all"), "no-allowed-keys"),
        (lambda c: c["processors"][REDACTION].__setitem__("allowed_keys", ["socratic.node", "socratic.prompt"]), "unknown-allowed-key"),
        (lambda c: c["processors"][REDACTION].__setitem__("allowed_keys", ["socratic.node", 3]), "unknown-allowed-key"),
        (lambda c: c["processors"][REDACTION].__setitem__("allowed_keys", ["node", "http.url"]), "unknown-allowed-key"),  # a key without our prefix
        (lambda c: c["service"]["pipelines"].__delitem__("traces"), "missing-pipeline:traces"),
        (lambda c: c["service"]["pipelines"]["logs"]["processors"].remove(LOG_BODY), "logs-keep-their-bodies"),
        (lambda c: c["processors"].__delitem__(LOG_BODY), "logs-keep-their-bodies"),
        (lambda c: c["service"]["pipelines"]["logs"].__setitem__("processors", "redaction"), "pipeline-without-redaction:logs"),
    ],
)
def test_each_way_to_let_unlisted_keys_or_log_bodies_through_is_named(change: object, problem: str) -> None:
    config = render_collector_config()
    change(config)  # type: ignore[operator]
    assert problem in check_collector_config(config)


@pytest.mark.parametrize("garbage", [{}, {"processors": 3}, {"service": {"pipelines": []}}, {"processors": {REDACTION: "yes"}}])
def test_a_configuration_that_is_not_one_is_named_not_raised(garbage: dict[str, object]) -> None:
    problems = check_collector_config(garbage)
    assert "no-redaction-processor" in problems and all(p in problems for p in ("missing-pipeline:traces", "missing-pipeline:logs"))
    assert list(problems) == sorted(problems)
