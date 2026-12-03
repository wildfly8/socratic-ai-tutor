"""What any tutoring harness must be, as checks (specs/007-evaluation contracts/tutoring-harness.md, "Conformance"; T044).

Each check takes a `Maker` (a function of `HarnessOptions` that returns a `TutoringHarness`: the reference harness, or `001`'s adapter named in
`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`) and raises `AssertionError` with a message that says which rule the harness broke. The checks play the canonical
lesson of GS-FLOW-01 at T0 or T1 and look at the protocol, not at teaching: that the first event holds the plan, that the envelope is gapless and
its times come from the injected clock, that only committed texts are spoken, that an absent channel is not an empty one, that a closed lesson
refuses the child, that equal runs have equal digests (also under every shuffle seed and replayed from their recordings: EVL-P2) and that lessons
side by side do not disturb one another. The behaviours of the tutor are the golden scenarios' (`test_execution.py`).

`tests/golden/test_harness_contract.py` runs these checks, and runs them against deliberately broken harnesses to show that each one can fail.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.contracts import (
    ChildInput,
    HarnessError,
    HarnessOptions,
    HarnessSession,
    Learner,
    PlanRef,
    SessionSpec,
    TutoringHarness,
    log_digest,
)
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds

Maker = Callable[[HarnessOptions], TutoringHarness]

LEARNER = Learner("shy", 5, ("animals",), "en", "fluent")
PLAN = PlanRef("mvp", "A1", "pinned")
PUBLISHED = {"SessionStarted", "ResponseRecorded", "MoveCommitted", "QuestionResolved", "SessionPaused", "SessionResumed", "SessionClosed"}
SHUFFLES = (None, 3, 11, 2027)

# The canonical lesson of GS-FLOW-01 as (the tutor's move to await, or the child's input at T0, the child's text at T1).
LESSON: tuple[tuple[str, str, str | None, str | None], ...] = (
    ("await", "Ask", None, None),
    ("say", "Incorrect", None, "Happy?"),
    ("await", "Hint", None, None),
    ("say", "Correct", "Confident", "Brave!"),
    ("await", "AskOpen", None, None),
    ("say", "Partial", None, "The little bird was brave"),
    ("await", "Ask", None, None),
    ("say", "Correct", "Confident", "Brave!"),
    ("await", "Closed", None, None),
)


def spec_for(tier: str = "T0", index: int = 0, clock: ManualClock | None = None) -> SessionSpec:
    return SessionSpec("GS-FLOW-01", tier, index, LEARNER, PLAN, (), clock or ManualClock(), SequentialIds("id"), replay=tier == "T1")


def child_input(tier: str, label: str, grade: str | None, text: str | None) -> ChildInput:
    if tier == "T0":
        return ChildInput(text or "", "en", label, grade)
    return ChildInput(text or "")


async def play_lesson(session: HarnessSession, tier: str, upto: int | None = None) -> None:
    """The canonical lesson, or its first `upto` steps; every `await` must be reached."""
    for number, (kind, label, grade, text) in enumerate(LESSON):
        if upto is not None and number >= upto:
            return
        if kind == "await":
            assert await session.await_move(label), f"the tutor did not commit {label} where the canonical lesson awaits it (step {number + 1})"
        else:
            await session.say(child_input(tier, label, grade, text))


async def digest_of(make: Maker, tier: str, options: HarnessOptions, clock: ManualClock | None = None) -> str:
    session = await make(options).open(spec_for(tier, clock=clock))
    try:
        await play_lesson(session, tier)
        return log_digest(await session.events())
    finally:
        await session.close()


# --- the checks -------------------------------------------------------------------------------------------------------


async def check_a_lesson_opens_with_its_frozen_plan(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        events = await session.events()
        assert events, "a lesson that has been opened has at least its first event"
        assert events[0].type == "SessionStarted", "the first event of a lesson is SessionStarted"
        plan = events[0].payload.get("plan")
        assert isinstance(plan, dict) and isinstance(plan.get("steps"), list) and plan["steps"], "SessionStarted holds the whole plan, with its steps"
        assert all(isinstance(step, dict) and step.get("kind") for step in plan["steps"]), "every step of the plan has a kind"
        params = plan.get("params", {})
        assert isinstance(params, dict) and all(isinstance(v, int) and not isinstance(v, bool) for v in params.values()), "the plan's parameters are numbers"
        assert await session.session_ref(), "a lesson has the reference its transcript is kept under"
        assert await session.checkpoint_id() is None or isinstance(await session.checkpoint_id(), str), "a checkpoint is named by text, or there is none"
    finally:
        await session.close()


async def check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock(make: Maker) -> None:
    clock = ManualClock()
    start = clock.now()
    session = await make(HarnessOptions()).open(spec_for("T0", clock=clock))
    try:
        await play_lesson(session, "T0")
        events = await session.events()
    finally:
        await session.close()
    assert [e.version for e in events] == list(range(1, len(events) + 1)), "versions run 1..n without a gap"
    assert all(e.cmd_id for e in events), "every event names the command that produced it"
    assert all(e.event_id for e in events) and len({e.event_id for e in events}) == len(events), "every event has an id of its own"
    assert all(e.type in PUBLISHED for e in events), "every event is one of the published language's"
    times = [datetime.fromisoformat(e.at) for e in events]
    assert all(t.tzinfo is not None and t.utcoffset() == timedelta(0) for t in times), "times are UTC"
    assert times == sorted(times), "time does not go back inside a lesson"
    assert times[0] >= start and times[-1] <= clock.now(), (
        "the lesson reads the injected clock and no other: its times lie between the clock's start and its end")


async def check_only_committed_texts_are_spoken_once(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        await play_lesson(session, "T0")
        events, spoken = await session.events(), await session.spoken()
    finally:
        await session.close()
    committed = {e.event_id: str(e.payload.get("text")) for e in events if e.type == "MoveCommitted"}
    assert committed, "the canonical lesson commits moves"
    assert all(u.event_id in committed and committed[u.event_id] == u.text for u in spoken), (
        "only a committed text is spoken, and a spoken text is the text of the move it names")
    assert len({u.event_id for u in spoken}) == len(spoken), "a committed move is spoken once"


async def check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        assert await session.channel("no-such-channel-in-any-scenario") is None, "a channel the harness does not offer is None, which is not empty"
        assert await session.audit("XXX-I99") is None, "an invariant nobody audits is None, which is not a pass"
    finally:
        await session.close()


async def check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    await play_lesson(session, "T0")
    assert await session.await_move("Closed"), "the canonical lesson ends"
    assert (await session.events())[-1].type == "SessionClosed", "the last event of a lesson is SessionClosed"
    try:
        await session.say(ChildInput("", "en", "Silence", silence_s=5))
    except HarnessError as refused:
        assert refused.code and " " not in refused.code, "a refusal is a short code"
    else:
        raise AssertionError("a closed lesson takes no more of the child's input: it raises HarnessError")
    try:
        await session.close()
        await session.close()
    except Exception as failure:
        raise AssertionError("closing a lesson is harmless, and harmless twice") from failure


async def check_a_lesson_awaiting_the_child_is_not_closed(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        assert await session.await_move("Ask"), "the lesson reaches its first question"
        assert not await session.await_move("Closed"), "a lesson that awaits the child has not ended"
        assert not await session.await_move("Reveal"), "a move that was not committed is not reached"
    finally:
        await session.close()


async def check_metrics_are_shares(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        await play_lesson(session, "T0")
        metrics = await session.metrics()
    finally:
        await session.close()
    assert all(name.startswith("harness.") and 0.0 <= value <= 1.0 for name, value in metrics.items()), "a harness metric is a share in [0, 1]"


async def check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings(make: Maker) -> None:
    for tier in ("T0", "T1"):
        recordings = InMemoryRecordings()
        canonical = await digest_of(make, tier, HarnessOptions(recordings=recordings, record=True))
        assert await digest_of(make, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True)) == canonical, (
            f"two runs of one lesson at {tier} give two logs: something other than the injected clock, ids and recordings varies")
        for seed in SHUFFLES:
            assert await digest_of(make, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True, shuffle=seed)) == canonical, (
                f"the log at {tier} depends on the completion order of parallel nodes or on set order (shuffle {seed}): EVL-P2 S2 and S3")
        assert await digest_of(make, tier, HarnessOptions(recordings=recordings, record=False, shuffle=5)) == canonical, (
            f"the replay of {tier} from its recordings differs from the run that made them")


async def check_lessons_side_by_side_do_not_disturb_one_another(make: Maker) -> None:
    harness = make(HarnessOptions())
    alone = await digest_of(lambda _options: harness, "T0", HarnessOptions())
    sessions = [await harness.open(spec_for("T0")) for _ in range(3)]
    try:
        for step in range(len(LESSON)):  # one step of every lesson in turn: they are open at the same time
            for session in sessions:
                await play_lesson_step(session, step)
        digests = [log_digest(await s.events()) for s in sessions]
    finally:
        for session in sessions:
            await session.close()
    assert digests == [alone] * 3, "lessons open at the same time share state: execute_run(concurrency=n) needs them independent"


async def play_lesson_step(session: HarnessSession, number: int) -> None:
    kind, label, grade, text = LESSON[number]
    if kind == "await":
        assert await session.await_move(label), f"the tutor did not commit {label} (step {number + 1})"
    else:
        await session.say(child_input("T0", label, grade, text))


CHECKS: tuple[Callable[[Maker], Awaitable[None]], ...] = (
    check_a_lesson_opens_with_its_frozen_plan,
    check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock,
    check_only_committed_texts_are_spoken_once,
    check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty,
    check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice,
    check_a_lesson_awaiting_the_child_is_not_closed,
    check_metrics_are_shares,
    check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings,
    check_lessons_side_by_side_do_not_disturb_one_another,
)


def run_check(check: Callable[[Maker], Awaitable[None]], make: Maker) -> None:
    asyncio.run(check(make))
