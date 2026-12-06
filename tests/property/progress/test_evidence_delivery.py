"""LRN-P1: each evidence event takes effect at most once, wholly or not at all, eventually once while consent is active, never after
revocation or deletion (specs/002-learner-progress invariants.md). A process invariant over the outbox, the relay, the consumer and
the learner gate.

The world is the real consumer over the in-memory store, with a fake gate and the ghost record of what the gate said in each committed
transaction. J (S1 to S5 and P) is checked by `check_j`, written from the text of invariants.md:

- S1: every record in the store was published, with the content that was published;
- S2: every record was applied in a transaction whose gate was `Granted` with the `core` scope (the ghost stamps);
- S3: set semantics, and a `processed_events` row, written with it, for every applied event (and no applied row without its records);
- S4: after a deletion and its purge, nothing about the learner is in the store, and a redelivery does not bring anything back;
- S5 (A5): an event that credits several concepts is in the store with all of its records or none of them.

`pt-step` starts from states built from J directly (an arbitrary applied subset, any gate status, a purge done or pending) and applies
any delivery, crash (at any statement, between the records of one event included), delivery under a hold of the gate that ran out before
the store wrote (the repository refuses, A3), revocation, re-consent, deletion or purge.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.family.contracts import GateRefused
from socratic_ai_tutor.progress.application.consumer import DeletionResult
from socratic_ai_tutor.progress.application.ports import CORE_SCOPE, Handled, ProcessedRecord
from socratic_ai_tutor.progress.domain.evidence import Evidence, SessionFact
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, Crash, FaultPlan, granted_token
from tests.integration.progress.harness import World, closed_row, event_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, events, independent, session_facts, supported

G, R, D, N = GRANTED, REVOKED, DELETED, NONE
CRASH_POINTS = ("load", "save", "record", "record_processed", "commit", "after_commit")
REASON = {R: "consent_revoked", D: "consent_deleted", N: "no_consent"}
EVIDENCE_TOPIC, LIFECYCLE_TOPIC = "tutoring.evidence", "tutoring.lifecycle"


def event_id_of(published) -> str:
    return published.event_id if isinstance(published, SessionFact) else published[0].event_id


def row_of(published):
    """The outbox row of a published fact: a session close, or one resolved question (a tuple of the records of its concepts)."""
    return closed_row(published) if isinstance(published, SessionFact) else event_row(list(published))


def topic_of(published) -> str:
    return LIFECYCLE_TOPIC if isinstance(published, SessionFact) else EVIDENCE_TOPIC


def published_rows(*, max_size: int = 7):
    return st.lists(st.one_of(events(), session_facts()), max_size=max_size, unique_by=event_id_of)


async def check_j(world: World, published: dict, *, purged: bool) -> LearnerProgress:
    """J of LRN-P1 for the learner's data in this world; returns the progress read."""
    progress = await world.progress()
    evidence = {key: applied.evidence for key, applied in progress.evidence.items()}
    sessions = {event_id: applied.fact for event_id, applied in progress.sessions.items()}
    stored_events = {event_id for event_id, _ in evidence} | set(sessions)
    assert stored_events <= set(published), "S1: a record that was never published is in the store"
    for (event_id, concept), record in evidence.items():
        assert isinstance(published[event_id], tuple), "S1: evidence stored for an event that is not a resolved question"
        by_concept = {r.concept_id: r for r in published[event_id]}
        assert by_concept.get(concept) == record, "S1: stored content differs from the published content"
    for event_id, fact in sessions.items():
        assert published[event_id] == fact, "S1: stored session fact differs from the published one"
    for event_id in {event_id for event_id, _ in evidence}:  # S5: wholly or not at all
        assert {c for e, c in evidence if e == event_id} == {r.concept_id for r in published[event_id]}, "S5: part of an event is stored"
    assert oracles.j1(progress), "P (a): the state is not the fold of the set of records"
    assert all(t.consent_granted and t.consent_status == G and CORE_SCOPE in t.scopes for t in world.uow.stamps.values()), \
        "S2/P (c): applied without active consent"
    processed = {r.event_id: r for r in await world.store.processed_records()}
    for event_id in stored_events:
        assert processed[event_id].handled is Handled.APPLIED and processed[event_id].learner_id == LEARNER, "S3: no processed row"
    assert {r.event_id for r in processed.values() if r.handled is Handled.APPLIED} == stored_events, "S3: an applied row without its records"
    for r in processed.values():
        if r.handled is Handled.DROPPED and r.reason in REASON.values():
            assert r.learner_id is None, "a consent drop wrote a row about the learner"
    if purged:
        assert stored_events == set() and progress.version == 0 and progress.reports == () and await world.store.learner_ids() == [], \
            "S4/P (c): data is back after the purge"
        assert all(r.learner_id is None for r in processed.values()), "S4: a processed row about the learner survived the purge"
    return progress


