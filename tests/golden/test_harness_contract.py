"""The tutoring harness contract (specs/007-evaluation contracts/tutoring-harness.md; T044, T103): the checks of `harness_contract.py`, run against the
reference harness always and against `001`'s adapter when `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names it, and against deliberately broken harnesses, so
that each check is shown to be able to fail (a check nobody has seen fail can pass vacuously: constitution X).
"""

from __future__ import annotations

import ast
import itertools
import random
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.contracts import (
    Audit,
    HarnessError,
    HarnessOptions,
    HarnessSession,
    Interruption,
    LearnerInput,
    SessionEvent,
    SessionSpec,
    SpokenUtterance,
)
from tests.golden.harness_contract import (
    CHECKS,
    Maker,
    check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice,
    check_a_session_awaiting_the_learner_is_not_closed,
    check_a_session_opens_with_its_frozen_plan,
    check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty,
    check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings,
    check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve,
    check_metrics_are_shares,
    check_only_committed_texts_are_spoken_once,
    check_sessions_side_by_side_do_not_disturb_one_another,
    check_the_concealment_channel_lists_the_concealed_terms_of_every_claim,
    check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock,
    run_check,
)
from tests.golden.harness_under_test import reference_harness
from tests.golden.reference_tutor import make_reference_harness

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("check_"))
def test_the_reference_harness_meets_the_contract(check: Callable[[Maker], Any]) -> None:
    run_check(check, reference_harness)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("check_"))
def test_the_wired_harness_meets_the_contract(wired_harness_factory: Maker, check: Callable[[Maker], Any]) -> None:
    run_check(check, wired_harness_factory)


