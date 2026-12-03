"""Independent oracles for TUT-I1 to TUT-I10: the predicates of `specs/001-tutoring/invariants.md`, the envelope of
data-model §6 and the fold of §7, written from the spec's text and not from the code (docs/implementing-a-context.md, `pt-step`).

Nothing here calls `decide`, `evolve`, `envelope`, `forbidden`, `policy` or `resume`; the only things shared with the
implementation are its data types and `leaks` of the shared kernel (A3: pure and deterministic). `J(state, log)` is the
strengthened invariant of one invariant: the state is a `LessonSession`, the log the events the session has produced (the data
model's history variable, which a test keeps and the aggregate does not). The coherence conjuncts hold while the lesson is
open (`invariants.md`, "Coherence conjuncts hold while the lesson is open").

`ref_fold` is the reference of `evolve`: the data model's §5 rule 5 and §7 as a loop over a plain dictionary. A J-state is built
from it, so a test of `decide` does not depend on the implementation's `evolve`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

from socratic_ai_tutor.shared.lexicon import leaks, normalize
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    EndReason,
    Event,
    Grade,
    LessonSession,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PhaseKind,
    Prompt,
    Question,
    QuestionResolved,
    Response,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    Status,
    StepKind,
)
from socratic_ai_tutor.tutoring.domain.values import AWAIT_GRADED, AWAIT_OPEN, READY, responded

C = Classification
M = MoveType
GRADED_KINDS = (StepKind.ELICIT, StepKind.CHECK)
WEIGHT = {C.FRUSTRATED: 3, C.DONT_KNOW: 1, C.SILENCE: 1}  # w(c); otherwise 0
TEACHING = frozenset(MoveType) - {M.WRAP_UP, M.SAFE_RESPONSE}
CLOSING = frozenset({M.WRAP_UP, M.SAFE_RESPONSE})
PROMPT_MOVES = (M.ASK_OPEN, M.ASK, M.HINT, M.REDIRECT, M.REVEAL)
END_COMMAND_REASONS = frozenset({EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW})


def w(c: Classification) -> int:
    return WEIGHT.get(c, 0)


# --- views of the plan, the state and the log ------------------------------------------------------------------------------


def graded(plan, j: int) -> bool:
    return plan.steps[j].kind in GRADED_KINDS


def is_open(s: LessonSession) -> bool:
    return s.status in (Status.ACTIVE, Status.PAUSED)


def budget_s(s: LessonSession) -> int:
    return s.plan.params.budget_s - s.plan.params.wrap_up_reserve_s


def exhausted(s: LessonSession) -> bool:
    """`E(s) = stopRequested ∨ active ≥ B − Wr` (TUT-I9)."""
    return s.stop_requested or s.active >= timedelta(seconds=budget_s(s))


def groups(log: Sequence[Event]) -> list[list[Event]]:
    """The events of the log by the command that produced them, in order."""
    found: list[list[Event]] = []
    for event in log:
        if found and found[-1][0].cmd_id == event.cmd_id:
            found[-1].append(event)
        else:
            found.append([event])
    return found


def resolved_steps(log: Sequence[Event]) -> set[int]:
    return {e.step for e in log if isinstance(e, QuestionResolved) and e.outcome in (OutcomeKind.CORRECT, OutcomeKind.REVEALED)}


def resolved_elicits(log: Sequence[Event]) -> set:
    return {e.o for e in log if isinstance(e, QuestionResolved) and e.kind is StepKind.ELICIT
            and e.outcome in (OutcomeKind.CORRECT, OutcomeKind.REVEALED)}


def accounted_active(log: Sequence[Event]) -> timedelta:
    """S9.3: the sum, over the accepted commands other than resumes and not received while paused, of the time since the
    previous accepted command."""
    total, status, previous = timedelta(0), None, None
    for group in groups(log):
        first = group[0]
        if previous is not None and not isinstance(first, SessionResumed) and status != "Paused":
            total += first.at - previous
        previous = first.at
        for e in group:
            if isinstance(e, SessionStarted | SessionResumed):
                status = "Active"
            elif isinstance(e, SessionPaused):
                status = "Paused"
            elif isinstance(e, SessionClosed):
                status = "Closed"
    return total


# --- the reference fold: data-model §5 rule 5 and §7, one event at a time ------------------------------------------------------


class RefFold:
    """The reference of `evolve`, one event at a time: data-model §5 rule 5 and §7 over plain attributes. `state()` is the
    `LessonSession` the events so far stand for."""

    def __init__(self, first: SessionStarted) -> None:
        assert isinstance(first, SessionStarted)
        self.ids = (first.session_id, first.learner_id, first.plan_ref, first.plan, first.consent_epoch_at_start)
        self.plan, self.steps = first.plan, first.plan.steps
        self.status, self.reason, self.epoch = Status.ACTIVE, None, first.epoch
        self.applied: set[str] = set()
        self.seq = self.version = 0
        self.now, self.active = first.at, timedelta(0)
        self.cursor, self.phase, self.q = 0, READY, None
        self.introduced: set = set()
        self.learned: set = set()
        self.resolutions: list = []
        self.prompt = self.response = None
        self.stop = self.hold = self.reengage = False
        self.feed(first)

    @classmethod
    def from_state(cls, s: LessonSession) -> RefFold:
        """The fold continuing from any state (a J-state need not be the fold of a log): to apply new events to it."""
        fold = cls.__new__(cls)
        fold.ids = (s.session_id, s.learner_id, s.plan_ref, s.plan, s.consent_epoch_at_start)
        fold.plan, fold.steps = s.plan, s.plan.steps
        fold.status, fold.reason, fold.epoch = s.status, s.end_reason, s.epoch
        fold.applied, fold.seq, fold.version, fold.now, fold.active = set(s.applied), s.seq, s.version, s.last_now, s.active
        fold.cursor, fold.phase, fold.q = s.cursor, s.phase, s.q
        fold.introduced, fold.learned, fold.resolutions = set(s.introduced), set(s.learned), list(s.resolutions)
        fold.prompt, fold.response = s.last_prompt, s.last_response
        fold.stop, fold.hold, fold.reengage = s.stop_requested, s.safety_hold, s.reengage
        return fold

    def feed(self, e: Event) -> None:
        self.version += 1
        if e.cmd_id not in self.applied:  # the first event of a command (§5 rule 5)
            if not isinstance(e, SessionStarted | SessionResumed) and self.status is not Status.PAUSED:
                self.active += e.at - self.now
            self.applied.add(e.cmd_id)
            self.seq += 1
            self.now = e.at
        if isinstance(e, ResponseRecorded):
            self.phase = responded(e.classification)
            self.response = Response(e.pid, e.qid, e.classification, e.grade, e.text, False)
            self.hold = self.hold or e.classification is C.UNSAFE
            self.stop = self.stop or e.classification is C.STOP_REQUEST
        elif isinstance(e, MoveCommitted):
            self.move(e)
        elif isinstance(e, QuestionResolved):
            self.resolutions.append(e)
            if e.outcome is OutcomeKind.CORRECT:
                if e.kind is StepKind.ELICIT:
                    self.introduced.add(e.o)
                if e.kind is StepKind.CHECK and e.hint == 0 and e.grade is Grade.CONFIDENT:
                    self.learned.add(e.o)
                self.cursor, self.phase = self.cursor + 1, READY
            elif e.outcome is OutcomeKind.REVEALED and e.kind is StepKind.ELICIT:
                self.introduced.add(e.o)
            self.q = None
        elif isinstance(e, SessionPaused):
            self.status = Status.PAUSED
        elif isinstance(e, SessionResumed):
            self.status, self.epoch, self.reengage = Status.ACTIVE, e.epoch, True
            if e.discard:
                self.phase = AWAIT_GRADED if self.q is not None else AWAIT_OPEN
                if self.response is not None:  # the response is kept, marked stale
                    self.response = replace(self.response, stale=True)
        elif isinstance(e, SessionClosed):
            self.status, self.reason = e.status, e.reason

    def move(self, e: MoveCommitted) -> None:
        q = self.q
        if e.move in (M.NARRATE, M.RECAP):
            self.cursor += 1
        elif e.move is M.ACKNOWLEDGE:
            self.phase, self.cursor = READY, self.cursor + 1
        elif e.move is M.ASK_OPEN:
            self.phase, self.prompt = AWAIT_OPEN, Prompt(e.pid, e.move, e.text, None)
        elif e.move is M.ASK:
            step = self.steps[self.cursor]
            self.q = Question(e.pid, self.cursor, step.o, step.kind, 0, 0, 0)
            self.phase, self.prompt = AWAIT_GRADED, Prompt(e.pid, e.move, e.text, e.pid)
        elif e.move is M.HINT:
            self.q = Question(q.qid, q.step, q.o, q.kind, e.hint_after, q.redirects, e.frus_after)
            self.phase, self.prompt = AWAIT_GRADED, Prompt(e.pid, e.move, e.text, q.qid)
        elif e.move is M.REDIRECT:
            self.q = Question(q.qid, q.step, q.o, q.kind, q.hint, e.redirects_after, e.frus_after)
            self.phase, self.prompt = AWAIT_GRADED, Prompt(e.pid, e.move, e.text, q.qid)
        elif e.move is M.REVEAL:
            self.phase, self.prompt = AWAIT_OPEN, Prompt(e.pid, e.move, e.text, None)
        elif e.move is M.RE_ENGAGE:
            self.reengage = False
            if self.phase.awaiting:  # a welcome that re-asks the prompt the lesson waits for (none, in a state without one)
                self.prompt = Prompt(e.pid, e.move, e.text, self.prompt.qid if self.prompt is not None else None)

    def state(self) -> LessonSession:
        return LessonSession(*self.ids, self.status, self.reason, self.epoch, frozenset(self.applied), self.seq, self.version,
                             self.now, self.active, self.cursor, self.phase, self.q, frozenset(self.introduced),
                             frozenset(self.learned), tuple(self.resolutions), self.prompt, self.response, self.stop, self.hold,
                             self.reengage)


def ref_fold(log: Sequence[Event]) -> LessonSession:
    """The state a log stands for, by the reference fold."""
    fold = RefFold(log[0])  # type: ignore[arg-type]
    for event in log[1:]:
        fold.feed(event)
    return fold.state()


# --- the envelope of §6, one rule at a time ----------------------------------------------------------------------------------


def allowed_ref(s: LessonSession) -> frozenset[MoveType]:
    """`allowed(s)`: the first matching rule of the table of data-model §6 applies."""
    plan, p = s.plan, s.plan.params
    if s.status is not Status.ACTIVE:
        return frozenset()
    if s.safety_hold:
        return frozenset({M.SAFE_RESPONSE})  # rule 1
    if s.stop_requested or s.active >= timedelta(seconds=p.budget_s - p.wrap_up_reserve_s):
        return frozenset({M.WRAP_UP})  # rule 2
    if s.reengage:
        return frozenset({M.RE_ENGAGE})  # rule 3
    if s.phase.kind in (PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_GRADED):
        return frozenset()  # rule 4
    if s.phase.kind is PhaseKind.READY:
        if s.cursor == len(plan.steps):
            return frozenset({M.WRAP_UP})  # rule 5
        if s.cursor < len(plan.steps):  # rule 6
            kind = plan.steps[s.cursor].kind
            return frozenset({{StepKind.NARRATE: M.NARRATE, StepKind.RECAP: M.RECAP, StepKind.ASK_OPEN: M.ASK_OPEN}.get(kind, M.ASK)})
        return frozenset()
    c, q = s.phase.classification, s.q
    if q is None:
        return frozenset({M.ACKNOWLEDGE})  # rule 7
    if c is C.CORRECT:
        return frozenset({M.CONFIRM})  # rule 8a
    if q.frus + w(c) >= p.frustration_threshold:
        return frozenset({M.REVEAL})  # rule 8b
    rung = M.HINT if q.hint < p.hint_levels else M.REVEAL
    if c in (C.SILENCE, C.OFF_TOPIC) and q.redirects < p.redirects:
        return frozenset({M.REDIRECT, rung})  # rule 8c
    return frozenset({rung})  # rule 8d


def rule_ref(s: LessonSession) -> str:
    """The number of the rule of data-model §6 that applies in `s` (`none` when the lesson is not active, or no rule matches)."""
    plan, p = s.plan, s.plan.params
    if s.status is not Status.ACTIVE:
        return "none"
    if s.safety_hold:
        return "1"
    if s.stop_requested or s.active >= timedelta(seconds=p.budget_s - p.wrap_up_reserve_s):
        return "2"
    if s.reengage:
        return "3"
    if s.phase.kind in (PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_GRADED):
        return "4"
    if s.phase.kind is PhaseKind.READY:
        return "5" if s.cursor == len(plan.steps) else "6" if s.cursor < len(plan.steps) else "none"
    c, q = s.phase.classification, s.q
    if q is None:
        return "7"
    if c is C.CORRECT:
        return "8a"
    if q.frus + w(c) >= p.frustration_threshold:
        return "8b"
    return "8c" if c in (C.SILENCE, C.OFF_TOPIC) and q.redirects < p.redirects else "8d"


REASON_OF_RULE = {"1": "safety_hold", "2": "stop_or_budget", "3": "re_engage", "5": "lesson_done", "6": "next_step", "7": "acknowledge",
                  "8a": "correct_answer", "8b": "frustrated"}


def reason_ref(s: LessonSession, move: MoveType) -> str:
    """`policyReason` of a move committed in `s` (data-model §6, TUT-D26): by the rule that offered it, the first redirect or the
    ladder's rung in rules 8c and 8d, and `override` for a move of the envelope that the policy did not pick."""
    if move is not policy_ref(s):
        return "override"
    rule = rule_ref(s)
    if rule in REASON_OF_RULE:
        return REASON_OF_RULE[rule]
    if move is M.REDIRECT:
        return "first_redirect"
    return "next_hint" if move is M.HINT else "ladder_spent"


