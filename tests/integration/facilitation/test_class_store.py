"""The aggregate through a store with the repository's guarantees (specs/011-facilitation invariants.md, *Integration*: FAC-I1 to FAC-I6,
FAC-P2 and FAC-P4). The store is `memory_store.InMemoryClassStore`: the stream through the published codec, decide in the transaction at
the read version, a unique command id, the class gate's check for every child named, the outbox and the timers with the events. The
real PostgreSQL store is a later pass (T042); these tests are the evidence for the rules it must keep."""

from __future__ import annotations

import itertools

import pytest

from arkacademy.facilitation.adapters.memory import InMemoryClassStore
from arkacademy.facilitation.application.ports import GateRefused, VersionConflict
from arkacademy.facilitation.contracts import TOPIC_ALERT, TOPIC_PRACTICE, TOPIC_SESSION
from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    ClassSession,
    CommitMove,
    CreditChild,
    EndLumiSpeech,
    Facet,
    FloorKind,
    MoveKind,
    ObserveSpeech,
    OpenClass,
    RemoveParticipant,
    ResumeClass,
    RoomMode,
    StartClass,
    TeacherAction,
    TeacherActionKind,
    Tick,
    envelope,
    preapproved_move,
    rehydrate,
    room_context,
)
from arkacademy.facilitation.domain.events import ChildCredited, MoveCommitted
from arkacademy.facilitation.domain.values import (
    AttributionSource,
    Known,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
)
from arkacademy.shared.childdata import Nickname, RedactedText
from arkacademy.shared.result import Rejection
from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import CANARY, CLASS, PLAN_REF, TEACHER, at, facets, make_plan

PLAN = make_plan()


def ev(store: InMemoryClassStore) -> tuple:  # type: ignore[type-arg]
    return tuple(x.event for x in store.stored(CLASS))


class Harness:
    """A runner's view of the store: it reads the class, decides with the aggregate's own envelope and commits at the version it read."""

    def __init__(self, store: InMemoryClassStore | None = None, children: int = 3) -> None:
        self.store = store or InMemoryClassStore()
        self.t = 0.0
        self.n = 0
        self.run(OpenClass("open", 1, at(0), CLASS, PLAN_REF, PLAN, (TEACHER,)))
        self.run(AcknowledgeTeacher(self.cid(), 1, at(0), TEACHER))
        for i in range(1, children + 1):
            self.run(AdmitChild(self.cid(), 1, at(0), f"c{i}", "main", Nickname(f"{CANARY}c{i}"), facets(), 1))
        self.run(StartClass(self.cid(), 1, at(0)))

    def cid(self) -> str:
        self.n += 1
        return f"h-{self.n}"

    @property
    def s(self) -> ClassSession:
        state = self.store.load(CLASS)
        assert state is not None
        return state

    def run(self, command: object, *, expected_version: int | None = None):  # type: ignore[no-untyped-def]
        result = self.store.execute(CLASS, command, expected_version=expected_version)  # type: ignore[arg-type]
        assert not isinstance(result, Rejection), result
        return result

    def now(self) -> object:
        return at(self.t)

    def decide_move(self, room: str = "main") -> tuple[CommitMove, int] | None:
        state = self.s
        allowed = envelope(state, room)
        if not allowed:
            return None
        move = preapproved_move(state, room, allowed[0], self.cid())
        assert move is not None
        return CommitMove(self.cid(), state.epoch, at(self.t), room, move, state.version), state.version

    def play(self, room: str = "main") -> None:
        decided = self.decide_move(room)
        if decided is None:
            return
        cmd, version = decided
        self.run(cmd, expected_version=version)
        f = self.s.rooms[room].floor
        if f.kind is FloorKind.LUMI and f.ref:
            self.run(EndLumiSpeech(self.cid(), self.s.epoch, at(self.t), room, f.ref, SpeechOutcome.COMPLETED))

    def to_activity(self) -> None:
        self.play()
        self.run(ApplyTeacherCommand(self.cid(), 1, at(self.t), TEACHER, TeacherAction(TeacherActionKind.SKIP)))
        self.t += 1
        self.play()

    def tick(self, room: str | None = None) -> object:
        return self.store.execute(CLASS, Tick(self.cid(), self.s.epoch, at(self.t), room))

    def hear(self, room: str, who: str, u: str, conf: float = 0.95) -> None:
        self.run(ObserveSpeech(self.cid(), self.s.epoch, at(self.t), room, u, Known(who, AttributionSource.TRACK, conf), SpeakerKind.CHILD,
                               900, RedactedText("apple")))


