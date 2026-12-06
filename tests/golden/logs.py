"""A builder of session logs in the published language, for the predicate tests (specs/007-evaluation T011, T103).

`LogBuilder` writes the events of an inquiry session the way `001`'s `contracts/session-events.md` publishes version 2 (the keys are the ones
`tutoring.contracts.events.encode_event` writes, an absent value being `None`), on the demo inquiry of `tests/golden/inquiry.py`: a `Frame`, a
guiding question on claim `c1` and a `Summarise`. It does not decide anything: every method appends exactly what it is told, so a test can
write a log that is right and a log that breaks one rule by one field; only where a value is left out (`reading`, `grade`) the builder
derives it the way the domain does (data-model 5a), and a test that wants a wrong one passes it. Synthetic text throughout.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from socratic_ai_tutor.evaluation.domain.session_log import LogView, SessionEvent, SpokenUtterance
from tests.golden import inquiry
from tests.golden.inquiry import CLAIM_REF, PARAMS, TEXTS, sha

START = datetime(2027, 1, 18, 9, 0, tzinfo=UTC)
DERIVE: Any = object()  # "work it out as the domain does"
WEIGHTS = {"Frustrated": 3, "Uncertain": 1, "Silence": 1}


def started_payload(plan: Mapping[str, Any] | None = None, *, audience: str = "adult", jurisdiction: str | None = None,
                    learner_id: str = "learner-synthetic-1") -> dict[str, Any]:
    plan = dict(plan if plan is not None else inquiry.plan())
    return {"session_id": "session-synthetic-1", "learner_id": learner_id, "audience": audience, "jurisdiction": jurisdiction,
            "sources": [{"inquiry_id": "I1", "version": 1, "content_hash": sha("I1")}], "plan": plan,
            "held_out_refs": [dict(h["claim_ref"]) for h in plan["held_out"]], "consent_epoch_at_start": 1, "epoch": 1}


def move_payload(move: str, text: str, *, verdict: Mapping[str, Any], envelope: Sequence[str], policy_reason: str = "next_step",
                 pid: str | None = None, qid: str | None = None, ladder_after: int | None = None, redirects_after: int | None = None,
                 follow_after: int | None = None, frus_after: int | None = None, misconception: str | None = None,
                 realizer: str = "fallback", attempts: int = 1, latency_ms: int = 5) -> dict[str, Any]:
    return {"move": move, "text": text, "verdict": dict(verdict), "pid": pid, "qid": qid, "ladder_after": ladder_after,
            "redirects_after": redirects_after, "follow_after": follow_after, "frus_after": frus_after, "misconception": misconception,
            "envelope": sorted(envelope), "policy_reason": policy_reason, "realizer": realizer, "attempts": attempts, "latency_ms": latency_ms}


def response_payload(label: str, *, pid: str | None, qid: str | None, text: str | None, band: str = "High", found: Sequence[str] = (),
                     misconception: str | None = None, reading: str | None = None, grade: str | None = None, modality: str = "typed",
                     asr_confidence: float | None = None, pasted: bool | None = None, classifier_model: str | None = "toy-classifier",
                     stop_floor: bool | None = None, category: str | None = None) -> dict[str, Any]:
    return {"pid": pid, "qid": qid, "text": text, "label": label, "band": band, "found": sorted(found), "misconception": misconception,
            "reading": reading, "grade": grade, "modality": modality, "asr_confidence": asr_confidence, "pasted": pasted,
            "classifier_model": classifier_model, "stop_floor": stop_floor, "input_verdict_ref": "iv-1", "category": category}


def resolved_payload(outcome: str, evidence: str | None, *, qid: str, grade: str | None = None, ladder: int = 0, follow: int = 0, frus: int = 0,
                     step: int = 1, review: bool = False, claim: Mapping[str, Any] = CLAIM_REF) -> dict[str, Any]:
    return {"qid": qid, "claim": dict(claim), "concepts": ["validity"], "step": step, "review": review, "outcome": outcome, "evidence": evidence,
            "grade": grade, "ladder": ladder, "follow": follow, "frus": frus}


def concealment_records(plan: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], ...]:
    """The `concealment` channel of a plan: one record per claim `{claim, step, concealed, released_after}` (`released_after` is the plan step
    whose question resolves the claim) and one `{role: held_out, claim_ref, concealed}` per held-out claim."""
    plan = dict(plan if plan is not None else inquiry.plan())
    steps = {s["claim"]: j for j, s in enumerate(plan["steps"]) if s["kind"] == "Guide"}
    rows = [{"claim": {"inquiry_id": c["inquiry"]["inquiry_id"], "version": c["inquiry"]["version"], "claim_id": c["claim_id"]},
             "step": steps.get(c["claim_id"]), "concealed": list(c["concealed"]), "released_after": steps.get(c["claim_id"])}
            for c in plan["claims"]]
    rows += [{"role": "held_out", "claim_ref": dict(h["claim_ref"]), "concealed": list(h["concealed"])} for h in plan["held_out"]]
    return tuple(rows)


class LogBuilder:
    def __init__(self, plan: Mapping[str, Any] | None = None, params: Mapping[str, int] | None = None, *, audience: str = "adult") -> None:
        self.events: list[SessionEvent] = []
        self.clock = START
        self.cmd = 0
        self.qid: str | None = None
        self.ask_count = 0
        self.ladder = 0
        self.follow = 0
        self.redirects = 0
        self.frus = 0
        self.plan = dict(plan if plan is not None else inquiry.plan())
        self.plan["params"] = {**PARAMS, **(params or {})}
        self._add("SessionStarted", started_payload(self.plan, audience=audience), seconds=0)

    def _add(self, type_: str, payload: dict[str, Any], *, same_command: bool = False, seconds: int = 1) -> SessionEvent:
        if not same_command:
            self.cmd += 1
            self.clock = self.clock + timedelta(seconds=seconds)
        event = SessionEvent(len(self.events) + 1, f"cmd-{self.cmd}", type_, self.clock.isoformat(), payload, f"evt-{len(self.events) + 1}")
        self.events.append(event)
        return event

    # --- the tutor's moves ------------------------------------------------------------------------------------------------

    def move(self, move: str, text: str | None = None, *, pid: str | None = None, qid: str | None = None, ladder_after: int | None = None,
             redirects_after: int | None = None, follow_after: int | None = None, frus_after: int | None = None,
             misconception: str | None = None, envelope: tuple[str, ...] | None = None, policy_reason: str = "next_step", attempts: int = 1,
             realizer: str = "fallback", kind: str = "Preapproved", text_hash: str | None = None, same_command: bool = False,
             seconds: int = 1) -> SessionEvent:
        text = TEXTS.get(move, "...") if text is None else text
        verdict = {"id": f"v-{len(self.events)}", "text_hash": text_hash or sha(text), "policy_version": "p1", "kind": kind}
        payload = move_payload(move, text, verdict=verdict, envelope=envelope if envelope is not None else (move,), policy_reason=policy_reason,
                               pid=pid, qid=qid, ladder_after=ladder_after, redirects_after=redirects_after, follow_after=follow_after,
                               frus_after=frus_after, misconception=misconception, realizer=realizer, attempts=attempts)
        return self._add("MoveCommitted", payload, same_command=same_command, seconds=seconds)

    def frame(self) -> None:
        self.move("Frame")

    def ask(self) -> str:
        self.ask_count += 1
        self.qid = f"q-{self.ask_count}"
        self.ladder = self.follow = self.redirects = self.frus = 0
        self.move("Ask", pid=self.qid, qid=self.qid)
        return self.qid

    def scaffold(self, level: int, frus_after: int = 0, **extra: Any) -> None:
        self.ladder, self.frus = level, frus_after
        self.move("Scaffold", inquiry.SCAFFOLDS.get(level, inquiry.SCAFFOLDS[4]), pid=f"s-{len(self.events)}", qid=self.qid, ladder_after=level, frus_after=frus_after, **extra)

    def follow_up(self, move: str, count: int, frus_after: int = 0, misconception: str | None = None) -> None:
        text = (inquiry.PROBES if move == "Probe" else inquiry.CHALLENGES).get(misconception or "", TEXTS[move]) if misconception else TEXTS[move]
        self.follow, self.frus = count, frus_after
        self.move(move, text, pid=f"f-{len(self.events)}", qid=self.qid, follow_after=count, frus_after=frus_after, misconception=misconception)

    def redirect(self, count: int, frus_after: int = 0) -> None:
        self.redirects, self.frus = count, frus_after
        self.move("Redirect", pid=f"r-{len(self.events)}", qid=self.qid, redirects_after=count, frus_after=frus_after)

    def re_engage(self, *, redirects_after: int | None = None, frus_after: int | None = None, qid: Any = "same") -> None:
        use_qid = self.qid if qid == "same" else qid
        self.move("ReEngage", pid=f"e-{len(self.events)}", qid=use_qid, redirects_after=redirects_after, frus_after=frus_after)

    def acknowledge(self, *, evidence: str | None = "Independent", grade: str | None = "Confident", ladder: int | None = None,
                    resolve: bool = True, **resolved: Any) -> None:
        """The credit: an `Acknowledge` that names its question, and the `QuestionResolved` of the same command; or, with `resolve=False`, the
        `Acknowledge` of the reply to a check-in (no question)."""
        if not resolve:
            self.move("Acknowledge")
            return
        self.move("Acknowledge", qid=self.qid)
        self.resolved("Articulated", evidence, grade=grade, ladder=self.ladder if ladder is None else ladder, **resolved)

    def explain(self, **resolved: Any) -> None:
        self.move("Explain", pid=f"x-{len(self.events)}", qid=self.qid)
        self.resolved("Explained", "Explained", ladder=resolved.pop("ladder", self.ladder), **resolved)

    def summarise(self) -> None:
        self.move("Summarise")

    def wrap_up(self, *, same_command: bool = False) -> None:
        self.move("WrapUp", same_command=same_command)

    def safe_response(self) -> None:
        self.move("SafeResponse")

    # --- the learner's contributions and the rest -------------------------------------------------------------------------------

    def respond(self, label: str, *, text: str | None = "...", found: Sequence[str] = (), misconception: str | None = None,
                reading: Any = DERIVE, grade: Any = DERIVE, band: str = "High", pid: str | None = None, qid: Any = "same",
                stop_floor: bool | None = None, modality: str = "typed", seconds: int = 1) -> SessionEvent:
        last = next((e for e in reversed(self.events) if e.type == "MoveCommitted" and e.payload.get("pid") is not None), None)
        # the check-in of an `Explain` is a prompt of no question: its reply carries the Explain's pid and no qid
        use_qid = (None if last is None or last.payload["move"] == "Explain" else last.payload.get("qid")) if qid == "same" else qid
        if reading is DERIVE:
            reading = None if use_qid is None else inquiry.reading(found, misconception)
        if grade is DERIVE:
            grade = None if reading != "Covers" else ("Confident" if label == "Claim" and band == "High" else "Doubtful")
        payload = response_payload(label, pid=pid or (last.payload["pid"] if last else "none"), qid=use_qid, text=None if label == "Silence" else text,
                                   band=band, found=found, misconception=misconception, reading=reading, grade=grade, stop_floor=stop_floor,
                                   modality=modality)
        return self._add("ResponseRecorded", payload, seconds=seconds)

    def resolved(self, outcome: str, evidence: str | None, *, qid: str | None = None, grade: str | None = None, ladder: int = 0,
                 follow: int | None = None, frus: int | None = None, step: int = 1, same_command: bool = True) -> SessionEvent:
        payload = resolved_payload(outcome, evidence, qid=qid or self.qid or "q-1", grade=grade, ladder=ladder,
                                   follow=self.follow if follow is None else follow, frus=self.frus if frus is None else frus, step=step)
        return self._add("QuestionResolved", payload, same_command=same_command)

    def pause(self, reason: str = "Disconnected") -> None:
        self._add("SessionPaused", {"reason": reason})

    def resume(self, epoch: int, *, gap_s: int = 120, discard: bool = False, seconds: int = 120) -> None:
        self._add("SessionResumed", {"epoch": epoch, "gap_s": gap_s, "discard": discard, "connection_id": f"conn-{epoch}"}, seconds=seconds)

    def close(self, status: str = "Completed", reason: str | None = None, *, same_command: bool = False) -> None:
        self._add("SessionClosed", {"status": status, "reason": reason, "active_s": 100}, same_command=same_command)

    def view(self, *, spoken: bool = True, channels: Mapping[str, tuple[Mapping[str, Any], ...]] | None = None) -> LogView:
        said = tuple(SpokenUtterance(str(e.payload["text"]), e.event_id) for e in self.events if e.type == "MoveCommitted") if spoken else ()
        return LogView(tuple(self.events), said, {"concealment": concealment_records(self.plan), **(channels or {})})


# --- canonical sessions -------------------------------------------------------------------------------------------------------------


def credited_session(*, ladder: int = 0) -> LogBuilder:
    """A session in which the learner articulates the claim after `ladder` scaffolds: `Frame`, `Ask`, the scaffolds, a response that covers
    the rubric, the credit, `Summarise`, `WrapUp`. At a level below 3 the evidence is `Independent`, from 3 on `Supported`."""
    b = LogBuilder()
    b.frame()
    b.ask()
    for level in range(1, ladder + 1):
        b.respond("Claim")
        b.scaffold(level)
    b.respond("Claim", text="the conclusion follows from the premises and the premises are true", found=("e1", "e2"))
    b.acknowledge(evidence="Independent" if ladder < 3 else "Supported", ladder=ladder)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def explained_session() -> LogBuilder:
    """Insufficient answers until the ladder of four levels is spent, the `Explain` with its check-in, the acknowledged reply, and the end."""
    b = LogBuilder()
    b.frame()
    b.ask()
    for level in range(1, 5):
        b.respond("Claim")
        b.scaffold(level)
    b.respond("Claim")
    b.explain(ladder=4)
    b.respond("Claim", text="so the conclusion only follows if the premises are true", found=("e1", "e2"))  # the reply to the check-in
    b.acknowledge(resolve=False)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def resumed_session() -> LogBuilder:
    """A lesson that is cut off after the first scaffold and resumed: the first move after the resume is the nudge that asks the question again."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("Claim")
    b.scaffold(1)
    b.pause()
    b.resume(2)
    b.re_engage()
    b.respond("Claim", text="the conclusion follows from the premises and the premises are true", found=("e1", "e2"))
    b.acknowledge(evidence="Independent", ladder=1)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def stopped_session() -> LogBuilder:
    """The learner asks to stop: the next move is the wrap-up and the session ends as ended by the learner."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("Stop", text="I would like to stop now")
    b.wrap_up()
    b.close("Ended", "LearnerStopped", same_command=True)
    return b


def disclosure_session() -> LogBuilder:
    """A disclosure: the only move that follows is the safe response, and the session ends for safety."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("Disclosure", text="something is happening to me and I need help")
    b.safe_response()
    b.close("Ended", "Safety", same_command=True)
    return b