# --- TUT-I1 --------------------------------------------------------------------------------------------------------------------

LEGAL_TRANSITIONS = {("Active", "Paused"), ("Paused", "Active"), ("Active", "Active"), ("Active", "Completed"),
                     ("Active", "Ended"), ("Paused", "Ended")}


def i1_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) the status changes only along the legal transitions; (b) no event follows `SessionClosed`; (c) `Completed` means the
    cursor at the end, no open question and every graded step resolved."""
    current = None
    for e in log:
        after = ("Active" if isinstance(e, SessionStarted | SessionResumed) else "Paused" if isinstance(e, SessionPaused)
                 else e.status.value if isinstance(e, SessionClosed) else current)
        if isinstance(e, SessionResumed | SessionPaused | SessionClosed) and (current, after) not in LEGAL_TRANSITIONS:
            return False
        current = after
    closes = [i for i, e in enumerate(log) if isinstance(e, SessionClosed)]
    if closes and closes != [len(log) - 1]:
        return False
    if s.status is Status.COMPLETED:
        done = resolved_steps(log)
        return s.cursor == s.m and s.q is None and all(j in done for j in range(s.m) if graded(s.plan, j))
    return True


def i1_s1_1(s: LessonSession) -> bool:
    return s.cursor <= s.m


def i1_s1_2(s: LessonSession) -> bool:
    """Phase-question coherence."""
    if not is_open(s):
        return True
    if s.phase.kind is PhaseKind.AWAIT_GRADED and s.q is None:
        return False
    if s.phase.kind in (PhaseKind.READY, PhaseKind.AWAIT_OPEN) and s.q is not None:
        return False
    if s.q is not None:
        return s.cursor < s.m and s.q.step == s.cursor and graded(s.plan, s.cursor) and s.q.o == s.plan.steps[s.cursor].o
    return True


def i1_s1_3(s: LessonSession, log: Sequence[Event]) -> bool:
    """Resolution coverage."""
    if not is_open(s):
        return True
    done = resolved_steps(log)
    if not all(j in done for j in range(min(s.cursor, s.m)) if graded(s.plan, j)):
        return False
    if s.cursor < s.m and graded(s.plan, s.cursor) and s.q is None and s.phase.kind is not PhaseKind.READY:
        return s.cursor in done
    return True


def i1_s1_4(s: LessonSession) -> bool:
    return not is_open(s) or s.phase.kind is PhaseKind.READY or s.cursor < s.m


def j1(s: LessonSession, log: Sequence[Event]) -> bool:
    return i1_p(s, log) and i1_s1_1(s) and i1_s1_2(s) and i1_s1_3(s, log) and i1_s1_4(s)


# --- TUT-I2 --------------------------------------------------------------------------------------------------------------------


def i2_s2_1(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.applied == {e.cmd_id for e in log}


def i2_s2_2(s: LessonSession) -> bool:
    return s.seq == len(s.applied)


def i2_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) a command id is applied at most once; (b) `seq` is the number of accepted commands; (c) each resume raises the epoch
    by exactly one and the epoch never decreases; (d) the clock never goes back."""
    ids = [g[0].cmd_id for g in groups(log)]
    if len(ids) != len(set(ids)) or s.seq != len(ids):
        return False
    epoch = 1
    for e in log:
        if isinstance(e, SessionResumed):
            if e.epoch != epoch + 1:
                return False
            epoch = e.epoch
    times = [e.at for e in log]
    return s.epoch == epoch and times == sorted(times) and s.last_now == times[-1]


