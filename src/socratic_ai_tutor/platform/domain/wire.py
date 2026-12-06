"""The Anthropic Messages API on the wire: the request a route and a `ModelRequest` make, and the typed result an answer becomes
(specs/009-platform FR-PLT-5, T012, T016; PLT-D11, PLT-D15).

Written against the API's documentation of 2026-11-28 (API version 2026-10-21), without the vendor's SDK: raw HTTP through an injected
transport (`adapters/anthropic_http.py`). Nothing here does I/O. What the request holds, always: the route's model, `max_tokens`, the
system prompt as blocks (a block marked `cache` carries `cache_control`), one user turn, `inference_geo: "us"` (PLT-D11), the effort
and the structured-output schema under `output_config`, `thinking: {"type": "disabled"}` only where the route says so, and for a route
with fallbacks the `fallbacks: "default"` field with its beta header. What it never holds: a sampling parameter (removed on this API
version), a tool, a thread (`thread` is not ZDR-eligible and a learner's data goes on no thread), or the API key (the transport adds it).

The body's bytes are deterministic (sorted keys, fixed separators), because a prompt cache matches on the bytes of the prefix.

An answer becomes a `ModelReply` only if it is a finished text (`end_turn`) that follows what the route promised (JSON where a schema
was given) and was served where the route pins inference. Everything else is a `ModelFailure` with a kind and a few numbers: the
provider's message is never read, because it can echo the prompt.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .model import ERROR_TYPES, FailureKind, ModelFailure, ModelReply, ModelRequest, Usage
from .routes import Route

__all__ = [
    "API_VERSION", "BASE_URL", "BETA_FALLBACKS", "MESSAGES_PATH", "TransportError", "WireRequest", "WireResponse", "build_wire", "host_of",
    "interpret",
]

API_VERSION = "2026-10-21"
BASE_URL = "https://api.anthropic.com"
MESSAGES_PATH = "/v1/messages"
BETA_FALLBACKS = "server-side-fallback-2026-07-01"
USER_AGENT = "socratic_ai_tutor-platform/0.1"
MAX_RETRY_AFTER_S = 3600.0
_HOST = re.compile(r"https?://([a-z0-9.-]+)(?::[0-9]+)?(?:/.*)?")
_RETRY_AFTER = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,3})?")


@dataclass(frozen=True)
class WireRequest:
    url: str
    headers: tuple[tuple[str, str], ...]  # without the API key: the transport adds it
    body: bytes = field(repr=False)
    timeout_s: float = 4.0
    connect_timeout_s: float = 2.0


@dataclass(frozen=True)
class WireResponse:
    status: int
    body: bytes = field(repr=False)
    retry_after_s: float | None = None


@dataclass(frozen=True)
class TransportError:
    """The call did not get an answer: `timeout` (nothing in time) or `network` (could not be reached, or the connection broke)."""

    kind: str

    def __post_init__(self) -> None:
        if self.kind not in ("timeout", "network"):
            raise ValueError("a transport error is a timeout or a network error")


def host_of(base_url: str) -> str:
    """The host a base URL sends to, which the processor entry must list (FAM-P2 S5)."""
    found = _HOST.fullmatch(base_url)
    if found is None:
        raise ValueError("a base URL is http(s)://host")
    return found.group(1)


def build_wire(route: Route, request: ModelRequest, *, base_url: str = BASE_URL) -> WireRequest:
    """The HTTP request for `request` on `route`, with no key. The body is the same bytes for the same request."""
    max_tokens = min(request.max_tokens or route.max_tokens, route.max_tokens)
    system: list[dict[str, Any]] = []
    for block in request.system_blocks:
        entry: dict[str, Any] = {"type": "text", "text": block.text}
        if block.cache and route.cache:
            entry["cache_control"] = {"type": "ephemeral"}
        system.append(entry)
    body: dict[str, Any] = {
        "model": route.model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": request.user}],
        "inference_geo": route.inference_geo,
    }
    output_config: dict[str, Any] = {}
    if route.effort is not None:
        output_config["effort"] = route.effort
    if request.schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": json.loads(json.dumps(request.schema))}
    if output_config:
        body["output_config"] = output_config
    if route.thinking_off:
        body["thinking"] = {"type": "disabled"}
    headers = [
        ("content-type", "application/json"), ("accept", "application/json"), ("anthropic-version", API_VERSION), ("user-agent", USER_AGENT)
    ]
    if route.fallbacks:
        body["fallbacks"] = "default"
        headers.append(("anthropic-beta", BETA_FALLBACKS))
    timeout = min(request.timeout_s or route.timeout_s, route.timeout_s)
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    return WireRequest(base_url.rstrip("/") + MESSAGES_PATH, tuple(headers), encoded, timeout, min(route.connect_timeout_s, timeout))


# --- the answer ----------------------------------------------------------------------------------------------------------


def _failure(kind: FailureKind, route: Route, config: str, status: int | None = None, retry_after: float | None = None,
             error_type: str | None = None) -> ModelFailure:
    return ModelFailure(kind, route.name, config, status, retry_after, error_type)


def _json(body: bytes) -> Mapping[str, Any] | None:
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _error_type(body: bytes) -> str | None:
    error = (_json(body) or {}).get("error")
    kind = error.get("type") if isinstance(error, dict) else None
    return kind if isinstance(kind, str) and kind in ERROR_TYPES else None


def _count(value: object) -> int:
    return max(value, 0) if type(value) is int else 0


def _retry_after(seconds: float | None) -> float | None:
    if seconds is None or not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_S)


def parse_retry_after(value: str | None) -> float | None:
    """The `retry-after` header as seconds, when it is a plain number; the date form is not used."""
    if value is None or _RETRY_AFTER.fullmatch(value.strip()) is None:
        return None
    return float(value.strip())


def interpret(route: Route, outcome: WireResponse | TransportError, config: str) -> ModelReply | ModelFailure:
    """The typed result of what came back. Total: any input gives a reply or a failure."""
    if isinstance(outcome, TransportError):
        return _failure(FailureKind.TIMEOUT if outcome.kind == "timeout" else FailureKind.UNAVAILABLE, route, config)
    status = outcome.status
    retry_after = _retry_after(outcome.retry_after_s)
    if status == 200:
        return _answer(route, outcome, config)
    error_type = _error_type(outcome.body)
    if status == 429:
        kind = FailureKind.RATE_LIMITED
    elif status in (401, 402, 403):
        kind = FailureKind.AUTH
    elif status == 408:
        kind = FailureKind.TIMEOUT
    elif status >= 500:
        kind = FailureKind.UNAVAILABLE
    elif status >= 400:  # a 4xx: the 5xx were taken above
        kind = FailureKind.REJECTED
    else:
        kind = FailureKind.BAD_REPLY
    return _failure(kind, route, config, status, retry_after if kind is FailureKind.RATE_LIMITED else None, error_type)


def _answer(route: Route, outcome: WireResponse, config: str) -> ModelReply | ModelFailure:
    body = _json(outcome.body)
    bad = _failure(FailureKind.BAD_REPLY, route, config, 200)
    if body is None:
        return bad
    stop = body.get("stop_reason")
    if stop == "refusal":
        return _failure(FailureKind.REFUSED, route, config, 200)
    if stop == "max_tokens":
        return _failure(FailureKind.TRUNCATED, route, config, 200)
    if stop not in ("end_turn", "stop_sequence"):
        return bad
    content = body.get("content")
    if not isinstance(content, list):
        return bad
    text = "".join(
        block["text"] for block in content if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
    )
    if not text.strip():
        return bad
    if route.structured and _json(text.encode()) is None:
        return bad
    model = body.get("model")
    if not (isinstance(model, str) and re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+", model)):
        return bad
    raw_usage = body.get("usage")
    usage_fields: Mapping[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
    geo = usage_fields.get("inference_geo")
    if isinstance(geo, str) and geo != route.inference_geo:
        return _failure(FailureKind.GEO_MISMATCH, route, config, 200)
    usage = Usage(
        _count(usage_fields.get("input_tokens")), _count(usage_fields.get("output_tokens")),
        _count(usage_fields.get("cache_read_input_tokens")), _count(usage_fields.get("cache_creation_input_tokens")),
    )
    return ModelReply(text, model, usage, str(stop), route.name, config, model != route.model, geo if isinstance(geo, str) else None)
