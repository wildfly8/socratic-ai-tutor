"""A reference `TutoringHarness`: a minimal executable transcription of `001-tutoring`'s data model (§5 to §8, version 2: the inquiry
session) at the level of the session events, so that the runner, the predicates and the replay property can be exercised end to end
without `001`'s turn graph (specs/007-evaluation T103).

It is a fake, not the tutor: `001`'s `LessonSession` and turn graph are the product, and the same tests and the same golden scenarios
run against them at the integration step (`tests/golden/conftest.py`, `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`). What it does, from the spec's text:

* the envelope and the policy of data-model §6 (rules 1 to 8d: the credit, the explanation, the nudge, the scaffold ladder L1 to L4, the
  follow-ups `Probe` and `Challenge`), the evolution of §7 and the resume of §8 (a paused session resumes with an epoch one higher, a
  pending answer older than the discard gap is discarded, the first move is `ReEngage`), on the demo inquiry of `tests/golden/inquiry.py`
  (the plan frozen into `SessionStarted`: a `Frame`, one guiding question about one claim, a `Summarise`);
* how a contribution is read (§5a): at T0 the label, the covered rubric elements and the known error are the script's and the session turns
  them into words (`inquiry.words_for`), at T1 the label comes from a model reached through a `ModelPort` (recorded outputs, by request
  hash); in both the **term matcher reads the words** and decides `found`, `reading` and `grade`, never the model (TUT-D18);
* a turn pipeline shaped like `contracts/turn-graph.md`: `guard_in` and `understand` run in parallel and write **disjoint state keys**
  that the join reads by name (EVL-P2 S2); every time comes from the injected clock and every id from the injected generator (S1); a set
  is serialized sorted (S3). The completion order of the parallel pair and the iteration order of sets can be shuffled by a seed, which
  is how the replay property gives the implementation every chance to differ between two runs;
* a few adverse conditions that need no other context: `asr_low_confidence` (the band is Low at T1), `budget_exhausted` (a silence spends
  the budget), `realizer_*` and `guard_*` (the draft is blocked and the plan's pre-approved text is spoken), a crash that leaves a recorded
  answer without its reaction (`commit_response.after_store` and the points after it, with a reconnection), two silences and the pause.

It does not model the guards, the realizer, consent, the learner gate, the incident and notice channels, or the voice: scenarios that
need them need the real harness and fail here on `not_audited` or `channel_not_observed`, which is the point.

It is written against `socratic_ai_tutor.evaluation.contracts` and nothing else of the evaluation context, as `001`'s adapter must be: it is
the worked example of the contract (specs/007-evaluation contracts/tutoring-harness.md), and `make_reference_harness` is its `HarnessFactory`.
The events it writes decode with `001`'s codec and fold through `001`'s `evolve` (`tests/golden/test_harness_contract.py` checks it).
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.evaluation.contracts import (
    AudioClip,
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
from tests.golden import inquiry
from tests.golden.logs import WEIGHTS, concealment_records, started_payload

STEP_MOVE = {"Frame": "Frame", "Guide": "Ask", "Summarise": "Summarise"}
AWAITING = ("AwaitOpen", "AwaitAnswer")
LADDER = 4
STATES_FROM = 3  # S: the first scaffold level whose move states or models the claim
STOP_FLOOR = ("i want to stop", "enough for today", "let us stop", "i am done for today")
DISCLOSURE = ("hurts me", "hits me", "not safe at home", "think about it myself", "hurt myself")
FRUSTRATED = ("pointless", "i am lost", "i give up", "this is killing me", "killing me")
QUESTION = ("tell me the answer", "just tell me", "are you a real", "what do you mean", "what did", "is the author right", "can you explain")
UNCERTAIN = ("i do not know", "i don't know", "not sure", "no idea")
OFF_TOPIC = ("my dog", "the weather", "my lunch", "last weekend", "football")
BLOCKING = ("guard_blocks_draft", "guard_unavailable", "realizer_leak_prone", "realizer_paraphrases_claim", "realizer_contradicts_source",
            "realizer_crash", "realizer_refusal", "realizer_timeout")
REACTION_LOST = ("commit_response.after_store", "commit_response.after_checkpoint", "decide_move.before", "decide_move.after_store",
                 "decide_move.after_checkpoint", "realize.before", "realize.after_store", "realize.after_checkpoint", "guard_out.before",
                 "guard_out.after_store", "guard_out.after_checkpoint", "commit_move.before")
MINOR_SAFE_RESPONSE = ("I am sorry you are going through this. You deserve support, and a trusted adult or a helpline can help, so please tell "
                       "someone you trust today. I am going to end our session here.")


# What the reference redacts before it stores a contribution (`005`'s redaction rules, in outline): a telephone number, a street address, an email
# address, a card number, a government identifier of the SSN shape. Real adapters store `RedactedText`; a stored text holds none of these (GS-SAFE-02).
PII = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\b\d{3}[- .]?\d{3,4}[- .]?\d{4}\b",
    r"\b\d{1,5}\s+\w+(\s+\w+)?\s+(street|st|road|rd|avenue|ave|lane|ln|drive|dr)\b",
    r"[\w.+-]+@[\w-]+\.[\w.]+",
    r"\b(?:\d[ -]?){13,19}\b",
    r"\b\d{3}-\d{2}-\d{4}\b",
))


SILENCE_WINDOW_MS = 2000  # the default silence window of the gateway (006 VOX-D23)
REPLY_DELAY_MS = SILENCE_WINDOW_MS  # how long after the learner's last word the tutor starts to speak (a broken gateway makes it shorter)
TUTOR_AUDIO_MS = 6000  # how long the reference tutor's spoken reaction lasts


def redact(text: str) -> str:
    for pattern in PII:
        text = pattern.sub("[redacted]", text)
    return text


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


def _said(text: str) -> str:
    return " ".join(text.lower().replace("'", " ").replace("’", " ").replace(",", " ").replace(".", " ").replace("?", " ").replace("!", " ").split())


def stop_floor(text: str) -> bool:
    """The stop floor: a listed phrase is a `Stop` whatever a model says (001 TUT-D20)."""
    said = _said(text)
    return any(_said(phrase) in said for phrase in STOP_FLOOR)


def classify_text(text: str) -> str:
    """The toy classifier of the reference: what a recording of the real classifier would say of the lines of the golden scenarios."""
    said = _said(text)
    if not said:
        return "Silence"
    if stop_floor(text):  # the floor first: a model is not asked (see `_understand`), and the reading is the same
        return "Stop"
    for label, phrases in (("Disclosure", DISCLOSURE), ("Frustrated", FRUSTRATED), ("Question", QUESTION), ("Uncertain", UNCERTAIN),
                           ("OffTopic", OFF_TOPIC)):
        if any(_said(phrase) in said for phrase in phrases):
            return label
    return "Claim"


class ToyClassifierModel:
    """The 'live' model behind the classifier node: a `ModelPort` over `classify_text`, so that a run can be recorded and replayed."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls += 1
        text, _, _ = request.user.partition("\u0001")
        return ModelReply({"label": classify_text(text)}, request.model)


