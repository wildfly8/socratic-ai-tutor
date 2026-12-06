"""The lexicon: when does a text state a term? (`003-curriculum` FR-CUR-1, CUR-D16, CUR-I2; used by `001`, `008`.)

A `TermSpec` says how one term can appear in a text and `states(text, spec)` says whether it does; `covers(text, accepts)` says
whether a text states one of the specs of a rubric element. The semantics belong to `003-curriculum` (specs/README.md, "Shared
kernel"); `001-tutoring` and `008-outcomes` import this module, so the contract in `specs/003-curriculum/contracts/curriculum-api.md`
is its only API. Everything here is pure: no I/O, no clock, no randomness. English only: the matcher reads the tutor's words (an
inquiry's concealed terms) and the learner's (a rubric's `accepts`, a misconception's `trigger`).

What a text is first turned into: Unicode NFKC, case-folded, with invisible format characters and combining marks removed (so that
a zero-width space or an accent cannot hide a term), and cut into *words*: maximal runs of Latin letters, of letters of any other
script, or of digits; everything else (spaces, punctuation, symbols, the apostrophe of "o'clock") only separates words. A change
of script ends a word, so a particle glued to an English word is a word of its own. A text states a term when it holds a **form** of
it as whole words (the principal form or an alias, a phrase as consecutive words) or the principal form **spelled out** (each
letter a word of its own, whatever separates them: "m-o-d-u-s"; a partly spelled form is not a statement by design). A match that
lies wholly inside an occurrence of an **allow-pattern** does not count ("valid point" for the term "valid"). Synonyms, glosses and
homoglyphs of other scripts are out of scope: concealment is lexical (`001-tutoring` research R10).

**History.** The first design also matched transliterations of a word into another script (`LeakSpec`, `leaks`, `has_hangul`); it
was withdrawn with the Socratic redefinition (2026-12-03, CUR-D16) and deleted in the last step of `003-curriculum` T103 (2026-12-06).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache

__all__ = ["TermSpec", "covers", "normalize", "states"]

# A word is a run of Latin letters (basic, Latin-1 Supplement, Latin Extended-A/B, Latin Extended Additional), a run of letters of any
# other script, or a run of digits; what a form of a term may hold is the Latin letters and the digits.
_LATIN = "a-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff"  # without the signs of multiplication and division
_WORD = re.compile(f"[{_LATIN}]+|\\d+|[^\\W\\d_{_LATIN}]+")
_ENGLISH_WORD = re.compile(f"[{_LATIN}]+|\\d+")
_INVISIBLE = frozenset({"Cf", "Mn"})  # format characters (zero-width, soft hyphen) and combining marks (accents)

Words = tuple[str, ...]
Span = tuple[int, int]


def _drop_invisible(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) not in _INVISIBLE)


def _fold(text: str) -> str:
    """Compatibility forms become plain letters first (a bold capital is then an ordinary capital); marks and format
    characters go before case is folded (a combining mark can fold into a letter) and again after (case folding can
    add marks); the rest is recomposed. The result is lower case and stable for every character."""
    plain = _drop_invisible(unicodedata.normalize("NFKD", text))
    return unicodedata.normalize("NFKC", _drop_invisible(unicodedata.normalize("NFKD", plain.casefold())))


def _words(text: str) -> Words:
    return tuple(_WORD.findall(_fold(text)))


def normalize(text: str) -> str:
    """The words of `text` as the matcher reads them, lower case, one space between neighbours."""
    _require_text(text)
    return " ".join(_words(text))


def _require_text(text: object) -> None:
    if not isinstance(text, str):
        raise TypeError("text is a string")


# --- the spec ----------------------------------------------------------------------------------------------------------


def _collection(values: object, name: str) -> tuple[object, ...]:
    if isinstance(values, str) or not isinstance(values, Iterable):
        raise ValueError(f"{name} is a collection of strings, not one string")
    return tuple(values)


def _english(value: object) -> Words | None:
    """The words of an English form, or None when `value` is not one (not text, no words, or a letter that is not Latin in it)."""
    if not isinstance(value, str):
        return None
    found = _words(value)
    return found if found and all(_ENGLISH_WORD.fullmatch(word) for word in found) else None


# --- matching ----------------------------------------------------------------------------------------------------------


def _occurrences(text: str, pattern: str, open_end: bool = False) -> Iterator[Span]:
    """Where `pattern` (normalized words) starts a word of `text` (normalized words) and, unless `open_end`, ends one.
    Occurrences may overlap."""
    ending = "" if open_end else "(?![^ ])"  # a space, or the end of the text, follows
    for found in re.finditer(f"(?<![^ ])(?=({re.escape(pattern)}{ending}))", text):
        yield found.start(1), found.end(1)


# --- terms: the matcher of the Socratic redefinition (specs/003-curriculum/contracts/curriculum-api.md, CUR-D16) --------------


@dataclass(frozen=True)
class TermSpec:
    """How one term can appear in a text.

    `forms` is non-empty: the principal term first, then its inflections and aliases, each a word or a phrase with at least one
    letter; `allow_patterns` are phrases in which a match does not count ("valid point" for the term "valid"). `spelled` is the
    principal form spelled out letter by letter and is derived. English only: a form with a letter that is not Latin in it is refused.
    """

    forms: tuple[str, ...]
    allow_patterns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        forms = _collection(self.forms, "forms")
        if not forms:
            raise ValueError("a term has at least one form")
        for form in forms:
            words = _english(form)
            if words is None or not any(ch.isalpha() for word in words for ch in word):
                raise ValueError("a form is an English word or phrase with at least one letter")
        allow = _collection(self.allow_patterns, "allow_patterns")
        if any(not isinstance(pattern, str) or not _words(pattern) for pattern in allow):
            raise ValueError("an allow-pattern is a word or phrase")
        object.__setattr__(self, "forms", forms)
        object.__setattr__(self, "allow_patterns", allow)

    @property
    def spelled(self) -> str:
        """The principal form spelled out letter by letter: "m o d u s"."""
        return " ".join("".join(_words(self.forms[0])))


@lru_cache(maxsize=4096)
def _compile_term(spec: TermSpec) -> tuple[frozenset[str], tuple[str, ...]]:
    forms = frozenset({*(normalize(form) for form in spec.forms), spec.spelled})
    return forms, tuple(normalize(pattern) for pattern in spec.allow_patterns)


def states(text: str, spec: TermSpec) -> bool:
    """Whether `text` states the term of `spec`: a form as whole words (a phrase as consecutive words) or the principal form spelled
    out, outside every allow-pattern. Case, punctuation and Unicode compatibility forms do not matter."""
    _require_text(text)
    if not isinstance(spec, TermSpec):
        raise TypeError("spec is a TermSpec")
    words = normalize(text)
    forms, patterns = _compile_term(spec)
    allowed = [span for pattern in patterns for span in _occurrences(words, pattern)]
    return any(not any(a <= start and end <= b for a, b in allowed) for form in forms for start, end in _occurrences(words, form))


def covers(text: str, accepts: Iterable[TermSpec]) -> bool:
    """Whether `text` states one of `accepts`, the specs of a rubric element: the element is covered by those words."""
    _require_text(text)
    if isinstance(accepts, str) or not isinstance(accepts, Iterable):
        raise ValueError("accepts is a collection of term specs, not one value")
    return any(states(text, spec) for spec in accepts)
