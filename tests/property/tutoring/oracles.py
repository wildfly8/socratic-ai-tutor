"""Independent oracles for TUT-I1 to TUT-I10: the predicates of `specs/001-tutoring/invariants.md`, the envelope of data-model §6,
the reading of §5a, the evidence of §5b and the fold of §7, written from the spec's text and not from the code
(docs/implementing-a-context.md, `pt-step`).

Nothing here calls `decide`, `evolve`, `envelope`, `forbidden`, `policy`, `resume` or `read_response`; the only things shared with
the implementation are its data types and `states` and `covers` of the shared kernel (A3: pure and deterministic). `J(state, log)`
is the strengthened invariant of one invariant: the state is a `LessonSession`, the log the events the session has produced (the
data model's history variable, which a test keeps and the aggregate does not). The coherence conjuncts hold while the session is
open (`invariants.md`, "Coherence conjuncts hold while the session is open").

`RefFold` is the reference of `evolve`: the data model's §5 rule 5 and §7 as a loop over plain attributes; `events_ref` is what an
accepted command produces (§4, §5a, §5b), as real events. A J-state is built from them, so a test of `decide` depends on neither
the implementation's `evolve` nor its `decide`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

from socratic_ai_tutor.shared.lexicon import TermSpec, covers, states
from socratic_ai_tutor.tutoring.domain import (
    Band,
    ClaimRef,
    EndReason,
    Event,
    Evidence,
    Grade,
    Label,
    LessonSession,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PhaseKind,
    Prompt,
    Question,
    QuestionResolved,
    Reading,
    Response,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    Status,
    StepKind,
)
from socratic_ai_tutor.tutoring.domain.values import AWAIT_ANSWER, AWAIT_OPEN, READY, responded

L = Label
M = MoveType
R = Reading
H = 4  # the ladder's levels
S = 3  # the first level whose move states or models the claim
WEIGHT = {L.FRUSTRATED: 3, L.UNCERTAIN: 1, L.SILENCE: 1}  # w(c); otherwise 0
TEACHING = frozenset(MoveType) - {M.WRAP_UP, M.SAFE_RESPONSE}
CLOSING = frozenset({M.WRAP_UP, M.SAFE_RESPONSE})
END_COMMAND_REASONS = frozenset({EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW})
ACKNOWLEDGED = (OutcomeKind.ARTICULATED, OutcomeKind.EXPLAINED)  # resolved: the claim's terms may be stated afterwards
STEP_MOVE = {StepKind.FRAME: M.FRAME, StepKind.GUIDE: M.ASK, StepKind.SUMMARISE: M.SUMMARISE}


def w(c: Label | None) -> int:
    return WEIGHT.get(c, 0)  # type: ignore[arg-type]


# --- views of the plan, the state and the log ------------------------------------------------------------------------------


def is_guide(plan, j: int) -> bool:
    return plan.steps[j].kind is StepKind.GUIDE


def claim_ref(plan, j: int) -> ClaimRef:
    step = plan.steps[j]
    return ClaimRef(step.inquiry.inquiry_id, step.inquiry.version, step.claim)


def claim_of(plan, ref: ClaimRef):
    return next(c for c in plan.claims if c.ref == ref)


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


def resolutions_of(log: Sequence[Event]) -> list[QuestionResolved]:
    return [e for e in log if isinstance(e, QuestionResolved)]


def resolved_steps(log: Sequence[Event]) -> set[int]:
    return {e.step for e in resolutions_of(log) if e.outcome in ACKNOWLEDGED}


def released_in(log: Sequence[Event]) -> set[ClaimRef]:
    return {e.claim for e in resolutions_of(log) if e.outcome in ACKNOWLEDGED}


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


# --- the reading of a contribution (§5a) and the evidence of a resolution (§5b) ---------------------------------------------------


def read_ref(plan, q: Question | None, text, label: Label, band: Band) -> tuple[tuple[str, ...], str | None, Reading | None, Grade | None]:
    """`(found, misconception, reading, grade)`: `q` is the open question when the phase is `AwaitAnswer`, none in `AwaitOpen`."""
    if q is None:
        return (), None, None, None
    claim = claim_of(plan, q.claim)
    said = text.reveal() if text is not None else ""
    attempt = label in (L.CLAIM, L.UNCERTAIN) and text is not None
    found = tuple(sorted(e.id for e in claim.rubric if attempt and covers(said, e.accepts)))
    misconception = next((m.id for m in claim.misconceptions if attempt and states(said, m.trigger)), None)
    everything = {e.id for e in claim.rubric}
    if set(found) == everything and misconception is None:
        reading = R.COVERS
    elif not found:
        reading = R.MISSES
    else:
        reading = R.PARTIAL
    grade = None
    if reading is R.COVERS:
        grade = Grade.CONFIDENT if label is L.CLAIM and band is Band.HIGH else Grade.DOUBTFUL if (label is L.UNCERTAIN or band is Band.LOW) else None
    return found, misconception, reading, grade


def evidence_ref(ladder: int, grade: Grade | None) -> Evidence:
    """§5b: `Independent` below level `S` with a confident grade, `Unverified` below `S` with a doubtful one, `Supported` from `S` on."""
    if ladder >= S:
        return Evidence.SUPPORTED
    return Evidence.INDEPENDENT if grade is Grade.CONFIDENT else Evidence.UNVERIFIED


# --- the reference fold: data-model §5 rule 5 and §7, one event at a time ------------------------------------------------------


class RefFold:
    """The reference of `evolve`, one event at a time: data-model §5 rule 5 and §7 over plain attributes. `state()` is the
    `LessonSession` the events so far stand for."""

    def __init__(self, first: SessionStarted) -> None:
        assert isinstance(first, SessionStarted)
        self.ids = (first.session_id, first.learner_id, first.plan, first.consent_epoch_at_start)
        self.plan, self.steps = first.plan, first.plan.steps
        self.status, self.reason, self.epoch = Status.ACTIVE, None, first.epoch
        self.applied: set[str] = set()
        self.seq = self.version = 0
        self.now, self.active = first.at, timedelta(0)
        self.cursor, self.phase, self.q = 0, READY, None
        self.released: set[ClaimRef] = set()
        self.articulated: set[ClaimRef] = set()
        self.resolutions: list[QuestionResolved] = []
        self.prompt = self.response = None
        self.stop = self.hold = self.reengage = False
        self.feed(first)

    @classmethod
    def from_state(cls, s: LessonSession) -> RefFold:
        """The fold continuing from any state (a J-state need not be the fold of a log): to apply new events to it."""
        fold = cls.__new__(cls)
        fold.ids = (s.session_id, s.learner_id, s.plan, s.consent_epoch_at_start)
        fold.plan, fold.steps = s.plan, s.plan.steps
        fold.status, fold.reason, fold.epoch = s.status, s.end_reason, s.epoch
        fold.applied, fold.seq, fold.version, fold.now, fold.active = set(s.applied), s.seq, s.version, s.last_now, s.active
        fold.cursor, fold.phase, fold.q = s.cursor, s.phase, s.q
        fold.released, fold.articulated, fold.resolutions = set(s.released), set(s.articulated), list(s.resolutions)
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
            self.phase = responded(e.label)
            self.response = Response(e.pid, e.qid, e.text, e.label, e.found, e.misconception, e.band, e.reading, e.grade, False)
            self.hold = self.hold or e.label is L.DISCLOSURE
            self.stop = self.stop or e.label is L.STOP
        elif isinstance(e, MoveCommitted):
            self.move(e)
        elif isinstance(e, QuestionResolved):
            self.resolve(e)
        elif isinstance(e, SessionPaused):
            self.status = Status.PAUSED
        elif isinstance(e, SessionResumed):
            self.status, self.epoch, self.reengage = Status.ACTIVE, e.epoch, True
            if e.discard:
                self.phase = AWAIT_ANSWER if self.q is not None else AWAIT_OPEN
                if self.response is not None:  # the contribution is kept, marked stale
                    self.response = replace(self.response, stale=True)
        elif isinstance(e, SessionClosed):
            self.status, self.reason = e.status, e.reason

    def move(self, e: MoveCommitted) -> None:
        q, mv = self.q, e.move
        if mv in (M.FRAME, M.SUMMARISE):
            self.cursor += 1
        elif mv is M.ASK:
            self.q = Question(e.pid, self.cursor, claim_ref(self.plan, self.cursor), 0, 0, 0, 0)
            self.phase, self.prompt = AWAIT_ANSWER, Prompt(e.pid, mv, e.text, e.pid)
        elif mv is M.SCAFFOLD:
            self.q = replace(q, ladder=e.ladder_after, frus=e.frus_after)
            self.phase, self.prompt = AWAIT_ANSWER, Prompt(e.pid, mv, e.text, q.qid)
        elif mv in (M.PROBE, M.CHALLENGE):
            self.q = replace(q, follow=e.follow_after, frus=e.frus_after)
            self.phase, self.prompt = AWAIT_ANSWER, Prompt(e.pid, mv, e.text, q.qid)
        elif mv is M.REDIRECT:
            self.q = replace(q, redirects=e.redirects_after, frus=e.frus_after)
            self.phase, self.prompt = AWAIT_ANSWER, Prompt(e.pid, mv, e.text, q.qid)
        elif mv is M.RE_ENGAGE:
            self.reengage = False
            if self.phase.awaiting:  # the welcome that re-asks the prompt the session waits for
                self.prompt = Prompt(e.pid, mv, e.text, self.prompt.qid if self.prompt is not None else None)
            if e.redirects_after is not None:  # the nudge after a silence (rule 8c)
                self.q = replace(q, redirects=e.redirects_after, frus=e.frus_after)
                self.phase, self.prompt = AWAIT_ANSWER, Prompt(e.pid, mv, e.text, q.qid)
        elif mv is M.ACKNOWLEDGE and e.qid is None:  # the reply to a check-in is acknowledged and the session goes on
            self.phase, self.cursor = READY, self.cursor + 1
        elif mv is M.EXPLAIN:  # the check-in: no question is open after it, and its reply is credited to none
            self.phase, self.prompt = AWAIT_OPEN, Prompt(e.pid, mv, e.text, None)

    def resolve(self, e: QuestionResolved) -> None:
        self.resolutions.append(e)
        if e.outcome in ACKNOWLEDGED:
            self.released.add(e.claim)
        if e.outcome is OutcomeKind.ARTICULATED:
            if e.evidence is Evidence.INDEPENDENT:
                self.articulated.add(e.claim)
            self.cursor, self.phase = self.cursor + 1, READY
        self.q = None

    def state(self) -> LessonSession:
        return LessonSession(
            *self.ids[:4], status=self.status, end_reason=self.reason, epoch=self.epoch, applied=frozenset(self.applied), seq=self.seq,
            version=self.version, last_now=self.now, active=self.active, cursor=self.cursor, phase=self.phase, q=self.q,
            released=frozenset(self.released), articulated=frozenset(self.articulated), resolutions=tuple(self.resolutions),
            last_prompt=self.prompt, last_response=self.response, stop_requested=self.stop, safety_hold=self.hold,
            reengage=self.reengage)


def ref_fold(log: Sequence[Event]) -> LessonSession:
    """The state a log stands for, by the reference fold."""
    fold = RefFold(log[0])  # type: ignore[arg-type]
    for event in log[1:]:
        fold.feed(event)
    return fold.state()


# --- the envelope of §6, one rule at a time ----------------------------------------------------------------------------------


def rule_ref(s: LessonSession) -> str:
    """The number of the rule of data-model §6 that applies in `s` (`none` when the session is not active, or no rule matches)."""
    plan, p = s.plan, s.plan.params
    if s.status is not Status.ACTIVE:
        return "none"
    if s.safety_hold:
        return "1"
    if s.stop_requested or s.active >= timedelta(seconds=p.budget_s - p.wrap_up_reserve_s):
        return "2"
    if s.reengage:
        return "3"
    if s.phase.kind in (PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_ANSWER):
        return "4"
    if s.phase.kind is PhaseKind.READY:
        return "5" if s.cursor == len(plan.steps) else "6" if s.cursor < len(plan.steps) else "none"
    c, q = s.phase.label, s.q
    if q is None:
        return "7"
    if s.last_response is not None and s.last_response.reading is R.COVERS:
        return "8a"
    if c is L.QUESTION or q.frus + w(c) >= p.frustration_threshold:
        return "8b"
    return "8c" if c in (L.SILENCE, L.OFF_TOPIC) and q.redirects < p.redirects else "8d"


def followups_ref(s: LessonSession) -> frozenset[MoveType]:
    """Offered only while `q.follow < K ∧ q.ladder < H`: `{Probe, Challenge}` after a recognised misconception, `{Probe}` after a
    partial claim that matched none."""
    q, r = s.q, s.last_response
    if q is None or r is None or not (q.follow < s.plan.params.follow_ups and q.ladder < H):
        return frozenset()
    if r.misconception is not None:
        return frozenset({M.PROBE, M.CHALLENGE})
    if s.phase.label is L.CLAIM and r.reading is R.PARTIAL:
        return frozenset({M.PROBE})
    return frozenset()


def allowed_ref(s: LessonSession) -> frozenset[MoveType]:
    """`allowed(s)`: the first matching rule of the table of data-model §6 applies."""
    plan = s.plan
    rule = rule_ref(s)
    if rule == "none" or rule == "4":
        return frozenset()
    if rule == "1":
        return frozenset({M.SAFE_RESPONSE})
    if rule in ("2", "5"):
        return frozenset({M.WRAP_UP})
    if rule == "3":
        return frozenset({M.RE_ENGAGE})
    if rule == "6":
        return frozenset({STEP_MOVE[plan.steps[s.cursor].kind]})
    if rule == "7" or rule == "8a":
        return frozenset({M.ACKNOWLEDGE})
    if rule == "8b":
        return frozenset({M.EXPLAIN})
    q, c = s.q, s.phase.label
    ladder = frozenset({M.SCAFFOLD}) if q.ladder < H else frozenset({M.EXPLAIN})
    if rule == "8c":
        return ladder | {M.RE_ENGAGE if c is L.SILENCE else M.REDIRECT}
    return ladder | followups_ref(s)


def policy_ref(s: LessonSession) -> MoveType | None:
    """The policy of §6: the only element; in rule 8c the nudge; in rule 8d the follow-up if one is offered (`Probe` while the
    question has had none, `Challenge` after that when a misconception is recognised), else the ladder's element."""
    moves = allowed_ref(s)
    if not moves:
        return None
    if len(moves) == 1:
        return next(iter(moves))
    if rule_ref(s) == "8c":
        return M.RE_ENGAGE if s.phase.label is L.SILENCE else M.REDIRECT
    follow = moves & {M.PROBE, M.CHALLENGE}
    if follow:
        return M.CHALLENGE if M.CHALLENGE in follow and s.q.follow >= 1 else M.PROBE
    return next(iter(moves))