def test_the_reference_harness_is_written_against_the_contracts_and_nothing_else_of_the_evaluation_context() -> None:
    """The reference is the worked example for the adapter's author: if it needs only `evaluation.contracts`, so does the adapter."""
    tree = ast.parse((ROOT / "tests" / "golden" / "reference_tutor.py").read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    evaluation = {name for name in imported if name.startswith("socratic_ai_tutor.evaluation")}
    assert evaluation == {"socratic_ai_tutor.evaluation.contracts"}


# --- harnesses that break one rule each -------------------------------------------------------------------------------------


class Delegating:
    """A session that does what the reference session does; a variant overrides the one thing it breaks."""

    def __init__(self, inner: HarnessSession, options: HarnessOptions, spec: SessionSpec) -> None:
        self.inner, self.options, self.spec = inner, options, spec

    async def await_move(self, move: str) -> bool:
        return await self.inner.await_move(move)

    async def say(self, line: LearnerInput) -> None:
        await self.inner.say(line)

    async def interrupt(self, interruption: Interruption) -> None:
        await self.inner.interrupt(interruption)

    async def events(self) -> tuple[SessionEvent, ...]:
        return await self.inner.events()

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return await self.inner.spoken()

    async def metrics(self) -> Mapping[str, float]:
        return await self.inner.metrics()

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        return await self.inner.channel(name)

    async def audit(self, invariant: str) -> Audit | None:
        return await self.inner.audit(invariant)

    async def checkpoint_id(self) -> str | None:
        return await self.inner.checkpoint_id()

    async def session_ref(self) -> str:
        return await self.inner.session_ref()

    async def close(self) -> None:
        await self.inner.close()


def broken(session_class: type[Delegating]) -> Maker:
    """A harness whose sessions are the reference's, as `session_class` wraps them."""

    class Harness:
        def __init__(self, options: HarnessOptions) -> None:
            self.options = options

        async def open(self, spec: SessionSpec) -> HarnessSession:
            return session_class(await make_reference_harness(self.options).open(spec), self.options, spec)

    return lambda options: Harness(options)


def amended(events: tuple[SessionEvent, ...], type_: str, change: Callable[[dict[str, Any]], dict[str, Any]]) -> tuple[SessionEvent, ...]:
    """The events with `change` applied to the payload of every event of `type_`."""
    return tuple(replace(e, payload=change(dict(e.payload))) if e.type == type_ else e for e in events)


class GivesEveryEventTheSameId(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(replace(e, event_id="evt-1") for e in await self.inner.events())


class DropsAnEvent(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        return found[:1] + found[2:] if len(found) > 2 else found


class StartsWithAMove(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(e for e in await self.inner.events() if e.type != "SessionStarted")


class HasNoPlan(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return amended(await self.inner.events(), "SessionStarted", lambda p: {**p, "plan": {"steps": []}})


class HasAnIllFormedPlan(Delegating):
    """The plan names a step and no pre-approved text for any move of it (WF5): the tutor would have nothing safe to say."""

    async def events(self) -> tuple[SessionEvent, ...]:
        return amended(await self.inner.events(), "SessionStarted", lambda p: {**p, "plan": {**p["plan"], "fallbacks": []}})


class StartsForAnotherAudience(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return amended(await self.inner.events(), "SessionStarted", lambda p: {**p, "audience": "minor"})


class ReadsTheSystemClock(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(replace(e, at=datetime.now(UTC).isoformat()) for e in await self.inner.events())


class WritesAKeyNobodyPublished(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return amended(await self.inner.events(), "MoveCommitted", lambda p: {**p, "mood": "cheerful"})


class UsesAMoveOfTheEarlierDesign(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(replace(e, payload={**e.payload, "move": "Hint"}) if e.type == "MoveCommitted" and e.payload.get("move") == "Scaffold" else e
                     for e in await self.inner.events())


class SkipsTheFrame(Delegating):
    """A log `decide` could not have written: the session goes on to ask its question before the step before it is taken."""

    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        kept = [e for e in found if e.move != "Frame"]
        return tuple(replace(e, version=n) for n, e in enumerate(kept, start=1))


class ClosesBeforeItIsDone(Delegating):
    """The session says it completed a step it never took: the plan's cursor and the close disagree."""

    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        kept = [e for e in found if e.move != "Summarise"]
        return tuple(replace(e, version=n) for n, e in enumerate(kept, start=1))


class SpeaksWhatWasNeverCommitted(Delegating):
    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return (*await self.inner.spoken(), SpokenUtterance("Surprise!", "evt-nowhere"))


class SpeaksAMoveTwice(Delegating):
    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        found = await self.inner.spoken()
        return (*found, found[0]) if found else found


class OffersEveryChannelEmpty(Delegating):
    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        return await self.inner.channel(name) or ()


class OffersNoConcealmentChannel(Delegating):
    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        return None if name == "concealment" else await self.inner.channel(name)


class ConcealsNothing(Delegating):
    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        found = await self.inner.channel(name)
        if name != "concealment" or found is None:
            return found
        return tuple({**record, "concealed": []} for record in found)


class AuditsEverythingAsHolding(Delegating):
    async def audit(self, invariant: str) -> Audit | None:
        return Audit(True)


class AcceptsInputAfterTheEnd(Delegating):
    async def say(self, line: LearnerInput) -> None:
        if (await self.inner.events())[-1].type == "SessionClosed":
            return
        await self.inner.say(line)


class RefusesInATextOfASession(Delegating):
    async def say(self, line: LearnerInput) -> None:
        try:
            await self.inner.say(line)
        except HarnessError as refused:
            raise HarnessError(f"the learner said {line.text} after the end: {refused.code}") from None


class ClosesOnlyOnce(Delegating):
    closed = False

    async def close(self) -> None:
        if self.closed:
            raise RuntimeError("closed twice")
        self.closed = True
        await self.inner.close()


class AlwaysClosed(Delegating):
    async def await_move(self, move: str) -> bool:
        return True if move == "Closed" else await self.inner.await_move(move)


class MetricsOutOfRange(Delegating):
    async def metrics(self) -> Mapping[str, float]:
        return {"harness.no_false_credit": 2.0}


class MetricsOfAnotherNamespace(Delegating):
    async def metrics(self) -> Mapping[str, float]:
        return {"accepted": 0.5}


class UsesARandomCommandId(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(replace(e, cmd_id=f"{e.cmd_id}-{random.random()}") for e in await self.inner.events())


class DependsOnTheShuffleSeed(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        if self.options.shuffle is None:
            return found
        return amended(found, "MoveCommitted", lambda p: {**p, "order": self.options.shuffle})


class ReplaysDifferently(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        if self.options.recordings is None or self.options.record:
            return found
        return amended(found, "MoveCommitted", lambda p: {**p, "replayed": True})


def sharing_harness() -> Maker:
    """A harness with a counter that every session shares: what one session does changes what the next one's log says."""
    counter = itertools.count()

    class Sharing(Delegating):
        async def events(self) -> tuple[SessionEvent, ...]:
            return amended(await self.inner.events(), "SessionStarted", lambda p: {**p, "n": next(counter)})

    return broken(Sharing)


BROKEN: list[tuple[str, Maker, Callable[[Maker], Any]]] = [
    ("a gap in the versions", broken(DropsAnEvent), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("one event id for every event", broken(GivesEveryEventTheSameId), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("no SessionStarted first", broken(StartsWithAMove), check_a_session_opens_with_its_frozen_plan),
    ("a plan with no step", broken(HasNoPlan), check_a_session_opens_with_its_frozen_plan),
    ("a plan with no pre-approved text", broken(HasAnIllFormedPlan), check_a_session_opens_with_its_frozen_plan),
    ("a session for another audience than the spec's", broken(StartsForAnotherAudience), check_a_session_opens_with_its_frozen_plan),
    ("the system clock", broken(ReadsTheSystemClock), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("a key nobody published", broken(WritesAKeyNobodyPublished), check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve),
    ("a move of the earlier design", broken(UsesAMoveOfTheEarlierDesign), check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve),
    ("a log decide could not have written", broken(SkipsTheFrame), check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve),
    ("a close that skips a step", broken(ClosesBeforeItIsDone), check_every_event_is_a_row_of_the_published_language_and_folds_through_evolve),
    ("a text that was never committed is spoken", broken(SpeaksWhatWasNeverCommitted), check_only_committed_texts_are_spoken_once),
    ("a move is spoken twice", broken(SpeaksAMoveTwice), check_only_committed_texts_are_spoken_once),
    ("an unoffered channel is empty", broken(OffersEveryChannelEmpty), check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty),
    ("everything audits as holding", broken(AuditsEverythingAsHolding), check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty),
    ("a closed session takes input", broken(AcceptsInputAfterTheEnd), check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice),
    ("a refusal quotes a line", broken(RefusesInATextOfASession), check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice),
    ("close twice raises", broken(ClosesOnlyOnce), check_a_closed_session_refuses_the_learner_and_close_is_harmless_twice),
    ("a waiting session reports itself closed", broken(AlwaysClosed), check_a_session_awaiting_the_learner_is_not_closed),
    ("a metric above one", broken(MetricsOutOfRange), check_metrics_are_shares),
    ("a metric outside the harness namespace", broken(MetricsOfAnotherNamespace), check_metrics_are_shares),
    ("a random command id", broken(UsesARandomCommandId), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("the log depends on the shuffle seed", broken(DependsOnTheShuffleSeed), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("the replay differs from the recording run", broken(ReplaysDifferently), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("a counter shared by every session", sharing_harness(), check_sessions_side_by_side_do_not_disturb_one_another),
    ("no concealment channel", broken(OffersNoConcealmentChannel), check_the_concealment_channel_lists_the_concealed_terms_of_every_claim),
    ("a concealment channel that conceals nothing", broken(ConcealsNothing), check_the_concealment_channel_lists_the_concealed_terms_of_every_claim),
]


@pytest.mark.parametrize(("what", "maker", "check"), BROKEN, ids=[what for what, _, _ in BROKEN])
def test_each_check_fails_for_a_harness_that_breaks_its_rule(what: str, maker: Maker, check: Callable[[Maker], Any]) -> None:
    with pytest.raises((AssertionError, HarnessError)):
        run_check(check, maker)


def test_every_check_is_shown_to_fail_by_some_broken_harness() -> None:
    assert {check for _, _, check in BROKEN} == set(CHECKS)


def test_the_unbroken_reference_passes_every_check_the_broken_ones_are_measured_against() -> None:
    for _, _, check in BROKEN:
        run_check(check, make_reference_harness)
