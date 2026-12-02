"""Drift signals and the re-anchoring ladder (specs/011-facilitation data-model.md §8; FAC-D8, FAC-D9, FAC-I4 (c)): each signal at its
threshold and one step beside it, the episode's rungs, the easing and the clearing, the cooldown."""

from __future__ import annotations

from dataclasses import replace

from arkacademy.facilitation.domain import (
    GroupParams,
    MoveKind,
    RoomMode,
    TeacherActionKind,
    active_signals,
    drift_events,
)
from arkacademy.facilitation.domain.events import DriftCleared, DriftEased, DriftSignalled, LadderStepped
from arkacademy.facilitation.domain.state import Ladder
from arkacademy.facilitation.domain.values import DriftKind, Facet
from tests.property.facilitation.factories import Class, at, make_plan, running


def activity(children: int = 4, params: GroupParams | None = None) -> Class:
    c = running(children, make_plan(params))
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(1)
    c.say()
    return c


def credit_round(c: Class, who: str) -> None:
    """`who` answers aloud when invited (any floor holder is credited), so that the room's credits name them."""
    u = f"u{c.n}"
    c.ok_speech("main", u, who)
    c.credit("main", who, u)


def signals(c: Class, plus: float = 0) -> frozenset[DriftKind]:
    return active_signals(c.s, "main", at(c.t + plus))


def test_no_signal_in_a_fresh_activity() -> None:
    assert signals(activity()) == frozenset()


def test_dominance_needs_a_full_window_three_invitable_children_and_more_than_half() -> None:
    c = activity(4)
    for _ in range(4):
        credit_round(c, "c1")
    assert DriftKind.DOMINANCE not in signals(c)  # 4 of 4 credits but the window of 8 is not full
    for _ in range(3):
        credit_round(c, "c1")
    assert DriftKind.DOMINANCE not in signals(c)  # 7
    credit_round(c, "c1")
    assert DriftKind.DOMINANCE in signals(c)  # 8 of 8
    for who in ("c2", "c3", "c2", "c3"):
        credit_round(c, who)
    assert DriftKind.DOMINANCE not in signals(c)  # c1 has 4 of the last 8: exactly half is not more than half
    credit_round(c, "c2")
    assert DriftKind.DOMINANCE not in signals(c)
    d = activity(2)
    for _ in range(8):
        credit_round(d, "c1")
    assert DriftKind.DOMINANCE not in signals(d)  # two invitable children: not enough for a room to be dominated


def test_dominance_counts_only_children_who_can_still_be_invited() -> None:
    c = activity(3)
    for _ in range(8):
        credit_round(c, "c1")
    assert DriftKind.DOMINANCE in signals(c)
    c.change("c2", Facet.PRESENT, False)
    assert DriftKind.DOMINANCE not in signals(c)


def test_silence_is_thirty_seconds_after_a_prompt_with_no_speech_of_anyone() -> None:
    c = activity(3)
    c.advance(1)
    c.say()  # an invitation, its turn open
    c.advance(9)
    c.tick("main")  # the child's window closed: the floor is Free after a prompt
    silent = c.s.rooms["main"].silent_since
    assert silent is not None
    assert DriftKind.SILENCE not in active_signals(c.s, "main", silent + (at(29) - at(0)))
    assert DriftKind.SILENCE in active_signals(c.s, "main", silent + (at(30) - at(0)))
    c.advance(5)
    c.ok_speech("main", "ux", None, text=None)  # anybody speaking, attributed or not, clears it
    assert c.s.rooms["main"].silent_since is None and DriftKind.SILENCE not in signals(c, 100)


def test_off_topic_is_half_of_the_last_six_known_utterances_labelled_so() -> None:
    c = activity(3)
    for i in range(6):
        c.ok_speech("main", f"o{i}", "c1" if i % 2 else "c2", off_topic=i < 3)
        assert (DriftKind.OFF_TOPIC in signals(c)) == (i == 5), i  # three of six: exactly half
    c.ok_speech("main", "o6", "c1", off_topic=False)
    assert DriftKind.OFF_TOPIC not in signals(c)  # two of the last six
    d = activity(3)
    for i in range(6):
        d.ok_speech("main", f"p{i}", None, text=None, off_topic=True)
    assert DriftKind.OFF_TOPIC not in signals(d)  # an unattributed utterance's label is never kept (it says nothing about a child)


def test_overrun_is_a_quarter_past_the_phase_budget() -> None:
    c = activity(3)
    start = c.s.phase_start
    assert start is not None
    budget = c.s.phase.budget_s
    assert DriftKind.OVERRUN not in active_signals(c.s, "main", start + (at(budget * 1.25 - 1) - at(0)))
    assert DriftKind.OVERRUN in active_signals(c.s, "main", start + (at(budget * 1.25) - at(0)))