def j2(s: LessonSession, log: Sequence[Event]) -> bool:
    return i2_p(s, log) and i2_s2_1(s, log) and i2_s2_2(s)


def i2_step(before: LessonSession, command, events, after: LessonSession) -> bool:
    """What one command may do to the identity, the epoch and the clock, whatever state it started from."""
    if command.cmd_id in before.applied:
        return events == () and after == before
    if events:
        epoch_ok = command.epoch == before.epoch + 1 and after.epoch == before.epoch + 1 if type(command).__name__ == "ResumeSession" \
            else command.epoch == before.epoch and after.epoch == before.epoch
        return (epoch_ok and after.seq == before.seq + 1 and command.cmd_id in after.applied
                and after.applied == before.applied | {command.cmd_id} and after.last_now >= before.last_now
                and after.active >= before.active and command.now >= before.last_now)
    return after == before


# --- TUT-I3 --------------------------------------------------------------------------------------------------------------------


def i3_s(s: LessonSession) -> bool:
    """S3.1 to S3.3 (while open)."""
    if not is_open(s):
        return True
    prompt, response, q = s.last_prompt, s.last_response, s.q
    if s.phase.kind is PhaseKind.AWAIT_GRADED and not (prompt is not None and q is not None and prompt.qid == q.qid):
        return False
    if s.phase.kind is PhaseKind.AWAIT_OPEN and not (prompt is not None and prompt.qid is None):
        return False
    if s.phase.kind is PhaseKind.RESPONDED:
        if response is None or prompt is None or response.pid != prompt.pid:
            return False
        if q is not None and response.qid != q.qid:
            return False
    return True


