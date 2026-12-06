"""Hypothesis strategies for the tutoring context's property tests: plans, histories, J-states and commands (specs/001-tutoring T110).

A `History` plays a session by the *reference* (`oracles.events_ref` and `oracles.RefFold`), never by `decide` or `evolve`, so a
generated state is a function of the spec and not of the code under test. `histories` draws random legal sessions of any plan;
`j_states` draws the state of such a history and perturbs the fields that the J of one invariant does not constrain (the `WILD`
groups), keeping a perturbed state only when the oracle's J holds of it: such states satisfy J without being reachable, which is what
`pt-step` is about (docs/implementing-a-context.md). `commands` draws any command for a state, valid or not.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache

from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import states
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Band,
    Claim,
    CommitMove,
    EndReason,
    EndSession,
    Event,
    Label,
    LessonSession,
    MoveType,
    PauseReason,
    PauseSession,
    PlanParams,
    RecordResponse,
    ResponseMeta,
    ResumeSession,
    SessionPlan,
    SessionStarted,
    Status,
    Step,
)
from socratic_ai_tutor.tutoring.domain.values import AWAIT_ANSWER, AWAIT_OPEN, READY, responded
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import (
    ASKING,
    CAUSE,
    CONSENT_EPOCH,
    DISCLOSURE_WORDS,
    EVIDENCE,
    FALLACY,
    FRUSTRATED_WORDS,
    HEARD,
    HELD,
    LEARNER,
    NEUTRAL,
    OFF_WORDS,
    SESSION,
    SOUNDNESS,
    SPOKEN,
    STOP_WORDS,
    VAGUE,
    VALIDITY,
    at,
    frame,
    guide,
    plan_of,
    summarise,
    verdict,
)

L, M = Label, MoveType
POOL = (VALIDITY, SOUNDNESS, EVIDENCE, FALLACY)
GAPS = (0, 5, 29, 30, 31, 100, 90_000)
STEP_SECONDS = (0, 1, 2, 3, 5)
LABEL_WEIGHTS = {L.CLAIM: 7, L.QUESTION: 2, L.UNCERTAIN: 3, L.OFF_TOPIC: 2, L.STOP: 1, L.FRUSTRATED: 2, L.DISCLOSURE: 1, L.SILENCE: 2}
OPEN_LABELS = (L.CLAIM, L.QUESTION, L.UNCERTAIN, L.OFF_TOPIC, L.FRUSTRATED, L.SILENCE)  # a contribution that does not end the session


# --- words -----------------------------------------------------------------------------------------------------------------------


def first_form(spec) -> str:
    return spec.forms[0]


def words_for(claim: Claim | None, kind: str) -> str:
    """The learner's words against `claim`: every element of its rubric (`all`), the first only (`some`), a known error (`error`), all of
    the rubric and an error (`both`), or nothing in particular (`vague`)."""
    if claim is None or kind == "vague":
        return VAGUE
    elements = [first_form(e.accepts[0]) for e in claim.rubric]
    error = first_form(claim.misconceptions[0].trigger) if claim.misconceptions else None
    if kind == "all":
        return "It is " + " and ".join(elements) + "."
    if kind == "some":
        return "It is " + elements[0] + "."
    if kind == "error":
        return "It is " + (error or "unclear") + "."
    return "It is " + " and ".join([*elements, error or "unclear"]) + "."


WORD_KINDS = ("vague", "all", "all", "some", "error", "both")


def open_claim(s: LessonSession) -> Claim | None:
    return s.plan.claim(s.q.claim) if s.q is not None else None


# --- plans -----------------------------------------------------------------------------------------------------------------------


@st.composite
def params(draw) -> PlanParams:
    budget = draw(st.sampled_from([100, 160, 300, 1800]))
    return PlanParams(draw(st.integers(0, 3)), draw(st.integers(0, 3)), draw(st.integers(1, 5)), budget,
                      draw(st.sampled_from([0, 20, 60])) if budget > 60 else 0, draw(st.sampled_from([0, 10, 30, 60])))


@st.composite
def plans(draw, minimal: bool = False) -> SessionPlan:
    """A well-formed plan: one to four guiding questions of distinct claims (rubrics of one to four elements, with and without known
    errors), maybe a review question of an earlier inquiry, framings and summaries between them, held-out terms, any audience."""
    claims = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=1 if minimal else 4, unique=True))
    review = not minimal and draw(st.booleans())
    chosen = [*claims, CAUSE] if review else claims
    steps: list[Step] = [guide(c, review=c is CAUSE) for c in chosen]
    for _ in range(0 if minimal else draw(st.integers(0, 3))):
        steps.insert(draw(st.integers(0, len(steps))), draw(st.sampled_from([frame(), summarise()])))
    held = (HELD,) if draw(st.booleans()) else ()
    return plan_of(steps, chosen, held_out=held, params=PlanParams() if minimal else draw(params()),
                   audience=draw(st.sampled_from(list(Audience))), jurisdiction=draw(st.sampled_from([None, "us-ca", "gb"])))


# --- a session played by the reference ---------------------------------------------------------------------------------------------


class History:
    """A session played by the reference: every command is checked to be accepted by `decision_ref` and its events are `events_ref`'s,
    folded by `RefFold`. `log` is the history variable of the invariants."""

    def __init__(self, plan: SessionPlan) -> None:
        first = SessionStarted("h0", at(0), SESSION, LEARNER, plan, CONSENT_EPOCH)
        self.plan, self.log, self.fold = plan, [first], o.RefFold(first)
        self.n, self.t = 0, 0

    @property
    def state(self) -> LessonSession:
        return self.fold.state()

    def copy(self) -> History:
        """A history that can go on in another way: the log so far and a fold that continues from the state."""
        twin = History.__new__(History)
        twin.plan, twin.log, twin.fold, twin.n, twin.t = self.plan, list(self.log), o.RefFold.from_state(self.state), self.n, self.t
        return twin

    def _next(self, seconds: int) -> tuple[str, object]:
        self.n += 1
        self.t += seconds
        return f"h{self.n}", at(self.t)

    def apply(self, command) -> None:
        s = self.state
        assert o.decision_ref(s, command) == "accept", (type(command).__name__, getattr(command, "move", None), o.rule_ref(s))
        for event in o.events_ref(s, command):
            self.fold.feed(event)
            self.log.append(event)

    def hear(self, label: Label, words: str | None = None, band: Band = Band.HIGH, seconds: int = 1) -> None:
        s = self.state
        text = None if label is L.SILENCE else RedactedText(words or VAGUE)
        cid, now = self._next(seconds)
        self.apply(RecordResponse(cid, s.epoch, now, s.last_prompt.pid, text, label, band, HEARD))  # type: ignore[arg-type]

    def say(self, move: MoveType, text: str = NEUTRAL, seconds: int = 1) -> None:
        s = self.state
        cid, now = self._next(seconds)
        self.apply(CommitMove(cid, s.epoch, now, move, text, verdict(text), frozenset(), SPOKEN))  # type: ignore[arg-type]

    def pause(self, seconds: int = 1) -> None:
        s = self.state
        cid, now = self._next(seconds)
        self.apply(PauseSession(cid, s.epoch, now, PauseReason.DISCONNECTED))  # type: ignore[arg-type]

    def resume(self, gap: int, seconds: int = 1) -> None:
        s = self.state
        cid, now = self._next(seconds)
        self.apply(ResumeSession(cid, s.epoch + 1, now, f"conn-{self.n}", gap))  # type: ignore[arg-type]

    def end(self, reason: EndReason, seconds: int = 1) -> None:
        s = self.state
        cid, now = self._next(seconds)
        self.apply(EndSession(cid, s.epoch, now, reason))  # type: ignore[arg-type]


def texts_for(s: LessonSession, move: MoveType) -> list[str]:
    """Texts the move may say in `s`: neutral, and the terms of the claims already released (and, for the move that resolves the open
    question, the term of that claim); each is kept only if it states nothing `forbidden`."""
    candidates = [NEUTRAL]
    for claim in s.plan.claims:
        if claim.ref in s.released or (move in (M.ACKNOWLEDGE, M.EXPLAIN) and s.q is not None and claim.ref == s.q.claim):
            candidates.append(f"Yes, that is {first_form(claim.terms[0])}.")
    return [t for t in candidates if not any(states(t, term) for term in o.forbidden_ref(s, move))]


@st.composite
def _contribution(draw, s: LessonSession) -> tuple[Label, str | None, Band]:
    label = draw(st.sampled_from([lab for lab, weight in LABEL_WEIGHTS.items() for _ in range(weight)]))
    claim = open_claim(s)
    words = draw(st.sampled_from(WORD_KINDS)) if claim is not None else "vague"
    said = {L.QUESTION: ASKING, L.OFF_TOPIC: OFF_WORDS, L.STOP: STOP_WORDS, L.FRUSTRATED: FRUSTRATED_WORDS,
            L.DISCLOSURE: DISCLOSURE_WORDS, L.SILENCE: None}.get(label)
    if label in (L.CLAIM, L.UNCERTAIN):
        said = words_for(claim, words)
    elif label in (L.QUESTION, L.OFF_TOPIC) and claim is not None and draw(st.integers(0, 5)) == 0:
        said = words_for(claim, "all")  # the rubric's words in a question or a remark: not an attempt at the claim
    return label, said, draw(st.sampled_from(list(Band)))


@st.composite
def _play(draw, h: History, rare: int) -> None:
    """One step of a legal session: the learner contributes, the tutor moves, or (rarely) the connection changes or the session is ended."""
    s = h.state
    seconds = draw(st.sampled_from(STEP_SECONDS))
    action = draw(st.integers(0, 99))
    if action < rare:
        kind = draw(st.sampled_from(["pause", "resume", "resume", "end", "jump"]))
        if kind == "jump":
            seconds = draw(st.sampled_from([30, 300, 700, 1700]))
        elif kind == "end":
            return h.end(draw(st.sampled_from(sorted(o.END_COMMAND_REASONS, key=lambda r: r.value))), seconds)
        elif kind == "pause" and s.status is Status.ACTIVE:
            return h.pause(seconds)
        elif kind == "resume":
            return h.resume(draw(st.sampled_from(GAPS)), seconds)
    if s.status is Status.PAUSED:
        return h.resume(draw(st.sampled_from(GAPS)), seconds)
    if s.phase.awaiting and not s.reengage:
        label, said, band = draw(_contribution(s))
        return h.hear(label, said, band, seconds)
    moves = sorted(o.allowed_ref(s), key=lambda m: m.value)
    if not moves:
        return h.end(EndReason.ABANDONED, seconds)
    policy = o.policy_ref(s)
    move = policy if policy is not None and draw(st.integers(0, 9)) < 7 else draw(st.sampled_from(moves))
    return h.say(move, draw(st.sampled_from(texts_for(s, move))), seconds)


@st.composite
def histories(draw, plan: SessionPlan | None = None, longest: int = 45, rare: int = 6) -> tuple[Event, ...]:
    """The log of a legal session of `plan` (any plan when None) that stops after at most `longest` steps."""
    h = History(plan if plan is not None else draw(plans()))
    for _ in range(draw(st.integers(0, longest))):
        if h.state.status.terminal:
            break
        draw(_play(h, rare))
    return tuple(h.log)


# --- J-states --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class JState:
    """A state and the log it stands for (the data model's history variable, which the aggregate does not keep)."""

    state: LessonSession
    log: tuple[Event, ...]


def _wild(draw, state: LessonSession, group: str) -> LessonSession:
    """Perturb the fields of one group; the log stays as it is."""
    p = state.plan.params
    claims = [c.ref for c in state.plan.claims]
    if group == "ids":
        extra = frozenset(draw(st.lists(st.sampled_from([f"x{n}" for n in range(8)]), max_size=4)))
        return replace(state, applied=state.applied | extra, seq=len(state.applied | extra) + draw(st.integers(0, 2)))
    if group == "time":
        return replace(state, active=state.active + timedelta(seconds=draw(st.integers(0, 400))))
    if group == "clock":
        return replace(state, last_now=state.last_now + timedelta(seconds=draw(st.integers(0, 40))))
    if group == "epoch":
        return replace(state, epoch=state.epoch + draw(st.integers(0, 2)))
    if group == "frus" and state.q is not None:
        return replace(state, q=replace(state.q, frus=draw(st.integers(0, p.frustration_threshold + 2))))
    if group == "counters" and state.q is not None:
        return replace(state, q=replace(state.q, ladder=draw(st.integers(0, o.H + 1)), redirects=draw(st.integers(0, p.redirects + 1)),
                                        follow=draw(st.integers(0, p.follow_ups + 1))))
    if group == "sets":
        return replace(state, released=frozenset(draw(st.lists(st.sampled_from(claims), unique=True))),
                       articulated=frozenset(draw(st.lists(st.sampled_from(claims), unique=True))))
    if group == "response" and state.last_response is not None:
        r = state.last_response
        found = tuple(sorted(draw(st.lists(st.sampled_from(["e-a", "e-b", "e-guarantee"]), unique=True, max_size=2))))
        return replace(state, last_response=replace(r, found=found, misconception=draw(st.sampled_from([None, "m-x", "m-true-conclusion"])),
                                                    reading=draw(st.sampled_from([None, *o.R.__members__.values()])),
                                                    grade=draw(st.sampled_from([None, *o.Grade])), band=draw(st.sampled_from(list(Band))),
                                                    label=draw(st.sampled_from(list(Label)))))
    if group == "prompt" and state.last_prompt is not None:
        return replace(state, last_prompt=replace(state.last_prompt, qid=draw(st.sampled_from([None, "h1", "q-x"]))))
    if group == "flags":
        return replace(state, stop_requested=draw(st.booleans()), reengage=draw(st.booleans()), safety_hold=draw(st.booleans()))
    if group == "phase":
        phase = draw(st.sampled_from([READY, AWAIT_OPEN, AWAIT_ANSWER, responded(draw(st.sampled_from(list(Label))))]))
        return replace(state, phase=phase)
    if group == "cursor":
        return replace(state, cursor=draw(st.integers(0, state.m)))
    if group == "question" and state.q is not None:
        return replace(state, q=None)
    return state


GROUPS = ("ids", "time", "clock", "epoch", "frus", "counters", "sets", "response", "prompt", "flags", "phase", "cursor", "question")


def j_of(invariant: str) -> Callable[[LessonSession, tuple[Event, ...]], bool]:
    """The oracle's J of an invariant, without the conjuncts that call the code under test (the generator must not depend on it)."""
    table: dict[str, Callable[..., bool]] = {
        "TUT-I1": o.j1, "TUT-I2": o.j2, "TUT-I3": o.j3, "TUT-I4": o.j4, "TUT-I5": o.j5, "TUT-I6": o.j6, "TUT-I7": o.j7,
        "TUT-I8": lambda s, log: o.j8(s, log), "TUT-I9": o.j9, "TUT-I10": o.j10,
    }
    return table[invariant]


@st.composite
def j_states(draw, invariant: str | None = None, plan: SessionPlan | None = None) -> JState:
    """A state that satisfies the J of `invariant`: the state of a legal history, with groups of fields perturbed as far as J still
    holds (the state of every J when `invariant` is None: no perturbation)."""
    log = draw(histories(plan))
    state = o.ref_fold(log)
    if invariant is not None:
        holds = j_of(invariant)
        for group in GROUPS:
            if draw(st.integers(0, 3)) == 0:
                perturbed = _wild(draw, state, group)
                if holds(perturbed, log):
                    state = perturbed
    return JState(state, tuple(log))


# --- commands --------------------------------------------------------------------------------------------------------------------

TERM_PARTS = ("valid", "validity", "v a l i d", "sound", "soundness", "evidence", "evidential", "fallacy", "fallacies", "correlation",
              "cogent", "cogency", "the argument", "so nice")


@st.composite
def texts(draw) -> str:
    """A tutor text: neutral, or with a term of a claim, its spelling or an inflection, or a held-out term."""
    if draw(st.integers(0, 2)) == 0:
        return NEUTRAL
    return " ".join(["It is", *draw(st.lists(st.sampled_from(TERM_PARTS), min_size=1, max_size=2)), "today."])


@st.composite
def commands(draw, js: JState, fresh: str = "n") -> object:
    """Any command for the state: valid ones and every kind of invalid one (duplicate, stale or future epoch, time going back, a wrong
    prompt, text with a silence or none without one, a move out of the envelope, a text that states a concealed term, a verdict that
    is missing or wrong)."""
    s = js.state
    ids = sorted(s.applied)
    cid = draw(st.sampled_from(ids)) if ids and draw(st.integers(0, 14)) == 0 else f"{fresh}{draw(st.integers(0, 10 ** 6))}"
    back = draw(st.integers(0, 40)) == 0
    now = s.last_now - timedelta(seconds=1) if back else s.last_now + timedelta(seconds=draw(st.sampled_from([0, 1, 2, 5, 30, 400])))
    epoch = max(1, s.epoch + draw(st.sampled_from([0] * 12 + [-1, 1])))  # an epoch is at least 1: epoch 0 is no command
    kind = draw(st.sampled_from(["record"] * 9 + ["move"] * 10 + ["pause", "resume", "resume", "end"]))
    if kind == "record":
        prompt = s.last_prompt
        pid = prompt.pid if prompt is not None and draw(st.integers(0, 6)) else draw(st.sampled_from(["h1", "zzz"]))
        label = draw(st.sampled_from(list(Label)))
        claim = open_claim(s)
        words = words_for(claim, draw(st.sampled_from(WORD_KINDS)))
        silent = label is L.SILENCE
        if draw(st.integers(0, 9)) == 0:  # a text with a silence, or none without one
            silent = not silent
        text = None if silent else RedactedText(words)
        return RecordResponse(cid, epoch, now, pid, text, label, draw(st.sampled_from(list(Band))), draw(st.sampled_from([ResponseMeta(), HEARD])))
    if kind == "move":
        in_envelope = sorted(o.allowed_ref(s), key=lambda m: m.value)
        move = draw(st.sampled_from(in_envelope)) if in_envelope and draw(st.integers(0, 9)) else draw(st.sampled_from(list(M)))
        text = draw(texts())
        if move in (M.ACKNOWLEDGE, M.EXPLAIN) and s.q is not None and draw(st.booleans()):
            text = f"Yes, that is {first_form(open_claim(s).terms[0])}."  # type: ignore[union-attr]
        flaw = draw(st.integers(0, 14))
        judged = None if flaw == 0 else verdict(text + "!" if flaw == 1 else text, "Block" if flaw == 2 else "Allow" if flaw < 8 else "Preapproved",
                                                policy="p-old" if flaw == 3 else "p-1")
        return CommitMove(cid, epoch, now, move, text, judged, frozenset({"p-old"}), draw(st.sampled_from([SPOKEN, SPOKEN])))
    if kind == "pause":
        return PauseSession(cid, epoch, now, draw(st.sampled_from(list(PauseReason))))
    if kind == "resume":
        return ResumeSession(cid, s.epoch + 1 + draw(st.sampled_from([0, 0, 0, 0, 0, 0, 0, -1, 1])), now, f"conn-{cid}", draw(st.sampled_from(GAPS)))
    return EndSession(cid, epoch, now, draw(st.sampled_from(list(EndReason))))


# --- the grid of the open question's counters (TUT-I4, TUT-I5) -----------------------------------------------------------------------

# the contributions and reactions explored: a label and its words, and the move that reacts to it
_PROBES = ((L.CLAIM, "vague"), (L.CLAIM, "error"), (L.CLAIM, "some"), (L.UNCERTAIN, "vague"), (L.OFF_TOPIC, "vague"), (L.SILENCE, "vague"),
           (L.FRUSTRATED, "vague"), (L.QUESTION, "vague"))


def _key(s: LessonSession) -> tuple[int, int, int, int]:
    q = s.q
    return (q.ladder, q.redirects, q.follow, q.frus) if q is not None else (-1, -1, -1, -1)


def _opened(plan: SessionPlan) -> History:
    """The plan's first guide question asked: the framing before it, if there is one, said."""
    h = History(plan)
    while plan.steps[h.state.cursor].kind is not o.StepKind.GUIDE:
        h.say(o.STEP_MOVE[plan.steps[h.state.cursor].kind])
    h.say(M.ASK)
    return h


@cache
def reaction_paths(plan: SessionPlan) -> dict[tuple[int, int, int, int], History]:
    """For every `(ladder, redirects, follow, frus)` the open question of the plan's first guide step can have, a session that is
    there, found by exploring what the reference's envelope allows after each kind of contribution (a breadth-first search)."""
    found: dict[tuple[int, int, int, int], History] = {}
    queue = [_opened(plan)]
    while queue:
        node = queue.pop(0)
        key = _key(node.state)
        if key in found:
            continue
        found[key] = node
        claim = plan.claim(node.state.q.claim)  # type: ignore[union-attr]
        for label, kind in _PROBES:
            heard = node.copy()
            heard.hear(label, words_for(claim, kind), Band.HIGH)
            for move in sorted(o.allowed_ref(heard.state), key=lambda m: m.value):
                if move in (M.SCAFFOLD, M.PROBE, M.CHALLENGE, M.REDIRECT) or (move is M.RE_ENGAGE and label is L.SILENCE):
                    reacted = heard.copy()
                    reacted.say(move)
                    queue.append(reacted)
    return found


@st.composite
def grid_j_states(draw) -> JState:
    """The open question at any point of the grid `ladder × redirects × follow × frus` that its history can reach, with any contribution
    pending (or none): a plan of the first guide question, played by the reference."""
    # thresholds up to 6: one frustrated response weighs 3, so from 4 on a frustrated learner is still given the ladder
    p = draw(st.builds(PlanParams, st.integers(0, 2), st.integers(0, 2), st.integers(1, 6), st.just(1800), st.just(60), st.just(30)))
    claim = draw(st.sampled_from([VALIDITY, SOUNDNESS, FALLACY]))
    plan = plan_of([guide(claim)], [claim], params=p)
    paths = reaction_paths(plan)
    h = paths[draw(st.sampled_from(sorted(paths)))].copy()
    if draw(st.integers(0, 4)):  # most of the time a contribution is pending: the point of the grid is what the session does with it
        label = draw(st.sampled_from(list(Label)))
        words = words_for(plan.claim(h.state.q.claim), draw(st.sampled_from(WORD_KINDS)))  # type: ignore[union-attr]
        h.hear(label, words, draw(st.sampled_from(list(Band))))
    return JState(h.state, tuple(h.log))
