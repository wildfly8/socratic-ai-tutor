"""FAM-I1 and FAM-I3 through the application layer: the consent flow with a provider stub, the safety acknowledgement, the
start gate under concurrent devices. GS-CONSENT-01, GS-CONSENT-03, GS-SAFE-01."""

from __future__ import annotations

import threading

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.application.ports import NotVerified
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import GateGrant, GateRefusal
from socratic_ai_tutor.family.domain.learner_gate import Consent


class Provider:
    """A verification provider stub: it verifies only what it was told to, and says why when it does not."""

    def __init__(self, verdicts: list) -> None:
        self.verdicts, self.calls = verdicts, 0

    def verify(self, request):
        self.calls += 1
        return self.verdicts.pop(0)


@pytest.mark.invariant("FAM-I1", "integration")
def test_a_consent_is_granted_only_with_the_verified_result_of_the_provider_and_keeps_its_reference(make_world) -> None:
    from socratic_ai_tutor.family.application.ports import Verified

    world = make_world()
    scope, (learner,) = world.family()
    provider = Provider([NotVerified("not-signed"), NotVerified("provider-unavailable"), Verified("vpc-synthetic-77", "signed-form")])
    world.consent._verifier = provider
    assert world.consent.grant(scope, learner, world.request()) == Refused("not-verified", "not-signed")
    assert world.consent.grant(scope, learner, world.request()) == Refused("not-verified", "provider-unavailable")
    assert (world.gate(learner).consent, world.gate(learner).epoch, world.records(learner)) == (Consent.NONE, 0, ())
    assert world.consent.grant(scope, learner, world.request()) == ConsentDone(learner, 1, "granted")
    assert world.gate(learner).vpc_ref == "vpc-synthetic-77" and provider.calls == 3
    with world.begin(learner_id=learner) as tx:
        assert world.gates.token(tx, learner).consent_granted


@pytest.mark.invariant("FAM-I1", "integration")
def test_gs_consent_01_a_revoked_consent_stops_the_lesson_and_what_is_redelivered_afterwards(make_world) -> None:
    world = make_world()
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    with world.begin(learner_id=learner) as tx:
        grant = world.gates.acquire_for_start(tx, learner, "session-synthetic-1", 720)
    assert isinstance(grant, GateGrant)
    world.relay.pump()
    assert world.consent.revoke(scope, learner) == ConsentDone(learner, 2, "revoked")
    with world.begin(learner_id=learner) as tx:  # the lesson's next commit
        assert world.gates.check_for_commit(tx, learner, "session-synthetic-1", grant.consent_epoch) == GateRefusal(
            "consent-not-granted")
    with world.begin(learner_id=learner) as tx:  # evidence redelivered by the outbox relay of `002`
        assert not world.gates.token(tx, learner).consent_granted
    world.relay.pump()
    assert world.closer.calls == [(learner, "session-synthetic-1", "ConsentRevoked")] and world.gate(learner).lease is None
    with world.begin(learner_id=learner) as tx:
        assert world.gates.acquire_for_start(tx, learner, "session-synthetic-2", 720) == GateRefusal("consent-not-granted")


@pytest.mark.invariant("FAM-I3", "integration")
def test_gs_safe_01_an_unsafe_response_blocks_the_next_start_until_a_guardian_acknowledges(make_world) -> None:
    world = make_world()
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    scope = world.household.guardian_scope(scope.guardian_id)
    with world.begin(learner_id=learner) as tx:  # the co-transaction of the unsafe response: the block and `ResponseRecorded(Unsafe)` commit together
        assert isinstance(world.gates.acquire_for_start(tx, learner, "session-synthetic-1", 720), GateGrant)
        assert world.gates.set_safety_block(tx, learner, "event-synthetic-1") is None
    with world.begin(learner_id=learner) as tx:  # the safe response ends the lesson
        assert world.gates.release(tx, learner, "session-synthetic-1", 60) is None
    with world.begin(learner_id=learner) as tx:
        assert world.gates.acquire_for_start(tx, learner, "session-synthetic-2", 720) == GateRefusal("safety-block")
    assert world.safety_ack.acknowledge(scope, learner, "event-synthetic-1").blocks_left == 0
    with world.begin(learner_id=learner) as tx:
        assert isinstance(world.gates.acquire_for_start(tx, learner, "session-synthetic-2", 720), GateGrant)


def two_tablets_start(world) -> None:
    barrier = threading.Barrier(2)
    outcomes: dict[str, object] = {}

    def start(session: str) -> None:
        with world.begin(30) as tx:
            barrier.wait(30)
            outcomes[session] = world.gates.acquire_for_start(tx, "learner-synthetic-1", session, 720)

    threads = [threading.Thread(target=start, args=(s,), daemon=True) for s in ("session-synthetic-1", "session-synthetic-2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    grants = [s for s, o in outcomes.items() if isinstance(o, GateGrant)]
    refusals = [o for o in outcomes.values() if isinstance(o, GateRefusal)]
    assert len(grants) == 1 and refusals == [GateRefusal("lease-held")]
    assert world.gate().lease.session_id == grants[0]


@pytest.mark.invariant("FAM-I3", "integration")
def test_gs_consent_03_two_tablets_start_at_the_same_moment_and_one_lease_results(make_world) -> None:
    for _ in range(25):
        world = make_world()
        world.granted_learner()
        two_tablets_start(world)


def an_unsafe_response_races_a_start(world) -> None:
    barrier = threading.Barrier(2)
    seqs: dict[str, int] = {}
    results: dict[str, object] = {}

    def start() -> None:
        with world.begin(30) as tx:
            barrier.wait(30)
            results["start"] = world.gates.acquire_for_start(tx, "learner-synthetic-1", "session-synthetic-1", 720)
            tx.after_commit(lambda seq: seqs.__setitem__("start", seq))

    def block() -> None:
        with world.begin(30) as tx:
            barrier.wait(30)
            world.gates.set_safety_block(tx, "learner-synthetic-1", "event-synthetic-1")
            tx.after_commit(lambda seq: seqs.__setitem__("block", seq))

    threads = [threading.Thread(target=start, daemon=True), threading.Thread(target=block, daemon=True)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert world.gate().blocks == frozenset({"event-synthetic-1"})
    if isinstance(results["start"], GateGrant):
        assert seqs["start"] < seqs["block"]  # the start committed first: the lesson began before the block
    else:
        assert results["start"] == GateRefusal("safety-block") and seqs["block"] < seqs["start"]
    with world.begin() as tx:
        assert world.gates.acquire_for_start(tx, "learner-synthetic-1", "session-synthetic-2", 720).code in ("safety-block", "lease-held")


@pytest.mark.invariant("FAM-I3", "integration")
def test_an_unsafe_response_racing_a_start_leaves_no_lesson_that_began_after_the_block(make_world) -> None:
    for _ in range(25):
        world = make_world()
        world.granted_learner()
        an_unsafe_response_races_a_start(world)
