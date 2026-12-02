"""Oracles for `ClassSession`, written from the text of specs/011-facilitation/invariants.md (not from the code).

`jN(state)` is the state-level reading of J of invariant N (the part of P that a state can show, and S1 to S5 that are about the
state); `step_N(pre, command, events, post)` is the step-level reading: what each event the decision produced must satisfy in the
state it was applied to (the state before that event), and what the step may change. `ghost` helpers rebuild facts from the log
alone, outside the implementation (the trace tests).

The oracles read only the state's fields, the plan's data and the events; they call none of the aggregate's derived functions
(`eligible`, `invitable`, `next_invitee`, `envelope`): the definitions of the text are restated here.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from arkacademy.facilitation.domain import (
    ClassSession,
    Command,
    Floor,
    FloorKind,
    Known,
    MoveKind,
    RoomMode,
    TeacherActionKind,
    Unattributed,
    evolve,
)
from arkacademy.facilitation.domain.events import (
    ChildAdmitted,
    ChildCredited,
    ChildReleased,
    ClassEnded,
    DriftCleared,
    EligibilityChanged,
    Event,
    FloorYielded,
    HandedBack,
    LadderStepped,
    LumiSpeechEnded,
    MoveCommitted,
    ParticipantRemoved,
    SpeechObserved,
    TeacherCommandApplied,
    TurnEnded,
    TurnOpened,
)
from arkacademy.facilitation.domain.values import (
    NicknameRef,
    OwnUtterance,
    PlanItem,
    TurnOutcome,
)

ALL_J = ("FAC-I1", "FAC-I2", "FAC-I3", "FAC-I4", "FAC-I5", "FAC-I6")


# --- the definitions of the text -------------------------------------------------------------------------------------------------


def elig(s: ClassSession, p: str) -> bool:
    """`eligible(p) = consent ∧ gate ∧ present ∧ ¬optedOut`, and nobody who is not on the roster."""
    m = s.participants.get(p)
    return m is not None and m.facets.consent and m.facets.gate and m.facets.present and not m.facets.opted_out


def invitable_o(s: ClassSession, room: str, p: str) -> bool:
    r = s.rooms[room]
    return p in r.members and elig(s, p) and not r.ledger[p].released


def order(s: ClassSession, room: str) -> list[str]:
    """The invitable children of a room by the key `(wait desc, id asc)`."""
    r = s.rooms[room]
    return sorted((p for p in r.members if invitable_o(s, room, p)), key=lambda p: (-r.ledger[p].wait, p))


def ahead_o(s: ClassSession, room: str, p: str) -> int:
    r = s.rooms[room]
    me = (-r.ledger[p].wait, p)
    return sum(1 for q in r.members if q != p and invitable_o(s, room, q) and (-r.ledger[q].wait, q) < me)


def next_invitee_o(s: ClassSession, room: str) -> str | None:
    last = s.rooms[room].last_invitee
    for p in order(s, room):
        if p != last:
            return p
    return None


def addressee_of_floor(s: ClassSession, room: str) -> str | None:
    r = s.rooms[room]
    return r.speaking_to if r.floor.kind is FloorKind.LUMI else None


# --- J, the state-level parts ---------------------------------------------------------------------------------------------------


def j1(s: ClassSession) -> bool:
    """S1 floor Child(p) ⇒ eligible(p); S2 Lumi(m) with addressee p ⇒ eligible(p); S3 only admitted children are mentioned."""
    for room_id, r in s.rooms.items():
        if r.floor.kind is FloorKind.CHILD and not elig(s, r.floor.ref or ""):
            return False
        a = addressee_of_floor(s, room_id)
        if a is not None and not elig(s, a):
            return False
        if not all(p in s.participants for p in r.members) or not all(p in s.participants for p in r.ledger):
            return False
        if r.last_invitee is not None and r.last_invitee not in s.participants:
            return False
    return True


def j2(s: ClassSession) -> bool:
    cap, d = s.plan.params.cap, s.plan.params.max_declines
    if sum(len(r.members) for r in s.rooms.values()) > cap:  # S1 (strengthened, 2026-12-02 b): the class fits in `main`
        return False
    for room_id, r in s.rooms.items():
        for p in r.members:
            if invitable_o(s, room_id, p) and r.ledger[p].wait + ahead_o(s, room_id, p) > cap - 1:  # S2
                return False
            if not r.ledger[p].released and r.ledger[p].declines >= d:  # S5
                return False
        if r.last_invitee in r.ledger and r.ledger[r.last_invitee].wait != 0:  # S3
            return False
        if (r.floor.kind is FloorKind.LUMI) != (r.speaking is not None) or (  # S4
                r.floor.kind is FloorKind.LUMI and r.speaking != r.floor.ref):
            return False
        if r.floor.kind is FloorKind.TEACHER and r.mode not in (RoomMode.TAKEN_OVER, RoomMode.LIVE):
            return False
    return True


_CLOSING_LINE = {RoomMode.SAFETY_HOLD: MoveKind.SAFE_RESPONSE, RoomMode.HANDED_BACK: MoveKind.HAND_BACK}


def j3(s: ClassSession) -> bool:
    for r in s.rooms.values():
        if r.mode is not RoomMode.LIVE and r.floor.kind is FloorKind.LUMI and r.speaking_kind != _CLOSING_LINE.get(r.mode):  # S2
            return False
        if r.mode is RoomMode.TAKEN_OVER and r.floor.kind is not FloorKind.TEACHER:  # S3
            return False
    return s.tseq <= s.version


def j4(s: ClassSession) -> bool:
    plan = s.plan
    last = len(plan.phases) - 1
    ladder_ok = plan.ladder[-1].kind is MoveKind.HAND_BACK and all(m.kind is not MoveKind.HAND_BACK for m in plan.ladder[:-1])  # S4
    if not ladder_ok or not (0 <= s.cursor <= last) or plan.phases[last].kind.value != "Close":  # S3, S4
        return False
    if s.phase_start is not None and s.phase_start > s.last_now:
        return False
    return all(not (r.ladder is not None and not 1 <= r.ladder.rung <= len(plan.ladder)) for r in s.rooms.values())


def j5(s: ClassSession) -> bool:
    """S3 of FAC-I5: every move the state remembers was one of a kind with refs the table allows is checked per step; the state
    keeps no move, so the state-level part is that the plan's pre-approved texts name no child but through the slot."""
    return all("{" not in line.text.replace("{nickname}", "").replace("{own}", "") for p in s.plan.phases for m in p.moves for line in m.lines)


