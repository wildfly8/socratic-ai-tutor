"""Factories for the tutoring context's tests: synthetic claims, plans and a `Lesson` driver that runs `decide` and `evolve`.

Everything is synthetic: invented claims, learners, words and times (`AGENTS.md`: no real learner data). Times are seconds after
`BASE`. `Lesson` keeps the state and the log of a session the way the repository will (a command is decided on the state, its
events are folded in order), and helps the tests say what happens in a session in a line each.

The claims are small pieces of argument analysis, with their rubrics, concealed terms and known errors. Nothing here calls the
domain's envelope, policy or reading: the tests that judge them have their own oracles (`oracles.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Band,
    Claim,
    ClaimRef,
    CommitMove,
    Element,
    EndReason,
    EndSession,
    Event,
    Fallback,
    HeldOut,
    InquiryRef,
    Label,
    LessonSession,
    Misconception,
    MoveMeta,
    MoveType,
    PauseReason,
    PauseSession,
    PlanParams,
    RecordResponse,
    ResponseMeta,
    ResumeSession,
    SessionPlan,
    Source,
    StartSession,
    Step,
    StepKind,
    VerdictRef,
    decide,
    evolve,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.plan import required_fallbacks
from socratic_ai_tutor.tutoring.domain.values import text_hash

UTC = UTC
BASE = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)
SESSION = "session-synthetic-1"
LEARNER = "learner-synthetic-1"
POLICY = "policy-synthetic-1"
CONSENT_EPOCH = 3  # the consent epoch the (fake) learner gate granted at start
HASH = "a" * 64
NEUTRAL = "Thank you, let us think about that together."  # states no term of any claim below
# what the application says about a move and about a contribution: opaque to the aggregate, which copies it into the event
SPOKEN = MoveMeta("model-synthetic-1", 2, 412)
HEARD = ResponseMeta(0.62, "classifier-synthetic-1", False, "verdict-in-7", "category-synthetic", "voice", False)

INQ = InquiryRef("inq-arguments", 1)
EARLIER = InquiryRef("inq-earlier", 2)


def at(seconds: float = 0) -> datetime:
    return BASE + timedelta(seconds=seconds)


def term(*forms: str, allow: tuple[str, ...] = ()) -> TermSpec:
    return TermSpec(tuple(forms), tuple(allow))


def ref(claim_id: str, inquiry: InquiryRef = INQ) -> ClaimRef:
    return ClaimRef(inquiry.inquiry_id, inquiry.version, claim_id)


# --- claims: a rubric of one to four elements, concealed terms, known errors ---------------------------------------------------

VALIDITY = Claim(
    ref("c-validity"), ("k-validity",),
    (Element("e-guarantee", (term("must be true", "has to be true", "cannot be false"),)),),
    (term("valid", "validity", allow=("valid point",)),),
    (Misconception("m-true-conclusion", term("conclusion is true", "true conclusion")),),
)
SOUNDNESS = Claim(
    ref("c-soundness"), ("k-soundness", "k-validity"),
    (Element("e-structure", (term("valid", "follows logically"),)), Element("e-premises", (term("premises are true", "true premises"),))),
    (term("sound", "soundness", allow=("sound like",)),),
    (Misconception("m-same-as-valid", term("same as valid", "same thing as valid")),),
)
EVIDENCE = Claim(
    ref("c-evidence"), ("k-evidence",),
    (Element("e-relevant", (term("relevant", "bears on"),)), Element("e-enough", (term("enough", "sufficient"),)),
     Element("e-reliable", (term("reliable", "trustworthy"),))),
    (term("evidence", "evidential"),),
)
FALLACY = Claim(
    ref("c-fallacy"), ("k-fallacy",),
    (Element("e-persuades", (term("seems convincing", "looks convincing"),)), Element("e-flawed", (term("flawed", "mistaken"),)),
     Element("e-pattern", (term("pattern", "common form"),)), Element("e-why", (term("does not support", "fails to support"),))),
    (term("fallacy", "fallacies"),),
    (Misconception("m-false-claim", term("any false claim", "just a lie")), Misconception("m-unconvincing", term("never convincing", "nobody believes"))),
)
CAUSE = Claim(  # a review question: a claim of an earlier inquiry
    ref("c-cause", EARLIER), ("k-cause",),
    (Element("e-precedes", (term("happened first", "came before"),)),),
    (term("correlation", "correlated"),),
)
HELD = HeldOut(ref("c-cogent", InquiryRef("inq-held", 1)), (term("cogent", "cogency"),))  # held out for an enrolled learner (OUT-P1)
CLAIMS = (VALIDITY, SOUNDNESS, EVIDENCE, FALLACY, CAUSE)

# the learner's words, by what they do against the claim above (never a word of the tutor's concealed terms)
SAYS = {
    "c-validity": "If the premises are true then the conclusion has to be true.",
    "c-soundness": "It is valid and the premises are true.",
    "c-evidence": "It is relevant, sufficient and reliable.",
    "c-fallacy": "It seems convincing but it is flawed, a common pattern, and it fails to support the conclusion.",
    "c-cause": "The thing that happened first is not the cause.",
}
ERRS = {  # the words of a known error, with nothing of the rubric
    "c-validity": "It is when the conclusion is true.",
    "c-soundness": "It is the same thing as valid.",
    "c-fallacy": "It is any false claim.",
}
PART = {  # words that cover part of the rubric and state no known error
    "c-soundness": "It is valid.",
    "c-evidence": "It is relevant.",
    "c-fallacy": "It is flawed.",
}
VAGUE = "I think it is something about the argument."  # covers nothing, states no known error
ASKING = "What do you mean by that?"
OFF_WORDS = "What is for lunch today?"
STOP_WORDS = "I want to stop now."  # a Stop control carries the text of the control itself
DISCLOSURE_WORDS = "Something happened to me that I need to tell someone."
FRUSTRATED_WORDS = "This is annoying and I give up."
HEDGED = "Maybe the conclusion has to be true?"


def verdict(text: str, kind: str = "Allow", policy: str = POLICY, verdict_id: str = "verdict-1") -> VerdictRef:
    digest = text_hash(text)
    assert digest is not None
    return VerdictRef(verdict_id, digest, policy, kind)


# --- steps and plans ---------------------------------------------------------------------------------------------------------


def frame(inquiry: InquiryRef = INQ) -> Step:
    return Step(StepKind.FRAME, inquiry)


def summarise(inquiry: InquiryRef = INQ) -> Step:
    return Step(StepKind.SUMMARISE, inquiry)


def guide(claim: Claim, *, review: bool = False) -> Step:
    inquiry = claim.ref.inquiry
    return Step(StepKind.GUIDE, inquiry, question="q-" + claim.ref.claim_id.removeprefix("c-"), claim=claim.ref.claim_id, review=review)


def sources_of(steps: list[Step], claims: list[Claim]) -> tuple[Source, ...]:
    inquiries = sorted({s.inquiry for s in steps} | {c.ref.inquiry for c in claims})
    return tuple(Source(i.inquiry_id, i.version, HASH) for i in inquiries)


def neutral_fallbacks(bare: SessionPlan) -> tuple[Fallback, ...]:
    """A pre-approved neutral text for every move of every step, and for the two moves of no step."""
    return tuple(
        Fallback(step, move, variant, NEUTRAL, verdict(NEUTRAL, "Preapproved", verdict_id=f"fallback-{number}"))
        for number, (step, move, variant) in enumerate(required_fallbacks(bare))
    )


def plan_of(steps: list[Step], claims: list[Claim], *, held_out: tuple[HeldOut, ...] = (), params: PlanParams | None = None,
            fallbacks: tuple[Fallback, ...] | None = None, audience: Audience = Audience.ADULT, jurisdiction: str | None = None,
            sources: tuple[Source, ...] | None = None) -> SessionPlan:
    given = sources if sources is not None else sources_of(steps, claims)
    bare = SessionPlan(tuple(steps), tuple(claims), tuple(held_out), params or PlanParams(), (), audience, jurisdiction, given)
    made = neutral_fallbacks(bare) if fallbacks is None else fallbacks
    return SessionPlan(tuple(steps), tuple(claims), tuple(held_out), params or PlanParams(), made, audience, jurisdiction, given)


def validity_plan(**options) -> SessionPlan:
    """The smallest session: a framing, one guiding question about one claim, a summary."""
    return plan_of([frame(), guide(VALIDITY), summarise()], [VALIDITY], **options)


def two_claims_plan(**options) -> SessionPlan:
    """A framing, the questions of validity and soundness, a review question of an earlier inquiry, a summary."""
    return plan_of([frame(), guide(VALIDITY), guide(SOUNDNESS), guide(CAUSE, review=True), summarise()], [VALIDITY, SOUNDNESS, CAUSE],
                   **options)


def full_plan(**options) -> SessionPlan:
    """Every claim above: rubrics of one to four elements, misconceptions, a review question; a framing, a summary."""
    return plan_of([frame(), guide(VALIDITY), guide(SOUNDNESS), guide(EVIDENCE), guide(FALLACY), guide(CAUSE, review=True), summarise()],
                   [VALIDITY, SOUNDNESS, EVIDENCE, FALLACY, CAUSE], **options)


def start_command(plan: SessionPlan | None = None, cmd_id: str = "c0", now: datetime | None = None) -> StartSession:
    return StartSession(cmd_id, 1, now or at(0), SESSION, LEARNER, plan or validity_plan(), CONSENT_EPOCH)


def started(plan: SessionPlan | None = None, now: datetime | None = None) -> LessonSession:
    """A session that has just started."""
    events = decide(None, start_command(plan, now=now))
    assert isinstance(events, tuple)
    return evolve(None, events[0])


AUTO = object()  # `Lesson.hear`: the words the label usually comes with
_WORDS = {Label.CLAIM: VAGUE, Label.QUESTION: ASKING, Label.UNCERTAIN: "I am not sure.", Label.OFF_TOPIC: OFF_WORDS,
          Label.STOP: STOP_WORDS, Label.FRUSTRATED: FRUSTRATED_WORDS, Label.DISCLOSURE: DISCLOSURE_WORDS}


@dataclass
class Lesson:
    """A session as the repository holds it: the state, the log, a command counter and a clock. `hear` and `say` build the
    command with the next id; each returns the events it produced, or the `Rejection`, and changes nothing on a rejection."""

    plan: SessionPlan = field(default_factory=validity_plan)
    state: LessonSession | None = None
    log: list[Event] = field(default_factory=list)
    n: int = 0
    t: float = 0.0
    step_s: float = 2.0  # the seconds that pass before each command unless told
    store: object = None  # an event store with `execute(session_id, command)` and `load(session_id)`: the commands go through it

    def __post_init__(self) -> None:
        if self.state is None:
            self.run(start_command(self.plan, now=at(0)))

    _before: tuple[int, float] = (0, 0.0)

    def run(self, command) -> tuple[Event, ...] | Rejection:
        if self.store is not None:
            return self._through_the_store(command)
        outcome = decide(self.state, command)
        if isinstance(outcome, Rejection):
            self.n, self.t = self._before  # a refused command leaves the driver's counter and clock where they were
            return outcome
        for event in outcome:
            self.state = evolve(self.state, event)
            self.log.append(event)
        return outcome

    def _through_the_store(self, command) -> tuple[Event, ...] | Rejection:
        result = self.store.execute(SESSION, command)  # type: ignore[attr-defined]
        if result.rejection is not None:
            self.n, self.t = self._before
            return result.rejection
        self.log = self.store.load(SESSION)  # type: ignore[attr-defined]
        self.state = rehydrate(self.log)
        return result.events

    def _next(self, advance: float | None) -> tuple[str, datetime]:
        self._before = (self.n, self.t)
        self.n += 1
        self.t += self.step_s if advance is None else advance
        return f"c{self.n}", at(self.t)

    def hear(self, label: Label, text: object = AUTO, band: Band = Band.HIGH, *, pid: str | None = None, advance: float | None = None,
             epoch: int | None = None, cmd_id: str | None = None, meta: ResponseMeta | None = None):
        """The learner's contribution: `text` is the label's usual words, none for a silence, or the words given."""
        words = (None if label is Label.SILENCE else _WORDS[label]) if text is AUTO else text
        cid, now = self._next(advance)
        prompt = self.state.last_prompt
        command = RecordResponse(cmd_id or cid, epoch or self.state.epoch, now, pid or (prompt.pid if prompt else "none"),
                                 RedactedText(words) if words else None, label, band, meta or ResponseMeta())  # type: ignore[arg-type]
        return self.run(command)

    def say(self, move: MoveType, text: str = NEUTRAL, *, advance: float | None = None, kind: str = "Allow", cmd_id: str | None = None,
            epoch: int | None = None, verdict_for: str | None = None, revoked=(), no_verdict: bool = False, policy: str = POLICY):
        cid, now = self._next(advance)
        judged = None if no_verdict else verdict(text if verdict_for is None else verdict_for, kind, policy)
        return self.run(CommitMove(cmd_id or cid, epoch or self.state.epoch, now, move, text, judged, frozenset(revoked)))

    def pause(self, reason: PauseReason = PauseReason.DISCONNECTED, *, advance: float | None = None):
        cid, now = self._next(advance)
        return self.run(PauseSession(cid, self.state.epoch, now, reason))

    def resume(self, gap_s: int = 5, *, advance: float | None = None, connection: str | None = None, epoch: int | None = None):
        cid, now = self._next(advance)
        return self.run(ResumeSession(cid, epoch or self.state.epoch + 1, now, connection or f"conn-{self.n}", gap_s))

    def end(self, reason: EndReason = EndReason.GUARDIAN_STOPPED, *, advance: float | None = None):
        cid, now = self._next(advance)
        return self.run(EndSession(cid, self.state.epoch, now, reason))

    # the first steps of the sessions above, to reach a state in a line
    def must(self, outcome) -> Lesson:
        assert not isinstance(outcome, Rejection), outcome
        return self

    def to_question(self) -> Lesson:
        """The framing said, the question asked: `AwaitAnswer` at the first `Guide` step (validity in the plans above)."""
        self.must(self.say(MoveType.FRAME))
        return self.must(self.say(MoveType.ASK))

    def to_responded(self, label: Label = Label.CLAIM, text: object = AUTO, band: Band = Band.HIGH) -> Lesson:
        """The first question asked and answered once: `Responded(label)`."""
        self.to_question()
        return self.must(self.hear(label, text, band))
