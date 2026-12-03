"""Hypothesis strategies for `LessonSession` (specs/001-tutoring T012): well-formed plans, lesson histories, J-states and commands.

A **history** is a log built event by event from a script (`History`), as a lesson would write it, with the oracles' reference
fold (`RefFold`) deciding the values an event carries; `decide` and `evolve` take no part in it. A **J-state** is
`ref_fold(history)`, then perturbed in the fields that the invariant under test does not constrain (`WILD`): the unreachable
states that satisfy J and nothing else, which is what makes a `pt-step` an inductiveness check and not a replay of reachable runs
(docs/implementing-a-context.md). The oracles of `oracles.py` say whether a state satisfies each J; the tests assert that the
generator draws only such states. Everything is synthetic.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache, lru_cache

from hypothesis import strategies as st

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Event,
    Grade,
    LessonSession,
    MoveCommitted,
    MoveMeta,
    MoveType,
    OutcomeKind,
    PauseReason,
    PauseSession,
    PlanParams,
    QuestionResolved,
    RecordResponse,
    ResponseMeta,
    ResponseRecorded,
    ResumeSession,
    SessionClosed,
    SessionPaused,
    SessionPlan,
    SessionResumed,
    SessionStarted,
    Status,
    StepKind,
)
from socratic_ai_tutor.tutoring.domain.values import PhaseKind, responded
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import (
    ASK_OPEN,
    BRAVE,
    CALM,
    CONSENT_EPOCH,
    CURIOUS,
    HAPPY,
    HEARD,
    HELD,
    KIND,
    LEARNER,
    NEUTRAL,
    PLAN_REF,
    RECAP,
    SESSION,
    SPOKEN,
    at,
    check,
    elicit,
    narrate,
    plan_of,
    verdict,
)

C, M = Classification, MoveType
NEW_POOL = (BRAVE, KIND, HAPPY)
REVIEW_POOL = (CALM, CURIOUS)
REACTION_CLASSES = (C.PARTIAL, C.INCORRECT, C.DONT_KNOW, C.SILENCE, C.OFF_TOPIC, C.FRUSTRATED)
OPEN_CLASSES = (C.CORRECT, *REACTION_CLASSES)  # a response to an open question that does not end the lesson
ANY_CLASSES = (*OPEN_CLASSES, C.STOP_REQUEST, C.UNSAFE)
GAPS = (0, 5, 29, 30, 31, 100, 90_000)
STEP_SECONDS = (0, 1, 2, 3, 5)  # at most 90 commands of at most 5 s: a history never spends the smallest budget below


# --- plans ----------------------------------------------------------------------------------------------------------------------


@lru_cache(maxsize=4096)
def build_plan(n_new: int, n_review: int, bits: int, params: tuple[int, int, int, int, int, int], held: bool, order: int,
               l1: str = "none") -> SessionPlan:
    """A well-formed plan: stories that hide the word, elicits, use questions, checks of new and review words, a recap."""
    bit = iter(bool(bits >> i & 1) for i in range(32))
    new, review = NEW_POOL[:n_new], REVIEW_POOL[:n_review]
    steps = []
    for word in new:
        if next(bit):
            steps.append(narrate(word))
        if next(bit):
            steps.append(narrate())
        if next(bit):
            steps.append(ASK_OPEN)
        steps.append(elicit(word))
        if next(bit):
            steps.append(ASK_OPEN)
    checks = [word for word in new if next(bit) or word is new[0]] + list(review)
    checks = checks[order % len(checks):] + checks[:order % len(checks)]
    for word in checks:
        if next(bit):
            steps.append(narrate())
        steps.append(check(word))
    if next(bit):
        steps.append(RECAP)
    hint_levels, redirects, threshold, budget, reserve, gap = params
    return plan_of(steps, [*new, *review], held_out=[HELD] if held else [],
                   params=PlanParams(hint_levels, redirects, threshold, budget, reserve, gap, l1))


@st.composite
def plans(draw) -> SessionPlan:
    params = (draw(st.integers(1, 3)), draw(st.integers(0, 2)), draw(st.integers(1, 4)), draw(st.sampled_from([600, 720, 2000])),
              draw(st.sampled_from([0, 10, 60])), draw(st.sampled_from([0, 30, 100])))
    return build_plan(draw(st.integers(1, 3)), draw(st.integers(0, 2)), draw(st.integers(0, 2 ** 20)), params, draw(st.booleans()),
                      draw(st.integers(0, 5)), draw(st.sampled_from(["none", "hints"])))


# --- histories ------------------------------------------------------------------------------------------------------------------


class History:
    """A lesson's log, written event by event; the values an event carries come from the reference fold of the log so far."""

    def __init__(self, plan: SessionPlan) -> None:
        self.n, self.t = 0, 0
        first = SessionStarted(self._id(), at(0), SESSION, LEARNER, PLAN_REF, plan, CONSENT_EPOCH, 1)
        self.log: list[Event] = [first]
        self.fold = o.RefFold(first)

    def _id(self) -> str:
        self.n += 1
        return f"c{self.n}"

    def _put(self, *events: Event) -> None:
        for event in events:
            self.log.append(event)
            self.fold.feed(event)

    def _command(self, seconds: int) -> tuple[str, object]:
        self.t += seconds
        return self._id(), at(self.t)

    @property
    def state(self) -> LessonSession:
        return self.fold.state()

    def allowed(self) -> frozenset[MoveType]:
        return o.allowed_ref(self.state)

    def respond(self, classification: Classification, grade: Grade | None = None, seconds: int = 1) -> None:
        cid, now = self._command(seconds)
        prompt = self.fold.prompt
        if classification is C.CORRECT and grade is None:
            grade = Grade.CONFIDENT
        text = None if classification is C.SILENCE else RedactedText("a synthetic answer")
        self._put(ResponseRecorded(cid, now, prompt.pid, prompt.qid, text, classification, grade))

    def move(self, move: MoveType, seconds: int = 1, text: str | None = None) -> None:
        """Commit `move` (it must be in the envelope): its events as §4 lists them."""
        cid, now = self._command(seconds)
        fold, q = self.fold, self.fold.q
        c = fold.phase.classification
        envelope = tuple(sorted(self.allowed(), key=lambda m: m.value)) or (move,)
        said = text or (f"Yes, it is {self.fold.plan.leak(q.o).lexeme}." if move in (M.CONFIRM, M.REVEAL) else NEUTRAL)
        fields: dict = {}
        if move is M.ASK:
            fields = dict(pid=cid, qid=cid)
        elif move is M.ASK_OPEN:
            fields = dict(pid=cid)
        elif move is M.HINT:
            fields = dict(pid=cid, qid=q.qid, hint_after=q.hint + 1, frus_after=q.frus + o.w(c))
        elif move is M.REDIRECT:
            fields = dict(pid=cid, qid=q.qid, redirects_after=q.redirects + 1, frus_after=q.frus + o.w(c))
        elif move is M.CONFIRM:
            fields = dict(qid=q.qid)
        elif move is M.REVEAL:
            fields = dict(pid=cid, qid=q.qid)
        elif move is M.RE_ENGAGE and fold.phase.awaiting:
            fields = dict(pid=cid, qid=fold.prompt.qid)
        events: list[Event] = [MoveCommitted(cid, now, move, said, verdict(said), envelope, "next_step", **fields)]
        if move in (M.CONFIRM, M.REVEAL):
            outcome = OutcomeKind.CORRECT if move is M.CONFIRM else OutcomeKind.REVEALED
            grade = fold.response.grade if move is M.CONFIRM else None
            events.append(QuestionResolved(cid, now, q.qid, q.o, q.kind, q.step, outcome, q.hint, q.frus + o.w(c), grade))
        if move in (M.WRAP_UP, M.SAFE_RESPONSE):
            if q is not None:
                events.append(QuestionResolved(cid, now, q.qid, q.o, q.kind, q.step, OutcomeKind.UNFINISHED, q.hint, q.frus))
            if move is M.SAFE_RESPONSE:
                status, reason = Status.ENDED, EndReason.SAFETY
            elif fold.cursor == len(fold.steps):
                status, reason = Status.COMPLETED, None
            else:
                status, reason = Status.ENDED, EndReason.CHILD_STOPPED if fold.stop else EndReason.TIME_BUDGET
            active = fold.active + (now - fold.now if fold.status is not Status.PAUSED else timedelta(0))
            events.append(SessionClosed(cid, now, status, reason, int(active.total_seconds())))
        self._put(*events)

    def pause(self, seconds: int = 1) -> None:
        cid, now = self._command(seconds)
        self._put(SessionPaused(cid, now, PauseReason.DISCONNECTED))

    def resume(self, gap: int, seconds: int = 1) -> None:
        cid, now = self._command(seconds)
        fold = self.fold
        pending = fold.phase.kind is PhaseKind.RESPONDED and fold.phase.classification not in (C.UNSAFE, C.STOP_REQUEST)
        discard = pending and gap > fold.plan.params.discard_gap_s
        self._put(SessionResumed(cid, now, fold.epoch + 1, gap, discard, f"conn-{self.n}"))

    def end(self, reason: EndReason, seconds: int = 1) -> None:
        cid, now = self._command(seconds)
        fold = self.fold
        active = fold.active + (now - fold.now if fold.status is not Status.PAUSED else timedelta(0))
        self._put(SessionClosed(cid, now, Status.ENDED, reason, int(active.total_seconds())))


