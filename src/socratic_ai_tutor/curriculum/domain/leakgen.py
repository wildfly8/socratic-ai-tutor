"""Proposals of forms for a concealed term, for a reviewer to approve (specs/003-curriculum FR-CUR-1, CUR-D11, CUR-D29).

*Proposals only*: nothing here publishes anything, and a reviewer reads, edits and approves the result (the approval is by hash, a
claim's concealed specs are part of its unit). They are rules, not a dictionary:

* `propose_variants`: the inflections of a word (plural, third person, past, gerund, comparative, superlative, adverb) by regular
  rules, with a short table of irregular forms. For a phrase it inflects the last word ("beg the question" gives "beg the questions").
  It over-generates ("kinded"); a reviewer prunes it.
* `propose_term_spec`: a `TermSpec` of the term and its proposed inflections, the term first.

The earlier proposers of Hangul transliterations and of Korean-transfer spellings are withdrawn with the first-language design
(CUR-2026-12-03 b): the matcher is English only. Aliases that are not inflections ("begging the question" for "beg the question",
"petitio principii") are the reviewer's to add.
"""

from __future__ import annotations

from socratic_ai_tutor.shared.lexicon import TermSpec, normalize

PARTS = ("noun", "verb", "adjective")
_VOWELS = "aeiou"

# A starter table of irregular forms (educators extend it); each entry replaces the regular rules for its part.
_IRREGULAR: dict[str, dict[str, tuple[str, ...]]] = {
    "be": {"verb": ("am", "is", "are", "was", "were", "been", "being")},
    "do": {"verb": ("does", "did", "done", "doing")},
    "go": {"verb": ("goes", "went", "gone", "going")},
    "have": {"verb": ("has", "had", "having")},
    "see": {"verb": ("sees", "saw", "seen", "seeing")},
    "eat": {"verb": ("eats", "ate", "eaten", "eating")},
    "run": {"verb": ("runs", "ran", "running")},
    "sit": {"verb": ("sits", "sat", "sitting")},
    "take": {"verb": ("takes", "took", "taken", "taking")},
    "give": {"verb": ("gives", "gave", "given", "giving")},
    "make": {"verb": ("makes", "made", "making")},
    "good": {"adjective": ("better", "best")},
    "bad": {"adjective": ("worse", "worst")},
    "big": {"adjective": ("bigger", "biggest")},
    "child": {"noun": ("children",)},
    "man": {"noun": ("men",)},
    "woman": {"noun": ("women",)},
    "foot": {"noun": ("feet",)},
    "tooth": {"noun": ("teeth",)},
    "mouse": {"noun": ("mice",)},
}


def _consonant_y(word: str) -> bool:
    return word.endswith("y") and len(word) > 1 and word[-2] not in _VOWELS


def _doubles(word: str) -> bool:
    """A short word that ends consonant, vowel, consonant doubles its last letter before a suffix ("stop", "stopped")."""
    return 3 <= len(word) <= 4 and word[-1] not in _VOWELS + "wxy" and word[-2] in _VOWELS and word[-3] not in _VOWELS


def _plural(word: str) -> set[str]:
    if word.endswith(("s", "x", "z", "ch", "sh")):
        return {word + "es"}
    if _consonant_y(word):
        return {word[:-1] + "ies"}
    if word.endswith("o"):
        return {word + "s", word + "es"}
    return {word + "s"}


def _past(word: str) -> set[str]:
    if word.endswith("e"):
        return {word + "d"}
    if _consonant_y(word):
        return {word[:-1] + "ied"}
    return {word + word[-1] + "ed"} if _doubles(word) else {word + "ed"}


def _gerund(word: str) -> set[str]:
    if word.endswith("ie"):
        return {word[:-2] + "ying"}
    if word.endswith("e") and not word.endswith(("ee", "ye", "oe")):
        return {word[:-1] + "ing"}
    return {word + word[-1] + "ing"} if _doubles(word) else {word + "ing"}


def _comparison(word: str) -> set[str]:
    if word.endswith("e"):
        return {word + "r", word + "st"}
    if _consonant_y(word):
        return {word[:-1] + "ier", word[:-1] + "iest"}
    return {word + word[-1] + "er", word + word[-1] + "est"} if _doubles(word) else {word + "er", word + "est"}


def _adverb(word: str) -> set[str]:
    if _consonant_y(word):
        return {word[:-1] + "ily"}
    if word.endswith("le"):
        return {word[:-1] + "y"}
    return {word + "ally"} if word.endswith("ic") else {word + "ly"}


_RULES = {
    "noun": (_plural,),
    "verb": (_plural, _past, _gerund),
    "adjective": (_comparison, _adverb),
}


def _checked_term(term: object) -> list[str]:
    TermSpec((term,))  # type: ignore[arg-type]  # the form's own validation and message
    return normalize(term).split()  # type: ignore[arg-type]


def propose_variants(term: str, parts: tuple[str, ...] = PARTS) -> tuple[str, ...]:
    """The inflected forms of `term` (its last word, for a phrase) for the given parts of speech, sorted, without itself."""
    words = _checked_term(term)
    if isinstance(parts, str) or not all(part in PARTS for part in parts):
        raise ValueError("a part of speech is noun, verb or adjective")
    head, last = words[:-1], words[-1]
    forms: set[str] = set()
    for part in parts:
        irregular = _IRREGULAR.get(last, {}).get(part)
        if irregular is not None:
            forms.update(irregular)
        else:
            for rule in _RULES[part]:
                forms.update(rule(last))
    forms.discard(last)
    return tuple(sorted(" ".join([*head, form]) for form in forms))


def propose_term_spec(term: str, parts: tuple[str, ...] = PARTS, allow_patterns: tuple[str, ...] = ()) -> TermSpec:
    """A `TermSpec` of proposals: the term as the principal form, then its inflections for `parts`."""
    return TermSpec((term, *propose_variants(term, parts)), allow_patterns)