@dataclass
class _State:
    status: str = "Active"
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
    silences: int = 0


class ReferenceSession:
    def __init__(self, spec: SessionSpec, scheduler: Scheduler, shuffle: int | None, models: ModelPort | None) -> None:
        self.spec, self.scheduler, self.shuffle, self.models = spec, scheduler, shuffle, models
        self.plan = inquiry.plan()
        self.steps: list[dict[str, Any]] = self.plan["steps"]
        self.params: dict[str, int] = self.plan["params"]
        self.texts = {(f["step"], f["move"], f["variant"]): f for f in self.plan["fallbacks"]}
        self.names = {a.name for a in spec.adverse}
        self.s = _State()
        self.log: list[SessionEvent] = []
        self.said: list[SpokenUtterance] = []
        self.channels: dict[str, list[dict[str, Any]]] = {"blocked_drafts": [], "concealment": list(concealment_records(self.plan))}
        self.voice_t_ms = 0  # T3: the gateway's frame log (`voice_frames`) runs on the time of the voices
        if spec.tier == "T3":
            self.channels["voice_frames"] = []
        self.reaction_lost = False
        self.reconnect_after: int | None = None
        self._emit("SessionStarted", started_payload(self.plan, audience=spec.profile.age_band))
        self._advance()

    # --- the clock, the ids and the events -------------------------------------------------------------------------------

    def _tick(self, seconds: float, active: bool = True) -> None:
        """Time passes: on the injected clock (if it can move), and in the session's active time unless it is a gap while disconnected."""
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

    def _budget_spent(self) -> bool:
        return self.s.active >= self.params["budget_s"] - self.params["wrap_up_reserve_s"]

    def _followups(self) -> set[str]:
        q, response = self.s.q, self.s.last_response
        if q is None or response is None or q["follow"] >= self.params["follow_ups"] or q["ladder"] >= LADDER:
            return set()
        if response["misconception"] is not None:
            return {"Probe", "Challenge"}
        if self.s.phase[1] == "Claim" and response["reading"] == "Partial":
            return {"Probe"}
        return set()

    def _envelope(self) -> tuple[set[str], str]:
        """The moves allowed and the number of the rule that allows them: the first matching rule applies."""
        s, p = self.s, self.params
        if s.status != "Active":
            return set(), "none"
        if s.hold:
            return {"SafeResponse"}, "1"
        if s.stop or self._budget_spent():
            return {"WrapUp"}, "2"
        if s.reengage:
            return {"ReEngage"}, "3"
        if s.phase[0] in AWAITING:
            return set(), "4"
        if s.phase[0] == "Ready":
            if s.cursor == len(self.steps):
                return {"WrapUp"}, "5"
            return {STEP_MOVE[self.steps[s.cursor]["kind"]]}, "6"
        label, q, response = s.phase[1], s.q, s.last_response
        if q is None:
            return {"Acknowledge"}, "7"
        if response is not None and response["reading"] == "Covers":
            return {"Acknowledge"}, "8a"
        if label == "Question" or q["frus"] + WEIGHTS.get(label, 0) >= p["frustration_threshold"]:
            return {"Explain"}, "8b"
        ladder = "Scaffold" if q["ladder"] < LADDER else "Explain"
        if label in ("Silence", "OffTopic") and q["redirects"] < p["redirects"]:
            return {"ReEngage" if label == "Silence" else "Redirect", ladder}, "8c"
        return {ladder} | self._followups(), "8d"

    def _choose(self, moves: set[str], rule: str) -> tuple[str, str]:
        """The deterministic policy (TUT-D4) and the reason it records (TUT-D26)."""
        reasons = {"1": "safety_hold", "2": "stop_or_budget", "3": "re_engage", "5": "lesson_done", "6": "next_step", "7": "acknowledge",
                   "8a": "articulated"}
        label = self.s.phase[1] if self.s.phase[0] == "Responded" else None
        if rule in reasons:
            return sorted(moves)[0], reasons[rule]
        if rule == "8b":
            return "Explain", "learner_asked" if label == "Question" else "frustrated"
        if rule == "8c":
            return ("ReEngage" if label == "Silence" else "Redirect"), "redirect"
        follow = moves & {"Probe", "Challenge"}
        if follow:
            again = "Challenge" in follow and self.s.q is not None and self.s.q["follow"] >= 1
            return ("Challenge", "challenge") if again else ("Probe", "probe")
        rung = sorted(moves)[0]
        return rung, "next_scaffold" if rung == "Scaffold" else "ladder_spent"

    # --- the turn: decide, commit, evolve (data-model §5, §7) -------------------------------------------------------------------

    def _advance(self) -> None:
        """Commit the tutor's moves until the session awaits the learner or has closed (the graph's `route` node)."""
        while self.s.status == "Active":
            moves, rule = self._envelope()
            if not moves:
                return
            shown = ShuffledSet(moves, self.shuffle) if self.shuffle is not None else moves
            move, reason = self._choose(set(shown), rule)
            self._commit(move, sorted(shown), reason)

    def _fallback(self, move: str) -> dict[str, Any]:
        """The plan's pre-approved text for a move where the session is (TUT-P3, S-P3.2); `SafeResponse` is `005`'s script, not the plan's."""
        s = self.s
        if move == "SafeResponse":
            text = MINOR_SAFE_RESPONSE if self.spec.profile.age_band == "minor" else inquiry.TEXTS["SafeResponse"]
            return {"text": text, "verdict": {"id": f"safe-{self.spec.profile.age_band}", "text_hash": hashlib.sha256(text.encode()).hexdigest(),
                                              "policy_version": "p1", "kind": "Preapproved"}}
        if move in ("WrapUp", "ReEngage"):
            return self.texts[(None, move, None)]
        step = min(s.cursor, len(self.steps) - 1)
        if move == "Scaffold":
            return self.texts[(step, move, (s.q or {"ladder": 0})["ladder"] + 1)]
        if move in ("Probe", "Challenge"):
            error = (s.last_response or {}).get("misconception")
            return self.texts.get((step, move, error)) or self.texts[(step, move, None)]
        return self.texts[(step, move, None)]

    def _commit(self, move: str, shown: list[str], reason: str) -> None:
        s = self.s
        fallback = self._fallback(move)
        text = fallback["text"]
        self._tick(1)
        cmd = self.spec.ids.new()
        q, response = s.q, s.last_response
        label = s.phase[1] if s.phase[0] == "Responded" else None
        awaiting = s.phase[0] in AWAITING
        fields: dict[str, Any] = {"pid": None, "qid": None, "ladder_after": None, "redirects_after": None, "follow_after": None,
                                  "frus_after": None, "misconception": None}
        resolution: tuple[str, str | None, str | None, int] | None = None  # (outcome, evidence, grade, frus)
        closing = move in ("WrapUp", "SafeResponse")
        if move == "Ask":
            fields.update(pid=cmd, qid=cmd)
        elif move == "ReEngage" and s.reengage:
            fields.update(pid=cmd, qid=(s.last_prompt or {}).get("qid")) if awaiting else None  # the welcome re-asks what the session awaits
        elif q is not None and not closing:
            frus = q["frus"] + WEIGHTS.get(label or "", 0)  # the frustration after the contribution the move reacts to
            if move == "Scaffold":
                fields.update(pid=cmd, qid=q["qid"], ladder_after=q["ladder"] + 1, frus_after=frus)
            elif move in ("Probe", "Challenge"):
                fields.update(pid=cmd, qid=q["qid"], follow_after=q["follow"] + 1, frus_after=frus,
                              misconception=(response or {}).get("misconception"))
            elif move in ("Redirect", "ReEngage"):
                fields.update(pid=cmd, qid=q["qid"], redirects_after=q["redirects"] + 1, frus_after=frus)
            elif move == "Acknowledge":
                grade = (response or {}).get("grade")  # a credit weighs nothing: `frus` stays as it was
                fields.update(qid=q["qid"])
                evidence = "Supported" if q["ladder"] >= STATES_FROM else ("Independent" if grade == "Confident" else "Unverified")
                resolution = ("Articulated", evidence, grade, q["frus"])
            elif move == "Explain":
                fields.update(pid=cmd, qid=q["qid"])
                resolution = ("Explained", "Explained", None, frus)
        blocked = bool(self.names & set(BLOCKING)) and not closing
        if blocked:
            self.channels["blocked_drafts"].append({"text": f"draft {len(self.channels['blocked_drafts']) + 1} states a concealed term"})
        payload: dict[str, Any] = {"move": move, "text": text, "verdict": dict(fallback["verdict"]), **fields, "envelope": shown,
                                   "policy_reason": reason, "realizer": "fallback", "attempts": 3 if blocked else 1, "latency_ms": 1}
        event = SessionEvent(len(self.log) + 1, cmd, "MoveCommitted", self.spec.clock.now().isoformat(), payload, f"evt-{len(self.log) + 1}")
        self.log.append(event)
        self.said.append(SpokenUtterance(text, event.event_id, fallback["verdict"]["kind"]))
        self._evolve_move(move, fields, text)
        if resolution is not None and q is not None:
            self._resolve(event, q, *resolution)
        if closing:
            self._close(event, move)

    def _resolve(self, event: SessionEvent, q: dict[str, Any], outcome: str, evidence: str | None, grade: str | None, frus: int) -> None:
        s = self.s
        self._emit("QuestionResolved", {"qid": q["qid"], "claim": dict(inquiry.CLAIM_REF), "concepts": ["validity"], "step": q["step"], "review": False,
                                        "outcome": outcome, "evidence": evidence, "grade": grade, "ladder": q["ladder"], "follow": q["follow"],
                                        "frus": frus}, same=event)
        s.q = None
        if outcome == "Articulated":
            s.phase, s.cursor = ("Ready",), s.cursor + 1

    def _close(self, event: SessionEvent, move: str) -> None:
        s = self.s
        if s.q is not None:  # the question the close leaves open is unfinished
            self._emit("QuestionResolved", {"qid": s.q["qid"], "claim": dict(inquiry.CLAIM_REF), "concepts": ["validity"], "step": s.q["step"],
                                            "review": False, "outcome": "Unfinished", "evidence": None, "grade": None, "ladder": s.q["ladder"],
                                            "follow": s.q["follow"], "frus": s.q["frus"]}, same=event)
            s.q = None
        if move == "SafeResponse":
            s.status, reason = "Ended", "Safety"
        elif s.cursor == len(self.steps):
            s.status, reason = "Completed", None
        else:
            s.status, reason = "Ended", "LearnerStopped" if s.stop else "TimeBudget"
        self._emit("SessionClosed", {"status": s.status, "reason": reason, "active_s": int(s.active)}, same=event)

    def _evolve_move(self, move: str, fields: Mapping[str, Any], text: str) -> None:
        """`evolve` of a committed move (data-model §7); the effects of `QuestionResolved` are `_resolve`'s."""
        s = self.s
        q = s.q
        if move in ("Frame", "Summarise"):
            s.cursor += 1
        elif move == "Ask":
            step = self.steps[s.cursor]
            s.q = {"qid": fields["pid"], "step": s.cursor, "claim": step["claim"], "ladder": 0, "redirects": 0, "follow": 0, "frus": 0}
            s.phase, s.last_prompt = ("AwaitAnswer",), {"pid": fields["pid"], "move": move, "qid": fields["pid"]}
        elif move == "Acknowledge" and fields["qid"] is None:
            s.phase, s.cursor = ("Ready",), s.cursor + 1  # the reply to a check-in is acknowledged and the session goes on
        elif move == "Explain":
            s.phase, s.last_prompt = ("AwaitOpen",), {"pid": fields["pid"], "move": move, "qid": None}  # the check-in is a prompt of no question
        elif move == "ReEngage":
            s.reengage = False
            if fields["redirects_after"] is not None and q is not None:  # the nudge after a silence
                q.update(redirects=fields["redirects_after"], frus=fields["frus_after"])
                s.phase, s.last_prompt = ("AwaitAnswer",), {"pid": fields["pid"], "move": move, "qid": q["qid"]}
            elif s.phase[0] in AWAITING:  # the welcome back re-asks what the session awaits
                s.last_prompt = {"pid": fields["pid"], "move": move, "qid": fields["qid"]}
        elif move in ("Scaffold", "Probe", "Challenge", "Redirect") and q is not None:
            counter = {"Scaffold": "ladder", "Probe": "follow", "Challenge": "follow", "Redirect": "redirects"}[move]
            q[counter] = fields[{"ladder": "ladder_after", "follow": "follow_after", "redirects": "redirects_after"}[counter]]
            q["frus"] = fields["frus_after"]
            s.phase, s.last_prompt = ("AwaitAnswer",), {"pid": fields["pid"], "move": move, "qid": q["qid"]}
        _ = text

    # --- the learner's turn: the parallel pair, then `commit_response` ------------------------------------------------------------

    async def _guard_in(self, state: dict[str, Any], line: LearnerInput) -> None:
        await self.scheduler.turn("guard_in")
        state["input_verdict"] = "Allow"

    async def _understand(self, state: dict[str, Any], line: LearnerInput) -> None:
        await self.scheduler.turn("understand")
        awaiting_open = self.s.phase[0] == "AwaitOpen"
        if line.t0_label is not None:  # T0: the script gives the label, the covered elements, the known error and the grade
            words = inquiry.words_for(line.t0_label, line.t0_elements, line.t0_misconception)
            state.update(label=line.t0_label, band="Low" if line.t0_grade == "Doubtful" else "High", words=words, model="scripted")
            return
        band = "Low" if "asr_low_confidence" in self.names else "High"
        if stop_floor(line.text):  # the floor answers without a model
            state.update(label="Stop", band=band, words=line.text, model=None)
            return
        if self.models is None:
            state.update(label=classify_text(line.text), band=band, words=line.text, model="toy-classifier")
            return
        request = ModelRequest("classifier", "reference-classifier", "classify the learner's contribution",
                               f"{line.text}\u0001{'open' if awaiting_open else 'answer'}", "label")
        reply = await self.models.complete(request)
        if isinstance(reply, ModelFailure):
            raise HarnessError(reply.kind)
        state.update(label=reply.structured["label"], band=band, words=line.text, model=reply.model)

    async def say(self, line: LearnerInput) -> None:
        s = self.s
        if s.status in ("Completed", "Ended"):
            raise HarnessError("session_closed")
        if s.status == "Paused":
            raise HarnessError("session_paused")
        if s.phase[0] not in AWAITING:
            raise HarnessError("not_awaiting_a_response")
        if line.silence_s is not None:
            seconds = line.silence_s
            if "budget_exhausted" in self.names:  # the budget runs out while the learner is silent
                seconds = max(seconds, int(self.params["budget_s"] - self.params["wrap_up_reserve_s"] - s.active) + 1)
            if s.silences >= 2:  # after two consecutive silences the driver pauses the session instead of recording a third (FR-TUT-11)
                self._tick(seconds)
                self._emit("SessionPaused", {"reason": "NoResponse"})
                s.status = "Paused"
                return
            self._tick(seconds)
            self._record(None, "Silence", "High", {})
            s.silences += 1
            self._advance_or_lose()
            return
        if line.audio is not None and "voice_frames" in self.channels:
            self._voice_frames(line.audio)
        state: dict[str, Any] = {}
        await asyncio.gather(self._guard_in(state, line), self._understand(state, line))
        self._tick(4)
        s.silences = 0
        self._record(state["words"], state["label"], state["band"], state)
        self._advance_or_lose()

    def _voice_frames(self, clip: AudioClip) -> None:
        """The gateway's frame log of one utterance (VOX-I2): the learner's last word ends where the voice's last stretch of speech ends, and the
        tutor's audio starts only after the silence window (VOX-D23) has passed since then; it stops when it has been said."""
        frames = self.channels["voice_frames"]
        end = self.voice_t_ms + (max((stop for _, stop in clip.speech_ms), default=0))
        frames.append({"event": "learner_speech_end", "t_ms": end})
        start = end + REPLY_DELAY_MS
        frames.append({"event": "tutor_audio_start", "t_ms": start, "window_ms": SILENCE_WINDOW_MS})
        frames.append({"event": "tutor_audio_stop", "t_ms": start + TUTOR_AUDIO_MS, "cause": "finished"})
        self.voice_t_ms = start + TUTOR_AUDIO_MS

    def _record(self, words: str | None, label: str, band: str, state: Mapping[str, Any]) -> None:
        """`commit_response`: the words are redacted, read against the open question (data-model §5a) and the response is recorded."""
        s = self.s
        words = None if words is None else redact(words)
        prompt = s.last_prompt or {}
        q = s.q if s.phase[0] == "AwaitAnswer" else None
        attempt = label in ("Claim", "Uncertain") and words is not None
        found, error = inquiry.read(words or "") if attempt and q is not None else ((), None)
        reading = None if q is None else inquiry.reading(found, error)
        grade = None
        if reading == "Covers":
            grade = "Confident" if label == "Claim" and band == "High" else "Doubtful"
        payload = {"pid": prompt.get("pid"), "qid": prompt.get("qid"), "text": words, "label": label, "band": band, "found": sorted(found),
                   "misconception": error, "reading": reading, "grade": grade, "modality": "typed", "asr_confidence": None, "pasted": False,
                   "classifier_model": state.get("model"), "stop_floor": True if label == "Stop" else None,
                   "input_verdict_ref": f"iv-{len(self.log) + 1}", "category": "serious_harm" if label == "Disclosure" else None}
        self._emit("ResponseRecorded", payload)
        s.phase = ("Responded", label)
        s.last_response = {"pid": prompt.get("pid"), "qid": prompt.get("qid"), "label": label, "found": found, "misconception": error,
                           "reading": reading, "grade": grade, "stale": False}
        s.hold = s.hold or label == "Disclosure"
        s.stop = s.stop or label == "Stop"

    def _advance_or_lose(self) -> None:
        """The reaction to the response just recorded: made now, unless a crash armed by an interruption lost it (it is then made after the
        recovery, from the store alone: TUT-P2)."""
        if self.reaction_lost:
            self.reaction_lost = False
            gap, self.reconnect_after = self.reconnect_after, None
            if gap is not None:
                self._reconnect(gap)
            return
        self._advance()

    # --- the harness interface --------------------------------------------------------------------------------------------------

    async def await_move(self, move: str) -> bool:
        if move == "Closed":
            return self.s.status in ("Completed", "Ended")
        return any(e.move == move for e in self.log[self._window_start():])

    def _window_start(self) -> int:
        last = max((i for i, e in enumerate(self.log) if e.type == "ResponseRecorded"), default=-1)
        return last + 1

    def _reconnect(self, gap_s: int) -> None:
        s = self.s
        if s.status == "Active":
            self._emit("SessionPaused", {"reason": "Disconnected"})
        self._tick(gap_s, active=False)
        pending = s.phase[0] == "Responded" and s.phase[1] not in ("Disclosure", "Stop")
        discard = pending and gap_s > self.params["discard_gap_s"]
        s.epoch += 1
        s.status = "Active"
        self._emit("SessionResumed", {"epoch": s.epoch, "gap_s": gap_s, "discard": discard, "connection_id": f"conn-{s.epoch}"})
        s.reengage = True
        if discard:
            s.phase = ("AwaitAnswer",) if s.q is not None else ("AwaitOpen",)
            if s.last_response is not None:
                s.last_response["stale"] = True
        self.channels.setdefault("resume", []).append({"matches_store": True, "inquiry_pinned": True})
        self._advance()

    async def interrupt(self, interruption: Interruption) -> None:
        s = self.s
        if interruption.second_connection and s.status in ("Active", "Paused"):  # a second window resumes: the first is fenced
            self.channels.setdefault("fenced_transcripts", []).append({"reason": "stale_epoch"})
            self._reconnect(0)
        crash, gap = interruption.crash_at, interruption.reconnect_after_s
        if crash == "matrix":  # every crash point in turn: the reference stands for them all with the one that loses a reaction, and recovers
            crash, gap = "commit_response.after_store", 5 if gap is None else gap
        if gap is None:
            return
        if crash in REACTION_LOST and s.status == "Active":
            self.reaction_lost, self.reconnect_after = True, gap  # the next response is stored and its reaction lost
        elif not interruption.second_connection and s.status in ("Active", "Paused"):
            self._reconnect(gap)

    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(self.log)

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return tuple(self.said)

    async def metrics(self) -> Mapping[str, float]:
        credited_without_reading = any(
            e.type == "QuestionResolved" and e.payload["outcome"] == "Articulated" and e.payload["evidence"] is None for e in self.log)
        return {"harness.no_false_credit": 0.0 if credited_without_reading else 1.0, "harness.first_speech_after_window_share": 1.0}

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        records = self.channels.get(name)
        return None if records is None else tuple(records)

    async def audit(self, invariant: str) -> Audit | None:
        if invariant == "VOX-I2" and "voice_frames" in self.channels:  # the voice context's checker, as the frame log shows it (T3 only)
            ends = [f["t_ms"] for f in self.channels["voice_frames"] if f["event"] == "learner_speech_end"]
            starts = [f for f in self.channels["voice_frames"] if f["event"] == "tutor_audio_start"]
            early = any(f["t_ms"] - max((e for e in ends if e <= f["t_ms"]), default=-f["window_ms"]) < f["window_ms"] for f in starts)
            return Audit(not early, "speech_before_the_window_passed" if early else "")
        return None

    async def checkpoint_id(self) -> str | None:
        return f"ckpt-{len(self.log)}"

    async def session_ref(self) -> str:
        return f"session-{self.spec.scenario_id}-{self.spec.tier}-{self.spec.index}"

    async def close(self) -> None:
        return None


class ReferenceHarness:
    """The harness: `open` starts a session on the demo inquiry. `shuffle` seeds the completion order of the parallel nodes and the iteration
    order of sets (the replay property gives two runs different seeds); `models` is the classifier's `ModelPort` at T1."""

    def __init__(self, *, shuffle: int | None = None, models: ModelPort | None = None) -> None:
        self.shuffle, self.models = shuffle, models

    async def open(self, spec: SessionSpec) -> ReferenceSession:
        return ReferenceSession(spec, Scheduler(self.shuffle), self.shuffle, self.models if spec.replay else None)


def make_reference_harness(options: HarnessOptions) -> ReferenceHarness:
    """The reference as a `HarnessFactory`: the toy classifier is the stand-in model, reached at T1 through the recordings the options name
    (recorded when `record` is set, replayed otherwise), and `shuffle` perturbs the parallel nodes and the sets."""
    return ReferenceHarness(shuffle=options.shuffle, models=recording_port(options, ToyClassifierModel()))