def _seconds(draw) -> int:
    return draw(st.sampled_from(STEP_SECONDS))


def _reaction_options(q, params) -> list[tuple[Classification, MoveType]]:
    options = []
    for c in REACTION_CLASSES:
        if q.frus + o.w(c) >= params.frustration_threshold:
            continue
        if q.hint < params.hint_levels:
            options.append((c, M.HINT))
        if c in (C.SILENCE, C.OFF_TOPIC) and q.redirects < params.redirects:
            options.append((c, M.REDIRECT))
    return options


def _reactions(draw, h: History, most: int | None = None) -> None:
    """Rounds of a response that the lesson answers with a hint or a redirect."""
    params = h.fold.plan.params
    for _ in range(draw(st.integers(0, params.hint_levels + params.redirects if most is None else most))):
        options = _reaction_options(h.fold.q, params)
        if not options:
            return
        c, reaction = draw(st.sampled_from(options))
        h.respond(c, seconds=_seconds(draw))
        h.move(reaction, _seconds(draw))


def _reveal_classes(q, params) -> list[Classification]:
    return [c for c in REACTION_CLASSES if q.frus + o.w(c) >= params.frustration_threshold or q.hint == params.hint_levels]


def _finish_graded(draw, h: History) -> None:
    h.move(M.ASK, _seconds(draw))
    _reactions(draw, h)
    reveals = _reveal_classes(h.fold.q, h.fold.plan.params)
    if not reveals or draw(st.booleans()):
        h.respond(C.CORRECT, draw(st.sampled_from(list(Grade))), _seconds(draw))
        h.move(M.CONFIRM, _seconds(draw))
    else:
        h.respond(draw(st.sampled_from(reveals)), seconds=_seconds(draw))
        h.move(M.REVEAL, _seconds(draw))
        h.respond(draw(st.sampled_from(OPEN_CLASSES)), seconds=_seconds(draw))
        h.move(M.ACKNOWLEDGE, _seconds(draw))


