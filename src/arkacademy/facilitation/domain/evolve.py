"""`evolve(state, event) -> state`: the total, pure fold of the events of a class (specs/011-facilitation data-model.md §7).

It sets the facet, the floor and `since` with its `deadline`, the ledger, `heard`, `tseq`, the mode, the cursor, the ladder and the
drift map as the event says, and nothing else; it validates nothing (validation is `decide`'s). `state = fold(evolve, ⊥, log)` is
how the repository rehydrates a class (O4) and how `decide` sees the effect of the events it has produced so far.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, TypeVar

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
    DriftCleared,
    DriftEased,
    DriftSignalled,
    EligibilityChanged,
    Event,
    FloorFreed,
    FloorYielded,
    HandedBack,
    LadderStepped,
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
from .plan import GroupParams, PhaseKind
from .state import ClassSession, Heard, Hold, Ladder, Ledger, Participant, Room, Teacher, eligible, invitable
from .values import (
    FREE,
    MAIN_ROOM,
    PROMPT_KINDS,
    SCRIPT_KINDS,
    TEACHER_FLOOR,
    ClassStatus,
    Floor,
    FloorKind,
    Known,
    MoveKind,
    RoomMode,
    SpeakerKind,
    TeacherActionKind,
    TurnOutcome,
    child,
    lumi,
)

T = TypeVar("T")
KEEP = 32  # how many credits and labels a room remembers; the rules read the last 8 and the last 6 of them


def _put(d: dict[str, T], key: str, value: T) -> dict[str, T]:
    out = dict(d)
    out[key] = value
    return out


def _drop(d: dict[str, T], key: str) -> dict[str, T]:
    return {k: v for k, v in d.items() if k != key}


def deadline_for(p: GroupParams, mode: RoomMode, floor: Floor, since: datetime) -> datetime | None:
    """The armed timer of a room's floor state (FAC-P2 S-P2.3): `T_s` for `Free`, the turn window for `Child`, the longest speech
    for `Lumi`, the teacher's hold for `Teacher`; none while the room is not `Live` (the console's timers take over)."""
    if mode is not RoomMode.LIVE:
        return None
    seconds = {FloorKind.FREE: p.longest_silence_s, FloorKind.LUMI: p.max_speech_s, FloorKind.CHILD: p.turn_window_s,
               FloorKind.TEACHER: p.teacher_hold_s}[floor.kind]
    return since + timedelta(seconds=seconds)


def _floor(s: ClassSession, r: Room, floor: Floor, at: datetime, due: datetime | None = None) -> Room:
    """`r` with `floor` from `at`, its deadline armed (`due` when an event gave one) and Lumi's speech in step with the floor."""
    armed = s.status in (ClassStatus.RUNNING, ClassStatus.CLOSING)
    deadline = due if due is not None else (deadline_for(s.plan.params, r.mode, floor, at) if armed else None)
    speaking = floor.ref if floor.kind is FloorKind.LUMI else None
    return replace(r, floor=floor, since=at, deadline=deadline, last_action=at, speaking=speaking,
                   speaking_kind=r.speaking_kind if speaking is not None else None,
                   speaking_to=r.speaking_to if speaking is not None else None)


def _mode(s: ClassSession, r: Room, mode: RoomMode, at: datetime) -> Room:
    """`r` in `mode`: a room that is not `Live` has no armed deadline, and a teacher's floor does not outlive the teacher's hold."""
    moved = replace(r, mode=mode)
    if mode is RoomMode.TAKEN_OVER:
        return _floor(s, moved, TEACHER_FLOOR, at)
    if mode is not RoomMode.LIVE and moved.floor.kind in (FloorKind.TEACHER, FloorKind.CHILD):
        return _floor(s, moved, FREE, at)
    return replace(moved, deadline=deadline_for(s.plan.params, mode, moved.floor, moved.since)
                   if s.status in (ClassStatus.RUNNING, ClassStatus.CLOSING) else None)


def _with_room(s: ClassSession, room: str, r: Room) -> ClassSession:
    return replace(s, rooms=_put(s.rooms, room, r))


