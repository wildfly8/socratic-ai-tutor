"""The processor registry's types, the purposes that need a consent scope, and the checks every outbound adapter makes
(specs/004-family FAM-D11, FAM-P2).

A registry entry is immutable and content-addressed: its identity is the hash of its content, so a change of region,
endpoint, purpose, data categories or retention is a different entry, and an account holder's accepted disclosure (a set of
hashes) never silently covers it. An adapter is built for exactly one entry (`ProcessorGuard`), compares its configured
endpoints and region with the entry's when it starts, and asks the gate token for permission before any byte leaves the
service. `ProcessorEntry` and `ProcessorPermit` keep the names and fields that `006-voice` already uses.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol, TypeVar

# What a transfer is for. Each purpose needs one consent scope; a purpose that is not listed needs none that exists, so it
# is refused (fail closed).
LESSON = "lesson"  # recognition, synthesis and the language model for a learner's lesson
SAFETY_NOTICE = "safety-notice"  # a notice about a learner's safety to whoever the band says receives it (`005` SAF-D35)
AUDIO_REVIEW = "audio-review"  # retained audio shared with a processor for quality review
RESEARCH = "research"  # consented recordings in the research track
VISION = "vision"  # camera frames (`010-vision`, only where its gate is open)
PURPOSE_SCOPES: Mapping[str, str] = MappingProxyType({
    LESSON: "core",
    SAFETY_NOTICE: "core",
    AUDIO_REVIEW: "audio",
    RESEARCH: "research",
    VISION: "vision",
})

T = TypeVar("T")


def scope_for(purpose: str) -> str | None:
    """The consent scope a purpose needs, or None for a purpose this context does not know."""
    return PURPOSE_SCOPES.get(purpose)


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} is a non-empty text")
    return value


def _texts(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, tuple) or not value:
        raise ValueError(f"{what} are a non-empty tuple of texts")
    for item in value:
        _text(item, what)
    return value


def entry_hash(entry: ProcessorEntry) -> str:
    """The entry's identity: a SHA-256 over its content (endpoints and categories as sets), so that a change of any field,
    and only a change of content, makes a different entry. It reads the six fields, and the retention when the entry states one,
    and nothing else: an object of another class with the same fields (the stand-in that `006-voice` carries until it imports
    this one) has the same identity, and so has an entry that states no retention, as every entry did before the field existed
    (a disclosure that was accepted then still names it)."""
    content: dict[str, object] = {
        "v": 1,
        "processor": entry.processor,
        "legal_entity": entry.legal_entity,
        "region": entry.region,
        "endpoints": sorted(set(entry.endpoints)),
        "purpose": entry.purpose,
        "data_categories": sorted(set(entry.data_categories)),
    }
    retention = getattr(entry, "retention", "")
    if retention:
        content["retention"] = retention
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ProcessorEntry:
    """Where a learner's data goes when an adapter calls its vendor (FAM-D11): what the account holder is shown and accepts. The
    retention is how long the processor keeps it, in the words the disclosure shows (FAM-D8, FR-FAM-8); empty while the
    registry states none, and then the entry is the entry it always was."""

    processor: str
    legal_entity: str
    region: str
    endpoints: tuple[str, ...]
    purpose: str
    data_categories: tuple[str, ...]
    retention: str = ""

    def __post_init__(self) -> None:
        _text(self.processor, "a processor")
        _text(self.legal_entity, "a legal entity")
        _text(self.region, "a region")
        _text(self.purpose, "a purpose")
        _texts(self.endpoints, "endpoints")
        _texts(self.data_categories, "data categories")
        if self.retention != "":
            _text(self.retention, "a retention")

    @property
    def hash(self) -> str:
        return entry_hash(self)


@dataclass(frozen=True)
class RegistryRow:
    """One row of the processor registry (`009-platform` builds it, FAM-D11 gives it its meaning): an immutable entry, the
    consent scopes that need it, and whether it is in use. Retiring an entry never rewrites it: an old disclosure still names it."""

    entry: ProcessorEntry
    scopes: frozenset[str]
    active: bool = True


class ProcessorRegistry(Protocol):
    """What this context asks of the registry: its rows, and the hashes of the active entries that scopes need, which a
    guardian's disclosure must cover (FAM-D11, FAM-P2)."""

    def rows(self) -> tuple[RegistryRow, ...]: ...

    def required_for(self, scopes: frozenset[str]) -> frozenset[str]: ...


class ProcessorPermit(Protocol):
    """What an outbound adapter asks before it sends: the gate token satisfies it as it is. The permit is asked **with the purpose**
    (FAM-P2, FAM-D15, `009` PLT-D4: a consent scope covers a purpose, not a processor alone), the same signature as `GateToken.permits` and
    `platform.contracts.Permit`: a stand-in that takes the entry alone cannot be asked for the purpose and is not a permit."""

    def permits(self, entry: ProcessorEntry, purpose: str) -> bool: ...


class ProcessorNotPermitted(Exception):
    """The consent in force does not permit this processor for this purpose. Nothing was sent."""


class EndpointMismatch(Exception):
    """An adapter's configured endpoints or region differ from its registry entry: the process must not start (FAM-P2 S5)."""


def verify_startup(entry: ProcessorEntry, *, endpoints: Iterable[str], region: str) -> None:
    """At startup an adapter compares what it is configured to call with the entry the guardians were shown."""
    configured = set(endpoints)
    if not configured or not configured <= set(entry.endpoints):
        raise EndpointMismatch("the configured endpoints are not all in the processor entry")
    if region != entry.region:
        raise EndpointMismatch("the configured region is not the processor entry's region")


class ProcessorGuard:
    """The check every outbound adapter makes, built for exactly one entry (FAM-P2 S3, S5).

    `call(token, purpose, send)` runs `send` only when the token, obtained in the request's own transaction, permits the
    entry for the purpose; otherwise it raises `ProcessorNotPermitted` and `send` is never called.
    """

    def __init__(self, entry: ProcessorEntry, *, endpoints: Iterable[str], region: str) -> None:
        verify_startup(entry, endpoints=endpoints, region=region)
        self.entry = entry

    def call(self, token: ProcessorPermit, purpose: str, send: Callable[[], T]) -> T:
        if not token.permits(self.entry, purpose):
            raise ProcessorNotPermitted("the consent in force does not permit this processor for this purpose")
        return send()
