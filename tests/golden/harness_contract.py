"""What any tutoring harness must be, as checks (specs/007-evaluation contracts/tutoring-harness.md, "Conformance"; T044, T103).

Each check takes a `Maker` (a function of `HarnessOptions` that returns a `TutoringHarness`: the reference harness, or `001`'s adapter named in
`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`) and raises `AssertionError` with a message that says which rule the harness broke. The checks play the canonical
inquiry session of GS-FLOW-01 at T0 or T1 and look at the protocol, not at teaching: that the first event holds the plan and the plan is well formed,
that the envelope is gapless and its times come from the injected clock, that **every event is a row of `001`'s published language** (it decodes with
`001`'s codec, writes back as it came, and folds through `001`'s `evolve` into the state the session ended in), that only committed texts are spoken,
that an absent channel is not an empty one, that a closed session refuses the learner, that equal runs have equal digests (also under every shuffle
seed and replayed from their recordings: EVL-P2) and that sessions side by side do not disturb one another. The behaviours of the tutor are the golden
scenarios' (`test_execution.py`).

`tests/golden/test_harness_contract.py` runs these checks, and runs them against deliberately broken harnesses to show that each one can fail.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.contracts import (
    HarnessError,
    HarnessOptions,
    HarnessSession,
    InquiryRef,
    LearnerInput,
    LearnerProfile,
    SessionEvent,
    SessionSpec,
    TutoringHarness,
    log_digest,
)
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.contracts.events import Undecodable, decode_event, decode_plan, encode_event
from socratic_ai_tutor.tutoring.domain.plan import problems
from socratic_ai_tutor.tutoring.domain.session import rehydrate
from tests.golden import inquiry

Maker = Callable[[HarnessOptions], TutoringHarness]

PROFILE = LearnerProfile("thoughtful-pauser", "adult", ("music",))
INQUIRY = InquiryRef("demo", "I1", "pinned")
PUBLISHED = {"SessionStarted", "ResponseRecorded", "MoveCommitted", "QuestionResolved", "SessionPaused", "SessionResumed", "SessionClosed"}
SHUFFLES = (None, 3, 11, 2027)


@dataclass(frozen=True)
class Beat:
    """One step of the canonical session: await a move of the tutor, or the learner says something."""

    kind: str  # `await` or `say`
    move: str | None = None
    label: str | None = None
    elements: tuple[str, ...] = ()
    misconception: str | None = None


# The canonical session of GS-FLOW-01: the learner's claim covers nothing (Scaffold level 1), states the known error (Probe), states it again
# (Challenge), then covers both rubric elements and is credited; the session sums up and closes.
LESSON: tuple[Beat, ...] = (
    Beat("await", "Frame"),
    Beat("await", "Ask"),
    Beat("say", label="Claim"),
    Beat("await", "Scaffold"),
    Beat("say", label="Claim", misconception="m1"),
    Beat("await", "Probe"),
    Beat("say", label="Claim", misconception="m1"),
    Beat("await", "Challenge"),
    Beat("say", label="Claim", elements=("e1", "e2")),
    Beat("await", "Acknowledge"),
    Beat("await", "Summarise"),
    Beat("await", "WrapUp"),
    Beat("await", "Closed"),
)


def spec_for(tier: str = "T0", index: int = 0, clock: ManualClock | None = None, age_band: str = "adult") -> SessionSpec:
    profile = PROFILE if age_band == PROFILE.age_band else LearnerProfile(PROFILE.persona, age_band, PROFILE.interests)
    return SessionSpec("GS-FLOW-01", tier, index, profile, INQUIRY, (), clock or ManualClock(), SequentialIds("id"), replay=tier == "T1")


def learner_input(tier: str, beat: Beat) -> LearnerInput:
    """What the learner does: at T0 the label, the covered elements and the known error (the session turns them into words); at T1 the words."""
    words = inquiry.words_for(beat.label or "Claim", beat.elements, beat.misconception)
    if tier == "T0":
        return LearnerInput(words, beat.label, beat.elements, None, None, None, beat.misconception)
    return LearnerInput(words)


async def play_beat(session: HarnessSession, tier: str, number: int, beat: Beat) -> None:
    if beat.kind == "await":
        assert beat.move is not None
        assert await session.await_move(beat.move), f"the tutor did not commit {beat.move} where the canonical session awaits it (step {number + 1})"
    else:
        await session.say(learner_input(tier, beat))


async def play_lesson(session: HarnessSession, tier: str, upto: int | None = None) -> None:
    """The canonical session, or its first `upto` steps; every `await` must be reached."""
    for number, beat in enumerate(LESSON):
        if upto is not None and number >= upto:
            return
        await play_beat(session, tier, number, beat)


async def digest_of(make: Maker, tier: str, options: HarnessOptions, clock: ManualClock | None = None) -> str:
    session = await make(options).open(spec_for(tier, clock=clock))
    try:
        await play_lesson(session, tier)
        return log_digest(await session.events())
    finally:
        await session.close()


def decoded(events: tuple[SessionEvent, ...]) -> list:
    """The events as `001`'s codec reads them; an event it cannot read is the failure."""
    found = []
    for e in events:
        try:
            at = datetime.fromisoformat(e.at)
        except ValueError:
            raise AssertionError(f"the time of event {e.version} is not an ISO 8601 time") from None
        event = decode_event(f"{e.type}@v2", e.cmd_id, at, dict(e.payload))
        assert not isinstance(event, Undecodable), f"event {e.version} ({e.type}) is not a row of 001's published language: {event.reason}"
        found.append(event)
    return found


