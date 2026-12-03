"""The model gateway of `009-platform` (FR-PLT-4, FR-PLT-5, T012, T016): the one door through which a context calls a model, and the one
place that knows how: the Anthropic Messages API over `httpx`, with no model SDK, so that nothing else in the repository imports a model
client (Dependency Rule 3; `.importlinter` forbids the progress context from importing this package at all, LRN-I4 S4.3).

A context never imports this package: it is handed a `platform.contracts.ModelPort`. A composition root builds one with `build_gateway`
(async) or `build_sync_gateway`: it refuses to start where a payload-capturing integration is switched on (PLT-P1 S4), reads the key from
`ANTHROPIC_API_KEY` by name, checks every route against the processor registry's entry (FAM-P2 S5) and, only in development and CI with
synthetic data, can record calls for replay. Where the code is: the types and the Messages API in `platform.domain`, the call in
`platform.application.model_gateway`, the HTTP transport in `platform.adapters.anthropic_http`, the fakes in `platform.adapters.fake_model`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from socratic_ai_tutor.platform.adapters.anthropic_http import AnthropicAsyncTransport, AnthropicSyncTransport, key_from_environment
from socratic_ai_tutor.platform.adapters.model_recordings import JsonRecordings
from socratic_ai_tutor.platform.application.model_gateway import (
    Gateway,
    RecordingModel,
    Routes,
    SyncGateway,
    SyncRecordingModel,
    UsageLedger,
)
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.contracts.model import ModelPort, SyncModelPort
from socratic_ai_tutor.platform.domain.production import require_safe_environment
from socratic_ai_tutor.shared.clock import Clock, SystemClock

__all__ = ["build_gateway", "build_sync_gateway"]


def build_gateway(
    routes: Routes,
    *,
    environ: Mapping[str, str] | None = None,
    client: Any = None,  # an `httpx.AsyncClient`, for a test that stands one up on a mock transport; only the adapter names httpx
    clock: Clock | None = None,
    ledger: UsageLedger | None = None,
    telemetry: Telemetry | None = None,
    record_to: Path | None = None,
) -> ModelPort:
    env = os.environ if environ is None else environ
    require_safe_environment(env)
    gateway = Gateway(routes, AnthropicAsyncTransport(key_from_environment(env), client=client), clock or SystemClock(),
                      ledger=ledger, telemetry=telemetry)
    return gateway if record_to is None else RecordingModel(gateway, JsonRecordings(record_to, env))


def build_sync_gateway(
    routes: Routes,
    *,
    environ: Mapping[str, str] | None = None,
    client: Any = None,  # an `httpx.Client`, likewise
    clock: Clock | None = None,
    ledger: UsageLedger | None = None,
    telemetry: Telemetry | None = None,
    record_to: Path | None = None,
) -> SyncModelPort:
    env = os.environ if environ is None else environ
    require_safe_environment(env)
    gateway = SyncGateway(routes, AnthropicSyncTransport(key_from_environment(env), client=client), clock or SystemClock(),
                          ledger=ledger, telemetry=telemetry)
    return gateway if record_to is None else SyncRecordingModel(gateway, JsonRecordings(record_to, env))
