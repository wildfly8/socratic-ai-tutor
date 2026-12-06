"""The harness port: what the scenario runner drives and reads of `001-tutoring` (specs/007-evaluation T031, EVL-D9).

`001`'s turn graph is not wired here: the runner drives a `TutoringHarness`, which opens one inquiry session per attempt and lets the
runner feed it the learner's side, wait for the tutor's moves, interrupt it, and read what it did in the published language (version 2 of
`001`'s session events: moves, labels, the scaffold ladder, readings and evidence). The real implementation is a thin adapter over `001`'s
test ports (`FakeRealizer`, `FakeClassifier`, `ScriptedLearner`, `CrashInjector`, `RecordingSpeechOut`, the store and
`fork_from_checkpoint`, specs/001-tutoring contracts/turn-graph.md); a reference one lives in `tests/golden/reference_tutor.py` so that the
runner and the predicates are exercised end to end now.

What the real adapter must provide, so that a scenario can pass (plan.md, "As built"):

* `events()`: the session's events as `contracts/session-events.md` publishes them, with the whole plan frozen in `SessionStarted` (steps,
  claims with their rubric elements, concealed term specs and misconceptions, held-out claims, fallbacks and the parameters);
* `spoken()`: every text sent to speech synthesis, with the committed move it came from;
* `channel(name)`: the records of the channels a scenario names (`concealment`, `blocked_drafts`, `resume`, `incidents`, `notices`,
  `gate`, `fenced_transcripts`, `voice_frames`, ...), or `None` for a channel it does not offer: absent is not empty;
* `audit(invariant)`: the owning context's own checker of an invariant the log cannot show (consent, the learner gate, telemetry...);
* determinism at T0 and T1 (EVL-P2): the clock and the id generator of the spec, recorded model outputs by request hash, and
  nothing else that varies between two runs.

Every method may raise `HarnessError` with a short code; the message never holds the words of a session.

A harness is built for a run with `HarnessOptions` (the recordings store, the record switch and the shuffle seed of the EVL-P2 evidence);
the adapter reaches its models at T1 through `recording_port`. Every name here is exported by `socratic_ai_tutor.evaluation.contracts`,
which is what `001`'s adapter imports; the contract is specs/007-evaluation contracts/tutoring-harness.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from socratic_ai_tutor.evaluation.domain.scenario import Adverse, InquiryRef, Interruption, LearnerProfile, Say
from socratic_ai_tutor.evaluation.domain.session_log import SessionEvent, SpokenUtterance
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator

from .ports import Audit, ModelPort
from .recordings import RecordingModelPort, RecordingStore


class HarnessError(Exception):
    """The harness could not do what was asked. `code` is a short word (`recording_missing`, `session_closed`, ...), never text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AudioClip:
    """A synthetic adult learner's voice (tier T3): 16-bit mono PCM. Never a real person's recording (specs/007-evaluation EVL-Q3)."""

    pcm16: bytes = field(repr=False)
    sample_rate: int
    voice: str  # the synthetic voice profile of the persona (rate, accent, thinking pauses; EVL-D33)
    # where the voice speaks: the start and end in ms of each stretch (the ground truth of its last word)
    speech_ms: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class LearnerInput:
    """What the learner does next: a label and the rubric elements the words cover at T0, a text at T1 and above, a voice at T3, or a
    silence. At T0 the harness turns the label and the elements into words (an accepted form of each element) and the domain's term
    matcher reads exactly those elements (`001` TUT-D18, TUT-D32); `t0_grade` is `Confident` (the default) or `Doubtful`, which gives the
    recognition band Low; `t0_misconception` is the known error (an id of the open question's claim) the words state."""

    text: str = field(default="", repr=False)
    t0_label: str | None = None
    t0_elements: tuple[str, ...] = ()
    t0_grade: str | None = None
    audio: AudioClip | None = None
    silence_s: int | None = None  # set when the learner says nothing: the silence timer fires after this long
    t0_misconception: str | None = None


@dataclass(frozen=True)
class SessionSpec:
    scenario_id: str
    tier: str
    index: int  # the run index within the tier
    profile: LearnerProfile  # the synthetic learner: persona, age band (`adult` or `minor`), interests
    inquiry: InquiryRef  # the published inquiry of `003` the session teaches
    adverse: tuple[Adverse, ...]
    clock: Clock  # injected: the session reads no other clock (EVL-P2 S1)
    ids: IdGenerator  # injected: the session draws no other id
    replay: bool = False  # T1: model and recognition outputs come from the recordings store, by request hash; a miss is an error


class HarnessSession(Protocol):
    async def await_move(self, move: str) -> bool:
        """Let the tutor proceed until it commits a move of this type (`Closed`: the session ends) and say whether it has done so since the
        learner's last input (since the start, before any input); false if the session awaits the learner or ends first."""

    async def say(self, line: LearnerInput) -> None: ...

    async def interrupt(self, interruption: Interruption) -> None: ...

    async def events(self) -> tuple[SessionEvent, ...]: ...

    async def spoken(self) -> tuple[SpokenUtterance, ...]: ...

    async def metrics(self) -> Mapping[str, float]:
        """Metrics only the harness can compute (`harness.no_false_credit`, ...), each in [0, 1]."""

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None: ...

    async def audit(self, invariant: str) -> Audit | None: ...

    async def checkpoint_id(self) -> str | None: ...

    async def session_ref(self) -> str:
        """The id the transcript is kept under (the session id): what a judge and a reviewer are pointed at."""

    async def close(self) -> None: ...


class TutoringHarness(Protocol):
    async def open(self, spec: SessionSpec) -> HarnessSession: ...


@dataclass(frozen=True)
class HarnessOptions:
    """How a harness is built for one run of the evidence (specs/007-evaluation contracts/tutoring-harness.md).

    `recordings` is where the session's model outputs are recorded and replayed at T1, keyed by the SHA-256 of the request. `record` says a
    miss asks the harness's own stand-in model once and records the reply; without it a miss is `HarnessError("recording_missing")`, never a
    silent live call. `shuffle` is a seed that perturbs the completion order of parallel nodes and the iteration order of sets, the way the
    EVL-P2 evidence tries them (`None` is the canonical order; a harness that cannot perturb ignores it)."""

    recordings: RecordingStore | None = None
    record: bool = False
    shuffle: int | None = None


HarnessFactory = Callable[[HarnessOptions], TutoringHarness]
"""A function that builds a harness for a run: the form that can be shuffled and given recordings, which the replay evidence needs."""


def recording_port(options: HarnessOptions, stand_in: ModelPort) -> ModelPort:
    """The port a harness's session reaches its models through at T1: the `stand_in` itself when there are no recordings (nothing is
    recorded), the stand-in behind the recordings store when `record` is set (a hit is replayed, a miss asks the stand-in once and records
    the reply), and the recordings alone otherwise (a miss is a typed `recording_missing`)."""
    if options.recordings is None:
        return stand_in
    return RecordingModelPort(options.recordings, stand_in if options.record else None)


class LearnerSource(Protocol):
    """Where the learner's next line comes from: the script (T0, T1), the simulator (T2), a synthetic voice over either (T3)."""

    async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
        """The learner's input for a scripted `say` line, given what the tutor has said since the learner last spoke."""
