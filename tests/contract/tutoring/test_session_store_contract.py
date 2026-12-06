"""What every implementation of the tutoring storage ports must do, in memory and on PostgreSQL (specs/001-tutoring T046, T130;
contracts/ports.md; invariants A1, A2): the append-only log at the version the writer read, the command id that is applied once, the
published payload (`Type@v2`: the whole frozen plan in `SessionStarted`), the transaction that commits the events with the index row and
the outbox rows or not at all, and the scope that is the learner's alone. The PostgreSQL variant is skipped where PostgreSQL 16 is not
installed. Synthetic data only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import chain
from typing import Any

import pytest

from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.ports import StoreConflict
from socratic_ai_tutor.tutoring.application.stored import NewEvent
from socratic_ai_tutor.tutoring.domain import SessionClosed, SessionStarted
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.world import LEARNER_ID, SESSION_ID, TutoringWorld
from tests.fixtures.tutoring.stores import KINDS, Kit, open_kit
from tests.property.tutoring.factories import SAYS, validity_plan

OTHER = "learner-synthetic-2"
ME = LearnerScope(LearnerId(LEARNER_ID))
THEM = LearnerScope(LearnerId(OTHER))


@pytest.fixture(params=KINDS)
def kit(request: pytest.FixtureRequest) -> Any:
    yield from open_kit(request)


def events_of_a_lesson() -> list[NewEvent]:
    """The events of a lesson the real nodes played on the aggregate: started, the tutor's first words and question, a correct answer, its
    confirmation (one command that makes two events: the move and the resolution of the question), the summary and the close."""
    world = TutoringWorld(validity_plan())
    assert world.start().ok
    world.run()
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    return [NewEvent(item.event_id, item.event) for item in world.events()]


def commands(new: list[NewEvent]) -> list[list[NewEvent]]:
    """The events grouped by the command that made them, in order: a command is committed whole."""
    groups: list[list[NewEvent]] = []
    for item in new:
        if groups and groups[-1][0].event.cmd_id == item.event.cmd_id:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def commit(kit: Kit, scope: LearnerScope, new: list[NewEvent], expected: int, *, plan: str = "logic-1:1", status: str = "Active",
           session: str = SESSION_ID) -> None:
    with kit.store.begin(scope) as t:
        t.append(session, scope.learner_id, expected, new)
        t.set_index(session, scope.learner_id, status, new[-1].event.at, plan)
        t.add_outbox("tutoring.lifecycle", {"event_id": new[0].event_id, "session_id": session})


def test_the_lesson_the_tests_commit_is_a_whole_lesson_with_a_command_of_several_events():
    new = events_of_a_lesson()
    assert isinstance(new[0].event, SessionStarted) and isinstance(new[-1].event, SessionClosed)
    assert len({n.event.cmd_id for n in new}) < len(new), "a move that resolves a question makes two events of one command"


def test_what_was_committed_reads_back_as_the_events_that_were_appended(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    stored = kit.store.read(ME, SESSION_ID)
    assert [s.event for s in stored] == [n.event for n in new] and [s.version for s in stored] == list(range(1, len(new) + 1))
    assert [s.event_id for s in stored] == [n.event_id for n in new] and all(s.session_id == SESSION_ID for s in stored)
    assert kit.outbox() == [("tutoring.lifecycle", {"event_id": new[0].event_id, "session_id": SESSION_ID})]


def test_the_payloads_are_the_published_version_2_and_the_started_event_holds_the_whole_plan(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    assert set(kit.type_refs(SESSION_ID)) == {f"{type(n.event).__name__}@v2" for n in new}
    started = kit.store.read(ME, SESSION_ID)[0].event
    assert isinstance(started, SessionStarted) and started.plan == validity_plan()  # the claims, rubrics, terms and fallbacks come back whole
    assert started.plan.audience is validity_plan().audience and started.plan.sources == validity_plan().sources


def test_a_writer_that_lost_the_race_gets_a_conflict_and_writes_nothing(kit: Kit) -> None:
    grouped = commands(events_of_a_lesson())
    first, second, third = (list(chain.from_iterable(grouped[a:b])) for a, b in ((0, 2), (2, 3), (3, 4)))
    commit(kit, ME, first, 0)
    with pytest.raises(StoreConflict):
        commit(kit, ME, second, 1)  # it read the log at version 1: the log is at 2
    assert len(kit.store.read(ME, SESSION_ID)) == len(first) and len(kit.outbox()) == 1  # the loser's outbox row went with its events
    commit(kit, ME, second, len(first))
    commit(kit, ME, third, len(first) + len(second))
    assert [s.event for s in kit.store.read(ME, SESSION_ID)] == [n.event for n in first + second + third]


def test_a_command_id_is_applied_once_whatever_the_version_it_is_offered_at(kit: Kit) -> None:
    head = list(chain.from_iterable(commands(events_of_a_lesson())[:3]))
    commit(kit, ME, head, 0)
    again = [NewEvent("evt-again", head[-1].event)]  # the same command, at the next version
    with pytest.raises(StoreConflict):
        commit(kit, ME, again, len(head))
    assert len(kit.store.read(ME, SESSION_ID)) == len(head)


def test_events_of_one_command_share_its_id_and_are_stored_together(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new[:3], 0)
    several = next(group for group in commands(new[3:]) if len(group) > 1)
    commit(kit, ME, several, 3)  # two events that share the command id: the id is unique on the first only
    stored = kit.store.read(ME, SESSION_ID)
    assert [s.event.cmd_id for s in stored][-2] == [s.event.cmd_id for s in stored][-1] and len(stored) == 3 + len(several)


def test_an_event_id_is_stored_once_in_the_whole_store(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new[:2], 0)
    with pytest.raises(StoreConflict):  # the same event id under a session of its own: the id the store knows an event by is unique
        commit(kit, ME, [NewEvent(new[0].event_id, replace(new[2].event, cmd_id="m-other"))], 0, session="session-synthetic-2")
    assert kit.store.read(ME, "session-synthetic-2") == () and len(kit.outbox()) == 1


def test_nothing_follows_the_close_of_a_lesson(kit: Kit) -> None:
    new = events_of_a_lesson()
    assert isinstance(new[-1].event, SessionClosed)
    commit(kit, ME, new, 0, status="Completed")
    late = [NewEvent("evt-late", replace(new[1].event, cmd_id="m-late"))]  # an event of a command that was never stored
    with pytest.raises(StoreConflict):
        commit(kit, ME, late, len(new))
    assert len(kit.store.read(ME, SESSION_ID)) == len(new)


def test_a_rolled_back_transaction_leaves_no_event_no_index_row_and_no_outbox_row(kit: Kit) -> None:
    new = events_of_a_lesson()
    with kit.store.begin(ME) as t:
        t.append(SESSION_ID, LEARNER_ID, 0, new)
        t.set_index(SESSION_ID, LEARNER_ID, "Active", new[-1].event.at, "logic-1:1")
        t.add_outbox("tutoring.lifecycle", {"event_id": "evt-1"})
        t.rollback()
    later = datetime.now(UTC) + timedelta(days=36500)
    assert kit.store.read(ME, SESSION_ID) == () and kit.outbox() == [] and kit.index.with_status("Active", later) == ()
    with pytest.raises(RuntimeError), kit.store.begin(ME) as t:
        t.append(SESSION_ID, LEARNER_ID, 0, new)
        raise RuntimeError("the block failed")
    assert kit.store.read(ME, SESSION_ID) == () and kit.outbox() == []


def test_one_learners_lesson_is_invisible_to_another_and_cannot_be_written_for_them(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    assert kit.store.read(THEM, SESSION_ID) == ()  # another learner's scope finds no row (forced row-level security)
    with pytest.raises(PermissionError), kit.store.begin(THEM) as t:
        t.append(SESSION_ID, LEARNER_ID, 0, new)  # a row is written for the scope's learner only
    with pytest.raises(StoreConflict), kit.store.begin(THEM) as t:
        t.append(SESSION_ID, OTHER, 0, [NewEvent("evt-other", new[0].event)])  # nor under a session that is another learner's


def test_the_index_row_follows_the_lesson_and_the_jobs_find_it_across_learners(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new[:3], 0, plan="logic-1:1")
    mine = new[2].event.at
    later = mine + timedelta(minutes=5)
    [row] = kit.index.with_status("Active", later)
    assert (row.session_id, row.learner_id, row.status, row.plan_id, row.updated_at) == (SESSION_ID, LEARNER_ID, "Active", "logic-1:1", mine)
    assert kit.index.with_status("Active", mine) == ()  # not older than the time asked
    assert kit.index.with_status("Paused", later) == ()
    with kit.store.begin(ME) as t:
        t.set_index(SESSION_ID, LEARNER_ID, "Completed", later, "logic-1:1")  # the row follows the lesson: one row per session
    assert kit.index.with_status("Active", later) == ()
    [done] = kit.index.with_status("Completed", later + timedelta(seconds=1))
    assert (done.session_id, done.status, done.updated_at) == (SESSION_ID, "Completed", later)
    theirs_new = [NewEvent(f"other-{n}", item.event) for n, item in enumerate(events_of_a_lesson(), start=1)]  # event ids are unique store-wide
    commit(kit, THEM, theirs_new, 0, plan="logic-2:1", status="Paused", session="session-synthetic-2")  # another learner's lesson
    far = later + timedelta(days=36500)
    [theirs] = kit.index.with_status("Paused", far)  # a job that scans the sessions of every learner finds both
    assert (theirs.session_id, theirs.learner_id, theirs.plan_id) == ("session-synthetic-2", OTHER, "logic-2:1")
    assert [r.session_id for r in kit.index.with_status("Completed", far)] == [SESSION_ID]


def test_the_oldest_session_comes_first_in_the_index(kit: Kit) -> None:
    new = events_of_a_lesson()
    for number, session in enumerate(("session-synthetic-c", "session-synthetic-a", "session-synthetic-b")):
        with kit.store.begin(ME) as t:
            t.append(session, LEARNER_ID, 0, [NewEvent(f"evt-{session}", replace(new[0].event, cmd_id=f"cmd-{session}"))])
            t.set_index(session, LEARNER_ID, "Active", new[0].event.at + timedelta(seconds=(7, 3, 5)[number]), "logic-1:1")
    rows = kit.index.with_status("Active", new[0].event.at + timedelta(days=1))
    assert [r.session_id for r in rows] == ["session-synthetic-a", "session-synthetic-b", "session-synthetic-c"]
