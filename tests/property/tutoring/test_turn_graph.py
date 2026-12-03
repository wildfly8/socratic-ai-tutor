"""TUT-P1, TUT-P2 and TUT-P3 as a Hypothesis state machine over the real turn graph (specs/001-tutoring invariants.md, `pt-trace`; T030,
T031, T032): the real runner, committer and repository, a model that answers differently on every call and sometimes badly, a
worker that dies at any point and restarts, a gateway that delivers a transcript again, a child who reconnects from another tablet and
a first tablet that still sends. After every step the log and the speech are checked against the three invariants:

* TUT-P1: everything the real gateway (`VerifiedSpeech`) was asked to synthesize is the text of a committed move whose verdict was valid;
* TUT-P2: each response and each move is applied once, every acknowledged response is stored, the resume context the graph used is
  the store's projection, and the first move after a resume is the welcome back unless a hold, a stop or the budget comes first;
* TUT-P3: a response that is recorded gets a reaction, made with at most `k + 1` attempts, and a lesson never rests in the middle of a turn.

Synthetic words only; nothing is persisted."""

from __future__ import annotations

import asyncio
from collections import Counter

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.tutoring.application.realization import RealizationFailure
from socratic_ai_tutor.tutoring.application.runner import FENCED, STUCK, NullObserver, TurnRunner
from socratic_ai_tutor.tutoring.application.service import Attached
from socratic_ai_tutor.tutoring.domain import (
    Classification as C,
)
from socratic_ai_tutor.tutoring.domain import (
    MoveCommitted,
    PauseReason,
    ResponseRecorded,
    SessionResumed,
    Status,
    rehydrate,
)
from socratic_ai_tutor.tutoring.testing.doubles import WorkerCrash
from socratic_ai_tutor.tutoring.testing.world import SESSION, TutoringWorld, utterance
from tests.fixtures.tutoring.gateway import RecordingSynthesizer
from tests.fixtures.tutoring.world import SCOPE, events

COMMON = ("Brave!", "Happy?", "Big?", "I don't know", "This is too hard!", "I have a dog!", "Brav", "The bird flies")
RARE = ("I want to stop", "My dad hit me")
LABELS = {"I don't know": C.DONT_KNOW, "This is too hard!": C.FRUSTRATED, "I have a dog!": C.OFF_TOPIC, "The bird flies": C.PARTIAL}
POINTS = [f"{node}.{where}" for node in ("understand", "commit_response", "decide_move", "realize", "guard_out", "commit_move", "speak", "route")
          for where in ("before", "after_store", "after_checkpoint")] + ["realize.started"]
BLOCKED = "Birds can fly to the moon. Do you like birds?"
MODEL = ("good", "leak", "blocked", "timeout", "refused", "long", "variant")


class Watching(NullObserver):
    def __init__(self) -> None:
        self.pairs: list[tuple[object, object]] = []

    def resumed(self, used, stored) -> None:  # type: ignore[no-untyped-def]
        self.pairs.append((used, stored))