# --- J-states ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class JSpec:
    rows: tuple
    applied: tuple[int, ...]  # indexes of the rows applied, in their arrival order
    dropped: tuple[int, ...]  # indexes of rows dropped earlier for lack of consent
    status: str
    purged: bool


@st.composite
def j_specs(draw) -> JSpec:
    rows = tuple(draw(published_rows()))
    status = draw(st.sampled_from([G, G, R, D, N]))
    purged = status is D and draw(st.booleans())
    indexes = list(range(len(rows)))
    applied = () if status is N or purged else tuple(draw(st.permutations(indexes))[: draw(st.integers(0, len(indexes)))])
    dropped = tuple(draw(st.lists(st.sampled_from(indexes), unique=True, max_size=3))) if indexes else ()
    return JSpec(rows, applied, tuple(i for i in dropped if i not in applied), status, purged)


async def build(spec: JSpec) -> tuple[World, dict]:
    """The world of a J-state, written through the store's port and the ghost record, not through the consumer."""
    world = World()
    published = {event_id_of(row): row for row in spec.rows}
    progress = LearnerProgress(LEARNER)
    for index in spec.applied:
        row = spec.rows[index]
        for record in [row] if isinstance(row, SessionFact) else row:
            progress = (progress.apply_session(record) if isinstance(record, SessionFact) else progress.apply_evidence(record))[0]
    async with world.store.begin(LEARNER) as tx:
        await tx.save(progress)
        for index in spec.applied:
            row = spec.rows[index]
            await tx.record_processed(ProcessedRecord(event_id_of(row), topic_of(row), Handled.APPLIED, None, LEARNER))
            for record in [row] if isinstance(row, SessionFact) else row:
                key = ("session", record.event_id) if isinstance(record, SessionFact) else ("evidence", record.event_id, record.concept_id)
                world.uow.stamps[key] = granted_token()
        for index in spec.dropped:
            row = spec.rows[index]
            await tx.record_processed(ProcessedRecord(event_id_of(row), topic_of(row), Handled.DROPPED, "consent_revoked", None))
    await world.gate.change(LEARNER, status=spec.status)
    if spec.purged:
        async with world.store.begin(LEARNER) as tx:
            await tx.purge()
    return world, published


# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "pt-init")
def test_nothing_is_published_or_applied_in_the_initial_state() -> None:
    async def scenario() -> None:
        world = World()
        progress = await check_j(world, {}, purged=False)
        assert progress == LearnerProgress(LEARNER) and await world.store.processed_records() == []
        assert world.uow.stamps == {} and world.gate.token_of(LEARNER) == granted_token()

    run(scenario())


# --- pt-step ---------------------------------------------------------------------------------------------------------------

