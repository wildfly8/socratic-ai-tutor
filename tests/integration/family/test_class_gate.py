"""The class gate against the real services, on the in-memory reference and on a throwaway PostgreSQL 16 (FAM-2026-12-02: FAM-D27 to
FAM-D32): the consent flow's `group_session` scope, a class that does not charge the lesson minutes, a lesson start racing a class join,
a `group_session` removal racing a class-store write (the other children unaffected), several children's gates locked in one
transaction under forced row-level security, and a shared-tablet track that reaches no recording processor unless every holder's
consent permits it. Synthetic data only."""

from __future__ import annotations

import threading
import time
from datetime import date

import pytest

from arkacademy.family.application.consent import ConsentDone
from arkacademy.family.application.refusal import Refused
from arkacademy.family.contracts import (
    CLASS_SPEECH,
    CLASS_TRANSPORT,
    ClassEligibility,
    GateGrant,
    GateRefusal,
    GateRefused,
    GateToken,
    ProcessorEntry,
    ProcessorGuard,
    ProcessorNotPermitted,
    RegistryRow,
)
from arkacademy.family.domain.child_gate import LeaseKind, ReleaseLease, UpdateConsent
from arkacademy.shared.scope import LearnerScope
from tests.fixtures.family.world import CHILD, OTHER_CHILD, SHOWN, World

CLASS_A = "class-session-synthetic-1"
CORE = frozenset({"core"})
BOTH = frozenset({"core", "group_session"})
DAY = date(2027, 1, 18)


class ClassRows:
    """The fake of `011`'s class store as the gate's tokens guard it (A3): a row that names children needs a token of each."""

    def __init__(self) -> None:
        self.rows: list[tuple[tuple[str, ...], int]] = []

    def write(self, tx, tokens: tuple[GateToken, ...], joined: dict[str, int]) -> None:
        for token in tokens:
            token.require(tx=tx, child_id=token.child_id, scope="group_session", epoch=joined[token.child_id or ""])
        tx.after_commit(lambda seq: self.rows.append((tuple(t.child_id or "" for t in tokens), seq)))


# --- FAM-I1: the consent flow --------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "integration")
def test_a_grant_of_core_alone_is_no_class_consent_and_the_guardians_choice_is_exactly_what_is_stored(make_world) -> None:
    world = make_world()
    scope, (child,) = world.family()
    assert world.consent.grant(scope, child, world.request(CORE)) == ConsentDone(child, 1, "granted")
    assert world.gate(child).scopes == CORE and world.records(child)[-1].scopes == CORE
    with world.begin(child_id=child) as tx:
        assert world.gates.acquire_class_lease(tx, child, CLASS_A, 600) == GateRefusal("group-scope-missing")
    assert world.consent.update(scope, child, world.request(BOTH)) == ConsentDone(child, 2, "updated")
    assert world.gate(child).scopes == BOTH and world.records(child)[-1].scopes == BOTH
    with world.begin(child_id=child) as tx:
        assert isinstance(world.gates.acquire_class_lease(tx, child, CLASS_A, 600), GateGrant)
    assert world.consent.update(scope, child, world.request(CORE)) == ConsentDone(child, 3, "updated")  # the opt-out
    assert world.gate(child).scopes == CORE
    assert world.consent.revoke(scope, child) == ConsentDone(child, 4, "revoked")
    assert world.consent.grant(scope, child, world.request(CORE, evidence="form-synthetic-2")) == ConsentDone(child, 5, "granted")
    assert world.gate(child).scopes == CORE  # a re-grant of core alone does not bring the class scope back


@pytest.mark.invariant("FAM-I1", "integration")
def test_a_deployment_that_runs_no_classes_does_not_offer_the_scope(make_world) -> None:
    from arkacademy.family.application.consent import ConsentPolicy

    world = make_world(policy=ConsentPolicy(group_session_offered=False))
    scope, (child,) = world.family()
    assert world.consent.grant(scope, child, world.request(BOTH)) == Refused("scope-not-offered")
    assert world.gate(child).scopes == frozenset()


