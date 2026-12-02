"""The values a curriculum is made of: sources, assets, age bands, plan parameters and the moves a step can produce.

Specs: `003-curriculum` (the ubiquitous language, contracts/curriculum-api.md), `001-tutoring` data-model.md section 6 for the
moves. Everything is immutable. An asset's content hash covers its content and its source (CUR-D9, invariants.md S4), so a
change of text, licence or usage is an edit that needs a new approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from functools import cached_property

from arkacademy.shared.ids import is_valid_id, require_id
from arkacademy.shared.lexicon import has_hangul

from .canonical import content_hash, sha256_hex

PROVIDERS = frozenset({"ark", "mit-day-of-ai", "in-house"})


class StepKind(str, Enum):
    NARRATE = "narrate"
    ASK_OPEN = "ask_open"
    ELICIT = "elicit"
    CHECK = "check"
    RECAP = "recap"


GRADED = frozenset({StepKind.ELICIT, StepKind.CHECK})


class Language(str, Enum):
    EN = "en"
    KO = "ko"


class AssetKind(str, Enum):
    TEXT = "text"
    PICTURE = "picture"


class Usage(str, Enum):
    TEACHING = "teaching"
    ASSESSMENT = "assessment"
    TEACHER = "teacher"  # a teacher's guide (CUR-D24): never retrieved for teaching (CUR-P1), never spoken


# --- moves (001 data-model.md, section 6) ------------------------------------------------------------------------------

RESOLVING = frozenset({"confirm", "reveal", "acknowledge"})  # after these the question's own word may be said


def hint_move(level: int) -> str:
    return f"hint{level}"


def session_moves() -> tuple[str, ...]:
    """The closing and resume moves any step may be interrupted by; their fallbacks are generic (`CUR-D13`)."""
    return ("wrap_up", "re_engage")


def as_pairs(value: object, what: str) -> tuple[tuple[str, str], ...]:
    """A mapping from moves to asset ids, given as a dict or as pairs, kept as pairs sorted by move: equal content then
    has one form and one hash. A move named twice is refused."""
    items = list(value.items()) if isinstance(value, dict) else list(value)  # type: ignore[call-overload]
    if len({move for move, _ in items}) != len(items):
        raise ValueError(f"{what} name each move once")
    for move, asset_id in items:
        if not isinstance(move, str) or not move:
            raise ValueError(f"{what} name moves")
        require_id(asset_id, "an asset id")
    return tuple(sorted((move, asset_id) for move, asset_id in items))


# --- values ------------------------------------------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class Source:
    """Where an asset comes from and the licence under which this product uses it (CUR-D9)."""

    provider: str
    licence: str
    agreement_ref: str | None = None  # the recorded written agreement that lifts a noncommercial licence
    external_id: str | None = None  # the source's own id for the material (Ark Academy's card or lesson id)

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError("a source's provider is ark, mit-day-of-ai or in-house")
        if not isinstance(self.licence, str) or not self.licence.strip():
            raise ValueError("a licence is a name")
        if self.agreement_ref is not None and not is_valid_id(self.agreement_ref):
            raise ValueError("an agreement reference is a short identifier")
        if self.external_id is not None and (not isinstance(self.external_id, str) or not self.external_id.strip()):
            raise ValueError("an external id is a non-empty text")


@dataclass(frozen=True)
class Asset:
    """A text or a picture attached to an item, a step or a fallback. `content` is the text, or a picture's locator."""

    asset_id: str
    kind: AssetKind
    usage: Usage
    language: Language
    source: Source
    content: str
    tags: frozenset[str] = frozenset()  # interests the asset is for; metadata, not part of the hashed content

    def __post_init__(self) -> None:
        require_id(self.asset_id, "an asset id")
        if not isinstance(self.content, str) or not self.content.strip():
            raise ValueError("an asset has content")
        if not (isinstance(self.kind, AssetKind) and isinstance(self.usage, Usage) and isinstance(self.language, Language)):
            raise ValueError("kind, usage and language are of their enumerations")
        if not isinstance(self.source, Source):
            raise ValueError("an asset's source is a Source")
        if not isinstance(self.tags, frozenset) or not all(isinstance(tag, str) and tag.strip() for tag in self.tags):
            raise ValueError("tags are non-empty texts in a frozenset")
        if self.kind is AssetKind.TEXT and has_hangul(self.content) is not (self.language is Language.KO):
            raise ValueError("an English text has no Hangul and a Korean text has some")

    @cached_property
    def content_hash(self) -> str:
        """Over content and source, and the kind, usage and language that decide how it may be used (S4)."""
        return content_hash([self.kind, self.usage, self.language, self.source, self.content])

    @cached_property
    def text_hash(self) -> str | None:
        """The hash `005-safety` binds a verdict to: SHA-256 of the UTF-8 text. A picture has none."""
        return sha256_hex(self.content) if self.kind is AssetKind.TEXT else None


@dataclass(frozen=True)
class AgeBand:
    min_age: int
    max_age: int

    def __post_init__(self) -> None:
        if not (_is_int(self.min_age) and _is_int(self.max_age) and 3 <= self.min_age <= self.max_age <= 12):
            raise ValueError("an age band is two ages from 3 to 12, the first not above the second")

    def contains(self, other: AgeBand) -> bool:
        return self.min_age <= other.min_age and other.max_age <= self.max_age


@dataclass(frozen=True)
class PlanParams:
    """The tutoring parameters a plan carries (001 TUT-D6, WF4) and its first-language support (TUT-D19)."""

    hint_levels: int = 3
    redirects: int = 2
    frustration_threshold: int = 3
    budget_s: int = 720
    wrap_up_reserve_s: int = 60
    discard_gap_s: int = 30
    l1_support: str = "none"

    def __post_init__(self) -> None:
        numbers = (self.hint_levels, self.redirects, self.frustration_threshold, self.budget_s, self.wrap_up_reserve_s,
                   self.discard_gap_s)
        if not (
            all(_is_int(number) for number in numbers)
            and 1 <= self.hint_levels <= 3
            and self.redirects >= 0
            and self.frustration_threshold >= 1
            and self.budget_s > self.wrap_up_reserve_s >= 0
            and self.discard_gap_s >= 0
            and self.l1_support in ("none", "hints")
        ):
            raise ValueError(
                "plan parameters: hint levels 1 to 3, redirects at least 0, frustration threshold at least 1, "
                "a budget above the wrap-up reserve, l1 support none or hints"
            )


_FIXED_MOVES = {
    StepKind.NARRATE: ("narrate",),
    StepKind.RECAP: ("recap",),
    StepKind.ASK_OPEN: ("ask_open", "acknowledge"),
}


def step_moves(kind: StepKind, params: PlanParams) -> tuple[str, ...]:
    """The moves a step of this kind can produce in 001's envelope, each of which needs a fallback text (FR-CUR-2)."""
    if kind in GRADED:
        hints = tuple(hint_move(level) for level in range(1, params.hint_levels + 1))
        redirect = ("redirect",) if params.redirects > 0 else ()
        return ("ask", *hints, *redirect, "reveal", "confirm", "acknowledge")
    return _FIXED_MOVES[kind]
