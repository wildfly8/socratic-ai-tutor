"""Child-tolerant phonetic similarity of two written words (specs/001-tutoring FR-TUT-4, TUT-D7, research R5, R10; T042).

Speech recognition is weakest on five-year-olds and on Korean-accented English, and what it writes down is spelling, not sounds.
`similarity(heard, wanted)` compares two words as a listener would: each is reduced to a sequence of rough sounds (`sound_key`),
and the distance between the sequences is a weighted edit distance in which the substitutions children and Korean speakers
commonly make are cheap (/r/ for /w/, /l/ for /r/, /f/ for /p/, /v/ for /b/, /th/ for /t/ or /d/ or /s/, a voiced stop for its voiceless
twin), a vowel added at the end of a word (the Korean epenthetic vowel) and a liquid dropped from a cluster ("bave" for "brave") are
cheap, and everything else costs a whole edit, a wrong first sound a half more. Vowels count as one sound per run, named by their
first letter, and a vowel that is wrong costs a whole edit: the near miss of a vowel is confirmed to the child but is not evidence
(it falls in the wide band, TUT-D7).

The result lies in [0, 1] and is symmetric: 1 is the same sounds, and the item's tolerances (`003-curriculum` CUR-D11: 0.8, 0.6 by
default) say how much of that is a match. `closeness` is what the matcher asks: the similarity of two words that begin with the same
sound and end with the same consonant (up to the cheap swaps above) and 0 for any other pair, because a word that starts and ends
with other sounds than the target is another word ("blah" is not "brave"). Pure and deterministic: no randomness, no I/O, no locale.
"""

from __future__ import annotations

import re
from functools import lru_cache

_VOWELS = frozenset("aeiou")
_ONSET = 1.5  # a wrong first sound is a worse miss than a wrong later one
_CHILD_SUBSTITUTION = 0.3  # what young children and Korean speakers commonly swap
_VOICING = 0.4  # a stop for its voiceless or voiced twin: the recognizer's classic error too
_EPENTHETIC = 0.3  # a vowel added after the last consonant
_CLUSTER_LIQUID = 0.4  # /r/ or /l/ dropped after a consonant

# "C" is the sound of "ch", "S" of "sh", "T" of "th", "N" of "ng", "J" of "j" and "dg"
_SWAPS = (
    ("r", "w"), ("r", "l"), ("l", "w"), ("f", "p"), ("v", "b"), ("v", "w"), ("z", "J"), ("z", "s"), ("S", "s"), ("C", "S"), ("C", "t"),
    ("T", "t"), ("T", "d"), ("T", "s"), ("T", "f"), ("N", "n"), ("J", "C"),
)
_VOICED_PAIRS = (("d", "t"), ("g", "k"), ("b", "p"))
_COST: dict[frozenset[str], float] = {
    **{frozenset(pair): _CHILD_SUBSTITUTION for pair in _SWAPS}, **{frozenset(pair): _VOICING for pair in _VOICED_PAIRS},
}

_REWRITES = (
    (re.compile(r"^kn"), "n"), (re.compile(r"^wr"), "r"), (re.compile(r"^wh"), "w"), (re.compile(r"^gn"), "n"), (re.compile(r"^ps"), "s"),
    (re.compile(r"ph"), "f"), (re.compile(r"ck"), "k"), (re.compile(r"tch"), "C"), (re.compile(r"ch"), "C"), (re.compile(r"sh"), "S"),
    (re.compile(r"th"), "T"), (re.compile(r"ng"), "N"), (re.compile(r"gh"), ""), (re.compile(r"dg"), "J"), (re.compile(r"qu"), "kw"),
    (re.compile(r"x"), "ks"), (re.compile(r"q"), "k"), (re.compile(r"c(?=[eiy])"), "s"), (re.compile(r"c"), "k"), (re.compile(r"j"), "J"),
    (re.compile(r"(?<=[aeiou][^aeiou])e$"), ""), (re.compile(r"(.)\1+"), r"\1"), (re.compile(r"y"), "i"),
)
_VOWEL_RUN = re.compile(r"[aeiou]+")


@lru_cache(maxsize=4096)
def sound_key(word: str) -> str:
    """The rough sounds of a written word, one character each: "brave" and "brav" are `brav`, "bwave" is `bwav`, "think" is `TiNk`.
    Anything that is not a letter is ignored, and a word without letters has no sounds."""
    key = "".join(ch for ch in word.lower() if "a" <= ch <= "z")
    for pattern, replacement in _REWRITES:
        key = pattern.sub(replacement, key)
    return _VOWEL_RUN.sub(lambda run: run.group()[0], key)


def _is_vowel(sound: str) -> bool:
    return sound in _VOWELS


def _swap(a: str, b: str, onset: bool) -> float:
    if a == b:
        return 0.0
    cheap = _COST.get(frozenset((a, b)))
    if cheap is not None:
        return cheap
    return _ONSET if onset else 1.0


def _delete(key: str, index: int) -> float:
    """What it costs to leave out (or to add) the sound at `index` of `key`."""
    sound = key[index]
    if _is_vowel(sound) and index == len(key) - 1 and index > 0 and not _is_vowel(key[index - 1]):
        return _EPENTHETIC
    if sound in "rl" and index > 0 and not _is_vowel(key[index - 1]):
        return _CLUSTER_LIQUID
    return 1.0


def distance(a: str, b: str) -> float:
    """The weighted edit distance between two sound keys."""
    previous = [0.0]
    for j in range(len(b)):
        previous.append(previous[-1] + _delete(b, j))
    for i in range(len(a)):
        current = [previous[0] + _delete(a, i)]
        for j in range(len(b)):
            current.append(min(
                previous[j] + _swap(a[i], b[j], i == 0 and j == 0),
                previous[j + 1] + _delete(a, i),
                current[j] + _delete(b, j),
            ))
        previous = current
    return previous[-1]


def similarity(heard: str, wanted: str) -> float:
    """How alike two written words sound, from 0 (nothing alike) to 1 (the same sounds). Symmetric."""
    a, b = sound_key(heard), sound_key(wanted)
    if not a or not b:
        return 0.0  # a word with no sounds is like nothing
    return max(0.0, 1.0 - distance(a, b) / max(len(a), len(b)))


def _alike(a: str, b: str) -> bool:
    """The same sound, or two that children and Korean speakers swap."""
    return a == b or frozenset((a, b)) in _COST


def closeness(heard: str, wanted: str) -> float:
    """`similarity` for two words that start alike and end alike (the last consonant, whatever vowel follows it); 0 for any other pair.
    A word of one or two sounds is close only to itself."""
    a, b = sound_key(heard), sound_key(wanted)
    if a == b:
        return 1.0 if a else 0.0
    if min(len(a), len(b)) <= 2 or not _alike(a[0], b[0]):
        return 0.0
    last_a, last_b = a.rstrip("aeiou"), b.rstrip("aeiou")
    if last_a and last_b and not _alike(last_a[-1], last_b[-1]):
        return 0.0
    return similarity(heard, wanted)
