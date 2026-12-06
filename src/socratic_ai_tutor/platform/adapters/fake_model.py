"""Fakes of the model gateway for the tests of the contexts that use it (specs/009-platform FR-PLT-5, T012). Synthetic data only.

Two levels. `ScriptedModel` and `ScriptedSyncModel` stand in for a `ModelPort` and a `SyncModelPort`: they answer each route with a scripted
reply or failure (or a function of the request) and keep every request they were given, so that a test can look at what a context asked
(the isolation sweep reads these prompts for another learner's canaries, PLT-P2). `ScriptedTransport` stands one level lower: it is a
transport that answers with Messages API bodies, so that a test can run the real `Gateway` (routes, permit, request building, typed
failures) without a network. `message_body` builds a documented-shape answer.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from socratic_ai_tutor.platform.contracts.model import ModelFailure, ModelReply, ModelRequest, Permit
from socratic_ai_tutor.platform.domain.model import FailureKind, Usage
from socratic_ai_tutor.platform.domain.wire import TransportError, WireRequest, WireResponse

__all__ = ["ScriptedModel", "ScriptedSyncModel", "ScriptedTransport", "message_body", "reply_for"]

Answer = ModelReply | ModelFailure
Script = Mapping[str, Answer | Callable[[ModelRequest], Answer]]


def reply_for(request: ModelRequest, text: str = "Okay.", *, model: str = "claude-opus-5-5", config_hash: str = "fake") -> ModelReply:
    """A reply to `request`, for a script that answers every route alike."""
    return ModelReply(text, model, Usage(10, 5), "end_turn", request.route, config_hash, False, "us")


class _Scripted:
    def __init__(self, script: Script | None = None, default: Answer | Callable[[ModelRequest], Answer] | None = None) -> None:
        self._script = dict(script or {})
        self._default = default
        self.calls: list[ModelRequest] = []
        self.permits: list[Permit | None] = []

    def _answer(self, request: ModelRequest, permit: Permit | None) -> Answer:
        self.calls.append(request)
        self.permits.append(permit)
        chosen = self._script.get(request.route, self._default)
        if chosen is None:
            return ModelFailure(FailureKind.UNKNOWN_ROUTE, request.route)
        return chosen(request) if callable(chosen) else chosen

    @property
    def prompts(self) -> list[str]:
        """Everything that was sent as text (system and user), for a sweep for canaries."""
        return [block.text for request in self.calls for block in request.system_blocks] + [request.user for request in self.calls]


class ScriptedModel(_Scripted):
    async def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> Answer:
        return self._answer(request, permit)


class ScriptedSyncModel(_Scripted):
    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> Answer:
        return self._answer(request, permit)


def message_body(
    text: str = "Okay.",
    *,
    model: str = "claude-opus-5-5",
    stop_reason: str = "end_turn",
    usage: Mapping[str, Any] | None = None,
    **changes: Any,
) -> bytes:
    """A Messages API answer in the documented shape (a `message` with one text block, usage and `inference_geo`)."""
    body: dict[str, Any] = {
        "id": "msg_synthetic_1", "type": "message", "role": "assistant", "model": model, "stop_reason": stop_reason,
        "content": [{"type": "text", "text": text}],
        "usage": dict(usage) if usage is not None else
        {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "inference_geo": "us"},
    }
    body.update(changes)
    return json.dumps(body).encode("utf-8")


class ScriptedTransport:
    """A transport (async and sync both) that answers with `responses` in turn (the last one repeats), or with a function of the
    request, and keeps every request it was given."""

    def __init__(self, *responses: WireResponse | TransportError | Callable[[WireRequest], WireResponse | TransportError]) -> None:
        self._responses = list(responses) or [WireResponse(200, message_body())]
        self.requests: list[WireRequest] = []

    def _next(self, request: WireRequest) -> WireResponse | TransportError:
        self.requests.append(request)
        chosen = self._responses[min(len(self.requests) - 1, len(self._responses) - 1)]
        return chosen(request) if callable(chosen) else chosen

    async def send(self, request: WireRequest) -> WireResponse | TransportError:
        return self._next(request)

    def send_sync(self, request: WireRequest) -> WireResponse | TransportError:
        return self._next(request)

    def sync(self) -> _SyncView:
        """The same script as a `SyncTransport`."""
        return _SyncView(self)


class _SyncView:
    def __init__(self, transport: ScriptedTransport) -> None:
        self._transport = transport

    def send(self, request: WireRequest) -> WireResponse | TransportError:
        return self._transport.send_sync(request)
