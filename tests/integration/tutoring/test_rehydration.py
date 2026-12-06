"""IT-TUT-RH: the rehydration round trip through the repository, and what the proofs assume of it (specs/001-tutoring invariants.md,
"Shared evidence", assumptions A1 and A2), on the in-memory reference and on PostgreSQL: random traces of valid and invalid commands go through
the real `SessionCommitter` over the store, and after every command the rehydrated state satisfies every aggregate invariant's J, its resume
context is the reference fold's and the rows run 1..n without a gap. The PostgreSQL variant is skipped where PostgreSQL 16 is not installed.
Synthetic data only."""

from __future__ import annotations

import itertools
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.contracts.fakes import FakeCurriculum, synthetic_inquiry
from socratic_ai_tutor.shared.ids import LearnerId, SequentialIds
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.assembler import LessonAssembler
from socratic_ai_tutor.tutoring.application.committer import SessionCommitter
from socratic_ai_tutor.tutoring.contracts import TOPIC_EVIDENCE
from socratic_ai_tutor.tutoring.domain import QuestionResolved, SessionClosed, rehydrate, resume
from socratic_ai_tutor.tutoring.domain.plan import problems
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeFallbackVerdicts, FakeHeldOut, FakeProgress
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.fixtures.tutoring.stores import KINDS, Kit, PermissiveGate, open_kit
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import LEARNER, SAYS, SESSION, start_command, validity_plan
from tests.property.tutoring.machine import J
from tests.property.tutoring.strategies import JState, commands, plans

SCOPE = LearnerScope(LearnerId(LEARNER))
COUNTER = itertools.count(1)


@pytest.fixture(params=KINDS)
def kit(request: pytest.FixtureRequest) -> Any:
    yield from open_kit(request)


def committer(kit: Kit, **options: Any) -> SessionCommitter:
    return SessionCommitter(kit.store, PermissiveGate(), kit.escalations, SequentialIds(f"evt{next(COUNTER)}"), **options)


def log_of(kit: Kit, session: str) -> tuple[Any, ...]:
    return tuple(item.event for item in kit.store.read(SCOPE, session))


@pytest.mark.invariant("TUT-I1", "integration")
@pytest.mark.invariant("TUT-I2", "integration")
@pytest.mark.invariant("TUT-I3", "integration")
@pytest.mark.invariant("TUT-I4", "integration")
@pytest.mark.invariant("TUT-I5", "integration")
@pytest.mark.invariant("TUT-I6", "integration")
@pytest.mark.invariant("TUT-I7", "integration")
@pytest.mark.invariant("TUT-I8", "integration")
@pytest.mark.invariant("TUT-I9", "integration")
@pytest.mark.invariant("TUT-I10", "integration")
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(plans(), st.data())
def test_random_traces_committed_through_the_store_rehydrate_to_a_state_that_satisfies_every_j(kit, plan, data) -> None:
    tutor = committer(kit)
    session = f"{SESSION}-{next(COUNTER)}"  # a stream of its own for every example
    assert tutor.execute(SCOPE, session, replace(start_command(plan), session_id=session)).rejection is None
    for number in range(20):
        log = log_of(kit, session)
        tutor.execute(SCOPE, session, data.draw(commands(JState(rehydrate(log), log), fresh=f"t{number}-")))
        after = log_of(kit, session)
        state = rehydrate(after)
        for invariant_id, j in J.items():
            assert j(state, after), invariant_id
        assert resume(state) == resume(o.ref_fold(after))
        assert [item.version for item in kit.store.read(SCOPE, session)] == list(range(1, len(after) + 1))  # 1..n, gapless


@pytest.mark.invariant("TUT-I2", "integration")
def test_two_writers_of_one_command_leave_one_row_and_the_second_reads_the_stored_events(kit: Kit) -> None:
    """A2: the rival commits the same command between our read and our write; the store refuses our second insert of the id, we decide again
    on fresh state, find the command applied and read the events stored under it."""
    world = TutoringWorld(validity_plan(), store=kit.store, gate=PermissiveGate(), escalations=kit.escalations)
    assert world.start().ok
    rival = committer(kit)
    ours = committer(kit, interleave=lambda: rival.execute(world.scope, world.session_id, _frame(world, "Hello from the rival.")))
    result = ours.execute(world.scope, world.session_id, _frame(world, "Hello from the loser."))
    assert result.ok and result.adopted
    assert [e.cmd_id for e in log_of(kit, world.session_id)].count("m-frame") == 1
    assert result.events[0].event.text == "Hello from the rival."  # the first writer's words stand


