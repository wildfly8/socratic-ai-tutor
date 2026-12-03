"""LRN-P1: each evidence event takes effect at most once, eventually once while consent is active, never after revocation or
deletion (specs/002-learner-progress invariants.md). A process invariant over the outbox, the relay, the consumer and the child gate.

The world is the real consumer over the in-memory store, with a fake gate and the ghost record of what the gate said in each
committed transaction. J (S1 to S4 and P) is checked by `check_j`, written from the text of invariants.md:

- S1: every record in the store was published, with the content that was published;
- S2: every record was applied in a transaction whose gate was `Granted` with the `core` scope (the ghost stamps);
- S3: set semantics, and a `processed_events` row, written with it, for every applied record;
- S4: after a deletion and its purge, nothing about the learner is in the store, and a redelivery does not bring anything back.

`pt-step` starts from states built from J directly (an arbitrary applied subset, any gate status, a purge done or pending) and
applies any delivery, crash, revocation, re-consent, deletion or purge.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.progress.application.consumer import DeletionResult
from socratic_ai_tutor.progress.application.ports import CORE_SCOPE, Handled, ProcessedRecord
from socratic_ai_tutor.progress.domain.evidence import LessonFact
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, Crash, FaultPlan, granted_token
from tests.integration.progress.harness import World, closed_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, evidence_records, lesson_facts

G, R, D, N = GRANTED, REVOKED, DELETED, NONE
CORE = frozenset({CORE_SCOPE})
CRASH_POINTS = ("load", "save", "record_processed", "commit", "after_commit")
REASON = {R: "consent_revoked", D: "consent_deleted", N: "no_consent"}


def row_of(record):
    return closed_row(record) if isinstance(record, LessonFact) else evidence_row(record)


def published_records(*, max_size: int = 7):
    return st.lists(st.one_of(evidence_records(), lesson_facts()), max_size=max_size, unique_by=lambda r: r.event_id)


async def check_j(world: World, published: dict, *, purged: bool) -> LearnerProgress:
    """J of LRN-P1 for the learner's data in this world; returns the progress read."""
    progress = await world.progress()
    stored = {**{k: v.evidence for k, v in progress.evidence.items()}, **{k: v.fact for k, v in progress.lessons.items()}}
    assert set(stored) <= set(published), "S1: a record that was never published is in the store"
    assert all(stored[event_id] == published[event_id] for event_id in stored), "S1: stored content differs from the published content"
    assert oracles.j1(progress), "P (a): the state is not the fold of the set of records"
    assert all(t.consent_granted and t.consent_status == G and CORE_SCOPE in t.scopes for t in world.uow.stamps.values()), \
        "S2/P (c): applied without active consent"
    processed = {r.event_id: r for r in await world.store.processed_records()}
    for event_id in stored:
        assert processed[event_id].handled is Handled.APPLIED and processed[event_id].learner_id == LEARNER, "S3: no processed row"
    for r in processed.values():
        if r.handled is Handled.DROPPED and r.reason in REASON.values():
            assert r.learner_id is None, "a consent drop wrote a row about the child"
    if purged:
        assert stored == {} and progress.version == 0 and progress.reports == () and await world.store.learner_ids() == [], \
            "S4/P (c): data is back after the purge"
        assert all(r.learner_id is None for r in processed.values()), "S4: a processed row about the child survived the purge"
    return progress


# --- J-states ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class JSpec:
    records: tuple
    applied: tuple[int, ...]  # indexes of the records applied, in their arrival order
    dropped: tuple[int, ...]  # indexes of records dropped earlier for lack of consent
    status: str
    purged: bool


@st.composite
def j_specs(draw) -> JSpec:
    records = tuple(draw(published_records()))
    status = draw(st.sampled_from([G, G, R, D, N]))
    purged = status is D and draw(st.booleans())
    indexes = list(range(len(records)))
    applied = () if status is N or purged else tuple(draw(st.permutations(indexes))[: draw(st.integers(0, len(indexes)))])
    dropped = tuple(draw(st.lists(st.sampled_from(indexes), unique=True, max_size=3))) if indexes else ()
    return JSpec(records, applied, tuple(i for i in dropped if i not in applied), status, purged)


async def build(spec: JSpec) -> tuple[World, dict]:
    """The world of a J-state, written through the store's port and the ghost record, not through the consumer."""
    world = World()
    published = {r.event_id: r for r in spec.records}
    progress = LearnerProgress(LEARNER)
    for index in spec.applied:
        record = spec.records[index]
        progress = (progress.apply_lesson(record) if isinstance(record, LessonFact) else progress.apply_evidence(record))[0]
    async with world.store.begin(LEARNER) as tx:
        await tx.save(progress)
        for index in spec.applied:
            record = spec.records[index]
            await tx.record_processed(ProcessedRecord(record.event_id, topic_of(record), Handled.APPLIED, None, LEARNER))
            world.uow.stamps[record.event_id] = granted_token()
        for index in spec.dropped:
            record = spec.records[index]
            await tx.record_processed(ProcessedRecord(record.event_id, topic_of(record), Handled.DROPPED, "consent_revoked", None))
    await world.gate.change(LEARNER, status=spec.status)
    if spec.purged:
        async with world.store.begin(LEARNER) as tx:
            await tx.purge()
    return world, published


