"""`ItemVersion`: one word to teach, at a version (specs/003-curriculum, the ubiquitous language; CUR-D11).

The texts of an item (explanation, examples, seeds, fallbacks) are assets of the plan version that contains it; the item
holds their ids. What the item holds itself is its *lexical data*: the leak spec (variants, allow-patterns and Hangul
transliterations) and the pronunciations (the Korean-transfer variants of CUR-D11). Educators approve that block by its hash
like any text, with a bilingual educator when it holds Korean.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.lexicon import LeakSpec

from .canonical import content_hash
from .content import AgeBand, as_pairs

WORD_SETS = frozenset({"A", "B", "C"})  # CUR-D1: A and B are assessed, C is practice


@dataclass(frozen=True, order=True)
class ItemRef:
    item_id: str
    version: int

    def __post_init__(self) -> None:
        require_id(self.item_id, "an item id")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")


@dataclass(frozen=True)
class Pronunciation:
    """What counts as saying the word: accepted forms, the Korean-transfer variants educators approved, tolerances."""

    accepted: tuple[str, ...] = ()
    korean_transfer: tuple[str, ...] = ()
    tolerance: float = 0.8
    wide_tolerance: float = 0.6

    def __post_init__(self) -> None:
        object.__setattr__(self, "accepted", tuple(self.accepted))
        object.__setattr__(self, "korean_transfer", tuple(self.korean_transfer))
        forms = (*self.accepted, *self.korean_transfer)
        if not all(isinstance(form, str) and form.strip() for form in forms):
            raise ValueError("a pronunciation is a non-empty text")
        numbers = (self.tolerance, self.wide_tolerance)
        if not (all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in numbers)
                and 0 <= self.wide_tolerance <= self.tolerance <= 1):
            raise ValueError("tolerances lie between 0 and 1, the wide one not above the narrow one")


@dataclass(frozen=True)
class AssessmentSpec:
    """The assessment pictures of a word: a four-picture choice set and the expressive prompt (CUR-D6, `008-outcomes`)."""

    choices: tuple[str, ...]  # asset ids of four pictures, usage assessment
    target: str  # the choice that shows the word
    prompt: str | None = None  # asset id of the expressive prompt (a text)

    def __post_init__(self) -> None:
        object.__setattr__(self, "choices", tuple(self.choices))
        if len(self.choices) != 4 or len(set(self.choices)) != 4 or self.target not in self.choices:
            raise ValueError("a choice set is four different pictures, one of them the target")
        for asset_id in (*self.choices, *(() if self.prompt is None else (self.prompt,))):
            require_id(asset_id, "an asset id")


@dataclass(frozen=True)
class ItemVersion:
    ref: ItemRef
    leak_spec: LeakSpec
    pronunciation: Pronunciation
    explanation: str  # asset id
    examples: tuple[str, ...]
    story_seeds: tuple[str, ...]
    hint_seeds: tuple[str, ...]  # asset ids of levels 1 to 3
    fallbacks: tuple[tuple[str, str], ...]  # (move, asset id) for a review check of this word on its own
    age_band: AgeBand
    level: str
    picture: str | None = None  # asset id of the teaching picture
    assessment: AssessmentSpec | None = None
    word_set: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.ref, ItemRef) or not isinstance(self.leak_spec, LeakSpec):
            raise ValueError("an item has a reference and a leak spec")
        if not isinstance(self.pronunciation, Pronunciation) or not isinstance(self.age_band, AgeBand):
            raise ValueError("an item has a pronunciation and an age band")
        if not isinstance(self.level, str) or not self.level.strip():
            raise ValueError("a level is a name")
        if self.word_set is not None and self.word_set not in WORD_SETS:
            raise ValueError("a word set is A, B or C")
        if self.assessment is not None and not isinstance(self.assessment, AssessmentSpec):
            raise ValueError("an assessment is an AssessmentSpec")
        for name in ("examples", "story_seeds", "hint_seeds"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, "fallbacks", as_pairs(self.fallbacks, "fallbacks"))
        for asset_id in self.asset_ids():
            require_id(asset_id, "an asset id")

    @property
    def item_id(self) -> str:
        return self.ref.item_id

    @cached_property
    def lexical_hash(self) -> str:
        """The hash educators approve for the item's linguistic data: leak spec and pronunciations (CUR-D11, FR-CUR-8)."""
        return content_hash([self.ref, self.leak_spec, self.pronunciation])

    @property
    def lexical_id(self) -> str:
        return f"{self.ref.item_id}.v{self.ref.version}.lexical"

    @property
    def has_korean_data(self) -> bool:
        """Whether the lexical data holds Hangul, so that a bilingual educator must approve it (CUR-D10, CUR-D11)."""
        return bool(self.leak_spec.transliterations) or bool(self.pronunciation.korean_transfer)

    def asset_ids(self) -> tuple[str, ...]:
        """Every asset the item names, with the teaching picture and the assessment pictures and prompt."""
        assessment = () if self.assessment is None else (*self.assessment.choices, *([self.assessment.prompt] if self.assessment.prompt else []))
        picture = () if self.picture is None else (self.picture,)
        return (self.explanation, *self.examples, *self.story_seeds, *self.hint_seeds,
                *(asset_id for _, asset_id in self.fallbacks), *picture, *assessment)