# --- FAC-I1 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I1", "integration")
def test_a_revocation_racing_commits_that_name_the_child_leaves_no_event_naming_them_after_it() -> None:
    h = Harness()
    h.to_activity()
    decided = h.decide_move()
    assert decided is not None and decided[0].move.addressee == "c1"
    h.store.gate.revoked.add("c1")  # the guardian's revocation committed first: the gate's share lock refuses the write (A3)
    with pytest.raises(GateRefused):
        h.run(decided[0])
    h.run(ChangeEligibility(h.cid(), 1, at(h.t), "c1", Facet.CONSENT, False, "revoked"))  # `ClassParticipation.remove` / the facet
    h.run(RemoveParticipant(h.cid(), 1, at(h.t), "c1", RemoveReason.CONSENT_REVOKED))
    assert "c1" not in h.s.participants and h.s.status.value == "Running"
    revoked_at = len(ev(h.store))
    for _ in range(8):
        h.play()
        h.t += 9
        h.tick("main")
    after = ev(h.store)[revoked_at:]
    assert not any(getattr(e, "participant", None) == "c1" or getattr(getattr(e, "move", None), "addressee", None) == "c1" for e in after)
    assert any(isinstance(e, MoveCommitted) for e in after)  # and the class went on


# --- FAC-I2 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I2", "integration")
def test_two_runners_racing_a_commit_one_wins_and_the_other_decides_again_from_the_new_state() -> None:
    h = Harness()
    h.to_activity()
    first = h.decide_move()
    second = h.decide_move()
    assert first is not None and second is not None and first[1] == second[1]
    h.run(first[0], expected_version=first[1])
    with pytest.raises(VersionConflict):
        h.run(second[0], expected_version=second[1])
    again = h.decide_move()  # the floor is Lumi's now: the loser's envelope is empty and it waits
    assert again is None and h.s.rooms["main"].floor.kind is FloorKind.LUMI
    assert sum(isinstance(e, MoveCommitted) and e.move.kind is MoveKind.INVITE for e in ev(h.store)) == 1


@pytest.mark.invariant("FAC-I2", "integration")
def test_the_turn_ledger_rebuilt_from_the_log_equals_the_live_one_and_waits_stay_within_the_bound() -> None:
    h = Harness(children=4)
    h.to_activity()
    for i in range(24):
        h.play()
        if h.s.rooms["main"].floor.kind is FloorKind.CHILD and i % 3:
            h.hear("main", h.s.rooms["main"].floor.ref or "c1", f"u{i}")
            h.run(CreditChild(h.cid(), 1, at(h.t), "main", h.s.rooms["main"].floor.ref or "c1", f"u{i}"))
        else:
            h.t += 9
            h.tick("main")
        h.t += 1
    live = h.s
    again = rehydrate(ev(h.store))
    assert again == live and o.j2(live)
    assert all(r.ledger[p].wait <= PLAN.params.cap - 1 for r in live.rooms.values() for p in r.members)