def _accounted(s: ClassSession, e: Event) -> ClassSession:
    return replace(s, applied=s.applied | {e.cmd_id}, seq=s.seq + (e.cmd_id not in s.applied), version=s.version + 1,
                   last_now=max(s.last_now, e.at))


def _each_room(s: ClassSession, fn: Callable[[Room], Room]) -> ClassSession:
    return replace(s, rooms={k: fn(r) for k, r in s.rooms.items()})


def _ledger(r: Room, p: str, fn: Callable[[Ledger], Ledger]) -> Room:
    entry = r.ledger.get(p)
    return r if entry is None else replace(r, ledger=_put(r.ledger, p, fn(entry)))


def _lift(entry: Ledger) -> Ledger:
    return replace(entry, wait=0, declines=0, released=False)


# --- the effects of the events ----------------------------------------------------------------------------------------------------


def _opened(e: ClassOpened) -> ClassSession:
    main = Room("main", frozenset(), RoomMode.LIVE, FREE, e.at, None, None, {})
    return ClassSession(e.class_id, e.plan_ref, e.plan, ClassStatus.OPEN, None, e.epoch, frozenset({e.cmd_id}), 1, 1, e.at, None, 0,
                        0, None, {t: Teacher() for t in e.teachers}, {}, {MAIN_ROOM: main}, {})


def _admitted(s: ClassSession, e: ChildAdmitted) -> ClassSession:
    r = s.rooms[e.room]
    r2 = replace(r, members=r.members | {e.participant}, ledger=_put(r.ledger, e.participant, Ledger()))
    return replace(_with_room(s, e.room, r2), participants=_put(s.participants, e.participant,
                                                                 Participant(e.nickname, e.facets, e.epoch_at_join)))


def _eligibility(s: ClassSession, e: EligibilityChanged) -> ClassSession:
    before = eligible(s, e.participant)
    member = s.participants[e.participant]
    s = replace(s, participants=_put(s.participants, e.participant, replace(member, facets=member.facets.with_facet(e.facet, e.value))))
    if not before and eligible(s, e.participant):  # a child who becomes invitable again has wait 0 and is not released
        s = _each_room(s, lambda r: _ledger(r, e.participant, _lift))
    return s


def _removed(s: ClassSession, e: ParticipantRemoved) -> ClassSession:
    p = e.participant

    def leave(r: Room) -> Room:
        return replace(r, members=r.members - {p}, ledger=_drop(r.ledger, p),
                       last_invitee=None if r.last_invitee == p else r.last_invitee,
                       directed=None if r.directed == p else r.directed,
                       echo_due=None if r.echo_due is not None and r.echo_due[0] == p else r.echo_due)

    return replace(_each_room(s, leave), participants=_drop(s.participants, p))


def _enter_phase(s: ClassSession, cursor: int, at: datetime) -> ClassSession:
    clears = s.plan.phases[cursor].kind is PhaseKind.ACTIVITY  # an activity lifts every release (FAC-I2 (d))

    def enter(r: Room) -> Room:
        fresh = replace(r, intro_due=True, script_pos=0, directed=None)
        return replace(fresh, ledger={p: _lift(x) for p, x in fresh.ledger.items()}) if clears else fresh

    return replace(_each_room(s, enter), cursor=cursor, phase_start=at)


def _started(s: ClassSession, e: ClassStarted) -> ClassSession:
    s = replace(s, status=ClassStatus.RUNNING, started_at=e.started_at, phase_start=e.at)
    return _each_room(s, lambda r: _floor(s, r, r.floor, e.at))


def _breakout_opened(s: ClassSession, e: BreakoutOpened) -> ClassSession:
    members = frozenset(e.members)
    main = s.rooms[MAIN_ROOM]
    main2 = replace(main, members=main.members - members, ledger={p: x for p, x in main.ledger.items() if p not in members},
                    last_invitee=None if main.last_invitee in members else main.last_invitee,
                    directed=None if main.directed in members else main.directed)
    new = Room("breakout", members, RoomMode.LIVE, FREE, e.at, None, None, {p: Ledger() for p in members}, intro_due=True)
    s = _with_room(_with_room(s, MAIN_ROOM, main2), e.room, new)
    return _with_room(s, e.room, _floor(s, new, FREE, e.at))


