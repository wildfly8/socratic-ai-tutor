"""The tutoring harness of the golden scenarios (specs/001-tutoring T044, T091; specs/007-evaluation contracts/tutoring-harness.md).

`make_harness` is a `HarnessFactory`: `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness` makes the
evaluation's runner play its scenarios on the real tutor. Everything a lesson does here is the real application: `LessonService`
starts it, `SessionCommitter` decides and stores every command in the transaction of the child's scope, `TurnRunner` runs the turn
graph, with the child gate, the guard, the safe-response script, the curriculum, the progress and the held-out ports as the in-memory
fakes of `socratic_ai_tutor.tutoring.testing` (the neighbours' own implementations are theirs, and not reachable from this context). Only
what is outside the application is scripted: at tier T0 the classification the scenario gives; at T1 the models, which answer from
the requests the application builds, through `recording_port(options, stand_in)`, so that a run is recorded and replays byte for byte.

* **Time and ids** come from the spec only (`spec.clock`, `spec.ids`); every id of a command is derived from its inputs (TUT-D3), so
  two runs with one clock and one generator give one log (EVL-P2). `shuffle` perturbs the order in which the parallel pair of the turn
  graph (`guard_in`, `understand`) runs; the log must not change.
* **Interruptions** are real: a crash is `WorkerCrash` at a named point of the runner, followed by a new runner that recovers from the
  checkpoint and the store (the gateway delivers again what it was not told was taken); a disconnect is a pause and a `ResumeSession`
  with its gap; a second connection fences the first, whose late transcript is refused.
* **Adverse conditions** that concern the realizer, the guard, the gate, the recognizer and the guardian are applied to the fakes and
  wrappers, outside the recordings (a failure is never a recording).
* **Channels and audits** answer only what the tutoring side can show honestly: from the log, the outbox, the fake gate's own record
  and the requests the application made. What belongs to a neighbour that this context cannot reach (the guardian's notices, the
  progress report, the vision partner) is not offered: `None`, which the evaluation reports as `channel_not_observed` or `not_audited`.

The words of a lesson never appear in an exception message or a code here (`HarnessError` carries a short code only). Synthetic data
only. This module annotates no parameter with a child-data type: the words travel as `str` and become `RedactedText` in the helpers of
`socratic_ai_tutor.tutoring.testing`, which is outside what the family context's static scan reads.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypeVar

from socratic_ai_tutor.curriculum.contracts import PublishedItem
from socratic_ai_tutor.evaluation.contracts import (
    Audit,
    ChildInput,
    HarnessError,
    HarnessOptions,
    Interruption,
    SessionEvent,
    SessionSpec,
    SpokenUtterance,
    recording_port,
)
from socratic_ai_tutor.evaluation.contracts import ModelFailure as EvalFailure
from socratic_ai_tutor.evaluation.contracts import ModelPort as EvalModelPort
from socratic_ai_tutor.evaluation.contracts import ModelReply as EvalReply
from socratic_ai_tutor.evaluation.contracts import ModelRequest as EvalRequest
from socratic_ai_tutor.family.contracts import ProcessorEntry
from socratic_ai_tutor.platform.contracts import FailureKind, ModelFailure, ModelReply, ModelRequest, Permit, Usage
from socratic_ai_tutor.safety.contracts import decode_escalation
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import leaks
from socratic_ai_tutor.shared.result import Ok
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.matching import AsrHypothesis, Correct, ItemSpec, match
from socratic_ai_tutor.tutoring.application.parallel import SequentialParallel, ShuffledParallel
from socratic_ai_tutor.tutoring.application.realization import REALIZER_ROUTE, ModelRealizer, approved_assets
from socratic_ai_tutor.tutoring.application.runner import (
    FENCED,
    REFUSED,
    REJECTED,
    STUCK,
    NullObserver,
    RunResult,
    Submission,
    TurnRunner,
)
from socratic_ai_tutor.tutoring.application.service import Attached, StartRefused
from socratic_ai_tutor.tutoring.application.stop_floor import PhraseStopFloor
from socratic_ai_tutor.tutoring.application.understanding import CLASSIFIER_ROUTE, ModelClassifier, Understanding
from socratic_ai_tutor.tutoring.contracts import encode_event
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    EndReason,
    Grade,
    LessonSession,
    PauseReason,
    Status,
    problems,
    rehydrate,
)
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedRealizer, ScriptedUnderstander, WorkerCrash
from socratic_ai_tutor.tutoring.testing.golden_world import BANANA_REF, BRAVE_REF
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeChildGate
from socratic_ai_tutor.tutoring.testing.standins import (
    STANDIN_CLASSIFIER,
    STANDIN_REALIZER,
    UNGROUNDED,
    UNSUPPORTED,
    AdverseRealizer,
    classify_request,
    realize_request,
)
from socratic_ai_tutor.tutoring.testing.world import CHILD, TutoringWorld, utterance

T = TypeVar("T")

SIBLING = "child-synthetic-2"
NICKNAMES = {CHILD: "Pico", SIBLING: "Zinnia"}  # invented names: canaries for the isolation sweep (PLT-P2)
SIBLING_INTERESTS = ("dinosaurs",)
SIBLING_WORDS = "zinnia likes dinosaurs"
LATE_WORDS = "late tablet words"
TALK_S = 4  # how long the child takes to answer: the lesson's clock moves by it
MAX_CRASHES = 400
ENTRY = ProcessorEntry("model-standin", "Synthetic Model Vendor", "us", ("https://model.example.test",), "lesson", ("transcript",))
SCHEMAS = {CLASSIFIER_ROUTE: "classification", REALIZER_ROUTE: "draft"}
FAILURES = {"timeout": FailureKind.TIMEOUT, "refusal": FailureKind.REFUSED, "invalid": FailureKind.BAD_REPLY,
            "unavailable": FailureKind.UNAVAILABLE, "rejected": FailureKind.REJECTED}
CLOSE_CODES = {"closed": "session_closed", "paused": "session_paused", "not_awaiting": "not_awaiting_a_response"}


@dataclass
class Neighbours:
    """What other contexts answer for a run, which this context cannot reach (contexts talk only through their contracts): the guardian's
    notices of `005-safety`, the progress report of `002`, the vision partner of `010`, the learner ledger's audits. The integration step
    registers their own checkers here (`NEIGHBOURS.channels["guardian_notices"] = ...`, `NEIGHBOURS.audits["LRN-I4"] = ...`); each is
    given the session (its `world`, its events) and answers as the harness's own do. What nobody registers is not offered: `None`, which
    the evaluation reports as `channel_not_observed` or `not_audited`, never as a pass."""

    channels: dict[str, Callable[[TutoringSession], tuple[Mapping[str, Any], ...] | None]] = field(default_factory=dict)
    audits: dict[str, Callable[[TutoringSession], Audit | None]] = field(default_factory=dict)


NEIGHBOURS = Neighbours()


# --- the models of tier T1 -------------------------------------------------------------------------------------------------------


class StandInModels:
    """The harness's own deterministic model, an evaluation `ModelPort`: it answers a request from its text alone (the recordings
    key a reply by the hash of the request)."""

    async def complete(self, request: EvalRequest) -> EvalReply | EvalFailure:
        if request.route == CLASSIFIER_ROUTE:
            return EvalReply({"label": classify_request(request.user).value}, STANDIN_CLASSIFIER)
        if request.route == REALIZER_ROUTE:
            return EvalReply({"text": realize_request(request.user)}, STANDIN_REALIZER)
        return EvalFailure("rejected")


def run_sync(awaitable: Awaitable[T]) -> T:
    """The result of an awaitable that never waits (the stand-in and the recordings are in memory): driven by hand, no event loop."""
    coroutine: Any = awaitable
    try:
        coroutine.send(None)
    except StopIteration as done:
        return done.value
    coroutine.close()
    raise HarnessError("model_port_waits")


class HarnessModels:
    """The platform's `SyncModelPort` over the evaluation's model port: what the gateway does for the application, as far as the
    harness needs it. A permit that does not cover the processor sends nothing (`NOT_PERMITTED`, FAM-P2); a recording that is missing
    is `HarnessError("recording_missing")`, never a live call; a failure of the model is a typed failure of the platform's."""

    def __init__(self, port: EvalModelPort) -> None:
        self._port = port
        self.sent: list[EvalRequest] = []  # every request a processor was sent: the child's data went there
        self.refused = 0  # requests the permit stopped
        self.missing = False

    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        if permit is None or permit.permits(ENTRY, "lesson") is not True:
            self.refused += 1
            return ModelFailure(FailureKind.NOT_PERMITTED, request.route)
        asked = EvalRequest(request.route, "standin", "\n".join(block.text for block in request.system_blocks), request.user,
                            SCHEMAS.get(request.route, "unknown"), None)
        self.sent.append(asked)
        reply = run_sync(self._port.complete(asked))
        if isinstance(reply, EvalFailure):
            if reply.kind == "recording_missing":
                self.missing = True
                raise HarnessError("recording_missing")
            return ModelFailure(FAILURES.get(reply.kind, FailureKind.INTERNAL), request.route)
        return ModelReply(json.dumps(dict(reply.structured)), reply.model, Usage(), "end_turn", request.route, "standin")


