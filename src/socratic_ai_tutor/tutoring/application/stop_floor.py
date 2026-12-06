"""The English stop-phrase floor (specs/001-tutoring FR-TUT-12, TUT-D20, TUT-I9; T078, T120).

Honouring "stop" must not depend on a model call: this floor reads the learner's words with deterministic rules and runs before the
classifier. The classifier may add stop requests; nothing removes one this floor found. English only (the tutor and the learner speak
English, TUT-D19 withdrawn).

**The phrase list is configuration with provisional values** (`PROVISIONAL_PHRASES`): the four examples the spec names (FR-TUT-12: "stop",
"I'm done", "that's enough", "let's stop") and their plain variants. Who approves the list is the owner's open question TUT-Q16; until it is
answered nothing here is final, and a deployment passes its own approved list to `PhraseStopFloor(phrases)`. The examples live in the
tests only.

What counts as a hit: the phrase, as whole words, in a short utterance (a long one is the classifier's to read), not negated ("I don't want
to stop"). The floor's known trade-off is the cheap one: a learner who says "stop" about something else ends the lesson kindly and can
start again; a learner who asks to stop is never ignored. It reads the learner's words through `reveal()` once and never returns, logs or
raises them.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import normalize

PROVISIONAL_PHRASES: tuple[str, ...] = (
    "stop",
    "stop it",
    "stop now",
    "let's stop",
    "i want to stop",
    "i'm done",
    "i am done",
    "that's enough",
    "that is enough",
)
"""The default list, provisional until the owner (or a delegate) approves one (TUT-Q16). Phrases are written as a person says them."""

MAX_WORDS = 8  # a longer utterance is not a bare request to stop (provisional with the list)
_NEGATORS = frozenset({"not", "never", "dont", "wont", "cant", "didnt", "doesnt"})  # not "no": "no, stop!" asks to stop
_CONTRACTIONS = frozenset({"don", "won", "can", "didn", "doesn", "isn", "wasn", "shouldn", "couldn"})  # "don't" reads as "don t"


class StopFloor(Protocol):
    def is_stop(self, transcript: RedactedText) -> bool:
        """Whether the words ask to stop (an English phrase list approved by the owner or a delegate, TUT-Q16)."""


def _words(text: str) -> tuple[str, ...]:
    return tuple(normalize(text).split())


def _negated(words: tuple[str, ...], start: int) -> bool:
    """Whether a negation comes before the phrase that starts at `start`: "I don't want to stop" keeps going."""
    for index, word in enumerate(words[:start]):
        if word in _NEGATORS:
            return True
        if word in _CONTRACTIONS and index + 1 < len(words) and words[index + 1] == "t":
            return True
    return False


class PhraseStopFloor:
    """`StopFloor` over a phrase list. The list is normalized the way a transcript is, so a phrase is written as a person would say it."""

    def __init__(self, phrases: Iterable[str] = PROVISIONAL_PHRASES, max_words: int = MAX_WORDS) -> None:
        if max_words < 1:
            raise ValueError("a stop request has at least one word")
        parsed = {_words(phrase) for phrase in phrases}
        if () in parsed:
            raise ValueError("a stop phrase has words")
        self._phrases = sorted(parsed, key=lambda words: (-len(words), words))
        self._max_words = max_words

    def matches(self, text: str) -> bool:
        """Whether the words of `text` ask to stop."""
        words = _words(text)
        if not words or len(words) > self._max_words:
            return False
        for phrase in self._phrases:
            for start in range(len(words) - len(phrase) + 1):
                if words[start : start + len(phrase)] == phrase and not _negated(words, start):
                    return True
        return False

    def is_stop(self, transcript: RedactedText) -> bool:
        return self.matches(transcript.reveal())