def _breakout_closed(s: ClassSession, e: BreakoutClosed) -> ClassSession:
    gone = s.rooms[e.room]
    main = s.rooms[MAIN_ROOM]
    main2 = replace(main, members=main.members | gone.members, cue_due=True,
                    ledger={**main.ledger, **{p: Ledger() for p in gone.members}})
    return replace(s, rooms={**_drop(s.rooms, e.room), MAIN_ROOM: main2})


def _speech(s: ClassSession, e: SpeechObserved) -> ClassSession:
    if e.utterance in s.heard:
        return s  # write-once (FAC-I6 S2)
    heard = Heard(e.room, e.attribution, e.kind, e.duration_ms, e.at, e.text, e.off_topic, e.tau)
    s = replace(s, heard=_put(s.heard, e.utterance, heard))
    r = replace(s.rooms[e.room], silent_since=None)
    known = e.attribution if isinstance(e.attribution, Known) and e.kind is SpeakerKind.CHILD else None
    if known is not None:
        r = replace(r, labels=(*r.labels, e.off_topic)[-KEEP:])
    if r.mode is RoomMode.LIVE:
        if e.kind is SpeakerKind.TEACHER and r.floor.kind in (FloorKind.FREE, FloorKind.TEACHER):
            r = _floor(s, r, TEACHER_FLOOR, e.at)
        elif known is not None and r.floor.kind is FloorKind.FREE and eligible(s, known.participant) and known.participant in r.members:
            r = _ledger(_floor(s, r, child(known.participant), e.at), known.participant,
                        lambda x: _lift(x) if x.released else x)  # a volunteer: the release is lifted
    return _with_room(s, e.room, r)


def _committed(s: ClassSession, e: MoveCommitted) -> ClassSession:
    r = s.rooms[e.room]
    m = e.move
    phase = s.phase
    r = _floor(s, r, lumi(m.id), e.at)
    r = replace(r, speaking_kind=m.kind, speaking_to=m.addressee, recent=(*r.recent, m.kind)[-4:], echo_due=None)
    if m.kind is MoveKind.PHASE_INTRO:
        r = replace(r, intro_due=False, cue_due=False)
    elif m.kind is MoveKind.RESUME_CUE:
        r = replace(r, cue_due=False)
    elif m.kind is MoveKind.SAFE_RESPONSE:
        r = replace(r, safe_pending=None)
    elif m.kind in (MoveKind.RE_ANCHOR, MoveKind.HAND_BACK) and r.ladder is not None:
        r = replace(r, ladder=replace(r.ladder, said=True, since=e.at))  # the rung's window runs from the saying
    if m.kind in SCRIPT_KINDS and phase.script:  # the script goes on when the kind it is due to say is said (pre-approved or worded)
        due = phase.script[r.script_pos % len(phase.script)]
        if any(x.move_id == due and x.kind is m.kind for x in phase.moves):
            r = replace(r, script_pos=r.script_pos + 1)
    if m.kind is MoveKind.INVITE and m.addressee is not None:
        c = m.addressee
        if e.directed:
            r = replace(r, directed=None, last_invitee=c)
            r = _ledger(r, c, lambda x: replace(x, wait=0, invites=x.invites + 1))
        else:
            others = [p for p in r.members if p != c and invitable(s, e.room, p)]
            r = replace(r, round=r.round + 1, last_invitee=c, directed=r.directed)
            r = replace(r, ledger={p: (replace(x, wait=x.wait + 1) if p in others else x) for p, x in r.ledger.items()})
            r = _ledger(r, c, lambda x: replace(x, wait=0, invites=x.invites + 1))
    return _with_room(s, e.room, r)


def _speech_ended(s: ClassSession, e: LumiSpeechEnded) -> ClassSession:
    r = s.rooms[e.room]
    if r.floor != lumi(e.move_id):
        return s
    kind = r.speaking_kind
    r = _floor(s, r, FREE, e.at)
    if kind in PROMPT_KINDS and r.silent_since is None:
        r = replace(r, silent_since=e.at)
    return _with_room(s, e.room, r)


