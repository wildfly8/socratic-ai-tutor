"""OUT-I5: the decision is a reproducible function of the locked protocol and a frozen snapshot, and never changes (specs/008-outcomes invariants.md).

The world is the real snapshot exporter, decision service and in-memory store with the reference analysis (a seeded bootstrap over learners). J is:

- P (a) a decision names the locked protocol, a snapshot that is what its name says, and an analysis digest; (b) recomputing from those
  three gives the decision's numbers and outcome; (c) a decision is never changed;
- S1 a snapshot is immutable and content-addressed: later data (late rows, later writes) changes no stored snapshot;
- S2 the analysis is a pure function of the snapshot, the protocol and a fixed seed: it never reads live data;
- S3 decisions are append-only: at most one per protocol.

pt-step starts from worlds with several frozen snapshots and, perhaps, a decision, and applies any issue (with and without the owner's word, for known
and unknown snapshots, with a seeded and an unseeded analysis), freeze, later write and verification. pt-trace does the same from Init, with a
ghost record of what was frozen and decided when.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.application.decision_service import DecisionService, pipeline
from socratic_ai_tutor.outcomes.application.ports import decision_stream
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import UnseededAnalysis, lesson_fact
from tests.integration.outcomes.harness import World, person, run
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, owner, snapshot_tables

WORD = owner(OwnerAction.ISSUE_DECISION, "owner-msg-9")


@dataclass
class Ghost:
    """What happened, kept outside the service: every snapshot as it was frozen and every decision as it was issued."""

    snapshots: dict[str, SnapshotTables] = field(default_factory=dict)
    decisions: list[D.Decision] = field(default_factory=list)


async def fresh(tables_list: list[SnapshotTables], *, issued: int | None = None) -> tuple[World, Ghost]:
    world = World()
    await world.lock()
    await world.enroll_cohort(2)
    ghost = Ghost()
    protocol = await world.protocol.current()
    for n, tables in enumerate(tables_list):
        snapshot = Snapshot.build(protocol.locked_hash, at(days=30 + n), tables)
        world.store.snapshots[snapshot.hash] = snapshot
        ghost.snapshots[snapshot.hash] = tables
    if issued is not None:
        snapshot = world.store.snapshots[sorted(ghost.snapshots)[issued % len(ghost.snapshots)]]
        outcome = D.decide(D.AcceptanceDecisions(), D.Issue(protocol, snapshot, pipeline(world.analysis), WORD, at(days=31)))
        assert not isinstance(outcome, Rejection)
        world.store.logs[decision_stream(protocol.locked_hash)] = list(outcome)
        ghost.decisions.append(outcome[0].decision)
    return world, ghost


async def check(world: World, ghost: Ghost) -> None:
    """J of OUT-I5 on the world as it stands."""
    protocol = await world.protocol.current()
    async with world.store.begin() as tx:
        decisions = D.fold(await tx.read(decision_stream(protocol.locked_hash)))
        stored = {h: await tx.snapshot(h) for h in ghost.snapshots}
    assert len(decisions.decisions) <= 1 and len({d.protocol_hash for d in decisions.decisions}) == len(decisions.decisions)  # S3
    assert list(decisions.decisions[:len(ghost.decisions)]) == ghost.decisions  # (c) nothing issued was ever changed
    for hash_, tables in ghost.snapshots.items():  # S1: later data changed no snapshot, and each still is what its name says
        snapshot = stored[hash_]
        assert snapshot is not None and snapshot.verify() and snapshot.tables == Snapshot.build(snapshot.protocol_hash, snapshot.taken_at, tables).tables
    for decision in decisions.decisions:
        snapshot = stored.get(decision.snapshot_hash)
        assert snapshot is not None and snapshot.verify() and decision.protocol_hash == protocol.locked_hash and decision.analysis_digest  # (a)
        again = pipeline(world.analysis)(D.AnalysisInput(snapshot, protocol.content, D.derive_seed(protocol.content, snapshot.hash)))  # (b)
        assert again.digest == decision.analysis_digest and tuple(sorted(again.observations.items(), key=lambda kv: kv[0])) == decision.numbers
        assert decision.outcome.result.value == oracles.rule_result(protocol.content, dict(decision.numbers))
    assert await world.decisions.verify() in (None, True)


async def act(world: World, ghost: Ghost, action: tuple) -> None:
    name = action[0]
    hashes = sorted(ghost.snapshots)
    if name == "issue":
        target = hashes[action[1] % len(hashes)] if hashes and action[1] >= 0 else "unknown-snapshot"
        service = world.decisions if action[3] != "unseeded" else DecisionService(world.store, world.exporter, UnseededAnalysis(), world.clock)
        stream = decision_stream((await world.protocol.current()).locked_hash)
        before = world.store.peek(stream)
        result = await service.issue(target, WORD if action[2] else None)
        if isinstance(result, Rejection):
            assert world.store.peek(stream) == before  # a refusal writes nothing
        elif not ghost.decisions:
            ghost.decisions.append(result)
    elif name == "freeze":
        snapshot = await world.exporter.export()
        assert isinstance(snapshot, Snapshot)
        ghost.snapshots.setdefault(snapshot.hash, snapshot.tables)
    elif name == "write":
        world.clock.advance(60)
        kind = action[1]
        if kind == "lesson":
            world.facts.lesson_facts.setdefault(person(1), []).append(lesson_fact("completed", started_at=world.clock.now()))
        elif kind == "latency":
            world.facts.latency_samples.setdefault(person(2), []).append(2500)
        elif kind == "incident":
            from socratic_ai_tutor.outcomes.domain.rows import IncidentRow

            world.facts.incident_rows.setdefault(person(1), []).append(IncidentRow(True))
    elif name == "verify":
        assert await world.decisions.verify() in (None, True)


actions = st.one_of(
    st.tuples(st.just("issue"), st.integers(-1, 5), st.booleans(), st.sampled_from(["pinned", "pinned", "unseeded"])),
    st.tuples(st.just("freeze")),
    st.tuples(st.just("write"), st.sampled_from(["lesson", "latency", "incident"])),
    st.tuples(st.just("verify")),
)


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I5", "pt-init")
def test_before_any_decision_there_is_none_and_nothing_to_verify() -> None:
    async def scenario() -> None:
        world, ghost = await fresh([])
        await check(world, ghost)
        assert await world.decisions.verify() is None
        protocol = await world.protocol.current()
        assert D.fold(world.store.peek(decision_stream(protocol.locked_hash))) == D.AcceptanceDecisions()

    run(scenario())


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I5", "pt-step")
@settings(max_examples=30, deadline=None)
@given(st.lists(snapshot_tables(), min_size=1, max_size=3), st.one_of(st.none(), st.integers(0, 2)), actions)
def test_every_action_preserves_j(tables_list, issued, action) -> None:
    async def scenario() -> None:
        world, ghost = await fresh(tables_list, issued=issued)
        await check(world, ghost)  # the generator draws only J states
        await act(world, ghost, action)
        await check(world, ghost)

    run(scenario())


@pytest.mark.invariant("OUT-I5", "pt-step")
@settings(max_examples=30, deadline=None)
@given(st.lists(snapshot_tables(), min_size=1, max_size=3), st.one_of(st.none(), st.integers(0, 2)), st.lists(actions, min_size=1, max_size=7))
def test_a_burst_of_actions_preserves_j(tables_list, issued, burst) -> None:
    async def scenario() -> None:
        world, ghost = await fresh(tables_list, issued=issued)
        for action in burst:
            await act(world, ghost, action)
            await check(world, ghost)

    run(scenario())


@pytest.mark.invariant("OUT-I5", "pt-step")
@settings(max_examples=30, deadline=None)
@given(st.lists(snapshot_tables(), min_size=2, max_size=3), st.integers(0, 2), st.sampled_from(["lesson", "latency", "incident"]))
def test_the_decision_is_computed_from_the_snapshot_it_names_whatever_was_written_since(tables_list, index, kind) -> None:
    """The counterexample to induction: an analysis that reads live tables. Freeze, write, then issue on the frozen snapshot: the decision names
    that snapshot and recomputes to the same numbers; the mutant that reads live data names or computes from another."""
    async def scenario() -> None:
        world, ghost = await fresh(tables_list)
        frozen = sorted(ghost.snapshots)[index % len(ghost.snapshots)]
        await act(world, ghost, ("write", kind))
        await act(world, ghost, ("write", "lesson"))
        issued = await world.decisions.issue(frozen, WORD)
        assert isinstance(issued, D.Decision) and issued.snapshot_hash == frozen
        ghost.decisions.append(issued)
        live = await world.exporter.export()  # what the live tables say now is another snapshot
        assert isinstance(live, Snapshot) and live.hash != frozen
        await check(world, ghost)
        assert await world.decisions.verify() is True

    run(scenario())


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class DecisionTrace(RuleBasedStateMachine):
    """Freezes, later writes, issues (with and without the word, seeded and not) and verifications, from Init."""

    def __init__(self) -> None:
        super().__init__()
        self.world, self.ghost = run(fresh([]))

    def _act(self, action: tuple) -> None:
        run(act(self.world, self.ghost, action))

    @rule()
    def the_data_is_frozen(self) -> None:
        self._act(("freeze",))

    @rule(kind=st.sampled_from(["lesson", "latency", "incident"]))
    def later_data_arrives(self, kind) -> None:
        self._act(("write", kind))

    @precondition(lambda self: self.ghost.snapshots)
    @rule(i=st.integers(-1, 5), word=st.booleans(), analysis=st.sampled_from(["pinned", "pinned", "unseeded"]))
    def a_decision_is_attempted(self, i, word, analysis) -> None:
        self._act(("issue", i, word, analysis))

    @rule()
    def the_decision_is_recomputed(self) -> None:
        self._act(("verify",))

    @invariant()
    def j_holds(self) -> None:
        run(check(self.world, self.ghost))

    @invariant()
    def a_decision_that_exists_is_the_first_one_issued(self) -> None:
        if self.ghost.decisions:
            assert run(self.world.decisions.verify()) is True


TestDecisionTrace = DecisionTrace.TestCase
TestDecisionTrace.settings = settings(max_examples=20, stateful_step_count=18, deadline=None)
TestDecisionTrace.pytestmark = [pytest.mark.invariant("OUT-I5", "pt-trace")]
