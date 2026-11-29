"""What a context sends to a model and what it gets back (specs/009-platform FR-PLT-5, PLT-D4): a `ModelRequest` on a named route, and
either a `ModelReply` or a `ModelFailure`, never an exception.

A model's output is untrusted input to the domain (constitution IV): `ModelReply.text` is the model's words, the caller parses and
validates them (`schema` makes the model answer in JSON, the gateway only checks that it is a JSON object). A request holds the
prompt, which may hold a child's words: it is kept out of every `repr`, and nothing that leaves the gateway (a failure, a log line,
a metric) quotes it. A failure carries a kind and a few numbers, never the provider's message, which can echo the prompt.

Pure: the standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "ERROR_TYPES", "MAX_PROMPT_CHARS", "FailureKind", "ModelFailure", "ModelReply", "ModelRequest", "PromptBlock", "Usage", "request_hash",
]

MAX_PROMPT_CHARS = 200_000
MAX_SCHEMA_CHARS = 20_000
MAX_TOKENS_LIMIT = 128_000
_ROUTE = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+")
_MODEL = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+")

ERROR_TYPES = frozenset({
    "invalid_request_error", "authentication_error", "billing_error", "permission_error", "not_found_error", "request_too_large",
    "rate_limit_error", "api_error", "overloaded_error",
})
"""The provider's error types that are kept, from the API's list; anything else is not recorded."""


class FailureKind(Enum):
    TIMEOUT = "timeout"  # no answer in time (or the provider says the request timed out)
    UNAVAILABLE = "unavailable"  # the provider could not be reached, or answered 5xx or 529 (overloaded)
    RATE_LIMITED = "rate_limited"  # 429; `retry_after_s` when the provider said how long
    REFUSED = "refused"  # the model or its safety classifiers declined, after the server-side fallbacks (`stop_reason: refusal`)
    NOT_PERMITTED = "not_permitted"  # the guardian's disclosure does not cover this processor: nothing was sent (FAM-P2)
    AUTH = "auth"  # the credentials were refused or the account cannot pay: a fault of configuration, not retryable
    REJECTED = "rejected"  # the provider (or the gateway) found the request wrong: a defect of the caller, not retryable
    BAD_REPLY = "bad_reply"  # an answer outside the contract: no text, not JSON where a schema was given, an unexpected stop
    TRUNCATED = "truncated"  # the answer hit `max_tokens`: it is cut, not used
    GEO_MISMATCH = "geo_mismatch"  # the provider says inference ran somewhere other than the route's geography (PLT-D11)
    UNKNOWN_ROUTE = "unknown_route"
    NOT_RECORDED = "not_recorded"  # replay: no recording for this request
    INTERNAL = "internal"  # a defect in the gateway itself: counted and summarised, never raised


@dataclass(frozen=True)
class PromptBlock:
    """A part of the system prompt. `cache` marks the end of a stable prefix: everything up to and including it may be cached by the
    provider (put the persona, the rules and the frozen plan first and the volatile parts last)."""

    text: str = field(repr=False)
    cache: bool = False

    def __post_init__(self) -> None:
        if not (isinstance(self.text, str) and self.text.strip() and len(self.text) <= MAX_PROMPT_CHARS):
            raise ValueError("a prompt block is a non-empty text")
        if not isinstance(self.cache, bool):
            raise ValueError("cache is a flag")


@dataclass(frozen=True)
class ModelRequest:
    """One call on a route. The route says which model, effort, processor and limits; the request says what to ask.

    There is no message thread, no sampling parameter and no tool: a turn is one system prompt and one user turn, and the context
    puts whatever history it wants the model to see into the user turn (constitution I: no threads on child-data routes)."""

    route: str
    system: str | tuple[PromptBlock, ...] = field(repr=False)
    user: str = field(repr=False)
    schema: Mapping[str, object] | None = field(default=None, repr=False)
    max_tokens: int | None = None  # at most the route's
    timeout_s: float | None = None  # at most the route's

    def __post_init__(self) -> None:
        if not (isinstance(self.route, str) and _ROUTE.fullmatch(self.route) and len(self.route) <= 64):
            raise ValueError("a route is a code name such as tutoring.realize")
        if isinstance(self.system, str):
            object.__setattr__(self, "system", (PromptBlock(self.system),))
        elif not (isinstance(self.system, tuple) and self.system and all(isinstance(b, PromptBlock) for b in self.system)):
            raise ValueError("a system prompt is a text or a tuple of prompt blocks")
        if not (isinstance(self.user, str) and self.user.strip() and len(self.user) <= MAX_PROMPT_CHARS):
            raise ValueError("the user turn is a non-empty text")
        if self.schema is not None:
            try:
                text = json.dumps(self.schema, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError) as error:
                raise ValueError("a schema is a JSON object") from error
            if not isinstance(self.schema, Mapping) or len(text) > MAX_SCHEMA_CHARS:
                raise ValueError("a schema is a JSON object of at most 20000 characters")
        if self.max_tokens is not None and not (type(self.max_tokens) is int and 1 <= self.max_tokens <= MAX_TOKENS_LIMIT):
            raise ValueError("max_tokens is a positive integer")
        timeout = self.timeout_s
        if timeout is not None and not (isinstance(timeout, int | float) and not isinstance(timeout, bool) and timeout > 0):
            raise ValueError("a timeout is positive")

    @property
    def system_blocks(self) -> tuple[PromptBlock, ...]:
        assert isinstance(self.system, tuple)  # normalised in __post_init__
        return self.system


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __post_init__(self) -> None:
        for value in (self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_write_tokens):
            if not (type(value) is int and value >= 0):
                raise ValueError("token counts are non-negative integers")


@dataclass(frozen=True)
class ModelReply:
    text: str = field(repr=False)  # the model's words: untrusted input to the domain
    model: str  # the model that answered: another one than the route's when a server-side fallback ran
    usage: Usage
    stop_reason: str
    route: str
    config_hash: str  # of the route's exact configuration (PLT-D15): what a capability benchmark is bound to
    fallback_used: bool = False
    inference_geo: str | None = None  # where the provider says inference ran

    def __post_init__(self) -> None:
        if not (isinstance(self.model, str) and _MODEL.fullmatch(self.model)):
            raise ValueError("a model is a code name such as claude-opus-5-5")


@dataclass(frozen=True)
class ModelFailure:
    kind: FailureKind
    route: str
    config_hash: str = ""  # empty when no route was found
    http_status: int | None = None
    retry_after_s: float | None = None
    error_type: str | None = None  # the provider's error type, from ERROR_TYPES

    def __post_init__(self) -> None:
        if not isinstance(self.kind, FailureKind):
            raise ValueError("a failure has a kind")
        if self.error_type is not None and self.error_type not in ERROR_TYPES:
            raise ValueError("an error type is one of the API's")

    @property
    def retryable(self) -> bool:
        """Whether asking again may help: a timeout, an outage or a rate limit may pass; a refusal, a rejection or a defect will not."""
        return self.kind in (FailureKind.TIMEOUT, FailureKind.UNAVAILABLE, FailureKind.RATE_LIMITED)


def request_hash(request: ModelRequest) -> str:
    """The key of record and replay: a SHA-256 over what the request asks (route, system blocks, user turn, schema, max tokens), in a
    form that does not depend on the order of a schema's keys. The timeout is not part of what is asked."""
    content = {
        "v": 1,
        "route": request.route,
        "system": [[block.text, block.cache] for block in request.system_blocks],
        "user": request.user,
        "schema": None if request.schema is None else json.loads(json.dumps(request.schema, sort_keys=True)),
        "max_tokens": request.max_tokens,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
