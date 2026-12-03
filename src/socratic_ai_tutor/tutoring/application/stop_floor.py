"""The bilingual stop-phrase floor (specs/001-tutoring FR-TUT-12, TUT-D20, TUT-I9; T078).

Honouring "stop" must not depend on a model call or on English: this floor reads the child's words with deterministic rules and
runs before the classifier. The classifier may add stop requests; nothing removes one this floor found. The lists are the educators'
to approve (TUT-D20, TUT-Q6); the defaults below are the spec's own phrases ("stop", "I'm done", "bye"; "그만", "그만할래", "안 할래",
"끝") and their plain variants.

What counts as a hit: the phrase, as whole words, in a short utterance (a long one is the classifier's to read), not negated
("I don't want to stop", "안 그만할래"). A Korean word may carry the polite "요". The floor's known trade-off is the cheap one: a
child who says "stop" about something else ends the lesson kindly and can start again; a child who asks to stop is never ignored.
It reads the child's words through `reveal()` once and never returns, logs or raises them.
"""

from __future__ import annotations

from collections.abc import Iterable

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import normalize

ENGLISH_PHRASES: tuple[str, ...] = (
    "stop", "stop it", "stop now", "i want to stop", "i want to go", "i m done", "im done", "i am done", "all done", "no more", "bye",
    "bye bye", "goodbye", "i quit",
)
KOREAN_PHRASES: tuple[str, ...] = ("그만", "그만해", "그만할래", "그만 할래", "그만하고 싶어", "안 할래", "하기 싫어", "끝", "끝날래")

MAX_WORDS = 8  # a longer utterance is not a bare request to stop
_NEGATORS = frozenset({"not", "never", "dont", "wont", "cant", "didnt", "doesnt", "안", "못"})  # not "no": "no, stop!" asks to stop
_CONTRACTIONS = frozenset({"don", "won", "can", "didn", "doesn"})  # "don't" reads as "don t" once the apostrophe separates words
_POLITE = "요"


def _words(text: str) -> tuple[str, ...]:
    return tuple(normalize(text).split())


def _word_matches(heard: str, wanted: str) -> bool:
    return heard == wanted or heard == wanted + _POLITE


def _negated(words: tuple[str, ...], start: int) -> bool:
    """Whether a negation comes before the phrase that starts at `start`: "I don't want to stop" keeps going."""
    return any(word in _NEGATORS or (word in _CONTRACTIONS and words[index + 1] == "t") for index, word in enumerate(words[:start]))


class PhraseStopFloor:
    """`StopFloor` over the two phrase lists. The lists are normalized the way a transcript is, so a phrase is written as a person
    would say it."""

    def __init__(self, english: Iterable[str] = ENGLISH_PHRASES, korean: Iterable[str] = KOREAN_PHRASES) -> None:
        phrases = {_words(phrase) for phrase in (*english, *korean)}
        if () in phrases:
            raise ValueError("a stop phrase has words")
        self._phrases = sorted(phrases, key=lambda words: (-len(words), words))

    def matches(self, text: str) -> bool:
        """Whether the words of `text` ask to stop."""
        words = _words(text)
        if not words or len(words) > MAX_WORDS:
            return False
        for phrase in self._phrases:
            for start in range(len(words) - len(phrase) + 1):
                window = words[start:start + len(phrase)]
                if all(_word_matches(heard, wanted) for heard, wanted in zip(window, phrase, strict=True)) and not _negated(words, start):
                    return True
        return False

    def is_stop(self, transcript: RedactedText) -> bool:
        return self.matches(transcript.reveal())
