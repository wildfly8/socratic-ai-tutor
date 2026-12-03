"""The test ports of the turn graph (specs/001-tutoring contracts/turn-graph.md, "Test ports"): what a test, the golden adapter and the
process-invariant evidence drive the real runner with. Synthetic words only; nothing here calls a model, a vendor or a person.

* `CrashInjector` is the death of the worker at a named point (`<node>.<before|started|after_store|after_checkpoint>`), once, or at every
  point the lesson reaches in turn (`matrix`); `WorkerCrash` is a `BaseException`, so that no typed-failure handler of the code under test
  can swallow it, as nothing swallows a `kill -9`.
* `RecordingSpeech` and `RecordingAcks` are the voice gateway as the tutor sees it; `GatewaySynthesizer` is the gateway's side of
  TUT-P1: it checks the verdict's hash against the text (S-P1.2) and records what a speech vendor would be asked to synthesize.
* `ScriptedRealizer`, `ScriptedClassifier` and `ScriptedUnderstander` stand for the models: deterministic words per move, a queue of
  outcomes to inject (a timeout, a refusal, a leaking draft), labels per text, and, at the domain tier, the classification the script gives.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from socratic_ai_tutor.platform.contracts import Permit
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.tutoring.application.matching import AsrHypothesis, ItemSpec
from socratic_ai_tutor.tutoring.application.realization import Draft, MoveIntent, RealizationContext, RealizationFailure
from socratic_ai_tutor.tutoring.application.speakable import SpeakableUtterance
from socratic_ai_tutor.tutoring.application.stop_floor import PhraseStopFloor
from socratic_ai_tutor.tutoring.application.understanding import ClassificationFailure, Labelled, QuestionView, Understood
from socratic_ai_tutor.tutoring.domain import Classification, Grade, MoveType


class WorkerCrash(BaseException):  # it stands for the death of a process, not for an error
    """The worker died here. Nothing of the code under test may catch it."""


class CrashInjector:
    """`CrashPoints`: raises `WorkerCrash` the first time an armed point is reached; `matrix` crashes the first time each point is
    reached."""

    def __init__(self, matrix: bool = False) -> None:
        self.armed: set[tuple[str, str]] = set()
        self.matrix = matrix
        self.seen: set[tuple[str, str]] = set()
        self.fired: list[tuple[str, str]] = []
        self.reached: list[tuple[str, str]] = []

    def arm(self, point: str) -> None:
        """Arm `node.point`, for example `commit_response.after_store`."""
        node, _, where = point.partition(".")
        if not node or not where:
            raise ValueError("a crash point is <node>.<before|started|after_store|after_checkpoint>")
        self.armed.add((node, where))

    def hit(self, node: str, point: str) -> None:
        key = (node, point)
        self.reached.append(key)
        if key in self.armed:
            self.armed.discard(key)
        elif self.matrix and key not in self.seen:
            self.seen.add(key)
        else:
            return
        self.fired.append(key)
        raise WorkerCrash(f"{node}.{point}")


@dataclass
class RecordingSpeech:
    """`SpeechOut`: every utterance the tutor asked to be spoken, in order."""

    utterances: list[SpeakableUtterance] = field(default_factory=list)

    def speak(self, utterance: SpeakableUtterance) -> None:
        self.utterances.append(utterance)

    @property
    def texts(self) -> list[str]:
        return [u.text for u in self.utterances]


@dataclass
class RecordingAcks:
    acked: list[str] = field(default_factory=list)

    def ack(self, utterance_id: str) -> None:
        self.acked.append(utterance_id)


class GatewaySynthesizer:
    """The voice gateway's side of TUT-P1 (S-P1.2), as a test double: it accepts a `SpeakableUtterance`, checks that the SHA-256 of its text
    is the verdict's hash and that the kind may be spoken, and records what a speech vendor would be asked to synthesize."""

    def __init__(self) -> None:
        self.synthesized: list[tuple[str, str]] = []  # (event id, text)

    def speak(self, utterance: SpeakableUtterance) -> None:
        import hashlib

        digest = hashlib.sha256(utterance.text.encode("utf-8")).hexdigest()
        if digest != utterance.text_hash or utterance.kind not in ("Allow", "Preapproved"):
            raise ValueError("the gateway refuses a text that is not the verdict's")
        self.synthesized.append((utterance.event_id, utterance.text))