actions = st.one_of(
    st.tuples(st.just("deliver"), st.integers(0, 9)),
    st.tuples(st.just("crash"), st.integers(0, 9), st.sampled_from(CRASH_POINTS), st.integers(1, 3)),
    st.tuples(st.just("batch"), st.lists(st.integers(0, 9), max_size=6)),
    st.tuples(st.just("stale"), st.integers(0, 9)),
    st.tuples(st.just("revoke")),
    st.tuples(st.just("regrant")),
    st.tuples(st.just("delete")),
    st.tuples(st.just("purge_job")),
)


class Model:
    """The ghost model of what the protocol must do, kept outside the consumer: the set of events applied, the gate, the purge."""

    def __init__(self, applied: set[str], status: str, purged: bool) -> None:
        self.applied, self.status, self.purged = set(applied), status, purged


async def act(world: World, published: dict, model: Model, action: tuple) -> None:
    """Perform one action on the world and on the model, and check what the consumer did against the model."""
    name = action[0]
    ids = sorted(published)
    if name in ("deliver", "crash", "batch", "stale"):
        targets = action[1] if name == "batch" else [action[1]]
        for index in targets:
            if not ids:
                return
            event_id = ids[index % len(ids)]
            crash_point = action[2] if name == "crash" else None
            stale = name == "stale"  # the gate's hold ran out before the store wrote: the repository refuses (A3)
            if crash_point:  # the `action[3]`-th time this point is reached from now on: the 2nd or 3rd `record` is between two records
                world.uow.faults.at = {crash_point: world.uow.faults.seen[crash_point] + action[3]}
            permitted = model.status is G
            known = event_id in model.applied
            world.uow.stale_hold = stale
            try:
                result = await world.consumer.handle(row_of(published[event_id]))
            except GateRefused as refusal:
                # only a write under a token that is no longer current is refused, and only when something was to be written
                assert stale and permitted and not known, "the repository refused a write that was in order"
                assert refusal.refusal.code == "token-expired"
                continue
            except Crash as crash:
                assert crash_point is not None and str(crash) == crash_point
                # a crash before the commit changes nothing; one after the commit leaves the event applied
                if crash_point == "after_commit" and permitted:
                    model.applied.add(event_id)
                continue
            finally:
                world.uow.faults.at, world.uow.stale_hold = {}, False
            if not permitted:
                assert result.handled is Handled.DROPPED and result.reason == REASON[model.status]
            else:
                assert not (stale and not known), "a write under a token that ran out was committed"
                assert result.handled is (Handled.DUPLICATE if known else Handled.APPLIED), (result, known)
                model.applied.add(event_id)
            # a crash point that was never reached (no statement of that kind in this path) is simply not a crash
    elif name == "revoke":
        await world.gate.change(LEARNER, status=R)
        model.status = D if model.status is D else R
    elif name == "regrant":
        await world.gate.change(LEARNER, status=G)
        model.status = D if model.status is D else G
    elif name == "delete":
        await world.gate.change(LEARNER, status=D)
        model.status = D
    elif name == "purge_job":
        result = await world.consumer.handle_deletion(LEARNER)
        assert result is (DeletionResult.PURGED if model.status is D else DeletionResult.NOT_DELETED)
        if model.status is D:
            model.applied.clear()
            model.purged = True
    stored = await world.progress()
    assert {event_id for event_id, _ in stored.evidence} | set(stored.sessions) == model.applied, \
        "the store and the model disagree about what was applied"


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs(), actions)
def test_every_delivery_crash_revocation_deletion_and_purge_preserves_j(spec: JSpec, action: tuple) -> None:
    async def scenario() -> None:
        world, published = await build(spec)
        model = Model({event_id_of(spec.rows[i]) for i in spec.applied}, spec.status, spec.purged)
        await check_j(world, published, purged=spec.purged)  # the generator draws only J states
        await act(world, published, model, action)
        await check_j(world, published, purged=model.purged)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs(), st.lists(actions, min_size=1, max_size=6))
