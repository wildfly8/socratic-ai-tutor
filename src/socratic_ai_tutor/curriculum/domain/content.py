"""The values an inquiry is made of: ids, authorship, sources and provenance, usages and phases (specs/003-curriculum data-model.md §1).

Specs: `003-curriculum` (the ubiquitous language, data-model.md, contracts/curriculum-api.md). Everything is immutable. A value
that an author or the drafting step may leave out or get wrong is *not* refused here: a draft is allowed to be incomplete and the
checks of publication (`inquiry.completeness`) say what is missing, so that a half-written inquiry can be stored, reviewed and
finished. What is refused here is what no author can mean: an id that is not a slug, a text that is not text, a time that is not a
time, a source whose provider is not the product's own.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from .canonical import is_hash

SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,99}")
UNIT_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,299}")
IN_HOUSE = "in-house"
PROVIDERS = frozenset({IN_HOUSE})
ORIGIN_SYSTEM = "onto-kb"


def is_slug(value: object) -> bool:
    """The rule of every `InquiryId`, `ConceptId`, `ClaimId`, `QuestionId`, `ElementId`, `MisconceptionId` and `MaterialId`."""
    return isinstance(value, str) and SLUG.fullmatch(value) is not None


def require_slug(value: object, what: str = "an id") -> str:
    if not is_slug(value):
        raise ValueError(f"{what} is a slug: lower-case letters, digits, dot, underscore and hyphen, 1 to 100 characters")
    return value  # type: ignore[return-value]


def is_unit_id(value: object) -> bool:
    return isinstance(value, str) and UNIT_ID.fullmatch(value) is not None


def require_text(value: object, what: str = "a text") -> str:
    """A text may be empty (a draft that lacks it is incomplete, not malformed); a value that is not a string is refused."""
    if not isinstance(value, str):
        raise ValueError(f"{what} is a string")
    return value


def is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


class Authorship(StrEnum):
    """Who wrote a unit: the drafting step proposed it, or a person wrote or changed it (CUR-D31)."""

    AI_DRAFTED = "ai-drafted"
    PERSON = "person"


class Usage(StrEnum):
    """Of a retrievable asset (CUR-D35): `scaffold` while the question is open, `explanation` from its resolution on, `assessment`
    for an assessment question (never retrieved for teaching)."""

    SCAFFOLD = "scaffold"
    EXPLANATION = "explanation"
    ASSESSMENT = "assessment"


class QuestionUsage(StrEnum):
    TEACHING = "teaching"
    ASSESSMENT = "assessment"


class Format(StrEnum):
    """Of an assessment question (CUR-D6): answered in the learner's own words, or a stem with options of which one holds."""

    EXPLAIN = "explain"
    CHOICE = "choice"


class MaterialKind(StrEnum):
    EXCERPT = "excerpt"
    EXAMPLE = "example"
    ANALOGY = "analogy"
    COUNTER_EXAMPLE = "counter_example"


Phase = Literal["pre", "explain"]
ALLOWED_USAGES: Mapping[str, tuple[Usage, ...]] = {
    "pre": (Usage.SCAFFOLD,),
    "explain": (Usage.SCAFFOLD, Usage.EXPLANATION),
}
"""What retrieval may return in each phase (CUR-D35, CUR-P1 S3): never `assessment`, never `explanation` before the question is resolved."""


ASSISTANT_ROUTE = "assistant-session"
NO_HASH = "none"


@dataclass(frozen=True)
class DraftRef:
    """The model call that proposed a unit: the route's name, the configuration hash of the reply and the request hash (CUR-D31). The
    aggregate checks the shape only: three non-empty strings. A draft written in an AI assistant's session outside the model port names no
    recorded call, and says so (CUR-D39): its route is `assistant-session` and both hashes are `none`, and `none` is accepted for exactly
    that route; a reference to any other route names a call, so its hashes are values."""

    route: str
    config_hash: str
    request_hash: str

    def __post_init__(self) -> None:
        for value in (self.route, self.config_hash, self.request_hash):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("a draft reference is three non-empty strings: route, configuration hash and request hash")
        none = (self.config_hash == NO_HASH, self.request_hash == NO_HASH)
        if self.route == ASSISTANT_ROUTE and not all(none):
            raise ValueError("a draft written in an assistant's session names no model call: both hashes are none")
        if self.route != ASSISTANT_ROUTE and any(none):
            raise ValueError("a draft reference to a model call has real hashes: none is for the assistant-session route only")


@dataclass(frozen=True)
class Provenance:
    """The knowledge-base file an inquiry comes from, as read at import: its id, name, modified time and the hash of its body (CUR-D30).
    Whether it is well formed is a check of publication (`provenance_ok`, WF10), so that a draft can carry a malformed one."""

    system: str
    document_id: str
    name: str
    modified_at: datetime
    content_hash: str

    def __post_init__(self) -> None:
        for value in (self.system, self.document_id, self.name, self.content_hash):
            require_text(value, "a provenance field")
        if not isinstance(self.modified_at, datetime):
            raise ValueError("a provenance has a modified time")


def provenance_ok(origin: Provenance | None) -> bool:
    """WF10: `system = onto-kb`, a document id, a name, a UTC modified time and a content hash of the form `sha256:` and 64 hex digits."""
    return (
        origin is not None
        and origin.system == ORIGIN_SYSTEM
        and bool(origin.document_id.strip())
        and bool(origin.name.strip())
        and is_utc(origin.modified_at)
        and is_hash(origin.content_hash)
    )


@dataclass(frozen=True)
class Source:
    """Where an inquiry comes from and the licence under which this product uses it (CUR-D12). `provider` and `licence` are part of every
    unit's hash; `origin`, the provenance, of the `structure` unit's only."""

    provider: str
    licence: str
    origin: Provenance | None = None

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError("a source's provider is in-house")
        require_text(self.licence, "a licence")
        if self.origin is not None and not isinstance(self.origin, Provenance):
            raise ValueError("a source's origin is a Provenance")
