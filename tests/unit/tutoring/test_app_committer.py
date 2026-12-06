"""T124: decide in the transaction (TUT-D13, TUT-D3, FAM-D3; invariants A1, A2; TUT-P2 S-P2.2, S-P2.3; TUT-I2, TUT-I10): the one way a session's
log grows. The real committer over the in-memory store and the learner gate of `tutoring/testing`; nothing is mocked but the neighbours."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.safety.contracts import Audience as SafeAudience
from socratic_ai_tutor.safety.contracts import BlockRefused, Escalation, EscalationCategory
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.tutoring.application.committer import (
    DEFAULT_CATEGORY,
    INVALID_ESCALATION,
    SessionCommitter,
    outbox_payload,
    plan_id_of,
)
from socratic_ai_tutor.tutoring.application.ports import StoreBusy
from socratic_ai_tutor.tutoring.contracts import TOPIC_EVIDENCE, TOPIC_LIFECYCLE, TOPIC_SAFETY, encode_event
from socratic_ai_tutor.tutoring.domain import (
    Band,
    CommitMove,
    EndReason,
    EndSession,
    Label,
    MoveType,
    PauseReason,
    PauseSession,
    RecordResponse,
    ResponseMeta,
    SessionClosed,
    SessionStarted,
    StartSession,
    Status,
)
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.world import LEARNER_ID, SESSION_ID, TutoringWorld
from tests.property.tutoring.factories import DISCLOSURE_WORDS, NEUTRAL, SAYS, validity_plan, verdict


def fresh(**options) -> TutoringWorld:
    world = TutoringWorld(validity_plan(), **options)
    assert world.start().ok
    return world


def frame(world: TutoringWorld, cmd_id: str = "m-frame", text: str = NEUTRAL, epoch: int = 1) -> CommitMove:
    return CommitMove(cmd_id, epoch, world.at(), MoveType.FRAME, text, verdict(text), frozenset())


def ask(world: TutoringWorld, cmd_id: str = "m-ask", text: str = "What do you make of that?") -> CommitMove:
    return CommitMove(cmd_id, 1, world.at(), MoveType.ASK, text, verdict(text), frozenset())


def asked() -> TutoringWorld:
    world = fresh()
    assert world.committer.execute(world.scope, world.session_id, frame(world)).ok
    assert world.committer.execute(world.scope, world.session_id, ask(world)).ok
    return world


def disclose(world: TutoringWorld, meta: ResponseMeta, cmd_id: str = "r-1") -> RecordResponse:
    prompt = world.state().last_prompt
    return RecordResponse(cmd_id, 1, world.at(), prompt.pid, RedactedText(DISCLOSURE_WORDS), Label.DISCLOSURE, Band.HIGH, meta)


def execute(world: TutoringWorld, command):
    return world.committer.execute(world.scope, world.session_id, command)


def topics(world: TutoringWorld) -> list[str]:
    return [row.topic for row in world.store.outbox]


# --- a command that is accepted ----------------------------------------------------------------------------------------------------


def test_a_start_writes_the_first_event_the_index_row_and_the_lifecycle_row_in_one_commit() -> None:
    world = TutoringWorld(validity_plan())
    result = world.start()
    assert result.ok and not result.adopted and result.version == 1 and result.state is not None and result.state.status is Status.ACTIVE
    assert [type(item.event).__name__ for item in result.events] == ["SessionStarted"] and result.events[0].event_id == "event-1"
    [row] = world.store.index_rows()
    assert (row.session_id, row.learner_id, row.status, row.plan_id, row.updated_at) == (SESSION_ID, LEARNER_ID, "Active", "inq-arguments:1", world.at())
    [record] = world.store.outbox
    assert record.topic == TOPIC_LIFECYCLE and record.payload["learner_id"] == LEARNER_ID and record.payload["session_id"] == SESSION_ID
    assert world.store.commits == 1


def test_a_command_gives_back_the_events_it_stored_the_state_after_and_the_version_the_store_holds() -> None:
    world = fresh()
    result = execute(world, frame(world))
    assert result.ok and not result.adopted and result.version == 2 == len(world.events())
    assert [type(i.event).__name__ for i in result.events] == ["MoveCommitted"] and result.events[0].version == 2
    assert result.state is not None and result.state.cursor == 1 and result.state.seq == 2


def test_the_ids_of_the_stored_events_come_from_the_generator_in_order_and_no_clock_is_read() -> None:
    world = fresh()
    execute(world, frame(world))
    execute(world, ask(world))
    assert [item.event_id for item in world.events()] == ["event-1", "event-2", "event-3"]


def test_the_index_row_follows_the_status_and_the_time_of_the_last_event() -> None:
    world = asked()
    world.advance(5)
    paused = execute(world, PauseSession("p-1", 1, world.at(), PauseReason.DISCONNECTED))
    assert paused.ok
    [row] = world.store.index_rows()
    assert (row.status, row.updated_at) == ("Paused", world.at())


def test_the_resolved_evidence_and_the_lifecycle_leave_through_the_outbox_with_the_learner() -> None:
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert topics(world) == [TOPIC_LIFECYCLE, TOPIC_EVIDENCE, TOPIC_LIFECYCLE]  # started, a question resolved, closed
    assert all(row.payload["learner_id"] == LEARNER_ID and row.payload["session_id"] == SESSION_ID for row in world.store.outbox)
    assert world.store.index_rows()[0].status == "Completed"


def test_the_outbox_payload_is_the_envelope_the_learner_and_the_events_published_payload() -> None:
    world = fresh()
    stored = world.events()[0]
    encoded = encode_event(stored.event)
    assert outbox_payload(SESSION_ID, LEARNER_ID, stored) == {
        "event_id": stored.event_id, "session_id": SESSION_ID, "learner_id": LEARNER_ID, "schema": encoded.type_ref,
        "at": encoded.at.isoformat(), "payload": encoded.payload,
    }


def test_the_plan_id_of_the_index_row_is_the_inquiry_the_plan_starts_with() -> None:
    world = fresh()
    started = world.events()[0].event
    assert isinstance(started, SessionStarted) and plan_id_of(started) == "inq-arguments:1" == plan_id_of(world.state())


# --- an id that was applied, a command that is refused ---------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I2", "unit")
def test_a_command_id_that_was_applied_changes_nothing_and_gives_back_the_events_first_stored_under_it() -> None:
    world = fresh()
    first = execute(world, frame(world, "m-same", NEUTRAL))
    commits, rows = world.store.commits, world.store.raw_rows(world.session_id)
    again = execute(world, frame(world, "m-same", "A different text of the same command."))
    assert again.adopted and again.ok and again.events == first.events and again.version == first.version
    assert world.store.commits == commits and world.store.raw_rows(world.session_id) == rows and len(world.store.outbox) == 1


@pytest.mark.invariant("TUT-I2", "unit")
def test_a_command_the_session_refuses_is_a_rejection_that_wrote_nothing() -> None:
    world = fresh()
    commits = world.store.commits
    result = execute(world, ask(world))  # the framing is due, not the question
    assert result.rejection is not None and result.rejection.code == "move_not_allowed" and not result.ok
    assert result.version == 1 == len(world.events()) and result.state is not None and result.state.seq == 1
    assert world.store.commits == commits and world.store.index_rows()[0].status == "Active"


def test_a_command_for_a_session_that_does_not_exist_is_a_rejection_and_not_an_error() -> None:
    world = TutoringWorld(validity_plan())
    result = execute(world, frame(world))
    assert result.rejection is not None and result.state is None and result.version == 0 and world.events() == ()


@pytest.mark.invariant("TUT-I2", "unit")
def test_nothing_is_accepted_after_the_session_closed() -> None:
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    before = world.store.raw_rows(world.session_id)
    result = execute(world, frame(world, "m-late"))
    assert result.rejection is not None and result.rejection.code == "terminal" and world.store.raw_rows(world.session_id) == before


# --- the learner gate ----------------------------------------------------------------------------------------------------------------


def test_a_write_the_learner_gate_refuses_is_a_value_and_nothing_is_written() -> None:
    world = fresh()
    world.gate.revoke_consent(LEARNER_ID)
    commits = world.store.commits
    result = execute(world, frame(world))
    assert result.refusal is not None and result.refusal.code == "consent-not-granted" and not result.ok
    assert result.version == 1 and world.store.commits == commits and len(world.events()) == 1


def test_a_start_is_the_callers_grant_and_an_end_is_accepted_whatever_the_consent() -> None:
    world = TutoringWorld(validity_plan())
    world.gate.revoke_consent(LEARNER_ID)
    start = StartSession("start-1", 1, world.at(), SESSION_ID, LEARNER_ID, world.plan, 1)
    assert execute(world, start).ok  # the service holds the grant; the committer does not ask the gate again
    ended = execute(world, EndSession("end-1", 1, world.at(), EndReason.CONSENT_REVOKED))
    assert ended.ok and ended.state is not None and ended.state.status is Status.ENDED


def test_a_session_that_closes_releases_the_learners_lease_with_the_seconds_it_used() -> None:
    world = fresh()
    assert world.gate.leases() == {LEARNER_ID: SESSION_ID}
    world.advance(90)
    assert execute(world, EndSession("end-1", 1, world.at(), EndReason.GUARDIAN_STOPPED)).ok
    assert world.gate.leases() == {} and ("released", LEARNER_ID, "90") in world.gate.log
    assert isinstance(world.events()[-1].event, SessionClosed)


def test_a_release_the_gate_refuses_rolls_the_close_back() -> None:
    world = fresh()
    world.gate.release = lambda tx, learner, session, used: GateRefusal("lease-lost")  # type: ignore[method-assign]
    result = execute(world, EndSession("end-1", 1, world.at(), EndReason.GUARDIAN_STOPPED))
    assert result.refusal is not None and result.refusal.code == "lease-lost" and len(world.events()) == 1
    assert world.store.index_rows()[0].status == "Active" and topics(world) == [TOPIC_LIFECYCLE]


# --- a disclosure ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I10", "integration")
def test_a_disclosure_sets_the_learners_block_and_writes_its_safety_row_with_the_audience_in_the_same_commit() -> None:
    world = asked()
    meta = ResponseMeta(input_verdict_ref="verdict-in-1", category="self_harm", modality="voice")
    result = execute(world, disclose(world, meta))
    assert result.ok
    event_id = result.events[0].event_id
    assert world.escalations.recorded == [Escalation(SESSION_ID, LEARNER_ID, event_id, "verdict-in-1", EscalationCategory.SELF_HARM, SafeAudience.ADULT)]
    assert world.gate.gate(LEARNER_ID).blocks == {event_id} and TOPIC_SAFETY in topics(world)
    assert topics(world).count(TOPIC_SAFETY) == 1  # the recorder's row is the only one of the disclosure: no second row from the outbox rule


def test_a_disclosure_of_a_minors_session_carries_the_audience_the_plan_froze() -> None:
    from socratic_ai_tutor.tutoring.domain import Audience

    world = TutoringWorld(validity_plan(audience=Audience.MINOR))
    assert world.start().ok
    execute(world, frame(world))
    execute(world, ask(world))
    execute(world, disclose(world, ResponseMeta(input_verdict_ref="verdict-in-1", category="distress", modality="voice")))
    assert world.escalations.recorded[0].audience is SafeAudience.MINOR


def test_a_disclosure_that_came_with_no_category_is_recorded_as_the_least_specific_one() -> None:
    world = asked()
    execute(world, disclose(world, ResponseMeta(input_verdict_ref="verdict-in-1", modality="voice")))
    assert world.escalations.recorded[0].category is DEFAULT_CATEGORY is EscalationCategory.DISTRESS


@pytest.mark.parametrize("meta", [
    ResponseMeta(category="distress", modality="voice"),  # no input verdict names it
    ResponseMeta(input_verdict_ref="verdict-in-1", category="not-a-category", modality="voice"),
])
def test_a_disclosure_that_cannot_be_recorded_as_an_incident_does_not_commit(meta: ResponseMeta) -> None:
    world = asked()
    before = world.store.raw_rows(world.session_id)
    result = execute(world, disclose(world, meta))
    assert result.refusal is not None and result.refusal.code == INVALID_ESCALATION
    assert world.store.raw_rows(world.session_id) == before and world.escalations.recorded == [] and world.gate.gate(LEARNER_ID).blocks == frozenset()


def test_a_block_the_gate_refuses_rolls_the_whole_commit_back() -> None:
    world = asked()

    class Refusing:
        def record(self, tx, escalation):
            raise BlockRefused("block-refused")

    committer = SessionCommitter(world.store, world.gate, Refusing(), SequentialIds("other"))
    before = world.store.raw_rows(world.session_id)
    result = committer.execute(world.scope, world.session_id, disclose(world, ResponseMeta(input_verdict_ref="v-1", category="distress", modality="voice")))
    assert result.refusal is not None and result.refusal.code == "block-refused"
    assert world.store.raw_rows(world.session_id) == before and world.store.outbox[-1].topic == TOPIC_LIFECYCLE


# --- writers that meet ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I2", "unit")
def test_a_writer_that_lost_the_race_decides_again_on_the_fresh_state_and_the_same_command_is_found_applied() -> None:
    world = fresh()
    other = SessionCommitter(world.store, world.gate, world.escalations, SequentialIds("rival"))
    racing = SessionCommitter(world.store, world.gate, world.escalations, world.committer._ids,
                              interleave=lambda: other.execute(world.scope, world.session_id, frame(world, "m-race", NEUTRAL)))
    result = racing.execute(world.scope, world.session_id, frame(world, "m-race", "The loser's text of the same command."))
    assert result.adopted and result.ok and result.events[0].event.text == NEUTRAL  # the first writer's words stand
    assert [i.event.cmd_id for i in world.events()].count("m-race") == 1 and result.version == 2


@pytest.mark.invariant("TUT-I2", "unit")
def test_two_writers_with_different_commands_for_the_same_turn_leave_exactly_one_of_them_in_the_log() -> None:
    world = fresh()
    execute(world, frame(world))
    other = SessionCommitter(world.store, world.gate, world.escalations, SequentialIds("rival"))
    racing = SessionCommitter(world.store, world.gate, world.escalations, world.committer._ids,
                              interleave=lambda: other.execute(world.scope, world.session_id, ask(world, "m-ask-a")))
    result = racing.execute(world.scope, world.session_id, ask(world, "m-ask-b"))
    assert result.rejection is not None and result.rejection.code == "move_not_allowed"  # decided again, on a state the question is already asked in
    asks = [i.event.cmd_id for i in world.events() if getattr(i.event, "move", None) is MoveType.ASK]
    assert asks == ["m-ask-a"]


def test_a_writer_that_never_gets_in_first_is_told_the_store_is_busy_after_its_attempts() -> None:
    world = fresh()
    other = SessionCommitter(world.store, world.gate, world.escalations, SequentialIds("rival"))
    racing = SessionCommitter(world.store, world.gate, world.escalations, SequentialIds("late"), attempts=1,
                              interleave=lambda: other.execute(world.scope, world.session_id, frame(world, "m-other")))
    with pytest.raises(StoreBusy):
        racing.execute(world.scope, world.session_id, frame(world, "m-ours"))
    assert [i.event.cmd_id for i in world.events()][-1] == "m-other"


def test_a_command_is_tried_at_least_once() -> None:
    world = fresh()
    with pytest.raises(ValueError, match="^a command is tried at least once$"):
        SessionCommitter(world.store, world.gate, world.escalations, SequentialIds("x"), attempts=0)
