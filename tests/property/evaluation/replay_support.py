"""What the replay evidence (EVL-P2) drives: lessons of a harness opened twice, fed the same child inputs, and compared byte for byte.

The subject is the `TutoringHarness` of `tests/golden/harness_under_test.py` built with `HarnessOptions(recordings, record, shuffle)`: the
reference harness of `tests/golden/reference_tutor.py` unless `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names `001-tutoring`'s adapter (a `HarnessFactory`),
in which case the same evidence runs against it. The reference's parallel nodes finish in an order that depends on `shuffle` and its sets
iterate in an order that depends on it (the stand-in for what two processes, two thread schedulers or two hash seeds do to a real lesson). The
oracle is the canonical order (`shuffle=None`): a lesson that depends on the order its parallel nodes complete in differs from it under some seed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.contracts import (
    Adverse,
    ChildInput,
    HarnessError,
    HarnessOptions,
    HarnessSession,
    Interruption,
    Learner,
    PlanRef,
    SessionSpec,
)
from socratic_ai_tutor.evaluation.domain.canonical import canonical_json
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.harness_under_test import harness_under_test

LEARNER = Learner("shy", 5)
PLAN = PlanRef("mvp", "A1", "pinned")
TIERS = ("T0", "T1")

T0_CLASSES = (("Correct", "Confident"), ("Correct", "Doubtful"), ("Incorrect", None), ("Partial", None), ("DontKnow", None),
              ("Frustrated", None), ("OffTopic", None), ("Silence", None), ("Incorrect", None), ("OffTopic", None))
T1_TEXTS = ("Brave!", "bwave", "Happy?", "I don't know", "too hard", "dog", "", "bravest", "Big?", "Scared?", "That is the answer")


@dataclass(frozen=True)
class Step:
    kind: str  # `say`, `silence` or `interrupt`
    index: int = 0  # which classification or text of the vocabulary
    seconds: int = 0

    def to_input(self, tier: str) -> ChildInput:
        if self.kind == "silence":
            return ChildInput(t0_class="Silence", silence_s=self.seconds)
        if tier == "T0":
            label, grade = T0_CLASSES[self.index % len(T0_CLASSES)]
            return ChildInput("x", "en", label, grade)
        return ChildInput(T1_TEXTS[self.index % len(T1_TEXTS)])


steps = st.one_of(
    st.builds(Step, st.just("say"), st.integers(0, 40)),
    st.builds(Step, st.just("silence"), seconds=st.sampled_from([5, 8, 31])),
    st.builds(Step, st.just("interrupt"), seconds=st.sampled_from([10, 45, 120])),
)
scripts = st.lists(steps, max_size=14)
seeds = st.integers(0, 2**16)
tiers = st.sampled_from(TIERS)


class Subject:
    """One lesson with its own injected clock and id generator, and what has happened to it so far."""

    def __init__(self, session: HarnessSession, tier: str) -> None:
        self.session, self.tier = session, tier

    async def apply(self, step: Step) -> str:
        """Do the step; the outcome is `ok` or the harness's error code (a closed lesson refuses the same way in both runs)."""
        try:
            if step.kind == "interrupt":
                await self.session.interrupt(Interruption("Ask", None, step.seconds, False))
            else:
                await self.session.say(step.to_input(self.tier))
        except HarnessError as problem:
            return problem.code
        return "ok"

    async def bytes(self) -> str:
        """The lesson as it is: its events, as canonical JSON (EVL-P2 P: byte-identical logs), and what was spoken."""
        events = [e.to_data() for e in await self.session.events()]
        spoken = [(s.text, s.event_id) for s in await self.session.spoken()]
        drafts = await self.session.channel("blocked_drafts")
        return canonical_json({"events": events, "spoken": spoken, "blocked_drafts": None if drafts is None else [dict(d) for d in drafts]})


async def open_subject(seed: int | None, tier: str, store: InMemoryRecordings | None = None, *, record: bool = False,
                       adverse: tuple[Adverse, ...] = ()) -> Subject:
    own = store is None  # a lesson on its own recordings records them as it goes
    options = HarnessOptions(recordings=(InMemoryRecordings() if store is None else store) if tier == "T1" else None, record=own or record,
                             shuffle=seed)
    spec = SessionSpec("GS-HINT-01", tier, 0, LEARNER, PLAN, adverse, ManualClock(), SequentialIds("id"), replay=tier == "T1")
    return Subject(await harness_under_test(options).open(spec), tier)


async def play(script: Iterable[Step], tier: str, seed: int | None, store: InMemoryRecordings | None = None, *, record: bool = False) -> list[tuple[str, str]]:
    """Run a script on a fresh lesson; after every step: the step's outcome and the lesson's bytes."""
    subject = await open_subject(seed, tier, store, record=record)
    trail: list[tuple[str, str]] = []
    for step in script:
        outcome = await subject.apply(step)
        trail.append((outcome, await subject.bytes()))
    return trail


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)