def _yielded(s: ClassSession, e: FloorYielded) -> ClassSession:
    r = s.rooms[e.room]
    return s if r.floor != lumi(e.move_id) else _with_room(s, e.room, _floor(s, r, FREE, e.at))


def _freed(s: ClassSession, e: FloorFreed) -> ClassSession:
    r = s.rooms[e.room]
    return s if r.floor.kind is not FloorKind.TEACHER or r.mode is RoomMode.TAKEN_OVER else _with_room(s, e.room, _floor(s, r, FREE, e.at))


def _turn_opened(s: ClassSession, e: TurnOpened) -> ClassSession:
    return _with_room(s, e.room, _floor(s, s.rooms[e.room], child(e.participant), e.at, e.deadline))


def _turn_ended(s: ClassSession, e: TurnEnded) -> ClassSession:
    r = s.rooms[e.room]
    if r.floor == child(e.participant):
        r = _floor(s, r, FREE, e.at)
    if e.outcome is TurnOutcome.SPOKE:
        r = _ledger(r, e.participant, lambda x: replace(x, declines=0))
    elif e.outcome in (TurnOutcome.DECLINED, TurnOutcome.TIMED_OUT):
        r = _ledger(r, e.participant, lambda x: replace(x, declines=x.declines + 1))
    return _with_room(s, e.room, r)


def _credited(s: ClassSession, e: ChildCredited) -> ClassSession:
    r = _ledger(s.rooms[e.room], e.participant, lambda x: replace(x, turns=x.turns + 1))
    r = replace(r, credits=(*r.credits, e.participant)[-KEEP:], echo_due=(e.participant, e.utterance))
    return replace(_with_room(s, e.room, r), credited=s.credited | {e.utterance})


def _released(s: ClassSession, e: ChildReleased) -> ClassSession:
    return _with_room(s, e.room, _ledger(s.rooms[e.room], e.participant, lambda x: replace(x, released=True)))


def _targets(s: ClassSession, room: str | None, modes: tuple[RoomMode, ...]) -> list[str]:
    return [k for k, r in s.rooms.items() if (room is None or k == room) and r.mode in modes]


def _teacher_command(s: ClassSession, e: TeacherCommandApplied) -> ClassSession:
    s = replace(s, tseq=s.version)  # `_accounted` has already counted this event: the version of the last teacher command
    a = e.action
    k = a.kind
    if k is TeacherActionKind.PAUSE:
        for room in _targets(s, a.room, (RoomMode.LIVE,)):
            s = _with_room(s, room, _mode(s, s.rooms[room], RoomMode.PAUSED, e.at))
    elif k is TeacherActionKind.RESUME:
        for room in _targets(s, a.room, (RoomMode.PAUSED, RoomMode.HANDED_BACK, RoomMode.SAFETY_HOLD)):
            r = replace(s.rooms[room], ladder=None, drift={}, hold=None, safe_pending=None, cue_due=True, cleared_at=None)
            s = _with_room(s, room, _floor(s, _mode(s, r, RoomMode.LIVE, e.at), FREE, e.at))
    elif k is TeacherActionKind.TAKE_OVER and a.room is not None:
        s = _with_room(s, a.room, _mode(s, s.rooms[a.room], RoomMode.TAKEN_OVER, e.at))
    elif k is TeacherActionKind.RELEASE and a.room is not None:
        r = replace(s.rooms[a.room], cue_due=True)
        s = _with_room(s, a.room, _floor(s, _mode(s, r, RoomMode.LIVE, e.at), FREE, e.at))
    elif k is TeacherActionKind.INVITE_CHILD and a.room is not None:
        s = _with_room(s, a.room, replace(s.rooms[a.room], directed=a.child))
    elif k is TeacherActionKind.ACKNOWLEDGE_BREAKOUT:
        s = replace(s, teachers=_put(s.teachers, e.teacher, Teacher(e.at)))
    return s


def _signalled(s: ClassSession, e: DriftSignalled) -> ClassSession:
    r = s.rooms[e.room]
    ladder = Ladder(1, e.at) if r.ladder is None else replace(r.ladder, eased_since=None)
    return _with_room(s, e.room, replace(r, drift={**r.drift, e.kind: e.at}, ladder=ladder))


