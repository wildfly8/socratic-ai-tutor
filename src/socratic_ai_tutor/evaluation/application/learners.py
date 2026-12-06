"""The learner's side of a scenario at the deterministic tiers (specs/007-evaluation T031).

At T0 the script gives the label of every line and the rubric elements its words cover, and the session turns them into words an
accepted form of each element (the domain's term matcher then reads exactly those elements: `001` TUT-D18); at T1 the session reads
the text and classifies it through the pipeline (recorded outputs). T2 plays the learner with the simulator (`simulator.py`) and T3
renders either with a synthetic voice (`voice.py`). A thinking pause (`[pause Ns]`) is silence inside an utterance at T3 only: the
tiers that read text read the line without it.
"""

from __future__ import annotations

from collections.abc import Sequence

from socratic_ai_tutor.evaluation.domain.scenario import LearnerProfile, Say

from .harness import LearnerInput


class ScriptedLearner:
    def __init__(self, tier: str) -> None:
        if tier not in ("T0", "T1"):
            raise ValueError("a scripted learner plays tier T0 or T1")
        self._tier = tier

    async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
        if self._tier == "T0":
            return LearnerInput(step.spoken, step.t0_label, step.t0_elements, step.t0_grade, t0_misconception=step.t0_misconception)
        return LearnerInput(step.spoken)
