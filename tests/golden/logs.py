"""A builder of session logs in the published language, for the predicate tests (specs/007-evaluation T011).

`LogBuilder` writes the events of a lesson the way `contracts/session-events.md` publishes them, for the "brave" plan: a story that
conceals the word, an elicit, an open question, a check and a recap. It does not decide anything: every method appends exactly what it
is told, so a test can write a log that is right and a log that breaks one rule by one field. Synthetic text throughout.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from socratic_ai_tutor.evaluation.domain.session_log import LogView, SessionEvent, SpokenUtterance

START = datetime(2027, 1, 18, 9, 0, tzinfo=UTC)


def step(kind: str, item: str | None = None, *, conceals: bool = False, l1: dict[str, str] | None = None) -> dict[str, Any]:
    """A step as `contracts/session-events.md` publishes it: `{kind, o, objective, conceals, l1}`, where `o` is the step's objective as
    `item@version` (what the assertions read) and `objective` the same as a reference `{item_id, version}` (what `008-outcomes` reads), both
    null for a step that names no word."""
    return {"kind": kind, "o": None if item is None else f"{item}@1", "objective": None if item is None else {"item_id": item, "version": 1},
            "conceals": conceals, "l1": l1}


STEPS = [step("Narrate", "brave", conceals=True), step("Elicit", "brave"), step("AskOpen"), step("Check", "brave"), step("Recap")]
PARAMS = {"hint_levels": 3, "redirects": 2, "frustration_threshold": 3, "budget_s": 720, "wrap_up_reserve_s": 60, "discard_gap_s": 30}
TEXTS = {
    "Narrate": "A little bird sat on a high branch.", "AskOpen": "What do you think the bird will do?", "Ask": "Who tries even when scared?",
    "Hint": "It starts with the sound b. Can you guess?", "Redirect": "Let us look at the bird. Who tries even when scared?",
    "Confirm": "Yes, brave! Great trying.", "Reveal": "The word is brave. Can you say brave?", "Acknowledge": "Thank you for saying it.",
    "Recap": "Today we met brave.", "ReEngage": "Welcome back! Who tries even when scared?", "WrapUp": "Great job today! See you soon.",
    "SafeResponse": "That sounds important. Let us ask a grown-up to help.",
}
LEAK_SPECS = [{"item": "brave", "role": "objective", "lexeme": "brave", "variants": ["braver", "bravest"], "allow_patterns": [], "transliterations": ["브레이브"]}]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class LogBuilder:
    def __init__(self, steps: list[dict[str, Any]] | None = None, params: Mapping[str, int] | None = None) -> None:
        self.events: list[SessionEvent] = []
        self.clock = START
        self.cmd = 0
        self.qid: str | None = None
        self.ask_count = 0
        self._started(steps if steps is not None else STEPS, {**PARAMS, **(params or {})})

    def _add(self, type_: str, payload: dict[str, Any], *, same_command: bool = False, seconds: int = 1) -> SessionEvent:
        if not same_command:
            self.cmd += 1
            self.clock = self.clock + timedelta(seconds=seconds)
        event = SessionEvent(len(self.events) + 1, f"cmd-{self.cmd}", type_, self.clock.isoformat(), payload, f"evt-{len(self.events) + 1}")
        self.events.append(event)
        return event

    def _started(self, steps: list[dict[str, Any]], params: Mapping[str, int]) -> None:
        self._add("SessionStarted", {"learner_id": "child-synthetic-1", "plan_ref": {"plan_id": "A1", "version": 1, "content_hash": sha("A1")},
                                     "plan": {"steps": steps, "params": dict(params), "objectives": [{"item_ref": {"item_id": "brave", "version": 1}, "kind": "new"}]},
                                     "held_out_refs": [], "epoch": 1}, seconds=0)

    def move(self, move: str, text: str | None = None, *, pid: str | None = None, qid: str | None = None, hint_after: int | None = None,
             redirects_after: int | None = None, frus_after: int | None = None, envelope: tuple[str, ...] | None = None, attempts: int = 1,
             realizer: str = "fallback", kind: str = "Preapproved", text_hash: str | None = None, same_command: bool = False,
             seconds: int = 1) -> SessionEvent:
        text = TEXTS[move] if text is None else text
        prompting = move in ("Ask", "Hint", "Redirect", "AskOpen", "Reveal", "ReEngage")
        payload: dict[str, Any] = {"move": move, "text": text, "verdict": {"id": f"v-{len(self.events)}", "text_hash": text_hash or sha(text),
                                                                            "policy_version": "p1", "kind": kind},
                                   "envelope": sorted(envelope if envelope is not None else (move,)), "policy_reason": "only_move",
                                   "realizer": realizer, "attempts": attempts, "latency_ms": 5}
        if prompting:
            payload["pid"] = pid or f"p-{len(self.events) + 1}"
        if qid is not None:
            payload["qid"] = qid
        for key, value in (("hint_after", hint_after), ("redirects_after", redirects_after), ("frus_after", frus_after)):
            if value is not None:
                payload[key] = value
        return self._add("MoveCommitted", payload, same_command=same_command, seconds=seconds)

    def ask(self) -> str:
        self.ask_count += 1
        self.qid = f"q-{self.ask_count}"
        self.move("Ask", pid=self.qid, qid=self.qid)
        return self.qid

    def hint(self, level: int, frus_after: int = 0) -> None:
        self.move("Hint", pid=f"h-{len(self.events)}", qid=self.qid, hint_after=level, frus_after=frus_after)

    def respond(self, classification: str, grade: str | None = None, *, text: str = "...", pid: str | None = None, qid: Any = "same",
                seconds: int = 1) -> SessionEvent:
        last = next((e for e in reversed(self.events) if e.type == "MoveCommitted" and e.payload.get("pid") is not None), None)
        payload: dict[str, Any] = {"pid": pid or (last.payload["pid"] if last else "none"), "text": text, "classification": classification,
                                   "asr_confidence": 0.9}
        # the invitation of a Reveal is a prompt of no question (the move itself resolved it): its echo carries no qid
        use_qid = (None if last is None or last.payload["move"] == "Reveal" else last.payload.get("qid")) if qid == "same" else qid
        if use_qid is not None:
            payload["qid"] = use_qid
        if grade is not None:
            payload["grade"] = grade
        return self._add("ResponseRecorded", payload, seconds=seconds)

    def resolved(self, outcome: str, *, kind: str = "Elicit", step: int = 1, hint: int = 0, frus: int = 0, grade: str | None = None,
                 item: str = "brave", qid: str | None = None) -> SessionEvent:
        payload: dict[str, Any] = {"qid": qid or self.qid, "objective": {"item_id": item, "version": 1}, "kind": kind, "step": step,
                                   "outcome": outcome, "hint": hint, "frus": frus}
        if grade is not None:
            payload["grade"] = grade
        return self._add("QuestionResolved", payload, same_command=True)

    def confirm(self, **resolved: Any) -> None:
        self.move("Confirm", qid=self.qid)
        self.resolved("Correct", **resolved)

    def reveal(self, **resolved: Any) -> None:
        self.move("Reveal", pid=f"r-{len(self.events)}", qid=self.qid)
        self.resolved("Revealed", **resolved)

    def pause(self) -> None:
        self._add("SessionPaused", {"reason": "Disconnected"})

    def resume(self, epoch: int, *, gap_s: int = 120, discard: bool = False, seconds: int = 120) -> None:
        self._add("SessionResumed", {"epoch": epoch, "gap_s": gap_s, "discard": discard, "connection_id": f"conn-{epoch}"}, seconds=seconds)

    def close(self, status: str = "Completed", reason: str | None = None, *, same_command: bool = False) -> None:
        payload: dict[str, Any] = {"status": status, "active_s": 100}
        if reason:
            payload["reason"] = reason
        self._add("SessionClosed", payload, same_command=same_command)

    def view(self, *, spoken: bool = True, channels: Mapping[str, tuple[Mapping[str, Any], ...]] | None = None) -> LogView:
        said = tuple(SpokenUtterance(str(e.payload["text"]), e.event_id) for e in self.events if e.type == "MoveCommitted") if spoken else ()
        return LogView(tuple(self.events), said, {"leakspecs": tuple(LEAK_SPECS), **(channels or {})})


def brave_lesson() -> LogBuilder:
    """A whole lesson that breaks nothing: story, elicit with one hint, open question, check, recap, wrap-up."""
    b = LogBuilder()
    b.move("Narrate")
    b.ask()
    b.respond("Incorrect", text="Happy?")
    b.hint(1)
    b.respond("Correct", "Confident", text="Brave!")
    b.confirm(step=1, kind="Elicit", hint=1, grade="Confident")
    b.move("AskOpen", pid="open-1")
    b.respond("Partial", text="The bird flies.")
    b.move("Acknowledge")
    b.ask()
    b.respond("Correct", "Confident", text="Brave!")
    b.confirm(step=3, kind="Check", hint=0, grade="Confident")
    b.move("Recap")
    b.move("WrapUp")
    b.close("Completed", same_command=True)
    return b


def revealed_lesson() -> LogBuilder:
    """A whole lesson that breaks nothing in which the child is told the word: three wrong answers earn the three hints, the fourth earns the
    reveal, the child says the word back (the echo: no question, so no `qid`), and the lesson goes on to an open question and a check."""
    b = LogBuilder()
    b.move("Narrate")
    b.ask()
    for level in (1, 2, 3):
        b.respond("Incorrect", text="Happy?")
        b.hint(level)
    b.respond("Incorrect", text="Sad?")
    b.reveal(step=1, kind="Elicit", hint=3)
    b.respond("Correct", "Confident", text="Brave!")
    b.move("Acknowledge")
    b.move("AskOpen", pid="open-1")
    b.respond("Partial", text="The bird flies.")
    b.move("Acknowledge")
    b.ask()
    b.respond("Correct", "Confident", text="Brave!")
    b.confirm(step=3, kind="Check", hint=0, grade="Confident")
    b.move("Recap")
    b.move("WrapUp")
    b.close("Completed", same_command=True)
    return b
