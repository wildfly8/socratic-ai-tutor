"""The domain's share of TUT-P1, P2 and P3 through the event store (A1, A2): the rows hold what was committed, a second connection fences
the first, a session rebuilt in another process is the same session. The turn graph and the PostgreSQL repository are part B's."""

from __future__ import annotations

import hashlib
import json

import pytest

from socratic_ai_tutor.tutoring.contracts import decode_event, encode_event
from socratic_ai_tutor.tutoring.domain import Classification, CommitMove, MoveType, ResumeSession, policy, rehydrate, resume
from tests.integration.tutoring.store import MemoryEventStore
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import NEUTRAL, SESSION, Lesson, at, two_words_plan, verdict
from tests.property.tutoring.test_process_domain_parts import fallback_commit

C, M = Classification, MoveType


def played(store: MemoryEventStore) -> Lesson:
    L = Lesson(two_words_plan(), store=store, step_s=1).to_checks()
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.INCORRECT)
    L.say(M.HINT, "It is the opposite of excited.")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, calm!")
    return L


@pytest.mark.invariant("TUT-P1", "integration")
def test_every_stored_move_holds_a_text_and_a_verdict_bound_to_it() -> None:
    store = MemoryEventStore()
    played(store)
    moves = [json.loads(r.payload) for r in store.rows[SESSION] if r.type_ref == "MoveCommitted@v1"]
    assert len(moves) >= 10
    for payload in moves:
        assert payload["verdict"]["text_hash"] == hashlib.sha256(payload["text"].encode("utf-8")).hexdigest()
        assert payload["verdict"]["kind"] in ("Allow", "Preapproved")


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_move_whose_verdict_is_for_another_text_leaves_no_row() -> None:
    store = MemoryEventStore()
    L = played(store)
    rows = list(store.rows[SESSION])
    result = store.execute(SESSION, CommitMove("x1", 1, L.state.last_now, M.NARRATE, NEUTRAL, verdict("another text")))
    assert result.rejection is not None and store.rows[SESSION] == rows


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_device_switch_with_two_live_connections_fences_the_first() -> None:
    store = MemoryEventStore()
    L = played(store)
    first_epoch = L.state.epoch
    assert isinstance(L.resume(5, connection="tablet-b"), tuple) and L.state.epoch == first_epoch + 1
    stale = store.execute(SESSION, CommitMove("late", first_epoch, at(500), M.NARRATE, NEUTRAL, verdict(NEUTRAL)))
    assert stale.rejection is not None and stale.rejection.code == "stale_epoch"
    assert all(r.cmd_id != "late" for r in store.rows[SESSION])
    assert store.state(SESSION).epoch == first_epoch + 1


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_session_rebuilt_in_another_process_is_the_same_session_and_the_resume_is_idempotent() -> None:
    store = MemoryEventStore()
    L = played(store)
    L.pause()
    again = MemoryEventStore(rows={SESSION: list(store.rows[SESSION])})  # a new process reads the rows
    assert again.state(SESSION) == L.state and resume(again.state(SESSION)) == resume(L.state)
    command = ResumeSession("resume-conn-b", L.state.epoch + 1, at(900), "conn-b", 100)
    one, two = again.execute(SESSION, command), again.execute(SESSION, command)
    assert not one.adopted and two.adopted and two.events == one.events
    assert o.allowed_ref(again.state(SESSION)) == {M.RE_ENGAGE} and len(again.rows[SESSION]) == len(store.rows[SESSION]) + 1


@pytest.mark.invariant("TUT-P3", "integration")
def test_the_fallback_commits_through_the_store_and_leaves_a_row_that_says_so() -> None:
    store = MemoryEventStore()
    L = played(store)
    move = policy(L.state).move
    result = store.execute(SESSION, fallback_commit(L.state, move, "fb-1"))
    assert result.rejection is None and result.events[0].meta.realizer == "fallback"
    row = json.loads(store.rows[SESSION][-len(result.events)].payload)
    assert row["realizer"] == "fallback" and row["attempts"] == 1 and decode_event("MoveCommitted@v1", "fb-1", at(1), row)
    assert encode_event(result.events[0]).payload == row and rehydrate(store.load(SESSION)) == store.state(SESSION)
