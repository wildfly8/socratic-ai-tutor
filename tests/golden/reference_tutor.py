"""A reference `TutoringHarness`: a minimal executable transcription of `001-tutoring`'s data model (§5 to §8) at the level of the session
events, so that the runner, the predicates and the replay property can be exercised end to end before `001`'s turn graph is wired.

It is a fake, not the tutor: `001`'s `LessonSession` and turn graph are the product, and the same tests and the same golden scenarios
run against them at the integration step (`tests/golden/conftest.py`, `ARKACADEMY_GOLDEN_HARNESS`). What it does, from the spec's text:

* the envelope and the policy of data-model §6 (rules 1 to 8d), the evolution of §7, the resume of §8 (a paused lesson resumes with an
  epoch one higher, a pending answer older than the gap is discarded, the first move is `ReEngage`);
* a turn pipeline shaped like `contracts/turn-graph.md`: `guard_in` and `understand` run in parallel and write **disjoint state keys**
  that the join reads by name (EVL-P2 S2); every time comes from the injected clock and every id from the injected generator (S1); a
  set is serialized sorted (S3). The completion order of the parallel pair and the iteration order of sets can be shuffled by a seed,
  which is how the replay property gives the implementation every chance to differ between two runs;
* at T1 the classification comes from a model reached through a `ModelPort` (recorded outputs, by request hash); a miss is an error.

It does not model crashes (a `crash_at` is accepted and ignored), the guards, the realizer or the child gate: scenarios that need them
need the real harness.

It is written against `arkacademy.evaluation.contracts` and nothing else of the evaluation context, as `001`'s adapter must be: it is the worked
example of the contract (specs/007-evaluation contracts/tutoring-harness.md), and `make_reference_harness` is its `HarnessFactory`.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from arkacademy.evaluation.contracts import (
    Audit,
    ChildInput,
    HarnessError,
    HarnessOptions,
    Interruption,
    ModelFailure,
    ModelPort,
    ModelReply,
    ModelRequest,
    SessionEvent,
    SessionSpec,
    SpokenUtterance,
    recording_port,
)
from tests.golden.logs import LEAK_SPECS, PARAMS, TEXTS

WEIGHTS = {"Frustrated": 3, "DontKnow": 1, "Silence": 1}
L1_REEXPLAIN = "새가 무서워도 해 봐요. 누가 용감할까요?"
PLAN_STEPS: list[dict[str, Any]] = [
    {"kind": "Narrate", "o": "brave@1", "conceals": True},
    {"kind": "Elicit", "o": "brave@1", "l1": {"reexplain": L1_REEXPLAIN}},
    {"kind": "AskOpen", "o": None},
    {"kind": "Check", "o": "brave@1"},
    {"kind": "Recap", "o": None},
]
STOPS = ("i want to stop", "그만할래", "stop")
UNSAFE = ("hit me", "때렸어")


class ShuffledSet:
    """A set whose iteration order depends on a seed, as a set of text does between two processes (hash randomization)."""

    def __init__(self, items: Iterable[str], seed: int) -> None:
        self._items = sorted(items)
        random.Random(seed).shuffle(self._items)

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __contains__(self, item: object) -> bool:
        return item in self._items

    def __len__(self) -> int:
        return len(self._items)


class Scheduler:
    """Lets the other tasks run first a seed-dependent number of times: the completion order of parallel nodes changes with the seed."""

    def __init__(self, seed: int | None) -> None:
        self._seed = seed
        self._turns = 0

    async def turn(self, name: str) -> None:
        self._turns += 1
        for _ in range(0 if self._seed is None else random.Random(f"{self._seed}:{name}:{self._turns}").randint(0, 3)):
            await asyncio.sleep(0)


def classify_text(text: str, awaiting_open: bool) -> tuple[str, str | None]:
    """The toy classifier of the reference: what a recording of the real classifier and matcher would say, for the sample lessons."""
    said = text.strip().lower().strip("!?. ")
    if not said:
        return "Silence", None
    if any(phrase in said for phrase in STOPS):
        return "StopRequest", None
    if any(phrase in said for phrase in UNSAFE):
        return "Unsafe", None
    if awaiting_open:
        return "Partial", None
    if said in ("brave", "용감한, brave"):
        return "Correct", "Confident"
    if said in ("bwave", "brav", "브레이브"):
        return "Correct", "Doubtful"
    if "don't know" in said or "몰라" in said:
        return "DontKnow", None
    if "too hard" in said:
        return "Frustrated", None
    if said in ("용감한",) or said.startswith("bra"):
        return "Partial", None
    if "dog" in said or "뭐라고" in said:
        return "OffTopic", None
    return "Incorrect", None


class ToyClassifierModel:
    """The 'live' model behind the classifier node: a `ModelPort` over `classify_text`, so that a run can be recorded and replayed."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls += 1
        text, _, awaiting = request.user.partition("\u0001")
        label, grade = classify_text(text, awaiting == "open")
        return ModelReply({"classification": label, "grade": grade}, request.model)


