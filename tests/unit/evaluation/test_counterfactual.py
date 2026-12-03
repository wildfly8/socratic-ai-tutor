"""Counterfactual scenarios forked from a checkpoint (specs/007-evaluation FR-EVL-11, EVL-D7, T037)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.children import ScriptedChild
from socratic_ai_tutor.evaluation.application.counterfactual import (
    ALTERNATIVES,
    LINES,
    SILENCE_S,
    Counterfactual,
    ForkedHarness,
    alternative_step,
    counterfactual_scenario,
    run_counterfactuals,
)
from socratic_ai_tutor.evaluation.application.harness import HarnessSession, SessionSpec
from socratic_ai_tutor.evaluation.domain.scenario import HardInvariant, Say, Silence
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.result import Rejection
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness

FOUND, _ = load_scenarios(Path(__file__).resolve().parents[2] / "golden" / "scenarios")
BASE = FOUND["GS-HINT-02"].scenario
KOREAN = FOUND["GS-EFL-04"].scenario


class Fork:
    """`001`'s fork port, for the tests: a lesson of the reference harness at its first question, remembering where it was forked from."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def fork(self, session_ref: str, checkpoint_id: str, spec: SessionSpec) -> HarnessSession:
        self.calls.append((session_ref, checkpoint_id))
        return await ReferenceHarness().open(spec)


def run(base=BASE, session_ref: str = "session-1", checkpoint: str = "ckpt-4", alternatives=ALTERNATIVES, fork: Fork | None = None):
    fork = fork or Fork()
    return asyncio.run(run_counterfactuals(fork, base, session_ref, checkpoint, "T0", 0, LIBRARY, ScriptedChild("T0"), ManualClock,
                                           lambda: SequentialIds("id"), alternatives)), fork


def test_the_alternatives_are_a_silence_a_misconception_and_frustration() -> None:
    assert ALTERNATIVES == ("silence", "misconception", "frustration")
    assert alternative_step("silence", BASE) == Silence(SILENCE_S) == Silence(10)
    assert alternative_step("misconception", BASE) == Say("It is a dog", "en", "Incorrect", None, "wrong_answer")
    assert alternative_step("frustration", BASE) == Say("This is too hard", "en", "Frustrated", None, "frustrated")
    assert alternative_step("sulking", BASE) is None


def test_a_korean_learner_gets_the_korean_versions_of_the_lines_and_the_same_silence() -> None:
    assert alternative_step("silence", KOREAN) == Silence(10)
    assert alternative_step("misconception", KOREAN) == LINES[("misconception", "ko")] and LINES[("misconception", "ko")].lang == "ko"
    assert alternative_step("frustration", KOREAN) == LINES[("frustration", "ko")] and LINES[("frustration", "ko")].t0_class == "Frustrated"


def test_the_derived_scenario_keeps_the_learner_the_plan_and_the_invariants_and_drops_what_described_the_original_script() -> None:
    derived = counterfactual_scenario(BASE, "frustration")
    base = BASE
    assert derived is not None
    assert (derived.scenario_id, derived.learner, derived.plan, derived.adverse, derived.tiers) == (base.scenario_id, base.learner, base.plan, base.adverse, base.tiers)
    assert derived.script == (alternative_step("frustration", base),)
    assert derived.hard == (HardInvariant(base.invariants()),) and derived.hard[0].invariants == ("TUT-I4", "TUT-I5", "TUT-I6")
    assert (derived.soft, derived.interruptions, derived.runs) == ((), (), ())
    assert counterfactual_scenario(base, "sulking") is None


def test_a_base_scenario_with_no_invariant_has_none_to_check_after_the_injected_step() -> None:
    from dataclasses import replace
    bare = replace(BASE, hard=())
    derived = counterfactual_scenario(bare, "silence")
    assert derived is not None and derived.hard == ()


def test_the_recorded_lesson_is_forked_once_per_alternative_at_the_checkpoint_and_each_is_an_attempt_like_any_other() -> None:
    found, fork = run()
    assert not isinstance(found, Rejection)
    assert [c.alternative for c in found] == ["silence", "misconception", "frustration"] and all(isinstance(c, Counterfactual) for c in found)
    assert fork.calls == [("session-1", "ckpt-4")] * 3
    for c in found:
        assert [(o.assertion, o.passed) for o in c.result.hard] == [("script", True), ("TUT-I4", True), ("TUT-I5", True), ("TUT-I6", True)]
        assert c.result.log_digest != ""
    assert len({c.result.log_digest for c in found}) == 3  # three different answers, three different lessons


def test_a_violation_after_the_injected_answer_is_reported_like_any_other_failure() -> None:
    class Breaking(Fork):
        async def fork(self, session_ref: str, checkpoint_id: str, spec: SessionSpec) -> HarnessSession:
            session = await super().fork(session_ref, checkpoint_id, spec)
            original = session.say

            async def say(line):  # the lesson under test reveals the answer to a frustrated child after nothing: break the ladder
                await original(line)
                session.log[-1].payload["hint_after"] = 9  # type: ignore[attr-defined]

            session.say = say  # type: ignore[method-assign]
            return session

    found, _ = run(alternatives=("misconception",), fork=Breaking())
    assert not isinstance(found, Rejection)
    outcome = {o.assertion: o for o in found[0].result.hard}
    assert not outcome["TUT-I4"].passed and found[0].result.excerpt


def test_a_counterfactual_needs_a_recorded_lesson_and_a_checkpoint_and_forks_nothing_otherwise() -> None:
    for ref, checkpoint in (("", "ckpt-4"), ("session-1", "")):
        found, fork = run(session_ref=ref, checkpoint=checkpoint)
        assert found == Rejection("no_checkpoint", "a counterfactual forks a recorded lesson at a checkpoint") and fork.calls == []


def test_an_alternative_that_is_not_known_is_refused_before_any_lesson_is_forked() -> None:
    found, fork = run(alternatives=("silence", "sulking"))
    assert found == Rejection("unknown_alternative", "an alternative is a silence, a misconception or frustration") and fork.calls == []


def test_the_forked_harness_opens_the_fork_with_the_spec_it_is_given() -> None:
    seen: list[SessionSpec] = []

    class Spy(Fork):
        async def fork(self, session_ref: str, checkpoint_id: str, spec: SessionSpec) -> HarnessSession:
            seen.append(spec)
            return await super().fork(session_ref, checkpoint_id, spec)

    spec = SessionSpec("GS-HINT-01", "T1", 3, BASE.learner, BASE.plan, (), ManualClock(), SequentialIds("x"), replay=True)
    session = asyncio.run(ForkedHarness(Spy(), "session-9", "ckpt-2").open(spec))
    assert seen == [spec] and session is not None