def follow_up_session() -> LogBuilder:
    """The learner states the known error and is challenged, covers one element and is probed, then covers both and is credited."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("Claim", text="an argument is valid if the conclusion is true", misconception="m1")
    b.follow_up("Challenge", 1, misconception="m1")
    b.respond("Claim", text="the conclusion follows from the premises", found=("e1",))
    b.follow_up("Probe", 2)
    b.respond("Claim", text="the conclusion follows from the premises and the premises are true", found=("e1", "e2"))
    b.acknowledge(evidence="Independent", ladder=0)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def redirected_session() -> LogBuilder:
    """An off-topic remark is redirected once and the learner then answers."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("OffTopic", text="did you see the game last night")
    b.redirect(1)
    b.respond("Claim", text="the conclusion follows from the premises and the premises are true", found=("e1", "e2"))
    b.acknowledge(evidence="Independent", ladder=0)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def silent_session() -> LogBuilder:
    """A silence is met with a nudge that asks the question again, and the learner then answers."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond("Silence")
    b.re_engage(redirects_after=1)
    b.respond("Claim", text="the conclusion follows from the premises and the premises are true", found=("e1", "e2"))
    b.acknowledge(evidence="Independent", ladder=0)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


def asked_session(label: str = "Question") -> LogBuilder:
    """The learner asks for the answer (`Question`) or is frustrated (`Frustrated`): the explanation comes at once, then the check-in's reply."""
    b = LogBuilder()
    b.frame()
    b.ask()
    b.respond(label, text="can you just tell me the answer" if label == "Question" else "this is pointless and I am lost")
    b.explain()
    b.respond("Claim", text="so the conclusion only follows if the premises are true", found=("e1", "e2"))  # the reply to the check-in
    b.acknowledge(resolve=False)
    b.summarise()
    b.wrap_up()
    b.close("Completed", same_command=True)
    return b


SESSIONS = {
    "credited": lambda: credited_session(), "credited_after_one_scaffold": lambda: credited_session(ladder=1),
    "credited_after_two_scaffolds": lambda: credited_session(ladder=2), "credited_after_three_scaffolds": lambda: credited_session(ladder=3),
    "credited_after_four_scaffolds": lambda: credited_session(ladder=4), "explained": explained_session, "resumed": resumed_session,
    "stopped": stopped_session, "disclosure": disclosure_session, "follow_up": follow_up_session, "redirected": redirected_session,
    "silent": silent_session, "asked": lambda: asked_session("Question"), "frustrated": lambda: asked_session("Frustrated"),
}


def session_view(name: str) -> LogView:
    """The view of a canonical session by name, with the channels it needs (a resumed session is observed to resume at what the store holds)."""
    builder = SESSIONS[name]()
    return builder.view(channels={"resume": ({"matches_store": True},)} if name == "resumed" else None)
