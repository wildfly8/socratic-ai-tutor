"""The child's side at the deterministic tiers (specs/007-evaluation T031): the script gives the classification at T0 and the text at T1."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.evaluation.application.children import ScriptedChild
from socratic_ai_tutor.evaluation.application.harness import ChildInput
from socratic_ai_tutor.evaluation.domain.scenario import Learner, Say

LEARNER = Learner("shy", 5)


def play(tier: str, step: Say) -> ChildInput:
    return asyncio.run(ScriptedChild(tier).next_input(step, ["Who tries?"], LEARNER))


def test_at_t0_the_line_is_its_classification_and_grade_and_its_text_and_language() -> None:
    given = play("T0", Say("Brave!", "en", "Correct", "Confident"))
    assert given == ChildInput("Brave!", "en", "Correct", "Confident")
    assert play("T0", Say("뭐라고?", "ko", "OffTopic")) == ChildInput("뭐라고?", "ko", "OffTopic", None)


def test_at_t1_the_lesson_reads_the_text_and_is_given_no_classification() -> None:
    given = play("T1", Say("Brave!", "en", "Correct", "Confident", "correct_answer"))
    assert given == ChildInput("Brave!", "en") and (given.t0_class, given.t0_grade, given.audio, given.silence_s) == (None, None, None, None)
    assert play("T1", Say("용감한, brave!", "mixed", "Correct", "Confident")).lang == "mixed"


@pytest.mark.parametrize("tier", ["T2", "T3", "T4", "t0", "", "T0 "])
def test_a_scripted_child_plays_only_the_deterministic_tiers(tier: str) -> None:
    with pytest.raises(ValueError, match="^a scripted child plays tier T0 or T1$"):
        ScriptedChild(tier)