def topic_of(record) -> str:
    return "tutoring.lifecycle" if isinstance(record, LessonFact) else "tutoring.evidence"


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
    st.tuples(st.just("crash"), st.integers(0, 9), st.sampled_from(CRASH_POINTS)),
    st.tuples(st.just("batch"), st.lists(st.integers(0, 9), max_size=6)),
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
    if name in ("deliver", "crash", "batch"):
        targets = [action[1]] if name != "batch" else action[1]
        for index in targets:
            if not ids:
                return
            record = published[ids[index % len(ids)]]
            crash_point = action[2] if name == "crash" else None
            if crash_point:
                world.uow.faults.at = {crash_point: world.uow.faults.seen[crash_point] + 1}
            permitted = model.status is G
            known = record.event_id in model.applied
            try:
                result = await world.consumer.handle(row_of(record))
            except Crash as crash:
                assert crash_point is not None and str(crash) == crash_point
                # a crash before the commit changes nothing; one after the commit leaves the record applied
                if crash_point == "after_commit" and permitted:
                    model.applied.add(record.event_id)
                continue
            finally:
                world.uow.faults.at = {}
            if not permitted:
                assert result.handled is Handled.DROPPED and result.reason == REASON[model.status]
            else:
                assert result.handled is (Handled.DUPLICATE if known else Handled.APPLIED), (result, known)
                model.applied.add(record.event_id)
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
    assert set(stored.evidence) | set(stored.lessons) == model.applied, "the store and the model disagree about what was applied"


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs(), actions)
def test_every_delivery_crash_revocation_deletion_and_purge_preserves_j(spec: JSpec, action: tuple) -> None:
    async def scenario() -> None:
        world, published = await build(spec)
        model = Model({spec.records[i].event_id for i in spec.applied}, spec.status, spec.purged)
        await check_j(world, published, purged=spec.purged)  # the generator draws only J states
        await act(world, published, model, action)
        await check_j(world, published, purged=model.purged)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "pt-step")
@given(j_specs(), st.lists(actions, min_size=1, max_size=6))
def test_a_burst_of_actions_preserves_j(spec: JSpec, burst: list) -> None:
    async def scenario() -> None:
        world, published = await build(spec)
        model = Model({spec.records[i].event_id for i in spec.applied}, spec.status, spec.purged)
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
    """At-least-once: the relay may deliver every row again, in any order, any number of times; after the first replay a second
    one changes neither the state nor the processed rows (and, once consent is revoked or deleted, neither does the first)."""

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
            assert set(first_state.evidence) | set(first_state.lessons) == {spec.records[i].event_id for i in spec.applied}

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

    @rule(record=st.one_of(evidence_records(), lesson_facts()))
    def publish(self, record) -> None:
        self.published.setdefault(record.event_id, record)

    @precondition(lambda self: self.published)
    @rule(index=st.integers(0, 40))
    def the_relay_delivers_a_row(self, index: int) -> None:
        self._act(("deliver", index))

    @precondition(lambda self: self.published)
    @rule(indexes=st.lists(st.integers(0, 40), min_size=1, max_size=8))
    def the_relay_delivers_a_batch_reordered_and_duplicated(self, indexes: list) -> None:
        self._act(("batch", indexes))

    @precondition(lambda self: self.published)
    @rule(index=st.integers(0, 40), point=st.sampled_from(CRASH_POINTS))
    def the_consumer_is_killed_at_a_statement(self, index: int, point: str) -> None:
        self._act(("crash", index, point))

    @rule()
    def the_guardian_revokes_consent(self) -> None:
        self._act(("revoke",))

    @rule()
    def the_guardian_consents_again(self) -> None:
        self._act(("regrant",))

    @rule()
    def the_guardian_deletes_the_child(self) -> None:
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
            for record in self.published.values():
                result = await copy.consumer.handle(row_of(record))
                assert result.handled is Handled.APPLIED
            assert set((await copy.progress()).evidence) | set((await copy.progress()).lessons) == set(self.published)
        run(scenario())


TestDeliveryTrace = DeliveryTrace.TestCase
TestDeliveryTrace.pytestmark = [pytest.mark.invariant("LRN-P1", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_delivery_for_a_revoked_learner_is_dropped_with_its_reason_recorded() -> None:
    from tests.property.progress.strategies import intro

    async def scenario() -> None:
        world = World()
        await world.gate.change(LEARNER, status=R)
        result = await world.consumer.handle(evidence_row(intro("evt-1")))
        assert (result.handled, result.reason) == (Handled.DROPPED, "consent_revoked")
        (record,) = await world.store.processed_records()
        assert (record.event_id, record.handled, record.reason, record.learner_id) == ("evt-1", Handled.DROPPED, "consent_revoked", None)
        assert (await world.progress()) == LearnerProgress(LEARNER) and world.consumer.counts == {"dropped": 1, "dropped:consent_revoked": 1}

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_gate_token_is_read_in_every_transaction_never_kept_between_deliveries() -> None:
    from tests.property.progress.strategies import intro, recall

    async def scenario() -> None:
        world = World()
        assert (await world.consumer.handle(evidence_row(intro("evt-1", 0)))).handled is Handled.APPLIED
        await world.gate.change(LEARNER, status=R)
        again = await world.consumer.handle(evidence_row(recall("evt-2", hours=1)))
        assert (again.handled, again.reason) == (Handled.DROPPED, "consent_revoked")
        assert sorted((await world.progress()).evidence) == ["evt-1"]

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_the_processed_row_and_the_state_commit_together_or_not_at_all() -> None:
    from tests.property.progress.strategies import intro

    async def scenario() -> None:
        world = World(faults=FaultPlan({"record_processed": 1}))
        with pytest.raises(Crash):
            await world.consumer.handle(evidence_row(intro("evt-1")))
        assert (await world.progress()).version == 0 and await world.store.processed_records() == []

    run(scenario())