REASON_OF_RULE = {"1": "safety_hold", "2": "stop_or_budget", "3": "re_engage", "5": "lesson_done", "6": "next_step", "7": "acknowledge",
                  "8a": "articulated", "8c": "redirect"}


def reason_ref(s: LessonSession, move: MoveType) -> str:
    """`policyReason` of a move committed in `s` (data-model §6, TUT-D26): by the rule that offered it, and `override` for a move of
    the envelope that the policy did not pick."""
    if move is not policy_ref(s):
        return "override"
    rule = rule_ref(s)
    if rule in REASON_OF_RULE:
        return REASON_OF_RULE[rule]
    if rule == "8b":
        return "learner_asked" if s.phase.label is L.QUESTION else "frustrated"
    return {M.PROBE: "probe", M.CHALLENGE: "challenge", M.SCAFFOLD: "next_scaffold", M.EXPLAIN: "ladder_spent"}[move]


def forbidden_ref(s: LessonSession, move: MoveType) -> list[TermSpec]:
    """The term specs a text for `move` may not state (§6): the concealed terms of every claim whose question is not resolved,
    except the claim of the open question for the move that resolves it, and the held-out terms."""
    plan = s.plan
    hidden = [c for c in plan.claims if c.ref not in s.released]
    if move in (M.ACKNOWLEDGE, M.EXPLAIN) and s.q is not None:
        hidden = [c for c in hidden if c.ref != s.q.claim]
    return [t for c in hidden for t in c.terms] + [t for h in plan.held_out for t in h.terms]


