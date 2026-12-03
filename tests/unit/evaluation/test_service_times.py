"""What the use cases of artifacts, runs and reviews hand to the store and read back from it (specs/007-evaluation EVL-I1, EVL-I2, EVL-I4, EVL-I5):
every change is stamped with the time its caller gave, a verdict reads the calibrations and benchmarks the store holds under the policy it was
given, and the words of each refusal."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.benchmarks import BenchmarkReport, run_benchmark
from socratic_ai_tutor.evaluation.application.ports import StreamId
from socratic_ai_tutor.evaluation.application.review_service import (
    adjudicate,
    assign,
    close_batch,
    create_batch,
    review_summaries,
    serve_view,
    submit,
    usable_labels,
    usable_summary,
)
from socratic_ai_tutor.evaluation.application.runs import (
    attach_scores,
    create_run,
    draft_artifact,
    edit_artifact,
    fork_artifact,
    freeze_artifact,
    issue_verdict,
    load_run,
    record_attempt,
    sign_safety,
)
from socratic_ai_tutor.evaluation.application.sampling import plan_assignments, plan_sample, review_items
from socratic_ai_tutor.evaluation.application.streams import create_stream
from socratic_ai_tutor.evaluation.domain.judge import CalibrationLog, EligibilityPolicy, RecordCalibration
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.review import ReviewBatch
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import DEFINITION, DIGEST, NOW, accepted, judge_spec, live_suite, result, score
from tests.unit.evaluation.test_benchmarks import ITEMS, Adapter
from tests.unit.evaluation.test_review_summaries import AT, everyone_reviews, lessons, marks, scores, started
from tests.unit.evaluation.test_services import JUDGE, RUBRIC, SUITE, seeded


def run(coroutine):
    return asyncio.run(coroutine)


class TimedStore(InMemoryEventStore):
    """An event store that remembers the time each append was stamped with."""

    def __init__(self) -> None:
        super().__init__()
        self.stamps: list[tuple[str, str, datetime]] = []

    async def append(self, stream: StreamId, expected_version: int, events, at: datetime) -> None:  # type: ignore[override]
        await super().append(stream, expected_version, events, at)
        self.stamps.append((stream.kind, stream.id, at))

    def since(self, mark: int) -> list[datetime]:
        return [at for _, _, at in self.stamps[mark:]]


def hours(n: int) -> datetime:
    return NOW + timedelta(hours=n)


# --- the times of the artifacts and the run --------------------------------------------------------------------------------------------


def test_every_change_of_an_artifact_is_stamped_with_the_time_its_caller_gave() -> None:
    async def scenario() -> None:
        store = TimedStore()
        assert not isinstance(await draft_artifact(store, SUITE, {"a": 1}, hours(1)), Rejection)
        assert not isinstance(await edit_artifact(store, SUITE, {"a": 2}, hours(2)), Rejection)
        assert not isinstance(await freeze_artifact(store, SUITE, hours(3)), Rejection)
        assert not isinstance(await fork_artifact(store, SUITE, 2, hours(4)), Rejection)
        assert store.stamps == [("artifact", "suite:mvp:1", hours(1)), ("artifact", "suite:mvp:1", hours(2)), ("artifact", "suite:mvp:1", hours(3)),
                                ("artifact", "suite:mvp:2", hours(4))]

    run(scenario())


def test_a_run_freezes_what_it_references_and_is_created_at_the_time_its_caller_gave_and_every_later_write_has_its_own() -> None:
    async def scenario() -> None:
        store = TimedStore()
        await seeded(store, suite=live_suite(runs=20), judge=True)
        mark = len(store.stamps)
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [JUDGE], hours(1))
        assert not isinstance(created, Rejection)
        assert [kind for kind, _, _ in store.stamps[mark:]] == ["artifact", "artifact", "artifact", "run"]  # the suite, the rubric, the judge, the run
        assert set(store.since(mark)) == {hours(1)}
        cells = sorted(created.cells)
        assert not isinstance(await record_attempt(store, "run-1", cells[0], result(), hours(2)), Rejection)
        assert store.stamps[-1] == ("run", "run-1", hours(2))
        assert not isinstance(await attach_scores(store, "run-1", (), hours(3)), Rejection)
        assert store.stamps[-1] == ("run", "run-1", hours(3))
        assert not isinstance(await sign_safety(store, "run-1", "reviewer-1", hours(4)), Rejection)
        assert store.stamps[-1] == ("run", "run-1", hours(4))

    run(scenario())


async def played_run(store: InMemoryEventStore, calibrated: bool, n: int = 150):
    """A run whose criterion 1 is scored by its pinned judge and criteria 2 to 5 by an educator, over 20 T2 transcripts, safety signed."""
    await seeded(store, suite=live_suite(runs=20), judge=True)
    spec = judge_spec(criterion=1)
    if calibrated:
        recorded = accepted(CalibrationLog(spec.hash).decide(RecordCalibration(spec, "setset", n, 0.8, 1.0, NOW)))
        assert not isinstance(await create_stream(store, StreamId("calibration", spec.hash), recorded, NOW), Rejection)
    created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [JUDGE], NOW)
    assert not isinstance(created, Rejection) and created.judges[0].hash == spec.hash
    for cell in sorted(created.cells):
        await record_attempt(store, "run-1", cell, result(transcript=f"sess-{cell.index}" if cell.tier == "T2" else ""), NOW)
    refs = sorted({r.transcript_ref for _, r in (await load_run(store, "run-1")).attempts if r.transcript_ref})
    judged = tuple(Score(ref, "rubric.1", 4.0, "judge", spec.hash) for ref in refs)
    educated = tuple(score(ref, f"rubric.{c}", 4.0) for ref in refs for c in range(2, 6))
    assert not isinstance(await attach_scores(store, "run-1", judged + educated, NOW), Rejection)
    assert not isinstance(await sign_safety(store, "run-1", "reviewer-1", NOW), Rejection)


def test_a_judges_scores_count_through_the_calibrations_the_store_holds_under_the_policy_the_verdict_is_given() -> None:
    async def decide(calibrated: bool, policy: EligibilityPolicy | None = None, now: datetime = NOW):
        store = TimedStore()
        await played_run(store, calibrated)
        mark = len(store.stamps)
        decided = await (issue_verdict(store, "run-1", now) if policy is None else issue_verdict(store, "run-1", now, policy))
        assert not isinstance(decided, Rejection)
        assert store.since(mark) == [now]  # the verdict is stamped with the time it was decided at
        return decided

    async def scenario() -> None:
        assert (await decide(True)).verdict == "Pass"
        assert (await decide(False)).failures == ("floor:1:unscored",)  # nobody calibrated the judge
        assert (await decide(True, EligibilityPolicy(min_n=151))).failures == ("floor:1:unscored",)  # the policy asks for more than the 150 items
        assert (await decide(True, EligibilityPolicy(min_n=150))).verdict == "Pass"
        assert (await decide(True, EligibilityPolicy(validity_days=1), hours(1))).verdict == "Pass"
        assert (await decide(True, now=NOW + timedelta(days=61))).failures == ("floor:1:unscored",)  # the calibration ran out after its 60 days

    run(scenario())


# --- the reviews --------------------------------------------------------------------------------------------------------------------


def test_every_step_of_a_review_batch_is_stamped_with_the_time_its_caller_gave() -> None:
    async def scenario() -> None:
        store = TimedStore()
        week = lessons(10)
        items = review_items(week, plan_sample(week, "seed-1"))
        created = await create_batch(store, "week-1", items, "seed-1", hours(1))
        assert isinstance(created, ReviewBatch)
        assert store.stamps == [("review_batch", "week-1", hours(1))]
        plan = plan_assignments(items, created.overlap, ["ann", "bo"])
        assert not isinstance(plan, Rejection)
        for reviewer, item in plan:
            assert isinstance(await assign(store, "week-1", reviewer, item, hours(2)), ReviewBatch)
        assert len(store.stamps) == 1 + len(plan) and set(store.since(1)) == {hours(2)}
        mark = len(store.stamps)
        for reviewer, item in plan:
            assert isinstance(await submit(store, "week-1", reviewer, item, scores(), hours(3), marks(3, 3)), ReviewBatch)
        assert len(store.since(mark)) == len(plan) and set(store.since(mark)) == {hours(3)}
        mark = len(store.stamps)
        assert isinstance(await close_batch(store, "week-1", hours(5)), ReviewBatch)
        assert store.since(mark) == [hours(5)]

    run(scenario())


def contested_item(store: InMemoryEventStore):
    batch = started(store)
    (item,) = sorted(batch.overlap)[:1]
    for reviewer, level in (("ann", 4), ("bo", 1)):
        run(assign(store, "week-1", reviewer, item, AT))
        assert isinstance(run(submit(store, "week-1", reviewer, item, scores(level), AT, marks(level, level))), ReviewBatch)
    return item


def test_an_adjudication_is_stamped_and_is_not_critical_unless_the_adjudicator_says_so() -> None:
    store = TimedStore()
    item = contested_item(store)
    mark = len(store.stamps)
    done = run(adjudicate(store, "week-1", "lead", item, scores(3), hours(7), marks(3, 3)))
    assert isinstance(done, ReviewBatch) and store.since(mark) == [hours(7)]
    assert done.adjudications[0].critical is False and done.critical_items() == set()
    again = InMemoryEventStore()
    other = contested_item(again)
    flagged = run(adjudicate(again, "week-1", "lead", other, scores(3), AT, marks(3, 3), critical=True))
    assert isinstance(flagged, ReviewBatch) and flagged.adjudications[0].critical is True and flagged.critical_items() == {other}


def test_a_batch_that_is_not_in_the_store_is_refused_in_the_words_of_each_use_case() -> None:
    store = InMemoryEventStore()
    unknown = Rejection("unknown_stream", "there is no such batch")
    assert run(serve_view(store, "week-9", "ann", "s-00")) == unknown
    assert run(usable_labels(store, "week-9")) == unknown
    assert run(usable_summary(store, "week-9")) == unknown
    assert run(review_summaries(store)) == ()


def test_the_labels_of_a_batch_are_handed_out_only_when_the_reviewers_agree_at_the_threshold_the_caller_gives() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    everyone_reviews(store, batch)
    unusable = Rejection("labels_unusable", "the reviewers' agreement is not measured or is below the threshold for a criterion")
    assert isinstance(run(usable_labels(store, "week-1")), dict)
    assert run(usable_labels(store, "week-1", 1.01)) == unusable  # nothing agrees more than perfectly
    assert run(close_batch(store, "week-1", AT)).closed
    assert run(usable_summary(store, "week-1", 1.01)) == unusable
    assert len(run(review_summaries(store))) == 1
    assert run(review_summaries(store, 1.01)) == ()  # the threshold reaches every batch
    assert len(run(review_summaries(store, -1.0))) == 1


def test_the_view_a_reviewer_is_served_is_that_of_a_batch_in_the_store_for_an_assigned_item() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    reviewer, item = sorted(batch.assignments)[0]
    view = run(serve_view(store, "week-1", reviewer, item))
    assert isinstance(view, dict) and "questions" not in view and view != {}
    assert isinstance(run(serve_view(store, "week-1", "nobody", item)), Rejection)


def test_every_write_of_a_benchmark_is_stamped_with_the_time_its_caller_gave() -> None:
    store = TimedStore()
    report = run(run_benchmark(store, "bench-1", "asr", DEFINITION, Adapter(), ITEMS, hours(6)))
    assert isinstance(report, BenchmarkReport) and report.expires_at == hours(6) + timedelta(days=90)
    assert [kind for kind, _, _ in store.stamps] == ["benchmark"] * 5  # the definition, one result for each of three items, the conclusion
    assert set(store.since(0)) == {hours(6)}
