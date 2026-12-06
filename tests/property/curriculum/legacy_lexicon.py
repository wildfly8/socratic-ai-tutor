"""Generators and the independent oracle of the withdrawn `LeakSpec` and `leaks` (003-curriculum T010, kept for T103).

The Socratic redefinition replaces `LeakSpec` and `leaks` with `TermSpec`, `states` and `covers` (CUR-D16); the old names stay in
`shared/lexicon.py` until `001-tutoring` and `008-outcomes` stop importing them, and these helpers, with `test_lexicon_legacy.py`,
keep testing them until then. When the coordinator deletes `LeakSpec`, `leaks`, `has_hangul` and the Hangul transliteration from the
lexicon, it deletes this file and `test_lexicon_legacy.py` with them (nothing else imports either).

The generators draw pieces of English and Korean with near-misses ("bravery", "아바나나"), glued with separators that may be empty,
so that word boundaries, script changes and particles are exercised. The words are the spec's own examples and invented ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from hypothesis import strategies as st

from socratic_ai_tutor.shared.lexicon import LeakSpec

# --- the independent oracle ------------------------------------------------------------------------------------------------

LETTER, DIGIT, KOREAN = "a-z", "0-9", "가-힣"
WORD_CHARACTER = f"[{LETTER}{DIGIT}{KOREAN}]"


def fold(text: str) -> str:
    """Case-folded, every run of other characters one space, and a space wherever the kind of character changes."""
    folded = re.sub(f"[^{LETTER}{DIGIT}{KOREAN}]+", " ", text.casefold())
    for left, right in ((LETTER, DIGIT), (DIGIT, LETTER), (LETTER, KOREAN), (KOREAN, LETTER), (DIGIT, KOREAN), (KOREAN, DIGIT)):
        folded = re.sub(f"(?<=[{left}])(?=[{right}])", " ", folded)
    return folded.strip()


def occurrences(folded: str, phrase: str, *, open_end: bool = False) -> list[tuple[int, int]]:
    """Spans of `phrase` (folded words) that start a word and, unless `open_end`, end one; overlaps included."""
    words = r" ".join(re.escape(word) for word in phrase.split())
    ending = "" if open_end else f"(?!{WORD_CHARACTER})"
    pattern = f"(?<!{WORD_CHARACTER})(?=({words}{ending}))"
    return [(match.start(), match.start() + len(match.group(1))) for match in re.finditer(pattern, folded)]


def oracle_leaks(
    text: str,
    lexeme: str,
    variants: tuple[str, ...] = (),
    allow_patterns: tuple[str, ...] = (),
    transliterations: tuple[str, ...] = (),
) -> bool:
    folded = fold(text)
    letters = " ".join(ch for ch in fold(lexeme) if ch != " ")
    matches = [
        span
        for form in (fold(lexeme), letters, *(fold(variant) for variant in variants))
        for span in occurrences(folded, form)
    ]
    matches += [span for item in transliterations for span in occurrences(folded, item, open_end=True)]
    allowed = [
        span
        for pattern in allow_patterns
        for span in occurrences(folded, fold(pattern), open_end=re.search(f"[{KOREAN}]$", fold(pattern)) is not None)
    ]
    return any(not any(a <= start and end <= b for a, b in allowed) for start, end in matches)


# --- specs and texts -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Family:
    """A word with the pools its specs draw from, and the near-misses its texts draw from."""

    lexeme: str
    variants: tuple[str, ...]
    allow_patterns: tuple[str, ...]
    transliterations: tuple[str, ...]
    near_misses: tuple[str, ...]


FAMILIES = (
    Family("brave", ("braver", "bravest", "braves", "braving"), ("brave new world",), ("브레이브", "브레이"),
           ("bravery", "bravely", "unbrave", "new", "world", "브레", "용감한")),
    Family("kind", ("kinder", "kindest", "kindly"), ("kind of", "a kind of"), ("카인드",),
           ("kinds", "of", "off", "카인", "친절한")),
    Family("banana", ("bananas",), (), ("바나나", "바나"), ("bananarama", "아바나나", "바나", "맛있는")),
    Family("ice cream", ("ice creams",), ("ice cream soda",), ("아이스크림",), ("ice", "cream", "soda", "아이스", "i scream")),
    Family("sun", ("suns", "sunny"), ("선생님",), ("선", "썬"), ("son", "sung", "선물", "선생", "선생님이", "썬이")),
)
NEUTRAL = ("the", "bird", "is", "very", "big", "small", "happy", "tree", "said", "can", "you", "say", "2", "go", "x")
NEUTRAL_KOREAN = ("이", "는", "를", "새", "나무", "좋아요", "그래요")
SEPARATORS = ("", " ", "  ", "-", ", ", ". ", "!", " … ", "_", "\n", "/", "“", "(", ")", "?")
STRICT_SEPARATORS = tuple(s for s in SEPARATORS if s)  # never empty: neighbouring pieces stay separate words
CASES = (str, str.upper, str.title, str.swapcase)


def _glue(parts: list[tuple[str, int, str]]) -> str:
    return "".join(CASES[case](piece) + separator for piece, case, separator in parts)


def texts_of(pieces: tuple[str, ...] | list[str], *, strict: bool = False, max_size: int = 8) -> st.SearchStrategy[str]:
    """Texts made of the given pieces in random case, glued by random separators (never empty when `strict`)."""
    separators = STRICT_SEPARATORS if strict else SEPARATORS
    return st.lists(
        st.tuples(st.sampled_from(list(pieces)), st.integers(0, len(CASES) - 1), st.sampled_from(separators)),
        max_size=max_size,
    ).map(_glue)


@st.composite
def leak_specs(draw: st.DrawFn, *, allow: bool = True) -> tuple[Family, LeakSpec]:
    """A spec with a random subset of its family's pools. Without `allow`, no allow-pattern."""
    family = draw(st.sampled_from(FAMILIES))
    pick = lambda pool: tuple(draw(st.lists(st.sampled_from(pool), unique=True))) if pool else ()  # noqa: E731
    spec = LeakSpec(
        family.lexeme, pick(family.variants), pick(family.allow_patterns) if allow else (), pick(family.transliterations)
    )
    return family, spec


def pieces_for(family: Family, spec: LeakSpec) -> list[str]:
    letters = [ch for ch in spec.lexeme if ch.isalpha()]
    return [
        *NEUTRAL, *NEUTRAL_KOREAN, *family.near_misses, spec.lexeme, *spec.variants, *spec.allow_patterns,
        *spec.transliterations, *letters, spec.spelled,
    ]


@st.composite
def cases(draw: st.DrawFn, *, allow: bool = True, strict: bool = False) -> tuple[LeakSpec, str]:
    """A spec and a text that often brushes against it."""
    family, spec = draw(leak_specs(allow=allow))
    return spec, draw(texts_of(pieces_for(family, spec), strict=strict))


KOREAN_SYLLABLES = st.text(alphabet="가나다라마바사아자차카타파하이는를", max_size=4)
