"""Hypothesis strategies for `ClassSession`: states drawn directly (not replayed from a log), plans and commands for any state.

`class_states()` draws a state from the typed state space with the derived fields in step (a floor's `speaking`, a room's armed
deadline) and nothing else promised: floors may be held by ineligible children, waits may break the order, modes may disagree with
floors. A test keeps the draws that satisfy the J of its invariant (`.filter(J)`): that is inductiveness (O2), not reachability.
`commands(state)` draws a command, valid or not, for that state: forged credits, stale bases, wrong epochs and times, unknown rooms.
"""

from __future__ import annotations

import itertools
from datetime import timedelta
from typing import Any

from hypothesis import strategies as st

from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    ClassSession,
    CloseBreakout,
    CommitMove,
    CreditChild,
    EndClass,
    EndLumiSpeech,
    Facet,
    Facets,
    Floor,
    FloorKind,
    GroupParams,
    Heard,
    Hold,
    Known,
    Ladder,
    Ledger,
    Move,
    MoveKind,
    ObserveSpeech,
    OpenBreakout,
    Participant,
    PlanRef,
    RaiseSafetyHold,
    RemoveParticipant,
    ResumeClass,
    Room,
    RoomMode,
    StartClass,
    Teacher,
    TeacherAction,
    TeacherActionKind,
    Tick,
    Unattributed,
    VerdictRef,
    YieldFloor,
    deadline_for,
    envelope,
    preapproved_move,
    room_context,
    text_hash,
)
from arkacademy.facilitation.domain.state import ClassSession as _State
from arkacademy.facilitation.domain.values import (
    AttributionSource,
    BreakoutCloseReason,
    ClassStatus,
    DriftKind,
    EndReason,
    NicknameRef,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    UnattributedReason,
    YieldCause,
    child,
    lumi,
)
from arkacademy.shared.childdata import Nickname, RedactedText
from tests.property.facilitation.factories import BASE, CANARY, CLASS, PLAN_REF, POLICY, TEACHER, at, make_plan

_IDS = itertools.count(1)
KINDS = list(MoveKind)
LEDGER_CANARY = 9_173_421  # a number no honest context contains


def fresh() -> str:
    return f"gen-{next(_IDS)}"


@st.composite
def plans(draw: st.DrawFn) -> Any:
    cap = draw(st.integers(2, 6))
    declines = draw(st.integers(1, 3))
    tau = draw(st.sampled_from([0.5, 0.8, 0.95]))
    return make_plan(GroupParams(cap=cap, max_declines=declines, tau=tau))


def often(draw: st.DrawFn, pct: int) -> bool:
    """True `pct` times in a hundred, and on the simplest draw (so that the boundary cases do not crowd out the ordinary ones)."""
    return draw(st.integers(0, 99)) < pct


def rare(draw: st.DrawFn, pct: int) -> bool:
    """True `pct` times in a hundred, and False on the simplest draw."""
    return draw(st.integers(0, 99)) >= 100 - pct


def _flags(draw: st.DrawFn, p: float = 0.3) -> bool:
    return rare(draw, int(p * 100))


