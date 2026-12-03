"""The scores a run accepts (specs/007-evaluation EVL-I2, EVL-I4 S1): a score is a rubric criterion or a judged metric with a value in its range,
of a transcript the run recorded, from a judge whose configuration the run pins or from a named educator; anything else is refused whole, with the
reason that tells the caller what to change."""

from __future__ import annotations

import math

import pytest

from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import accepted, apply_all, frozen_judge, passing_run

TRANSCRIPT = "sess-0"


def judged_run() -> EvaluationRun:
    """A run with T2 transcripts `sess-0` to `sess-19`, no score yet, and one pinned judge for criterion 1."""
    return passing_run(scored=False, signed=False, judges=[frozen_judge(1)])


def refusal(*scores: Score) -> Rejection | tuple[object, ...]:
    return judged_run().decide(AttachScores(scores))


def educator(name: str, value: float, transcript: str = TRANSCRIPT, reviewer: str | None = "educator-1", config: str | None = None) -> Score:
    return Score(transcript, name, value, "educator", config, reviewer)


@pytest.mark.parametrize(("score", "code", "message"), [
    (educator("rubric.6", 3.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("rubric.0", 3.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("rubric.10", 3.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("Rubric.1", 3.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("judge.", 1.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("judge.Hint", 1.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("hint", 1.0), "bad_score_name", "a score is a rubric criterion or a judged metric"),
    (educator("rubric.1", 0.99), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("rubric.1", 4.01), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("rubric.1", math.nan), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("rubric.1", math.inf), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("judge.hint_escalation", -0.01), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("judge.hint_escalation", 1.01), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("judge.hint_escalation", 3.0), "bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1"),
    (educator("rubric.1", 3.0, transcript="sess-99"), "unknown_transcript", "a score belongs to a transcript of a recorded attempt"),
    (educator("rubric.1", 3.0, transcript=""), "unknown_transcript", "a score belongs to a transcript of a recorded attempt"),
    (educator("rubric.1", 3.0, reviewer=None), "bad_educator_score", "an educator's score names the reviewer and no configuration"),
    (educator("rubric.1", 3.0, reviewer="Not A Name"), "bad_educator_score", "an educator's score names the reviewer and no configuration"),
    (educator("rubric.1", 3.0, config="a" * 64), "bad_educator_score", "an educator's score names the reviewer and no configuration"),
    (Score(TRANSCRIPT, "rubric.1", 3.0, "judge", "f" * 64), "unpinned_judge", "a judge's score carries the hash of a configuration the run pins"),
    (Score(TRANSCRIPT, "rubric.1", 3.0, "judge", None), "unpinned_judge", "a judge's score carries the hash of a configuration the run pins"),
    (Score(TRANSCRIPT, "rubric.1", 3.0, "model"), "bad_source", "a score comes from a judge or an educator"),
    (Score(TRANSCRIPT, "rubric.1", 3.0, ""), "bad_source", "a score comes from a judge or an educator"),
])
def test_a_score_that_breaks_a_rule_is_refused_with_the_rule_it_broke(score: Score, code: str, message: str) -> None:
    assert refusal(score) == Rejection(code, message)


def test_a_judge_score_carries_the_hash_a_run_pins_and_no_reviewer() -> None:
    run = judged_run()
    pinned = run.judges[0].hash
    assert accepted(run.decide(AttachScores((Score(TRANSCRIPT, "rubric.1", 3.0, "judge", pinned),)))) != ()
    named = Score(TRANSCRIPT, "rubric.1", 3.0, "judge", pinned, "educator-1")
    assert run.decide(AttachScores((named,))) == Rejection("unpinned_judge", "a judge's score carries the hash of a configuration the run pins")


def test_the_ends_of_every_range_are_accepted() -> None:
    run = judged_run()
    scores = (educator("rubric.1", 1.0), educator("rubric.5", 4.0), educator("rubric.3", 2.5), educator("judge.hint_escalation", 0.0),
              educator("judge.hint_escalation", 1.0), educator("judge.a1_b2", 0.5), educator("rubric.1", 4))
    (event,) = accepted(run.decide(AttachScores(scores)))
    assert event.type == "ScoresAttached" and len(event.data["scores"]) == 7
    assert [s["name"] for s in event.data["scores"]] == [s.name for s in scores]


def test_one_bad_score_refuses_the_whole_command_and_the_first_bad_one_names_the_reason() -> None:
    run = judged_run()
    good, bad_value, bad_name = educator("rubric.1", 3.0), educator("rubric.1", 9.0), educator("nonsense", 1.0)
    assert run.decide(AttachScores((good, bad_value, bad_name))) == Rejection("bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1")
    assert run.decide(AttachScores((good, bad_name, bad_value))) == Rejection("bad_score_name", "a score is a rubric criterion or a judged metric")
    assert apply_all(run, accepted(run.decide(AttachScores((good,))))).scores == (good,)
    assert run.scores == ()  # a refusal attaches nothing


def test_a_command_with_no_score_attaches_an_empty_set() -> None:
    (event,) = accepted(judged_run().decide(AttachScores(())))
    assert event.type == "ScoresAttached" and event.data["scores"] == []