def _eased(s: ClassSession, e: DriftEased) -> ClassSession:
    r = s.rooms[e.room]
    ladder = r.ladder if r.ladder is None else replace(r.ladder, eased_since=e.at if e.easing else None)
    return _with_room(s, e.room, replace(r, ladder=ladder))


def _cleared(s: ClassSession, e: DriftCleared) -> ClassSession:
    return _with_room(s, e.room, replace(s.rooms[e.room], ladder=None, drift={}, cleared_at=e.at))


def _stepped(s: ClassSession, e: LadderStepped) -> ClassSession:
    return _with_room(s, e.room, replace(s.rooms[e.room], ladder=Ladder(e.rung, e.at)))


def _handed_back(s: ClassSession, e: HandedBack) -> ClassSession:
    r = replace(s.rooms[e.room], ladder=None, drift={}, cleared_at=None)
    return _with_room(s, e.room, _mode(s, r, RoomMode.HANDED_BACK, e.at))


def _held(s: ClassSession, e: SafetyHoldRaised) -> ClassSession:
    r = replace(s.rooms[e.room], hold=Hold(e.cause, e.utterance), safe_pending=e.script)
    return _with_room(s, e.room, r if r.mode is RoomMode.TAKEN_OVER else _mode(s, r, RoomMode.SAFETY_HOLD, e.at))


def _resumed(s: ClassSession, e: ClassResumed) -> ClassSession:
    s = replace(s, epoch=e.epoch)

    def back(r: Room) -> Room:
        if r.mode is not RoomMode.LIVE:
            return r
        if r.floor.kind in (FloorKind.FREE, FloorKind.TEACHER):  # the teacher's hold does not outlive the restart; timers re-armed
            r = _floor(s, r, FREE, e.at)
        return replace(r, cue_due=True)

    return _each_room(s, back)


def _ended(s: ClassSession, e: ClassEnded) -> ClassSession:
    return replace(_each_room(s, lambda r: replace(r, deadline=None)), status=ClassStatus.ENDED, end_reason=e.reason)


_EFFECTS: dict[type[Event], Callable[[Any, Any], ClassSession]] = {
    ChildAdmitted: _admitted, EligibilityChanged: _eligibility, ParticipantRemoved: _removed,
    ClassStarted: _started,
    PhaseEntered: lambda s, e: _enter_phase(s, e.cursor, e.at),
    PhaseAdvanced: lambda s, e: _enter_phase(s, e.to_cursor, e.at),
    ClosingEntered: lambda s, e: replace(s, status=ClassStatus.CLOSING),
    BreakoutOpened: _breakout_opened, BreakoutClosed: _breakout_closed,
    TeacherAcknowledged: lambda s, e: replace(s, teachers=_put(s.teachers, e.teacher, Teacher(e.at))),
    SpeechObserved: _speech, MoveCommitted: _committed, LumiSpeechEnded: _speech_ended, FloorYielded: _yielded, FloorFreed: _freed,
    TurnOpened: _turn_opened, TurnEnded: _turn_ended, ChildCredited: _credited, ChildReleased: _released,
    TeacherCommandApplied: _teacher_command, DriftSignalled: _signalled, DriftEased: _eased, DriftCleared: _cleared,
    LadderStepped: _stepped, HandedBack: _handed_back, SafetyHoldRaised: _held, ClassResumed: _resumed, ClassEnded: _ended,
}

def evolve(state: ClassSession | None, event: Event) -> ClassSession:
    """The state after `event`. A stream starts with `ClassOpened` and nothing else may start it."""
    if isinstance(event, ClassOpened):
        if state is not None:
            raise ValueError("a class opens once")
        return _opened(event)
    effect = _EFFECTS.get(type(event))
    if state is None or effect is None:
        raise ValueError("a class opens with ClassOpened and goes on with the events of the class")
    return effect(_accounted(state, event), event)


def rehydrate(events: Iterable[Event], state: ClassSession | None = None) -> ClassSession | None:
    """`fold(evolve, state, events)`: the state a stored log stands for (O4); from `None` it is the class's whole history."""
    for event in events:
        state = evolve(state, event)
    return state
