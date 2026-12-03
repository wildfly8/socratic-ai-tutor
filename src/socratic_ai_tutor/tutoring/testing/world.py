"""The real tutoring application over in-memory fakes of its neighbours, with scripted models (specs/001-tutoring plan.md, "As built").

`TutoringWorld` wires `LessonService`, `SessionCommitter`, `LessonAssembler` and `TurnRunner` over the in-memory store and checkpoints, the
fake child gate, guard, safe-response script, progress, held-out and profile of `neighbour_fakes`, the golden curriculum, and the test ports
(`doubles`). It is what the unit and integration tests of the application layer run on and what the golden adapter plays scenarios on:
the code under test is the application layer; only what is outside it is a fake. Everything is deterministic: the clock is a
`ManualClock`, the ids are sequential, and no model or person is called. Synthetic data only.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.memory import MemoryCheckpoints, MemoryIndex, MemoryStore
from socratic_ai_tutor.tutoring.application.assembler import LessonAssembler
from socratic_ai_tutor.tutoring.application.committer import SessionCommitter
from socratic_ai_tutor.tutoring.application.matching import AsrHypothesis
from socratic_ai_tutor.tutoring.application.parallel import Parallel, SequentialParallel
from socratic_ai_tutor.tutoring.application.runner import (
    ChildUtterance,
    NullObserver,
    RunnerConfig,
    RunnerDeps,
    TurnRunner,
    Understander,
)
from socratic_ai_tutor.tutoring.application.service import Attached, LessonService, Started, StartRefused
from socratic_ai_tutor.tutoring.application.stop_floor import PhraseStopFloor
from socratic_ai_tutor.tutoring.application.understanding import Understanding

from .doubles import CrashInjector, RecordingAcks, RecordingSpeech, ScriptedClassifier, ScriptedRealizer
from .golden_world import GoldenCurriculum, PolicyVerdicts
from .neighbour_fakes import (
    FakeChildGate,
    FakeEscalationRecording,
    FakeHeldOut,
    FakePermits,
    FakeProfiles,
    FakeProgress,
    FakeSafeResponses,
    ScriptedGuard,
)

CHILD = "child-synthetic-1"
SESSION = "session-synthetic-1"
COURSE = "mvp"


@dataclass
class TutoringWorld:
    clock: ManualClock = field(default_factory=ManualClock)
    ids: SequentialIds = field(default_factory=lambda: SequentialIds("evt"))
    store: MemoryStore = field(default_factory=MemoryStore)
    checkpoints: MemoryCheckpoints = field(default_factory=MemoryCheckpoints)
    gate: FakeChildGate = field(default_factory=FakeChildGate)
    guard: ScriptedGuard = field(default_factory=ScriptedGuard)
    safe: FakeSafeResponses = field(default_factory=FakeSafeResponses)
    permits: FakePermits = field(default_factory=FakePermits)
    profiles: FakeProfiles = field(default_factory=FakeProfiles)
    progress: FakeProgress = field(default_factory=FakeProgress)
    held_out: FakeHeldOut = field(default_factory=FakeHeldOut)
    curriculum: GoldenCurriculum = field(default_factory=GoldenCurriculum)
    speech: RecordingSpeech = field(default_factory=RecordingSpeech)
    acks: RecordingAcks = field(default_factory=RecordingAcks)
    realizer: ScriptedRealizer = field(default_factory=ScriptedRealizer)
    classifier: ScriptedClassifier = field(default_factory=ScriptedClassifier)
    crash: CrashInjector = field(default_factory=CrashInjector)
    observer: Any = field(default_factory=NullObserver)
    parallel: Parallel = field(default_factory=SequentialParallel)
    config: RunnerConfig = field(default_factory=RunnerConfig)
    understander: Understander | None = None
    escalations: Any = None  # `EscalationRecording`; the fake gate's by default

    def __post_init__(self) -> None:
        if self.escalations is None:
            self.escalations = FakeEscalationRecording(self.gate)
        self.committer = SessionCommitter(self.store, self.gate, self.escalations, self.ids)
        self.assembler = LessonAssembler(self.curriculum, self.progress, self.held_out, self.store, PolicyVerdicts())
        self.service = LessonService(self.store, self.committer, self.assembler, self.gate, self.safe, self.clock)
        self.index = MemoryIndex(self.store)

    def deps(self, **changes: Any) -> RunnerDeps:
        understander = self.understander or Understanding(PhraseStopFloor(), self.classifier)
        base = RunnerDeps(
            self.store, self.committer, self.checkpoints, self.clock, understander, self.realizer, self.guard, self.speech, self.acks,
            self.permits, self.profiles, _Items(self.curriculum), self.safe, parallel=self.parallel, observer=self.observer,
            crash=self.crash, config=self.config)
        return replace(base, **changes)

    def runner(self, session_id: str = SESSION, epoch: int = 1, connection_id: str = "conn-1", child: str = CHILD,
               **changes: Any) -> TurnRunner:
        return TurnRunner(self.deps(**changes), LearnerScope(child), session_id, epoch, connection_id)  # type: ignore[arg-type]

    async def start(self, session_id: str = SESSION, child: str = CHILD, course: str = COURSE) -> Started | StartRefused:
        return await self.service.start(LearnerScope(child), session_id, course)  # type: ignore[arg-type]

    async def started_runner(self, session_id: str = SESSION, child: str = CHILD, connection_id: str = "conn-1") -> TurnRunner:
        """A lesson that has started, its first connection attached, the tutor's first moves made: the runner waits for the child."""
        started = await self.start(session_id, child)
        assert isinstance(started, Started), started
        attached = self.service.attach(LearnerScope(child), session_id, connection_id)  # type: ignore[arg-type]
        assert isinstance(attached, Attached), attached
        runner = self.runner(session_id, attached.epoch, connection_id, child)
        runner.begin(attached.cause, attached.gap_s)
        return runner


def utterance(number: int, text: str, *, epoch: int = 1, connection_id: str = "conn-1", confidence: float = 0.9,
              language: str = "en") -> ChildUtterance:
    """A final transcript as the voice gateway delivers it: `u-<number>`, redacted at the edge (synthetic words only)."""
    return ChildUtterance(f"u-{number}", connection_id, epoch, RedactedText(text), (AsrHypothesis(RedactedText(text), confidence),),
                          confidence, (language,))


class _Items:
    """`ItemSource` over the curriculum's published items, by the plan's objectives."""

    def __init__(self, curriculum: GoldenCurriculum) -> None:
        self._curriculum = curriculum

    def items(self, objectives: Any) -> dict[Any, Any]:
        from socratic_ai_tutor.curriculum.contracts import ItemRef, UnknownItem

        found: dict[Any, Any] = {}
        for o in objectives:
            try:
                (item,) = self._curriculum.items([ItemRef(o.item_id, o.version)])
            except UnknownItem:
                continue
            found[o] = item
        return found