def _finish_step(draw, h: History, j: int) -> None:
    kind = h.fold.steps[j].kind
    if kind in (StepKind.NARRATE, StepKind.RECAP):
        h.move(M.NARRATE if kind is StepKind.NARRATE else M.RECAP, _seconds(draw))
    elif kind is StepKind.ASK_OPEN:
        h.move(M.ASK_OPEN, _seconds(draw))
        h.respond(draw(st.sampled_from(OPEN_CLASSES)), seconds=_seconds(draw))
        h.move(M.ACKNOWLEDGE, _seconds(draw))
    else:
        _finish_graded(draw, h)


def _partial_step(draw, h: History, j: int) -> None:
    """Leave the lesson in the middle of step `j`: ready, waiting for the answer, or with a response pending."""
    kind = h.fold.steps[j].kind
    if kind in (StepKind.NARRATE, StepKind.RECAP):
        return
    where = draw(st.sampled_from(["ready", "asked", "responded"]))
    if where == "ready":
        return
    if kind is StepKind.ASK_OPEN:
        h.move(M.ASK_OPEN, _seconds(draw))
        if where == "responded":
            h.respond(draw(st.sampled_from(ANY_CLASSES)), seconds=_seconds(draw))
        return
    h.move(M.ASK, _seconds(draw))
    _reactions(draw, h)
    reveals = _reveal_classes(h.fold.q, h.fold.plan.params)
    if where == "responded" and (not reveals or draw(st.booleans())):
        h.respond(draw(st.sampled_from(ANY_CLASSES)), seconds=_seconds(draw))
    elif where == "responded" or (reveals and draw(st.booleans())):
        h.respond(draw(st.sampled_from(reveals)), seconds=_seconds(draw))
        h.move(M.REVEAL, _seconds(draw))
        if where == "responded":
            h.respond(draw(st.sampled_from(ANY_CLASSES)), seconds=_seconds(draw))


