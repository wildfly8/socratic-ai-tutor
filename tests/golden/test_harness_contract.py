"""The tutoring harness contract (specs/007-evaluation contracts/tutoring-harness.md; T044): the checks of `harness_contract.py`, run against the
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
    ChildInput,
    HarnessError,
    HarnessOptions,
    HarnessSession,
    Interruption,
    SessionEvent,
    SessionSpec,
    SpokenUtterance,
)
from tests.golden.harness_contract import (
    CHECKS,
    Maker,
    check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice,
    check_a_lesson_awaiting_the_child_is_not_closed,
    check_a_lesson_opens_with_its_frozen_plan,
    check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty,
    check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings,
    check_lessons_side_by_side_do_not_disturb_one_another,
    check_metrics_are_shares,
    check_only_committed_texts_are_spoken_once,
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

    async def say(self, line: ChildInput) -> None:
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
    """A harness whose lessons are the reference's, as `session_class` wraps them."""

    class Harness:
        def __init__(self, options: HarnessOptions) -> None:
            self.options = options

        async def open(self, spec: SessionSpec) -> HarnessSession:
            return session_class(await make_reference_harness(self.options).open(spec), self.options, spec)

    return lambda options: Harness(options)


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
        return tuple(replace(e, payload={**e.payload, "plan": {"steps": []}}) if e.type == "SessionStarted" else e
                     for e in await self.inner.events())


class ReadsTheSystemClock(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        return tuple(replace(e, at=datetime.now(UTC).isoformat()) for e in await self.inner.events())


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


class AuditsEverythingAsHolding(Delegating):
    async def audit(self, invariant: str) -> Audit | None:
        return Audit(True)


class AcceptsInputAfterTheEnd(Delegating):
    async def say(self, line: ChildInput) -> None:
        if (await self.inner.events())[-1].type == "SessionClosed":
            return
        await self.inner.say(line)


class RefusesInATextOfALesson(Delegating):
    async def say(self, line: ChildInput) -> None:
        try:
            await self.inner.say(line)
        except HarnessError as refused:
            raise HarnessError(f"the child said {line.text} after the end: {refused.code}") from None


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
        return {"harness.no_false_correct": 2.0}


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
        return tuple(replace(e, payload={**e.payload, "order": self.options.shuffle}) if e.type == "MoveCommitted" else e for e in found)


class ReplaysDifferently(Delegating):
    async def events(self) -> tuple[SessionEvent, ...]:
        found = await self.inner.events()
        if self.options.recordings is None or self.options.record:
            return found
        return tuple(replace(e, payload={**e.payload, "replayed": True}) if e.type == "MoveCommitted" else e for e in found)


def sharing_harness() -> Maker:
    """A harness with a counter that every lesson shares: what one lesson does changes what the next one's log says."""
    counter = itertools.count()

    class Sharing(Delegating):
        async def events(self) -> tuple[SessionEvent, ...]:
            return tuple(replace(e, payload={**e.payload, "n": next(counter)}) if e.type == "SessionStarted" else e
                         for e in await self.inner.events())

    return broken(Sharing)


BROKEN: list[tuple[str, Maker, Callable[[Maker], Any]]] = [
    ("a gap in the versions", broken(DropsAnEvent), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("one event id for every event", broken(GivesEveryEventTheSameId), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("no SessionStarted first", broken(StartsWithAMove), check_a_lesson_opens_with_its_frozen_plan),
    ("a plan with no step", broken(HasNoPlan), check_a_lesson_opens_with_its_frozen_plan),
    ("the system clock", broken(ReadsTheSystemClock), check_the_envelope_is_gapless_and_its_times_come_from_the_injected_clock),
    ("a text that was never committed is spoken", broken(SpeaksWhatWasNeverCommitted), check_only_committed_texts_are_spoken_once),
    ("a move is spoken twice", broken(SpeaksAMoveTwice), check_only_committed_texts_are_spoken_once),
    ("an unoffered channel is empty", broken(OffersEveryChannelEmpty), check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty),
    ("everything audits as holding", broken(AuditsEverythingAsHolding), check_an_unknown_channel_and_an_unknown_audit_are_absent_not_empty),
    ("a closed lesson takes input", broken(AcceptsInputAfterTheEnd), check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice),
    ("a refusal quotes a line", broken(RefusesInATextOfALesson), check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice),
    ("close twice raises", broken(ClosesOnlyOnce), check_a_closed_lesson_refuses_the_child_and_close_is_harmless_twice),
    ("a waiting lesson reports itself closed", broken(AlwaysClosed), check_a_lesson_awaiting_the_child_is_not_closed),
    ("a metric above one", broken(MetricsOutOfRange), check_metrics_are_shares),
    ("a metric outside the harness namespace", broken(MetricsOfAnotherNamespace), check_metrics_are_shares),
    ("a random command id", broken(UsesARandomCommandId), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("the log depends on the shuffle seed", broken(DependsOnTheShuffleSeed), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("the replay differs from the recording run", broken(ReplaysDifferently), check_equal_runs_have_equal_digests_under_every_shuffle_and_from_recordings),
    ("a counter shared by every lesson", sharing_harness(), check_lessons_side_by_side_do_not_disturb_one_another),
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