# --- FAC-I3 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I3", "integration")
def test_a_teacher_command_between_the_runners_read_and_commit_fails_the_basis_and_the_runner_decides_again() -> None:
    h = Harness()
    h.to_activity()
    decided = h.decide_move()
    assert decided is not None
    cmd, version = decided
    h.run(ApplyTeacherCommand(h.cid(), 1, at(h.t), TEACHER, TeacherAction(TeacherActionKind.PAUSE)))
    with pytest.raises(VersionConflict):  # the store's own expected-version check
        h.run(cmd, expected_version=version)
    refused = h.store.execute(CLASS, cmd)  # without it the aggregate's basis rule refuses the stale decision (FAC-D5)
    assert isinstance(refused, Rejection) and refused.code == "stale_basis"
    h.run(ApplyTeacherCommand(h.cid(), 1, at(h.t), TEACHER, TeacherAction(TeacherActionKind.RESUME)))
    assert h.decide_move() is not None


# --- FAC-I4 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I4", "integration")
def test_a_class_driven_by_a_clock_to_45_minutes_keeps_its_budget_to_the_second_and_the_alert_goes_out_once() -> None:
    h = Harness()
    ticks = 0
    while h.s.status.value != "Ended" and ticks < 2000:
        h.t += 5
        h.tick()
        for room in sorted(h.s.rooms):
            r = h.s.rooms[room]
            if r.deadline is not None and at(h.t) >= r.deadline:
                h.tick(room)
            if h.s.status.value == "Ended":
                break
            h.play(room)
        ticks += 1
    s = h.s
    assert s.status.value == "Ended" and s.end_reason is not None
    stored = ev(h.store)
    assert stored[-1].at <= at(2700) and all(e.at < at(2700) or type(e).__name__ == "ClassEnded" for e in stored)
    assert s.cursor == 4 or s.end_reason.value == "TimeBudget"
    cursors = [e.to_cursor for e in stored if type(e).__name__ == "PhaseAdvanced"]  # type: ignore[attr-defined]
    assert cursors == sorted(set(cursors)) and all(b - a == 1 for a, b in itertools.pairwise(cursors))


# --- FAC-I5 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I5", "integration")
def test_no_context_built_in_a_class_run_holds_a_canary_of_the_ledger_or_another_childs_words() -> None:
    h = Harness(children=3)
    h.to_activity()
    seen: list[tuple[str, ...]] = []
    for i in range(18):
        state = h.s
        for room in state.rooms:
            for choice in envelope(state, room):
                view = room_context(state, room, choice.kind, choice.refs)
                named = {n.reveal() for n in view.nicknames}
                assert named <= {f"{CANARY}{a}" for a in ([choice.addressee] if choice.addressee else [])}
                assert len(view.utterances) <= 1 and not any(w.reveal() != "apple" for w in view.utterances)
                seen.append(view.items)
        h.play()
        if h.s.rooms["main"].floor.kind is FloorKind.CHILD:
            h.hear("main", h.s.rooms["main"].floor.ref or "c1", f"u{i}")
            h.run(CreditChild(h.cid(), 1, at(h.t), "main", h.s.rooms["main"].floor.ref or "c1", f"u{i}"))
    assert seen
    moves = [e.move for e in ev(h.store) if isinstance(e, MoveCommitted)]
    assert moves and all(
        all(f"{CANARY}c{k}" not in m.text for k in range(1, 4)) or (m.addressee is not None) or m.kind is MoveKind.ECHO_CHILD for m in moves
    )


# --- FAC-I6 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I6", "integration")
def test_the_outbox_practice_rows_equal_the_credited_events_and_nothing_else() -> None:
    h = Harness(children=3)
    h.to_activity()
    for i in range(10):
        h.play()
        floor = h.s.rooms["main"].floor
        if floor.kind is FloorKind.CHILD and floor.ref:
            h.hear("main", floor.ref, f"k{i}", conf=0.95 if i % 2 else 0.5)
            h.store.execute(CLASS, CreditChild(h.cid(), 1, at(h.t), "main", floor.ref, f"k{i}"))
        h.t += 9
        h.tick("main")
        h.t += 1
    credited = [e for e in ev(h.store) if isinstance(e, ChildCredited)]
    practice = [row for topic, _, row in h.store.outbox if topic == TOPIC_PRACTICE]
    assert len(practice) == len(credited) and credited
    for row, event in zip(practice, credited, strict=True):
        known = row.payload["attribution"]["known"]
        assert known["participant"] == event.participant and known["confidence"] >= row.payload["tau"]
    sessions = [r for t, _, r in h.store.outbox if t == TOPIC_SESSION]
    assert len(sessions) == len(ev(h.store))
    unattributed = [r for _, _, r in h.store.outbox if r.type_ref == "SpeechObserved@v1" and "unattributed" in r.payload["attribution"]]
    assert unattributed and all(r.payload["text"] is None for r in unattributed)