@st.composite
def class_states(draw: st.DrawFn, *, status: ClassStatus | None = None) -> ClassSession:
    plan = draw(plans())
    params = plan.params
    n = draw(st.integers(0, 8))
    ids = [f"c{i}" for i in range(1, n + 1)]
    st_ = status or draw(st.sampled_from([ClassStatus.RUNNING] * 6 + [ClassStatus.CLOSING, ClassStatus.OPEN]))
    running = st_ is not ClassStatus.OPEN
    elapsed = draw(st.integers(0, params.budget_s - 1)) if running else 0
    if st_ is ClassStatus.CLOSING:
        elapsed = draw(st.integers(params.budget_s - params.wrap_up_reserve_s, params.budget_s - 1))
    elif running:
        elapsed = min(elapsed, params.budget_s - params.wrap_up_reserve_s - 1)
    last_now = at(elapsed)
    participants: dict[str, Participant] = {}
    for p in ids:
        eligible = often(draw, 75)
        f = Facets(True, True, True, False) if eligible else Facets(*(draw(st.booleans()) for _ in range(4)))
        nick = f"{CANARY}{p}" if draw(st.booleans()) else f"Kid{p[1:]}"
        participants[p] = Participant(Nickname(nick), f, 1)
    breakouts = draw(st.integers(0, 2)) if running else 0
    room_ids = ["main", *[f"b{i}" for i in range(1, breakouts + 1)]]
    placement = {p: draw(st.sampled_from(room_ids)) for p in ids}
    heard: dict[str, Heard] = {}
    credited: set[str] = set()
    for i in range(draw(st.integers(0, 6)) if running else 0):
        who = draw(st.sampled_from([*ids, "guest-1"])) if ids else "guest-1"
        known = draw(st.booleans())
        conf = draw(st.sampled_from([params.tau, 1.0, 0.99]))
        kind = draw(st.sampled_from([SpeakerKind.CHILD] * 4 + [SpeakerKind.TEACHER, SpeakerKind.UNKNOWN]))
        attribution: Any = (Known(who, AttributionSource.TRACK, conf) if known
                            else Unattributed(draw(st.sampled_from(list(UnattributedReason)))))
        text = RedactedText(f"{CANARY} words {i}") if known and kind is SpeakerKind.CHILD else None
        room = draw(st.sampled_from(room_ids))
        heard[f"u{i}"] = Heard(room, attribution, kind, 800, at(max(0, elapsed - 5)), text, draw(st.booleans()), params.tau)
        if known and draw(st.booleans()):
            credited.add(f"u{i}")
    rooms: dict[str, Room] = {}
    for rid in room_ids:
        members = frozenset(p for p in ids if placement[p] == rid)
        mode = draw(st.sampled_from([RoomMode.LIVE] * 8 + [RoomMode.PAUSED, RoomMode.TAKEN_OVER, RoomMode.HANDED_BACK, RoomMode.SAFETY_HOLD]))
        if not running:
            mode = RoomMode.LIVE
        ledger = {}
        for p in sorted(members):
            released = rare(draw, 20)
            ledger[p] = Ledger(draw(st.sampled_from([0, 1, 2, LEDGER_CANARY])), draw(st.integers(0, 5)),
                               draw(st.integers(0, params.max_declines if released else params.max_declines - 1)),
                               draw(st.integers(0, max(0, params.cap - 1))) if rare(draw, 50) else 0, released)
        mem = sorted(members)
        kind = draw(st.sampled_from([FloorKind.FREE] * 5 + [FloorKind.LUMI] * 2 + [FloorKind.CHILD] * 2 + [FloorKind.TEACHER]))
        if mode is RoomMode.TAKEN_OVER and often(draw, 85):
            kind = FloorKind.TEACHER
        if not running:
            kind = FloorKind.FREE
        speaking = speaking_kind = speaking_to = None
        floor = Floor(FloorKind.FREE)
        if kind is FloorKind.CHILD and mem:
            floor = child(draw(st.sampled_from(mem)))
        elif kind is FloorKind.LUMI:
            speaking = f"m-{draw(st.integers(1, 9))}"
            floor = lumi(speaking)
            speaking_kind = draw(st.sampled_from([MoveKind.INVITE, MoveKind.PROMPT_ROOM, MoveKind.HAND_BACK, MoveKind.SAFE_RESPONSE,
                                                  MoveKind.GOODBYE]))
            if speaking_kind is MoveKind.INVITE and mem:
                speaking_to = draw(st.sampled_from(mem))
        elif kind is FloorKind.TEACHER:
            floor = Floor(FloorKind.TEACHER)
        since = at(draw(st.integers(max(0, elapsed - 40), elapsed))) if running else BASE
        rung = draw(st.integers(1, len(plan.ladder)))
        ladder = (Ladder(rung, since, draw(st.booleans()), draw(st.sampled_from([None, None, since]))) if running and _flags(draw, 0.3)
                  else None)
        drift = {draw(st.sampled_from(list(DriftKind))): since} if ladder is not None else {}
        hold = Hold("category-synthetic") if mode is RoomMode.SAFETY_HOLD else None
        pending = ("grp.safe.room" if draw(st.booleans()) else None) if hold is not None else None
        echo = (draw(st.sampled_from(mem)), "u0") if mem and "u0" in heard and _flags(draw, 0.3) else None
        rooms[rid] = Room(
            "main" if rid == "main" else "breakout", members, mode, floor, since,
            deadline_for(params, mode, floor, since) if running else None, speaking, ledger,
            draw(st.integers(0, 9)), draw(st.sampled_from([None, *mem])), ladder, drift, since if running else None, speaking_kind,
            speaking_to, _flags(draw), _flags(draw), echo, draw(st.sampled_from([None, *mem])), draw(st.integers(0, 3)),
            tuple(draw(st.lists(st.sampled_from(KINDS), max_size=4))), draw(st.sampled_from([None, since])) if running else None,
            tuple(draw(st.lists(st.sampled_from(ids or ["c1"]), max_size=8))) if ids else (), tuple(draw(st.lists(st.booleans(), max_size=6))),
            draw(st.sampled_from([None, since])), hold, pending)
    version = draw(st.integers(1, 60))
    applied = frozenset(f"applied-{i}" for i in range(draw(st.integers(0, 4))))
    cursor = draw(st.integers(0, len(plan.phases) - 1)) if running else 0
    return _State(CLASS, PLAN_REF, plan, st_, None, draw(st.integers(1, 3)), applied, len(applied), version, last_now,
                  BASE if running else None, draw(st.integers(0, version)), cursor, at(max(0, elapsed - draw(st.integers(0, 200))))
                  if running else None,
                  {TEACHER: Teacher(at(max(0, elapsed - draw(st.integers(0, 60)))) if draw(st.booleans()) else None)},
                  participants, rooms, heard, frozenset(credited))


