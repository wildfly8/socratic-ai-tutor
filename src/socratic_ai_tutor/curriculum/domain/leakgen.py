"""Generators that propose leak-spec material for educators to approve (specs/003-curriculum FR-CUR-1, CUR-D11).

*Proposals only*: nothing here publishes anything, and an educator reads, edits and approves the result (the approval is by
hash, `plan.approval_gaps`). They are rules, not a dictionary:

* `propose_variants`: the inflections of a word (plural, third person, past, gerund, comparative, superlative, adverb) by
  regular rules, with a short table of irregular forms. It over-generates ("kinded"); educators prune it.
* `propose_transliteration`: a Hangul form of an English word from its ARPAbet phonemes, by the main rules of Korean loanword
  spelling (a vowel is added after a consonant that cannot end a syllable, `r` is not said at the end of a syllable, a
  diphthong is two syllables). Established usage ("바나나" for *banana*) is the educators' to add.
* `propose_korean_transfer`: spellings of how Korean children commonly say the word: `r` and `l` swapped, `f` as `p`,
  `v` as `b`, a vowel added after a final consonant.
"""

from __future__ import annotations

import re

from socratic_ai_tutor.shared.lexicon import LeakSpec, normalize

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


def _checked_lexeme(lexeme: object) -> list[str]:
    LeakSpec(lexeme)  # type: ignore[arg-type]  # the lexeme's own validation and message
    return normalize(lexeme).split()  # type: ignore[arg-type]


def propose_variants(lexeme: str, parts: tuple[str, ...] = PARTS) -> tuple[str, ...]:
    """The inflected forms of `lexeme` (its last word, for a phrase) for the given parts of speech, sorted, without itself."""
    words = _checked_lexeme(lexeme)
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


def propose_korean_transfer(lexeme: str) -> tuple[str, ...]:
    """Spellings of the word as Korean children commonly say it (CUR-D11): `r`/`l` swapped, `f` as `p`, `v` as `b`, and a
    vowel added after a final consonant. Sorted, without the word itself."""
    word = " ".join(_checked_lexeme(lexeme))
    forms = {word}
    for old, new in (("r", "l"), ("l", "r"), ("f", "p"), ("v", "b")):
        forms |= {form.replace(old, new) for form in forms if old in form}
    if word[-1] not in _VOWELS:
        forms |= {form + "u" for form in forms}
    forms.discard(word)
    return tuple(sorted(forms))


# --- Hangul transliteration -----------------------------------------------------------------------------------------------

_INITIAL = {"B": 7, "CH": 14, "D": 3, "DH": 3, "F": 17, "G": 0, "HH": 18, "JH": 12, "K": 15, "L": 5, "M": 6, "N": 2, "P": 17,
            "R": 5, "S": 9, "T": 16, "TH": 9, "V": 7, "Z": 12}  # indices of the initial consonants of a Hangul syllable
_FINAL = {"L": 8, "M": 16, "N": 4, "NG": 21}  # indices of the final consonants a syllable may take
_NOTHING = 11  # the silent initial ㅇ
_EU = 18  # the vowel ㅡ, added after a consonant that cannot end a syllable
_NUCLEI = {
    "AA": (0,), "AE": (1,), "AH": (4,), "AO": (8,), "AW": (0, 13), "AY": (0, 20), "EH": (5,), "ER": (4,), "EY": (5, 20),
    "IH": (20,), "IY": (20,), "OW": (8,), "OY": (8, 20), "UH": (13,), "UW": (13,),
}  # indices of the medial vowels; a second one is a syllable of its own ("에이", "아우")
_PHONEME = re.compile(r"([A-Z]+)([012]?)")
_UNKNOWN = "phonemes are ARPAbet symbols this generator knows"


def _syllable(initial: int, medial: int, final: int) -> str:
    return chr(0xAC00 + (initial * 21 + medial) * 28 + final)


def _parse(phonemes: object) -> list[tuple[str, str]]:
    if not isinstance(phonemes, str) or not phonemes.split():
        raise ValueError(_UNKNOWN)
    tokens = []
    for token in phonemes.split():
        found = _PHONEME.fullmatch(token.upper())
        if found is None or not (found.group(1) in _NUCLEI or found.group(1) in _INITIAL or found.group(1) == "NG"):
            raise ValueError(_UNKNOWN)
        tokens.append((found.group(1), found.group(2)))
    return tokens


def propose_transliteration(phonemes: str) -> str:
    """A Hangul form of the word whose ARPAbet phonemes are given ("B R EY1 V" gives "브레이브")."""
    tokens = _parse(phonemes)
    syllables: list[list[int]] = []  # [initial, medial, final, 1 when the syllable only carries an added vowel]
    onset: int | None = None
    for index, (symbol, stress) in enumerate(tokens):
        following = tokens[index + 1][0] if index + 1 < len(tokens) else None
        if symbol in _NUCLEI:
            medials = _NUCLEI[symbol]
            if symbol == "AH" and stress == "0" and following == "L" and index + 2 == len(tokens):
                medials = (_EU,)  # a syllabic l at the end of a word: "apple"
            syllables.append([_NOTHING if onset is None else onset, medials[0], 0, 0])
            syllables.extend([_NOTHING, extra, 0, 0] for extra in medials[1:])
            onset = None
        elif following in _NUCLEI and symbol in _INITIAL:
            onset = _INITIAL[symbol]
        elif symbol in _FINAL and syllables and syllables[-1][2] == 0 and not syllables[-1][3]:
            syllables[-1][2] = _FINAL[symbol]
        elif symbol in _INITIAL and symbol != "R":
            syllables.append([_INITIAL[symbol], _EU, 0, 1])
        elif symbol != "R":
            raise ValueError(_UNKNOWN)  # an ng with nothing to end
        # an r that is not before a vowel is not said
    if not syllables:
        raise ValueError(_UNKNOWN)
    return "".join(_syllable(*parts[:3]) for parts in syllables)


def propose_leak_spec(lexeme: str, parts: tuple[str, ...] = PARTS, phonemes: str | None = None) -> LeakSpec:
    """A leak spec of proposals: inflections, and a Hangul transliteration when the phonemes are known."""
    transliterations = () if phonemes is None else (propose_transliteration(phonemes),)
    return LeakSpec(lexeme, propose_variants(lexeme, parts), (), transliterations)