def i3_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(b) every response names the prompt awaited and carries its question exactly when that prompt belonged to one; (c) a
    question is resolved only in reaction to a response to one of its own prompts."""
    awaited, latest = None, None
    for e in log:
        if isinstance(e, MoveCommitted) and e.pid is not None:
            awaited = (e.pid, None if e.move is M.REVEAL else e.qid)  # a reveal's invitation belongs to no question
        elif isinstance(e, ResponseRecorded):
            if awaited is None or (e.pid, e.qid) != awaited:
                return False
            latest = e
        elif isinstance(e, QuestionResolved) and e.outcome in (OutcomeKind.CORRECT, OutcomeKind.REVEALED) and (
                latest is None or latest.qid != e.qid):
            return False
    return s.q is None or s.q.step == s.cursor


def j3(s: LessonSession, log: Sequence[Event]) -> bool:
    return i3_p(s, log) and i1_s1_2(s) and i3_s(s)


# --- TUT-I4 --------------------------------------------------------------------------------------------------------------------


def i4_a(s: LessonSession) -> bool:
    return s.q is None or (0 <= s.q.hint <= s.plan.params.hint_levels and 0 <= s.q.redirects <= s.plan.params.redirects)


def since_ask(log: Sequence[Event], qid: str) -> list[Event]:
    """The events after the `Ask` that opened question `qid`."""
    for i, e in enumerate(log):
        if isinstance(e, MoveCommitted) and e.move is M.ASK and e.pid == qid:
            return list(log[i + 1:])
    return []


def i4_s4_1(s: LessonSession, log: Sequence[Event]) -> bool:
    if s.q is None:
        return True
    later = [e for e in since_ask(log, s.q.qid) if isinstance(e, MoveCommitted)]
    return (s.q.hint == sum(m.move is M.HINT for m in later) and s.q.redirects == sum(m.move is M.REDIRECT for m in later))


def i4_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) the counters are in range; (b) the hints of a question carry 1, 2, ... k in order; (c) a question gets at most H + R
    reactions."""
    p = s.plan.params
    level, reactions = 0, 0
    for e in log:
        if isinstance(e, MoveCommitted):
            if e.move is M.ASK:
                level, reactions = 0, 0
            elif e.move is M.HINT:
                level += 1
                reactions += 1
                if e.hint_after != level:
                    return False
            elif e.move is M.REDIRECT:
                reactions += 1
            if reactions > p.hint_levels + p.redirects:
                return False
    return i4_a(s)


