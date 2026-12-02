"""`ClassSession`: `decide` (specs/011-facilitation data-model.md §4 and §5; FAC-I1 to FAC-I6, FAC-P1, FAC-P2, FAC-P4).

`decide(state, command) -> events | Rejection` is pure and total: for every command it is given it returns the events the command
produces, an empty tuple for a command id that was applied before (the caller reads the events first committed under that id: first
writer wins, C1) or for a `Tick` with nothing to do, or a `Rejection` with a stable code; it never raises. The order is the model's:
G0 (a known id, a terminal class, the epoch, the clock), the time-forward step (the class ends first when `now ≥ startedAt + B`; it
enters `Closing` from `startedAt + B − Wr`), the command's own guard, and normalization N (a child who stops being eligible leaves
the floor in the same decision).

Rejection codes: `unknown_command`, `unknown_class`, `class_exists`, `terminal`, `stale_epoch`, `clock_regression`,
`ill_formed_plan`, `no_teacher`, `not_open`, `not_running`, `closing`, `unknown_room`, `unknown_participant`, `already_admitted`,
`not_a_child`, `not_eligible`, `room_full`, `console_not_connected`, `no_acknowledgement`, `ack_stale`, `phase_not_breakout`,
`room_exists`, `not_in_main`, `bad_members`, `not_breakout`, `not_teacher`, `bad_utterance`, `safe_response_pending`, `basis_future`,
`stale_basis`, `room_not_live`, `floor_not_free`, `move_not_allowed`, `unknown_ref`, `ref_not_allowed`, `ref_missing`,
`ref_not_heard`, `no_such_move`, `text_mismatch`, `no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`,
`digest_mismatch`, `not_realizable`, `not_speaking`, `unheard`, `not_speaker`, `below_tau`, `wrong_room`, `not_child_speech`,
`not_member`, `already_credited`, `no_next_phase`, `not_taken_over`, `not_invitable`, `bad_action`, `end_reason`, `not_due`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from arkacademy.shared.lexicon import leaks
from arkacademy.shared.result import Rejection

from .commands import (
    COMMANDS,
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    CloseBreakout,
    Command,
    CommitMove,
    CreditChild,
    EndClass,
    EndLumiSpeech,
    ObserveSpeech,
    OpenBreakout,
    OpenClass,
    RaiseSafetyHold,
    RemoveParticipant,
    ResumeClass,
    StartClass,
    Tick,
    YieldFloor,
)
from .context import room_context
from .drift import drift_events
from .envelope import Choice, envelope, refs_problem
from .events import (
    BreakoutClosed,
    BreakoutOpened,
    ChildAdmitted,
    ChildCredited,
    ChildReleased,
    ClassEnded,
    ClassOpened,
    ClassResumed,
    ClassStarted,
    ClosingEntered,
    DriftSignalled,
    EligibilityChanged,
    Event,
    FloorFreed,
    FloorYielded,
    HandedBack,
    LumiSpeechEnded,
    MoveCommitted,
    ParticipantRemoved,
    PhaseAdvanced,
    PhaseEntered,
    SafetyHoldRaised,
    SpeechObserved,
    TeacherAcknowledged,
    TeacherCommandApplied,
    TurnEnded,
    TurnOpened,
)
from .evolve import evolve, rehydrate
from .plan import Line, MovePlan, PhaseKind, PhaseMode, problems
from .state import ClassSession, Room, eligible, invitable
from .values import (
    END_COMMAND_REASONS,
    MAIN_ROOM,
    OWN_SLOT,
    SAFE_SCRIPT_PAUSE,
    SAFE_SCRIPT_ROOM,
    SLOT,
    AdvanceCause,
    BreakoutCloseReason,
    ClassStatus,
    DriftKind,
    EndReason,
    FloorKind,
    HandBackCause,
    Known,
    Move,
    MoveKind,
    OwnUtterance,
    Ref,
    ReleaseCause,
    RemoveReason,
    RoomMode,
    SpeakerKind,
    SpeechOutcome,
    TeacherActionKind,
    TurnOutcome,
    Unattributed,
    UnattributedReason,
    VerdictRef,
    YieldCause,
    child,
    lumi,
    text_hash,
)

Result = tuple[Event, ...] | Rejection
_RUNNING = (ClassStatus.RUNNING, ClassStatus.CLOSING)


def fold(s: ClassSession, events: tuple[Event, ...]) -> ClassSession:
    for e in events:
        s = evolve(s, e)
    return s


def _secs(n: int) -> timedelta:
    return timedelta(seconds=n)


def clear_floor(s: ClassSession, room: str, cid: str, now: datetime, cause: YieldCause) -> tuple[Event, ...]:
    """The events that take a room's floor away from a facilitator move or a child's open turn (FAC-I3 S2, step N)."""
    f = s.rooms[room].floor
    if f.kind is FloorKind.LUMI and f.ref is not None:
        return (FloorYielded(cid, now, room, f.ref, cause),)
    if f.kind is FloorKind.CHILD and f.ref is not None:
        return (TurnEnded(cid, now, room, f.ref, TurnOutcome.PREEMPTED),)
    return ()


def _normalize(s: ClassSession, cid: str, now: datetime) -> tuple[Event, ...]:
    """Step N (FAC-I1): a child who is not eligible and holds `Child(p)` gets `TurnEnded(p, Preempted)`; a `Lumi(m)` floor whose
    addressee is not eligible gets `FloorYielded(Eligibility)`."""
    out: list[Event] = []
    for room_id in sorted(s.rooms):
        r = s.rooms[room_id]
        if r.floor.kind is FloorKind.CHILD and r.floor.ref is not None and not eligible(s, r.floor.ref):
            out.append(TurnEnded(cid, now, room_id, r.floor.ref, TurnOutcome.PREEMPTED))
        elif r.floor.kind is FloorKind.LUMI and r.speaking_to is not None and not eligible(s, r.speaking_to):
            out.extend(clear_floor(s, room_id, cid, now, YieldCause.ELIGIBILITY))
    return tuple(out)


# --- decide -----------------------------------------------------------------------------------------------------------------------


def decide(state: ClassSession | None, command: Command) -> Result:
    """The events `command` produces in `state` (`None`: the class does not exist yet), `()` for a command id that was applied
    before, or why it is refused."""
    if not isinstance(command, COMMANDS):
        return Rejection("unknown_command", "that is not a command of the class")
    if state is None:
        return _open(command) if isinstance(command, OpenClass) else Rejection("unknown_class", "the class has not opened")
    if command.cmd_id in state.applied:
        return ()  # C1
    if isinstance(command, OpenClass):
        return Rejection("class_exists", "the class has opened")
    if state.status is ClassStatus.ENDED:
        return Rejection("terminal", "the class is over")  # C3
    expected = state.epoch + 1 if isinstance(command, ResumeClass) else state.epoch
    if command.epoch != expected:
        return Rejection("stale_epoch", "the command's epoch is not the epoch in force")  # C2
    if command.now < state.last_now:
        return Rejection("clock_regression", "the command is older than the last accepted command")  # C3
    prefix = _time_forward(state, command)
    if any(isinstance(e, ClassEnded) for e in prefix):
        return prefix
    current = fold(state, prefix)
    result = _GUARDS[type(command)](current, command)
    if isinstance(result, Rejection):
        return result
    return (*prefix, *result)


def _open(cmd: Command) -> Result:
    assert isinstance(cmd, OpenClass)
    if cmd.epoch != 1:
        return Rejection("stale_epoch", "a class opens at epoch 1")
    found = problems(cmd.plan)
    if found:
        return Rejection("ill_formed_plan", f"{len(found)} problem(s): {', '.join(str(p) for p in found[:5])}")
    if not cmd.teachers or len(set(cmd.teachers)) != len(cmd.teachers):
        return Rejection("no_teacher", "a class has at least one teacher")
    return (ClassOpened(cmd.cmd_id, cmd.now, cmd.class_id, cmd.plan_ref, cmd.plan, cmd.teachers, 1, tuple(sorted(set(cmd.held_out)))),)


def _time_forward(s: ClassSession, cmd: Command) -> tuple[Event, ...]:
    """§5 step 2: the clock is `now`, compared with `startedAt + B` directly (FAC-I4 S2)."""
    if s.status not in _RUNNING or s.started_at is None:
        return ()
    p = s.plan.params
    if cmd.now >= s.started_at + _secs(p.budget_s):
        return (ClassEnded(cmd.cmd_id, cmd.now, EndReason.TIME_BUDGET),)
    if s.status is ClassStatus.RUNNING and cmd.now >= s.started_at + _secs(p.budget_s - p.wrap_up_reserve_s):
        events: list[Event] = [ClosingEntered(cmd.cmd_id, cmd.now)]
        for room in sorted(r for r, x in s.rooms.items() if x.kind == "breakout"):  # a breakout does not outlive the class's reserve
            events.extend(clear_floor(s, room, cmd.cmd_id, cmd.now, YieldCause.MOVED))
            events.append(BreakoutClosed(cmd.cmd_id, cmd.now, room, BreakoutCloseReason.CLOSING))
        return tuple(events)
    return ()


# --- the roster ---------------------------------------------------------------------------------------------------------------


def _admit(s: ClassSession, cmd: AdmitChild) -> Result:
    if s.status is ClassStatus.CLOSING:  # (an ended class is refused by G0 before any guard)
        return Rejection("closing", "the class is wrapping up")
    if cmd.room not in s.rooms:
        return Rejection("unknown_room", "there is no such room")
    if cmd.participant in s.teachers:
        return Rejection("not_a_child", "a teacher is never an eligible child")
    if cmd.participant in s.participants:
        return Rejection("already_admitted", "the child is in the class")
    if not (cmd.facets.consent and cmd.facets.gate):
        return Rejection("not_eligible", "a child is admitted with consent and the class gate")
    if sum(len(r.members) for r in s.rooms.values()) >= s.plan.params.cap:  # S1: every room's members fit in `main` when a breakout closes
        return Rejection("room_full", "the class is at its capacity")
    return (ChildAdmitted(cmd.cmd_id, cmd.now, cmd.participant, cmd.nickname, cmd.room, cmd.facets, cmd.epoch_at_join),)


def _change(s: ClassSession, cmd: ChangeEligibility) -> Result:
    if cmd.participant not in s.participants:
        return Rejection("unknown_participant", "the child is not in the class")
    first = EligibilityChanged(cmd.cmd_id, cmd.now, cmd.participant, cmd.facet, cmd.value, cmd.cause)
    return (first, *_normalize(evolve(s, first), cmd.cmd_id, cmd.now))


def _removal(s: ClassSession, p: str, reason: RemoveReason, cid: str, now: datetime) -> tuple[Event, ...]:
    """A participant leaves: first the floor they hold (step N, computed as if they were gone), then `ParticipantRemoved`."""
    gone = replace(s, participants={k: v for k, v in s.participants.items() if k != p})
    return (*_normalize(gone, cid, now), ParticipantRemoved(cid, now, p, reason))


def _remove(s: ClassSession, cmd: RemoveParticipant) -> Result:
    if cmd.participant not in s.participants:
        return Rejection("unknown_participant", "the child is not in the class")
    return _removal(s, cmd.participant, cmd.reason, cmd.cmd_id, cmd.now)


def _start(s: ClassSession, cmd: StartClass) -> Result:
    if s.status is not ClassStatus.OPEN:
        return Rejection("not_open", "the class has started")
    if any(t.last_ack_at is None for t in s.teachers.values()):
        return Rejection("console_not_connected", "every teacher's console is connected before the class starts")
    return (ClassStarted(cmd.cmd_id, cmd.now, cmd.now), PhaseEntered(cmd.cmd_id, cmd.now, 0))


def _latest_ack(s: ClassSession) -> datetime | None:
    acks = [t.last_ack_at for t in s.teachers.values() if t.last_ack_at is not None]
    return max(acks) if acks else None


def _open_breakout(s: ClassSession, cmd: OpenBreakout) -> Result:
    if s.status is not ClassStatus.RUNNING:
        return Rejection("not_running", "a breakout opens in a running class")
    ack = _latest_ack(s)
    if ack is None:
        return Rejection("no_acknowledgement", "no teacher's console has acknowledged")
    if cmd.now - ack > _secs(s.plan.params.ack_timeout_s):
        return Rejection("ack_stale", "the teacher's acknowledgement is not current")
    if cmd.room in s.rooms or cmd.room == MAIN_ROOM:
        return Rejection("room_exists", "the room exists")
    if s.phase.mode is not PhaseMode.BREAKOUT:
        return Rejection("phase_not_breakout", "the phase does not run in breakouts")
    members = cmd.members
    if not members or len(set(members)) != len(members):
        return Rejection("bad_members", "a breakout has distinct members")
    if any(m not in s.participants or m not in s.rooms[MAIN_ROOM].members for m in members):
        return Rejection("not_in_main", "the members are admitted children in the main room")
    moved = set(members)
    main = s.rooms[MAIN_ROOM]
    out: list[Event] = []
    if main.floor.kind is FloorKind.CHILD and main.floor.ref in moved:
        out.append(TurnEnded(cmd.cmd_id, cmd.now, MAIN_ROOM, main.floor.ref, TurnOutcome.PREEMPTED))
    elif main.floor.kind is FloorKind.LUMI and main.speaking_to in moved:
        out.extend(clear_floor(s, MAIN_ROOM, cmd.cmd_id, cmd.now, YieldCause.MOVED))
    return (*out, BreakoutOpened(cmd.cmd_id, cmd.now, cmd.room, members))


def _close_breakout(s: ClassSession, cmd: CloseBreakout) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    room = s.rooms.get(cmd.room)
    if room is None or room.kind != "breakout":
        return Rejection("not_breakout", "that is not an open breakout")
    return (*clear_floor(s, cmd.room, cmd.cmd_id, cmd.now, YieldCause.MOVED), BreakoutClosed(cmd.cmd_id, cmd.now, cmd.room, cmd.reason))


def _ack(s: ClassSession, cmd: AcknowledgeTeacher) -> Result:
    if cmd.teacher not in s.teachers:
        return Rejection("not_teacher", "that is not a teacher of the class")
    return (TeacherAcknowledged(cmd.cmd_id, cmd.now, cmd.teacher),)


# --- speech -----------------------------------------------------------------------------------------------------------------------


def _declined_events(s: ClassSession, room: str, p: str, outcome: TurnOutcome, cid: str, now: datetime) -> tuple[Event, ...]:
    """A turn that ended without an answer: `declines + 1` and, at `D`, the child is released (FAC-I2 (d), S5)."""
    ended = TurnEnded(cid, now, room, p, outcome)
    entry = s.rooms[room].ledger.get(p)
    if entry is not None and entry.declines + 1 >= s.plan.params.max_declines:
        return (ended, ChildReleased(cid, now, room, p, ReleaseCause.DECLINED))
    return (ended,)


def _observe(s: ClassSession, cmd: ObserveSpeech) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    if cmd.utterance in s.heard:
        return ()  # a redelivery changes nothing (FAC-I6 S2)
    if not isinstance(cmd.kind, SpeakerKind) or not isinstance(cmd.attribution, Known | Unattributed) or cmd.duration_ms < 0:
        return Rejection("bad_utterance", "the utterance is not well formed")
    tau = s.plan.params.tau
    stored = cmd.attribution
    if isinstance(stored, Known) and stored.confidence < tau:
        stored = Unattributed(UnattributedReason.LOW_CONFIDENCE)  # FAC-I6 S4: a Known below τ is not kept
    known_child = isinstance(stored, Known) and cmd.kind is SpeakerKind.CHILD
    text = cmd.text if known_child else None  # no text of an unattributed utterance, of a teacher or of an unknown speaker (S5, FAC-D13)
    observed = SpeechObserved(cmd.cmd_id, cmd.now, cmd.room, cmd.utterance, stored, cmd.kind, cmd.duration_ms, text, tau,
                              cmd.off_topic and known_child)
    before: tuple[Event, ...] = ()
    after: tuple[Event, ...] = ()
    if room.mode is RoomMode.LIVE:
        if cmd.kind is SpeakerKind.TEACHER:
            before = clear_floor(s, cmd.room, cmd.cmd_id, cmd.now, YieldCause.TEACHER)
        elif isinstance(stored, Known) and known_child:
            p = stored.participant
            if room.floor.kind is FloorKind.LUMI and s.phase.barge_in and eligible(s, p) and p in room.members:
                before = clear_floor(s, cmd.room, cmd.cmd_id, cmd.now, YieldCause.CHILD_SPOKE)
            elif cmd.declined and room.floor == child(p) and eligible(s, p):
                after = _declined_events(s, cmd.room, p, TurnOutcome.DECLINED, cmd.cmd_id, cmd.now)
        elif isinstance(stored, Unattributed) and stored.reason is UnattributedReason.OVERLAP and room.floor.kind is FloorKind.LUMI:
            before = clear_floor(s, cmd.room, cmd.cmd_id, cmd.now, YieldCause.CHILD_SPOKE)
    return (*before, observed, *after)


def _credit(s: ClassSession, cmd: CreditChild) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    heard = s.heard.get(cmd.utterance)
    if heard is None:
        return Rejection("unheard", "no such utterance was heard")  # FAC-I6 S1: the credit reads what the aggregate recorded
    if heard.room != cmd.room:
        return Rejection("wrong_room", "the utterance was heard in another room")
    attribution = heard.attribution
    if not isinstance(attribution, Known) or attribution.participant != cmd.participant or heard.kind is not SpeakerKind.CHILD:
        return Rejection("not_speaker", "the utterance was not attributed to that child")
    if attribution.confidence < s.plan.params.tau:
        return Rejection("below_tau", "the attribution is below the threshold")
    if not eligible(s, cmd.participant):
        return Rejection("not_eligible", "the child is not eligible")
    if cmd.participant not in room.members:
        return Rejection("not_member", "the child is not in the room")
    if room.mode is not RoomMode.LIVE:
        return Rejection("room_not_live", "the room is not live")
    if cmd.utterance in s.credited:
        return Rejection("already_credited", "the utterance was credited")
    credited = ChildCredited(cmd.cmd_id, cmd.now, cmd.room, cmd.participant, cmd.utterance, attribution, heard.tau)
    if room.floor == child(cmd.participant):
        return (credited, TurnEnded(cmd.cmd_id, cmd.now, cmd.room, cmd.participant, TurnOutcome.SPOKE))
    return (credited,)


# --- moves ------------------------------------------------------------------------------------------------------------------------


def _fill(line: Line, nickname: str | None, own: str | None = None) -> str:
    text = line.text if nickname is None else line.text.replace(SLOT, nickname)
    return text if own is None else text.replace(OWN_SLOT, own)


def _own_words(s: ClassSession, refs: tuple[Ref, ...]) -> str | None:
    """The words of the `OwnUtterance` a move carries (an `EchoChild`), as heard."""
    for ref in refs:
        if isinstance(ref, OwnUtterance):
            heard = s.heard.get(ref.utterance)
            return None if heard is None or heard.text is None else heard.text.reveal()
    return None


def preapproved_move(s: ClassSession, room: str, choice: Choice, move_id: str) -> Move | None:
    """The pre-approved move of a choice, worded by the plan: the fallback `Tick` commits and the one a runner uses after `k_r`
    attempts (FAC-P2 (c))."""
    plan_move = s.plan.find(s.cursor, choice.move_ref)
    if plan_move is None or not plan_move.lines:
        return None
    line = _line_for(plan_move, s.phase.language)
    nickname = None
    if choice.addressee is not None:
        member = s.participants.get(choice.addressee)
        if member is None:
            return None
        nickname = member.nickname.reveal()
    view = room_context(s, room, choice.kind, choice.refs)
    text = _fill(line, nickname, _own_words(s, choice.refs))
    return Move(move_id, choice.kind, choice.move_ref, choice.addressee, choice.refs, text, line.verdict, view.digest())


def _line_for(move: MovePlan, language: str) -> Line:
    for line in move.lines:
        if line.language == language:
            return line
    return move.lines[0]


def _match(s: ClassSession, room: str, move: Move) -> Choice | None:
    for choice in envelope(s, room):
        if choice.kind is move.kind and choice.addressee == move.addressee and (move.move_ref is None or move.move_ref == choice.move_ref):
            return choice
    return None


def _text_problem(s: ClassSession, move: Move, choice: Choice, revoked: frozenset[str]) -> Rejection | None:
    verdict: VerdictRef = move.verdict
    if move.move_ref is None:  # a model worded it: only where the plan allows realization, bound to its text (FAC-P1)
        if move.kind not in s.plan.realizable:
            return Rejection("not_realizable", "the plan does not allow that kind to be worded by a model")
        if verdict.kind != "Allow" or verdict.text_hash != text_hash(move.text):
            return Rejection("verdict_hash", "the verdict is for another text")
    else:
        plan_move = s.plan.find(s.cursor, move.move_ref)  # the envelope offered `move_ref`: the plan has it
        member = s.participants.get(move.addressee) if move.addressee is not None else None
        nickname = None if member is None else member.nickname.reveal()
        lines = plan_move.lines if plan_move is not None else ()
        line = next((x for x in lines if _fill(x, nickname, _own_words(s, move.refs)) == move.text and x.verdict == verdict), None)
        if line is None:
            return Rejection("text_mismatch", "the text is not an approved wording of that move")
    if verdict.policy_version in revoked:
        return Rejection("policy_revoked", "the guard policy of the verdict was revoked")
    if any(leaks(move.text, spec) for spec in s.phase.conceals):
        return Rejection("leak", "the text says a word that must not be said yet")
    return None


def _no_choice(room: Room, move: Move) -> Rejection:
    """Why the envelope does not allow `move` now: the reason an operator reads, never what decides."""
    if room.safe_pending is not None:
        return Rejection("safe_response_pending", "the room is owed the group safe response and nothing else is said")  # S-P1.6
    if room.mode is not RoomMode.LIVE:
        return Rejection("room_not_live", "the room is not live")
    if room.floor.kind is not FloorKind.FREE:
        return Rejection("floor_not_free", "the floor belongs to someone")
    return Rejection("move_not_allowed", "that move is not in the envelope")


def _commit(s: ClassSession, cmd: CommitMove) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    move = cmd.move
    if cmd.basis > s.version:
        return Rejection("basis_future", "a decision cannot be based on a state that does not exist")
    if cmd.basis < s.tseq:
        return Rejection("stale_basis", "a teacher command was applied after the decision was made")  # FAC-I3 (a)
    choice = _match(s, cmd.room, move)  # the envelope decides: E0 (safe response owed), E1 (mode, floor), the addressee's eligibility
    if choice is None:
        return _no_choice(room, move)
    if (problem := refs_problem(s, cmd.room, move.kind, move.addressee, move.refs, choice)) is not None:
        return Rejection(problem, "the references are not what the kind may carry")
    if (bad := _text_problem(s, move, choice, cmd.revoked_policies)) is not None:
        return bad
    if move.ctx_digest != room_context(s, cmd.room, move.kind, move.refs).digest():
        return Rejection("digest_mismatch", "the realizer was given another context")  # FAC-I5 S2
    return _committed(s, cmd.room, move, cmd.basis, cmd.cmd_id, cmd.now, HandBackCause.LADDER)


def _committed(s: ClassSession, room: str, move: Move, basis: int, cid: str, now: datetime, cause: HandBackCause) -> tuple[Event, ...]:
    r = s.rooms[room]
    directed = move.kind is MoveKind.INVITE and r.directed is not None and r.directed == move.addressee
    events: list[Event] = [MoveCommitted(cid, now, room, move, basis, directed)]
    if move.kind is MoveKind.HAND_BACK:  # the hand-back and the teacher's alert are one decision (FAC-I4 (c), FAC-P2 (d))
        ladder = r.ladder
        events.append(HandedBack(cid, now, room, ladder.rung if ladder is not None else 0,
                                 cause if ladder is not None and ladder.rung >= len(s.plan.ladder) else HandBackCause.POLICY))
    return tuple(events)


def _end_speech(s: ClassSession, cmd: EndLumiSpeech) -> Result:
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    if room.floor != lumi(cmd.move_id):
        return Rejection("not_speaking", "Lumi is not speaking that move")
    events: list[Event] = [LumiSpeechEnded(cmd.cmd_id, cmd.now, cmd.room, cmd.move_id, cmd.outcome)]
    if cmd.outcome is SpeechOutcome.COMPLETED:
        p = room.speaking_to
        if room.speaking_kind is MoveKind.INVITE and p is not None and room.mode is RoomMode.LIVE:
            if eligible(s, p) and p in room.members:  # a turn opens only for an eligible child (FAC-I1)
                events.append(TurnOpened(cmd.cmd_id, cmd.now, cmd.room, p, cmd.now + _secs(s.plan.params.turn_window_s)))
        elif room.speaking_kind is MoveKind.GOODBYE and cmd.room == MAIN_ROOM:
            events.append(ClassEnded(cmd.cmd_id, cmd.now, EndReason.COMPLETED))
    return tuple(events)


def _yield(s: ClassSession, cmd: YieldFloor) -> Result:
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    if room.floor.kind is not FloorKind.LUMI or room.floor.ref is None:
        return Rejection("not_speaking", "Lumi does not hold the floor")
    return (FloorYielded(cmd.cmd_id, cmd.now, cmd.room, room.floor.ref, cmd.cause),)


# --- teacher, safety, time ----------------------------------------------------------------------------------------------------------


def _rooms_named(s: ClassSession, room: str | None, modes: tuple[RoomMode, ...]) -> list[str]:
    return sorted(k for k, r in s.rooms.items() if (room is None or k == room) and r.mode in modes)


def _advance(s: ClassSession, cid: str, now: datetime, cause: AdvanceCause) -> tuple[Event, ...]:
    """One `PhaseAdvanced`; a breakout does not outlive an activity that was not run in breakouts (the members return to main)."""
    to = s.cursor + 1
    out: list[Event] = []
    for room in sorted(s.rooms):
        out.extend(clear_floor(s, room, cid, now, YieldCause.TEACHER if cause is AdvanceCause.SKIP else YieldCause.MOVED)
                   if s.rooms[room].mode is RoomMode.LIVE else ())
    out.append(PhaseAdvanced(cid, now, s.cursor, to, cause))
    if s.plan.phases[to].mode is not PhaseMode.BREAKOUT:
        out.extend(BreakoutClosed(cid, now, room, BreakoutCloseReason.PHASE_ENDED)
                   for room, r in sorted(s.rooms.items()) if r.kind == "breakout")
    return tuple(out)


def _teacher(s: ClassSession, cmd: ApplyTeacherCommand) -> Result:
    if cmd.teacher not in s.teachers:
        return Rejection("not_teacher", "that is not a teacher of the class")
    a = cmd.action
    k = a.kind
    applied = TeacherCommandApplied(cmd.cmd_id, cmd.now, cmd.teacher, a)
    cid, now = cmd.cmd_id, cmd.now
    if k is TeacherActionKind.END:
        return (applied, ClassEnded(cid, now, EndReason.TEACHER_ENDED))
    if k is TeacherActionKind.ACKNOWLEDGE_BREAKOUT:
        return (applied,)
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    if a.room is not None and a.room not in s.rooms:
        return Rejection("unknown_room", "there is no such room")
    if k is TeacherActionKind.PAUSE:
        yields = [e for room in _rooms_named(s, a.room, (RoomMode.LIVE,)) for e in clear_floor(s, room, cid, now, YieldCause.TEACHER)]
        return (*yields, applied)
    if k is TeacherActionKind.RESUME:
        yields = [e for room in _rooms_named(s, a.room, (RoomMode.PAUSED, RoomMode.HANDED_BACK, RoomMode.SAFETY_HOLD))
                  for e in clear_floor(s, room, cid, now, YieldCause.TEACHER)]
        return (*yields, applied)
    if k is TeacherActionKind.SKIP:
        if s.status is not ClassStatus.RUNNING or s.cursor >= s.last_cursor:
            return Rejection("no_next_phase", "there is no phase to skip to")
        return (applied, *_advance(s, cid, now, AdvanceCause.SKIP))
    if k is TeacherActionKind.TAKE_OVER:
        if a.room is None:
            return Rejection("bad_action", "a take-over names a room")
        return (*clear_floor(s, a.room, cid, now, YieldCause.TEACHER), applied)
    if k is TeacherActionKind.RELEASE:
        if a.room is None or s.rooms[a.room].mode is not RoomMode.TAKEN_OVER:
            return Rejection("not_taken_over", "the room is not taken over")
        return (applied,)
    if k is TeacherActionKind.INVITE_CHILD:
        if a.room is None or a.child is None or not invitable(s, a.room, a.child) or s.rooms[a.room].mode is not RoomMode.LIVE:
            return Rejection("not_invitable", "that child cannot be invited in that room now")
        return (applied,)
    if k is TeacherActionKind.REMOVE_CHILD:
        if a.child is None or a.child not in s.participants:
            return Rejection("unknown_participant", "the child is not in the class")
        return (applied, *_removal(s, a.child, RemoveReason.TEACHER_REMOVED, cid, now))
    if a.cue is None:  # Cue
        return Rejection("bad_action", "a cue names its kind")
    return (applied, *(DriftSignalled(cid, now, room, DriftKind.TEACHER_CUE) for room in _rooms_named(s, a.room, (RoomMode.LIVE,))))


def _raise_hold(s: ClassSession, cmd: RaiseSafetyHold) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    attribution = cmd.attribution
    known = isinstance(attribution, Known)
    script = SAFE_SCRIPT_ROOM if known else SAFE_SCRIPT_PAUSE
    # no approved line, or the teacher speaks: silence (fail closed, FAC-D10)
    script_id = None if s.plan.script_for(script) is None or room.mode is RoomMode.TAKEN_OVER else script
    out: list[Event] = list(clear_floor(s, cmd.room, cmd.cmd_id, cmd.now, YieldCause.SAFETY))
    if isinstance(attribution, Known) and attribution.participant in room.members:
        out.append(ChildReleased(cmd.cmd_id, cmd.now, cmd.room, attribution.participant, ReleaseCause.SAFETY))
    out.append(SafetyHoldRaised(cmd.cmd_id, cmd.now, cmd.room, cmd.cause, cmd.utterance, attribution, script_id))
    return tuple(out)


def _phase_blocked(s: ClassSession) -> bool:
    return any(r.mode is RoomMode.PAUSED or r.safe_pending is not None or r.floor.kind in (FloorKind.LUMI, FloorKind.CHILD)
               for r in s.rooms.values())


def _watchdog(s: ClassSession, cmd: Tick) -> Result:
    cid, now = cmd.cmd_id, cmd.now
    out: list[Event] = []
    breakouts = sorted(k for k, r in s.rooms.items() if r.kind == "breakout")
    ack = _latest_ack(s)
    if breakouts and (ack is None or now - ack > _secs(s.plan.params.ack_timeout_s)):  # FAC-D12: no breakout without an adult
        for room in breakouts:
            out.extend(clear_floor(s, room, cid, now, YieldCause.MOVED))
            out.append(BreakoutClosed(cid, now, room, BreakoutCloseReason.ACK_LOST))
        s = fold(s, tuple(out))
    if (s.status is ClassStatus.RUNNING and s.phase_start is not None and s.phase.kind is not PhaseKind.CLOSE
            and now >= s.phase_start + _secs(s.phase.budget_s) and not _phase_blocked(s)):
        more = _advance(s, cid, now, AdvanceCause.TIMER)
        out.extend(more)
        s = fold(s, more)
    for room in sorted(s.rooms):
        more = drift_events(s, room, cid, now)
        out.extend(more)
        s = fold(s, more)
    return tuple(out)


def _tick(s: ClassSession, cmd: Tick) -> Result:
    if s.status not in _RUNNING:
        return Rejection("not_running", "the class is not running")
    if cmd.room is None:
        return _watchdog(s, cmd)
    room = s.rooms.get(cmd.room)
    if room is None:
        return Rejection("unknown_room", "there is no such room")
    if room.mode is not RoomMode.LIVE or room.deadline is None:
        return ()  # a room that is not live has no facilitator timer (the console's take over)
    if cmd.now < room.deadline:
        return Rejection("not_due", "the room's deadline has not come")
    cid, now, f = cmd.cmd_id, cmd.now, room.floor
    if f.kind is FloorKind.CHILD and f.ref is not None:
        return _declined_events(s, cmd.room, f.ref, TurnOutcome.TIMED_OUT, cid, now)
    if f.kind is FloorKind.LUMI and f.ref is not None:
        return (FloorYielded(cid, now, cmd.room, f.ref, YieldCause.TIMEOUT),)
    if f.kind is FloorKind.TEACHER:
        return (FloorFreed(cid, now, cmd.room),)
    for choice in envelope(s, cmd.room):  # a free floor past `T_s`: the pre-approved move of the policy, else the hand-back
        move = preapproved_move(s, cmd.room, choice, cid)
        if move is not None:
            return _committed(s, cmd.room, move, s.version, cid, now, HandBackCause.TIMER)
    return ()


def _end_class(s: ClassSession, cmd: EndClass) -> Result:
    if cmd.reason not in END_COMMAND_REASONS:
        return Rejection("end_reason", "that reason is not one a command can give")
    return (ClassEnded(cmd.cmd_id, cmd.now, cmd.reason),)


def _resume(s: ClassSession, cmd: ResumeClass) -> Result:
    """§9: the epoch is bumped (C2 fences a zombie runner), every open child turn ends `Interrupted`, an in-flight speech is
    abandoned (`Crash`) and never resumed; modes and holds are kept as the log says."""
    out: list[Event] = []
    interrupted: list[str] = []
    for room in sorted(s.rooms):
        f = s.rooms[room].floor
        if f.kind is FloorKind.CHILD and f.ref is not None:
            interrupted.append(f.ref)
            out.append(TurnEnded(cmd.cmd_id, cmd.now, room, f.ref, TurnOutcome.INTERRUPTED))
        else:
            out.extend(clear_floor(s, room, cmd.cmd_id, cmd.now, YieldCause.CRASH))
    out.append(ClassResumed(cmd.cmd_id, cmd.now, cmd.epoch, cmd.connection_id, tuple(interrupted)))
    return tuple(out)


_GUARDS: dict[type[Command], Callable[[ClassSession, Any], Result]] = {
    AdmitChild: _admit, ChangeEligibility: _change, RemoveParticipant: _remove, StartClass: _start, OpenBreakout: _open_breakout,
    CloseBreakout: _close_breakout, AcknowledgeTeacher: _ack, ObserveSpeech: _observe, CommitMove: _commit, EndLumiSpeech: _end_speech,
    YieldFloor: _yield, CreditChild: _credit, ApplyTeacherCommand: _teacher, RaiseSafetyHold: _raise_hold, Tick: _tick,
    EndClass: _end_class, ResumeClass: _resume,
}

__all__ = ["decide", "evolve", "rehydrate"]