def _jump(draw, h: History, gap: int) -> None:
    """A pause that spends the clock up to the edge of the budget (`B − Wr`, give or take two seconds), then a resume."""
    params = h.fold.plan.params
    jump = params.budget_s - params.wrap_up_reserve_s + draw(st.integers(-2, 2)) - int(h.fold.active.total_seconds())
    if h.fold.status is Status.ACTIVE and jump >= 0:
        h.pause(jump)
        h.resume(gap, _seconds(draw))


def _close(draw, h: History) -> None:
    closing = h.allowed() & o.CLOSING
    if closing:
        h.move(next(iter(closing)), _seconds(draw))


def _tail(draw, h: History) -> None:
    """Pauses, resumes, a welcome back, a request to stop, an unsafe answer, a clock at the edge of the budget, a close."""
    kind = draw(st.sampled_from(["none", "none", "none", "pause", "resume", "pause_resume", "re_engage", "cycles", "exhaust",
                                 "close", "close", "end", "stop", "unsafe", "budget"]))
    gap = draw(st.sampled_from(GAPS))
    if kind == "pause" and h.fold.status is Status.ACTIVE:
        h.pause(_seconds(draw))
    elif kind == "resume":
        h.resume(gap, _seconds(draw))
    elif kind in ("pause_resume", "re_engage", "cycles"):
        for _ in range(2 if kind == "cycles" else 1):
            if h.fold.status is Status.ACTIVE:
                h.pause(_seconds(draw))
            h.resume(gap, _seconds(draw))
        if kind == "re_engage" and h.allowed() == frozenset({M.RE_ENGAGE}):
            h.move(M.RE_ENGAGE, _seconds(draw))
    elif kind in ("exhaust", "budget"):
        _jump(draw, h, gap)
        if kind == "budget":
            _close(draw, h)
    elif kind in ("stop", "unsafe") and h.fold.status is Status.ACTIVE and not h.fold.reengage:
        if h.fold.phase.kind is PhaseKind.READY and h.fold.cursor < len(h.fold.steps):  # ask what the child can answer
            ask = {StepKind.ASK_OPEN: M.ASK_OPEN, StepKind.ELICIT: M.ASK, StepKind.CHECK: M.ASK}.get(h.fold.steps[h.fold.cursor].kind)
            if ask is not None:
                h.move(ask, _seconds(draw))
        if h.fold.phase.awaiting:
            h.respond(C.STOP_REQUEST if kind == "stop" else C.UNSAFE, seconds=_seconds(draw))
            if draw(st.booleans()):
                _close(draw, h)
    elif kind == "close":
        _close(draw, h)
    elif kind == "end":
        h.end(draw(st.sampled_from(sorted(o.END_COMMAND_REASONS, key=lambda r: r.value))), _seconds(draw))


@st.composite
def histories(draw, plan: SessionPlan | None = None) -> list[Event]:
    """A valid lesson history ending anywhere: the steps done, one step half done, then a tail."""
    plan = plan or draw(plans())
    h = History(plan)
    cursor = draw(st.integers(0, len(plan.steps))) if draw(st.integers(0, 5)) else len(plan.steps)
    for j in range(cursor):
        _finish_step(draw, h, j)
    if cursor < len(plan.steps):
        _partial_step(draw, h, cursor)
    _tail(draw, h)
    return h.log


# --- J-states ---------------------------------------------------------------------------------------------------------------------

END_COMMAND_REASONS = o.END_COMMAND_REASONS


@dataclass(frozen=True)
class JState:
    """A state and the log it stands for (the data model's history variable, which the aggregate does not keep)."""

    state: LessonSession
    log: tuple[Event, ...]