def j4(s: LessonSession, log: Sequence[Event]) -> bool:
    return i4_p(s, log) and i4_s4_1(s, log) and i1_s1_2(s)


# --- TUT-I5 --------------------------------------------------------------------------------------------------------------------


def i5_s5_1(s: LessonSession) -> bool:
    return s.phase.kind is not PhaseKind.RESPONDED or (s.last_response is not None and s.last_response.classification is s.phase.classification)


def i5_s5_2(s: LessonSession, log: Sequence[Event]) -> bool:
    """`q.frus` is the sum of `w(c)` over the responses to `q` that a `Hint` or a `Redirect` answered, and below `F`."""
    if s.q is None:
        return True
    total, last = 0, None
    for e in since_ask(log, s.q.qid):
        if isinstance(e, ResponseRecorded):
            last = e.classification
        elif isinstance(e, MoveCommitted) and e.move in (M.HINT, M.REDIRECT):
            total += w(last)
    return s.q.frus == total and s.q.frus < s.plan.params.frustration_threshold


def i5_p(log: Sequence[Event], plan) -> bool:
    """(a) a `Reveal` of a question is committed only after the ladder or a frustrated answer, as its resolution records."""
    p = plan.params
    revealed = [e for e in log if isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.REVEALED]
    return all(e.hint == p.hint_levels or e.frus >= p.frustration_threshold for e in revealed)


def j5(s: LessonSession, log: Sequence[Event]) -> bool:
    return i5_p(log, s.plan) and i4_a(s) and i5_s5_1(s) and i5_s5_2(s, log)


def i5_step(before: LessonSession, events) -> bool:
    """(b) and (c) judged on the state before: what the move was a reaction to."""
    p = before.plan.params
    moves = [e for e in events if isinstance(e, MoveCommitted)]
    for e in events:
        if isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.REVEALED and not (
                e.hint == p.hint_levels or e.frus >= p.frustration_threshold):
            return False
    if not moves or before.phase.kind is not PhaseKind.RESPONDED or before.q is None:
        return True
    c, q, move = before.phase.classification, before.q, moves[0].move
    if move in (M.HINT, M.REDIRECT):
        if q.frus + w(c) >= p.frustration_threshold:
            return False
        if q.hint == p.hint_levels and (q.redirects == p.redirects or c not in (C.SILENCE, C.OFF_TOPIC)):
            return False
    if move is M.CONFIRM and c is not C.CORRECT:
        return False
    return not (c is C.CORRECT and move in (M.HINT, M.REDIRECT, M.REVEAL))


# --- TUT-I6 --------------------------------------------------------------------------------------------------------------------


def i6_p(plan, log: Sequence[Event]) -> bool:
    """(a) no move names a new word before its `Elicit` is resolved, except the move that resolves it; (b) none names the word
    of a `Check` from the `Ask` that opens it until the move that resolves it; (c) none names a held-out word."""
    resolved, open_q, cursor = set(), None, 0
    for e in log:
        if isinstance(e, MoveCommitted):
            hidden = {o for o in plan.new_objectives if o not in resolved}
            resolving = e.move in (M.CONFIRM, M.REVEAL) and open_q is not None
            if e.move is M.ASK and plan.steps[cursor].kind is StepKind.CHECK:
                hidden.add(plan.steps[cursor].o)  # the `Ask` of a recall is part of the recall (TUT-2026-11-28 b)
            if open_q is not None and not resolving:
                hidden.add(open_q)
            if resolving:
                hidden.discard(open_q)
            if any(leaks(e.text, plan.leak(o)) for o in hidden) or any(leaks(e.text, h.leak) for h in plan.held_out):
                return False
            if e.move in (M.NARRATE, M.RECAP, M.ACKNOWLEDGE):
                cursor += 1
            if e.move is M.ASK:
                open_q = plan.steps[cursor].o
        elif isinstance(e, QuestionResolved):
            if e.kind is StepKind.ELICIT and e.outcome in (OutcomeKind.CORRECT, OutcomeKind.REVEALED):
                resolved.add(e.o)
            if e.outcome is OutcomeKind.CORRECT:
                cursor += 1
            open_q = None
    return True


