"""The curriculum's published language: the inquiry language (specs/003-curriculum contracts/curriculum-api.md, CUR-D37).

Plain immutable data that other contexts read: `001-tutoring` assembles a session from a `PublishedInquiry` (the teaching questions
only, with their claims, rubric elements, concealed terms and misconceptions), `002-learner-progress` conforms to `ConceptRef`,
`008-outcomes` reads `AssessmentQuestion`. Nothing here imports the curriculum's own domain or application code: the standard
library and the shared kernel's lexicon only (`TermSpec` is the shared kernel's, re-exported so that a consumer imports its
contract from one place).

A session pins an `InquiryRef` (inquiry id, version, content hash) and never sees another version of it (CUR-I3, TUT-P2). Assessment
questions never reach `001-tutoring` (CUR-D6) and materials are not part of the frozen inquiry: they are retrieved (CUR-P1).
Every `Fallback` holds a text a person approved and `005-safety` pre-approved: its `verdict_ref` names the `Preapproved` verdict and
`text_hash` is the SHA-256 (lower-case hexadecimal) of the text that verdict is bound to.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from socratic_ai_tutor.shared.lexicon import TermSpec

__all__ = [
    "AssessmentOption", "AssessmentQuestion", "ClaimRef", "ConceptRef", "Fallback", "Fallbacks", "InquiryRef", "Ladder", "Material",
    "NoInquiry", "Origin", "Phase", "ProgressView", "PublishedClaim", "PublishedConcept", "PublishedInquiry", "PublishedMisconception",
    "PublishedQuestion", "RubricElement", "Source", "TermSpec", "UnknownInquiry",
]

Phase = Literal["pre", "explain"]
"""Where a question is: `pre` before it is resolved, `explain` from its resolution on (CUR-D35)."""


@dataclass(frozen=True)
class ConceptRef:
    """An idea an inquiry teaches. The id is minted once and kept across versions and inquiries (CUR-D32)."""

    concept_id: str


@dataclass(frozen=True)
class InquiryRef:
    """A published inquiry at a version: what a session pins (CUR-D3). `content_hash` is `sha256:` and 64 hexadecimal digits."""

    inquiry_id: str
    version: int
    content_hash: str


@dataclass(frozen=True)
class ClaimRef:
    inquiry: InquiryRef
    claim_id: str


@dataclass(frozen=True)
class Fallback:
    """A text with the verdict that lets it be said as it stands (TUT-P1): `text_hash` is the SHA-256 of `text`."""

    text: str
    text_hash: str
    verdict_ref: str


@dataclass(frozen=True)
class RubricElement:
    """One thing an articulation should say; covered when the learner's words state one of the `accepts` specs."""

    element_id: str
    description: str
    accepts: tuple[TermSpec, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "accepts", tuple(self.accepts))


@dataclass(frozen=True)
class PublishedMisconception:
    misconception_id: str
    description: str  # not said
    trigger: TermSpec  # recognises the error in the learner's words
    probe: Fallback
    challenge: Fallback


@dataclass(frozen=True)
class PublishedClaim:
    claim_id: str
    concepts: tuple[str, ...]  # concept ids, the principal first (CUR-D32)
    statement: str  # not said
    rubric: tuple[RubricElement, ...]
    concealed: tuple[TermSpec, ...]
    misconceptions: tuple[PublishedMisconception, ...] = ()  # in the order of the authors

    def __post_init__(self) -> None:
        for name in ("concepts", "rubric", "concealed", "misconceptions"):
            object.__setattr__(self, name, tuple(getattr(self, name)))


@dataclass(frozen=True)
class Ladder:
    """The four scaffold texts of one teaching question: L1 re-ask in other words, L2 a narrower question, L3 an example or an
    analogy, L4 a partial explanation. None of them states a concealed term (CUR-D28)."""

    l1: Fallback
    l2: Fallback
    l3: Fallback
    l4: Fallback

    def at(self, level: int) -> Fallback:
        if not isinstance(level, int) or isinstance(level, bool) or level not in (1, 2, 3, 4):
            raise ValueError("a ladder level is 1 to 4")
        return (self.l1, self.l2, self.l3, self.l4)[level - 1]


@dataclass(frozen=True)
class PublishedQuestion:
    question_id: str
    claim_id: str
    position: int  # 1-based among the teaching questions, in order: what the concealment computation uses
    text: Fallback
    ladder: Ladder
    explanation: Fallback
    acknowledge: Fallback
    redirect: Fallback


