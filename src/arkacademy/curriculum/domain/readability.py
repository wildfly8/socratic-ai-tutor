"""Readability limits of every text a child may hear or the tutor may quote (specs/003-curriculum FR-CUR-3; 001 TUT-D9).

At most two sentences, each of at most twelve words. A sentence ends at `.`, `!`, `?`, an ellipsis or `。` followed by a
space or the end ("3.5" does not end one); a word is a run of non-space characters that holds a letter or a digit (a Korean
word is one eojeol, a space-separated unit).
"""

from __future__ import annotations

import re

MAX_SENTENCES = 2
MAX_WORDS = 12
_BOUNDARY = re.compile(r"(?<=[.!?…。])\s+")
_WORDLIKE = re.compile(r"\w")


def sentences(text: str) -> list[str]:
    return [part for part in _BOUNDARY.split(text.strip()) if _WORDLIKE.search(part)]


def word_count(sentence: str) -> int:
    return sum(1 for word in sentence.split() if _WORDLIKE.search(word))


def readable(text: str) -> bool:
    found = sentences(text)
    return 1 <= len(found) <= MAX_SENTENCES and all(word_count(each) <= MAX_WORDS for each in found)