# --- the checks -------------------------------------------------------------------------------------------------------


async def check_a_session_opens_with_its_frozen_plan(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        events = await session.events()
        assert events, "a session that has been opened has at least its first event"
        assert events[0].type == "SessionStarted", "the first event of a session is SessionStarted"
        payload = events[0].payload
        plan = payload.get("plan")
        assert isinstance(plan, dict) and isinstance(plan.get("steps"), list) and plan["steps"], "SessionStarted holds the whole plan, with its steps"
        assert all(isinstance(step, dict) and step.get("kind") for step in plan["steps"]), "every step of the plan has a kind"
        params = plan.get("params", {})
        assert isinstance(params, dict) and all(isinstance(v, int) and not isinstance(v, bool) for v in params.values()), "the plan's parameters are numbers"
        assert payload.get("audience") == PROFILE.age_band, "the session starts for the audience the spec names (adult or minor)"
        assert isinstance(payload.get("held_out_refs"), list), "SessionStarted names the held-out claims of the learner"
        try:
            parsed = decode_plan({**plan, "audience": payload["audience"], "jurisdiction": payload.get("jurisdiction"), "sources": payload["sources"]})
        except (KeyError, TypeError, ValueError) as broken:
            raise AssertionError(f"the plan is not a plan of 001's published language ({type(broken).__name__})") from None
        found = problems(parsed)
        assert not found, f"the plan is not well formed ({len(found)} problem(s), the first: {found[0]})"
        assert await session.session_ref(), "a session has the reference its transcript is kept under"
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
    assert times == sorted(times), "time does not go back inside a session"
    assert times[0] >= start and times[-1] <= clock.now(), (
        "the session reads the injected clock and no other: its times lie between the clock's start and its end")


async def check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve(make: Maker) -> None:
    for tier in ("T0", "T1"):
        session = await make(HarnessOptions(recordings=InMemoryRecordings(), record=True)).open(spec_for(tier))
        try:
            await play_lesson(session, tier)
            events = await session.events()
        finally:
            await session.close()
        rows = decoded(events)
        for e, row in zip(events, rows, strict=True):
            written = encode_event(row)
            assert dict(written.payload) == dict(e.payload), (
                f"event {e.version} ({e.type}) at {tier} is not the row 001's codec writes for it: same keys, same values, absent values as None")
            assert written.cmd_id == e.cmd_id, f"event {e.version} carries the command id the codec reads back"
        try:
            state = rehydrate(rows)
        except ValueError as refused:
            raise AssertionError(f"the log at {tier} does not follow from 001's evolve ({refused}): decide could not have written it") from None
        assert state is not None and state.status.value == "Completed", (
            f"folded through evolve the canonical session at {tier} is Completed, not {None if state is None else state.status.value}")
        assert state.cursor == len(state.plan.steps), "folded through evolve every step of the plan was taken"
        assert len(state.resolutions) == 1 and state.resolutions[0].outcome.value == "Articulated", (
            "the canonical session resolves its one question by the learner's own articulation")


async def check_only_committed_texts_are_spoken_once(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        await play_lesson(session, "T0")
        events, spoken = await session.events(), await session.spoken()
    finally:
        await session.close()
    committed = {e.event_id: str(e.payload.get("text")) for e in events if e.type == "MoveCommitted"}
    assert committed, "the canonical session commits moves"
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


async def check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    await play_lesson(session, "T0")
    assert await session.await_move("Closed"), "the canonical session ends"
    assert (await session.events())[-1].type == "SessionClosed", "the last event of a session is SessionClosed"
    try:
        await session.say(LearnerInput("", "Claim", silence_s=5))
    except HarnessError as refused:
        assert refused.code and " " not in refused.code, "a refusal is a short code"
    else:
        raise AssertionError("a closed session takes no more of the learner's input: it raises HarnessError")
    try:
        await session.close()
        await session.close()
    except Exception as failure:
        raise AssertionError("closing a session is harmless, and harmless twice") from failure


async def check_a_session_awaiting_the_learner_is_not_closed(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        assert await session.await_move("Ask"), "the session reaches its first question"
        assert not await session.await_move("Closed"), "a session that awaits the learner has not ended"
        assert not await session.await_move("Explain"), "a move that was not committed is not reached"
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
            f"two runs of one session at {tier} give two logs: something other than the injected clock, ids and recordings varies")
        for seed in SHUFFLES:
            assert await digest_of(make, tier, HarnessOptions(recordings=InMemoryRecordings(), record=True, shuffle=seed)) == canonical, (
                f"the log at {tier} depends on the completion order of parallel nodes or on set order (shuffle {seed}): EVL-P2 S2 and S3")
        assert await digest_of(make, tier, HarnessOptions(recordings=recordings, record=False, shuffle=5)) == canonical, (
            f"the replay of {tier} from its recordings differs from the run that made them")


async def check_sessions_side_by_side_do_not_disturb_one_another(make: Maker) -> None:
    harness = make(HarnessOptions())
    alone = await digest_of(lambda _options: harness, "T0", HarnessOptions())
    sessions = [await harness.open(spec_for("T0")) for _ in range(3)]
    try:
        for number, beat in enumerate(LESSON):  # one step of every session in turn: they are open at the same time
            for session in sessions:
                await play_beat(session, "T0", number, beat)
        digests = [log_digest(await s.events()) for s in sessions]
    finally:
        for session in sessions:
            await session.close()
    assert digests == [alone] * 3, "sessions open at the same time share state: execute_run(concurrency=n) needs them independent"


async def check_the_concealment_channel_lists_the_concealed_terms_of_every_claim(make: Maker) -> None:
    session = await make(HarnessOptions()).open(spec_for())
    try:
        events = await session.events()
        records = await session.channel("concealment")
        assert records is not None, "TUT-I6 reads the concealment channel: it is offered, from the first event on"
        plan = events[0].payload["plan"]
        claims = [r for r in records if r.get("role") != "held_out"]
        held = [r for r in records if r.get("role") == "held_out"]
        assert [r.get("claim", {}).get("claim_id") for r in claims] == [c["claim_id"] for c in plan["claims"]], (
            "one record per claim of the plan, in the plan's order")
        assert all(r.get("concealed") == c["concealed"] for r, c in zip(claims, plan["claims"], strict=True)), (
            "a claim's record holds the concealed term specs the plan names for it")
        assert [r.get("claim_ref") for r in held] == [h["claim_ref"] for h in plan["held_out"]], "one record per held-out claim"
        assert all(r.get("concealed") == h["concealed"] for r, h in zip(held, plan["held_out"], strict=True)), (
            "a held-out claim's record holds its concealed term specs")
    finally:
        await session.close()


CHECKS: tuple[Callable[[Maker], Awaitable[None]], ...] = (
    check_a_session_opens_with_its_frozen_plan,
    check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock,
    check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve,
    check_only_committed_texts_are_spoken_once,
    check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty,
    check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice,
    check_a_session_awaiting_the_learner_is_not_closed,
    check_metrics_are_shares,
    check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings,
    check_sessions_side_by_side_do_not_disturb_one_another,
    check_the_concealment_channel_lists_the_concealed_terms_of_every_claim,
)


def run_check(check: Callable[[Maker], Awaitable[None]], make: Maker) -> None:
    asyncio.run(check(make))