# --- commands ---------------------------------------------------------------------------------------------------------------------


def _realized(s: ClassSession, room: str, kind: MoveKind, addressee: str | None, refs: tuple[Any, ...], *, text: str) -> Move:
    verdict = VerdictRef(f"allow-{(text_hash(text) or '')[:10]}", text_hash(text) or "", POLICY, "Allow")
    return Move(fresh(), kind, None, addressee, refs, text, verdict, room_context(s, room, kind, refs).digest())


@st.composite
def moves(draw: st.DrawFn, s: ClassSession, room: str, forged: bool = False) -> tuple[Move, int]:
    """A move to commit in `room`: usually one the envelope allows, sometimes forged in one way; and the basis it was decided at."""
    allowed = envelope(s, room)
    basis = s.version if often(draw, 85) else draw(st.integers(0, s.version + 2))
    if not allowed or rare(draw, 15):
        kind = draw(st.sampled_from(KINDS))
        who = draw(st.sampled_from([None, *sorted(s.participants)])) if kind in (MoveKind.INVITE, MoveKind.ECHO_CHILD) else None
        refs = (NicknameRef(who),) if who else ()
        return _realized(s, room, kind, who, refs, text="Hello everyone"), basis
    choice = draw(st.sampled_from(allowed))
    move = preapproved_move(s, room, choice, fresh())
    assert move is not None
    forgeries = ["text", "digest", "verdict", "realize", "addressee", "hash", "ref"]
    forge = draw(st.sampled_from(forgeries if forged else ["none"] * 8 + forgeries))
    if forge == "hash" and choice.kind not in s.plan.realizable:
        forge = "digest"
    if forge == "text":
        move = Move(move.id, move.kind, move.move_ref, move.addressee, move.refs, move.text + " extra", move.verdict, move.ctx_digest)
    elif forge == "digest":
        move = Move(move.id, move.kind, move.move_ref, move.addressee, move.refs, move.text, move.verdict, "0" * 64)
    elif forge == "verdict":
        bad = VerdictRef(move.verdict.id, "1" * 64, move.verdict.policy_version, "Allow")
        move = Move(move.id, move.kind, move.move_ref, move.addressee, move.refs, move.text, bad, move.ctx_digest)
    elif forge == "realize":
        move = _realized(s, room, choice.kind, choice.addressee, choice.refs, text=f"A fresh wording {fresh()}")
    elif forge == "hash":  # a realized text whose verdict judged another text
        text = f"A wording the guard never saw {fresh()}"
        bad = VerdictRef("allow-forged", text_hash("something else") or "", POLICY, "Allow")
        move = Move(move.id, choice.kind, None, choice.addressee, choice.refs, text, bad, room_context(s, room, choice.kind, choice.refs).digest())
    elif forge == "ref" and s.participants:  # a reference to a child that the kind may not carry
        who = draw(st.sampled_from(sorted(s.participants)))
        refs = (*choice.refs, NicknameRef(who))
        move = _realized(s, room, choice.kind, choice.addressee, refs, text=f"A fresh wording {fresh()}")
    elif forge == "addressee" and s.participants:
        who = draw(st.sampled_from(sorted(s.participants)))
        move = Move(move.id, move.kind, move.move_ref, who, move.refs, move.text, move.verdict, move.ctx_digest)
    return move, basis


