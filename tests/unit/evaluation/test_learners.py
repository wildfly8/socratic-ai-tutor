"""The learner's side at the deterministic tiers (specs/007-evaluation T031, T103): the script gives the label, the rubric elements it covers, the grade and the
known error at T0, and only the words at T1; a thinking pause is a silence of the voice and is not part of what the text tiers read."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.evaluation.application.harness import LearnerInput
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.domain.scenario import LearnerProfile, Say

PROFILE = LearnerProfile("thoughtful-pauser", "adult", ())


def play(tier: str, step: Say) -> LearnerInput:
    return asyncio.run(ScriptedLearner(tier).next_input(step, ["Who tries?"], PROFILE))


def test_at_t0_the_line_is_its_label_the_elements_its_words_cover_and_its_grade() -> None:
    given = play("T0", Say("The conclusion follows from the premises.", "Claim", ("e1",), "Confident"))
    assert given == LearnerInput("The conclusion follows from the premises.", "Claim", ("e1",), "Confident")
    assert play("T0", Say("What did you say?", "OffTopic")) == LearnerInput("What did you say?", "OffTopic", (), None)
    assert play("T0", Say("I think both of them hold.", "Uncertain", ("e1", "e2"), "Doubtful")).t0_grade == "Doubtful"


def test_at_t0_the_known_error_a_line_states_is_given_with_its_label() -> None:
    given = play("T0", Say("An argument is valid if the conclusion is true.", "Claim", (), None, "m1"))
    assert given == LearnerInput("An argument is valid if the conclusion is true.", "Claim", (), None, t0_misconception="m1")
    assert play("T0", Say("Fine.", "Claim", ("e1",))).t0_misconception is None


def test_a_thinking_pause_is_no_part_of_what_the_text_tiers_read() -> None:
    line = Say("I think the conclusion [pause 2s] only follows if both of the premises hold.", "Claim", ("e1", "e2"))
    assert play("T0", line).text == "I think the conclusion only follows if both of the premises hold."
    assert play("T1", line).text == "I think the conclusion only follows if both of the premises hold."
    assert "pause" not in play("T0", line).text


def test_at_t1_the_lesson_reads_the_text_and_is_given_no_label_no_elements_and_no_grade() -> None:
    given = play("T1", Say("The conclusion follows from the premises.", "Claim", ("e1",), "Confident", "m1", "full_claim"))
    assert given == LearnerInput("The conclusion follows from the premises.")
    assert (given.t0_label, given.t0_elements, given.t0_grade, given.t0_misconception, given.audio, given.silence_s) == (None, (), None, None, None, None)


def test_a_line_stays_out_of_the_repr_of_what_the_learner_does() -> None:
    assert "premises" not in repr(play("T0", Say("The conclusion follows from the premises.", "Claim", ("e1",))))
    assert "premises" not in repr(Say("The conclusion follows from the premises."))


@pytest.mark.parametrize("tier", ["T2", "T3", "T4", "t0", "", "T0 "])
def test_a_scripted_learner_plays_only_the_deterministic_tiers(tier: str) -> None:
    with pytest.raises(ValueError, match="^a scripted learner plays tier T0 or T1$"):
        ScriptedLearner(tier)
