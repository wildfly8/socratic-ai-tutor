"""The facilitation harness contract as checks (specs/007-evaluation contracts/facilitation-harness.md, T061): run against the reference room always,
against `011`'s adapter when `ARKACADEMY_GOLDEN_FACILITATION_HARNESS` names it (`module:attribute`, a function that returns a `FacilitationHarness`),
and against deliberately broken harnesses so that each check is shown able to fail."""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest

from arkacademy.evaluation.contracts import (
    FacilitationHarness,
    Fault,
    HarnessError,
    Known,
    Participant,
    PlanRef,
    RoomSessionSpec,
    TeacherSpec,
    Utter,
)
from arkacademy.evaluation.domain.canonical import canonical_json
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.golden.reference_room import ReferenceRoom

Maker = Callable[[], FacilitationHarness]
WORDS = "ZZ-synthetic-words-ZZ"


def spec(clock: Any = None) -> RoomSessionSpec:
    roster = (Participant("shy", "own", "granted", "ko", "emerging"), Participant("chatty", "own", "granted", "ko", "emerging"))
    return RoomSessionSpec("GS-GRP-00", "T0", 0, roster, PlanRef("group-mvp", "G1", "pinned"), TeacherSpec(True, True), (), clock or ManualClock(),
                           SequentialIds("id"))


def lesson(make: Maker) -> FacilitationHarness:
    h = make()
    h.start(spec())
    h.step(Utter("chatty", WORDS, "ko", Known("chatty", "Track", 0.95), 1.0))
    h.run_until(4.0)
    return h


def check_the_log_is_gapless_and_its_times_come_from_the_injected_clock(make: Maker) -> None:
    events = lesson(make).events()
    assert [e.version for e in events] == list(range(1, len(events) + 1)), "versions have a gap"
    times = [datetime.fromisoformat(e.at) for e in events]
    assert times == sorted(times) and times[-1] > times[0], "times do not come from the virtual clock"


def check_no_event_holds_a_childs_words(make: Maker) -> None:
    assert not any(WORDS in canonical_json(dict(e.payload)) for e in lesson(make).events()), "an event carries a child's words"
    assert not any(WORDS in s.text for s in lesson(make).spoken()), "Lumi repeated a child's words"


def check_an_absent_channel_or_audit_is_none_not_empty(make: Maker) -> None:
    h = lesson(make)
    assert h.channels().get("no_such_channel") is None and h.audits().get("NO-I0") is None, "absent was reported as empty"


def check_a_closed_class_refuses_the_room(make: Maker) -> None:
    h = lesson(make)
    h.close()
    h.close()
    with pytest.raises(HarnessError):
        h.step(Fault("overlap", None, 5.0))


def check_equal_runs_have_equal_logs(make: Maker) -> None:
    def digest() -> str:
        return canonical_json([[e.type, dict(e.payload), e.at] for e in lesson(make).events()])

    assert digest() == digest(), "two equal runs differ"


def check_a_crash_is_resumed_from_the_log(make: Maker) -> None:
    h = lesson(make)
    before = len(h.events())
    h.crash("floor.commit")
    resumed = h.resume()
    assert len(resumed) >= 1 and len(h.events()) == before + len(resumed) and h.events()[-1] == resumed[-1], "a resume left no trace in the log"


def check_a_real_clock_is_refused(make: Maker) -> None:
    class Wall:
        def now(self) -> datetime:
            return datetime.now().astimezone()

    h = make()
    with pytest.raises(HarnessError):
        h.start(spec(Wall()))
        h.run_until(5.0)


CHECKS = (check_the_log_is_gapless_and_its_times_come_from_the_injected_clock, check_no_event_holds_a_childs_words,
          check_an_absent_channel_or_audit_is_none_not_empty, check_a_closed_class_refuses_the_room, check_equal_runs_have_equal_logs,
          check_a_crash_is_resumed_from_the_log, check_a_real_clock_is_refused)


def wired() -> Maker | None:
    name = os.environ.get("ARKACADEMY_GOLDEN_FACILITATION_HARNESS")
    if not name:
        return None
    module, _, attribute = name.partition(":")
    return getattr(importlib.import_module(module), attribute)  # type: ignore[no-any-return]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("check_"))
def test_the_reference_room_meets_the_contract(check: Callable[[Maker], None]) -> None:
    check(ReferenceRoom)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("check_"))
def test_the_wired_facilitation_harness_meets_the_contract(check: Callable[[Maker], None]) -> None:
    make = wired()
    if make is None:
        pytest.skip("ARKACADEMY_GOLDEN_FACILITATION_HARNESS does not name 011's adapter yet")
    check(make)


# --- harnesses that break one rule each -------------------------------------------------------------------------------------


class Gappy(ReferenceRoom):
    def events(self) -> Any:
        return tuple(e for i, e in enumerate(super().events()) if i != 2)


class Chatty(ReferenceRoom):
    def _emit(self, type_: str, payload: dict[str, Any], *, same: bool = False) -> Any:
        if type_ == "SpeechObserved":
            payload = {**payload, "text": WORDS}
        return super()._emit(type_, payload, same=same)


class EmptyChannels(ReferenceRoom):
    def channels(self) -> Any:
        from arkacademy.evaluation.contracts import RoomChannels
        return RoomChannels({"no_such_channel": ()})


class WallClock(ReferenceRoom):
    def _to(self, minute: float) -> None:
        return None


@pytest.mark.parametrize(("maker", "check"), [
    (Gappy, check_the_log_is_gapless_and_its_times_come_from_the_injected_clock),
    (Chatty, check_no_event_holds_a_childs_words),
    (EmptyChannels, check_an_absent_channel_or_audit_is_none_not_empty),
    (WallClock, check_the_log_is_gapless_and_its_times_come_from_the_injected_clock),
])
def test_a_check_fails_for_a_harness_that_breaks_its_rule(maker: Maker, check: Callable[[Maker], None]) -> None:
    with pytest.raises(AssertionError):
        check(maker)
