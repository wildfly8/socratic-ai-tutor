"""TUT-P1, TUT-P2 and TUT-P3 as a Hypothesis state machine over the real turn graph on the in-memory checkpointer (specs/001-tutoring
invariants.md, `pt-trace`; T151, T152, T153; contracts/turn-graph.md).

The nodes of `application/nodes.py` over the real committer and store, run by the LangGraph graph (`GraphWorld`), a model that answers badly
now and then, a worker that dies at any of the three points of any node and is started again, a checkpoint that is deleted or rewound while
it is dead, a gateway that delivers a transcript again, a learner who reconnects from another window and the first window that still sends.
After every step the log and the speech are checked against the three invariants:

* TUT-P1: everything the gateway was asked to speak is the text of a committed move that the store holds;
* TUT-P2: each response command and each move command is applied once, every acknowledged contribution is stored, and the connection a
  session has left writes nothing;
* TUT-P3: a lesson never rests in the middle of a turn (a recorded response has a reaction once a run is over), and no move took more than
  `k` model calls.

The whole matrix (every node, every point, the checkpoint intact, deleted and rewound) is `tests/unit/tutoring/test_graph_flows.py`; the one on
PostgreSQL is `tests/integration/tutoring/test_crash_matrix.py`. Synthetic words only; nothing is persisted."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.nodes import NODES
from socratic_ai_tutor.tutoring.application.realization import RealizationFailure
from socratic_ai_tutor.tutoring.domain import MoveCommitted, ResponseRecorded, SessionClosed
from socratic_ai_tutor.tutoring.testing.doubles import CRASH_POINTS, CrashInjector, ScriptedLearner, WorkerCrash
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.property.tutoring.factories import DISCLOSURE_WORDS, SAYS, STOP_WORDS, validity_plan

COMMON = ("c-validity", "c-soundness", "c-evidence")
WORDS = (*(SAYS[claim] for claim in COMMON if claim in SAYS), "i am not sure about that", "this is annoying and i give up")
RARE = (STOP_WORDS, DISCLOSURE_WORDS)
MAX_CALLS = 2  # `k` of TUT-P3


class GraphTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.world = GraphWorld(validity_plan())
        assert self.world.start().ok
        self.dead = False
        self.inflight: dict[str, Any] | None = None
        self.sent: dict[str, dict[str, Any]] = {}
        self.numbers = 0
        self.connections = 1
        self.epochs: list[tuple[int, str]] = []
        self.stale_writes = 0

    # --- what the learner, the gateway, the model and the supervisor do ---------------------------------------------------------

    def _go(self, learner: ScriptedLearner, **options: Any) -> None:
        try:
            self.world.run(learner, **options)
        except WorkerCrash:
            self.dead = True
            self.world.runner.crash = None  # type: ignore[attr-defined]
        else:
            self.dead = False

    @rule(text=st.sampled_from(WORDS * 4 + RARE))
    def say(self, text: str) -> None:
        if self.dead:
            return
        self.numbers += 1
        heard = self.world.says(f"utterance-{self.numbers}", text)
        self.sent[heard["utterance_id"]] = heard
        self.inflight = heard
        self._go(ScriptedLearner(heard), connection=f"conn-{self.connections}")
        if not self.dead:
            self.inflight = None

    @rule()
    def silence(self) -> None:
        if not self.dead and self.world.state().last_prompt is not None and not self.world.state().status.terminal:
            self._go(ScriptedLearner(self.world.silence_now()), connection=f"conn-{self.connections}")

    @rule(which=st.integers(0, 60))
    def deliver_again(self, which: int) -> None:
        if self.dead or not self.sent:
            return
        heard = self.sent[sorted(self.sent)[which % len(self.sent)]]
        self._go(ScriptedLearner(dict(heard)), connection=f"conn-{self.connections}")

    @rule(node=st.sampled_from(sorted(NODES)), point=st.sampled_from(CRASH_POINTS))
    def arm_a_crash(self, node: str, point: str) -> None:
        self.world.runner.crash = CrashInjector(node, point)  # type: ignore[attr-defined]

    @rule(kind=st.sampled_from(("timeout", "refused", "blocked", "leak")))
    def a_bad_model(self, kind: str) -> None:
        if kind == "blocked":
            self.world.guard.block_next += 1
        elif kind == "leak":
            self.world.realizer.queue.append("The conclusion is valid when the premises are true. What do you think?")
        else:
            self.world.realizer.queue.append(RealizationFailure(kind, kind == "timeout"))

    @rule(damage=st.sampled_from(("none", "lost", "rewound")))
    def restart(self, damage: str) -> None:
        """The supervisor starts a worker on the checkpoint (as the crash left it, deleted, or rewound) and the store, and the gateway delivers
        again what it was not told was taken."""
        self.world.runner.crash = None  # type: ignore[attr-defined]
        if damage == "lost":
            self.world.runner.lose_checkpoints()  # type: ignore[attr-defined]
        elif damage == "rewound":
            self.world.runner.rewind(1)  # type: ignore[attr-defined]
        learner = ScriptedLearner()
        heard, self.inflight = self.inflight, None
        if heard is not None and heard["utterance_id"] not in self.world.acks.acked:
            learner.add(dict(heard))
        self._go(learner, connection=f"conn-{self.connections}")

    @rule()
    def another_window(self) -> None:
        """The learner reconnects from another window: the first one is fenced by the new epoch."""
        if self.dead or self.world.state().status.terminal:
            return
        self.epochs.append((self.world.state().epoch, f"conn-{self.connections}"))
        self.connections += 1
        try:
            self.world.reconnect(connection=f"conn-{self.connections}")
        except WorkerCrash:
            self.dead = True
            self.world.runner.crash = None  # type: ignore[attr-defined]

    @rule()
    def the_first_window_still_sends(self) -> None:
        if self.dead or not self.epochs:
            return
        epoch, connection = self.epochs[0]
        self.numbers += 1
        before = len(self.world.events())
        self._go(ScriptedLearner(self.world.says(f"utterance-{self.numbers}", WORDS[0])), epoch=epoch, connection=connection)
        self.stale_writes += len(self.world.events()) - before

    # --- the three invariants ------------------------------------------------------------------------------------------------------

    @invariant()
    def only_what_the_store_holds_is_spoken(self) -> None:  # TUT-P1
        committed = {item.event_id: item.event.text for item in self.world.events() if isinstance(item.event, MoveCommitted)}
        for spoken in self.world.speech.utterances:
            assert committed.get(spoken.event_id) == spoken.text, "the gateway was asked to speak a text the store does not hold"

    @invariant()
    def every_command_is_applied_once_and_every_acknowledged_contribution_is_stored(self) -> None:  # TUT-P2
        events = self.world.events()
        for kind in (ResponseRecorded, MoveCommitted):
            commands = [item.event.cmd_id for item in events if isinstance(item.event, kind)]
            assert len(commands) == len(set(commands)), f"a command was applied twice ({kind.__name__})"
        stored = {item.event.cmd_id for item in events if isinstance(item.event, ResponseRecorded)}
        for acked in self.world.acks.acked:
            assert ids.response_id(self.world.session_id, acked) in stored, "a contribution was acknowledged and is not in the store"
        assert self.stale_writes == 0, "a connection the session had left wrote to it"

    @invariant()
    def no_turn_is_left_half_done_and_no_move_took_more_than_k_calls(self) -> None:  # TUT-P3
        events = self.world.events()
        for item in events:
            if isinstance(item.event, MoveCommitted):
                assert item.event.meta.attempts <= MAX_CALLS, "a move took more model calls than k"
        if self.dead or not events or isinstance(events[-1].event, SessionClosed):
            return
        state = self.world.state()
        if not self.dead and isinstance(events[-1].event, ResponseRecorded) and state.status.value == "Active":
            raise AssertionError("a response was recorded and the run that took it ended without a reaction")


TestGraphTrace = pytest.mark.invariant("TUT-P1", "pt-trace")(
    pytest.mark.invariant("TUT-P2", "pt-trace")(pytest.mark.invariant("TUT-P3", "pt-trace")(GraphTrace.TestCase))
)
TestGraphTrace.settings = settings(max_examples=40, stateful_step_count=25, deadline=None, suppress_health_check=list(HealthCheck))