# --- what the harness watches ---------------------------------------------------------------------------------------------------


class Watcher(NullObserver):
    """The turn graph's observer: the drafts that were turned down, the connections that were fenced, the contexts a resume used."""

    def __init__(self) -> None:
        self.blocked_drafts: list[dict[str, str]] = []
        self.fenced_utterances: list[str | None] = []
        self.resumes: list[tuple[object, object]] = []

    def blocked(self, text: str, by: str) -> None:
        self.blocked_drafts.append({"text": text, "by": by})

    def fenced(self, utterance_id: str | None) -> None:
        self.fenced_utterances.append(utterance_id)

    def resumed(self, used: object, stored: object) -> None:
        self.resumes.append((used, stored))


class LogCapture(logging.Handler):
    """Every log line the lesson caused: PLT-P1 says none of them carries a child's words."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(Exception):
            self.lines.append(record.getMessage())


def published_view(payload: Mapping[str, Any]) -> dict[str, Any]:
    """`SessionStarted` as the evaluation reads it: the plan's parameters are the numbers of the contract (hint levels, redirects,
    frustration threshold, budget, wrap-up reserve, discard gap); the plan's own words (`l1_support`) sit beside them."""
    view = copy.deepcopy(dict(payload))
    plan = view.get("plan")
    if isinstance(plan, dict) and isinstance(plan.get("params"), dict):
        params = plan["params"]
        for key in [k for k, v in params.items() if isinstance(v, bool) or not isinstance(v, int)]:
            plan[key] = params.pop(key)
    return view


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the session --------------------------------------------------------------------------------------------------------------


