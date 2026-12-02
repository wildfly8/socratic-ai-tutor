"""The processor registry's types, the purposes that need a consent scope, and the checks every outbound adapter makes
(specs/004-family FAM-D11, FAM-P2).

A registry entry is immutable and content-addressed: its identity is the hash of its content, so a change of region,
endpoint, purpose or data categories is a different entry, and a guardian's accepted disclosure (a set of hashes) never
silently covers it. An adapter is built for exactly one entry (`ProcessorGuard`), compares its configured endpoints and
region with the entry's when it starts, and asks the gate token for permission before any byte leaves the service.
`ProcessorEntry` and `ProcessorPermit` keep the names and fields that `006-voice` already uses.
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
LESSON = "lesson"  # recognition, synthesis and the language model for a child's lesson
GUARDIAN_NOTICE = "guardian-notice"  # a notice to a guardian about their child
AUDIO_REVIEW = "audio-review"  # retained audio shared with a processor for quality review
RESEARCH = "research"  # consented recordings in the research track
VISION = "vision"  # camera frames (`010-vision`, only where its gate is open)
# The class purposes (FAM-2026-12-02, FAM-D32): each needs the one scope `group_session`. No registry entry exists for them until the
# owner publishes the disclosure (FAM-Q12); a transfer of a class track is made under the tokens of every child it may carry.
CLASS_TRANSPORT = "class-transport"  # the conference platform that carries a class's audio and video
CLASS_SPEECH = "class-speech"  # recognition of a class track
CLASS_DIARIZATION = "class-diarization"  # separating the speakers of a shared track
CLASS_MODEL = "class-model"  # the model gateway on a class utterance: the facilitator's words and the guard's classifier
CLASS_PURPOSES = frozenset({CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL})
PURPOSE_SCOPES: Mapping[str, str] = MappingProxyType({
    LESSON: "core",
    GUARDIAN_NOTICE: "core",
    AUDIO_REVIEW: "audio",
    RESEARCH: "research",
    VISION: "vision",
    CLASS_TRANSPORT: "group_session",
    CLASS_SPEECH: "group_session",
    CLASS_DIARIZATION: "group_session",
    CLASS_MODEL: "group_session",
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
    and only a change of content, makes a different entry. It reads the six fields and nothing else, so an object of another
    class with the same fields (the stand-in that `006-voice` carries until it imports this one) has the same identity."""
    content = {
        "v": 1,
        "processor": entry.processor,
        "legal_entity": entry.legal_entity,
        "region": entry.region,
        "endpoints": sorted(set(entry.endpoints)),
        "purpose": entry.purpose,
        "data_categories": sorted(set(entry.data_categories)),
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ProcessorEntry:
    """Where a child's data goes when an adapter calls its vendor (FAM-D11): what the guardian is shown and accepts."""

    processor: str
    legal_entity: str
    region: str
    endpoints: tuple[str, ...]
    purpose: str
    data_categories: tuple[str, ...]

    def __post_init__(self) -> None:
        _text(self.processor, "a processor")
        _text(self.legal_entity, "a legal entity")
        _text(self.region, "a region")
        _text(self.purpose, "a purpose")
        _texts(self.endpoints, "endpoints")
        _texts(self.data_categories, "data categories")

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
    """What an outbound adapter asks before it sends: the gate token satisfies it as it is."""

    def permits(self, entry: ProcessorEntry) -> bool: ...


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
        if not token.permits(self.entry, purpose):  # type: ignore[call-arg]
            raise ProcessorNotPermitted("the consent in force does not permit this processor for this purpose")
        return send()

    def call_all(self, tokens: Iterable[ProcessorPermit], purpose: str, send: Callable[[], T]) -> T:
        """The class form (FAM-P2 S6): `send` runs only for a class purpose, when there is at least one token and every token of
        the children the track may carry permits the entry for the purpose; a track with no assignment, or with a refusing
        token, is not sent."""
        held = tuple(tokens)
        if purpose not in CLASS_PURPOSES:  # a class track is never sent under a lesson's purpose and consent
            raise ProcessorNotPermitted("a class track is sent only for a class purpose")
        if not permits_all(self.entry, purpose, held):
            raise ProcessorNotPermitted("the consent in force does not permit this processor for every child of this track")
        return send()


def permits_all(entry: ProcessorEntry, purpose: str, tokens: Iterable[ProcessorPermit]) -> bool:
    """FAM-P2 S6: true iff `tokens` is not empty and every token permits `entry` for `purpose`. An empty set is not a
    permission: a track nobody is assigned to is not sent."""
    held = tuple(tokens)
    return len(held) > 0 and all(token.permits(entry, purpose) for token in held)  # type: ignore[call-arg]