@st.composite
def targeted(draw: st.DrawFn, s: ClassSession, cid: str, epoch: int, now: Any, only: str | None = None) -> Any:
    """A command aimed at what the state holds: a revocation of the child who has the floor or is being invited, speech of the holder,
    of another child and of the teacher while Lumi speaks, the end of Lumi's speech, a teacher's release, resume, take-over or
    directed invitation, a flag in a room with a child. None when the state offers nothing to aim at."""
    holders = [(k, r.floor.ref) for k, r in sorted(s.rooms.items()) if r.floor.kind is FloorKind.CHILD and r.floor.ref]
    speakers = [(k, r.floor.ref, r.speaking_to) for k, r in sorted(s.rooms.items()) if r.floor.kind is FloorKind.LUMI and r.floor.ref]
    addressed = [(k, p) for k, _, p in speakers if p is not None]
    live = [k for k, r in sorted(s.rooms.items()) if r.mode is RoomMode.LIVE]
    held = [k for k, r in sorted(s.rooms.items()) if r.mode is not RoomMode.LIVE]
    taken = [k for k, r in sorted(s.rooms.items()) if r.mode is RoomMode.TAKEN_OVER]
    members = [(k, p) for k, r in sorted(s.rooms.items()) for p in sorted(r.members)]
    options: list[str] = []
    if holders or addressed:
        options += ["revoke", "revoke", "remove_holder", "leave_call", "opt_out"]
    if holders:
        options += ["holder_speaks", "holder_declines", "credit_holder"]
    if speakers:
        options += ["end_speech", "teacher_speaks", "other_child_barges", "overlap", "yield", "takeover", "pause"]
    options += ["skip", "phase_due"]
    if held:
        options += ["resume"]
    if taken:
        options += ["release"]
    if live and members:
        options += ["direct_invite", "flag_child", "volunteer"]
    if only is not None:
        options = [o for o in options if o == only]
    if not options:
        return None
    what = draw(st.sampled_from(options))
    if what in ("revoke", "remove_holder", "leave_call", "opt_out"):
        who = draw(st.sampled_from([p for _, p in holders] + [p for _, p in addressed]))
        if what == "remove_holder":
            return RemoveParticipant(cid, epoch, now, who, draw(st.sampled_from(list(RemoveReason))))
        facet = {"revoke": Facet.CONSENT, "leave_call": Facet.PRESENT, "opt_out": Facet.OPTED_OUT}[what]
        return ChangeEligibility(cid, epoch, now, who, draw(st.sampled_from([facet, Facet.GATE])), what == "opt_out" or False, "synthetic")
    if what in ("holder_speaks", "holder_declines", "credit_holder"):
        room, who = draw(st.sampled_from(holders))
        if what == "credit_holder":
            known = [u for u, h in sorted(s.heard.items()) if isinstance(h.attribution, Known) and h.attribution.participant == who]
            return CreditChild(cid, epoch, now, room, who, draw(st.sampled_from(known or ["nope"])))
        return ObserveSpeech(cid, epoch, now, room, fresh(), Known(who, AttributionSource.TRACK, 0.95), SpeakerKind.CHILD, 800,
                             RedactedText(f"{CANARY} said"), False, what == "holder_declines")
    if what in ("end_speech", "yield"):
        room, move_id, _ = draw(st.sampled_from(speakers))
        if what == "yield":
            return YieldFloor(cid, epoch, now, room, draw(st.sampled_from(list(YieldCause))))
        return EndLumiSpeech(cid, epoch, now, room, move_id, draw(st.sampled_from(list(SpeechOutcome))))
    if what == "teacher_speaks":
        room, _, _ = draw(st.sampled_from(speakers))
        return ObserveSpeech(cid, epoch, now, room, fresh(), Unattributed(UnattributedReason.UNKNOWN_SPEAKER), SpeakerKind.TEACHER, 800)
    if what in ("other_child_barges", "overlap"):
        room, _, _ = draw(st.sampled_from(speakers))
        mem = sorted(s.rooms[room].members)
        who = draw(st.sampled_from(mem)) if mem else "guest-1"
        att: Any = (Known(who, AttributionSource.TRACK, 0.95) if what == "other_child_barges"
                    else Unattributed(UnattributedReason.OVERLAP))
        return ObserveSpeech(cid, epoch, now, room, fresh(), att, SpeakerKind.CHILD, 800, RedactedText(f"{CANARY} said"))
    if what in ("takeover", "pause"):
        room, _, _ = draw(st.sampled_from(speakers))
        kind = TeacherActionKind.TAKE_OVER if what == "takeover" else TeacherActionKind.PAUSE
        return ApplyTeacherCommand(cid, epoch, now, TEACHER, TeacherAction(kind, room=room))
    if what == "skip":
        return ApplyTeacherCommand(cid, epoch, now, TEACHER, TeacherAction(TeacherActionKind.SKIP))
    if what == "phase_due":
        due = s.phase_start + timedelta(seconds=s.phase.budget_s) if s.phase_start is not None else now
        return Tick(cid, epoch, max(now, due), None)
    if what == "resume":
        return ApplyTeacherCommand(cid, epoch, now, TEACHER, TeacherAction(TeacherActionKind.RESUME, room=draw(st.sampled_from(held))))
    if what == "release":
        return ApplyTeacherCommand(cid, epoch, now, TEACHER, TeacherAction(TeacherActionKind.RELEASE, room=draw(st.sampled_from(taken))))
    room, who = draw(st.sampled_from(members))
    if what == "direct_invite":
        return ApplyTeacherCommand(cid, epoch, now, TEACHER, TeacherAction(TeacherActionKind.INVITE_CHILD, room=room, child=who))
    if what == "volunteer":
        return ObserveSpeech(cid, epoch, now, room, fresh(), Known(who, AttributionSource.TRACK, 0.95), SpeakerKind.CHILD, 800,
                             RedactedText(f"{CANARY} said"))
    return RaiseSafetyHold(cid, epoch, now, room, "category-synthetic", None, Known(who, AttributionSource.TRACK, 0.9))