def _wild(draw, state: LessonSession, group: str) -> LessonSession:
    """Perturb the fields of one group of conjuncts; the log stays as it is."""
    p = state.plan.params
    if group == "ids":
        extra = frozenset(draw(st.lists(st.sampled_from([f"x{n}" for n in range(8)]), max_size=4)))
        return replace(state, applied=state.applied | extra, seq=len(state.applied | extra) + draw(st.integers(0, 2)))
    if group == "time":
        return replace(state, active=state.active + timedelta(seconds=draw(st.integers(0, 400))))
    if group == "frus" and state.q is not None:
        return replace(state, q=replace(state.q, frus=draw(st.integers(0, p.frustration_threshold + 2))))
    if group == "counters" and state.q is not None:
        return replace(state, q=replace(state.q, hint=draw(st.integers(0, p.hint_levels + 1)),
                                        redirects=draw(st.integers(0, p.redirects + 1))))
    if group == "sets":
        words = [w.o for w in state.plan.words]
        return replace(state, introduced=frozenset(draw(st.lists(st.sampled_from(words), unique=True))),
                       learned=frozenset(draw(st.lists(st.sampled_from(words), unique=True))))
    if group == "response" and state.last_response is not None:
        c = draw(st.sampled_from(list(Classification)))
        grade = draw(st.sampled_from([None, *Grade]))
        return replace(state, last_response=replace(state.last_response, classification=c, grade=grade))
    if group == "prompt" and state.last_prompt is not None:
        return replace(state, last_prompt=replace(state.last_prompt, qid=draw(st.sampled_from([None, "c1", "q-x"]))))
    if group == "flags":
        return replace(state, stop_requested=draw(st.booleans()), reengage=draw(st.booleans()))
    if group == "phase":
        phase = draw(st.sampled_from([o.READY, o.AWAIT_OPEN, o.AWAIT_GRADED, responded(draw(st.sampled_from(list(C))))]))
        return replace(state, phase=phase)
    return state


# the groups of fields each invariant's J does not constrain (and so a J-state of it may have arbitrary): see `invariants.md`
WILD: dict[str, tuple[str, ...]] = {
    "TUT-I1": ("ids", "time", "frus", "counters", "sets", "response", "prompt", "flags"),
    "TUT-I2": ("frus", "counters", "sets", "response", "prompt", "flags", "phase"),
    "TUT-I3": ("ids", "time", "frus", "counters", "sets", "flags"),
    "TUT-I4": ("ids", "time", "frus", "sets", "response", "prompt", "flags"),
    "TUT-I5": ("ids", "time", "sets", "prompt", "flags"),
    "TUT-I6": ("ids", "time", "frus", "counters", "response", "prompt", "flags"),
    "TUT-I7": ("ids", "time", "frus", "counters", "prompt", "flags"),
    "TUT-I8": ("ids", "time", "frus", "counters", "sets", "flags"),
    "TUT-I9": ("ids", "frus", "counters", "sets", "response", "prompt", "phase"),
    "TUT-I10": ("ids", "time", "frus", "counters", "sets", "prompt", "flags"),
}


@st.composite
def j_states(draw, invariant: str | None = None, plan: SessionPlan | None = None) -> JState:
    """A state that satisfies the J of `invariant` and nothing else (every state of every J when it is None: no perturbation)."""
    log = draw(histories(plan))
    state = o.ref_fold(log)
    for group in WILD.get(invariant or "", ()):
        if draw(st.integers(0, 2)) == 0:
            state = _wild(draw, state, group)
    return JState(state, tuple(log))


# --- commands ---------------------------------------------------------------------------------------------------------------------

TEXT_PARTS = ("brave", "braver", "b-r-a-v-e", "kind", "kind of", "calm", "happy", "gentle", "gentler", "curious", "브레이브",
              "해피를", "용감한", "the bird", "so nice")


@st.composite
def texts(draw) -> str:
    """A tutor text: neutral, or with a word of the plan (a form, its spelling, a transliteration) or a held-out word."""
    if draw(st.integers(0, 2)) == 0:
        return NEUTRAL
    return " ".join(["It is", *draw(st.lists(st.sampled_from(TEXT_PARTS), min_size=1, max_size=2)), "today."])


