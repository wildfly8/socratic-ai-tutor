"""The deterministic matcher: the only source of `Correct`, with its evidence grade (specs/001-tutoring FR-TUT-4, TUT-D7, TUT-D18,
TUT-I7, constitution X; T042, T077).

A model never says an answer was right (TUT-D18): this module does, from the recognizer's hypotheses and the item's own data. It
finds the target word in what the child said, in any of its forms (the lexeme and its variants, the accepted pronunciations, the
Korean-transfer pronunciations educators approved, `003-curriculum` CUR-D11), or near it by a child-tolerant phonetic distance
(`phonetics`), and grades the answer:

* `Confident`: a form was said within the item's tolerance (similarity at least `tolerance`), on a hypothesis whose confidence
  reaches the threshold. Only such an answer, given with no hint in a check, is ever counted as learned (TUT-I7).
* `Doubtful`: a form was said only within the wider benefit-of-the-doubt tolerance (`wide_tolerance`), or on a hypothesis below
  the threshold. The child is confirmed (being told "wrong" after a right answer harms motivation more than a re-ask); the record
  keeps the doubt.

Everything else is `NoMatch`, which says whether the recognizer was unsure: an unsure non-match is re-asked, never called wrong. The
confidence threshold and the two tolerances are configuration (TUT-Q7: they are set from the speech bake-off; the defaults are the
curriculum's). The child's words are read once, through `reveal()`, and no result quotes them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from socratic_ai_tutor.curriculum.contracts import PublishedItem
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec, has_hangul, normalize
from socratic_ai_tutor.tutoring.domain import Grade

from .phonetics import closeness

BAND_EXACT = "exact"  # the lexeme or a variant of it
BAND_APPROVED = "approved"  # an accepted or a Korean-transfer pronunciation, as approved
BAND_TOLERANT = "tolerant"  # within the item's tolerance
BAND_WIDE = "wide"  # only within the benefit-of-the-doubt tolerance


@dataclass(frozen=True)
class AsrHypothesis:
    """One recognition hypothesis: the words (redacted at the edge) and the recognizer's confidence in [0, 1]."""

    text: RedactedText
    confidence: float

    def __post_init__(self) -> None:
        if not isinstance(self.text, RedactedText) or isinstance(self.confidence, bool) or not 0.0 <= self.confidence <= 1.0:
            raise ValueError("a hypothesis is redacted text and a confidence in [0, 1]")


@dataclass(frozen=True)
class MatchConfig:
    """The recognizer-confidence threshold (TUT-Q7)."""

    confidence_threshold: float = 0.6

    def __post_init__(self) -> None:
        if isinstance(self.confidence_threshold, bool) or not 0.0 <= self.confidence_threshold <= 1.0:
            raise ValueError("the confidence threshold lies in [0, 1]")


@dataclass(frozen=True)
class ItemSpec:
    """What counts as saying one word: its forms, the approved pronunciations and the two tolerances."""

    forms: tuple[str, ...]  # the lexeme and its variants: the word itself
    approved: tuple[str, ...] = ()  # accepted pronunciations and Korean-transfer pronunciations
    tolerance: float = 0.8
    wide_tolerance: float = 0.6

    def __post_init__(self) -> None:
        if not self.forms or not 0.0 <= self.wide_tolerance <= self.tolerance <= 1.0:
            raise ValueError("an item has forms and tolerances in [0, 1], the wide one not above the narrow one")
        object.__setattr__(self, "forms", tuple(dict.fromkeys(normalize(form) for form in self.forms)))
        object.__setattr__(self, "approved", tuple(dict.fromkeys(normalize(form) for form in self.approved)))

    @classmethod
    def from_leak(cls, spec: LeakSpec) -> ItemSpec:
        """The item as a plan alone knows it: the lexeme, the variants and the Hangul transliterations (default tolerances)."""
        return cls((spec.lexeme, *spec.variants), spec.transliterations)

    @classmethod
    def from_published(cls, item: PublishedItem) -> ItemSpec:
        """The item as the curriculum published it, pronunciation included."""
        spec, pronunciation = item.leak_spec, item.pronunciation
        approved = (*pronunciation.accepted, *pronunciation.korean_transfer, *spec.transliterations)
        return cls((spec.lexeme, *spec.variants), approved, pronunciation.tolerance, pronunciation.wide_tolerance)


@dataclass(frozen=True)
class Correct:
    grade: Grade
    band: str
    score: float  # the similarity of the best match, in [0, 1]
    confidence: float  # of the hypothesis it was found in


@dataclass(frozen=True)
class NoMatch:
    low_confidence: bool  # the recognizer was unsure: re-ask, never "wrong"


MatchResult = Correct | NoMatch


@dataclass(frozen=True)
class _Found:
    score: float
    band: str
    confidence: float
    grade: Grade


def _windows(words: tuple[str, ...], size: int) -> list[str]:
    return [" ".join(words[start:start + size]) for start in range(len(words) - size + 1)]


def _score(heard: str, wanted: str) -> float:
    """1 for the same words, else the phonetic similarity; a Korean word is matched exactly (the approved lists are the way a
    Korean-accented answer is accepted), never by sound."""
    if heard == wanted:
        return 1.0
    return 0.0 if has_hangul(heard) or has_hangul(wanted) else closeness(heard, wanted)


def _best_in(words: tuple[str, ...], spec: ItemSpec) -> tuple[float, str] | None:
    """The best match of any form of the item in `words`, as (score, band), or None when none reaches the wide tolerance."""
    best: tuple[float, str] | None = None
    for forms, exact_band in ((spec.forms, BAND_EXACT), (spec.approved, BAND_APPROVED)):
        for form in forms:
            for window in _windows(words, len(form.split())):
                score = _score(window, form)
                band = exact_band if score == 1.0 else (BAND_TOLERANT if score >= spec.tolerance else BAND_WIDE)
                if score >= spec.wide_tolerance and (best is None or score > best[0]):
                    best = (score, band)
    return best


def match(hypotheses: Sequence[AsrHypothesis], spec: ItemSpec, config: MatchConfig = MatchConfig()) -> MatchResult:
    """`Correct` with a grade when the item's word was said, else `NoMatch`; see the module's docstring."""
    found: list[_Found] = []
    for hypothesis in hypotheses:
        hit = _best_in(tuple(normalize(hypothesis.text.reveal()).split()), spec)
        if hit is None:
            continue
        score, band = hit
        confident = band != BAND_WIDE and score >= spec.tolerance and hypothesis.confidence >= config.confidence_threshold
        found.append(_Found(score, band, hypothesis.confidence, Grade.CONFIDENT if confident else Grade.DOUBTFUL))
    if found:
        best = max(found, key=lambda f: (f.grade is Grade.CONFIDENT, f.score, f.confidence))
        return Correct(best.grade, best.band, best.score, best.confidence)
    top = hypotheses[0].confidence if hypotheses else 0.0
    return NoMatch(low_confidence=top < config.confidence_threshold)
