"""The test ports of the turn graph (specs/001-tutoring contracts/turn-graph.md, "Test ports"): what a test, the golden adapter and the
process-invariant evidence drive the real nodes with. Synthetic words only; nothing here calls a model, a vendor or a person.

* `CrashInjector(node, point)` is the death of the worker at a named point of a node, once: `before` the node starts, `after_store` (its
  durable store commit is done and its checkpoint is not written) or `after_checkpoint`. `WorkerCrash` is a `BaseException`, so that no
  typed failure handler of the code under test can swallow it, as nothing swallows a `kill -9`. The runner that calls the hooks is
  `plain_runner.PlainRunner`.
* `ScriptedLearner` is the learner as the driver delivers them: contributions (spoken with a confidence, typed, pasted, the Stop control,
the timer's silences) in order, and redeliveries.
* `RecordingSpeech` and `RecordingAcks` are the voice gateway as the tutor sees it; `GatewaySynthesizer` is the gateway's side of TUT-P1: it
  checks the verdict's hash against the text (S-P1.2) and records what a speech vendor would be asked to synthesize.
* `ScriptedRealizer` and `ScriptedClassifier` stand for the models: deterministic words per move, a queue of outcomes to inject (a
timeout, a refusal, a leaking draft), labels per text. `FakeRealizer` and `FakeClassifier` are the contract's names for them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.platform.contracts import Permit
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.tutoring.application.realization import Draft, MoveIntent, RealizationContext, RealizationFailure
from socratic_ai_tutor.tutoring.application.speakable import SpeakableUtterance
from socratic_ai_tutor.tutoring.application.understanding import ClassificationFailure, Labelled, QuestionView
from socratic_ai_tutor.tutoring.domain import Label, MoveType

CRASH_POINTS = ("before", "after_store", "after_checkpoint")


class WorkerCrash(BaseException):  # it stands for the death of a process, not for an error
    """The worker died here. Nothing of the code under test may catch it."""


class CrashInjector:
    """Kills the worker at `point` of the `nth` run of `node`, once: `before` the node starts, `after_store` (after its durable store
    commit,
    before its checkpoint is written) or `after_checkpoint` (after it). The runner calls `hit` at the three points of every node it runs."""

    def __init__(self, node: str, point: str, nth: int = 1) -> None:
        if point not in CRASH_POINTS or nth < 1:
            raise ValueError("a crash point is before, after_store or after_checkpoint of the nth run of a node")
        self.node, self.point, self.nth = node, point, nth
        self.runs = 0  # how many times the node has started
        self.fired = False

    def hit(self, node: str, point: str) -> None:
        if node != self.node:
            return
        if point == "before":
            self.runs += 1
        if self.fired or point != self.point or self.runs != self.nth:
            return
        self.fired = True
        raise WorkerCrash(f"{node}.{point}")


# --- the learner and the voice gateway ------------------------------------------------------------------------------------------------


Contribution = Mapping[str, Any] | Callable[[], Mapping[str, Any]]


class ScriptedLearner:
    """The contributions the driver delivers to `ingest`, in order (`spoken`, `typed`, `stop_control`, `silence` of `application.nodes`);
    an item may be a callable that builds its contribution when it is delivered (a silence names the prompt that is open then).
    `redeliver` puts the last one delivered back first: the gateway redelivers what it was not told it had been recorded (VOX-I2). Calling
    the learner gives the next
    contribution, or none when the script is over (the run then stops at its interrupt)."""

    def __init__(self, *items: Contribution) -> None:
        self._queue: list[Contribution] = list(items)
        self.delivered: list[dict[str, Any]] = []

    def add(self, *items: Contribution) -> ScriptedLearner:
        self._queue.extend(items)
        return self

    def redeliver(self) -> None:
        if self.delivered:
            self._queue.insert(0, dict(self.delivered[-1]))

    def __call__(self) -> dict[str, Any] | None:
        if not self._queue:
            return None
        item = self._queue.pop(0)
        contribution = dict(item() if callable(item) else item)
        self.delivered.append(contribution)
        return contribution

    @property
    def remaining(self) -> int:
        return len(self._queue)


@dataclass
class RecordingSpeech:
    """`SpeechOut`: every utterance the tutor asked to be spoken, in order."""

    utterances: list[SpeakableUtterance] = field(default_factory=list)

    def speak(self, utterance: SpeakableUtterance) -> None:
        self.utterances.append(utterance)

    @property
    def texts(self) -> list[str]:
        return [u.text for u in self.utterances]

    @property
    def event_ids(self) -> list[str]:
        return [u.event_id for u in self.utterances]


RecordingSpeechOut = RecordingSpeech  # the contract's name


@dataclass
class RecordingAcks:
    acked: list[str] = field(default_factory=list)

    def ack(self, utterance_id: str) -> None:
        self.acked.append(utterance_id)


class GatewaySynthesizer(RecordingSpeech):
    """The voice gateway's side of TUT-P1 (S-P1.2), as a test double: it accepts a `SpeakableUtterance`, checks that the SHA-256 of its text
    is the verdict's hash and that the kind may be spoken, and records what a speech vendor would be asked to synthesize. It refuses
    anything else, as the gateway does."""

    def speak(self, utterance: SpeakableUtterance) -> None:
        digest = hashlib.sha256(utterance.text.encode("utf-8")).hexdigest()
        if digest != utterance.text_hash or utterance.kind not in ("Allow", "Preapproved"):
            raise ValueError("the gateway refuses a text that is not the verdict's")
        super().speak(utterance)

    @property
    def synthesized(self) -> list[tuple[str, str]]:
        """(event id, text) of what a speech vendor would have been asked to say, in order."""
        return [(u.event_id, u.text) for u in self.utterances]


# --- the models -------------------------------------------------------------------------------------------------------------------


ASKS = "What do you make of that?"
SAYS = "Thank you, let us think about that together."  # states no term of any claim of the synthetic plans


def default_text(intent: MoveIntent) -> str:
    """The words a well-behaved realizer writes for a move: short, English, a prompt ends with a question and a move that asks nothing holds
    none, and no concealed term (it knows none): the deterministic checks of `draft_problems` pass it."""
    if intent.move is MoveType.RE_ENGAGE and intent.gap_s is not None:
        return f"Welcome back. {ASKS}" if intent.prompt else "Welcome back. Let us go on."
    if intent.prompt:
        return ASKS if intent.move is not MoveType.REDIRECT else f"Let us come back to it. {ASKS}"
    if intent.move is MoveType.WRAP_UP:
        return "Thank you for thinking with me today. See you next time."
    return SAYS


@dataclass
class ScriptedRealizer:
    """`Realizer`: the outcomes in `queue` first (a `Draft`, a `RealizationFailure`, or a text), then `text(intent)` for every call. `calls`
    records the intents it was asked to realize and `contexts` what it was given."""

    text: Callable[[MoveIntent], str] = default_text
    queue: list[Draft | RealizationFailure | str] = field(default_factory=list)
    calls: list[MoveIntent] = field(default_factory=list)
    contexts: list[RealizationContext] = field(default_factory=list)
    model: str = "realizer-synthetic"

    def realize(
        self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float, permit: Permit | None = None
    ) -> Draft | RealizationFailure:
        self.calls.append(intent)
        self.contexts.append(ctx)
        if self.queue:
            outcome = self.queue.pop(0)
            return Draft(outcome, self.model) if isinstance(outcome, str) else outcome
        return Draft(self.text(intent), self.model)


FakeRealizer = ScriptedRealizer  # the contract's name


@dataclass
class ScriptedClassifier:
    """`Classifier`: a label per text (`labels`), `default` for any other; a failure when `fail` is set. `calls` are the texts it
    labelled."""

    labels: dict[str, Label] = field(default_factory=dict)
    default: Label = Label.CLAIM
    fail: ClassificationFailure | None = None
    calls: list[str] = field(default_factory=list)
    model: str = "classifier-synthetic"

    def classify(
        self, transcript: RedactedText, view: QuestionView | None, *, timeout_s: float, permit: Permit | None = None
    ) -> Labelled | ClassificationFailure:
        self.calls.append(transcript.reveal())
        if self.fail is not None:
            return self.fail
        return Labelled(self.labels.get(transcript.reveal(), self.default), self.model)


FakeClassifier = ScriptedClassifier  # the contract's name
