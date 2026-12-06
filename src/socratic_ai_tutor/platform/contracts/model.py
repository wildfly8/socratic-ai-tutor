"""The model gateway as other contexts use it (specs/009-platform FR-PLT-5, PLT-D4, PLT-D11): the request, the typed result and the two
ports a context is given.

A context never calls a model any other way, and never builds a client: it is handed a `ModelPort` (async) or a `SyncModelPort`
(for code that is not async), names a **route** (the platform's configuration says which model, effort, limits and processor that
route has), and gets a `ModelReply` or a `ModelFailure`, never an exception. A route that carries a learner's data sends nothing unless
`permit` (the learner gate's `GateToken`, `004-family` FAM-P2) says the guardian accepted that processor for that purpose; without
one the result is `NOT_PERMITTED`.

The reply's `text` is the model's words, untrusted input to the domain (constitution IV): parse it, check it, never let it write to an
aggregate. `config_hash` names the exact configuration of the call (PLT-D15). A failure's `kind` says what to do: fall back to the
domain's pre-approved script (TUT-P3), and ask again only for `retryable` kinds, only if the turn's budget allows.

Mapping for the safety context's stand-in `ModelGateway` (`005-safety`): `TIMEOUT` is `TIMEOUT`, `REFUSED` is `REFUSAL`, `NOT_PERMITTED` is
`NOT_PERMITTED`, `BAD_REPLY` and `TRUNCATED` are `MALFORMED`, every other kind is `ERROR`.
"""

from __future__ import annotations

from typing import Protocol

from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.domain.model import (
    ERROR_TYPES,
    MAX_PROMPT_CHARS,
    FailureKind,
    ModelFailure,
    ModelReply,
    ModelRequest,
    PromptBlock,
    Usage,
    request_hash,
)

__all__ = [
    "ERROR_TYPES", "MAX_PROMPT_CHARS", "FailureKind", "ModelFailure", "ModelPort", "ModelReply", "ModelRequest", "Permit", "PromptBlock",
    "SyncModelPort", "Usage", "request_hash",
]


class Permit(Protocol):
    """What the gateway asks before it sends a learner's data: the learner gate's `GateToken` satisfies it as it is."""

    def permits(self, entry: ProcessorEntry, purpose: str) -> bool: ...


class ModelPort(Protocol):
    async def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure: ...


class SyncModelPort(Protocol):
    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure: ...
