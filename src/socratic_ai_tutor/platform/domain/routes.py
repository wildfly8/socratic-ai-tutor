"""A route: one named way of calling a model, with everything that must be fixed about the call (specs/009-platform FR-PLT-5, PLT-D11,
PLT-D15; TUT-D15).

The model and its effort, the limits, whether the answer is structured, whether the system prompt's stable prefix is cached, whether the
provider re-runs a declined request on another model (server-side refusal fallbacks), where inference runs, whether the route carries
a learner's data (then the consent of the account, a guardian's for a minor, must cover its processor) and which processor entry it
is. `config_hash` is the SHA-256
of all of it and of the adapter's version, reported on every reply, so that a capability benchmark (`007` EVL-I6) is bound to the exact
configuration a call used and a change of any field is a different configuration.

Inference geography (PLT-D11, the owner's decision of 2026-11-27, conditional on the legal review): `us`, never `global`. A route cannot be
built for any other geography; another region needs another adapter and an amendment (PLT-Q16 asks the owner, per jurisdiction).

Pure: the standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

__all__ = [
    "ADAPTER_VERSION", "EFFORTS", "FALLBACK_MODELS", "GEOS", "GEO_MULTIPLIER", "NO_THINKING_OFF", "PRICES", "Price", "Route",
    "cost_micro_usd",
]

ADAPTER_VERSION = "anthropic_messages/1"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
GEOS = ("us",)
"""The inference geographies a route may name (PLT-D11): US-only inference, a defined and disclosable destination."""

FALLBACK_MODELS = frozenset({"claude-opus-5-5"})
"""Models whose declined requests the provider can re-run on another model (server-side `fallbacks`); a Haiku route has none."""

NO_THINKING_OFF = frozenset({"claude-opus-5-5"})
"""Models that return a 400 when thinking is switched off: their depth is set by the effort alone."""

_NAME = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+")
_HASH = re.compile(r"[0-9a-f]{64}")
_PURPOSES = ("lesson", "safety-notice", "audio-review", "research", "vision")
"""The purposes `family.contracts.PURPOSE_SCOPES` publishes (`004`): the domain is pure and keeps its own copy, and a unit test holds the
two to one list. A purpose that the consent scopes do not know is refused here, as `004` refuses it there (fail closed)."""


@dataclass(frozen=True)
class Route:
    name: str  # tutoring.realize
    model: str  # claude-opus-5-5
    entry_hash: str  # the processor-registry entry this route sends to (`family.contracts.entry_hash`)
    effort: str | None = None  # None sends none: the API's default is `medium` on Opus 5.5 and Haiku 5.5, so a lesson's route sets it
    thinking_off: bool = False  # only where the model allows it (not Opus 5.5)
    max_tokens: int = 1024  # on Opus 5.5 thinking counts toward it though it is not returned: leave room, or the answer is `TRUNCATED`
    timeout_s: float = 4.0  # the longest the whole call may take
    connect_timeout_s: float = 2.0
    structured: bool = False  # the answer is JSON that follows a schema the request gives
    cache: bool = True  # honour the request's cache markers on the system prompt
    fallbacks: bool = False  # the provider re-runs a refusal on another model (Opus on the Claude API)
    inference_geo: str = "us"
    learner_data: bool = True  # the call carries a learner's data: it needs the permit of the account (T103 renames the field)
    purpose: str = "lesson"  # the purpose the permit is asked for (`family.contracts.PURPOSE_SCOPES`)

    def __post_init__(self) -> None:
        if not (isinstance(self.name, str) and _NAME.fullmatch(self.name) and len(self.name) <= 64):
            raise ValueError("a route is a code name such as tutoring.realize")
        if not (isinstance(self.model, str) and _NAME.fullmatch(self.model)):
            raise ValueError("a model is a code name such as claude-opus-5-5")
        if not (isinstance(self.entry_hash, str) and _HASH.fullmatch(self.entry_hash)):
            raise ValueError("a route sends to one processor entry, named by its hash")
        if self.effort is not None and self.effort not in EFFORTS:
            raise ValueError("effort is low, medium, high, xhigh or max")
        if self.thinking_off and self.model in NO_THINKING_OFF:
            raise ValueError("this model cannot run without thinking: lower the effort instead")
        if self.thinking_off and self.effort in ("xhigh", "max"):
            raise ValueError("thinking can be switched off only at effort high or below")
        if not (type(self.max_tokens) is int and 1 <= self.max_tokens <= 128_000):
            raise ValueError("max_tokens is a positive integer")
        if not (0 < self.connect_timeout_s <= self.timeout_s):  # which also makes the call's timeout positive
            raise ValueError("timeouts are positive and the connection's is no longer than the call's")
        if self.fallbacks and self.model not in FALLBACK_MODELS:
            raise ValueError("this model has no server-side fallback")
        if self.inference_geo not in GEOS:
            raise ValueError("inference runs in the US (PLT-D11): no other geography is configured")
        if self.purpose not in _PURPOSES:
            raise ValueError("a purpose is one the consent scopes know")

    def config_hash(self, *, host: str, api_version: str) -> str:
        """The exact configuration of a call on this route: every field, the host it goes to, the API version and the adapter's."""
        content = {
            "adapter": ADAPTER_VERSION, "api_version": api_version, "host": host,
            "route": {
                "name": self.name, "model": self.model, "entry_hash": self.entry_hash, "effort": self.effort,
                "thinking_off": self.thinking_off, "max_tokens": self.max_tokens, "timeout_s": self.timeout_s,
                "connect_timeout_s": self.connect_timeout_s, "structured": self.structured, "cache": self.cache,
                "fallbacks": self.fallbacks, "inference_geo": self.inference_geo, "learner_data": self.learner_data,
                "purpose": self.purpose,
            },
        }
        return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# --- what a call costs ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens. One dollar per million tokens is one micro-dollar per token."""

    input: float
    output: float
    cache_read: float
    cache_write: float


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01, cache_write=0.125),
}
"""Provisional: the API's published rates for prompts up to 100K tokens, read on 2026-11-28. A configuration value (PLT-D14): check
the provider's price list and the invoices before the pilot reports unit economics (`008` SC-OUT-9)."""

GEO_MULTIPLIER = {"us": 1.1}  # US-only inference costs 1.1 times the price (PLT-D11)


def cost_micro_usd(
    prices: dict[str, Price], model: str, geo: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int
) -> int | None:
    """The cost of a call in micro-dollars, or None when the model has no price (an unknown cost is not zero)."""
    price = prices.get(model)
    multiplier = GEO_MULTIPLIER.get(geo)
    if price is None or multiplier is None:
        return None
    total = input_tokens * price.input + output_tokens * price.output + cache_read * price.cache_read + cache_write * price.cache_write
    return round(total * multiplier)
