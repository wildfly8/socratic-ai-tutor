"""The world the application's tests run in (specs/001-tutoring plan.md, "As built"): the real committer and nodes over the in-memory
store, the learner gate of `FakeLearnerGate` and the scripted neighbours and models, for one session of one synthetic learner.

`TutoringWorld(plan)` wires what `TurnPorts` asks for and keeps every fake by name (`world.guard`, `world.realizer`, `world.speech`, ...)
so that a test can script it and look at what it was asked. `start()` starts the session the way the service does (the gate's grant, then
`StartSession`, in one transaction); `run(feed)` plays one run of the turn graph's nodes with `PlainRunner`. It is not an adapter and no
production code imports it. Synthetic data only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from socratic_ai_tutor.curriculum.contracts import InquiryRef as PublishedRef
from socratic_ai_tutor.curriculum.contracts import Material, Phase, PublishedInquiry
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import LearnerId, SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.memory import MemoryStore
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.committer import SessionCommitter
from socratic_ai_tutor.tutoring.application.nodes import TurnConfig, TurnNodes, TurnPorts, silence, spoken
from socratic_ai_tutor.tutoring.application.ports import CommitResult, InquirySource, StoredEvent
from socratic_ai_tutor.tutoring.application.stop_floor import PhraseStopFloor
from socratic_ai_tutor.tutoring.application.understanding import Understanding
from socratic_ai_tutor.tutoring.domain import LessonSession, SessionPlan, StartSession, rehydrate

from .doubles import (
    CrashInjector,
    GatewaySynthesizer,
    RecordingAcks,
    ScriptedClassifier,
    ScriptedLearner,
    ScriptedRealizer,
)
from .neighbour_fakes import (
    FakeEscalationRecording,
    FakeLearnerGate,
    FakePermits,
    FakeProfiles,
    FakeRevoked,
    FakeSafeResponses,
    ScriptedGuard,
)
from .plain_runner import Feed, PlainRunner, RunResult

SESSION_ID = "session-synthetic-1"
LEARNER_ID = "learner-synthetic-1"


class NoInquiries:
    """`InquirySource` of a world whose plan names no published inquiry the nodes need to read: nothing found, no material."""

    def inquiries(self, refs: Sequence[PublishedRef]) -> list[PublishedInquiry]:
        return []

    def retrieve(self, ref: PublishedRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        return []


class TutoringWorld:
    """One session of one synthetic learner. The clock, the store, the learner gate and the escalation recorder are the in-memory ones
    unless a test hands in others: the PostgreSQL tests give it the real store and the family context's real gate, so that the same
    nodes run over the same ports and the lesson's rows and the gate's commit in one transaction (FAM-D3)."""

    def __init__(
        self,
        plan: SessionPlan,
        *,
        session_id: str = SESSION_ID,
        learner_id: str = LEARNER_ID,
        config: TurnConfig | None = None,
        crash: CrashInjector | None = None,
        inquiries: InquirySource | None = None,
        speech: GatewaySynthesizer | None = None,
        clock: ManualClock | None = None,
        store: Any = None,
        gate: Any = None,
        escalations: Any = None,
        event_prefix: str = "event",
    ) -> None:
        self.plan, self.session_id, self.learner_id = plan, session_id, learner_id
        self.scope = LearnerScope(LearnerId(learner_id))
        self.clock = clock or ManualClock()
        self.store: Any = store if store is not None else MemoryStore()
        self.gate: Any = gate if gate is not None else FakeLearnerGate()
        self.escalations = escalations if escalations is not None else FakeEscalationRecording(self.gate)
        self.committer = SessionCommitter(self.store, self.gate, self.escalations, SequentialIds(event_prefix))
        self.guard = ScriptedGuard()
        self.classifier = ScriptedClassifier()
        self.realizer = ScriptedRealizer()
        self.safe = FakeSafeResponses()
        self.revoked = FakeRevoked()
        self.profiles = FakeProfiles()
        self.profiles.set(learner_id)
        self.permits = FakePermits()
        self.speech = speech or GatewaySynthesizer()  # the gateway's own checks (S-P1.2) apply to everything the tutor says
        self.acks = RecordingAcks()
        self.ports = TurnPorts(
            self.store,
            self.committer,
            self.guard,
            Understanding(PhraseStopFloor(), self.classifier),
            self.realizer,
            self.safe,
            self.revoked,
            self.profiles,
            inquiries or NoInquiries(),
            self.permits,
            self.speech,
            self.acks,
            self.clock,
            config or TurnConfig(),
        )
        self.nodes = TurnNodes(self.ports)
        self.runner = PlainRunner(self.nodes, self.scope, crash=crash)

    # --- the session ------------------------------------------------------------------------------------------------------------

    def start(self, reserve_s: int | None = None) -> CommitResult:
        """The learner gate's grant and `StartSession`, committed together (what `LessonService.start` does)."""
        with self.store.begin(self.scope) as t:
            grant = self.gate.acquire_for_start(t.tx, self.learner_id, self.session_id, reserve_s or self.plan.params.budget_s)
            if isinstance(grant, GateRefusal):
                t.rollback()
                return CommitResult(refusal=grant)
            command = StartSession(
                ids.start_id(self.session_id), 1, self.clock.now(), self.session_id, self.learner_id, self.plan, grant.consent_epoch
            )
            return self.committer.run(t, self.scope, self.session_id, command)

    def events(self) -> tuple[StoredEvent, ...]:
        return self.store.read(self.scope, self.session_id)

    def state(self) -> LessonSession:
        state = rehydrate(item.event for item in self.events())
        assert state is not None, "the session has not started"
        return state

    def commands(self) -> list[str]:
        """The command ids the log holds, in order, each once."""
        seen: list[str] = []
        for item in self.events():
            if item.event.cmd_id not in seen:
                seen.append(item.event.cmd_id)
        return seen

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds)

    # --- the learner ------------------------------------------------------------------------------------------------------------

    def says(self, utterance_id: str, text: str, confidence: float = 0.95) -> dict[str, Any]:
        """A spoken contribution arriving now."""
        return spoken(utterance_id, text, confidence, self.clock.now())

    def silence_now(self) -> dict[str, Any]:
        """The silence timer's contribution for the prompt that is open now."""
        prompt = self.state().last_prompt
        assert prompt is not None, "nothing was asked yet"
        return silence(prompt.pid, self.clock.now())

    def at(self) -> datetime:
        return self.clock.now()

    # --- running ----------------------------------------------------------------------------------------------------------------

    def run(
        self, feed: Feed | ScriptedLearner | None = None, *, start: str = "entry", epoch: int | None = None, connection: str = "conn-1"
    ) -> RunResult:
        """One run of the graph's nodes for the session (the epoch of the store unless one is given)."""
        mine = self.state().epoch if epoch is None else epoch
        return self.runner.run(self.session_id, mine, connection, feed, start=start)

    def reconnect(self, feed: Feed | ScriptedLearner | None = None, connection: str = "conn-2") -> RunResult:
        """A second connection takes the session over: `resume` (a new epoch) and on from there."""
        return self.runner.run(self.session_id, self.state().epoch, connection, feed, start="resume")

    def contributions(self) -> Mapping[str, Any]:
        """What was delivered, spoken and acknowledged, for a test's assertions."""
        return {"spoken": self.speech.texts, "acked": list(self.acks.acked)}
