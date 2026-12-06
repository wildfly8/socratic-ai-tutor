"""The domain's share of TUT-P1, P2 and P3 through the event store, in memory and on PostgreSQL (A1, A2): the rows hold what was committed,
a second connection fences the first, a session rebuilt in another process is the same session, and the plan's fallback commits like any
move. The turn graph's share is `test_turn_graph_*`. Skipped on PostgreSQL where it is not installed. Synthetic data only."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from socratic_ai_tutor.tutoring.domain import (
    CommitMove,
    MoveCommitted,
    MoveType,
    ResumeSession,
    SessionResumed,
    fallback_for,
    policy,
    rehydrate,
    resume,
)
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.fixtures.tutoring.stores import KINDS, PermissiveGate, open_kit
from tests.property.tutoring.factories import validity_plan, verdict


@pytest.fixture(params=KINDS)
def kit(request: pytest.FixtureRequest) -> Any:
    yield from open_kit(request)


def lesson(kit: Any, *, opened: bool = True) -> TutoringWorld:
    world = TutoringWorld(validity_plan(), store=kit.store, gate=PermissiveGate(), escalations=kit.escalations)
    assert world.start().ok
    if opened:
        world.run(ScriptedLearner())  # the tutor has framed and asked
    return world


@pytest.mark.invariant("TUT-P1", "integration")
def test_every_stored_move_holds_a_text_and_a_verdict_bound_to_it(kit: Any) -> None:
    world = lesson(kit)
    moves = [i.event for i in world.events() if isinstance(i.event, MoveCommitted)]
    assert moves
    for move in moves:
        assert move.verdict.text_hash == hashlib.sha256(move.text.encode("utf-8")).hexdigest()


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_move_whose_verdict_is_for_another_text_leaves_no_row(kit: Any) -> None:
    world = lesson(kit)
    before = len(world.events())
    state = world.state()
    command = CommitMove("m-flaw", state.epoch, state.last_now, MoveType.PROBE, "Why do you say so?", verdict("Another text."),
                         frozenset())
    result = world.committer.execute(world.scope, world.session_id, command)
    assert result.rejection is not None and len(world.events()) == before


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_device_switch_with_two_live_connections_fences_the_first(kit: Any) -> None:
    world = lesson(kit)
    state = world.state()
    resumed = world.committer.execute(world.scope, world.session_id,
                                      ResumeSession("u-new", state.epoch + 1, state.last_now, "conn-new", 5))
    assert resumed.ok
    stale = CommitMove("late", state.epoch, state.last_now, MoveType.PROBE, "Late.", verdict("Late."), frozenset())
    late = world.committer.execute(world.scope, world.session_id, stale)
    assert late.rejection is not None and late.rejection.code == "stale_epoch"


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_session_rebuilt_in_another_process_is_the_same_session_and_the_resume_is_idempotent(kit: Any) -> None:
    world = lesson(kit)
    state = world.state()
    command = ResumeSession("u-new", state.epoch + 1, state.last_now, "conn-new", 5)
    assert world.committer.execute(world.scope, world.session_id, command).ok
    again = world.committer.execute(world.scope, world.session_id, command)
    assert again.ok and again.adopted
    assert sum(isinstance(i.event, SessionResumed) for i in world.events()) == 1
    other = rehydrate(i.event for i in kit.store.read(world.scope, world.session_id))  # a process that starts from the rows alone
    assert other == world.state() and resume(other) == resume(world.state())


@pytest.mark.invariant("TUT-P3", "integration")
def test_the_fallback_commits_through_the_store_and_leaves_a_row_that_says_so(kit: Any) -> None:
    world = lesson(kit, opened=False)  # the lesson has started and the tutor has a move to make
    state = world.state()
    chosen = policy(state)
    assert chosen is not None
    fallback = fallback_for(state, chosen.move)
    assert fallback is not None
    command = CommitMove("m-fallback", state.epoch, state.last_now, chosen.move, fallback.text, fallback.verdict)
    result = world.committer.execute(world.scope, world.session_id, command)
    assert result.ok and not result.adopted
    stored = kit.store.read(world.scope, world.session_id)[-1].event
    assert isinstance(stored, MoveCommitted) and stored.text == fallback.text and stored.meta.realizer == "fallback"