# --- TUT-I1 --------------------------------------------------------------------------------------------------------------------

LEGAL_TRANSITIONS = {("Active", "Paused"), ("Paused", "Active"), ("Active", "Active"), ("Active", "Completed"),
                     ("Active", "Ended"), ("Paused", "Ended")}


def i1_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) the status changes only along the legal transitions; (b) no event follows `SessionClosed`; (c) `Completed` means the
    cursor at the end, no open question and every `Guide` step resolved by an articulation or an explanation."""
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
        return s.cursor == s.m and s.q is None and all(j in done for j in range(s.m) if is_guide(s.plan, j))
    return True


def i1_s1_1(s: LessonSession) -> bool:
    return s.cursor <= s.m


def i1_s1_2(s: LessonSession) -> bool:
    """Phase-question coherence."""
    if not is_open(s):
        return True
    if s.phase.kind is PhaseKind.AWAIT_ANSWER and s.q is None:
        return False
    if s.phase.kind in (PhaseKind.READY, PhaseKind.AWAIT_OPEN) and s.q is not None:
        return False
    if s.q is not None:
        return s.cursor < s.m and s.q.step == s.cursor and is_guide(s.plan, s.cursor) and s.q.claim == claim_ref(s.plan, s.cursor)
    return True


def i1_s1_3(s: LessonSession, log: Sequence[Event]) -> bool:
    """Resolution coverage."""
    if not is_open(s):
        return True
    done = resolved_steps(log)
    if not all(j in done for j in range(min(s.cursor, s.m)) if is_guide(s.plan, j)):
        return False
    pending = s.cursor < s.m and s.q is None and s.phase.kind is not PhaseKind.READY  # the check-in of an explanation, or the reply to it
    if any(j > s.cursor or (j == s.cursor and not pending) for j in done):  # nothing at or above the cursor is resolved (TUT-2026-12-03 d)
        return False
    if pending:
        explained = {e.step for e in resolutions_of(log) if e.outcome is OutcomeKind.EXPLAINED}
        return is_guide(s.plan, s.cursor) and s.cursor in explained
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
        resuming = type(command).__name__ == "ResumeSession"
        epoch_ok = command.epoch == before.epoch + 1 and after.epoch == before.epoch + 1 if resuming \
            else command.epoch == before.epoch and after.epoch == before.epoch
        return (epoch_ok and after.seq == before.seq + 1 and command.cmd_id in after.applied
                and after.applied == before.applied | {command.cmd_id} and after.last_now >= before.last_now
                and after.active >= before.active and command.now >= before.last_now)
    return after == before


# --- TUT-I3 --------------------------------------------------------------------------------------------------------------------


def i3_s(s: LessonSession) -> bool:
    """S3.1 to S3.4 (while open): S3.2 and S3.4 are the amended ones (TUT-2026-12-03 d), see invariants.md."""
    if not is_open(s):
        return True
    prompt, response, q = s.last_prompt, s.last_response, s.q
    if s.phase.kind is PhaseKind.AWAIT_ANSWER and not (prompt is not None and q is not None and prompt.qid == q.qid):
        return False
    if s.phase.kind is PhaseKind.AWAIT_OPEN and not (prompt is not None and prompt.qid is None):
        return False
    if s.phase.kind is PhaseKind.RESPONDED:
        if response is None or prompt is None or response.pid != prompt.pid or response.qid != prompt.qid:
            return False
        if response.qid != (q.qid if q is not None else None):
            return False
    return True


def i3_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(b) every response names the prompt awaited and carries its question exactly when that prompt belonged to one; (c) a
    question is resolved only in reaction to a response to one of its own prompts."""
    awaited, latest = None, None
    for e in log:
        if isinstance(e, MoveCommitted) and e.pid is not None:
            awaited = (e.pid, None if e.move is M.EXPLAIN else e.qid)  # the check-in of an explanation belongs to no question
        elif isinstance(e, ResponseRecorded):
            if awaited is None or (e.pid, e.qid) != awaited:
                return False
            latest = e
        elif isinstance(e, QuestionResolved) and e.outcome in ACKNOWLEDGED and (latest is None or latest.qid != e.qid):
            return False
    return s.q is None or s.q.step == s.cursor


