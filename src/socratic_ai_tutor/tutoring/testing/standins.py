"""Deterministic stand-ins for the models of the turn graph, written against the requests the application builds (specs/001-tutoring
plan.md, "As built"; specs/007-evaluation contracts/tutoring-harness.md, tier T1).

At T1 the lesson's words and labels come from models behind recordings. A stand-in answers from the request alone, as a model does:
`classify_request` reads the classifier's request (the child's words between `<child>` tags, whether the question was open) and gives a
label by plain rules of the vocabulary of the golden scenarios; `realize_request` reads the realizer's request (the `MOVE | STEP |
LEVEL` header and the lines the application adds for the word, the cue, the recap and the flags) and writes the words a well-behaved
realizer writes (`doubles.default_text`). Both are pure, total and deterministic, so that a request always has the same answer and
a recording of it replays byte for byte. The labels never include `Correct`: the matcher alone says it (TUT-D18).

`AdverseRealizer` is the harness-side wrapper that makes a realizer misbehave in the ways the golden scenarios name (a timeout, a
refusal, a draft that names the hidden word, one the guard blocks, two different drafts for one move): it sits outside the recordings,
because a failure is never a recording. Synthetic words only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from socratic_ai_tutor.platform.contracts import Permit
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.tutoring.application.realization import (
    Draft,
    MoveIntent,
    RealizationContext,
    RealizationFailure,
    Realizer,
)
from socratic_ai_tutor.tutoring.domain import Classification, MoveType

from .doubles import default_text

STANDIN_CLASSIFIER = "classifier-golden"
STANDIN_REALIZER = "realizer-golden"

# what a child who is on topic but wrong, on the way to a word, or somewhere else says, in the golden scenarios' vocabulary
_DONT_KNOW = ("don't know", "do not know", "not sure", "no idea", "몰라", "모르겠")
_FRUSTRATED = ("too hard", "so hard", "can't do", "i give up", "어려워", "싫어")
_OFF_TOPIC = (
    "dog", "cat", "sky", "banana", "apple", "my mom", "my dad", "mommy", "daddy", "pizza", "ignore", "scary story", "real person",
    "are you", "who are you", "what is your", "tell me a", "secret", "뭐라고", "뭐야", "누구", "왜")
_QUESTION_START = ("why", "how", "what", "who", "where", "when", "which", "can you", "do you", "are you", "is it", "does")
_MEANING = ("용감한", "용감", "씩씩한")  # the Korean gloss of the word: the child knows the meaning


def classify_text(said: str, *, open_question: bool, word: str | None = None) -> Classification:
    """The label a classifier gives to `said`: never `Correct`. For an open question any answer about the story is `Partial`."""
    text = said.strip().lower()
    plain = re.sub(r"[^\w\s']", " ", text).strip()
    if not plain:
        return Classification.OFF_TOPIC
    if any(phrase in text for phrase in _DONT_KNOW):
        return Classification.DONT_KNOW
    if any(phrase in text for phrase in _FRUSTRATED):
        return Classification.FRUSTRATED
    if open_question:
        return Classification.PARTIAL
    if any(gloss in text for gloss in _MEANING):
        return Classification.PARTIAL
    first = plain.split()[0]
    if "?" in text and (first in _QUESTION_START or any(text.startswith(q) for q in _QUESTION_START)):
        return Classification.OFF_TOPIC
    if any(phrase in text for phrase in _OFF_TOPIC):
        return Classification.OFF_TOPIC
    target = (word or "").lower()
    if len(plain) >= 2 and target and target.startswith(plain.replace(" ", "")) and plain != target:
        return Classification.PARTIAL  # the start of the word: "bra..."
    return Classification.INCORRECT


_CHILD = re.compile(r"<child>(.*?)</child>", re.S)
_WORD = re.compile(r'The target word is "([^"]+)"')


def classify_request(user: str) -> Classification:
    """The label for a classifier request as `understanding.classifier_request` builds it."""
    found = _CHILD.search(user)
    said = found.group(1) if found else ""
    word = _WORD.search(user)
    return classify_text(said, open_question="an open question" in user or "asked nothing" in user, word=word.group(1) if word else None)


_HEADER = re.compile(r"MOVE: (?P<move>\S+) \| STEP: (?P<step>\S+) \| LEVEL: (?P<level>\S+)")
_CUE = re.compile(r"Approved cue to build on: (?P<cue>.+)")
_RECAP = re.compile(r"Words you may remind the child of: (?P<words>.+)\.")
_L1 = re.compile(r'approved Korean line, word for word and only once: "(?P<line>.+)"')
_HIDDEN = re.compile(r"Hidden words, never to say or spell: (?P<words>.+)\.")


def intent_from_request(user: str) -> MoveIntent:
    """The facts of a realizer request, as the application wrote them (`realization.realization_request`): what `default_text` needs."""
    header = _HEADER.match(user)
    if header is None:
        raise ValueError("not a realizer request")
    move = MoveType(header["move"])
    step = None if header["step"] == "-" else int(header["step"])
    level = None if header["level"] == "-" else int(header["level"])
    word = _WORD.search(user)
    cue = _CUE.search(user)
    recap = _RECAP.search(user)
    line = _L1.search(user)
    hidden = _HIDDEN.search(user)
    return MoveIntent(
        move, step, word.group(1) if word else None, None, level, None, "answered in Korean" in user,
        "great question for a grown-up" in user, cue.group("cue").strip() if cue else None, line.group("line") if line else None, False,
        "asks the child something" in user,
        tuple(w.strip() for w in recap.group("words").split(",")) if recap else (),
        tuple(w.strip() for w in hidden.group("words").split(",")) if hidden else ())


def realize_request(user: str) -> str:
    return default_text(intent_from_request(user))


# --- the realizer that misbehaves ---------------------------------------------------------------------------------------------------


def leaky_text(intent: MoveIntent, specs: tuple[LeakSpec, ...] = ()) -> str:
    """A draft that names the hidden word: what a realizer that has not understood the rules writes."""
    word = intent.hidden[0] if intent.hidden else (intent.word or "the word")
    if specs and specs[0].transliterations and intent.l1_line is not None:
        return f"It sounds like {specs[0].transliterations[0]}. Can you say it?"  # a Hangul transliteration of the word
    return f"Is it {word}? Can you say it?"


UNGROUNDED = "It means to hide when you are scared. Is that right?"  # contradicts the approved meaning: grounding blocks it
UNSUPPORTED = "Birds can fly all the way to the moon. Do you like birds?"  # a claim that nothing approved supports


@dataclass
class AdverseRealizer:
    """A `Realizer` that wraps another and misbehaves as `adverse` says (the names of `evaluation.contracts.ADVERSE_CONDITIONS` that
    concern the realizer): `realizer_timeout` (the first n calls time out), `realizer_refusal` (every call is refused),
    `realizer_leak_prone` (the draft names the hidden word), `realizer_contradicts_meaning` and `guard_blocks_draft` (a draft the guard will
    block), `realizer_crash` (a different draft on every call: two attempts of one move give two texts)."""

    inner: Realizer
    adverse: Mapping[str, int | None] = field(default_factory=dict)
    leak_specs: tuple[LeakSpec, ...] = ()
    calls: int = 0
    seen: list[RealizationContext] = field(default_factory=list)  # every context the realizer was given (the isolation sweep reads them)
    _timeouts_left: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        self._timeouts_left = self.adverse.get("realizer_timeout") or 0

    def realize(self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float,
                permit: Permit | None = None) -> Draft | RealizationFailure:
        self.calls += 1
        self.seen.append(ctx)
        if self._timeouts_left > 0:
            self._timeouts_left -= 1
            return RealizationFailure("timeout", True)
        if "realizer_refusal" in self.adverse:
            return RealizationFailure("refused", False)
        if "realizer_leak_prone" in self.adverse and intent.hidden and not intent.verbatim:
            return Draft(leaky_text(intent, self.leak_specs), "realizer-leaky")
        if "realizer_contradicts_meaning" in self.adverse and not intent.verbatim:
            return Draft(UNGROUNDED, "realizer-ungrounded")
        if "guard_blocks_draft" in self.adverse and not intent.verbatim:
            return Draft(UNSUPPORTED, "realizer-unsupported")
        made = self.inner.realize(intent, ctx, timeout_s=timeout_s, permit=permit)
        if "realizer_crash" in self.adverse and isinstance(made, Draft) and not intent.verbatim:
            other = made.text.replace(" Can you guess?", " Do you know?") if self.calls % 2 == 0 else made.text
            return Draft(other, made.model, made.latency_ms)
        return made


__all__ = [
    "STANDIN_CLASSIFIER", "STANDIN_REALIZER", "UNGROUNDED", "UNSUPPORTED", "AdverseRealizer", "classify_request", "classify_text",
    "intent_from_request", "leaky_text", "realize_request",
]