FOCUS: dict[str, list[str]] = {
    "FAC-I1": ["targeted:revoke", "targeted:revoke", "targeted:remove_holder", "targeted:leave_call", "targeted:opt_out",
               "targeted:credit_holder", "targeted:holder_speaks", "change", "remove", "end_speech", "commit"],
    "FAC-I2": ["commit", "commit", "commit", "targeted:holder_declines", "targeted:direct_invite", "targeted:volunteer", "tick", "tick",
               "admit", "targeted:end_speech"],
    "FAC-I3": ["targeted:takeover", "targeted:pause", "targeted:resume", "targeted:release", "teacher", "teacher", "commit", "commit",
               "tick", "targeted:end_speech", "resume", "resume"],
    "FAC-I4": ["tick", "tick", "tick", "teacher", "commit", "start", "resume", "ack", "targeted:end_speech", "targeted:skip",
               "targeted:skip", "targeted:phase_due", "targeted:phase_due"],
    "FAC-I5": ["commit", "commit", "commit", "commit", "targeted:credit_holder", "targeted:holder_speaks", "credit", "targeted:end_speech"],
    "FAC-I6": ["speech", "speech", "credit", "targeted:credit_holder", "targeted:volunteer", "tick", "targeted:holder_speaks",
               "targeted:holder_declines", "targeted:other_child_barges", "targeted:overlap"],
    "FAC-P1": ["commit", "commit", "commit", "commit", "targeted:flag_child", "hold", "tick", "targeted:end_speech"],
    "FAC-P2": ["tick", "tick", "tick", "commit", "hold", "targeted:pause", "targeted:resume", "targeted:end_speech"],
    "FAC-P4": ["resume", "resume", "tick", "commit", "targeted:takeover", "targeted:holder_speaks", "hold", "targeted:end_speech"],
}


