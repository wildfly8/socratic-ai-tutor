"""The two account holders through the application layer, on the in-memory storage and on PostgreSQL (FAM-D35, FAM-D38; FAM-I1 (b), FAM-I2, FAM-I3):
an adult consents, acknowledges a safety block and is asked again for themself; a minor's guardian does the same for the minor; and neither
answers for the other. The learner's own scope is what an adult acts in; the guardian's scope is what a minor's guardian acts in."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.application.reconsent import ReconsentRequest
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import GateGrant, GateRefusal, RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.learner_gate import Consent
from tests.fixtures.family.world import SPEECH, SPEECH_MOVED

CORE = frozenset({"core"})


def start(world, learner: str, session: str) -> object:
    with world.begin(learner_id=learner) as tx:
        return world.gates.acquire_for_start(tx, learner, session, 720)


@pytest.mark.invariant("FAM-I1", "integration")
def test_an_adult_consents_for_themself_in_a_session_and_may_then_start_and_a_minors_guardian_does_so_for_the_minor(make_world) -> None:
    world = make_world()
    me = world.adult()
    guardian, (minor,) = world.family()
    assert world.consent.grant(me, me.learner_id, world.request(evidence=world.self_verifier.open_session(me.learner_id))) == ConsentDone(me.learner_id, 1, "granted")
    assert world.consent.grant(guardian, minor, world.request()) == ConsentDone(minor, 1, "granted")
    adult_gate, minor_gate = world.gate(me.learner_id), world.gate(minor)
    assert (adult_gate.band, adult_gate.basis) == (AgeBand.ADULT, PartyKind.SELF)
    assert (minor_gate.band, minor_gate.basis) == (AgeBand.MINOR, PartyKind.GUARDIAN)
    assert [r.party_kind for r in world.records(me.learner_id)] == ["self"] and [r.party_kind for r in world.records(minor)] == ["guardian"]
    assert isinstance(start(world, me.learner_id, "session-synthetic-1"), GateGrant)
    assert isinstance(start(world, minor, "session-synthetic-2"), GateGrant)


@pytest.mark.invariant("FAM-I1", "integration")
def test_no_one_gives_the_consent_of_the_other_kind_of_account_and_a_session_of_another_learner_gives_none(make_world) -> None:
    world = make_world()
    me, someone = world.adult(), world.adult()
    guardian, (minor,) = world.family()
    assert world.consent.grant(guardian, me.learner_id, world.request()).code == "not-your-learner"  # a guardian has no claim on an adult
    assert world.consent.grant(me, minor, world.request(evidence=world.self_verifier.open_session(me.learner_id))).code == "not-your-learner"
    assert world.consent.grant(me, me.learner_id, world.request(evidence=world.self_verifier.open_session(someone.learner_id))) == Refused("not-verified", "unknown-session")
    assert [world.gate(learner).consent for learner in (me.learner_id, someone.learner_id, minor)] == [Consent.NONE] * 3
    assert isinstance(start(world, me.learner_id, "session-synthetic-1"), GateRefusal)


@pytest.mark.invariant("FAM-I3", "integration")
def test_an_adult_acknowledges_their_own_safety_block_and_the_next_start_is_allowed(make_world) -> None:
    world = make_world()
    me = world.adult()
    world.consent.grant(me, me.learner_id, world.request(evidence=world.self_verifier.open_session(me.learner_id)))
    with world.begin(learner_id=me.learner_id) as tx:
        assert isinstance(world.gates.acquire_for_start(tx, me.learner_id, "session-synthetic-1", 720), GateGrant)
        assert world.gates.set_safety_block(tx, me.learner_id, "event-synthetic-1") is None
    with world.begin(learner_id=me.learner_id) as tx:
        assert world.gates.release(tx, me.learner_id, "session-synthetic-1", 60) is None
    assert start(world, me.learner_id, "session-synthetic-2") == GateRefusal("safety-block")
    assert world.safety_ack.acknowledge(me, me.learner_id, "event-synthetic-1").blocks_left == 0
    assert isinstance(start(world, me.learner_id, "session-synthetic-2"), GateGrant)


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_changed_registry_asks_each_account_holder_and_each_answers_in_their_own_scope(make_world) -> None:
    world = make_world()
    me = world.adult()
    guardian, (minor,) = world.family()
    world.consent.grant(me, me.learner_id, world.request(evidence=world.self_verifier.open_session(me.learner_id)))
    world.consent.grant(guardian, minor, world.request())
    world.registry.register(RegistryRow(SPEECH_MOVED, CORE))
    world.registry.retire(SPEECH.hash)
    asked = {request.learner_id: request for request in world.reconsent.scan()}
    assert set(asked) == {me.learner_id, minor} and all(isinstance(request, ReconsentRequest) for request in asked.values())
    answer = world.request(disclosure=world.consent.offer(CORE).required)
    assert world.consent.update(guardian, me.learner_id, answer).code == "not-your-learner"
    assert world.consent.update(me, minor, answer).code == "not-your-learner"
    assert world.consent.update(me, me.learner_id, answer).kind == "updated"
    assert world.consent.update(guardian, minor, answer).kind == "updated"
    assert world.reconsent.scan() == ()
