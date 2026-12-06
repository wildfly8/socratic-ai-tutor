"""Readability limits of the texts a learner hears or reads (specs/003-curriculum FR-CUR-3, CUR-D33; 001 TUT-D9).

The tutor speaks to older learners by voice, so a spoken text is short enough to follow by ear and long enough to carry an argument:
at most 3 sentences of at most 25 words. An explanation or a summary may be longer: at most 6 sentences of at most 30 words. The
numbers are a configuration of the publication check (CUR-Q14), a parameter of `readable`, not of the invariant.

A sentence ends at `.`, `!`, `?` or an ellipsis (with any closing quote or bracket after it) followed by a space or the end ("3.5"
does not end one); a word is a run of non-space characters that holds a letter or a digit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_BOUNDARY = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+")
_WORDLIKE = re.compile(r"\w")


@dataclass(frozen=True)
class Limits:
    max_sentences: int
    max_words: int  # per sentence

    def __post_init__(self) -> None:
        if isinstance(self.max_sentences, bool) or isinstance(self.max_words, bool) or min(self.max_sentences, self.max_words) < 1:
            raise ValueError("limits are positive numbers")


SPOKEN = Limits(3, 25)
EXPLANATION = Limits(6, 30)
LIMITS = {"spoken": SPOKEN, "explanation": EXPLANATION}


def sentences(text: str) -> list[str]:
    return [part for part in _BOUNDARY.split(text.strip()) if _WORDLIKE.search(part)]


def word_count(sentence: str) -> int:
    return sum(1 for word in sentence.split() if _WORDLIKE.search(word))


def readable(text: str, limits: Limits = SPOKEN) -> bool:
    found = sentences(text)
    return 1 <= len(found) <= limits.max_sentences and all(word_count(each) <= limits.max_words for each in found)