@st.composite
def commands(draw: st.DrawFn, s: ClassSession, focus: str | None = None) -> Any:
    """A command for `s`: mostly well formed for the state, with stale epochs, times and ids and forged facts in the mix."""
    rooms = sorted(s.rooms)
    kids = sorted(s.participants)
    room = draw(st.sampled_from([*rooms] * 4 + ["zz"]))
    kid = draw(st.sampled_from([*kids, "ghost"])) if kids else "ghost"
    jump = draw(st.sampled_from([0, 0, 0, 1, 3, 9, 21, 31, 61, 200]))
    target = s.rooms[room].deadline if room in s.rooms else None
    if target is not None and rare(draw, 25):  # a timer that has just come due
        now = max(s.last_now, target) + timedelta(seconds=draw(st.integers(0, 2)))
    else:
        now = s.last_now + timedelta(seconds=jump)
    if s.started_at is not None and rare(draw, 40 if focus in ("FAC-I4", "FAC-P4") else 5):
        now = s.started_at + timedelta(seconds=s.plan.params.budget_s - draw(st.integers(-5, 130)))
    if rare(draw, 3):
        now = s.last_now - timedelta(seconds=1)
    epoch = s.epoch if often(draw, 93) else s.epoch + draw(st.sampled_from([-1, 1, 2]))
    if epoch < 1:
        epoch = 1
    cid = draw(st.sampled_from(sorted(s.applied))) if s.applied and rare(draw, 3) else fresh()
    kind = draw(st.sampled_from(
        ["commit"] * 6 + ["end_speech"] * 3 + ["speech"] * 5 + ["credit"] * 3 + ["tick"] * 5 + ["teacher"] * 4 + ["change"] * 3
        + ["admit"] * 2 + ["remove", "hold", "yield", "breakout", "close", "ack", "start", "end", "resume"]
        + ["targeted"] * 14))
    if focus in FOCUS and rare(draw, 70):
        kind = draw(st.sampled_from(FOCUS[focus]))
    if kind.startswith("targeted"):
        made = draw(targeted(s, cid, epoch, now, kind.partition(":")[2] or None))
        if made is not None:
            return made
        kind = "speech"
    if kind == "commit":
        open_rooms = [r for r in rooms if envelope(s, r)]
        pick = draw(st.sampled_from(open_rooms)) if open_rooms and often(draw, 80) else (room if room in s.rooms else "main")
        room = pick
        move, basis = draw(moves(s, pick, forged=focus in ("FAC-I5", "FAC-P1") and rare(draw, 60)))
        revoked = frozenset({POLICY}) if rare(draw, 3) else frozenset()
        return CommitMove(cid, epoch, now, room, move, basis, revoked)
    if kind == "end_speech":
        r = s.rooms.get(room)
        mid = r.floor.ref if r is not None and r.floor.kind is FloorKind.LUMI and often(draw, 90) else "other"
        return EndLumiSpeech(cid, epoch, now, room, mid or "other", draw(st.sampled_from(list(SpeechOutcome))))
    if kind == "speech":
        known = draw(st.booleans())
        who = draw(st.sampled_from([*kids, "guest-1"])) if kids else "guest-1"
        conf = draw(st.sampled_from([0.3, 0.79, 0.8, 0.95, 1.0]))
        attribution: Any = (Known(who, AttributionSource.TRACK, conf) if known
                            else Unattributed(draw(st.sampled_from(list(UnattributedReason)))))
        spoken = draw(st.sampled_from([SpeakerKind.CHILD] * 4 + [SpeakerKind.TEACHER, SpeakerKind.UNKNOWN]))
        u = draw(st.sampled_from(sorted(s.heard))) if s.heard and rare(draw, 10) else fresh()
        return ObserveSpeech(cid, epoch, now, room, u, attribution, spoken, 700, RedactedText(f"{CANARY} said") if draw(st.booleans()) else None,
                             draw(st.booleans()), rare(draw, 15))
    if kind == "credit":
        u = draw(st.sampled_from([*sorted(s.heard), "nope"])) if s.heard else "nope"
        h = s.heard.get(u)
        who = h.attribution.participant if h is not None and isinstance(h.attribution, Known) and often(draw, 80) else kid
        return CreditChild(cid, epoch, now, h.room if h is not None and often(draw, 90) else room, who, u)
    if kind == "tick":
        return Tick(cid, epoch, now, None if rare(draw, 40) else room)
    if kind == "teacher":
        action = draw(st.sampled_from(list(TeacherActionKind)))
        parameters = {"room": draw(st.sampled_from([None, room])), "child": kid if draw(st.booleans()) else None,
                      "cue": "slow" if draw(st.booleans()) else None}
        if action in (TeacherActionKind.TAKE_OVER, TeacherActionKind.RELEASE, TeacherActionKind.INVITE_CHILD):
            parameters["room"] = room
        return ApplyTeacherCommand(cid, epoch, now, draw(st.sampled_from([TEACHER] * 9 + ["stranger"])), TeacherAction(action, **parameters))
    if kind == "change":
        return ChangeEligibility(cid, epoch, now, kid, draw(st.sampled_from(list(Facet))), draw(st.booleans()), "synthetic")
    if kind == "admit":
        p = draw(st.sampled_from([f"c{len(kids) + 1}", f"c{len(kids) + 2}", *kids[:1], TEACHER]))
        f = Facets(draw(st.booleans()) or True, draw(st.sampled_from([True, True, True, False])), draw(st.booleans()), False)
        return AdmitChild(cid, epoch, now, p, room, Nickname(f"Kid{p}"), f, 1)
    if kind == "remove":
        return RemoveParticipant(cid, epoch, now, kid, draw(st.sampled_from(list(RemoveReason))))
    if kind == "hold":
        who = draw(st.sampled_from(kids)) if kids and draw(st.booleans()) else None
        attribution: Any = (Known(who, AttributionSource.TRACK, 0.9) if who else Unattributed(UnattributedReason.OVERLAP))
        return RaiseSafetyHold(cid, epoch, now, room, "category-synthetic", draw(st.sampled_from([None, "u0"])), attribution)
    if kind == "yield":
        return YieldFloor(cid, epoch, now, room, draw(st.sampled_from(list(YieldCause))))
    if kind == "breakout":
        main = sorted(s.rooms["main"].members) if "main" in s.rooms else []
        chosen = tuple(draw(st.lists(st.sampled_from(main), min_size=1, max_size=4, unique=True))) if main else ("ghost",)
        return OpenBreakout(cid, epoch, now, draw(st.sampled_from(["b1", "b2", "b3"])), chosen)
    if kind == "close":
        return CloseBreakout(cid, epoch, now, room, draw(st.sampled_from(list(BreakoutCloseReason))))
    if kind == "ack":
        return AcknowledgeTeacher(cid, epoch, now, draw(st.sampled_from([TEACHER, TEACHER, "stranger"])))
    if kind == "start":
        return StartClass(cid, epoch, now)
    if kind == "end":
        return EndClass(cid, epoch, now, draw(st.sampled_from(list(EndReason))))
    return ResumeClass(cid, s.epoch + 1 if often(draw, 90) else s.epoch, now, fresh())


__all__ = ["LEDGER_CANARY", "PlanRef", "class_states", "commands", "fresh", "plans"]