def test_a_burst_of_actions_preserves_j(spec: JSpec, burst: list) -> None:
    async def scenario() -> None:
        world, published = await build(spec)
        model = Model({event_id_of(spec.rows[i]) for i in spec.applied}, spec.status, spec.purged)
        for action in burst:
            await act(world, published, model, action)
            await check_j(world, published, purged=model.purged)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs())
def test_a_redelivery_of_everything_after_a_purge_brings_nothing_back(spec: JSpec) -> None:
    async def scenario() -> None:
        world, published = await build(spec)
        await world.gate.change(LEARNER, status=D)
        await world.consumer.handle_deletion(LEARNER)
        for event_id in sorted(published, reverse=True) + sorted(published):
            result = await world.consumer.handle(row_of(published[event_id]))
            assert result.handled is Handled.DROPPED and result.reason == "consent_deleted"
        await check_j(world, published, purged=True)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs(), st.data())
def test_replaying_the_whole_outbox_again_changes_nothing(spec: JSpec, data: st.DataObject) -> None:
    """At-least-once: the relay may deliver every row again, in any order, any number of times; after the first replay a second one
    changes neither the state nor the processed rows (and, once consent is revoked or deleted, neither does the first)."""

    async def scenario() -> None:
        world, published = await build(spec)
        ids = sorted(published)

        async def replay() -> tuple:
            for event_id in data.draw(st.permutations(ids)):
                await world.consumer.handle(row_of(published[event_id]))
            return await world.progress(), sorted(await world.store.processed_records(), key=lambda r: r.event_id)

        first_state, first_rows = await replay()
        await check_j(world, published, purged=spec.purged)
        second_state, second_rows = await replay()
        assert (second_state, second_rows) == (first_state, first_rows)
        if spec.status is not G:  # no consent: the replay applied nothing at all
            stored = {event_id for event_id, _ in first_state.evidence} | set(first_state.sessions)
            assert stored == {event_id_of(spec.rows[i]) for i in spec.applied}

    run(scenario())


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class DeliveryTrace(RuleBasedStateMachine):
    """Random interleavings of publications, duplicated and reordered deliveries, consumer crashes, revocations, re-consent,
    deletions and purges. `model` is the ghost record of what the protocol must have applied."""

    def __init__(self) -> None:
        super().__init__()
        self.world = World()
        self.published: dict = {}
        self.model = Model(set(), G, False)

    def _act(self, action: tuple) -> None:
        run(act(self.world, self.published, self.model, action))

    @rule(row=st.one_of(events(), session_facts()))
    def publish(self, row) -> None:
        self.published.setdefault(event_id_of(row), row)

    @precondition(lambda self: self.published)
    @rule(index=st.integers(0, 40))
    def the_relay_delivers_a_row(self, index: int) -> None:
        self._act(("deliver", index))

    @precondition(lambda self: self.published)
    @rule(indexes=st.lists(st.integers(0, 40), min_size=1, max_size=8))
    def the_relay_delivers_a_batch_reordered_and_duplicated(self, indexes: list) -> None:
        self._act(("batch", indexes))

    @precondition(lambda self: self.published)
    @rule(index=st.integers(0, 40), point=st.sampled_from(CRASH_POINTS), number=st.integers(1, 3))
    def the_consumer_is_killed_at_a_statement(self, index: int, point: str, number: int) -> None:
        self._act(("crash", index, point, number))

    @precondition(lambda self: self.published)
    @rule(index=st.integers(0, 40))
    def the_gates_hold_runs_out_before_the_store_writes(self, index: int) -> None:
        self._act(("stale", index))

    @rule()
    def the_guardian_revokes_consent(self) -> None:
        self._act(("revoke",))

    @rule()
    def the_guardian_consents_again(self) -> None:
        self._act(("regrant",))

    @rule()
    def the_guardian_deletes_the_learner(self) -> None:
        self._act(("delete",))

    @rule()
    def the_purge_job_runs(self) -> None:
        self._act(("purge_job",))

    @invariant()
    def j_holds(self) -> None:
        run(check_j(self.world, self.published, purged=self.model.purged))

    @invariant()
    def every_published_row_is_eventually_applied_when_the_relay_delivers_it_again_under_active_consent(self) -> None:
        """Liveness under weak fairness of the relay (A3): from any state, one more delivery of every row while consent is active
        applies each of them. Checked on a copy of the protocol: the real world is not disturbed."""
        if self.model.status is not G:
            return

        async def scenario() -> None:
            copy = World()
            for row in self.published.values():
                result = await copy.consumer.handle(row_of(row))
                assert result.handled is Handled.APPLIED
            progress = await copy.progress()
            assert {event_id for event_id, _ in progress.evidence} | set(progress.sessions) == set(self.published)

        run(scenario())