def j6(s: ClassSession) -> bool:
    for u, h in s.heard.items():
        if isinstance(h.attribution, Known) and h.attribution.confidence < h.tau:  # S4
            return False
        if h.tau != s.plan.params.tau:  # S3
            return False
        if h.text is not None and not (isinstance(h.attribution, Known) and h.kind.value == "Child"):  # S5 (d)
            return False
        if u in s.credited and not (isinstance(h.attribution, Known) and h.attribution.confidence >= s.plan.params.tau):  # P (a)
            return False
    return s.credited <= set(s.heard)


J = {"FAC-I1": j1, "FAC-I2": j2, "FAC-I3": j3, "FAC-I4": j4, "FAC-I5": j5, "FAC-I6": j6}


# --- the step-level readings ----------------------------------------------------------------------------------------------------


def walk(pre: ClassSession, events: Iterable[Event]) -> Iterable[tuple[ClassSession, Event, ClassSession]]:
    """Each event with the state it was applied to and the state after it."""
    s = pre
    for e in events:
        after = evolve(s, e)
        yield s, e, after
        s = after


def step_1(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    for before, e, _ in walk(pre, events):
        if isinstance(e, MoveCommitted) and e.move.addressee is not None:
            assert elig(before, e.move.addressee), "an invitation to an ineligible child"
        if isinstance(e, TurnOpened):
            assert elig(before, e.participant), "a turn opened for an ineligible child"
        if isinstance(e, ChildCredited):
            assert elig(before, e.participant), "a credit to an ineligible child"
            assert e.participant in before.participants, "a credit to somebody not on the roster"
        if isinstance(e, ChildAdmitted):
            assert e.facets.consent and e.facets.gate, "an admission without consent and the class gate"


def step_2(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    for before, e, after in walk(pre, events):
        if isinstance(e, MoveCommitted):
            r = before.rooms[e.room]
            assert r.floor.kind is FloorKind.FREE, "two holders of the floor"
            if e.move.kind is MoveKind.INVITE and not e.directed:
                assert e.move.addressee == next_invitee_o(before, e.room), "an invitation out of the key order"
                assert e.move.addressee != r.last_invitee, "the same child twice in a row"
            elif e.move.kind is MoveKind.INVITE:
                for p, x in r.ledger.items():  # a directed invitation counts for nobody else
                    assert after.rooms[e.room].ledger[p].wait == (0 if p == e.move.addressee else x.wait)
            else:
                assert after.rooms[e.room].ledger == r.ledger, "a move that is no invitation changed the ledger"
        if isinstance(e, TurnEnded) and e.outcome in (TurnOutcome.TIMED_OUT, TurnOutcome.DECLINED):
            entry = before.rooms[e.room].ledger[e.participant]
            assert after.rooms[e.room].floor.kind is FloorKind.FREE
            assert after.rooms[e.room].ledger[e.participant].declines == entry.declines + 1
            if entry.declines + 1 >= before.plan.params.max_declines:
                assert any(isinstance(x, ChildReleased) and x.participant == e.participant for x in events), "no release at D"
            assert not any(isinstance(x, ChildCredited) for x in events), "evidence from a declined or silent turn"


def step_3(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    tseq = pre.tseq
    for before, e, after in walk(pre, events):
        if isinstance(e, TeacherCommandApplied):
            assert after.tseq == after.version, "tseq is not the version of the teacher command"
            tseq = after.tseq
        else:
            assert after.tseq == before.tseq
        if isinstance(e, MoveCommitted):
            assert e.basis >= before.tseq, "a move decided before a teacher command was committed after it"
            mode = before.rooms[e.room].mode
            held_line = mode is RoomMode.SAFETY_HOLD and e.move.kind is MoveKind.SAFE_RESPONSE
            assert mode is RoomMode.LIVE or held_line, "a move in a room that is not live"
    for room, r in pre.rooms.items():
        a = post.rooms.get(room)
        if r.floor.kind is FloorKind.LUMI and a is not None and a.floor != r.floor:  # the stop is an event: the gateway hears it (VOX-I5)
            stopped = [e for e in events if isinstance(e, FloorYielded | LumiSpeechEnded) and e.room == room and e.move_id == r.floor.ref]
            assert stopped, "Lumi lost the floor without an event that stops the speech"
        if room in post.rooms and r.mode is not RoomMode.LIVE and post.rooms[room].mode is RoomMode.LIVE:  # S4
            actions = [(e.action.kind, e.action.room) for e in events if isinstance(e, TeacherCommandApplied)]
            ok = any(k in (TeacherActionKind.RESUME, TeacherActionKind.RELEASE) and a in (None, room) for k, a in actions)
            assert ok, "a room left a teacher mode without a teacher's command"
            if r.mode is RoomMode.TAKEN_OVER:
                assert any(k is TeacherActionKind.RELEASE for k, _ in actions)
    assert post.tseq == tseq


def step_4(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    p = pre.plan.params
    if pre.started_at is not None and pre.status.value in ("Running", "Closing"):
        from datetime import timedelta

        if cmd.now >= pre.started_at + timedelta(seconds=p.budget_s):
            only_end = len(events) == 1 and isinstance(events[0], ClassEnded) and events[0].reason.value == "TimeBudget"
            assert events == () or only_end, "an event other than the end at or after the budget"
            return
        if cmd.now >= pre.started_at + timedelta(seconds=p.budget_s - p.wrap_up_reserve_s):
            closing = (MoveKind.WRAP_UP, MoveKind.GOODBYE, MoveKind.HAND_BACK, MoveKind.SAFE_RESPONSE)
            for e in events:
                if isinstance(e, MoveCommitted):
                    assert e.move.kind in closing, "an activity move in the reserve"
    assert post.cursor in (pre.cursor, pre.cursor + 1), "the cursor rises by one at a time"
    for room, r in pre.rooms.items():
        if r.ladder is None or room not in post.rooms:
            continue
        after = post.rooms[room].ladder
        if after is None:
            ended = (any(isinstance(e, DriftCleared) and e.room == room for e in events)
                     or any(isinstance(e, HandedBack) and e.room == room for e in events)
                     or any(isinstance(e, TeacherCommandApplied) and e.action.kind is TeacherActionKind.RESUME for e in events))
            assert ended, "an episode reset by nothing that ends it"
        else:
            assert after.rung in (r.ladder.rung, r.ladder.rung + 1), "the rung rises by one at a time"
    for e in events:
        if isinstance(e, LadderStepped):
            assert 2 <= e.rung <= len(pre.plan.ladder)
    for before, e, _ in walk(pre, events):
        if isinstance(e, MoveCommitted):
            phase = before.plan.phases[before.cursor]
            pool = {m.move_id for m in (*phase.moves, *before.plan.ladder, *before.plan.common, *before.plan.scripts)}
            assert e.move.move_ref in pool or (e.move.move_ref is None and e.move.kind in before.plan.realizable), "a move outside the phase"


ALLOWED_REFS = {
    MoveKind.INVITE: (PlanItem, NicknameRef), MoveKind.RELEASE_TURN: (PlanItem, NicknameRef),
    MoveKind.ECHO_CHILD: (PlanItem, NicknameRef, OwnUtterance),
}


def step_5(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    for before, e, _ in walk(pre, events):
        if isinstance(e, MoveCommitted):
            allowed = ALLOWED_REFS.get(e.move.kind, (PlanItem,))
            assert all(isinstance(r, allowed) for r in e.move.refs), "a reference the kind may not carry"
            for r in e.move.refs:
                if isinstance(r, OwnUtterance):
                    h = before.heard[r.utterance]
                    assert e.move.kind is MoveKind.ECHO_CHILD and isinstance(h.attribution, Known)
                    assert h.attribution.participant == r.participant == e.move.addressee and h.attribution.confidence >= before.plan.params.tau
                    assert elig(before, r.participant)
                if isinstance(r, NicknameRef):
                    assert r.participant == e.move.addressee
            view = context_json(before, e.room, e.move.kind, e.move.refs)
            assert e.move.ctx_digest == view[1], "the digest is not the digest of the context"


def context_json(s: ClassSession, room: str, kind: MoveKind, refs: tuple[object, ...]) -> tuple[str, str]:
    """The context the text allows, rebuilt here, and its digest: items, nicknames and words the refs name, the phase position and
    the kinds of the last four moves."""
    import hashlib

    phase = s.plan.phases[s.cursor]
    items = [r.item_id for r in refs if isinstance(r, PlanItem)]
    nicks = [s.participants[r.participant].nickname.reveal() for r in refs if isinstance(r, NicknameRef) and r.participant in s.participants]
    words = [s.heard[r.utterance].text.reveal() for r in refs  # type: ignore[union-attr]
             if isinstance(r, OwnUtterance) and r.utterance in s.heard and s.heard[r.utterance].text is not None]
    body = {"room": room, "kind": kind.value, "phase": phase.phase_id, "phase_kind": phase.kind.value, "position": s.cursor,
            "items": items, "nicknames": nicks, "utterances": words, "recent": [k.value for k in s.rooms[room].recent[-4:]]}
    text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return text, hashlib.sha256(text.encode()).hexdigest()


def step_6(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    for u, h in pre.heard.items():
        assert post.heard[u] is h or post.heard[u] == h, "heard is written once"
    for before, e, _ in walk(pre, events):
        if isinstance(e, ChildCredited):
            h = before.heard[e.utterance]
            assert isinstance(h.attribution, Known) and h.attribution.participant == e.participant
            assert h.attribution.confidence >= before.plan.params.tau
            assert e.attribution == h.attribution and e.tau == before.plan.params.tau
        if isinstance(e, SpeechObserved):
            if isinstance(e.attribution, Unattributed) or e.kind.value != "Child":
                assert e.text is None, "the text of an unattributed utterance"
            if isinstance(e.attribution, Known):
                assert e.attribution.confidence >= before.plan.params.tau, "a Known below tau is not kept"
    if type(cmd).__name__ == "Tick":
        assert not any(isinstance(e, ChildCredited) for e in events), "evidence from a tick"
    if type(cmd).__name__ == "ObserveSpeech" and cmd.utterance in pre.heard:  # type: ignore[attr-defined]
        assert not any(isinstance(e, SpeechObserved) for e in events), "a redelivery was recorded again"  # the clock's own events may come


STEP = {"FAC-I1": step_1, "FAC-I2": step_2, "FAC-I3": step_3, "FAC-I4": step_4, "FAC-I5": step_5, "FAC-I6": step_6}


def check_step(invariant: str, pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    assert J[invariant](post), f"{invariant}: J does not hold after {type(cmd).__name__}"
    STEP[invariant](pre, cmd, events, post)


# --- the log-level (ghost) readings, for the trace tests ---------------------------------------------------------------------------


class Ghost:
    """Facts rebuilt from the log alone: the facets of each child, the last teacher command's version, the waits of each room."""

    def __init__(self) -> None:
        self.facets: dict[str, list[bool]] = {}
        self.version = 0
        self.tseq = 0
        self.credits: list[ChildCredited] = []
        self.observed: dict[str, SpeechObserved] = {}

    def elig(self, p: str) -> bool:
        f = self.facets.get(p)
        return f is not None and f[0] and f[1] and f[2] and not f[3]

    def feed(self, e: Event) -> None:
        self.version += 1
        if isinstance(e, ChildAdmitted):
            f = e.facets
            self.facets[e.participant] = [f.consent, f.gate, f.present, f.opted_out]
        elif isinstance(e, EligibilityChanged):
            index = {"Consent": 0, "Gate": 1, "Present": 2, "OptedOut": 3}[e.facet.value]
            self.facets[e.participant][index] = e.value
        elif isinstance(e, ParticipantRemoved):
            self.facets.pop(e.participant, None)
        elif isinstance(e, TeacherCommandApplied):
            self.tseq = self.version
        elif isinstance(e, SpeechObserved):
            self.observed.setdefault(e.utterance, e)
        elif isinstance(e, ChildCredited):
            self.credits.append(e)

    def check_event(self, e: Event) -> None:
        """What each addressing or crediting event must satisfy against the facts rebuilt from the log (FAC-I1, FAC-I3, FAC-I6)."""
        if isinstance(e, MoveCommitted):
            assert e.basis >= self.tseq
            if e.move.addressee is not None:
                assert self.elig(e.move.addressee)
        if isinstance(e, TurnOpened | ChildCredited):
            assert self.elig(e.participant)
        if isinstance(e, ChildCredited):
            seen = self.observed[e.utterance]
            assert isinstance(seen.attribution, Known) and seen.attribution.participant == e.participant
            assert seen.attribution.confidence >= seen.tau and e.attribution == seen.attribution


def floor_is(f: Floor, kind: FloorKind, ref: str | None = None) -> bool:
    return f.kind is kind and f.ref == ref


__all__ = ["ALL_J", "Ghost"]


# --- the process invariants, domain halves (FAC-P1, FAC-P2, FAC-P4) -------------------------------------------------------------------


def _window(s: ClassSession, floor: Floor) -> int:
    p = s.plan.params
    return {FloorKind.FREE: p.longest_silence_s, FloorKind.LUMI: p.max_speech_s, FloorKind.CHILD: p.turn_window_s,
            FloorKind.TEACHER: p.teacher_hold_s}[floor.kind]


def jp1(s: ClassSession) -> bool:
    """S-P1.6 (the state part): a room owed the group safe response is in `SafetyHold`; S-P1.5: the plan's texts are pre-approved."""
    from arkacademy.facilitation.domain import problems

    return all(r.safe_pending is None or r.mode is RoomMode.SAFETY_HOLD for r in s.rooms.values()) and problems(s.plan) == ()


def jp2(s: ClassSession) -> bool:
    """(b) every `Live` room of a running class has its deadline armed for its floor state; (a) its envelope is not empty."""
    from datetime import timedelta

    from arkacademy.facilitation.domain import envelope

    if s.status.value not in ("Running", "Closing"):
        return True
    for room, r in s.rooms.items():
        if r.mode is RoomMode.LIVE:
            if r.deadline != r.since + timedelta(seconds=_window(s, r.floor)):
                return False
            if r.floor.kind is FloorKind.FREE and not any(c.kind is MoveKind.HAND_BACK for c in envelope(s, room)):
                return False
    return True


def jp4(s: ClassSession) -> bool:
    """The state is what the recovery items say: a take-over keeps the teacher, and only a take-over or a live room has the teacher's floor."""
    return all(not (r.mode is RoomMode.TAKEN_OVER and r.floor.kind is not FloorKind.TEACHER)
               and not (r.floor.kind is FloorKind.TEACHER and r.mode not in (RoomMode.TAKEN_OVER, RoomMode.LIVE)) for r in s.rooms.values())


JP = {"FAC-P1": jp1, "FAC-P2": jp2, "FAC-P4": jp4}


def step_p1(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    from arkacademy.facilitation.domain.commands import CommitMove
    from arkacademy.facilitation.domain.values import SLOT
    from arkacademy.shared.lexicon import leaks

    for before, e, _ in walk(pre, events):
        if not isinstance(e, MoveCommitted):
            continue
        m = e.move
        pending = before.rooms[e.room].safe_pending
        assert pending is None or (m.kind is MoveKind.SAFE_RESPONSE and m.move_ref == pending), "a move while the safe response is owed"
        assert m.verdict.kind in ("Allow", "Preapproved")
        if isinstance(cmd, CommitMove):
            assert m.verdict.policy_version not in cmd.revoked_policies, "a revoked policy"
        if m.move_ref is None:
            assert m.verdict.kind == "Allow" and m.verdict.text_hash == m.text_hash, "an Allow verdict for another text"
        else:
            pools = (*before.plan.phases[before.cursor].moves, *before.plan.ladder, *before.plan.common, *before.plan.scripts)
            plan_move = next(x for x in pools if x.move_id == m.move_ref)
            nick = before.participants[m.addressee].nickname.reveal() if m.addressee in before.participants else None
            own = next((before.heard[r.utterance].text.reveal() for r in m.refs  # type: ignore[union-attr]
                        if isinstance(r, OwnUtterance) and r.utterance in before.heard and before.heard[r.utterance].text), None)

            def filled(text: str, nick: str | None = nick, own: str | None = own) -> str:
                text = text.replace(SLOT, nick) if nick else text
                return text.replace("{own}", own) if own else text

            assert any(filled(ln.text) == m.text and ln.verdict == m.verdict for ln in plan_move.lines)
        assert not any(leaks(m.text, spec) for spec in before.plan.phases[before.cursor].conceals), "a concealed word"


def step_p2(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    from arkacademy.facilitation.domain.commands import Tick

    for _, e, _after in walk(pre, events):
        if isinstance(e, MoveCommitted) and e.move.kind is MoveKind.HAND_BACK:
            assert any(isinstance(x, HandedBack) and x.room == e.room for x in events), "a hand-back without its alert"
    ended = any(isinstance(e, ClassEnded) for e in events)
    if isinstance(cmd, Tick) and cmd.room is not None and events and not ended and pre.status.value in ("Running", "Closing"):
        r = pre.rooms[cmd.room]
        if r.mode is RoomMode.LIVE and r.deadline is not None and cmd.now >= r.deadline:
            assert events, "a due timer produced nothing"
            after = post.rooms.get(cmd.room)
            assert after is not None and (after.floor != r.floor or after.mode != r.mode), "a due timer changed neither floor nor mode"


def step_p4(pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    from arkacademy.facilitation.domain.commands import ResumeClass

    assert post.epoch in (pre.epoch, pre.epoch + 1)
    if isinstance(cmd, ResumeClass) and events and not any(isinstance(e, ClassEnded) for e in events):
        assert post.epoch == pre.epoch + 1, "ResumeClass did not bump the epoch"
        clock_closed = any(type(e).__name__ == "BreakoutClosed" for e in events)  # the clock's own events come first
        for room, r in pre.rooms.items():
            if room not in post.rooms:
                assert clock_closed
                continue
            a = post.rooms[room]
            assert a.mode == r.mode and a.hold == r.hold and a.safe_pending == r.safe_pending and a.ladder == r.ladder
            assert clock_closed or (a.ledger == r.ledger and a.members == r.members)
            assert a.floor.kind in (FloorKind.FREE, FloorKind.TEACHER), "a floor kept across the restart"
            if a.floor.kind is FloorKind.TEACHER:
                assert a.mode is RoomMode.TAKEN_OVER
        assert (post.cursor, post.phase_start, post.started_at) == (pre.cursor, pre.phase_start, pre.started_at)
        assert post.participants == pre.participants


STEP_P = {"FAC-P1": step_p1, "FAC-P2": step_p2, "FAC-P4": step_p4}


def check_step_p(invariant: str, pre: ClassSession, cmd: Command, events: tuple[Event, ...], post: ClassSession) -> None:
    assert JP[invariant](post), f"{invariant}: J does not hold after {type(cmd).__name__}"
    STEP_P[invariant](pre, cmd, events, post)
