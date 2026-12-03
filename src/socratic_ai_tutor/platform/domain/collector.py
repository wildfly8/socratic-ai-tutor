"""The OpenTelemetry Collector's configuration, rendered from the allow-list (specs/009-platform PLT-P1 S3, PLT-D5).

The collector is the second line of defence: whatever a library emits that does not pass `TelemetryAttributes` still meets the
`redaction` processor of the collector-contrib distribution, which keeps only the attribute keys of the registry
(`allow_all_keys: false`, `allowed_keys`), and a transform that drops every log body that is not one of our event codes. The
configuration is generated here, from `KEYS` under the `socratic.` prefix that every attribute leaves the process with (`WIRE_KEYS`), so the
allow-list of the process and the allow-list of the collector cannot drift and no library's own attribute can share a name with an
allowed one; `check_collector_config` reads a configuration back and names what is wrong.

The text is JSON, which is a valid YAML document, so it parses without a YAML library. **Not run against a collector**: Docker
cannot run where this was built, so the processor options are written from the processors' documentation, not tried
(specs/009-platform plan.md, "As built").
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping

from .telemetry import WIRE_KEYS

__all__ = ["PIPELINES", "check_collector_config", "render_collector_config", "to_text"]

PIPELINES = ("traces", "metrics", "logs")
REDACTION = "redaction"
LOG_BODY = "transform/log_body"
BACKEND = "${env:TELEMETRY_BACKEND_ENDPOINT}"  # PLT-Q2: the backend is the owner's choice; the endpoint is a configuration value

_EVENT_CODE = "^[a-z]+([.][a-z_]+)+$"


def render_collector_config(allowed_keys: Iterable[str] | None = None) -> dict[str, object]:
    """The collector configuration: an OTLP receiver, the redaction processor on every pipeline, a log-body transform on the logs,
    and one OTLP exporter to the backend (PLT-Q2)."""
    keys = sorted(set(allowed_keys if allowed_keys is not None else WIRE_KEYS))
    return {
        "receivers": {"otlp": {"protocols": {"grpc": {"endpoint": "0.0.0.0:4317"}, "http": {"endpoint": "0.0.0.0:4318"}}}},
        "processors": {
            "memory_limiter": {"check_interval": "1s", "limit_percentage": 75, "spike_limit_percentage": 20},
            REDACTION: {"allow_all_keys": False, "allowed_keys": keys, "summary": "silent"},
            LOG_BODY: {
                "error_mode": "ignore",
                "log_statements": [{
                    "context": "log",
                    "statements": [f'set(body, "dropped") where not (IsString(body) and IsMatch(body, "{_EVENT_CODE}"))'],
                }],
            },
            "batch": {},
        },
        "exporters": {"otlphttp": {"endpoint": BACKEND}},
        "service": {"pipelines": {
            "traces": {"receivers": ["otlp"], "processors": ["memory_limiter", REDACTION, "batch"], "exporters": ["otlphttp"]},
            "metrics": {"receivers": ["otlp"], "processors": ["memory_limiter", REDACTION, "batch"], "exporters": ["otlphttp"]},
            "logs": {
                "receivers": ["otlp"], "processors": ["memory_limiter", REDACTION, LOG_BODY, "batch"], "exporters": ["otlphttp"],
            },
        }},
    }


def to_text(config: Mapping[str, object]) -> str:
    return json.dumps(config, indent=2, ensure_ascii=True) + "\n"


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def check_collector_config(config: Mapping[str, object]) -> tuple[str, ...]:
    """What is wrong with a collector configuration, as sorted codes; none when it forwards only allow-listed keys (S3)."""
    problems: list[str] = []
    processors = _mapping(config.get("processors"))
    redaction = _mapping(processors.get(REDACTION))
    if not redaction:
        problems.append("no-redaction-processor")
    else:
        if redaction.get("allow_all_keys") is not False:
            problems.append("allow-all-keys")
        allowed = redaction.get("allowed_keys")
        known = WIRE_KEYS
        if not isinstance(allowed, list) or not allowed:
            problems.append("no-allowed-keys")
        elif not all(isinstance(key, str) and key in known for key in allowed):
            problems.append("unknown-allowed-key")
    pipelines = _mapping(_mapping(config.get("service")).get("pipelines"))
    for name in PIPELINES:
        pipeline = _mapping(pipelines.get(name))
        steps = pipeline.get("processors")
        if not pipeline:
            problems.append(f"missing-pipeline:{name}")
            continue
        if not isinstance(steps, list) or REDACTION not in steps:
            problems.append(f"pipeline-without-redaction:{name}")
        if name == "logs" and (not isinstance(steps, list) or LOG_BODY not in steps or LOG_BODY not in processors):
            problems.append("logs-keep-their-bodies")
    return tuple(sorted(problems))