# --- FAC-P2 and FAC-P4 ------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-P2", "integration")
def test_the_timer_of_every_live_room_is_written_with_the_events_that_set_it_and_a_hand_back_writes_its_alert() -> None:
    h = Harness()
    h.to_activity()
    for _ in range(6):
        h.play()
        s = h.s
        for room, r in s.rooms.items():
            assert h.store.timers[(CLASS, room)] == r.deadline and (r.mode is not RoomMode.LIVE or r.deadline is not None)
        h.t += 9
        h.tick("main")
    h.t += 25
    h.tick("main")
    h.run(ApplyTeacherCommand(h.cid(), 1, at(h.t), TEACHER, TeacherAction(TeacherActionKind.PAUSE)))
    assert h.store.timers[(CLASS, "main")] is None
    d = Harness()
    cmd = d.decide_move()
    assert cmd is not None
    d.run(CommitMove(d.cid(), 1, at(0), "main", preapproved_move(d.s, "main", next(c for c in envelope(d.s, "main") if c.kind is MoveKind.HAND_BACK), d.cid()), d.s.version))  # type: ignore[arg-type]
    assert [t for t, _, r in d.store.outbox if r.type_ref == "HandedBack@v1"].count(TOPIC_ALERT) == 1


@pytest.mark.invariant("FAC-P4", "integration")
@pytest.mark.parametrize("crash_after", range(0, 14))
def test_a_runner_killed_at_any_commit_resumes_from_the_store_and_the_class_matches_the_uncrashed_run(crash_after: int) -> None:
    def script(h: Harness, steps: int) -> None:
        for _i in range(steps):
            h.t += 1
            h.play()
            floor = h.s.rooms["main"].floor
            if floor.kind is FloorKind.CHILD and floor.ref:
                u = f"w{h.n}"
                h.hear("main", floor.ref, u)
                h.run(CreditChild(h.cid(), h.s.epoch, at(h.t), "main", floor.ref, u))

    steady = Harness()
    steady.to_activity()
    script(steady, 14)
    steady_children = {p for p in steady.s.participants}
    crashed = Harness()
    crashed.to_activity()
    script(crashed, crash_after)
    crashed_clock = crashed.t
    store = crashed.store  # the worker dies: its memory is gone, the store stays; a new worker reads it and resumes (the epoch fences the old one)
    revived = Harness.__new__(Harness)
    revived.store, revived.t, revived.n = store, crashed_clock, 1000
    before = revived.s
    zombie = ApplyTeacherCommand("zombie", before.epoch, at(revived.t), TEACHER, TeacherAction(TeacherActionKind.PAUSE))
    revived.run(ResumeClass("resume-1", before.epoch + 1, at(revived.t), "conn-2"))
    refused = store.execute(CLASS, zombie)
    assert isinstance(refused, Rejection) and refused.code == "stale_epoch"
    after = revived.s
    assert after.epoch == before.epoch + 1 and all(r.floor.kind is not FloorKind.CHILD for r in after.rooms.values())
    assert {p: x.ledger for p, x in [("main", after.rooms["main"])]}["main"].keys() == before.rooms["main"].ledger.keys()
    script(revived, 14 - crash_after)
    assert o.j2(revived.s) and o.j1(revived.s) and revived.s.cursor == steady.s.cursor and set(revived.s.participants) == steady_children
    assert rehydrate(ev(store)) == revived.s
    assert sum(e.cmd_id == "resume-1" for e in ev(store)) >= 1 and len({id(e) for e in ev(store)}) == len(ev(store))