def _frame(world: TutoringWorld, text: str) -> Any:
    from socratic_ai_tutor.tutoring.domain import CommitMove, MoveType
    from tests.property.tutoring.factories import SPOKEN, verdict

    return CommitMove("m-frame", 1, world.clock.now(), MoveType.FRAME, text, verdict(text), frozenset(), SPOKEN)


@pytest.mark.invariant("TUT-I2", "integration")
def test_an_optimistic_conflict_is_retried_on_fresh_state(kit: Kit) -> None:
    """A1: a different command for the same turn loses the race; it is decided again on the state the rival left, and rejected by it."""
    world = TutoringWorld(validity_plan(), store=kit.store, gate=PermissiveGate(), escalations=kit.escalations)
    assert world.start().ok
    rival = committer(kit)
    ours = committer(kit, interleave=lambda: rival.execute(world.scope, world.session_id, _frame(world, "First words.")))
    result = ours.execute(world.scope, world.session_id, replace(_frame(world, "Other words."), cmd_id="m-other"))
    assert result.rejection is not None
    assert [type(e).__name__ for e in log_of(kit, world.session_id)] == ["SessionStarted", "MoveCommitted"]


@pytest.mark.invariant("TUT-I1", "integration")
def test_the_repository_refuses_an_append_after_the_close_and_the_aggregate_refuses_a_command(kit: Kit) -> None:
    world = TutoringWorld(validity_plan(), store=kit.store, gate=PermissiveGate(), escalations=kit.escalations)
    assert world.start().ok
    world.run(ScriptedLearner())
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert isinstance(log_of(kit, world.session_id)[-1], SessionClosed)
    late = kit.store.read(world.scope, world.session_id)[1]
    from socratic_ai_tutor.tutoring.application.ports import StoreConflict
    from socratic_ai_tutor.tutoring.application.stored import NewEvent

    with pytest.raises(StoreConflict), kit.store.begin(world.scope) as t:
        t.append(world.session_id, world.learner_id, len(log_of(kit, world.session_id)), [NewEvent("evt-late", replace(late.event, cmd_id="m-late"))])


@pytest.mark.invariant("TUT-I7", "integration")
def test_the_outbox_rows_carry_exactly_the_resolutions_of_the_log_with_their_evidence(kit: Kit) -> None:
    world = TutoringWorld(validity_plan(), store=kit.store, gate=PermissiveGate(), escalations=kit.escalations)
    assert world.start().ok
    world.run(ScriptedLearner())
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    resolved = [e for e in log_of(kit, world.session_id) if isinstance(e, QuestionResolved)]
    rows = [payload for topic, payload in kit.outbox() if topic == TOPIC_EVIDENCE]
    assert len(resolved) == len(rows) == 1
    stored = next(i for i in kit.store.read(world.scope, world.session_id) if isinstance(i.event, QuestionResolved))
    assert rows[0]["event_id"] == stored.event_id and rows[0]["session_id"] == world.session_id and rows[0]["learner_id"] == world.learner_id
    assert rows[0]["payload"]  # the evidence the progress context reads


@pytest.mark.invariant("TUT-I6", "integration")
def test_the_plans_of_every_published_seed_inquiry_are_well_formed_when_read_back_from_the_store(kit: Kit) -> None:
    """WF1 to WF5 hold for the plan the assembler builds from each synthetic inquiry, after the plan went through the store (the
    fallbacks pass the leak guard of the step they belong to: TUT-I6, TUT-P3 S-P3.2)."""
    import asyncio

    inquiries = [synthetic_inquiry("logic-1", claims=1), synthetic_inquiry("logic-2", claims=3), synthetic_inquiry("fallacies-1", claims=3)]
    for n, inquiry in enumerate(inquiries):
        curriculum = FakeCurriculum([inquiry], courses={"c": [inquiry.ref.inquiry_id]})
        world = TutoringWorld(validity_plan(), session_id=f"session-seed-{n}", store=kit.store, gate=PermissiveGate(),
                              escalations=kit.escalations, event_prefix=f"seed{n}")
        assembler = LessonAssembler(curriculum, FakeProgress(world.clock), FakeHeldOut(), FakeFallbackVerdicts())
        gathered = asyncio.run(assembler.gather(world.scope, "c"))
        built = assembler.build(gathered, world.scope, audience=_adult(), jurisdiction="US")  # type: ignore[arg-type]
        assert not hasattr(built, "reason"), built
        plan = built.plan  # type: ignore[union-attr]
        world.plan = plan
        assert world.start().ok
        stored = rehydrate(log_of(kit, world.session_id))
        assert stored is not None and stored.plan == plan and problems(stored.plan) == ()


def _adult() -> Any:
    from socratic_ai_tutor.tutoring.domain import Audience

    return Audience.ADULT