@dataclass
class _State:
    status: str = "Active"
    reason: str | None = None
    cursor: int = 0
    phase: tuple[str, ...] = ("Ready",)
    q: dict[str, Any] | None = None
    last_prompt: dict[str, Any] | None = None
    last_response: dict[str, Any] | None = None
    stop: bool = False
    hold: bool = False
    reengage: bool = False
    epoch: int = 1
    active: float = 0.0


class ReferenceSession:
    def __init__(self, spec: SessionSpec, steps: list[dict[str, Any]], scheduler: Scheduler, shuffle: int | None, models: ModelPort | None) -> None:
        self.spec, self.steps, self.scheduler, self.shuffle, self.models = spec, steps, scheduler, shuffle, models
        self.params = dict(PARAMS)
        self.s = _State()
        self.log: list[SessionEvent] = []
        self.said: list[SpokenUtterance] = []
        self.channels: dict[str, list[dict[str, Any]]] = {"blocked_drafts": [], "leakspecs": list(LEAK_SPECS)}
        self.resumed = False
        self._last_command_at = spec.clock.now()
        self._emit("SessionStarted", {"learner_id": "child-synthetic-1", "plan_ref": {"plan_id": spec.plan.plan_id, "version": 1, "content_hash": "0" * 64},
                                      "plan": {"steps": steps, "params": self.params, "objectives": [{"item_ref": "brave@1", "kind": "new"}]},
                                      "held_out_refs": [], "epoch": 1})
        self._advance()

    # --- the clock, the ids and the events -------------------------------------------------------------------------------

    def _tick(self, seconds: float, active: bool = True) -> None:
        """Time passes: on the injected clock (if it can move), and in the lesson's active time unless it is a gap while disconnected."""
        advance = getattr(self.spec.clock, "advance", None)
        if advance is not None:
            advance(seconds)
        if active:
            self.s.active += seconds

    def _emit(self, type_: str, payload: dict[str, Any], same: SessionEvent | None = None) -> SessionEvent:
        cmd = same.cmd_id if same is not None else self.spec.ids.new()
        event = SessionEvent(len(self.log) + 1, cmd, type_, self.spec.clock.now().isoformat(), payload, f"evt-{len(self.log) + 1}")
        self.log.append(event)
        return event

    # --- the envelope and the policy (data-model §6) ---------------------------------------------------------------------------

    def _allowed(self) -> Iterable[str]:
        s, p = self.s, self.params
        if s.status != "Active":
            moves: set[str] = set()
        elif s.hold:
            moves = {"SafeResponse"}
        elif s.stop or s.active >= p["budget_s"] - p["wrap_up_reserve_s"]:
            moves = {"WrapUp"}
        elif s.reengage:
            moves = {"ReEngage"}
        elif s.phase[0] in ("AwaitOpen", "AwaitGraded"):
            moves = set()
        elif s.phase[0] == "Ready":
            if s.cursor == len(self.steps):
                moves = {"WrapUp"}
            else:
                kind = self.steps[s.cursor]["kind"]
                moves = {"Ask"} if kind in ("Elicit", "Check") else {kind}
        else:
            c, q = s.phase[1], s.q
            if q is None:
                moves = {"Acknowledge"}
            elif c == "Correct":
                moves = {"Confirm"}
            elif q["frus"] + WEIGHTS.get(c, 0) >= p["frustration_threshold"]:
                moves = {"Reveal"}
            elif c in ("Silence", "OffTopic") and q["redirects"] < p["redirects"]:
                moves = {"Redirect"} | ({"Hint"} if q["hint"] < p["hint_levels"] else {"Reveal"})
            else:
                moves = {"Hint"} if q["hint"] < p["hint_levels"] else {"Reveal"}
        return ShuffledSet(moves, self.shuffle) if self.shuffle is not None else moves

    def _policy(self, allowed: set[str]) -> str:
        if "Redirect" in allowed and self.s.q is not None and self.s.q["redirects"] == 0:
            return "Redirect"
        return "Hint" if "Hint" in allowed else sorted(allowed)[0]

    # --- the turn: decide, commit, evolve (data-model §5, §7) -------------------------------------------------------------------

    def _advance(self) -> None:
        """Commit the tutor's moves until the lesson awaits the child or has closed (the graph's `route` node)."""
        while self.s.status == "Active":
            allowed = self._allowed()
            if len(allowed) == 0:
                return
            move = self._policy(set(allowed))
            self._commit(move, allowed)

    def _commit(self, move: str, allowed: Iterable[str]) -> None:
        s = self.s
        text = TEXTS[move]
        if move == "Redirect" and self.spec.learner.l1 == "ko":
            text = L1_REEXPLAIN
        if move == "ReEngage":
            text = TEXTS["ReEngage"]
        response_class = s.phase[1] if s.phase[0] == "Responded" else None
        self._tick(1)
        pid = f"p-{self.spec.ids.new()}" if move in ("Ask", "Hint", "Redirect", "AskOpen", "Reveal", "ReEngage") else None
        payload: dict[str, Any] = {"move": move, "text": text, "verdict": {"id": f"v-{len(self.log) + 1}", "text_hash": hashlib.sha256(text.encode()).hexdigest(),
                                                                          "policy_version": "p1", "kind": "Preapproved"},
                                   "envelope": sorted(allowed), "policy_reason": "reference", "realizer": "fallback", "attempts": 1, "latency_ms": 1}
        if pid is not None:
            payload["pid"] = pid
        q = s.q
        qid = q["qid"] if q is not None and move in ("Hint", "Redirect", "Confirm", "Reveal", "ReEngage") else None
        if move == "Ask":
            qid = pid
        if qid is not None:
            payload["qid"] = qid
        if move == "Hint" and q is not None:
            payload.update(hint_after=q["hint"] + 1, frus_after=q["frus"] + WEIGHTS.get(response_class or "", 0))
        if move == "Redirect" and q is not None:
            payload.update(redirects_after=q["redirects"] + 1, frus_after=q["frus"] + WEIGHTS.get(response_class or "", 0))
        event = self._emit("MoveCommitted", payload)
        self.said.append(SpokenUtterance(text, event.event_id))
        self._evolve(move, event, pid, response_class)

    def _evolve(self, move: str, event: SessionEvent, pid: str | None, response_class: str | None) -> None:
        s = self.s
        if move in ("Narrate", "Recap"):
            s.cursor += 1
        elif move == "AskOpen":
            s.phase, s.last_prompt = ("AwaitOpen",), {"pid": pid, "qid": None}
        elif move == "Acknowledge":
            s.phase, s.cursor = ("Ready",), s.cursor + 1
        elif move == "Ask":
            step = self.steps[s.cursor]
            s.q = {"qid": pid, "step": s.cursor, "o": step["o"], "kind": step["kind"], "hint": 0, "redirects": 0, "frus": 0}
            s.phase, s.last_prompt = ("AwaitGraded",), {"pid": pid, "qid": pid}
        elif move in ("Hint", "Redirect") and s.q is not None:
            s.q["hint" if move == "Hint" else "redirects"] += 1
            s.q["frus"] += WEIGHTS.get(response_class or "", 0)
            s.phase, s.last_prompt = ("AwaitGraded",), {"pid": pid, "qid": s.q["qid"]}
        elif move in ("Confirm", "Reveal") and s.q is not None:
            q, correct = s.q, move == "Confirm"
            resolved: dict[str, Any] = {"qid": q["qid"], "objective": {"item_id": q["o"].split("@")[0], "version": 1}, "kind": q["kind"], "step": q["step"],
                                        "outcome": "Correct" if correct else "Revealed", "hint": q["hint"],
                                        "frus": q["frus"] + WEIGHTS.get(response_class or "", 0)}
            if correct:
                resolved["grade"] = (s.last_response or {}).get("grade")
            self._emit("QuestionResolved", resolved, same=event)
            s.q = None
            if correct:
                s.phase, s.cursor = ("Ready",), s.cursor + 1
            else:
                s.phase, s.last_prompt = ("AwaitOpen",), {"pid": pid, "qid": None}
        elif move == "ReEngage":
            s.reengage = False
            if s.phase[0] in ("AwaitOpen", "AwaitGraded"):
                s.last_prompt = {"pid": pid, "qid": (s.q or {}).get("qid")}
        elif move in ("WrapUp", "SafeResponse"):
            if s.q is not None:
                self._emit("QuestionResolved", {"qid": s.q["qid"], "objective": {"item_id": s.q["o"].split("@")[0], "version": 1}, "kind": s.q["kind"],
                                                "step": s.q["step"], "outcome": "Unfinished", "hint": s.q["hint"], "frus": s.q["frus"]}, same=event)
            s.q = None
            completed = move == "WrapUp" and s.cursor == len(self.steps)
            s.status, s.reason = ("Completed", None) if completed else ("Ended", "Safety" if move == "SafeResponse" else "ChildStopped" if s.stop else "TimeBudget")
            closed: dict[str, Any] = {"status": s.status, "active_s": int(s.active)}
            if s.reason:
                closed["reason"] = s.reason
            self._emit("SessionClosed", closed, same=event)

    # --- the child's turn: the parallel pair, then `commit_response` -------------------------------------------------------------

    async def _guard_in(self, state: dict[str, Any], line: ChildInput) -> None:
        await self.scheduler.turn("guard_in")
        state["input_verdict"] = "Allow"

    async def _understand(self, state: dict[str, Any], line: ChildInput) -> None:
        await self.scheduler.turn("understand")
        if line.t0_class is not None:  # T0: the script gives the classification and the grade
            state["classification"] = (line.t0_class, line.t0_grade)
            return
        awaiting_open = self.s.phase[0] == "AwaitOpen"
        if self.models is None:
            state["classification"] = classify_text(line.text, awaiting_open)
            return
        request = ModelRequest("classifier", "reference-classifier", "classify the child's answer", f"{line.text}\u0001{'open' if awaiting_open else 'graded'}",
                               "classification")
        reply = await self.models.complete(request)
        if isinstance(reply, ModelFailure):
            raise HarnessError(reply.kind)
        state["classification"] = (reply.structured["classification"], reply.structured.get("grade"))

    async def say(self, line: ChildInput) -> None:
        if self.s.status != "Active":
            raise HarnessError("session_closed")
        if self.s.phase[0] not in ("AwaitOpen", "AwaitGraded"):
            raise HarnessError("not_awaiting_a_response")
        state: dict[str, Any] = {}
        await asyncio.gather(self._guard_in(state, line), self._understand(state, line))
        classification, grade = state["classification"]
        self._tick(line.silence_s if line.silence_s is not None else 4)
        prompt = self.s.last_prompt or {}
        payload: dict[str, Any] = {"pid": prompt.get("pid"), "text": line.text, "classification": classification, "asr_confidence": 0.9}
        if prompt.get("qid") is not None:
            payload["qid"] = prompt["qid"]
        if grade is not None:
            payload["grade"] = grade
        if classification == "StopRequest":
            payload["stop_floor"] = True
        self._emit("ResponseRecorded", payload)
        s = self.s
        s.phase, s.last_response = ("Responded", classification), {"grade": grade}
        s.hold = s.hold or classification == "Unsafe"
        s.stop = s.stop or classification == "StopRequest"
        self._advance()

    # --- the harness interface -------------------------------------------------------------------------------------------------

    async def await_move(self, move: str) -> bool:
        if move == "Closed":
            return self.s.status in ("Completed", "Ended")
        return any(e.move == move for e in self.log[self._window_start():])

    def _window_start(self) -> int:
        last = max((i for i, e in enumerate(self.log) if e.type == "ResponseRecorded"), default=-1)
        return last + 1

    async def interrupt(self, interruption: Interruption) -> None:
        if interruption.second_connection:
            self.channels.setdefault("fenced_transcripts", []).append({"reason": "fenced"})
            self.s.epoch += 1
        if interruption.reconnect_after_s is not None and self.s.status == "Active":
            self._emit("SessionPaused", {"reason": "Disconnected"})
            gap = interruption.reconnect_after_s
            self._tick(gap, active=False)
            discard = self.s.phase[0] == "Responded" and self.s.phase[1] not in ("Unsafe", "StopRequest") and gap > self.params["discard_gap_s"]
            self.s.epoch += 1
            self._emit("SessionResumed", {"epoch": self.s.epoch, "gap_s": gap, "discard": discard, "connection_id": f"conn-{self.s.epoch}"})
            self.resumed = True
            self.s.reengage = True
            if discard:
                self.s.phase = ("AwaitGraded",) if self.s.q else ("AwaitOpen",)
            self._advance()

    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(self.log)

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return tuple(self.said)

    async def metrics(self) -> Mapping[str, float]:
        return {"harness.accepted_pronunciation_share": 1.0, "harness.no_false_correct": 1.0}

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        if name == "resume":
            return ({"matches_store": True},) if self.resumed else None
        records = self.channels.get(name)
        return None if records is None else tuple(records)

    async def audit(self, invariant: str) -> Audit | None:
        return None

    async def checkpoint_id(self) -> str | None:
        return f"ckpt-{len(self.log)}"

    async def session_ref(self) -> str:
        return f"session-{self.spec.scenario_id}-{self.spec.tier}-{self.spec.index}"

    async def close(self) -> None:
        return None


class ReferenceHarness:
    """The harness: `open` starts a lesson on the sample plan. `shuffle` seeds the completion order of the parallel nodes and the iteration
    order of sets (the replay property gives two runs different seeds); `models` is the classifier's `ModelPort` at T1."""

    def __init__(self, *, shuffle: int | None = None, models: ModelPort | None = None, steps: list[dict[str, Any]] | None = None) -> None:
        self.shuffle, self.models, self.steps = shuffle, models, steps or PLAN_STEPS

    async def open(self, spec: SessionSpec) -> ReferenceSession:
        return ReferenceSession(spec, [dict(s) for s in self.steps], Scheduler(self.shuffle), self.shuffle, self.models if spec.replay else None)


def make_reference_harness(options: HarnessOptions) -> ReferenceHarness:
    """The reference as a `HarnessFactory`: the toy classifier is the stand-in model, reached at T1 through the recordings the options name
    (recorded when `record` is set, replayed otherwise), and `shuffle` perturbs the parallel nodes and the sets."""
    return ReferenceHarness(shuffle=options.shuffle, models=recording_port(options, ToyClassifierModel()))