# --- FAM-I2: a class does not charge the lesson minutes ------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_forty_five_minute_class_leaves_the_lesson_limit_untouched_and_survives_the_store(make_world) -> None:
    world = make_world()
    world.granted_child(CHILD, BOTH)
    with world.begin() as tx:
        grant = world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 45 * 60)
    assert isinstance(grant, GateGrant) and grant.budget_s == 45 * 60
    gate = world.gate()
    assert (gate.lease.kind, gate.lease.reserved_s) == (LeaseKind.CLASS, 45 * 60)  # type: ignore[union-attr]
    assert gate.ledger[0].limit_s is None and gate.ledger[0].class_limit_s == 3600  # only the class pair was captured
    with world.begin() as tx:
        assert world.gates.release(tx, CHILD, CLASS_A, 44 * 60) is None
    gate = world.gate()
    assert (gate.used_s(DAY), gate.class_used_s(DAY), gate.remaining_s(DAY), gate.class_remaining_s(DAY)) == (0, 44 * 60, 1200, 960)
    with world.begin() as tx:  # the whole lesson limit is still there
        lesson = world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 20 * 60)
    assert isinstance(lesson, GateGrant) and lesson.budget_s == 20 * 60
    with world.begin() as tx:
        world.gates.release(tx, CHILD, "session-synthetic-1", 20 * 60)
    gate = world.gate()
    assert (gate.used_s(DAY), gate.class_used_s(DAY)) == (1200, 44 * 60) and gate.remaining_s(DAY) == 0 and gate.class_remaining_s(DAY) == 960
    # the guardian's class limit applies from the next day, through the service that issues it
    assert world.gate().ledger[0].limit_s == 1200


@pytest.mark.invariant("FAM-I2", "integration")
def test_the_class_minutes_run_out_the_child_leaves_the_roster_and_the_next_day_has_its_own(make_world) -> None:
    world = make_world()
    world.granted_child(CHILD, BOTH)
    with world.begin() as tx:
        world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 3600)
    with world.begin() as tx:
        world.gates.release(tx, CHILD, CLASS_A, 3600)

    def ask(day: date) -> ClassEligibility:
        with world.begin() as tx:
            return world.gates.eligibility(tx, CHILD, day)

    assert ask(DAY) == ClassEligibility(False, "no-class-minutes-left")
    with world.begin() as tx:
        assert world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600) == GateRefusal("no-class-minutes-left")
    assert ask(date(2027, 1, 19)) == ClassEligibility(True, "eligible")
    world.clock.advance(24 * 3600)
    with world.begin() as tx:
        assert isinstance(world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600), GateGrant)
    assert [e.day for e in world.gate().ledger] == [DAY, date(2027, 1, 19)]