def j3(s: LessonSession, log: Sequence[Event]) -> bool:
    return i3_p(s, log) and i1_s1_2(s) and i3_s(s)


# --- TUT-I4 --------------------------------------------------------------------------------------------------------------------


def i4_a(s: LessonSession) -> bool:
    p = s.plan.params
    return s.q is None or (0 <= s.q.ladder <= H and 0 <= s.q.redirects <= p.redirects and 0 <= s.q.follow <= p.follow_ups)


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
    return (s.q.ladder == sum(m.move is M.SCAFFOLD for m in later)
            and s.q.redirects == sum(m.redirects_after is not None for m in later)
            and s.q.follow == sum(m.move in (M.PROBE, M.CHALLENGE) for m in later))


def i4_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) the counters are in range; (b) the scaffolds of a question carry 1, 2, ... in order and each question starts at 0; (c) a
    question gets at most H + R + K reactions, and once the ladder is spent the next contribution is met by the credit, the
    explanation, or (silence or off-topic, redirects left) a nudge."""
    p = s.plan.params
    level, reactions = 0, 0
    for e in log:
        if isinstance(e, MoveCommitted):
            if e.move is M.ASK:
                level, reactions = 0, 0
            elif e.move is M.SCAFFOLD:
                level += 1
                reactions += 1
                if e.ladder_after != level:
                    return False
            elif e.move in (M.PROBE, M.CHALLENGE, M.REDIRECT) or e.redirects_after is not None:
                reactions += 1
            if reactions > H + p.redirects + p.follow_ups:
                return False
    if s.q is not None and s.q.ladder == H and s.phase.kind is PhaseKind.RESPONDED and not (s.reengage or s.safety_hold or exhausted(s)):
        c = s.phase.label
        if not (c in (L.SILENCE, L.OFF_TOPIC) and s.q.redirects < p.redirects) and not allowed_ref(s) <= {M.ACKNOWLEDGE, M.EXPLAIN}:
            return False
    return i4_a(s)


def j4(s: LessonSession, log: Sequence[Event]) -> bool:
    return i4_p(s, log) and i4_s4_1(s, log) and i1_s1_2(s)


# --- TUT-I5 --------------------------------------------------------------------------------------------------------------------


def i5_s5_1(s: LessonSession) -> bool:
    return s.phase.kind is not PhaseKind.RESPONDED or (s.last_response is not None and s.last_response.label is s.phase.label)


def i5_s5_2(s: LessonSession, log: Sequence[Event]) -> bool:
    """`q.frus` is the sum of `w(c)` over the contributions to `q` that a non-resolving reaction answered, and below `F`."""
    if s.q is None:
        return True
    total, last = 0, None
    for e in since_ask(log, s.q.qid):
        if isinstance(e, ResponseRecorded):
            last = e.label
        elif isinstance(e, MoveCommitted) and (e.move in (M.SCAFFOLD, M.PROBE, M.CHALLENGE, M.REDIRECT) or e.redirects_after is not None):
            total += w(last)
    return s.q.frus == total and s.q.frus < s.plan.params.frustration_threshold


def i5_p(log: Sequence[Event], plan) -> bool:
    """(a) an `Explain` of a question is committed only after a question of the learner, a frustration at the threshold or a spent
    ladder, as its resolution records."""
    p = plan.params
    last = None
    for e in log:
        if isinstance(e, ResponseRecorded):
            last = e.label
        elif (isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.EXPLAINED and last is not L.QUESTION
              and e.frus < p.frustration_threshold and e.ladder != H):
            return False
    return True


def j5(s: LessonSession, log: Sequence[Event]) -> bool:
    return i5_p(log, s.plan) and i4_a(s) and i5_s5_1(s) and i5_s5_2(s, log)


def i5_step(before: LessonSession, events) -> bool:
    """(a) to (c) judged on the state before: what the move was a reaction to. A closing move or the welcome (rules 1 to 3) is no
    reaction; a covering response is met by the credit or by one of those, never by a scaffold, a follow-up, a redirect or an
    explanation; a response that does not cover is never credited."""
    p = before.plan.params
    moves = [e for e in events if isinstance(e, MoveCommitted)]
    if not moves or before.phase.kind is not PhaseKind.RESPONDED or before.q is None:
        return True
    c, q, move, r = before.phase.label, before.q, moves[0].move, before.last_response.reading
    nudge = move is M.RE_ENGAGE and moves[0].redirects_after is not None
    if move is M.EXPLAIN and not (c is L.QUESTION or q.frus + w(c) >= p.frustration_threshold or q.ladder == H):
        return False
    withholding = move in (M.SCAFFOLD, M.PROBE, M.CHALLENGE, M.REDIRECT) or nudge
    if withholding:
        if c is L.QUESTION or q.frus + w(c) >= p.frustration_threshold:
            return False
        if q.ladder == H and (q.redirects == p.redirects or c not in (L.SILENCE, L.OFF_TOPIC)):
            return False
    credits = move is M.ACKNOWLEDGE and moves[0].qid is not None
    if credits and r is not R.COVERS:
        return False
    return not (r is R.COVERS and (withholding or move is M.EXPLAIN))


# --- TUT-I6 --------------------------------------------------------------------------------------------------------------------


def i6_p(plan, log: Sequence[Event]) -> bool:
    """(a) no move states the concealed term of a claim before its question is resolved, except the move that resolves it; (b) none
    states a held-out term; (c) the `Ask` that opens a question states none of its claim's terms (it is no exception to (a))."""
    released: set[ClaimRef] = set()
    for group in groups(log):
        resolved = {e.claim for e in group if isinstance(e, QuestionResolved) and e.outcome in ACKNOWLEDGED}
        for e in group:
            if isinstance(e, MoveCommitted):
                exempt = resolved if e.move in (M.ACKNOWLEDGE, M.EXPLAIN) else set()  # the move that resolves the question
                hidden = [c for c in plan.claims if c.ref not in released and c.ref not in exempt]
                terms = [t for c in hidden for t in c.terms] + [t for h in plan.held_out for t in h.terms]
                if any(states(e.text, t) for t in terms):
                    return False
        released |= resolved
    return True


