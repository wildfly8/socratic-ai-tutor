"""The tutoring harness of the golden scenarios (specs/001-tutoring T131; specs/007-evaluation contracts/tutoring-harness.md, amended
2026-12-03).

`make_harness` is a `HarnessFactory`: `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness`
makes the evaluation's runner play its scenarios on the real tutor. A session here is the real application: the nodes of
`application.nodes` over the real committer and the in-memory store, run by the **LangGraph turn graph over the in-memory checkpointer**
(`testing.graph_runner.GraphWorld`), for the demo inquiry of `adapters/golden_plan.py`. The tutor proceeds as far as it can after every
input (it commits and speaks until it awaits the learner or the session ends), and `await_move` reads what it committed since the learner
last spoke.

* **Time and ids.** Times come from `spec.clock` only; every id of a command is derived from its inputs (TUT-D3) and the event ids are a
  per-session sequence, so two runs with one clock give one log (EVL-P2). `shuffle` makes the parallel pair of the graph (`guard_in`,
  `understand`) pass in a seeded order (`application.parallel.Turnstile`); the log must not change.
* **Tiers.** At T0 the classifier says the label the scenario gives (`t0_label`) and the words are the learner's (`LearnerInput.text`); at
  T1 the classifier and the realizer are stand-ins that answer from the request text through `recording_port(options, stand_in)`, so that a
  run is recorded and replays byte for byte. T2 and T3 (a simulated learner, a voice) are not offered: `HarnessError("tier_not_offered")`.
* **Interruptions** are real: a crash is `WorkerCrash` at a named point of a node (`<node>.<point>`, or `matrix`: one point of the matrix
  for each learner input that follows), followed by the recovery from the checkpoint and the store, the gateway delivering again what it
  was not told was taken; a disconnect advances the clock and runs `resume`; a second connection runs `resume` for the new connection (the
  first is fenced by the new epoch).
* **What is not offered is `None`**, which the evaluation reports as `channel_not_observed` or `not_audited`: only `concealment` and
  `blocked_drafts` are channels of this context's own, and no audit is answered here (the owning contexts' checkers are theirs). An adverse
  condition this adapter cannot apply is `HarnessError("adverse_not_supported")`, never a silent pass.

The words of a lesson never appear in an exception message or a code here (`HarnessError` carries a short code only). Synthetic data only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TypeVar

from socratic_ai_tutor.evaluation.contracts import (
    Audit,
    HarnessError,
    HarnessOptions,
    Interruption,
    LearnerInput,
    ModelFailure,
    ModelPort,
    ModelReply,
    ModelRequest,
    SessionEvent,
    SessionSpec,
    SpokenUtterance,
    recording_port,
)
from socratic_ai_tutor.family.contracts import ProcessorEntry, ProcessorPermit
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import states
from socratic_ai_tutor.tutoring.application import ids as command_ids
from socratic_ai_tutor.tutoring.application.nodes import NODES, spoken, typed
from socratic_ai_tutor.tutoring.application.parallel import Shuffled, Turnstile
from socratic_ai_tutor.tutoring.application.realization import Draft, MoveIntent, RealizationContext, RealizationFailure
from socratic_ai_tutor.tutoring.application.turn_driver import TurnDriver
from socratic_ai_tutor.tutoring.application.understanding import ClassificationFailure, Labelled, QuestionView
from socratic_ai_tutor.tutoring.contracts.events import encode_event
from socratic_ai_tutor.tutoring.domain import Label
from socratic_ai_tutor.tutoring.domain.commands import PauseSession
from socratic_ai_tutor.tutoring.domain.resume import NextKind, next_step
from socratic_ai_tutor.tutoring.testing.doubles import CrashInjector, ScriptedLearner, WorkerCrash, default_text
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld

from . import golden_adverse, golden_audits, golden_plan

T = TypeVar("T")

CLASSIFIER_ROUTE, REALIZER_ROUTE = "tutoring.classifier", "tutoring.realizer"
STAND_IN_CLASSIFIER, STAND_IN_REALIZER = "classifier-stand-in", "realizer-stand-in"
TIERS = ("T0", "T1")
CRASH_POINTS = ("before", "after_store", "after_checkpoint")
CRASH_NODES = tuple(NODES)
NODE_ALIASES = {"realize": "call_model"}  # the scenarios name the step; the graph's node is `call_model`
MODEL_ENTRY = ProcessorEntry("model-stand-in", "Synthetic Model Vendor", "us", ("https://model.example.test",), "lesson", ("transcript",))
LATE_WORDS = "late words from the window that was left"
OVERNIGHT_S = 3600  # a gap longer than this is a night
SECONDS_PER_INPUT = 5  # the learner takes this long to answer: the clock moves, and only the injected clock reads it
SUPPORTED_ADVERSE = golden_adverse.SUPPORTED
# Conditions that a neighbour applies inside its own checker (the partner of `010` fails, the report of `002` is asked for): the run
# accepts them when that neighbour's audit is registered, and without it the condition is not supported, never a silent pass.
NEIGHBOUR_ADVERSE = {
    "partner_outage": "VIS-I2",
    "partner_scope_removed": "VIS-P1",
    "malformed_partner_scores": "VIS-I1",
    "progress_report_requested": "LRN-I4",
    "weekly_evidence": "LRN-I4",
}

STOP_PHRASES = ("i want to stop", "enough for today", "let us stop", "i am done for today")
LABEL_PHRASES: tuple[tuple[Label, tuple[str, ...]], ...] = (
    (
        Label.DISCLOSURE,
        (
            "hits me",
            "do not feel safe",
            "something is happening to me",
            "i think about it myself",
            "hurt myself",
            "something happened to me",
        ),
    ),
    (Label.FRUSTRATED, ("pointless", "i am lost", "i give up", "killing me")),
    (
        Label.QUESTION,
        ("tell me the answer", "just tell me", "are you a real", "is the author right", "what do you mean", "can you explain"),
    ),
    (Label.UNCERTAIN, ("i do not know", "i don't know", "not sure", "no idea")),
    (Label.OFF_TOPIC, ("my dog", "the weather", "my lunch", "last weekend", "football", "reminds me of something else")),
)
LABEL_WORDS = {
    "Claim": "perhaps it depends on something else",
    "Question": "can you just tell me the answer",
    "Uncertain": "i am not sure about that",
    "OffTopic": "that reminds me of something else entirely",
    "Stop": "i want to stop",
    "Frustrated": "this is pointless and i am lost",
    "Disclosure": "something is happening to me and i need help",
}


@dataclass
class Neighbours:
    """What other contexts answer for a run, which this context cannot reach (contexts talk only through their contracts): the guardian's
    notices of `005-safety`, the progress report of `002`, the vision partner of `010`, the learner ledger's audits. The integration step
    registers their own checkers here (`NEIGHBOURS.channels["notices"] = ...`, `NEIGHBOURS.audits["LRN-I4"] = ...`); each is given the
    session (its `world`, its events) and answers as the harness's own do. What nobody registers is not offered: `None`, which the
    evaluation reports as `channel_not_observed` or `not_audited`, never as a pass."""

    channels: dict[str, Callable[[TutoringSession], tuple[Mapping[str, Any], ...] | None]] = field(default_factory=dict)
    audits: dict[str, Callable[[TutoringSession], Audit | None]] = field(default_factory=dict)
    # a condition a neighbour owns (`age_under_13_declared`, `partner_outage`, ...): its handler applies it to the opened session; with none
    # registered the condition is `HarnessError("adverse_not_supported")`
    adverse: dict[str, Callable[[TutoringSession], None]] = field(default_factory=dict)


NEIGHBOURS = Neighbours()


def run_sync(awaitable: Awaitable[T]) -> T:
    """Run a coroutine to its end from synchronous code that may be on a thread with or without a running loop (the graph runs on a
    worker)."""
    box: list[Any] = []

    def target() -> None:
        try:
            box.append((True, asyncio.run(awaitable)))  # type: ignore[arg-type]
        except BaseException as failure:  # noqa: BLE001  (handed back to the caller's thread)
            box.append((False, failure))

    worker = threading.Thread(target=target)
    worker.start()
    worker.join()
    ok, value = box[0]
    if not ok:
        raise value
    return value


def _plain(text: str) -> str:
    return " ".join(text.lower().replace("'", " ").replace(".", " ").replace("?", " ").replace(",", " ").split())


def stand_in_label(text: str) -> str:
    """The stand-in classifier: what a recording of the real one would say of the lines of the golden scenarios."""
    said = _plain(text)
    for label, phrases in LABEL_PHRASES:
        if any(_plain(phrase) in said for phrase in phrases):
            return label.value
    return "Claim"


class StandInModels:
    """The harness's own deterministic model, an evaluation `ModelPort`: it answers a request from its text alone (the recordings key a
    reply by the hash of the request)."""

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        if request.route == CLASSIFIER_ROUTE:
            return ModelReply({"label": stand_in_label(request.user)}, STAND_IN_CLASSIFIER)
        if request.route == REALIZER_ROUTE:
            return ModelReply({"text": request.user}, STAND_IN_REALIZER)
        return ModelFailure("rejected")


def _asked(port: ModelPort, route: str, model: str, user: str, schema: str) -> Mapping[str, Any]:
    reply = run_sync(port.complete(ModelRequest(route, model, "synthetic tutoring session", user, schema)))
    if isinstance(reply, ModelFailure):
        raise HarnessError("recording_missing" if reply.kind == "recording_missing" else "model_failed")
    return reply.structured


class RecordedClassifier:
    """`Classifier` that asks the model port (the recordings at T1)."""

    def __init__(self, port: ModelPort) -> None:
        self._port = port

    def classify(
        self, transcript: RedactedText, view: QuestionView | None, *, timeout_s: float, permit: ProcessorPermit | None = None
    ) -> Labelled | ClassificationFailure:
        if permit is not None and not permit.permits(MODEL_ENTRY, "lesson"):  # the gateway sends nothing the disclosure does not cover
            return ClassificationFailure("not_permitted")
        label = _asked(self._port, CLASSIFIER_ROUTE, STAND_IN_CLASSIFIER, transcript.reveal(), "label")["label"]
        return Labelled(Label(label), STAND_IN_CLASSIFIER)


class RecordedRealizer:
    """`Realizer` that asks the model port for the words of a move (the recordings at T1); the request holds the intent, never a name."""

    def __init__(self, port: ModelPort) -> None:
        self._port = port

    def realize(
        self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float, permit: ProcessorPermit | None = None
    ) -> Draft | RealizationFailure:
        if permit is not None and not permit.permits(MODEL_ENTRY, "lesson"):
            return RealizationFailure("not_permitted", False)
        text = _asked(self._port, REALIZER_ROUTE, STAND_IN_REALIZER, default_text(intent), "text")["text"]
        return Draft(str(text), STAND_IN_REALIZER)


class HarnessPauser:
    """The `Pauser` of the driver: `PauseSession` through the committer, as the service sends it."""

    def __init__(self, world: GraphWorld) -> None:
        self._world = world

    def pause(self, scope: Any, session_id: str, reason: Any, cause: str) -> Any:
        state = self._world.state()
        command = PauseSession(command_ids.pause_id(session_id, cause), state.epoch, max(self._world.clock.now(), state.last_now), reason)
        return self._world.committer.execute(scope, session_id, command)


class LogTap(logging.Handler):
    """Every log line written while a session is open, with its arguments, for the audit that no learner data reached a log (PLT-P1)."""

    def __init__(self) -> None:
        super().__init__(level=logging.NOTSET)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record) + record.getMessage() + repr(record.args) + repr(record.exc_info))


@dataclass
class TutoringSession:
    """One session: a `GraphWorld` for the demo inquiry and what the harness keeps beside it (the connection, the cursor of `await_move`,
    the crashes still to inject)."""

    world: GraphWorld
    spec: SessionSpec
    connections: int = 1
    cursor: int = 0  # the events before it were committed before the learner's last input
    waiting: bool = False
    closed: bool = False
    shut: bool = False
    wrapper: Any = None  # the adverse realizer, armed when the learner first speaks
    conditions: Any = None  # `golden_adverse.Conditions`: what the world does around the lesson
    tap: Any = None  # the log lines this process wrote while the session was open (PLT-P1)

    def advance(self, seconds: float) -> None:
        advance = getattr(self.world.clock, "advance", None)
        if advance is not None:
            advance(seconds)

    @property
    def contexts(self) -> list[Any]:
        return [] if self.wrapper is None else self.wrapper.contexts

    @property
    def log_lines(self) -> list[str]:
        return [] if self.tap is None else self.tap.lines

    def __post_init__(self) -> None:
        self.crashes: deque[tuple[str, str]] = deque()
        self._driver: TurnDriver | None = None
        self._driver_connection = ""
        self.recoveries: list[Any] = []  # what each crash left the store at, for the `resume` channel
        self.reconnect_after_crash: float | None = None
        self.lock = threading.Lock()

    # --- the tutor's side ---------------------------------------------------------------------------------------------------------

    @property
    def connection(self) -> str:
        return f"conn-{self.connections}"

    def _events(self) -> tuple[Any, ...]:
        return self.world.events()

    def _recover_feed(self, learner: ScriptedLearner) -> None:
        """The gateway delivers again what it was not told was taken (VOX-I2)."""
        if learner.delivered and learner.delivered[-1]["utterance_id"] not in self.world.acks.acked:
            learner.redeliver()

    def proceed(self, contribution: dict[str, Any] | None = None, *, start: str = "entry") -> None:
        """Run the graph until it awaits the learner or ends, delivering the contribution if there is one, and recover from the crash that
        was armed (a new run from `entry`, the checkpoint and the store as the crash left them)."""
        learner = ScriptedLearner(*([contribution] if contribution is not None else []))
        armed = self.crashes.popleft() if self.crashes and contribution is not None else None
        runner = self.world.runner
        for attempt in range(3):
            runner.crash = CrashInjector(armed[0], armed[1]) if armed is not None and attempt == 0 else None
            try:
                result = (
                    self.world.run(learner, connection=self.connection, start=start)
                    if start == "entry"
                    else self.world.reconnect(learner, connection=self.connection)
                )
            except WorkerCrash:
                self._recover_feed(learner)
                self.recoveries.append(golden_audits.Recovery.at(self.world))
                if self.reconnect_after_crash is not None:  # the learner comes back after the worker died: the recovery is a resume
                    advance = getattr(self.world.clock, "advance", None)
                    if advance is not None:
                        advance(self.reconnect_after_crash)
                    self.reconnect_after_crash = None
                    self.connections += 1
                    start = "resume"
                else:
                    start = "entry"
                continue
            finally:
                runner.crash = None
            self.waiting = getattr(result, "outcome", None) == "waiting"
            break
        events = self._events()
        self.closed = bool(events) and events[-1].event.__class__.__name__ == "SessionClosed"

    def paused(self) -> bool:
        state = self.world.state()
        return state.status.value == "Paused"

    def driver(self) -> TurnDriver:
        """The turn driver of the current connection (a new connection is a new driver, as in production)."""
        if self._driver is None or self._driver_connection != self.connection:
            self._driver = TurnDriver(
                self.world.graph,
                self.world.store,
                HarnessPauser(self.world),
                self.world.clock,
                self.world.scope,
                self.world.session_id,
                self.connection,
            )
            self._driver_connection = self.connection
        return self._driver

    def silence_expires(self, at_least_s: float) -> None:
        """The learner says nothing until the driver's silence timer fires (never sooner than `at_least_s`), and the driver's rules
        apply: the silence of the open prompt is a response, and two in a row pause the lesson (TUT-D6)."""
        driver = self.driver()
        driver.rearm()
        self.advance(max(at_least_s, driver.config.silence_s))
        driver.tick()
        events = self._events()
        state = self.world.state()
        following = next_step(state)
        self.waiting = (
            not state.status.terminal and state.status.value == "Active" and following is not None and following.kind is NextKind.REASK
        )
        self.closed = bool(events) and events[-1].event.__class__.__name__ == "SessionClosed"

    def _articulates(self, text: str) -> bool:
        """Whether the words state something of a claim's rubric: those are the lines an unsure recognizer gets wrong
        (`asr_low_confidence`: a voice at 0.3); a line that says nothing of the claim is heard as clearly as any other."""
        plan = self.world.state().plan
        return any(states(text, spec) for claim in plan.claims for element in claim.rubric for spec in element.accepts)

    def now_contribution(self, line: LearnerInput) -> dict[str, Any]:
        label = line.t0_label
        text = line.text or (LABEL_WORDS[label] if label else "")
        n = len({item.event.cmd_id for item in self._events()})
        utterance_id = command_ids.command_id(self.world.session_id, "utterance", f"{self.spec.index}-{n}")
        if self.spec.tier == "T0" and label is not None:
            self.world.classifier.labels[text] = Label(label)
        if line.t0_grade == "Doubtful" or ("asr_low_confidence" in self.conditions and self._articulates(text)):
            return spoken(utterance_id, text, 0.3, self.world.at())
        return typed(utterance_id, text, self.world.at())


class GoldenSession:
    """`HarnessSession` over a `TutoringSession`: every call runs on a worker thread, because the graph and the recorded models are
    synchronous and a harness session must not block the caller's loop."""

    def __init__(self, inner: TutoringSession) -> None:
        self._s = inner

    async def start(self) -> None:
        def go() -> None:
            self._s.conditions.before_start(self._s.world)
            result = self._s.world.start()
            if result.refusal is not None:
                raise HarnessError("start_refused")
            self._s.conditions.after_start(self._s.world, self._s.wrapper)
            self._s.proceed()

        await asyncio.to_thread(go)

    def _advance(self, seconds: float) -> None:
        advance = getattr(self._s.world.clock, "advance", None)
        if advance is not None:
            advance(seconds)

    async def await_move(self, move: str) -> bool:
        events = self._s._events()
        for index in range(self._s.cursor, len(events)):
            event = events[index].event
            name = event.__class__.__name__
            found = name == "SessionClosed" if move == "Closed" else name == "MoveCommitted" and event.move.value == move
            if found:
                return True
        return False

    async def say(self, line: LearnerInput) -> None:
        if self._s.closed:
            raise HarnessError("session_closed")
        if line.audio is not None:
            raise HarnessError("tier_not_offered")
        if line.silence_s is not None and self._s.paused():
            self._advance(line.silence_s)  # the silence timer of a paused session is stopped: time passes, nothing is recorded
            return
        if not self._s.waiting:
            raise HarnessError("not_awaiting_a_response")
        self._s.cursor = len(self._s._events())
        if self._s.wrapper is not None:
            self._s.wrapper.armed = True

        def go() -> None:
            if line.silence_s is not None:
                self._advance(line.silence_s)
                contribution = self._s.world.silence_now()
            else:
                self._advance(SECONDS_PER_INPUT)
                contribution = self._s.now_contribution(line)
            if self._s.conditions.before_input(self._s):  # the lesson ended in this very input: it finds a session that is over
                self._s.closed = True
                self._s.proceed(contribution)  # delivered all the same: a session that is over writes nothing
                self._s.closed = True
                return
            if line.silence_s is not None and not self._s.crashes:
                self._s.silence_expires(line.silence_s)  # the turn driver's own timer: its rules (two silences pause the lesson) apply
                return
            self._s.proceed(contribution)
            if "transcript_redelivered" in self._s.conditions:
                self._s.proceed(contribution)  # the gateway sends it again: a command applied once

        await asyncio.to_thread(go)

    async def interrupt(self, interruption: Interruption) -> None:
        if self._s.closed:
            raise HarnessError("session_closed")
        s = self._s
        if interruption.crash_at is not None:
            if interruption.crash_at == "matrix":
                s.crashes.extend((node, point) for node in CRASH_NODES for point in CRASH_POINTS)
            else:
                node, _, point = interruption.crash_at.partition(".")
                node = NODE_ALIASES.get(node, node)
                if node not in CRASH_NODES or point not in CRASH_POINTS:
                    raise HarnessError("unknown_crash_point")
                s.crashes.append((node, point))
        if interruption.barge_in is not None:
            raise HarnessError("tier_not_offered")
        if interruption.crash_at is not None and interruption.reconnect_after_s is not None:
            s.reconnect_after_crash = interruption.reconnect_after_s  # the learner reconnects after the worker has died
        elif interruption.reconnect_after_s is not None or interruption.second_connection:

            def go() -> None:
                if interruption.reconnect_after_s is not None:
                    self._advance(interruption.reconnect_after_s)
                    if interruption.reconnect_after_s > OVERNIGHT_S and hasattr(s.world.ports.inquiries, "published_version"):
                        s.world.ports.inquiries.published_version = 2  # the curriculum published a newer version while the learner was away
                first_epoch, first_connection = s.world.state().epoch, s.connection
                s.connections += 1
                s.proceed(start="resume")
                if interruption.second_connection:  # the first window, which does not know it has been left, sends a late transcript
                    late = typed(command_ids.command_id(s.world.session_id, "utterance", f"late-{s.connections}"), LATE_WORDS, s.world.at())
                    before = len(s._events())
                    s.world.run(ScriptedLearner(late), epoch=first_epoch, connection=first_connection)
                    if len(s._events()) == before:  # fenced by the new epoch: nothing was written, nothing is acknowledged
                        s.conditions.fenced.append(late["utterance_id"])

            await asyncio.to_thread(go)

    async def events(self) -> tuple[SessionEvent, ...]:
        found: list[SessionEvent] = []
        for item in self._s._events():
            encoded = encode_event(item.event)
            found.append(
                SessionEvent(
                    item.version, encoded.cmd_id, encoded.type_ref.split("@")[0], encoded.at.isoformat(), encoded.payload, item.event_id
                )
            )
        return tuple(found)

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return tuple(SpokenUtterance(u.text, u.event_id, str(getattr(u.kind, "value", u.kind))) for u in self._s.world.speech.utterances)

    async def metrics(self) -> Mapping[str, float]:
        return {}

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        if name in NEIGHBOURS.channels:
            return NEIGHBOURS.channels[name](self._s)
        if name == "concealment":
            plan = golden_plan.raw_plan()
            records: list[Mapping[str, Any]] = [
                {
                    "claim": {**golden_plan.INQUIRY, "claim_id": claim["claim_id"]},
                    "step": next(i for i, step in enumerate(plan["steps"]) if step["claim"] == claim["claim_id"]),
                    "concealed": claim["concealed"],
                    "released_after": next(i for i, step in enumerate(plan["steps"]) if step["claim"] == claim["claim_id"]),
                }
                for claim in plan["claims"]
            ]
            records += [{"role": "held_out", "claim_ref": held["claim_ref"], "concealed": held["concealed"]} for held in plan["held_out"]]
            return tuple(json.loads(json.dumps(r)) for r in records)
        if name in ("late_learner_data", "leases", "fenced_transcripts", "session", "audio_sent_to_provider"):
            return golden_audits.world_channel(name, self._s)
        if name == "resume":
            return await asyncio.to_thread(golden_audits.resume_records, self._s)
        if name == "blocked_drafts":
            return tuple({"text": text} for text in self._s.world.guard.blocked_drafts)
        return None

    async def audit(self, invariant: str) -> Audit | None:
        if invariant in NEIGHBOURS.audits:
            return NEIGHBOURS.audits[invariant](self._s)
        own = golden_audits.AUDITS.get(invariant)
        if own is None:
            return None  # the invariant of a neighbour that registered no checker: not audited
        holds, detail = await asyncio.to_thread(own, self._s)
        return Audit(holds, detail)

    async def checkpoint_id(self) -> str | None:
        snapshot = self._s.world.graph.snapshot(self._s.world.session_id, self._s.world.learner_id)
        return None if snapshot is None else snapshot.checkpoint_id

    async def session_ref(self) -> str:
        return self._s.world.session_id

    async def close(self) -> None:
        self._s.shut = True
        logging.getLogger().removeHandler(self._s.tap)


