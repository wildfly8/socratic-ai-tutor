"""IT-TUT-RH: the rehydration round trip (specs/001-tutoring invariants.md, "Shared evidence"), and what the proofs assume of the
repository (A1, A2), against an in-memory event store that obeys them (`store.py`; the PostgreSQL repository is part B).

Random traces are committed through the store, every event as JSON rows through the published codec; the session is rehydrated from the
rows and every J is checked on the rehydrated state, together with `resume(rehydrate(store)) = resume(state)`."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.tutoring.contracts import TOPIC_EVIDENCE, TOPIC_SAFETY, encode_event, topic_of
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Grade,
    MoveType,
    OutcomeKind,
    PauseReason,
    PauseSession,
    PlanParams,
    RecordResponse,
    ResponseMeta,
    Status,
    decide,
    next_step,
    rehydrate,
    resume,
)
from socratic_ai_tutor.tutoring.domain.resume import NextKind
from tests.integration.tutoring.store import MemoryEventStore, Row, VersionConflict
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import SESSION, Lesson, at, brave_plan, start_command, two_words_plan, verdict
from tests.property.tutoring.machine import J
from tests.property.tutoring.strategies import JState, commands, plans

C, M = Classification, MoveType


def started_store(plan=None) -> MemoryEventStore:
    store = MemoryEventStore()
    assert not store.execute(SESSION, start_command(plan)).rejection
    return store


def check_all_j(store: MemoryEventStore) -> None:
    log = store.load(SESSION)
    state = rehydrate(log)
    for invariant_id, j in J.items():
        assert j(state, log), invariant_id
    assert resume(state) == resume(o.ref_fold(log))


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
@settings(max_examples=40, deadline=None)
@given(plans(), st.data())
def test_random_traces_committed_through_the_store_rehydrate_to_a_state_that_satisfies_every_j(plan, data) -> None:
    store = started_store(plan)
    for number in range(30):
        state = store.state(SESSION)
        js = JState(state, tuple(store.load(SESSION)))
        command = data.draw(commands(js, fresh=f"t{number}-"))
        result = store.execute(SESSION, command)
        assert result.rejection is None or isinstance(result.events, tuple)
        check_all_j(store)
        assert [r.version for r in store.rows[SESSION]] == list(range(1, len(store.rows[SESSION]) + 1))  # 1..n, gapless


# --- A2: the command id is unique per session --------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I2", "integration")
def test_two_commits_of_one_id_leave_one_row_and_the_second_caller_reads_the_stored_events() -> None:
    store = started_store()
    story = CommitMove("c1", 1, at(2), M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch."))
    one = store.execute(SESSION, story)
    other = CommitMove("c1", 1, at(9), M.NARRATE, "A different line that is not the first writer's.", verdict("A different line that is not the first writer's."))
    two = store.execute(SESSION, other)
    assert not one.adopted and two.adopted and two.events == one.events and len(store.rows[SESSION]) == 2
    assert two.events[0].text == "A little bird sat on a tall branch."


@pytest.mark.invariant("TUT-I2", "integration")
def test_an_optimistic_concurrency_conflict_is_retried_on_fresh_state() -> None:
    store = started_store()
    narrate = CommitMove("c1", 1, at(2), M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch."))
    store.execute(SESSION, narrate)
    ask = CommitMove("c2", 1, at(3), M.ASK, "What do we call someone who tries when scared?", verdict("What do we call someone who tries when scared?"))
    store.execute(SESSION, ask)
    answer = RecordResponse("c3", 1, at(4), "c2", RedactedText("Brave?"), C.CORRECT, Grade.CONFIDENT)
    late = RecordResponse("c3b", 1, at(5), "c2", RedactedText("Happy?"), C.INCORRECT)

    def a_concurrent_writer_gets_in() -> None:
        assert store.execute(SESSION, answer).rejection is None

    result = store.execute(SESSION, late, between=a_concurrent_writer_gets_in)
    assert result.rejection is not None and result.rejection.code == "not_awaiting"  # decided again, on the state the other writer left
    assert [r.cmd_id for r in store.rows[SESSION]].count("c3") == 1 and "c3b" not in {r.cmd_id for r in store.rows[SESSION]}
    check_all_j(store)


@pytest.mark.invariant("TUT-I2", "integration")
def test_a_concurrent_commit_of_the_same_id_is_found_applied_on_the_retry() -> None:
    store = started_store()
    story = CommitMove("c1", 1, at(2), M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch."))
    result = store.execute(SESSION, story, between=lambda: store.execute(SESSION, story))
    assert result.adopted and len(store.rows[SESSION]) == 2


@pytest.mark.invariant("TUT-I2", "integration")
def test_the_store_refuses_a_stale_version_and_a_stored_id() -> None:
    store = started_store()
    log = store.load(SESSION)
    story = CommitMove("c1", 1, at(2), M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch."))
    events = decide(rehydrate(log), story)
    store.append(SESSION, 1, events)
    with pytest.raises(VersionConflict):
        store.append(SESSION, 1, events)  # the stream has moved
    with pytest.raises(VersionConflict):
        store.append(SESSION, 2, events)  # the id is stored


# --- A1: append-only, nothing after the close; the gate's transaction -----------------------------------------------------------


@pytest.mark.invariant("TUT-I1", "integration")
def test_the_repository_refuses_an_append_after_the_session_closed() -> None:
    store = started_store()
    done = store.execute(SESSION, EndSession("c1", 1, at(2), EndReason.GUARDIAN_STOPPED))
    assert done.rejection is None and store.state(SESSION).status is Status.ENDED
    rows = list(store.rows[SESSION])
    again = store.execute(SESSION, PauseSession("c2", 1, at(3), PauseReason.NO_RESPONSE))
    assert again.rejection is not None and again.rejection.code == "terminal" and store.rows[SESSION] == rows  # decide refuses first
    events = decide(rehydrate(store.load(SESSION)[:-1]), PauseSession("c2", 1, at(3), PauseReason.NO_RESPONSE))  # as if it had been open
    with pytest.raises(VersionConflict):
        store.append(SESSION, len(rows), events)  # and the store would refuse it too


@pytest.mark.invariant("TUT-I10", "integration")
def test_the_unsafe_response_and_the_gates_safety_block_are_one_transaction() -> None:
    """FAM-D3, SAF-P1: a hook inside the appending call stands for `ChildGatePort.set_safety_block`; if it fails nothing is written."""
    store, blocks = MemoryEventStore(), []
    store.execute(SESSION, start_command())
    for command in (CommitMove("c1", 1, at(1), M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch.")),
                    CommitMove("c2", 1, at(2), M.ASK, "What do we call someone who tries when scared?", verdict("What do we call someone who tries when scared?"))):
        store.execute(SESSION, command)

    def set_the_block(events) -> None:
        if any(topic_of(e) == TOPIC_SAFETY for e in events):
            blocks.append("blocked")

    def the_gate_is_away(events) -> None:
        raise RuntimeError("the gate is away")

    unsafe = RecordResponse("c3", 1, at(3), "c2", RedactedText("[redacted]"), C.UNSAFE, None, ResponseMeta(input_verdict_ref="verdict-in-1", category="distress"))
    rows = list(store.rows[SESSION])
    with pytest.raises(RuntimeError):
        store.execute(SESSION, unsafe, hook=the_gate_is_away)
    assert store.rows[SESSION] == rows and blocks == []  # neither the row nor the block
    result = store.execute(SESSION, unsafe, hook=set_the_block)
    assert result.rejection is None and blocks == ["blocked"] and len(store.rows[SESSION]) == len(rows) + 1
    state = store.state(SESSION)
    assert state.safety_hold and next_step(state).kind is NextKind.SAFE_RESPONSE


# --- the evidence leaves in the transaction that commits it ---------------------------------------------------------------------


@pytest.mark.invariant("TUT-I7", "integration")
def test_the_outbox_rows_are_exactly_the_evidence_of_the_log_with_their_grades() -> None:
    store = MemoryEventStore()
    L = Lesson(two_words_plan(), store=store, step_s=1).to_checks()
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.CORRECT, Grade.DOUBTFUL)
    L.say(M.CONFIRM, "Yes, calm!")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.STOP_REQUEST)
    L.say(M.WRAP_UP, "Goodbye!")
    log = store.load(SESSION)
    outbox = [(r.cmd_id, json.loads(r.payload)) for r in store.rows[SESSION] if topic_of(log[r.version - 1]) == TOPIC_EVIDENCE]
    evidence = [e for e in log if type(e).__name__ == "QuestionResolved" and e.outcome is not OutcomeKind.UNFINISHED]
    assert [(e.cmd_id, encode_event(e).payload) for e in evidence] == outbox and len(outbox) == 3
    assert [p["grade"] for _, p in outbox] == ["Confident", "Confident", "Doubtful"]  # the grade of each confirmed answer
    assert [type(e).__name__ for e in log].count("QuestionResolved") == 4  # the unfinished question of the last check stays home
    assert topic_of(next(e for e in log if type(e).__name__ == "QuestionResolved" and e.outcome is OutcomeKind.UNFINISHED)) is None


@pytest.mark.invariant("TUT-I7", "integration")
def test_stored_streams_written_before_the_grade_existed_are_read_with_the_conservative_grade() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.CORRECT, Grade.CONFIDENT)
    L.say(M.CONFIRM, "Yes, brave!")
    store = MemoryEventStore()
    for number, event in enumerate(L.log, start=1):
        enc = encode_event(event)
        payload = {k: v for k, v in enc.payload.items() if k != "grade"}  # a v1 row of the first design
        store.rows.setdefault(SESSION, []).append(Row(SESSION, number, enc.cmd_id, enc.type_ref, enc.at, json.dumps(payload)))
    state = store.state(SESSION)
    assert state.learned == frozenset() and state.last_response.grade is Grade.DOUBTFUL
    assert [r.grade for r in state.resolutions] == [Grade.DOUBTFUL]
    log = store.load(SESSION)
    assert o.j7(state, log) and o.j5(state, log) and o.j1(state, log)


# --- a budget timer, with a fake clock ----------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I9", "integration")
def test_a_budget_timer_with_a_fake_clock_ends_the_lesson_and_no_teaching_move_follows() -> None:
    """The turn graph's timer is part B's; the aggregate's side of it: each tick the application asks `next_step` and commits it."""
    store = started_store(brave_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=10)))
    clock, moves = at(0), []
    for tick in range(20):
        clock += timedelta(seconds=20)
        state = store.state(SESSION)
        if state.status.terminal:
            break
        step = next_step(state)
        if step.kind is NextKind.WRAP_UP:
            result = store.execute(SESSION, CommitMove(f"w{tick}", 1, clock, M.WRAP_UP, "That is all for today.", verdict("That is all for today.")))
            moves.append(result.events[0].move)
        elif step.kind is NextKind.PRESENT and step.move is M.NARRATE:
            result = store.execute(SESSION, CommitMove(f"n{tick}", 1, clock, M.NARRATE, "A little bird sat on a tall branch.", verdict("A little bird sat on a tall branch.")))
            moves.append(result.events[0].move)
        elif step.kind is NextKind.PRESENT:  # ask the question, then the child is silent each tick
            result = store.execute(SESSION, CommitMove(f"a{tick}", 1, clock, M.ASK, "What do we call someone who tries when scared?", verdict("What do we call someone who tries when scared?")))
            moves.append(result.events[0].move)
        else:
            store.execute(SESSION, RecordResponse(f"r{tick}", 1, clock, state.last_prompt.pid, None, C.SILENCE))
            react = next_step(store.state(SESSION))
            if react.move is not None and react.move is not M.WRAP_UP:
                text = "Let us try once more."
                store.execute(SESSION, CommitMove(f"m{tick}", 1, clock, react.move, text, verdict(text)))
                moves.append(react.move)
    final = store.state(SESSION)
    assert (final.status, final.end_reason) == (Status.ENDED, EndReason.TIME_BUDGET) and moves[-1] is M.WRAP_UP
    teaching_after = [e for e in store.load(SESSION)[-3:] if type(e).__name__ == "MoveCommitted" and e.move is not M.WRAP_UP]
    assert teaching_after == [] and final.active >= timedelta(seconds=90)