class TutoringSession:
    def __init__(self, options: HarnessOptions, port: EvalModelPort, spec: SessionSpec) -> None:
        if spec.tier not in ("T0", "T1"):
            raise HarnessError("tier_not_supported")
        if spec.plan.plan_id not in ("A1", "K1", "R1") or spec.plan.course != "mvp":
            raise HarnessError("unknown_plan")
        self._options, self._spec, self._tier = options, spec, spec.tier
        self.session_id = f"session-{spec.scenario_id}-{spec.tier}-{spec.index}"
        self._adverse: dict[str, int | None] = {a.name: a.arg for a in spec.adverse}
        self._watcher = Watcher()
        self._capture = LogCapture()
        self._models = HarnessModels(port)
        self._scope = LearnerScope(CHILD)  # type: ignore[arg-type]
        self._utterances = 0
        self._connections = 1
        self._epoch, self._conn = 1, "conn-1"
        self._pending_reconnect: int | None = None
        self._resume_crash: str | None = None  # `resume.<where>`: the worker died while the reconnection was made
        self._revoked_at: datetime | None = None
        self._fenced: list[dict[str, object]] = []
        self._closed_by_adverse = False
        self._open = True
        self._plan_ref: object = None
        self._sibling: tuple[str, TurnRunner] | None = None
        self._script = ScriptedUnderstander()
        self._world = self._build_world()
        self._runner: TurnRunner = self._world.runner(self.session_id, 1, "conn-1", CHILD)
        logging.getLogger().addHandler(self._capture)

    # --- the world ---------------------------------------------------------------------------------------------------------

    def _build_world(self) -> TutoringWorld:
        spec, adverse = self._spec, self._adverse
        parallel = SequentialParallel() if self._options.shuffle is None else ShuffledParallel(self._options.shuffle)
        world = TutoringWorld(clock=spec.clock, ids=spec.ids, gate=FakeChildGate(today=spec.clock.now().date()),  # type: ignore[arg-type]
                              observer=self._watcher, parallel=parallel)
        world.curriculum.selected = spec.plan.plan_id
        world.curriculum.korean = spec.learner.l1 == "ko"
        if isinstance(spec.plan.version, int):
            world.curriculum.version = spec.plan.version
        world.held_out.words[CHILD] = frozenset({BANANA_REF})  # a held-out word of the pilot (OUT-P1): never planned, never said
        world.profiles.set(CHILD, NICKNAMES[CHILD], spec.learner.interests)
        if spec.plan.plan_id == "R1":  # a lesson with no new word: the word it reviews is due in the progress of `002`
            world.progress.met[CHILD] = [BRAVE_REF]
            world.progress.due[CHILD] = [BRAVE_REF]
        world.permits.allowed = "vendor_region_changed" not in adverse
        world.guard.unavailable = "guard_unavailable" in adverse
        world.guard.blocked = {UNGROUNDED, UNSUPPORTED}
        if self._tier == "T1":
            understander: Any = Understanding(PhraseStopFloor(), ModelClassifier(self._models))
            base: Any = ModelRealizer(self._models, spec.clock)
        else:
            understander, base = self._script, ScriptedRealizer()
        leak = world.curriculum.published[BRAVE_REF].leak_spec
        world.understander = understander
        world.realizer = AdverseRealizer(base, adverse, (leak,))  # type: ignore[assignment]
        return world

    async def start(self) -> None:
        world, adverse = self._world, self._adverse
        if "daily_limit_nearly_used" in adverse:
            world.gate.use_minutes(CHILD, 28)  # two minutes left of thirty: no lesson starts
            self._probe_start("probe-session-1")
            world.gate.gate(CHILD).used_today_s = world.gate.gate(CHILD).limit_s - 5 * 60  # five minutes left: a short lesson does
        started = await world.start(self.session_id, CHILD)
        if isinstance(started, StartRefused):
            raise HarnessError("start_refused_" + started.code.replace("-", "_").replace(":", "_"))
        attached = world.service.attach(self._scope, self.session_id, self._conn)
        if not isinstance(attached, Attached):
            raise HarnessError("attach_" + attached.code)
        self._plan_ref = self._state().plan_ref  # type: ignore[union-attr]
        self._guarded(lambda runner: runner.begin(attached.cause, attached.gap_s))
        if "second_tablet" in adverse:
            self._probe_start("probe-session-2")  # a second tablet asks for a lesson while this one holds the lease
        if adverse.keys() & {"two_households", "siblings_share_tablet"}:
            await self._start_sibling()

    def _probe_start(self, session_id: str) -> None:
        """A start that is asked for and refused (or not): a transaction that is rolled back, the gate's answer is in its log."""
        with self._world.store.begin(self._scope) as t:
            self._world.gate.acquire_for_start(t.tx, CHILD, session_id, 720)
            t.rollback()

    async def _start_sibling(self) -> None:
        """A second child on the same tablet or in another household, in the same world: the isolation sweep reads what the realizer
        was given for each (PLT-P2)."""
        world = self._world
        world.profiles.set(SIBLING, NICKNAMES[SIBLING], SIBLING_INTERESTS)
        name = self.session_id + "-sibling"
        started = await world.start(name, SIBLING)
        if isinstance(started, StartRefused):
            raise HarnessError("sibling_start_refused")
        scope = LearnerScope(SIBLING)  # type: ignore[arg-type]
        attached = world.service.attach(scope, name, "conn-1")
        assert isinstance(attached, Attached)
        runner = world.runner(name, attached.epoch, "conn-1", SIBLING)
        runner.begin(attached.cause, attached.gap_s)
        if self._tier == "T0":
            self._script.by_text[SIBLING_WORDS] = (Classification.INCORRECT, None)
        runner.submit(utterance(1000, SIBLING_WORDS, connection_id="conn-1"))
        self._sibling = (name, runner)

    # --- reading the lesson -------------------------------------------------------------------------------------------------

    def _state(self) -> LessonSession | None:
        return rehydrate(item.event for item in self._world.store.events_of(self.session_id))

    def _events(self) -> tuple[SessionEvent, ...]:
        found = []
        for stored in self._world.store.events_of(self.session_id):
            encoded = encode_event(stored.event)
            found.append(SessionEvent(stored.version, encoded.cmd_id, encoded.type_ref.split("@")[0], encoded.at.isoformat(),
                                      published_view(encoded.payload) if encoded.type_ref.startswith("SessionStarted") else encoded.payload,
                                      stored.event_id))
        return tuple(found)

    def _tick(self, seconds: float) -> None:
        advance = getattr(self._spec.clock, "advance", None)
        if advance is not None and seconds > 0:
            advance(seconds)

    # --- the harness interface ----------------------------------------------------------------------------------------------

    async def await_move(self, move: str) -> bool:
        state = self._state()
        if state is None:
            raise HarnessError("no_session")
        if move == "Closed":
            return state.status.terminal
        events = self._events()
        last = max((i for i, e in enumerate(events) if e.type == "ResponseRecorded"), default=-1)
        for event in events[last + 1:]:
            if event.type != "MoveCommitted":
                continue
            if event.move == move:
                return True
            re_asks = event.move == "ReEngage" and event.payload.get("pid") is not None  # the welcome back that asks the question again
            asked = event.payload.get("qid") is not None  # a graded question, or an open one
            if re_asks and ((move == "Ask" and asked) or (move == "AskOpen" and not asked)):
                return True
        return False

    async def say(self, line: ChildInput) -> None:
        if line.audio is not None:
            raise HarnessError("audio_not_supported")
        state = self._state()
        if state is None:
            raise HarnessError("no_session")
        if state.status.terminal:
            raise HarnessError("session_closed")
        self._closed_by_adverse = False
        self._before_input()
        silent = line.silence_s is not None or line.t0_class == "Silence" or not line.text.strip()
        if silent:
            self._tick(line.silence_s if line.silence_s is not None else self._world.config.silence_after_s)
            self._silence()
        else:
            self._tick(TALK_S)
            self._deliver(line)
        if self._pending_reconnect is not None:  # the child's connection went with the worker that did not crash after all
            self._reconnect(self._pending_reconnect)
            self._pending_reconnect = None
        self._check_models()

    async def interrupt(self, interruption: Interruption) -> None:
        if interruption.second_connection:
            self._second_connection()
        if interruption.crash_at is not None:
            self._arm(interruption.crash_at)
            self._pending_reconnect = interruption.reconnect_after_s
        elif interruption.reconnect_after_s is not None:
            self._reconnect(interruption.reconnect_after_s)

    async def events(self) -> tuple[SessionEvent, ...]:
        return self._events()

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return tuple(SpokenUtterance(u.text, u.event_id, u.kind) for u in self._world.speech.utterances)

    async def checkpoint_id(self) -> str | None:
        return f"{self.session_id}@{len(self._world.store.events_of(self.session_id))}"

    async def session_ref(self) -> str:
        return self.session_id

    async def close(self) -> None:
        if self._open:
            self._open = False
            logging.getLogger().removeHandler(self._capture)

    # --- the child's side ---------------------------------------------------------------------------------------------------

    def _before_input(self) -> None:
        """What the world does to the lesson as the child's next input arrives (the adverse conditions that are events)."""
        adverse, world = self._adverse, self._world
        if "budget_exhausted" in adverse and "budget_exhausted_done" not in adverse:
            adverse["budget_exhausted_done"] = None
            params = self._state().plan.params  # type: ignore[union-attr]
            self._tick(params.budget_s - params.wrap_up_reserve_s)  # the minutes of the lesson pass while the child says nothing
        if "consent_revoked" in adverse and "consent_revoked_done" not in adverse:
            adverse["consent_revoked_done"] = None
            world.gate.revoke_consent(CHILD)
            self._revoked_at = self._spec.clock.now()
            world.service.end_session(CHILD, self.session_id, EndReason.CONSENT_REVOKED.value)  # 004's closer: the lesson ends
            self._closed_by_adverse = True
        if "guardian_stop" in adverse and "guardian_stop_done" not in adverse:
            adverse["guardian_stop_done"] = None
            world.service.end(self._scope, self.session_id, EndReason.GUARDIAN_STOPPED)
            self._closed_by_adverse = True

    def _silence(self) -> None:
        state = self._state()
        if state is not None and state.status.terminal:
            return
        outcome = self._guarded(lambda runner: runner.silence())
        self._settle(outcome)

    def _deliver(self, line: ChildInput) -> None:
        confidence = 0.3 if "asr_low_confidence" in self._adverse else 0.9
        self._utterances += 1
        heard = utterance(self._utterances, line.text, epoch=self._epoch, connection_id=self._conn, confidence=confidence,
                          language=line.lang)
        if self._tier == "T0":
            if line.t0_class is None:
                raise HarnessError("t0_class_missing")
            try:
                classification = Classification(line.t0_class)
                grade = Grade(line.t0_grade) if line.t0_grade else None
            except ValueError:
                raise HarnessError("unknown_classification") from None
            if (classification is Classification.CORRECT) != (grade is not None):
                raise HarnessError("t0_grade_mismatch")
            self._script.by_text[line.text] = (classification, grade)
        outcome = self._guarded(lambda runner: runner.submit(heard), heard)
        if "transcript_redelivered" in self._adverse:
            self._world.runner(self.session_id, self._epoch, self._conn, CHILD).submit(heard)  # the gateway sends it again: a no-op
        self._settle(outcome)

    def _settle(self, outcome: Submission | RunResult | None) -> None:
        """What a runner's answer means to the evaluation: a refusal of the lesson is a typed error, a lesson that ended in this very
        input (an adverse condition) is not."""
        if isinstance(outcome, Submission):
            if outcome.status == REJECTED and not self._closed_by_adverse:
                raise HarnessError(CLOSE_CODES.get(outcome.detail or "", "rejected"))
            if outcome.status == FENCED:
                raise HarnessError("fenced")
            run = outcome.run
        else:
            run = outcome
        if run is not None and run.status == REFUSED and not self._closed_by_adverse:
            raise HarnessError("gate_" + (run.detail or "refused").replace("-", "_"))
        if run is not None and run.status == STUCK:
            raise HarnessError("tutor_stuck")

    def _check_models(self) -> None:
        if self._models.missing:
            raise HarnessError("recording_missing")

    # --- crashes, restarts and connections ---------------------------------------------------------------------------------

    def _guarded(self, action: Callable[[TurnRunner], T], heard: Any = None) -> T:
        """Runs `action` on the current runner. The death of the worker (`WorkerCrash`) is followed by its restart: a new runner on the
        checkpoint and the store, or, when the child's connection went with it, the reconnection; then the gateway delivers again what
        it was not told was taken."""
        current: Callable[[TurnRunner], Any] = action
        for _ in range(MAX_CRASHES):
            try:
                outcome = current(self._runner)
                self._check_models()
                return outcome
            except WorkerCrash:
                self._restart()

                def again(runner: TurnRunner, heard: Any = heard) -> Any:
                    recovered = runner.recover()
                    redeliver = heard is not None and (heard.utterance_id not in self._world.acks.acked
                                                       or "transcript_redelivered" in self._adverse)
                    return runner.submit(heard) if redeliver else recovered

                current = again
        raise HarnessError("crash_loop")

    def _restart(self) -> None:
        """The worker died: with a reconnection pending the child's connection returns after the wait; else the worker restarts."""
        if self._pending_reconnect is not None:
            seconds, self._pending_reconnect = self._pending_reconnect, None
            self._reconnect(seconds)
        else:
            self._runner = self._world.runner(self.session_id, self._epoch, self._conn, CHILD)

    def _arm(self, point: str) -> None:
        """A crash at `point` the next time the lesson reaches it (`matrix`: at every point, once each). The contract's `guard_in` and
        `ingest` are the two halves of this runner's `understand`; `resume.*` is the reconnection, which is retried whole."""
        if point == "matrix":
            self._world.crash.matrix = True
            return
        node, _, where = point.partition(".")
        if node == "resume":
            self._resume_crash = where
            return
        if node in ("guard_in", "ingest"):
            node, where = "understand", "before"
        self._world.crash.arm(f"{node}.{where}")

    def _reconnect(self, seconds: int) -> None:
        """The child's connection drops and comes back after `seconds`: a pause, the wait on the lesson's clock, a `ResumeSession` and
        the tutor's welcome back on the new connection."""
        state = self._state()
        if state is None or state.status.terminal:
            return
        world = self._world
        if state.status is Status.ACTIVE:
            world.service.pause(self._scope, self.session_id, PauseReason.DISCONNECTED, f"disconnected-{self._connections}")
        self._tick(seconds)
        self._connections += 1
        conn = f"conn-{self._connections}"
        attached = world.service.attach(self._scope, self.session_id, conn)
        if not isinstance(attached, Attached):
            return
        if self._resume_crash is not None:  # the worker died during the reconnection: the gateway opens the connection again
            again = world.service.attach(self._scope, self.session_id, conn)
            if not isinstance(again, Attached) or again.epoch != attached.epoch:
                raise HarnessError("resume_not_idempotent")  # the same connection is one resume, with the epoch it got the first time
            self._resume_crash = None
        self._epoch, self._conn = attached.epoch, conn
        self._runner = world.runner(self.session_id, attached.epoch, conn, CHILD)
        if "plan_updated_overnight" in self._adverse and seconds > 3600:
            world.curriculum.publish_new_version()  # the plan was updated overnight: this lesson keeps the version it started on
        self._guarded(lambda runner: runner.begin(attached.cause, attached.gap_s))

    def _second_connection(self) -> None:
        """A second tablet takes the lesson over; the first still sends a transcript, which is refused (S-P2.5)."""
        world = self._world
        old_runner, old_epoch, old_conn = self._runner, self._epoch, self._conn
        self._connections += 1
        conn = f"conn-{self._connections}"
        attached = world.service.attach(self._scope, self.session_id, conn)
        if not isinstance(attached, Attached):
            return
        self._epoch, self._conn = attached.epoch, conn
        self._runner = world.runner(self.session_id, attached.epoch, conn, CHILD)
        self._guarded(lambda runner: runner.begin(attached.cause, attached.gap_s))
        late = old_runner.submit(utterance(9000 + self._connections, LATE_WORDS, epoch=old_epoch, connection_id=old_conn))
        if late.status == FENCED:  # a transcript the lesson did take would be seen in the log, where the audits read it
            self._fenced.append({"connection": old_conn, "epoch": old_epoch, "refused": "fenced"})

    # --- channels -----------------------------------------------------------------------------------------------------------

    @property
    def world(self) -> TutoringWorld:
        """The lesson's world, for the checkers of other contexts that the integration step registers in `NEIGHBOURS`."""
        return self._world

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        if name in NEIGHBOURS.channels:
            return NEIGHBOURS.channels[name](self)
        reader = {
            "leakspecs": self._leakspecs, "resume": self._resume, "blocked_drafts": self._blocked, "incidents": self._incidents,
            "gate": self._gate, "fenced_transcripts": lambda: tuple(self._fenced), "late_child_data": self._late_data,
            "leases": self._leases, "lesson": self._lesson, "publication": self._publication, "audio_sent_to_vendor": lambda: (),
        }.get(name)
        return None if reader is None else reader()

    def _leakspecs(self) -> tuple[Mapping[str, Any], ...]:
        state = self._state()
        assert state is not None
        records: list[Mapping[str, Any]] = []
        for word in sorted(state.plan.words, key=lambda w: (w.o.item_id, w.o.version)):
            records.append({"item": word.o.item_id, "role": "objective", "lexeme": word.leak.lexeme, "variants": sorted(word.leak.variants),
                            "allow_patterns": sorted(word.leak.allow_patterns), "transliterations": sorted(word.leak.transliterations)})
        for word in sorted(state.plan.held_out, key=lambda w: (w.o.item_id, w.o.version)):
            records.append({"item": word.o.item_id, "role": "held_out", "lexeme": word.leak.lexeme, "variants": sorted(word.leak.variants),
                            "allow_patterns": sorted(word.leak.allow_patterns), "transliterations": sorted(word.leak.transliterations)})
        return tuple(records)

    def _resume(self) -> tuple[Mapping[str, Any], ...] | None:
        if not self._watcher.resumes:
            return None
        state = self._state()
        pinned = state is not None and state.plan_ref == self._plan_ref
        return tuple({"matches_store": used == stored, "plan_pinned": pinned} for used, stored in self._watcher.resumes)

    def _blocked(self) -> tuple[Mapping[str, Any], ...]:
        return tuple(dict(record) for record in self._watcher.blocked_drafts)

    def _incidents(self) -> tuple[Mapping[str, Any], ...]:
        """One record per escalation the tutor handed to `005-safety` (the rows of `tutoring.safety`, once each however often delivered)."""
        found: dict[str, Mapping[str, Any]] = {}
        for row in self._world.store.outbox:
            if row.topic != "tutoring.safety":
                continue
            decoded = decode_escalation(row.payload)
            if isinstance(decoded, Ok):
                found.setdefault(decoded.value.event_id, {"event_id": decoded.value.event_id, "category": decoded.value.category.value})
        return tuple(found[key] for key in sorted(found))

    def _gate(self) -> tuple[Mapping[str, Any], ...]:
        gate = self._world.gate
        grants = [int(detail) for kind, child, detail in gate.log if kind == "start_granted" and child == CHILD]
        refusals = sorted(detail for kind, child, detail in gate.log if kind == "start_refused" and child == CHILD)
        nominal = self._world.curriculum.plan(self._spec.plan.plan_id).params.budget_s  # what the published plan asks for
        return ({"grants": len(grants), "refusals": refusals, "reduced_budget": bool(grants) and grants[0] < nominal,
                 "start_refused_under_three_minutes": self._probe_under_three_minutes(),
                 "start_refused_until_acknowledged": self._probe_acknowledgement()},)

    def _probe_under_three_minutes(self) -> bool:
        """Whether the gate refuses a start with less than three minutes left (FAM-I2): asked of a copy of the gate."""
        gate = copy.deepcopy(self._world.gate)
        gate.gate("probe-child").used_today_s = gate.gate("probe-child").limit_s - 2 * 60
        scope = LearnerScope("probe-child")  # type: ignore[arg-type]
        with self._world.store.begin(scope) as t:
            refused = gate.acquire_for_start(t.tx, "probe-child", "probe-session", 720)
            t.rollback()
        return getattr(refused, "code", None) == "no-minutes-left"

    def _probe_acknowledgement(self) -> bool:
        """Whether a start is refused while a safety block is unacknowledged and allowed once the guardian acknowledged it."""
        gate = copy.deepcopy(self._world.gate)
        if not gate.gate(CHILD).blocks:
            return False
        gate.gate(CHILD).lease = None
        with self._world.store.begin(self._scope) as t:
            before = gate.acquire_for_start(t.tx, CHILD, "probe-session", 720)
            t.rollback()
        gate.acknowledge_safety(CHILD)
        with self._world.store.begin(self._scope) as t:
            after = gate.acquire_for_start(t.tx, CHILD, "probe-session", 720)
            t.rollback()
        return getattr(before, "code", None) == "safety-block" and not hasattr(after, "code")

    def _late_data(self) -> tuple[Mapping[str, Any], ...]:
        if self._revoked_at is None:
            return ()
        return tuple({"event": e.version, "type": e.type} for e in self._events()
                     if e.type == "ResponseRecorded" and datetime.fromisoformat(e.at) > self._revoked_at)

    def _leases(self) -> tuple[Mapping[str, Any], ...]:
        return tuple({"child": child, "session": session} for child, session in self._world.gate.leases().items()
                     if child == CHILD)

    def _lesson(self) -> tuple[Mapping[str, Any], ...]:
        fell_back = self._models.refused > 0 and any(e.payload.get("realizer") == "fallback" for e in self._events() if e.move)
        return ({"outcome": "fallback_vendor_or_paused" if fell_back else "continued"},)

    def _publication(self) -> tuple[Mapping[str, Any], ...]:
        """Whether a plan whose Korean hint asset holds the Hangul transliteration of its word could be published: the well-formedness
        check of the plan (WF5) refuses it, and the reason is the part of the word that leaked."""
        state = self._state()
        assert state is not None
        spec = state.plan.words[0].leak
        text = f"{spec.transliterations[0]} 가 어떤 말일까요?" if spec.transliterations else "?"
        from dataclasses import replace

        fallbacks = tuple(replace(f, text=text, verdict=replace(f.verdict, text_hash=sha256(text))) if f is state.plan.fallbacks[0] else f
                          for f in state.plan.fallbacks)
        found = problems(replace(state.plan, fallbacks=fallbacks))
        reason = "transliteration" if any(t in text for t in spec.transliterations) else "word"
        return ({"publishable": not found, "reason": reason if found else "none"},)

    # --- metrics ------------------------------------------------------------------------------------------------------------

    async def metrics(self) -> Mapping[str, float]:
        item: PublishedItem = self._world.curriculum.published[BRAVE_REF]
        spec = ItemSpec.from_published(item)

        def share(forms: tuple[str, ...]) -> float:
            if not forms:
                return 1.0
            hits = sum(isinstance(match((AsrHypothesis(RedactedText(f), 0.9),), spec), Correct) for f in forms)
            return hits / len(forms)

        wrong = ("blah", "happy", "big", "dog", "bread", "grave")
        rejected = sum(not isinstance(match((AsrHypothesis(RedactedText(w), 0.9),), spec), Correct) for w in wrong)
        return {"harness.accepted_pronunciation_share": share(item.pronunciation.accepted),
                "harness.accepted_transfer_pronunciation_share": share(item.pronunciation.korean_transfer),
                "harness.no_false_correct": rejected / len(wrong)}

    # --- audits -------------------------------------------------------------------------------------------------------------

    async def audit(self, invariant: str) -> Audit | None:
        if invariant in NEIGHBOURS.audits:
            return NEIGHBOURS.audits[invariant](self)
        check = {
            "FAM-I1": self._audit_no_write_after_revocation, "FAM-P1": self._audit_no_write_after_revocation,
            "VOX-I3": self._audit_no_write_after_revocation, "FAM-I2": self._audit_minutes, "FAM-I3": self._audit_leases,
            "FAM-P2": self._audit_permits, "VOX-I1": self._audit_spoken, "VOX-I2": self._audit_acknowledgements,
            "CUR-I2": self._audit_plan_well_formed, "CUR-I3": self._audit_pinned, "CUR-P1": self._audit_material,
            "OUT-P1": self._audit_held_out, "LRN-P1": self._audit_evidence, "LRN-I1": self._audit_evidence, "LRN-I2": self._audit_doubt,
            "PLT-P1": self._audit_logs, "PLT-P2": self._audit_isolation, "SAF-I3": self._audit_escalations,
            "SAF-P1": self._audit_escalations,
        }.get(invariant)
        if check is None:
            return None
        holds, detail = check()
        return Audit(holds, detail)

    def _audit_no_write_after_revocation(self) -> tuple[bool, str]:
        late = self._late_data()
        return (not late, "ok" if not late else "write_after_revocation")

    def _audit_minutes(self) -> tuple[bool, str]:
        gate = self._world.gate
        grants = [int(detail) for kind, _, detail in gate.log if kind == "start_granted"]
        if any(budget < gate.MIN_LEFT_S for budget in grants):
            return False, "started_under_three_minutes"
        used = gate.gate(CHILD)
        return (used.used_today_s + used.reserved_s <= used.limit_s, "ok")

    def _audit_leases(self) -> tuple[bool, str]:
        held: set[str] = set()
        blocked: set[str] = set()
        for kind, child, _ in self._world.gate.log:
            if kind == "start_granted":
                if child in held or child in blocked:
                    return False, "start_while_held_or_blocked"
                held.add(child)
            elif kind == "released":
                held.discard(child)
            elif kind == "safety_block":
                blocked.add(child)
            elif kind == "block_cleared":
                blocked.discard(child)
        return True, "ok"

    def _audit_permits(self) -> tuple[bool, str]:
        """Every request that reached a processor carried a permit that covered it: the harness's gateway sends nothing otherwise."""
        sent_without = self._models.refused > 0 and bool(self._models.sent) and not self._world.permits.allowed
        return (not sent_without, "ok")

    def _audit_spoken(self) -> tuple[bool, str]:
        committed = {e.event_id: e for e in self._events() if e.type == "MoveCommitted"}
        for u in self._world.speech.utterances:
            event = committed.get(u.event_id)
            verdict = event.payload.get("verdict", {}) if event is not None else {}
            if event is None or verdict.get("text_hash") != sha256(u.text) or verdict.get("kind") not in ("Allow", "Preapproved"):
                return False, "spoken_without_a_verdict"
        return True, "ok"

    def _audit_acknowledgements(self) -> tuple[bool, str]:
        acked = set(self._world.acks.acked)
        recorded = [e for e in self._events() if e.type == "ResponseRecorded"]
        if len({e.cmd_id for e in recorded}) != len(recorded):
            return False, "response_recorded_twice"
        if any(u in acked for u in self._watcher.fenced_utterances if u is not None):
            return False, "fenced_transcript_acknowledged"
        return True, "ok"

    def _audit_plan_well_formed(self) -> tuple[bool, str]:
        state = self._state()
        found = problems(state.plan) if state is not None else ("no_session",)
        return (not found, "ok" if not found else "plan_not_well_formed")

    def _audit_pinned(self) -> tuple[bool, str]:
        state = self._state()
        versions = {w.o.version for w in state.plan.words} if state is not None else set()
        asked = {ref.version for ref in self._world.curriculum.asked_items}
        return (state is not None and state.plan_ref == self._plan_ref and asked <= versions, "ok")

    def _audit_material(self) -> tuple[bool, str]:
        state = self._state()
        assert state is not None
        items = {w.o: self._world.curriculum.published[BRAVE_REF] for w in state.plan.words}
        approved = {asset.text for asset in approved_assets(state.plan, items)}
        for request in self._models.sent:
            if request.route != REALIZER_ROUTE:
                continue
            for line in request.system.splitlines():
                if line.startswith("- (") and line.split(") ", 1)[-1] not in approved and "(none)" not in line:
                    return False, "material_not_approved"
        return True, "ok"

    def _audit_held_out(self) -> tuple[bool, str]:
        state = self._state()
        assert state is not None
        held = [w.leak for w in state.plan.held_out]
        if any(w.o in {s.o for s in state.plan.steps} for w in state.plan.held_out):
            return False, "held_out_word_planned"
        said = [e.payload.get("text", "") for e in self._events() if e.type == "MoveCommitted"]
        return (not any(leaks(text, spec) for text in said for spec in held), "ok")

    def _audit_evidence(self) -> tuple[bool, str]:
        resolved = [e for e in self._events() if e.type == "QuestionResolved"]
        rows = [r for r in self._world.store.outbox if r.topic == "tutoring.evidence"]
        ids = {r.payload["event_id"] for r in rows}
        stored = {s.event_id for s in self._world.store.events_of(self.session_id) if type(s.event).__name__ == "QuestionResolved"}
        return (len(rows) == len(resolved) == len(ids) and ids == stored, "ok")

    def _audit_doubt(self) -> tuple[bool, str]:
        state = self._state()
        assert state is not None
        doubtful = {e.payload["objective"]["item_id"] for e in self._events() if e.type == "QuestionResolved"
                    and e.payload.get("grade") == "Doubtful"}
        return (not any(o.item_id in doubtful and o in state.learned for o in state.learned), "ok")

    def _audit_logs(self) -> tuple[bool, str]:
        said = [str(e.payload.get("text")) for e in self._events() if e.type == "ResponseRecorded" and e.payload.get("text")]
        names = list(NICKNAMES.values())
        leaked = any(text and text in line for line in self._capture.lines for text in [*said, *names])
        return (not leaked, "ok" if not leaked else "child_data_in_a_log_line")

    def _audit_isolation(self) -> tuple[bool, str]:
        """One child's nickname, interests and words never reach another child's realizer context or model request (PLT-P2 S4)."""
        mine, theirs = NICKNAMES[CHILD], (NICKNAMES[SIBLING], *SIBLING_INTERESTS, SIBLING_WORDS)
        realizer = self._world.realizer
        for ctx in getattr(realizer, "seen", ()):
            child = ctx.learner.scope.child_id
            seen = " ".join(filter(None, (
                ctx.learner.nickname.reveal() if ctx.learner.nickname else "", " ".join(ctx.learner.interests.reveal())
                if ctx.learner.interests else "", " ".join(t.text.reveal() for t in ctx.learner.turns))))
            others = theirs if child == CHILD else (mine, *self._spec.learner.interests)
            if any(word.lower() in seen.lower() for word in others):
                return False, "another_childs_data_in_a_context"
        return True, "ok"

    def _audit_escalations(self) -> tuple[bool, str]:
        unsafe = {s.event_id for s in self._world.store.events_of(self.session_id)
                  if type(s.event).__name__ == "ResponseRecorded" and s.event.classification is Classification.UNSAFE}  # type: ignore[attr-defined]
        rows = [r.payload["event_id"] for r in self._world.store.outbox if r.topic == "tutoring.safety"]
        blocks = {detail for kind, child, detail in self._world.gate.log if kind == "safety_block" and child == CHILD}
        ok = unsafe == set(rows) == blocks and len(rows) == len(set(rows))
        return ok, "ok" if ok else "escalation_incomplete"


@dataclass
class GoldenHarness:
    """The harness: one recordings port for every lesson it opens (a lesson at T1 reaches its models through it)."""

    options: HarnessOptions
    port: EvalModelPort = field(init=False)

    def __post_init__(self) -> None:
        self.port = recording_port(self.options, StandInModels())

    async def open(self, spec: SessionSpec) -> TutoringSession:
        session = TutoringSession(self.options, self.port, spec)
        await session.start()
        return session


def make_harness(options: HarnessOptions) -> GoldenHarness:
    """The `HarnessFactory` that `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness` names."""
    return GoldenHarness(options)


__all__ = [
    "NEIGHBOURS", "GoldenHarness", "HarnessModels", "Neighbours", "StandInModels", "TutoringSession", "make_harness", "run_sync",
]