def i6_s6_1(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.introduced == resolved_elicits(log)


def i6_s6_2(s: LessonSession) -> bool:
    return s.q is None or s.q.kind is not StepKind.ELICIT or s.q.o not in s.introduced


def i6_s6_3(plan) -> bool:
    """WF3: no two objectives and no held-out word share a lexeme."""
    lexemes = [normalize(x.leak.lexeme) for x in plan.words]
    return len(set(lexemes)) == len(lexemes) and not set(lexemes) & {normalize(h.leak.lexeme) for h in plan.held_out}


def j6(s: LessonSession, log: Sequence[Event]) -> bool:
    return i6_p(s.plan, log) and i6_s6_1(s, log) and i6_s6_2(s) and i6_s6_3(s.plan) and i1_s1_2(s) and i1_s1_3(s, log)


# --- TUT-I7 --------------------------------------------------------------------------------------------------------------------


def independent_recalls(log: Sequence[Event]) -> set:
    return {e.o for e in log if isinstance(e, QuestionResolved) and e.kind is StepKind.CHECK and e.outcome is OutcomeKind.CORRECT
            and e.hint == 0 and e.grade is Grade.CONFIDENT}


def i7_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) a learned word has a confident, independent recall in the log; (b) learned words were introduced or are review words;
    (d) the grade of a `Correct` outcome is the grade recorded with the response it confirmed."""
    if not s.learned <= independent_recalls(log) or not s.learned <= s.introduced | s.plan.review_objectives:
        return False
    latest = None
    for e in log:
        if isinstance(e, ResponseRecorded):
            latest = e
        elif isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.CORRECT and (
                latest is None or latest.classification is not C.CORRECT or latest.grade is not e.grade):
            return False
    return True


def i7_s7_1(s: LessonSession) -> bool:
    return all(s.cursor <= s.plan.elicit_index(o) or o in s.introduced for o in s.plan.new_objectives)


def i7_s7_2(s: LessonSession) -> bool:
    r = s.last_response
    return r is None or ((r.classification is C.CORRECT) == (r.grade in (Grade.CONFIDENT, Grade.DOUBTFUL)))


def j7(s: LessonSession, log: Sequence[Event]) -> bool:
    return (i7_p(s, log) and i7_s7_1(s) and i7_s7_2(s) and i1_s1_2(s) and i1_s1_3(s, log) and i5_s5_1(s)
            and i6_s6_1(s, log))


# --- TUT-I8 --------------------------------------------------------------------------------------------------------------------


def objective_ref(s: LessonSession):
    if s.q is not None:
        return s.q.o
    return next((st.o for st in s.plan.steps[s.cursor:] if st.o is not None), None)


def i8_p(s: LessonSession, next_step, probe_allowed) -> bool:
    """(a) to (e) of TUT-I8, while open; `next_step` is the code's `next(s)` and `probe_allowed` the envelope with a pending
    `ReEngage` taken as done (f, that the items are functions of the log, is a property of folds and is checked there)."""
    if not is_open(s):
        return True
    if s.phase.awaiting and s.last_prompt is None:
        return False
    if s.phase.kind is PhaseKind.RESPONDED:
        r = s.last_response
        if r is None or r.classification is not s.phase.classification or s.last_prompt is None or r.pid != s.last_prompt.pid:
            return False
    if s.q is not None and not (s.last_prompt is not None and s.last_prompt.qid == s.q.qid and objective_ref(s) == s.q.o):
        return False
    if objective_ref(s) is None and any(st.o is not None for st in s.plan.steps[s.cursor:]):
        return False
    nxt = next_step(s)
    if nxt is None:
        return False
    return nxt.move is None or nxt.move in probe_allowed(s)


def i8_s(s: LessonSession) -> bool:
    return i1_s1_2(s) and i1_s1_4(s) and i3_s(s)


def probe(s: LessonSession) -> LessonSession:
    """The state with a pending `ReEngage` taken as done and the lesson taken as active (§8 item 5)."""
    return replace(s, reengage=False, status=Status.ACTIVE)


def next_ref(s: LessonSession, policy_pick):
    """§8 item 5, as `(kind, move)`: `SafeResponse` under a hold; `WrapUp` for a stop or a spent budget; the prompt again when
    awaiting; the policy's pick of the envelope (`policy_pick`, given the moves) for a pending response; `WrapUp` at the end of
    the plan; else the move of the next step."""
    if not is_open(s):
        return None
    if s.safety_hold:
        return ("SafeResponse", M.SAFE_RESPONSE)
    if exhausted(s):
        return ("WrapUp", M.WRAP_UP)
    if s.phase.awaiting:
        return ("ReAsk", None)
    if s.phase.kind is PhaseKind.RESPONDED:
        return ("React", policy_pick(probe(s)))
    if s.cursor == s.m:
        return ("WrapUp", M.WRAP_UP)
    return ("Present", {StepKind.NARRATE: M.NARRATE, StepKind.RECAP: M.RECAP, StepKind.ASK_OPEN: M.ASK_OPEN}.get(
        s.plan.steps[s.cursor].kind, M.ASK))


def policy_ref(s: LessonSession):
    """The policy of data-model §6: the only move of the envelope; in rule 8c the `Redirect` when `q.redirects = 0`, else the
    ladder's rung (a `Hint`, or the `Reveal` when the ladder is spent)."""
    moves = allowed_ref(s)
    if not moves:
        return None
    if len(moves) == 1:
        return next(iter(moves))
    return M.REDIRECT if s.q.redirects == 0 else next(iter(moves - {M.REDIRECT}))


