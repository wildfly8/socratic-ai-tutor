"""The lexicon: when does a text say a word? (`003-curriculum` FR-CUR-1, CUR-D11, CUR-I2; used by `001-tutoring` TUT-I6.)

A `LeakSpec` says how one word can appear in a text and `leaks(text, spec)` says whether it does. The semantics belong to
`003-curriculum` (specs/README.md, "Shared kernel"); `001-tutoring` and `008-outcomes` import this module, so the contract in
`specs/003-curriculum/contracts/curriculum-api.md` is its only API. Everything here is pure: no I/O, no clock, no randomness.

What a text is first turned into: Unicode NFKC, case-folded, with invisible format characters and combining marks removed
(so that a zero-width space or an accent cannot hide a word), and cut into *words*: maximal runs of Hangul, of other
letters, or of digits; everything else (spaces, punctuation, symbols, the apostrophe of "o'clock") only separates words. A
change of script ends a word, so "brave는" is the word `brave` followed by a particle. Then a text leaks when it holds:

* a **form** of the word as whole words: the lexeme itself or any variant ("braver"), a phrase as consecutive words;
* the word **spelled out**: the letters of the lexeme, each as a word of its own, whatever separates them ("b-r-a-v-e",
  "b r a v e"); a partly spelled word ("br-ave") or an initial-sound cue ("/br/") is not a leak by design;
* a Hangul **transliteration** at the start of a Korean word (eojeol), whatever follows ("바나나를", "브레이브한"); a
  transliteration inside a longer Korean word is not a leak, nor is a Korean gloss ("용감한" for *brave*).

A match that lies wholly inside an occurrence of an **allow-pattern** does not count ("kind of" for *kind*; a Hangul
allow-pattern also covers the Korean word that starts with it, "선생님이"). Synonyms, glosses and homoglyphs of other
scripts are out of scope: concealment is lexical (`001-tutoring` research R10).

**Transition (2026-12-03, CUR-D16).** The Socratic redefinition replaces `LeakSpec` and `leaks` with `TermSpec`, `states` and
`covers` (the section "terms" at the end of this module): English only, the matcher reads the tutor's words (an inquiry's
concealed terms) and the learner's (a rubric's `accepts`, a misconception's `trigger`). The new names are added beside the old
ones so that the contexts still on the withdrawn design keep running while they are rewritten; the old names, the Hangul
transliteration and `has_hangul` are deleted in the last step of `003-curriculum` T103, when `001` and `008` no longer import them.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache

__all__ = ["LeakSpec", "TermSpec", "covers", "has_hangul", "leaks", "normalize", "states"]

# Hangul Jamo, Compatibility Jamo, Jamo Extended-A, Syllables, Jamo Extended-B, Halfwidth Jamo
_HANGUL_RANGES = ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF), (0xFFA0, 0xFFDC))
_HANGUL = "".join(f"{chr(first)}-{chr(last)}" for first, last in _HANGUL_RANGES)
_HANGUL_ONE = re.compile(f"[{_HANGUL}]")
_HANGUL_ALL = re.compile(f"[{_HANGUL}]+")
_WORD = re.compile(f"[{_HANGUL}]+|\\d+|(?:(?![{_HANGUL}])[^\\W\\d_])+")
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
    """The words of `text` as leak detection reads them, lower case, one space between neighbours."""
    _require_text(text)
    return " ".join(_words(text))


def has_hangul(text: str) -> bool:
    """Whether `text` holds a Hangul character (after NFKC, so jamo, half-width and circled forms count)."""
    _require_text(text)
    return _HANGUL_ONE.search(unicodedata.normalize("NFKC", text)) is not None


def _require_text(text: object) -> None:
    if not isinstance(text, str):
        raise TypeError("text is a string")


# --- the spec ----------------------------------------------------------------------------------------------------------


def _collection(values: object, name: str) -> tuple[object, ...]:
    if isinstance(values, str) or not isinstance(values, Iterable):
        raise ValueError(f"{name} is a collection of strings, not one string")
    return tuple(values)


def _english(value: object) -> Words | None:
    """The words of an English form, or None when `value` is not one (not text, no words, or Hangul in it)."""
    if not isinstance(value, str):
        return None
    found = _words(value)
    return found if found and not any(_HANGUL_ONE.match(word) for word in found) else None


@dataclass(frozen=True)
class LeakSpec:
    """How one word can appear in a text (contracts/curriculum-api.md).

    `lexeme` is always a form of the word; `variants` add its inflections ("braver", "bravest"); `allow_patterns` are
    phrases in which a match does not count ("kind of"); `transliterations` are the Hangul forms Korean children know
    ("브레이브", "바나나"), each one Korean word. `spelled` is derived from the lexeme.
    """

    lexeme: str
    variants: tuple[str, ...] = ()
    allow_patterns: tuple[str, ...] = ()
    transliterations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        letters = _english(self.lexeme)
        if letters is None or not any(ch.isalpha() for word in letters for ch in word):
            raise ValueError("a lexeme is an English word or phrase")
        variants = _collection(self.variants, "variants")
        if any(_english(variant) is None for variant in variants):
            raise ValueError("a variant is an English word or phrase")
        allow = _collection(self.allow_patterns, "allow_patterns")
        if any(not isinstance(pattern, str) or not _words(pattern) for pattern in allow):
            raise ValueError("an allow-pattern is a word or phrase")
        transliterations = _collection(self.transliterations, "transliterations")
        if any(not isinstance(item, str) or not _HANGUL_ALL.fullmatch(unicodedata.normalize("NFKC", item))
               for item in transliterations):
            raise ValueError("a transliteration is one Korean word in Hangul")
        object.__setattr__(self, "variants", variants)
        object.__setattr__(self, "allow_patterns", allow)
        object.__setattr__(self, "transliterations", transliterations)

    @property
    def spelled(self) -> str:
        """The lexeme spelled out letter by letter: "b r a v e"."""
        return " ".join("".join(_words(self.lexeme)))


@dataclass(frozen=True)
class _Compiled:
    forms: frozenset[str]  # the lexeme, the variants and the spelled-out letters, as normalized text
    allowed: tuple[tuple[str, bool], ...]  # each allow-pattern, and whether its last word is only a Korean word's start
    transliterations: tuple[str, ...]


@lru_cache(maxsize=4096)
def _compile(spec: LeakSpec) -> _Compiled:
    forms = {normalize(spec.lexeme), spec.spelled, *(normalize(variant) for variant in spec.variants)}
    allowed = tuple((normalize(pattern), _HANGUL_ONE.match(normalize(pattern)[-1]) is not None)
                    for pattern in spec.allow_patterns)
    return _Compiled(frozenset(forms), allowed, tuple(unicodedata.normalize("NFKC", item) for item in spec.transliterations))


# --- matching ----------------------------------------------------------------------------------------------------------


def _occurrences(text: str, pattern: str, open_end: bool = False) -> Iterator[Span]:
    """Where `pattern` (normalized words) starts a word of `text` (normalized words) and, unless `open_end`, ends one.
    Occurrences may overlap."""
    ending = "" if open_end else "(?![^ ])"  # a space, or the end of the text, follows
    for found in re.finditer(f"(?<![^ ])(?=({re.escape(pattern)}{ending}))", text):
        yield found.start(1), found.end(1)


def _matches(text: str, compiled: _Compiled) -> Iterator[Span]:
    for form in compiled.forms:
        yield from _occurrences(text, form)
    for item in compiled.transliterations:
        yield from _occurrences(text, item, open_end=True)  # a Korean word that starts with it, whatever follows


def leaks(text: str, spec: LeakSpec) -> bool:
    """Whether `text` says the word of `spec`: a form, its spelling or a transliteration, outside every allow-pattern."""
    _require_text(text)
    if not isinstance(spec, LeakSpec):
        raise TypeError("spec is a LeakSpec")
    words = normalize(text)
    compiled = _compile(spec)
    allowed = [span for pattern, open_end in compiled.allowed for span in _occurrences(words, pattern, open_end)]
    return any(not any(a <= start and end <= b for a, b in allowed) for start, end in _matches(words, compiled))


# --- terms: the matcher of the Socratic redefinition (specs/003-curriculum/contracts/curriculum-api.md, CUR-D16) --------------


@dataclass(frozen=True)
class TermSpec:
    """How one term can appear in a text.

    `forms` is non-empty: the principal term first, then its inflections and aliases, each a word or a phrase with at least one
    letter; `allow_patterns` are phrases in which a match does not count ("valid point" for the term "valid"). `spelled` is the
    principal form spelled out letter by letter and is derived. English only: a form with Hangul in it is refused.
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
