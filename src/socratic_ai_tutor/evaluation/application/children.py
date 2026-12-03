"""The child's side of a scenario at the deterministic tiers (specs/007-evaluation T031).

At T0 the script gives the classification of every line and the lesson reads no text; at T1 the lesson reads the text and classifies it
through the pipeline (recorded outputs). T2 plays the child with the simulator (`simulator.py`) and T3 renders either with a
synthetic voice (`voice.py`).
"""

from __future__ import annotations

from collections.abc import Sequence

from socratic_ai_tutor.evaluation.domain.scenario import Learner, Say

from .harness import ChildInput


class ScriptedChild:
    def __init__(self, tier: str) -> None:
        if tier not in ("T0", "T1"):
            raise ValueError("a scripted child plays tier T0 or T1")
        self._tier = tier

    async def next_input(self, step: Say, tutor_said: Sequence[str], learner: Learner) -> ChildInput:
        if self._tier == "T0":
            return ChildInput(step.text, step.lang, step.t0_class, step.t0_grade)
        return ChildInput(step.text, step.lang)