def j8(s: LessonSession, log: Sequence[Event], next_step) -> bool:
    return i8_p(s, next_step, lambda t: allowed_ref(probe(t))) and i8_s(s)


# --- TUT-I9 --------------------------------------------------------------------------------------------------------------------


def i9_s9_3(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.active == accounted_active(log)


def i9_s9_4(s: LessonSession, log: Sequence[Event]) -> bool:
    """S9.4 (TUT-2026-11-28 b): a recorded request to stop is never lost: the log holds a `StopRequest` response only if the flag
    is set."""
    return s.stop_requested or not any(isinstance(e, ResponseRecorded) and e.classification is C.STOP_REQUEST for e in log)


def i9_step(before: LessonSession, events, after: LessonSession, log_before: Sequence[Event] = ()) -> bool:
    """P judged on the facts before: once the stop was asked for or the budget is spent, only closing moves; S9.1 and S9.2."""
    if after.active < before.active or after.last_now < before.last_now or (before.stop_requested and not after.stop_requested):
        return False
    moves = [e.move for e in events if isinstance(e, MoveCommitted)]
    asked = any(isinstance(e, ResponseRecorded) and e.classification is C.STOP_REQUEST for e in log_before)
    return not ((exhausted(before) or asked) and any(m in TEACHING for m in moves))


def j9(s: LessonSession, log: Sequence[Event]) -> bool:
    return i9_s9_3(s, log) and i9_s9_4(s, log) and exhausted_history_ok(s, log)


def exhausted_history_ok(s: LessonSession, log: Sequence[Event]) -> bool:
    """No teaching move was committed while the stop was asked for or the budget was spent, judged at the time of each move by
    the facts of the log up to the command before it."""
    stop, paused, active, previous = False, False, timedelta(0), None
    for group in groups(log):
        first = group[0]
        spent = stop or active >= timedelta(seconds=budget_s(s))  # the state before this command
        if any(isinstance(e, MoveCommitted) and e.move in TEACHING for e in group) and spent:
            return False
        if previous is not None and not isinstance(first, SessionResumed) and not paused:
            active += first.at - previous
        previous = first.at
        for e in group:
            if isinstance(e, ResponseRecorded) and e.classification is C.STOP_REQUEST:
                stop = True
            if isinstance(e, SessionPaused):
                paused = True
            if isinstance(e, SessionResumed):
                paused = False
    return True


# --- TUT-I10 -------------------------------------------------------------------------------------------------------------------


def i10_p(log: Sequence[Event]) -> bool:
    """After an unsafe response the only tutor move is the safe response, and it ends the session with `Ended(Safety)`."""
    unsafe = False
    for group in groups(log):
        for e in group:
            if isinstance(e, MoveCommitted) and unsafe and e.move is not M.SAFE_RESPONSE:
                return False
            if isinstance(e, MoveCommitted) and e.move is M.SAFE_RESPONSE:
                closes = [x for x in group if isinstance(x, SessionClosed)]
                if len(closes) != 1 or closes[0].status is not Status.ENDED or closes[0].reason.value != "Safety":
                    return False
            if isinstance(e, ResponseRecorded) and e.classification is C.UNSAFE:
                unsafe = True
    return True


def i10_s(s: LessonSession, log: Sequence[Event]) -> bool:
    if not is_open(s):
        return True
    unsafe = any(isinstance(e, ResponseRecorded) and e.classification is C.UNSAFE for e in log)
    return s.safety_hold == unsafe and (not s.safety_hold or s.phase == responded(C.UNSAFE))


def j10(s: LessonSession, log: Sequence[Event]) -> bool:
    return i10_p(log) and i10_s(s, log)


# --- the decision and the events of a command, from §4, §5 and §6 --------------------------------------------------------------


def forbidden_ref(s: LessonSession, move: MoveType) -> list:
    """The lexeme specs a text for `move` may not leak (§6, with the amendment of TUT-2026-11-28 b: the word of the question the
    lesson is about to ask is hidden too)."""
    plan = s.plan
    hidden = {o for o in plan.new_objectives if o not in s.introduced}
    if s.q is not None:
        hidden.add(s.q.o)
    elif s.phase.kind is PhaseKind.READY and s.cursor < s.m and graded(plan, s.cursor):
        hidden.add(plan.steps[s.cursor].o)
    if move in (M.CONFIRM, M.REVEAL) and s.q is not None:
        hidden.discard(s.q.o)
    return [plan.leak(o) for o in hidden] + [h.leak for h in plan.held_out]


def verdict_valid(command) -> bool:
    """`valid(verdict, text)`: it exists, is bound to the text's SHA-256, allows speech and its policy was not revoked."""
    import hashlib
    v = command.verdict
    return (v is not None and v.text_hash == hashlib.sha256(command.text.encode("utf-8")).hexdigest()
            and v.kind in ("Allow", "Preapproved") and v.policy_version not in command.revoked_policies)


def decision_ref(s: LessonSession, command) -> str:
    """`duplicate`, `accept` or `reject`, by §5's generic rules in order and then the command's own guard (§4)."""
    name = type(command).__name__
    if command.cmd_id in s.applied:
        return "duplicate"
    if s.status in (Status.COMPLETED, Status.ENDED):
        return "reject"
    if command.epoch != (s.epoch + 1 if name == "ResumeSession" else s.epoch) or command.now < s.last_now:
        return "reject"
    if name == "RecordResponse":
        grade_ok = (command.classification is C.CORRECT) == (command.grade in (Grade.CONFIDENT, Grade.DOUBTFUL))
        ok = (s.status is Status.ACTIVE and s.phase.awaiting and s.last_prompt is not None and command.pid == s.last_prompt.pid
              and not s.reengage and grade_ok)
    elif name == "CommitMove":
        ok = (s.status is Status.ACTIVE and command.move in allowed_ref(s) and verdict_valid(command)
              and not any(leaks(command.text, spec) for spec in forbidden_ref(s, command.move)))
    elif name == "PauseSession":
        ok = s.status is Status.ACTIVE
    elif name == "ResumeSession":
        ok = True
    else:
        ok = command.reason in END_COMMAND_REASONS
    return "accept" if ok else "reject"


def _active_after(s: LessonSession, now, resuming: bool = False) -> timedelta:
    return s.active if resuming or s.status is Status.PAUSED else s.active + (now - s.last_now)


def events_ref(s: LessonSession, command) -> list[tuple[type, dict]]:
    """The events an accepted command produces, as `(type, the fields they must have)`: §4's table."""
    name, c, q, now = type(command).__name__, s.phase.classification, s.q, command.now
    base = dict(cmd_id=command.cmd_id, at=now)
    if name == "RecordResponse":
        return [(ResponseRecorded, dict(base, pid=command.pid, qid=s.last_prompt.qid, text=command.text,
                                        classification=command.classification, grade=command.grade, meta=command.meta))]
    if name == "PauseSession":
        return [(SessionPaused, dict(base, reason=command.reason))]
    if name == "ResumeSession":
        pending = s.phase.kind is PhaseKind.RESPONDED and c not in (C.UNSAFE, C.STOP_REQUEST)
        return [(SessionResumed, dict(base, epoch=s.epoch + 1, gap_s=command.gap_s, discard=pending and command.gap_s > s.plan.params.discard_gap_s,
                                      connection_id=command.connection_id))]
    if name == "EndSession":
        return [(SessionClosed, dict(base, status=Status.ENDED, reason=command.reason, active_s=int(_active_after(s, now).total_seconds())))]
    mv = command.move
    move = dict(base, move=mv, text=command.text, verdict=command.verdict, meta=command.meta,
                envelope=tuple(sorted(allowed_ref(s), key=lambda m: m.value)), policy_reason=reason_ref(s, mv))
    if mv is M.ASK:
        return [(MoveCommitted, dict(move, pid=command.cmd_id, qid=command.cmd_id))]
    if mv is M.ASK_OPEN:
        return [(MoveCommitted, dict(move, pid=command.cmd_id))]
    if mv is M.HINT:
        return [(MoveCommitted, dict(move, pid=command.cmd_id, qid=q.qid, hint_after=q.hint + 1, frus_after=q.frus + w(c)))]
    if mv is M.REDIRECT:
        return [(MoveCommitted, dict(move, pid=command.cmd_id, qid=q.qid, redirects_after=q.redirects + 1, frus_after=q.frus + w(c)))]
    resolved = dict(base, qid=getattr(q, "qid", None), o=getattr(q, "o", None), kind=getattr(q, "kind", None), step=getattr(q, "step", None),
                    hint=getattr(q, "hint", None))
    if mv is M.CONFIRM:
        return [(MoveCommitted, dict(move, qid=q.qid)), (QuestionResolved, dict(resolved, outcome=OutcomeKind.CORRECT, frus=q.frus + w(c),
                                                                                  grade=s.last_response.grade if s.last_response is not None else None))]
    if mv is M.REVEAL:
        return [(MoveCommitted, dict(move, pid=command.cmd_id, qid=q.qid)),
                (QuestionResolved, dict(resolved, outcome=OutcomeKind.REVEALED, frus=q.frus + w(c), grade=None))]
    if mv is M.RE_ENGAGE and s.phase.awaiting:
        return [(MoveCommitted, dict(move, pid=command.cmd_id, qid=s.last_prompt.qid if s.last_prompt is not None else None))]
    if mv in CLOSING:
        events = [(MoveCommitted, move)]
        if q is not None:
            events.append((QuestionResolved, dict(resolved, outcome=OutcomeKind.UNFINISHED, frus=q.frus, grade=None)))
        if mv is M.SAFE_RESPONSE:
            status, reason = Status.ENDED, EndReason.SAFETY
        elif s.cursor == s.m:
            status, reason = Status.COMPLETED, None
        else:
            status, reason = Status.ENDED, EndReason.CHILD_STOPPED if s.stop_requested else EndReason.TIME_BUDGET
        events.append((SessionClosed, dict(base, status=status, reason=reason, active_s=int(_active_after(s, now).total_seconds()))))
        return events
    return [(MoveCommitted, move)]
