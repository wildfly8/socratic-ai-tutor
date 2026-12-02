"""The curriculum's published language (specs/003-curriculum contracts/curriculum-api.md, CUR-D3, CUR-D10, CUR-D11).

Plain immutable data that other contexts read: `001-tutoring` assembles a lesson from a `PublishedPlan` and its
`PublishedItem`s, `002-learner-progress` conforms to `ItemRef`, `008-outcomes` reads `AssessmentAssets`. Nothing here imports
the curriculum's own domain or application code: the standard library and the shared kernel's lexicon only
(`LeakSpec` and `leaks` are the shared kernel's, re-exported for the contract's "LeakSpec use").

A session pins a `PlanRef` (plan id, version, content hash) and never sees another version of it (CUR-I3, TUT-P2).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from arkacademy.shared.lexicon import LeakSpec, leaks

__all__ = [
    "AssessmentAssets",
    "Asset",
    "Fallback",
    "ItemRef",
    "L1Lines",
    "LeakSpec",
    "NoPlan",
    "PlanParams",
    "PlanRef",
    "ProgressView",
    "Pronunciation",
    "PublishedItem",
    "PublishedPlan",
    "PublishedStep",
    "Source",
    "UnknownItem",
    "leaks",
]


@dataclass(frozen=True)
class ItemRef:
    item_id: str
    version: int


@dataclass(frozen=True)
class PlanRef:
    plan_id: str
    version: int
    content_hash: str


@dataclass(frozen=True)
class Source:
    """Where an asset comes from and the licence this product uses it under; part of the asset's hashed content (CUR-D9)."""

    provider: str  # ark, mit-day-of-ai or in-house
    licence: str
    agreement_ref: str | None = None
    external_id: str | None = None


@dataclass(frozen=True)
class Asset:
    asset_id: str
    kind: str  # text or picture
    usage: str  # teaching or assessment
    language: str  # en or ko
    source: Source
    content: str  # the text, or a picture's locator in the media store
    content_hash: str  # over content and source
    tags: frozenset[str] = frozenset()  # interests the asset is for


@dataclass(frozen=True)
class Pronunciation:
    accepted: tuple[str, ...]
    korean_transfer: tuple[str, ...]  # the variants Korean children commonly say, approved by educators (CUR-D11)
    tolerance: float
    wide_tolerance: float


@dataclass(frozen=True)
class Fallback:
    """A pre-approved text for a move: spoken when the realizer fails (TUT-P3). `text_hash` is the verdict's hash."""

    text: str
    text_hash: str
    verdict_ref: str


@dataclass(frozen=True)
class L1Lines:
    """Approved Korean lines of a graded step, quoted verbatim when `l1_support` is `hints` (CUR-D10, TUT-D19)."""

    instruction: str | None
    meaning_cue: str | None
    reexplain: str | None


@dataclass(frozen=True)
class PlanParams:
    """001 TUT-D6's defaults, carried by the plan, and its first-language support."""

    hint_levels: int
    redirects: int
    frustration_threshold: int
    budget_s: int
    wrap_up_reserve_s: int
    discard_gap_s: int
    l1_support: str  # none or hints


@dataclass(frozen=True)
class PublishedStep:
    kind: str  # narrate, ask_open, elicit, check or recap
    item_ref: ItemRef | None
    conceals: tuple[ItemRef, ...]  # the words not to say at this step, computed along the plan (001 WF5)
    assets: tuple[Asset, ...]  # the attached teaching assets
    l1_lines: L1Lines | None


@dataclass(frozen=True)
class PublishedPlan:
    ref: PlanRef
    steps: tuple[PublishedStep, ...]
    fallbacks: Mapping[int, Mapping[str, Fallback]]  # step -> move -> fallback
    session_fallbacks: Mapping[str, Fallback]  # wrap_up and re_engage: texts that say no word of the plan
    params: PlanParams
    level: str = ""
    age_band: tuple[int, int] = (5, 5)


@dataclass(frozen=True)
class PublishedItem:
    ref: ItemRef
    leak_spec: LeakSpec
    explanation: str
    examples: tuple[str, ...]
    story_seeds: tuple[str, ...]
    hint_seeds: tuple[str, ...]  # levels 1 to 3
    pronunciation: Pronunciation
    picture: Asset | None
    fallbacks: Mapping[str, Fallback]  # a check of this word on its own (a review word): move -> fallback
    age_band: tuple[int, int]
    level: str
    word_set: str | None = None  # A or B (assessed) or C (practice)


@dataclass(frozen=True)
class AssessmentAssets:
    """The assessment pictures of one assessed word: a four-picture choice set and the expressive prompt (CUR-D6)."""

    item_ref: ItemRef
    word_set: str
    choices: tuple[Asset, ...]
    target_id: str
    prompt: str | None


@dataclass(frozen=True)
class ProgressView:
    """What `next_plan` needs of a learner's progress (`002-learner-progress` supplies it): ids only, no child data."""

    completed_plans: frozenset[str] = field(default_factory=frozenset)
    introduced_items: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class NoPlan:
    """There is no plan to give: the course is unknown or finished, its next plan is unpublished or blocked."""

    reason: str  # unknown_course, course_complete, unpublished or blocked


class UnknownItem(Exception):
    """An item version that no published plan version contains was asked for."""