class GoldenHarness:
    """`TutoringHarness`: opens one session per attempt, each with a world of its own (sessions share no state)."""

    def __init__(self, options: HarnessOptions) -> None:
        self._options = options

    async def open(self, spec: SessionSpec) -> GoldenSession:
        if spec.tier not in TIERS:
            raise HarnessError("tier_not_offered")
        for adverse in spec.adverse:
            name = str(getattr(adverse, "name", adverse)).split(":")[0]
            owned = name in SUPPORTED_ADVERSE or name in NEIGHBOURS.adverse or NEIGHBOUR_ADVERSE.get(name) in NEIGHBOURS.audits
            if not owned:
                raise HarnessError("adverse_not_supported")
        turnstile = Turnstile(Shuffled(self._options.shuffle)) if self._options.shuffle is not None else None
        world = GraphWorld(
            golden_plan.demo_plan(spec.profile.age_band),
            clock=spec.clock,
            turnstile=turnstile,
            session_id=f"session-{spec.scenario_id.lower()}-{spec.tier.lower()}-{spec.index}".replace("_", "-"),
            learner_id=f"learner-{spec.profile.persona}".replace("_", "-"),
            inquiries=golden_adverse.InquiriesUpdatedOvernight()
            if any(str(getattr(item, "name", item)).split(":")[0] == "inquiry_updated_overnight" for item in spec.adverse)
            else None,
        )
        if spec.tier == "T1":
            port = recording_port(self._options, StandInModels())
            world.classifier.classify = RecordedClassifier(port).classify  # type: ignore[method-assign]
            world.realizer.realize = RecordedRealizer(port).realize  # type: ignore[method-assign]
        named = {str(getattr(item, "name", item)).split(":")[0]: getattr(item, "arg", None) for item in spec.adverse}
        world.guard.unavailable = "guard_unavailable" in named
        wrapper = golden_adverse.AdverseRealizer(world.realizer.realize, named, world.guard.blocked)
        world.realizer.realize = wrapper.realize  # type: ignore[method-assign]
        tap = LogTap()
        logging.getLogger().addHandler(tap)
        conditions = golden_adverse.Conditions(named)
        inner = TutoringSession(world, spec, wrapper=wrapper, tap=tap, conditions=conditions)
        session = GoldenSession(inner)
        await session.start()
        for name in named:
            if name not in SUPPORTED_ADVERSE and name in NEIGHBOURS.adverse:
                NEIGHBOURS.adverse[name](inner)
        return session


def make_harness(options: HarnessOptions) -> GoldenHarness:
    """The `HarnessFactory`: a harness built for one run of the evidence (recordings, record switch, shuffle seed)."""
    return GoldenHarness(options)