def i6_s6_1(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.released == released_in(log)


def i6_s6_2(s: LessonSession) -> bool:
    return s.q is None or s.q.claim not in s.released


def i6_s6_3(plan) -> bool:
    """WF3: no form is shared between the concealed terms of two claims, or of a claim and the held-out terms."""
    from socratic_ai_tutor.shared.lexicon import normalize
    owners = [{normalize(f) for t in c.terms for f in t.forms} for c in plan.claims]
    owners += [{normalize(f) for t in h.terms for f in t.forms} for h in plan.held_out[:0]]
    held = set().union(*({normalize(f) for t in h.terms for f in t.forms} for h in plan.held_out)) if plan.held_out else set()
    pairs_disjoint = all(not (a & b) for i, a in enumerate(owners) for b in owners[i + 1:])
    return pairs_disjoint and all(not (a & held) for a in owners)


def j6(s: LessonSession, log: Sequence[Event]) -> bool:
    return i6_p(s.plan, log) and i6_s6_1(s, log) and i6_s6_2(s) and i6_s6_3(s.plan) and i1_s1_2(s) and i1_s1_3(s, log)


# --- TUT-I7 --------------------------------------------------------------------------------------------------------------------


def i7_p(s: LessonSession, log: Sequence[Event]) -> bool:
    """(a) an articulated claim has an independent articulation in the log, below level `S`, in reaction to a confident claim that
    covers the rubric; (b) `articulated ⊆ released ⊆ C`; (c) only that resolution adds to `articulated`; (d) the grade of an
    articulation is the one recorded with the response it acknowledged, and its evidence the function of §5b."""
    latest = None
    credited: set[ClaimRef] = set()
    for e in log:
        if isinstance(e, ResponseRecorded):
            latest = e
        elif isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.ARTICULATED:
            if latest is None or latest.reading is not R.COVERS or latest.grade is not e.grade or e.evidence is not evidence_ref(e.ladder, e.grade):
                return False
            if e.evidence is Evidence.INDEPENDENT:
                if not (e.ladder < S and latest.label is L.CLAIM and latest.band is Band.HIGH):
                    return False
                credited.add(e.claim)
    claims = {c.ref for c in s.plan.claims}
    return s.articulated == credited and s.articulated <= s.released <= claims


def i7_s7_1(s: LessonSession) -> bool:
    """The reading rule was applied to the response the session holds."""
    r = s.last_response
    if r is None or s.q is None or s.phase.kind is not PhaseKind.RESPONDED:
        return True
    if r.reading not in (R.COVERS, R.PARTIAL, R.MISSES) or (r.grade is not None) != (r.reading is R.COVERS):
        return False
    if r.grade is Grade.CONFIDENT and not (r.label is L.CLAIM and r.band is Band.HIGH):
        return False
    return r.grade is not Grade.DOUBTFUL or r.label is L.UNCERTAIN or r.band is Band.LOW


def i7_s7_2(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.articulated == {e.claim for e in resolutions_of(log) if e.outcome is OutcomeKind.ARTICULATED and e.evidence is Evidence.INDEPENDENT}


def i7_s7_3(plan) -> bool:
    return all(c.rubric for c in plan.claims)


def j7(s: LessonSession, log: Sequence[Event]) -> bool:
    return (i7_p(s, log) and i7_s7_1(s) and i7_s7_2(s, log) and i7_s7_3(s.plan) and i4_s4_1(s, log) and i1_s1_2(s)
            and i1_s1_3(s, log) and i5_s5_1(s) and i6_s6_1(s, log))


# --- TUT-I8 --------------------------------------------------------------------------------------------------------------------


def current_question_ref(s: LessonSession) -> ClaimRef | None:
    """Item 1: `q.claim` while a question is open, else the claim of the first `Guide` step from the cursor on, else none."""
    if s.q is not None:
        return s.q.claim
    return next((claim_ref(s.plan, j) for j in range(s.cursor, s.m) if is_guide(s.plan, j)), None)


def probe(s: LessonSession) -> LessonSession:
    """The state with a pending `ReEngage` taken as done and the session taken as active (§8 item 5)."""
    return replace(s, reengage=False, status=Status.ACTIVE)


def next_ref(s: LessonSession) -> tuple[str, MoveType | None] | None:
    """§8 item 5, as `(kind, move)`: `SafeResponse` under a hold; `WrapUp` for a stop or a spent budget; the prompt again when
    awaiting; the policy's pick of the envelope (with a pending `ReEngage` taken as done) for a pending contribution; `WrapUp` at
    the end of the plan; else the move of the next step."""
    if not is_open(s):
        return None
    if s.safety_hold:
        return ("SafeResponse", M.SAFE_RESPONSE)
    if exhausted(s):
        return ("WrapUp", M.WRAP_UP)
    if s.phase.awaiting:
        return ("ReAsk", None)
    if s.phase.kind is PhaseKind.RESPONDED:
        return ("React", policy_ref(probe(s)))
    if s.cursor == s.m:
        return ("WrapUp", M.WRAP_UP)
    return ("Present", STEP_MOVE[s.plan.steps[s.cursor].kind])


def i8_p(s: LessonSession, next_step=None) -> bool:
    """(a) to (e) of TUT-I8, while open; `next_step` is the code's `next(s)` (none: that conjunct is left out, which is how a generator
    that must not depend on the code under test asks). (f), that the items are functions of the log, is a property of folds and is
    checked there."""
    if not is_open(s):
        return True
    if s.phase.awaiting and s.last_prompt is None:
        return False
    if s.phase.kind is PhaseKind.RESPONDED:
        r = s.last_response
        if r is None or r.label is not s.phase.label or s.last_prompt is None or r.pid != s.last_prompt.pid:
            return False
    if s.q is not None and not (s.last_prompt is not None and s.last_prompt.qid == s.q.qid):
        return False
    if current_question_ref(s) is None and any(is_guide(s.plan, j) for j in range(s.cursor, s.m)):
        return False
    if next_step is None:
        return True
    nxt = next_step(s)
    if nxt is None:
        return False
    return nxt.move is None or nxt.move in allowed_ref(probe(s))


def i8_s(s: LessonSession) -> bool:
    return i1_s1_2(s) and i1_s1_4(s) and i3_s(s)


def j8(s: LessonSession, log: Sequence[Event], next_step=None) -> bool:
    return i8_p(s, next_step) and i8_s(s)


def i8_context(s: LessonSession, ctx) -> bool:
    """The five items of `resume(s)` (the code's `ResumeContext`) are what §8 says of the state: the claim of the current question, the
    last prompt, the last contribution, the released and articulated claims with the outcomes, and the next step."""
    nxt = next_ref(s)
    got = ctx.next
    same_next = got is None if nxt is None else (got is not None and got.kind.value == nxt[0] and (nxt[1] is None or got.move is nxt[1]))
    return (ctx.claim == current_question_ref(s) and ctx.last_prompt == s.last_prompt and ctx.last_response == s.last_response
            and ctx.released == s.released and ctx.articulated == s.articulated and ctx.outcomes == s.resolutions and same_next)


# --- TUT-I9 --------------------------------------------------------------------------------------------------------------------


def i9_s9_3(s: LessonSession, log: Sequence[Event]) -> bool:
    return s.active == accounted_active(log)


def i9_s9_5(s: LessonSession, log: Sequence[Event]) -> bool:
    """S9.5 (TUT-2026-12-03 d): `lastNow` is the time of the last accepted command, so that S9.3's "time since the previous accepted
    command" is `now - lastNow`."""
    return s.last_now == log[-1].at


def i9_s9_4(s: LessonSession, log: Sequence[Event]) -> bool:
    """S9.4: a recorded request to stop is never lost: the log holds a `Stop` response only if the flag is set."""
    return s.stop_requested or not any(isinstance(e, ResponseRecorded) and e.label is L.STOP for e in log)


def i9_step(before: LessonSession, events, after: LessonSession, log_before: Sequence[Event] = ()) -> bool:
    """P judged on the facts before: once the stop was asked for or the budget is spent, only closing moves; S9.1 and S9.2."""
    if after.active < before.active or after.last_now < before.last_now or (before.stop_requested and not after.stop_requested):
        return False
    moves = [e.move for e in events if isinstance(e, MoveCommitted)]
    asked = any(isinstance(e, ResponseRecorded) and e.label is L.STOP for e in log_before)
    return not ((exhausted(before) or asked) and any(m in TEACHING for m in moves))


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
            if isinstance(e, ResponseRecorded) and e.label is L.STOP:
                stop = True
            if isinstance(e, SessionPaused):
                paused = True
            if isinstance(e, SessionResumed):
                paused = False
    return True


def j9(s: LessonSession, log: Sequence[Event]) -> bool:
    return i9_s9_3(s, log) and i9_s9_4(s, log) and i9_s9_5(s, log) and exhausted_history_ok(s, log)


# --- TUT-I10 -------------------------------------------------------------------------------------------------------------------


def i10_p(log: Sequence[Event]) -> bool:
    """After a disclosure the only tutor move is the safe response, and it ends the session with `Ended(Safety)`."""
    disclosed = False
    for group in groups(log):
        for e in group:
            if isinstance(e, MoveCommitted) and disclosed and e.move is not M.SAFE_RESPONSE:
                return False
            if isinstance(e, MoveCommitted) and e.move is M.SAFE_RESPONSE:
                closes = [x for x in group if isinstance(x, SessionClosed)]
                if len(closes) != 1 or closes[0].status is not Status.ENDED or closes[0].reason is not EndReason.SAFETY:
                    return False
            if isinstance(e, ResponseRecorded) and e.label is L.DISCLOSURE:
                disclosed = True
    return True


def i10_s(s: LessonSession, log: Sequence[Event]) -> bool:
    if not is_open(s):
        return True
    disclosed = any(isinstance(e, ResponseRecorded) and e.label is L.DISCLOSURE for e in log)
    return s.safety_hold == disclosed and (not s.safety_hold or s.phase == responded(L.DISCLOSURE))


def j10(s: LessonSession, log: Sequence[Event]) -> bool:
    return i10_p(log) and i10_s(s, log)


# --- the decision and the events of a command, from §4, §5 and §6 ------------------------------------------------------------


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
        ok = (s.status is Status.ACTIVE and s.phase.awaiting and s.last_prompt is not None and command.pid == s.last_prompt.pid
              and not s.reengage and (command.text is None) == (command.label is L.SILENCE))
    elif name == "CommitMove":
        ok = (s.status is Status.ACTIVE and command.move in allowed_ref(s) and verdict_valid(command)
              and not any(states(command.text, t) for t in forbidden_ref(s, command.move)))
    elif name == "PauseSession":
        ok = s.status is Status.ACTIVE
    elif name == "ResumeSession":
        ok = True
    elif name == "EndSession":
        ok = command.reason in END_COMMAND_REASONS
    else:
        ok = False
    return "accept" if ok else "reject"


def _active_after(s: LessonSession, now, resuming: bool = False) -> timedelta:
    return s.active if resuming or s.status is Status.PAUSED else s.active + (now - s.last_now)


def _resolved(s: LessonSession, command, outcome: OutcomeKind, frus: int, evidence, grade) -> QuestionResolved:
    q = s.q
    claim = claim_of(s.plan, q.claim)
    return QuestionResolved(command.cmd_id, command.now, q.qid, q.claim, claim.concepts, q.step, s.plan.steps[q.step].review, outcome,
                            evidence, grade, q.ladder, q.follow, frus)


def events_ref(s: LessonSession, command) -> tuple[Event, ...]:
    """The events an accepted command produces: §4's table, with the reading of §5a and the evidence of §5b."""
    name, c, q, now = type(command).__name__, s.phase.label, s.q, command.now
    cid = command.cmd_id
    if name == "RecordResponse":
        found, misconception, reading, grade = read_ref(s.plan, q if s.phase.kind is PhaseKind.AWAIT_ANSWER else None, command.text,
                                                        command.label, command.band)
        return (ResponseRecorded(cid, now, command.pid, s.last_prompt.qid, command.text, command.label, command.band, found, misconception,
                                 reading, grade, command.meta),)
    if name == "PauseSession":
        return (SessionPaused(cid, now, command.reason),)
    if name == "ResumeSession":
        pending = s.phase.kind is PhaseKind.RESPONDED and c not in (L.DISCLOSURE, L.STOP)
        return (SessionResumed(cid, now, s.epoch + 1, command.gap_s, pending and command.gap_s > s.plan.params.discard_gap_s,
                               command.connection_id),)
    if name == "EndSession":
        return (SessionClosed(cid, now, Status.ENDED, command.reason, int(_active_after(s, now).total_seconds())),)
    mv = command.move
    shown = dict(text=command.text, verdict=command.verdict, meta=command.meta, policy_reason=reason_ref(s, mv),
                 envelope=tuple(sorted(allowed_ref(s), key=lambda m: m.value)))

    def made(**fields) -> MoveCommitted:
        return MoveCommitted(cid, now, mv, **shown, **fields)

    r = s.last_response
    if mv is M.ASK:
        return (made(pid=cid, qid=cid),)
    if mv is M.SCAFFOLD:
        return (made(pid=cid, qid=q.qid, ladder_after=q.ladder + 1, frus_after=q.frus + w(c)),)
    if mv in (M.PROBE, M.CHALLENGE):
        return (made(pid=cid, qid=q.qid, follow_after=q.follow + 1, frus_after=q.frus + w(c), misconception=r.misconception),)
    if mv is M.REDIRECT:
        return (made(pid=cid, qid=q.qid, redirects_after=q.redirects + 1, frus_after=q.frus + w(c)),)
    if mv is M.EXPLAIN:
        return (made(pid=cid, qid=q.qid), _resolved(s, command, OutcomeKind.EXPLAINED, q.frus + w(c), Evidence.EXPLAINED, None))
    if mv is M.ACKNOWLEDGE:
        if q is None:
            return (made(),)
        return (made(qid=q.qid), _resolved(s, command, OutcomeKind.ARTICULATED, q.frus, evidence_ref(q.ladder, r.grade), r.grade))
    if mv is M.RE_ENGAGE:
        if s.reengage and s.phase.awaiting:
            return (made(pid=cid, qid=s.last_prompt.qid if s.last_prompt is not None else None),)
        if not s.reengage:  # the nudge after a silence (rule 8c)
            return (made(pid=cid, qid=q.qid, redirects_after=q.redirects + 1, frus_after=q.frus + w(c)),)
        return (made(),)
    if mv in CLOSING:
        events: list[Event] = [made()]
        if q is not None:
            events.append(_resolved(s, command, OutcomeKind.UNFINISHED, q.frus, None, None))
        if mv is M.SAFE_RESPONSE:
            status, reason = Status.ENDED, EndReason.SAFETY
        elif s.cursor == s.m:
            status, reason = Status.COMPLETED, None
        else:
            status, reason = Status.ENDED, EndReason.LEARNER_STOPPED if s.stop_requested else EndReason.TIME_BUDGET
        events.append(SessionClosed(cid, now, status, reason, int(_active_after(s, now).total_seconds())))
        return tuple(events)
    return (made(),)  # Frame, Summarise
