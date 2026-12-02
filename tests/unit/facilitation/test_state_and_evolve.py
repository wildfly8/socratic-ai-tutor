"""The state's derived values and the fold (specs/011-facilitation data-model.md §3, §7): `eligible`, `invitable`, `ahead`,
`next_invitee`, `room_of`, `deadline_for`, `evolve`, `rehydrate`, `resume`, and the commands' and events' own validation."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from arkacademy.facilitation.domain import (
    AdmitChild,
    ClassSession,
    FloorKind,
    GroupParams,
    RoomMode,
    TeacherActionKind,
    ahead,
    deadline_for,
    eligible,
    evolve,
    invitable,
    invitables,
    next_invitee,
    rehydrate,
    resume,
    room_of,
)
from arkacademy.facilitation.domain.commands import Command, Tick
from arkacademy.facilitation.domain.events import ClassEnded, ClassStarted, ClosingEntered, Event, TurnOpened
from arkacademy.facilitation.domain.state import Ledger
from arkacademy.facilitation.domain.values import EndReason, Facet, Floor, child, lumi
from arkacademy.shared.childdata import Nickname
from tests.property.facilitation.factories import BASE, Class, at, facets, running


def with_ledger(c: Class, **waits: int) -> ClassSession:
    main = c.s.rooms["main"]
    ledger = {p: Ledger(wait=w) for p, w in waits.items()}
    return replace(c.s, rooms={**c.s.rooms, "main": replace(main, ledger={**main.ledger, **ledger})})


def test_eligible_is_the_four_facets_of_an_admitted_child_and_nobody_else() -> None:
    c = running(2)
    assert eligible(c.s, "c1") and not eligible(c.s, "ghost") and not eligible(c.s, "teacher-synthetic-1")
    for facet, value in ((Facet.CONSENT, False), (Facet.GATE, False), (Facet.PRESENT, False), (Facet.OPTED_OUT, True)):
        c.change("c2", facet, value)
        assert not eligible(c.s, "c2")
        c.change("c2", facet, not value)
        assert eligible(c.s, "c2")


def test_invitable_needs_membership_eligibility_and_no_release() -> None:
    c = running(2)
    assert invitable(c.s, "main", "c1") and not invitable(c.s, "nowhere", "c1") and not invitable(c.s, "main", "ghost")
    c.change("c1", Facet.PRESENT, False)
    assert not invitable(c.s, "main", "c1")
    released = replace(c.s, rooms={**c.s.rooms, "main": replace(c.s.rooms["main"], ledger={
        **c.s.rooms["main"].ledger, "c2": Ledger(released=True)})})
    assert not invitable(released, "main", "c2")
    no_entry = replace(c.s, rooms={**c.s.rooms, "main": replace(c.s.rooms["main"], ledger={})})
    assert not invitable(no_entry, "main", "c1")


def test_the_order_is_the_longest_wait_first_ties_by_id_and_ahead_counts_the_children_before() -> None:
    c = running(4)
    s = with_ledger(c, c1=1, c2=3, c3=3, c4=0)
    assert invitables(s, "main") == ("c2", "c3", "c1", "c4")
    assert [ahead(s, "main", p) for p in ("c1", "c2", "c3", "c4")] == [2, 0, 1, 3]
    assert ahead(s, "main", "ghost") == 0
    assert next_invitee(s, "main") == "c2"
    last = replace(s, rooms={**s.rooms, "main": replace(s.rooms["main"], last_invitee="c2")})
    assert next_invitee(last, "main") == "c3"
    alone = running(1)
    only = replace(alone.s, rooms={**alone.s.rooms, "main": replace(alone.s.rooms["main"], last_invitee="c1")})
    assert next_invitee(only, "main") is None


def test_room_of_finds_the_one_room_a_child_is_in() -> None:
    c = running(3)
    assert room_of(c.s, "c1") == "main" and room_of(c.s, "ghost") is None
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    from arkacademy.facilitation.domain import OpenBreakout

    c.ok(OpenBreakout(c.cid(), 1, at(c.t), "b1", ("c1",)))
    assert room_of(c.s, "c1") == "b1" and room_of(c.s, "c2") == "main"


def test_the_deadline_of_each_floor_state_is_the_plans_window_and_none_when_not_live() -> None:
    p = GroupParams()
    since = BASE
    assert deadline_for(p, RoomMode.LIVE, Floor(FloorKind.FREE), since) == since + timedelta(seconds=20)
    assert deadline_for(p, RoomMode.LIVE, lumi("m"), since) == since + timedelta(seconds=20)
    assert deadline_for(p, RoomMode.LIVE, child("c1"), since) == since + timedelta(seconds=8)
    assert deadline_for(p, RoomMode.LIVE, Floor(FloorKind.TEACHER), since) == since + timedelta(seconds=3)
    for mode in (RoomMode.PAUSED, RoomMode.TAKEN_OVER, RoomMode.HANDED_BACK, RoomMode.SAFETY_HOLD):
        assert deadline_for(p, mode, Floor(FloorKind.FREE), since) is None
    q = GroupParams(longest_silence_s=7, max_speech_s=11, turn_window_s=5, teacher_hold_s=2)
    assert [deadline_for(q, RoomMode.LIVE, f, since) - since for f in (Floor(FloorKind.FREE), lumi("m"), child("c"), Floor(FloorKind.TEACHER))] == [
        timedelta(seconds=n) for n in (7, 11, 5, 2)]


def test_a_stream_starts_with_class_opened_and_nothing_else_may_start_or_restart_it() -> None:
    c = Class()
    opened = c.log[0]
    with pytest.raises(ValueError, match="^a class opens once$"):
        evolve(c.s, opened)
    with pytest.raises(ValueError, match="^a class opens with ClassOpened and goes on with the events of the class$"):
        evolve(None, ClassEnded("x", at(0), EndReason.COMPLETED))
    with pytest.raises(ValueError, match="^a class opens with ClassOpened and goes on with the events of the class$"):
        evolve(c.s, Event("x", at(0)))
    assert rehydrate([]) is None and rehydrate(c.log) == c.s and rehydrate(c.log[1:], rehydrate(c.log[:1])) == c.s


def test_the_fold_counts_commands_events_and_the_last_time_once() -> None:
    c = running(2)
    s = c.s
    assert s.version == len(c.log) and s.seq == len(s.applied) and s.last_now == max(e.at for e in c.log)
    again = evolve(s, ClosingEntered(next(iter(s.applied)), at(5)))
    assert again.seq == s.seq and again.version == s.version + 1  # an event of a known command does not make a new command
    earlier = evolve(s, ClosingEntered("fresh", at(-5)))
    assert earlier.last_now == s.last_now and earlier.seq == s.seq + 1


def test_a_class_started_event_arms_every_room_and_the_phase_clock() -> None:
    c = Class()
    c.admit("c1")
    assert c.s.rooms["main"].deadline is None and c.s.started_at is None
    evolved = evolve(c.s, ClassStarted("s", at(7), at(7)))
    assert evolved.started_at == at(7) and evolved.phase_start == at(7) and evolved.rooms["main"].deadline == at(27)


def test_a_turn_opened_event_sets_the_floor_and_its_own_deadline() -> None:
    c = running(2)
    s = evolve(c.s, TurnOpened("t", at(3), "main", "c1", at(11)))
    r = s.rooms["main"]
    assert r.floor == child("c1") and r.since == at(3) and r.deadline == at(11) and r.speaking is None and r.last_action == at(3)


def test_the_recovery_items_of_a_class_are_read_from_the_state() -> None:
    c = running(3)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.say()
    c.change("c3", Facet.PRESENT, False)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    r = resume(c.s)
    assert r.epoch == 1 and r.roster == {"c1": True, "c2": True, "c3": False} and r.cursor == 1 and r.tseq == c.s.tseq
    assert r.started_at == c.s.started_at and r.phase_start == c.s.phase_start and r.last_now == c.s.last_now
    room = r.rooms["main"]
    assert room.floor == child("c1") and room.mode is RoomMode.LIVE and room.rung == 1 and room.signals == {"TeacherCue"}
    assert not room.held and room.safe_pending is None and room.deadline == c.s.rooms["main"].deadline
    assert room.ledgers["c1"].invites == 1
    c.hold("main", None)
    held = resume(c.s).rooms["main"]
    assert held.held and held.safe_pending == "grp.safe.pause"


def test_a_command_and_an_event_refuse_what_cannot_be_read_at_all() -> None:
    with pytest.raises(ValueError, match="^a command id is a short identifier$"):
        Tick("", 1, at(0))
    with pytest.raises(ValueError, match="^an epoch is a whole number from 1$"):
        Tick("t", 0, at(0))
    with pytest.raises(ValueError, match="^an epoch is a whole number from 1$"):
        Tick("t", True, at(0))
    with pytest.raises(ValueError, match="^a command's time is a UTC time$"):
        Tick("t", 1, at(0).replace(tzinfo=None))
    with pytest.raises(ValueError, match="^an event's time is a UTC time$"):
        ClosingEntered("t", at(0).replace(tzinfo=None))
    with pytest.raises(ValueError, match="^a command id is a short identifier$"):
        ClosingEntered("no spaces allowed", at(0))
    assert isinstance(Tick("t", 1, at(0)), Command)
    cmd = AdmitChild("a", 1, at(0), "c1", "main", Nickname("Kid"), facets(), 1)
    assert "Kid" not in repr(cmd)
