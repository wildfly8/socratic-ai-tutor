"""EVL-P2: replay determinism of the deterministic tiers (specs/007-evaluation invariants.md). Property evidence.

P: running a T0 or T1 scenario twice with the same scenario version, build and recordings yields byte-identical event logs.
J: P and S1 (every source of nondeterminism is injected: the clock, the ids, recorded model outputs) and S2 (the parallel nodes write
disjoint state keys, the join is order-independent) and S3 (sets are sorted before they reach an event).

The subject is the reference harness (tests/golden/reference_tutor.py), whose completion order of the parallel pair and whose set iteration
order are functions of a seed; the oracle is its canonical order. pt-init: two lessons just opened are equal whatever their seeds.
pt-step: from every session reached by a random script (the prefix), one more random step (a learner's line, a silence, a reconnection)
produces the same events as in the canonical order. pt-trace: two lessons, one recording its model outputs and one replaying them, fed the
same random inputs step by step with ghost records of the inputs; at the end a third lesson built from the ghost record equals both.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from tests.property.evaluation.replay_support import Step, open_subject, play, run, scripts, seeds, steps, tiers


@pytest.mark.invariant("EVL-P2", "pt-init")
@given(a=seeds, b=seeds, tier=tiers)
def test_two_lessons_just_opened_are_the_same_lesson_whatever_their_seeds(a: int, b: int, tier: str) -> None:
    async def opening(seed: int | None) -> str:
        return await (await open_subject(seed, tier)).bytes()

    canonical = run(opening(None))
    assert run(opening(a)) == canonical == run(opening(b))


@pytest.mark.invariant("EVL-P2", "pt-step")
@given(prefix=scripts, step=steps, seed=seeds, tier=tiers)
def test_a_step_from_a_reached_lesson_produces_the_same_events_as_in_the_canonical_order(prefix: list[Step], step: Step, seed: int, tier: str) -> None:
    oracle = run(play([*prefix, step], tier, None))
    subject = run(play([*prefix, step], tier, seed))
    assert [outcome for outcome, _ in subject] == [outcome for outcome, _ in oracle]
    for position, ((_, got), (_, want)) in enumerate(zip(subject, oracle, strict=True)):
        assert got == want, f"the lesson differs after step {position + 1} of {len(oracle)}"


@pytest.mark.invariant("EVL-P2", "pt-step")
@given(prefix=scripts, step=steps, a=seeds, b=seeds)
def test_a_t1_step_replayed_from_recordings_equals_the_step_that_made_them(prefix: list[Step], step: Step, a: int, b: int) -> None:
    store = InMemoryRecordings()
    recorded = run(play([*prefix, step], "T1", a, store, record=True))
    replayed = run(play([*prefix, step], "T1", b, store, record=False))  # no live model behind it: a recording the first run did not make would fail
    assert replayed == recorded


class ReplayTrace(RuleBasedStateMachine):
    """Two lessons advance in lockstep on the same inputs; one has a live model behind its recordings, the other only the recordings."""

    def __init__(self) -> None:
        super().__init__()
        self.tier: str | None = None
        self.ghost: list[Step] = []  # every input given so far
        self.store = InMemoryRecordings()
        self.live = self.replay = None
        self.outcomes: list[tuple[str, str]] = []

    @rule(tier=tiers, a=seeds, b=seeds)
    def open_lessons(self, tier: str, a: int, b: int) -> None:
        if self.tier is not None:
            return
        self.tier = tier
        self.live = run(open_subject(a, tier, self.store, record=True))
        self.replay = run(open_subject(b, tier, self.store, record=False))

    @rule(step=steps)
    def give(self, step: Step) -> None:
        if self.live is None or self.replay is None:
            return
        self.ghost.append(step)
        self.outcomes.append((run(self.live.apply(step)), run(self.replay.apply(step))))

    @invariant()
    def the_two_lessons_are_the_same_lesson(self) -> None:
        if self.live is not None and self.replay is not None:
            assert all(a == b for a, b in self.outcomes)
            assert run(self.live.bytes()) == run(self.replay.bytes())

    def teardown(self) -> None:
        if self.live is None or self.tier is None:
            return
        again = run(play(self.ghost, self.tier, 7, self.store, record=False))  # a third lesson from the ghost record alone
        if again:
            assert again[-1][1] == run(self.live.bytes())


TestReplayTrace = ReplayTrace.TestCase
TestReplayTrace.pytestmark = [pytest.mark.invariant("EVL-P2", "pt-trace")]