# --- the models -------------------------------------------------------------------------------------------------------------------


def default_text(intent: MoveIntent) -> str:
    """The words a well-behaved realizer writes for a move: short, English, a prompt ends with a question, no word before its time."""
    word = intent.word or "the word"
    cue = intent.cue
    if intent.move is MoveType.NARRATE:
        return cue or "A little bird sat on a high branch."
    if intent.move is MoveType.ASK_OPEN:
        return "What do you think the bird will do?"
    if intent.move is MoveType.ASK:
        question = "What is the word that fits the story?"
        return f"{intent.l1_line} {question}" if intent.l1_line else question  # the instruction in Korean, then the question
    if intent.move is MoveType.HINT:
        if intent.korean_answer:
            return "I got your idea! Can you say it in English?"
        return f"{cue} Can you guess?" if cue else "Think of the story. Can you guess?"
    if intent.move is MoveType.REDIRECT:
        if intent.outside_question:
            return "That is a great question for a grown-up! What is the word?"
        return "Let us look at the story. What is the word?"
    if intent.move is MoveType.ACKNOWLEDGE:
        return "Thank you for telling me."
    if intent.move is MoveType.CONFIRM:
        return f"Yes, {word}! Great trying."
    if intent.move is MoveType.REVEAL:
        return f"The word is {word}. Can you say {word}?"
    if intent.move is MoveType.RECAP:
        return "Today we met " + (", ".join(intent.recap) or "a new word") + "."
    if intent.move is MoveType.RE_ENGAGE:
        if intent.recap:
            return "Welcome back! We met " + ", ".join(intent.recap) + ". Shall we go on?"
        return "Welcome back! Shall we try again?" if intent.prompt else "Welcome back! Let us go on."
    return "Great job today! See you soon."


@dataclass
class ScriptedRealizer:
    """`Realizer`: the outcomes in `queue` first (a `Draft`, a `RealizationFailure`, or a text), then `text(intent)` for every call.
    `calls` records the intents it was asked to realize."""

    text: Callable[[MoveIntent], str] = default_text
    queue: list[Draft | RealizationFailure | str] = field(default_factory=list)
    calls: list[MoveIntent] = field(default_factory=list)
    model: str = "realizer-golden"

    def realize(self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float,
                permit: Permit | None = None) -> Draft | RealizationFailure:
        self.calls.append(intent)
        if self.queue:
            outcome = self.queue.pop(0)
            return Draft(outcome, self.model) if isinstance(outcome, str) else outcome
        return Draft(self.text(intent), self.model)


@dataclass
class ScriptedClassifier:
    """`Classifier`: a label per text (`labels`), `default` for any other; a failure when `fail` is set."""

    labels: dict[str, Classification] = field(default_factory=dict)
    default: Classification = Classification.INCORRECT
    fail: ClassificationFailure | None = None
    calls: list[str] = field(default_factory=list)

    def classify(self, transcript: RedactedText, question: QuestionView | None, *, timeout_s: float,
                 permit: Permit | None = None) -> Labelled | ClassificationFailure:
        self.calls.append(transcript.reveal())
        if self.fail is not None:
            return self.fail
        return Labelled(self.labels.get(transcript.reveal(), self.default), "classifier-golden")


@dataclass
class ScriptedUnderstander:
    """`Understander` at the domain tier (T0): the classification the script gives, and no reading of the text but by the stop floor,
    which runs on the words so that the record of what recognized a stop is honest."""

    floor: PhraseStopFloor | None = field(default_factory=PhraseStopFloor)
    queue: list[tuple[Classification, Grade | None]] = field(default_factory=list)
    by_text: dict[str, tuple[Classification, Grade | None]] = field(default_factory=dict)  # a script that survives a re-run of the node

    def understand(self, text: RedactedText, hypotheses: Sequence[AsrHypothesis], item: ItemSpec | None, question: QuestionView | None,
                   permit: Permit | None = None) -> Understood:
        scripted = self.by_text.get(text.reveal())
        classification, grade = scripted or (self.queue.pop(0) if self.queue else (Classification.INCORRECT, None))
        flag = None if self.floor is None else self.floor.is_stop(text)
        return Understood(classification, grade, stop_floor=flag)