@st.composite
def commands(draw, js: JState, fresh: str = "n") -> object:
    """Any command for the state: valid ones and every kind of invalid one (duplicate, stale or future epoch, time going back,
    a wrong prompt, a malformed grade, a move out of the envelope, a text that leaks, a verdict that is missing or wrong)."""
    s = js.state
    ids = sorted(s.applied)
    cid = draw(st.sampled_from(ids)) if ids and draw(st.integers(0, 14)) == 0 else f"{fresh}{draw(st.integers(0, 10 ** 6))}"
    back = draw(st.integers(0, 40)) == 0
    now = s.last_now - timedelta(seconds=1) if back else s.last_now + timedelta(seconds=draw(st.sampled_from([0, 1, 2, 5, 30, 400])))
    epoch = max(1, s.epoch + draw(st.sampled_from([0] * 12 + [-1, 1])))  # an epoch is at least 1: epoch 0 is no command
    kind = draw(st.sampled_from(["record"] * 9 + ["move"] * 10 + ["pause", "resume", "resume", "end"]))
    if kind == "record":
        prompt = s.last_prompt
        pid = prompt.pid if prompt is not None and draw(st.integers(0, 6)) else draw(st.sampled_from(["c1", "zzz"]))
        c = draw(st.sampled_from(list(C)))
        well = draw(st.integers(0, 9)) != 0
        grade = draw(st.sampled_from(list(Grade))) if (c is C.CORRECT) == well else None
        text = None if c is C.SILENCE else RedactedText("a synthetic answer")
        return RecordResponse(cid, epoch, now, pid, text, c, grade, draw(st.sampled_from([ResponseMeta(), HEARD])))
    if kind == "move":
        in_envelope = sorted(o.allowed_ref(s), key=lambda m: m.value)
        move = draw(st.sampled_from(in_envelope)) if in_envelope and draw(st.integers(0, 9)) else draw(st.sampled_from(list(M)))
        text = draw(texts())
        if move in (M.CONFIRM, M.REVEAL) and s.q is not None and draw(st.booleans()):
            text = f"Yes, it is {s.plan.leak(s.q.o).lexeme}!"
        flaw = draw(st.integers(0, 14))
        judged = None if flaw == 0 else verdict(text + "!" if flaw == 1 else text, "Block" if flaw == 2 else "Allow" if flaw < 8 else "Preapproved",
                                                policy="p-old" if flaw == 3 else "p-1")
        return CommitMove(cid, epoch, now, move, text, judged, frozenset({"p-old"}), draw(st.sampled_from([MoveMeta(), SPOKEN])))
    if kind == "pause":
        return PauseSession(cid, epoch, now, draw(st.sampled_from(list(PauseReason))))
    if kind == "resume":
        return ResumeSession(cid, s.epoch + 1 + draw(st.sampled_from([0, 0, 0, 0, 0, 0, 0, -1, 1])), now, f"conn-{cid}",
                             draw(st.sampled_from(GAPS)))
    return EndSession(cid, epoch, now, draw(st.sampled_from(list(EndReason))))


# --- the grid of the question's counters (TUT-I4, TUT-I5) -------------------------------------------------------------------------


@cache
def reaction_paths(hint_levels: int, redirects: int, threshold: int) -> dict[tuple[int, int, int], tuple[tuple[Classification, MoveType], ...]]:
    """For every `(q.hint, q.redirects, q.frus)` a question can have, a way to get there: the answers and the reactions to them."""
    from types import SimpleNamespace
    params = PlanParams(hint_levels, redirects, threshold)
    found: dict = {(0, 0, 0): ()}
    queue = [(0, 0, 0)]
    while queue:
        hint, red, frus = queue.pop(0)
        for c, reaction in _reaction_options(SimpleNamespace(hint=hint, redirects=red, frus=frus), params):
            nxt = (hint + (reaction is M.HINT), red + (reaction is M.REDIRECT), frus + o.w(c))
            if nxt not in found:
                found[nxt] = (*found[(hint, red, frus)], (c, reaction))
                queue.append(nxt)
    return found


@st.composite
def grid_j_states(draw) -> JState:
    """The open question at any point of the grid `hint × redirects × frus` that its history can reach, with any answer pending:
    a plan of one `Elicit` and its `Check`, so that the question is the first thing the lesson asks."""
    hint_levels, redirects, threshold = draw(st.integers(1, 3)), draw(st.integers(0, 2)), draw(st.integers(1, 4))
    plan = build_plan(1, 0, 0, (hint_levels, redirects, threshold, 720, 60, 30), False, 0)
    paths = reaction_paths(hint_levels, redirects, threshold)
    h = History(plan)
    h.move(M.ASK, 1)
    for c, reaction in paths[draw(st.sampled_from(sorted(paths)))]:
        h.respond(c, seconds=1)
        h.move(reaction, 1)
    c = draw(st.sampled_from(ANY_CLASSES))
    if draw(st.booleans()):  # most of the time a response is pending: the point of the grid is what the lesson does with it
        h.respond(c, draw(st.sampled_from(list(Grade))), seconds=1)
    return JState(h.state, tuple(h.log))