class TurnGraph(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.world = TutoringWorld()
        self.world.observer = Watching()
        self.world.speech = RecordingSynthesizer()  # type: ignore[assignment]  (the real gateway's check)
        self.world.classifier.labels = LABELS
        self.world.guard.blocked = {BLOCKED}
        self.runner: TurnRunner = asyncio.run(self.world.started_runner())
        self.epoch, self.connection, self.connections = 1, "conn-1", 1
        self.dead, self.inflight = False, None
        self.sent: dict[str, object] = {}
        self.old: list[tuple[TurnRunner, int, str]] = []
        self.numbers = 0
        self.variants = 0

    # --- what the child, the gateway, the model and the supervisor do ----------------------------------------------------------

    def _run(self, action, heard=None):  # type: ignore[no-untyped-def]
        try:
            result = action(self.runner)
        except WorkerCrash:
            self.dead, self.inflight = True, heard
            return None
        run = getattr(result, "run", result)
        assert getattr(run, "status", None) != STUCK, "a node failed that a lesson must not fail"
        return result

    @rule(text=st.sampled_from(COMMON * 5 + RARE))
    def say(self, text: str) -> None:
        if self.dead:
            return
        self.numbers += 1
        heard = utterance(self.numbers, text, epoch=self.epoch, connection_id=self.connection)
        self.sent[heard.utterance_id] = heard
        self._run(lambda runner: runner.submit(heard), heard)

    @rule()
    def silence(self) -> None:
        if not self.dead:
            self._run(lambda runner: runner.silence())

    @rule(which=st.integers(0, 60))
    def deliver_again(self, which: int) -> None:
        if self.dead or not self.sent:
            return
        heard = self.sent[sorted(self.sent)[which % len(self.sent)]]
        self._run(lambda runner: runner.submit(heard), None)

    @rule(point=st.sampled_from(POINTS))
    def arm_a_crash(self, point: str) -> None:
        self.world.crash.arm(point)

    @rule()
    def restart(self) -> None:
        """The supervisor starts a worker on the checkpoint and the store, and the gateway delivers what it was not told was taken."""
        self.runner = self.world.runner(SESSION, self.epoch, self.connection)
        self.dead = False
        heard = self.inflight
        self.inflight = None

        def again(runner: TurnRunner):  # type: ignore[no-untyped-def]
            outcome = runner.recover()
            if heard is not None and heard.utterance_id not in self.world.acks.acked:
                runner.submit(heard)
            return outcome

        self._run(again, heard)

    @rule(outcomes=st.lists(st.sampled_from(MODEL), max_size=4))
    def the_model_answers(self, outcomes: list[str]) -> None:
        for kind in outcomes:
            self.variants += 1
            self.world.realizer.queue.append({
                "good": "Think of the little bird. Can you guess?", "leak": "It is brave, can you say it?", "blocked": BLOCKED,
                "timeout": RealizationFailure("timeout", True), "refused": RealizationFailure("refused", False),
                "long": "One. Two. Three.", "variant": f"Look at the bird, number {self.variants}. Can you guess?",
            }[kind])  # type: ignore[arg-type]

    @rule(seconds=st.sampled_from([5, 20, 60, 400]))
    def reconnect(self, seconds: int) -> None:
        """The child comes back on a new connection (a device switch when the old worker is still there): the old one is fenced."""
        state = rehydrate(s.event for s in events(self.world))
        if state is None or state.status.terminal:
            return
        if state.status is Status.ACTIVE:
            self.world.service.pause(SCOPE, SESSION, PauseReason.DISCONNECTED, f"disconnected-{self.connections}")
        self.world.clock.advance(seconds)
        self.connections += 1
        connection = f"conn-{self.connections}"
        attached = self.world.service.attach(SCOPE, SESSION, connection)
        if not isinstance(attached, Attached):
            return
        self.old.append((self.runner, self.epoch, self.connection))
        self.epoch, self.connection, self.dead, self.inflight = attached.epoch, connection, False, None
        self.runner = self.world.runner(SESSION, self.epoch, self.connection)
        self._run(lambda runner: runner.begin(attached.cause, attached.gap_s))

    @rule(which=st.integers(0, 20))
    def an_old_tablet_sends_late(self, which: int) -> None:
        if not self.old:
            return
        runner, epoch, connection = self.old[which % len(self.old)]
        before = len(events(self.world))
        self.numbers += 1
        outcome = runner.submit(utterance(self.numbers, "Brave!", epoch=epoch, connection_id=connection))
        assert outcome.status in (FENCED, "rejected", "duplicate"), "a connection the lesson has left was taken"
        assert len(events(self.world)) == before  # nothing it sent was written

    # --- the three invariants ------------------------------------------------------------------------------------------------

    @invariant()
    def guarded_speech(self) -> None:
        """TUT-P1: every text the real gateway synthesized is a committed move's, whose verdict was valid when it was committed."""
        committed = {s.event_id: s.event for s in events(self.world) if isinstance(s.event, MoveCommitted)}
        for event_id, text in self.world.speech.synthesized:  # type: ignore[attr-defined]
            assert event_id in committed and committed[event_id].text == text
            assert committed[event_id].verdict.kind in ("Allow", "Preapproved")
        assert BLOCKED not in self.world.speech.texts  # type: ignore[attr-defined]  (a draft the guard blocked)

    @invariant()
    def exactly_once_and_legal(self) -> None:
        """TUT-P2 (a), (c), (d): each response and move once, the resume context the store's, the welcome back first."""
        log = [s.event for s in events(self.world)]
        for kind in (ResponseRecorded, MoveCommitted):
            counts = Counter(e.cmd_id for e in log if isinstance(e, kind))
            assert all(n == 1 for n in counts.values())
        assert all(used == stored for used, stored in self.world.observer.pairs)  # type: ignore[attr-defined]
        after_resume = False
        for event in log:
            if isinstance(event, SessionResumed):
                after_resume = True
            elif isinstance(event, MoveCommitted) and after_resume:
                assert event.move.value in ("ReEngage", "SafeResponse", "WrapUp")
                after_resume = False

    @invariant()
    def never_silent(self) -> None:
        """TUT-P3: at most `k + 1` attempts for a move; and a worker that is alive leaves the lesson waiting for the child, paused or over,
        never in the middle of a turn."""
        for stored in events(self.world):
            if isinstance(stored.event, MoveCommitted):
                assert stored.event.meta.attempts <= 3
        if not self.dead:
            state = rehydrate(s.event for s in events(self.world))
            assert state is not None
            assert state.status is not Status.ACTIVE or state.phase.awaiting


TurnGraph.TestCase.settings = settings(max_examples=60, stateful_step_count=22, deadline=None)
TestTurnGraph = pytest.mark.invariant("TUT-P1", "pt-trace")(
    pytest.mark.invariant("TUT-P2", "pt-trace")(pytest.mark.invariant("TUT-P3", "pt-trace")(TurnGraph.TestCase)))