TestDeliveryTrace = DeliveryTrace.TestCase
TestDeliveryTrace.pytestmark = [pytest.mark.invariant("LRN-P1", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_delivery_for_a_revoked_learner_is_dropped_with_its_reason_recorded() -> None:
    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, status=R)
        result = await world.consumer.handle(evidence_row(independent("evt-1")))
        assert (result.handled, result.reason) == (Handled.DROPPED, "consent_revoked")
        (record,) = await world.store.processed_records()
        assert (record.event_id, record.handled, record.reason, record.learner_id) == ("evt-1", Handled.DROPPED, "consent_revoked", None)
        assert (await world.progress()) == LearnerProgress(LEARNER) and world.consumer.counts == {"dropped": 1, "dropped:consent_revoked": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_gate_token_is_read_in_every_transaction_never_kept_between_deliveries() -> None:
    async def scenario() -> None:
        world = World()
        assert (await world.consumer.handle(evidence_row(independent("evt-1", 0)))).handled is Handled.APPLIED
        await world.gate.change(LEARNER, status=R)
        again = await world.consumer.handle(evidence_row(supported("evt-2", hours=1)))
        assert (again.handled, again.reason) == (Handled.DROPPED, "consent_revoked")
        assert sorted(e for e, _ in (await world.progress()).evidence) == ["evt-1"]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_processed_row_and_the_state_commit_together_or_not_at_all() -> None:
    async def scenario() -> None:
        world = World(faults=FaultPlan({"record_processed": 1}))
        with pytest.raises(Crash):
            await world.consumer.handle(evidence_row(independent("evt-1")))
        assert (await world.progress()).version == 0 and await world.store.processed_records() == []

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_write_under_a_token_whose_hold_ran_out_is_refused_by_the_repository_and_applies_nothing() -> None:
    async def scenario() -> None:
        world = World()
        world.uow.stale_hold = True
        with pytest.raises(GateRefused) as refused:
            await world.consumer.handle(evidence_row(independent("evt-1")))
        assert refused.value.refusal.code == "token-expired"
        assert (await world.progress()).version == 0 and await world.store.processed_records() == [] and world.uow.stamps == {}
        world.uow.stale_hold = False  # the relay delivers again: nothing was lost
        assert (await world.consumer.handle(evidence_row(independent("evt-1")))).handled is Handled.APPLIED
        assert sorted(e for e, _ in (await world.progress()).evidence) == ["evt-1"]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_consumer_killed_between_the_records_of_one_event_commits_none_of_them() -> None:
    async def scenario() -> None:
        records = tuple(Evidence(**{**vars(independent("evt-1", concept=c)), "concept_id": c}) for c in ("c-fallacy", "c-modus-ponens"))
        world = World(faults=FaultPlan({"record": 2}))  # the second record of the event: the first was staged, not committed
        with pytest.raises(Crash):
            await world.consumer.handle(event_row(list(records)))
        assert (await world.progress()).version == 0 and await world.store.processed_records() == [] and world.uow.stamps == {}

    run(scenario())
