"""The ports of the tutoring application (specs/001-tutoring contracts/ports.md, T126): what each one asks, and that the in-memory store and
the fakes of `tutoring/testing` have it. There is no `CheckpointStore`: the turn graph's cursor is LangGraph's checkpointer (TUT-D39)."""

from __future__ import annotations

import typing

import pytest

from socratic_ai_tutor.family import contracts as family
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.adapters.memory import MemoryIndex
from socratic_ai_tutor.tutoring.application import ports
from socratic_ai_tutor.tutoring.application.ports import (
    Acknowledger,
    CheckpointThreads,
    CommitResult,
    InquirySource,
    LearnerGate,
    PermitSource,
    SessionIndex,
    SessionStore,
    SpeechOut,
    StoreBusy,
    StoreConflict,
    StoreTx,
)
from socratic_ai_tutor.tutoring.testing.doubles import GatewaySynthesizer, RecordingAcks, RecordingSpeech
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakePermits
from socratic_ai_tutor.tutoring.testing.world import LEARNER_ID, NoInquiries, TutoringWorld
from tests.property.tutoring.factories import validity_plan


class Threads:
    def __init__(self) -> None:
        self.deleted: list[tuple[str, str]] = []

    def delete_thread(self, thread_id: str, learner_id: str) -> None:
        self.deleted.append((thread_id, learner_id))


def members(protocol: type) -> set[str]:
    return set(typing.get_protocol_members(protocol))


def test_every_name_the_module_exports_is_there_and_the_checkpoint_store_is_gone():
    assert all(hasattr(ports, name) for name in ports.__all__)
    assert not hasattr(ports, "CheckpointStore") and not hasattr(ports, "PgCheckpoints") and "CheckpointStore" not in ports.__all__
    assert LearnerGate is family.LearnerGate  # the family context's gate, re-exported as this context's port: not a second definition of it


@pytest.mark.parametrize(("protocol", "expected"), [
    (SessionStore, {"begin", "read"}),
    (StoreTx, {"tx", "load", "append", "set_index", "add_outbox", "commit", "rollback"}),
    (SessionIndex, {"with_status"}),
    (CheckpointThreads, {"delete_thread"}),
    (SpeechOut, {"speak"}),
    (Acknowledger, {"ack"}),
    (PermitSource, {"for_learner"}),
    (InquirySource, {"inquiries", "retrieve"}),
])
def test_each_port_asks_for_exactly_what_the_contract_names(protocol, expected):
    assert members(protocol) == expected


def test_the_in_memory_store_the_fakes_and_a_threads_double_have_every_member_of_the_port_they_stand_for():
    world = TutoringWorld(validity_plan())
    with world.store.begin(world.scope) as tx:
        have = [(SessionStore, world.store), (StoreTx, tx), (SessionIndex, MemoryIndex(world.store)), (CheckpointThreads, Threads()),
                (SpeechOut, RecordingSpeech()), (SpeechOut, GatewaySynthesizer()), (Acknowledger, RecordingAcks()),
                (PermitSource, FakePermits()), (InquirySource, NoInquiries()), (SpeechOut, world.speech), (Acknowledger, world.acks)]
        for protocol, instance in have:
            assert all(callable(getattr(instance, name, None)) or hasattr(instance, name) for name in members(protocol)), protocol


def test_a_command_that_found_nothing_to_refuse_is_ok_and_a_rejection_or_a_refusal_is_not():
    assert CommitResult().ok and CommitResult().version == 0 and CommitResult().events == () and not CommitResult().adopted
    assert not CommitResult(rejection=Rejection("not_active", "the session is paused")).ok
    assert not CommitResult(refusal=GateRefusal("consent-not-granted")).ok


def test_a_commit_result_is_a_value_that_cannot_be_changed():
    result = CommitResult(version=3)
    with pytest.raises(AttributeError):
        result.version = 4  # type: ignore[misc]


def test_a_conflict_and_a_busy_store_are_two_different_failures_that_are_not_the_same_class():
    assert issubclass(StoreConflict, Exception) and issubclass(StoreBusy, Exception)
    assert not issubclass(StoreConflict, StoreBusy) and not issubclass(StoreBusy, StoreConflict)


def test_a_transaction_of_the_in_memory_store_is_the_gates_transaction_and_it_is_in_the_learners_scope():
    world = TutoringWorld(validity_plan())
    with world.store.begin(world.scope) as tx:
        assert tx.tx is tx and tx.scope.learner_id == LEARNER_ID
    assert world.store.read(world.scope, world.session_id) == ()