@dataclass(frozen=True)
class Origin:
    """The knowledge-base file an inquiry comes from (CUR-D30): its id, name, modified time and the hash of its body."""

    document_id: str
    name: str
    modified_at: datetime
    content_hash: str


@dataclass(frozen=True)
class Source:
    provider: str  # in-house
    licence: str  # in-house
    origin: Origin


@dataclass(frozen=True)
class PublishedConcept:
    concept_id: str
    label: str


@dataclass(frozen=True)
class Fallbacks:
    """The five inquiry-level texts: one for every move of `001`'s envelope that no question owns (CUR-D13)."""

    frame: Fallback
    probe: Fallback  # the generic follow-up for a claim that covers part of the rubric and matches no misconception
    summarise: Fallback
    wrap_up: Fallback
    re_engage: Fallback


@dataclass(frozen=True)
class PublishedInquiry:
    """A published inquiry version, the teaching questions only. The concealed terms of its claims are pairwise disjoint (WF4)."""

    ref: InquiryRef
    title: Fallback
    for_minors: bool
    source: Source
    concepts: tuple[PublishedConcept, ...]
    claims: tuple[PublishedClaim, ...]
    questions: tuple[PublishedQuestion, ...]  # teaching questions, in order
    fallbacks: Fallbacks
    prerequisites: tuple[str, ...] = ()  # inquiry ids

    def __post_init__(self) -> None:
        for name in ("concepts", "claims", "questions", "prerequisites"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def claim(self, claim_id: str) -> PublishedClaim | None:
        return next((claim for claim in self.claims if claim.claim_id == claim_id), None)

    def question(self, question_id: str) -> PublishedQuestion | None:
        return next((question for question in self.questions if question.question_id == question_id), None)


@dataclass(frozen=True)
class Material:
    """An approved retrievable asset of a pinned version, attached to a teaching question (CUR-P1)."""

    material_id: str
    question_id: str
    usage: Literal["scaffold", "explanation"]
    kind: Literal["excerpt", "example", "analogy", "counter_example"]
    text: str
    text_hash: str
    locator: str | None = None  # where an excerpt sits in the essay: a heading or a paragraph number


@dataclass(frozen=True)
class AssessmentOption:
    option_id: str
    text: Fallback
    correct: bool


@dataclass(frozen=True)
class AssessmentQuestion:
    """An assessment question of one claim: never part of a `PublishedInquiry` and never asked by the tutor (CUR-D6)."""

    inquiry: InquiryRef
    question_id: str
    claim_id: str
    concepts: tuple[str, ...]
    format: Literal["explain", "choice"]
    text: Fallback
    options: tuple[AssessmentOption, ...] = ()  # for `choice`: exactly one holds
    rubric: tuple[RubricElement, ...] = ()  # the claim's, for `explain`
    concealed: tuple[TermSpec, ...] = ()  # the claim's, for the leak check of `008`

    def __post_init__(self) -> None:
        for name in ("concepts", "options", "rubric", "concealed"):
            object.__setattr__(self, name, tuple(getattr(self, name)))


def _as_ids(values: Collection[str]) -> frozenset[str]:
    if isinstance(values, str):
        raise ValueError("a collection of ids, not one id")
    return frozenset(values)


@dataclass(frozen=True)
class ProgressView:
    """What `next_inquiry` reads of `002-learner-progress`: ids only, no learner data. `resolved_claims` maps an inquiry id to the ids
    of the claims the learner has evidence for, whatever the outcome; `met_concepts` are concept ids. An inquiry is complete when
    every claim of its teaching questions is resolved (the curriculum, which knows the claims, decides it)."""

    resolved_claims: Mapping[str, Collection[str]] = field(default_factory=dict)
    met_concepts: Collection[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "resolved_claims", {key: _as_ids(value) for key, value in dict(self.resolved_claims).items()})
        object.__setattr__(self, "met_concepts", _as_ids(self.met_concepts))


@dataclass(frozen=True)
class NoInquiry:
    """Why `next_inquiry` has none to give: `unknown_course`, `course_complete`, `unpublished` or `blocked`."""

    reason: Literal["unknown_course", "course_complete", "unpublished", "blocked"]


class UnknownInquiry(Exception):
    """A reference that no published or retired version holds. The message names ids only."""