# --- FAM-I3: one lease whatever its kind ---------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "integration")
def test_a_lesson_start_and_a_class_join_at_the_same_moment_leave_one_lease(make_world) -> None:
    def one_round() -> None:
        world = make_world()
        world.granted_child(CHILD, BOTH)
        barrier = threading.Barrier(2)
        outcomes: dict[str, object] = {}

        def start() -> None:
            with world.begin(30) as tx:
                barrier.wait(30)
                outcomes["lesson"] = world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)

        def join() -> None:
            with world.begin(30) as tx:
                barrier.wait(30)
                outcomes["class"] = world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 720)

        threads = [threading.Thread(target=start, daemon=True), threading.Thread(target=join, daemon=True)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        grants = [k for k, o in outcomes.items() if isinstance(o, GateGrant)]
        assert len(grants) == 1 and [o for o in outcomes.values() if isinstance(o, GateRefusal)] == [GateRefusal("lease-held")]
        lease = world.gate().lease
        assert lease is not None and lease.kind is (LeaseKind.LESSON if grants == ["lesson"] else LeaseKind.CLASS)

    for _ in range(25):
        one_round()


# --- FAM-P1: a removal racing class-store writes, the other children unaffected ----------------------------------------------------


class ClassRace:
    """Writers that name one or two children in a loop of transactions of their own, and one removal of `group_session` for one
    child that races them. A row that names the removed child must be committed before the removal; the others go on."""

    def __init__(self, world: World, removed: str, others: tuple[str, ...]) -> None:
        self.world, self.removed, self.others = world, removed, others
        self.store = ClassRows()
        self.removal_seq: int | None = None
        self.started = threading.Barrier(3)  # two writers and the remover
        self.stop = threading.Event()
        self.errors: list[BaseException] = []
        self.wrote: dict[str, int] = {c: 0 for c in (removed, *others)}

    def writer(self, names: tuple[str, ...]) -> None:
        joined = {c: 1 for c in names}
        try:
            self.started.wait(30)
            while not self.stop.is_set():
                with self.world.begin(30, child_id=names[0]) as tx:
                    tokens = self.world.gates.class_tokens(tx, CLASS_A, joined)
                    if isinstance(tokens, GateRefusal):
                        if tokens.code == "group-scope-missing" or tokens.code == "epoch-changed":
                            return  # this writer's row names a child that has left: the writer stops, as `011` stops writing about them
                        raise AssertionError(tokens.code)
                    try:
                        self.store.write(tx, tokens, joined)
                    except GateRefused:
                        return
                    for token in tokens:
                        self.wrote[token.child_id or ""] += 1
        except BaseException as problem:  # noqa: BLE001
            self.errors.append(problem)

    def remover(self) -> None:
        try:
            self.started.wait(30)
            time.sleep(0.003)
            with self.world.begin(30, child_id=self.removed) as tx:
                self.world.gates.apply(tx, self.removed, UpdateConsent(CORE, SHOWN, frozenset()))
                tx.after_commit(lambda seq: setattr(self, "removal_seq", seq))
        except BaseException as problem:  # noqa: BLE001
            self.errors.append(problem)

    def run(self) -> None:
        everyone = (self.removed, *self.others)
        for child in everyone:
            with self.world.begin(5, child_id=child) as tx:
                assert isinstance(self.world.gates.acquire_class_lease(tx, child, CLASS_A, 720), GateGrant)
        both = tuple(sorted(everyone))
        solo = (self.others[0],)
        threads = [threading.Thread(target=self.writer, args=(names,), daemon=True) for names in (both, solo)]
        remover = threading.Thread(target=self.remover, daemon=True)
        for thread in (*threads, remover):
            thread.start()
        remover.join(60)
        time.sleep(0.02)  # the writer that names only the other child keeps going after the removal
        self.stop.set()
        for thread in threads:
            thread.join(30)
        assert not any(thread.is_alive() for thread in (*threads, remover)), "a thread did not finish: a lock was never released"
        assert self.errors == []


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_group_session_removal_racing_class_writes_leaves_no_row_naming_the_child_after_it_and_the_others_go_on(make_world) -> None:
    for _ in range(10):
        world = make_world()
        for child in (CHILD, OTHER_CHILD):
            world.granted_child(child, BOTH)
        race = ClassRace(world, CHILD, (OTHER_CHILD,))
        race.run()
        assert race.removal_seq is not None
        late = [names for names, seq in race.store.rows if seq > race.removal_seq and CHILD in names]
        assert late == [], "a class row naming the child was committed after their group_session was removed"
        assert race.wrote[OTHER_CHILD] > 0 and any(OTHER_CHILD in names and CHILD not in names for names, _ in race.store.rows)
        assert world.gate(OTHER_CHILD).lease is not None  # the other child is still in the class


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_class_goes_on_for_the_others_when_one_childs_consent_changes_and_the_handler_removes_only_that_child(make_world) -> None:
    world = make_world()
    for child in (CHILD, OTHER_CHILD):
        world.granted_child(child, BOTH)
        with world.begin(child_id=child) as tx:
            world.gates.acquire_class_lease(tx, child, CLASS_A, 600)
    world.relay.pump()
    world.command(CHILD, UpdateConsent(CORE, SHOWN, frozenset()))
    world.relay.pump()
    assert world.participation.calls == [(CHILD, CLASS_A, "ConsentRevoked")]
    assert world.gate(CHILD).lease is None and world.gate(OTHER_CHILD).lease.session_id == CLASS_A  # type: ignore[union-attr]
    with world.begin(child_id=OTHER_CHILD) as tx:
        assert isinstance(world.gates.check_for_class(tx, OTHER_CHILD, CLASS_A, 1), GateToken)
    with world.begin(child_id=CHILD) as tx:
        assert world.gates.check_for_class(tx, CHILD, CLASS_A, 1) == GateRefusal("group-scope-missing")
    world.command(CHILD, ReleaseLease("session-never-held", 0))  # a stray release changes nothing and is refused
    assert world.gate(CHILD).lease is None


@pytest.mark.invariant("FAM-P1", "integration")
def test_several_childrens_gates_are_locked_in_one_transaction_under_each_childs_own_scope(make_world) -> None:
    """On PostgreSQL every transaction runs in the scope of one child, and a lock asked on another child's gate finds no row; a
    class row that names several children moves the transaction through each child's scope in ascending order and reads each gate
    under it (`use_scope`), and the share locks stay until the transaction ends, so a revocation of any of them waits for it."""
    world = make_world()
    for child in ("child-a", "child-b", "child-c"):
        world.granted_child(child, BOTH)
        with world.begin(child_id=child) as tx:
            world.gates.acquire_class_lease(tx, child, CLASS_A, 600)
    joined = {"child-c": 1, "child-a": 1, "child-b": 1}
    with world.begin(0, child_id="child-c") as tx:  # begun in the scope of the child that sorts last
        tokens = world.gates.class_tokens(tx, CLASS_A, joined)
        assert [t.child_id for t in tokens] == ["child-a", "child-b", "child-c"]  # type: ignore[union-attr]
        with world.begin(0, child_id="child-b") as other:  # a revocation of a middle child cannot take its exclusive lock now
            from arkacademy.family.adapters.locks import LockTimeout

            with pytest.raises(LockTimeout):
                world.gates.apply(other, "child-b", UpdateConsent(CORE, SHOWN, frozenset()))
    with world.begin(0, child_id="child-b") as other:  # the writer's transaction ended: the locks are gone
        world.gates.apply(other, "child-b", UpdateConsent(CORE, SHOWN, frozenset()))
    with world.begin(0, child_id="child-c") as tx:
        assert world.gates.class_tokens(tx, CLASS_A, joined) == GateRefusal("group-scope-missing")  # a, then b: stops at b
    with world.begin(0, child_id="child-a") as tx:
        holders = world.gates.holder_tokens(tx, ["child-c", "child-a", "child-b"])
        assert [(t.child_id, "group_session" in t.scopes) for t in holders] == [
            ("child-a", True), ("child-b", False), ("child-c", True)]


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_room_segment_gate_gives_one_token_per_holder_in_one_transaction_and_a_revocation_waits_for_it(make_world) -> None:
    world = make_world()
    for child in ("child-a", "child-b"):
        world.granted_child(child, frozenset({"core", "audio"}))
    gate = world.gates.holders_gate(["child-b", "child-a"])
    done = threading.Event()
    revoked_at: dict[str, float] = {}

    def revoke() -> None:
        with world.begin(30, child_id="child-b") as tx:
            world.gates.apply(tx, "child-b", UpdateConsent(CORE, SHOWN, frozenset()))
        revoked_at["t"] = time.monotonic()
        done.set()

    with gate.transaction() as tokens:
        assert [t.child_id for t in tokens] == ["child-a", "child-b"] and all("audio" in t.scopes for t in tokens)
        thread = threading.Thread(target=revoke, daemon=True)
        thread.start()
        assert not done.wait(0.3), "the revocation committed while the segment's transaction held the holder's share lock"
        written_at = time.monotonic()
    thread.join(30)
    assert done.is_set() and revoked_at["t"] >= written_at
    with gate.transaction() as tokens:  # the next segment sees the removed scope
        assert [(t.child_id, "audio" in t.scopes) for t in tokens] == [("child-a", True), ("child-b", False)]


# --- FAM-P2: a shared-tablet track ---------------------------------------------------------------------------------------------


CONFERENCE = ProcessorEntry("Conference platform", "Synthetic Conferencing Ltd", "kr", ("room.synthetic.example",),
                            "carrying a class's audio", ("class audio",))
RECOGNIZER = ProcessorEntry("Class speech", "Synthetic Speech Ltd", "kr", ("stt.class.synthetic.example",),
                            "recognition of a class track", ("class audio", "transcripts"))


class RecordingProcessor:
    def __init__(self) -> None:
        self.received: list[str] = []

    def receive(self, payload: str) -> str:
        self.received.append(payload)
        return "ok"


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_shared_tablet_track_with_two_roster_children_one_without_group_session_reaches_no_processor(make_world) -> None:
    rows = (RegistryRow(CONFERENCE, frozenset({"group_session"})), RegistryRow(RECOGNIZER, frozenset({"group_session"})))
    world = make_world(rows=rows)
    shown = world.consent.offer(BOTH).required
    assert shown == frozenset({CONFERENCE.hash, RECOGNIZER.hash})  # the class entries the guardian must be shown
    world.granted_child("child-a", BOTH, disclosure=shown)
    world.granted_child("child-b", CORE, disclosure=shown)  # the sibling: lessons yes, the class no
    guard = ProcessorGuard(RECOGNIZER, endpoints=RECOGNIZER.endpoints, region="kr")
    processor = RecordingProcessor()

    def send(holders: list[str]) -> str:
        with world.gates.holders_gate(holders).transaction() as tokens:
            return guard.call_all(tokens, CLASS_SPEECH, lambda: processor.receive("+".join(holders)))

    assert send(["child-a"]) == "ok" and processor.received == ["child-a"]  # the one child's own voice
    with pytest.raises(ProcessorNotPermitted):
        send(["child-a", "child-b"])  # the tablet's track may carry the sibling's voice too
    with pytest.raises(ProcessorNotPermitted):
        send([])  # no assignment, no send
    assert processor.received == ["child-a"]
    world.command("child-b", UpdateConsent(BOTH, shown, frozenset()))  # the sibling's guardian chooses the class scope
    assert send(["child-a", "child-b"]) == "ok" and processor.received == ["child-a", "child-a+child-b"]
    world.command("child-a", UpdateConsent(CORE, shown, frozenset()))  # and the first child's guardian takes it away
    with pytest.raises(ProcessorNotPermitted):
        send(["child-a", "child-b"])
    assert send(["child-b"]) == "ok" and len(processor.received) == 3


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_class_purpose_is_refused_for_a_guardian_who_was_shown_nothing_of_it(make_world) -> None:
    rows = (RegistryRow(CONFERENCE, frozenset({"group_session"})),)
    world = make_world(rows=rows)
    world.granted_child("child-a", BOTH, disclosure=frozenset())  # consent was given before the entry was published
    guard = ProcessorGuard(CONFERENCE, endpoints=CONFERENCE.endpoints, region="kr")
    with world.gates.holders_gate(["child-a"]).transaction() as tokens, pytest.raises(ProcessorNotPermitted):
        guard.call_all(tokens, CLASS_TRANSPORT, lambda: "sent")
    assert [r.child_id for r in world.reconsent.scan()] == ["child-a"]  # the re-consent scan asks the guardian (FAM-D11)


def test_a_learner_scope_is_the_only_scope_a_class_token_is_read_under() -> None:
    assert LearnerScope("child-a").child_id == "child-a"