def test_a_teacher_cue_stays_active_for_a_clear_window() -> None:
    c = activity(3)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    assert DriftKind.TEACHER_CUE in signals(c, 59) and DriftKind.TEACHER_CUE not in signals(c, 60)


def test_the_first_signal_opens_an_episode_at_rung_one_and_the_ladder_steps_once_the_rung_was_said() -> None:
    c = activity(3)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    ladder = c.s.rooms["main"].ladder
    assert ladder is not None and ladder.rung == 1 and not ladder.said and c.choices()[0].kind is MoveKind.RE_ANCHOR
    c.advance(30)
    assert drift_events(c.s, "main", "t", at(c.t)) == ()  # the rung has not been said: no step
    c.say()
    said = c.s.rooms["main"].ladder
    assert said is not None and said.said
    c.advance(19)
    assert drift_events(c.s, "main", "t", at(c.t)) == ()
    c.advance(1)
    events = drift_events(c.s, "main", "t", at(c.t))
    assert [type(e) for e in events] == [LadderStepped] and events[0].rung == 2  # type: ignore[union-attr]


def test_the_ladder_goes_up_one_rung_at_a_time_to_the_hand_back() -> None:
    c = activity(3, GroupParams(clear_window_s=10_000))
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    seen = []
    while c.s.rooms["main"].mode is RoomMode.LIVE:
        r = c.s.rooms["main"]
        if r.ladder is not None and not r.ladder.said:
            seen.append(r.ladder.rung)
            c.say()
        c.advance(5)
        c.tick()
    assert seen == [1, 2, 3, 4] and c.s.rooms["main"].ladder is None and c.s.rooms["main"].mode is RoomMode.HANDED_BACK


def test_an_episode_eases_when_every_signal_is_quiet_and_clears_after_the_clear_window() -> None:
    c = activity(3)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    c.say()
    c.advance(60)  # the cue lapses
    eased = drift_events(c.s, "main", "t1", at(c.t))
    assert [type(e) for e in eased] == [DriftEased] and eased[0].easing  # type: ignore[union-attr]
    c.tick()
    assert c.s.rooms["main"].ladder is not None and c.s.rooms["main"].ladder.eased_since is not None  # type: ignore[union-attr]
    c.advance(59)
    assert drift_events(c.s, "main", "t2", at(c.t)) == ()
    c.advance(1)
    cleared = drift_events(c.s, "main", "t3", at(c.t))
    assert [type(e) for e in cleared] == [DriftCleared]
    c.tick()
    r = c.s.rooms["main"]
    assert r.ladder is None and r.drift == {} and r.cleared_at == at(c.t)


def test_a_signal_that_comes_back_while_easing_stops_the_clock() -> None:
    c = activity(3)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    c.say()
    c.advance(60)
    c.tick()
    assert c.s.rooms["main"].ladder.eased_since is not None  # type: ignore[union-attr]
    c.teacher(TeacherActionKind.CUE, room="main", cue="again")
    r = c.s.rooms["main"]
    assert r.ladder is not None and r.ladder.eased_since is None
    c.advance(1)
    events = drift_events(c.s, "main", "t", at(c.t))
    assert not any(isinstance(e, DriftCleared) for e in events)


def test_a_room_that_just_cleared_is_in_its_cooldown_for_a_rung_window_unless_the_teacher_cues() -> None:
    c = activity(3)
    r = c.s.rooms["main"]
    cooling = replace(r, cleared_at=at(c.t), ladder=None, drift={})
    s = replace(c.s, rooms={**c.s.rooms, "main": cooling}, phase_start=at(c.t - 1000))  # an overrun is active
    assert DriftKind.OVERRUN in active_signals(s, "main", at(c.t + 5))
    assert drift_events(s, "main", "t", at(c.t + 19)) == ()
    assert [type(e) for e in drift_events(s, "main", "t", at(c.t + 20))] == [DriftSignalled]


def test_drift_is_judged_only_in_live_rooms_of_a_running_class() -> None:
    c = activity(3)
    c.teacher(TeacherActionKind.PAUSE)
    assert drift_events(c.s, "main", "t", at(c.t + 500)) == ()
    c.teacher(TeacherActionKind.RESUME)
    c.advance(2700 - 100 - c.t)
    c.ack()
    assert c.s.status.value == "Closing" and drift_events(c.s, "main", "t", at(c.t + 1)) == ()
    assert isinstance(Ladder(1, at(0)).rung, int)
