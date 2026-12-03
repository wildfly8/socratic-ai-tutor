"""T042, T077: the deterministic matcher and the evidence grade (FR-TUT-4, TUT-D7, TUT-D18, TUT-I7, constitution X)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.contracts import ItemRef, Pronunciation, PublishedItem
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.tutoring.application.matching import (
    BAND_APPROVED,
    BAND_EXACT,
    BAND_TOLERANT,
    BAND_WIDE,
    AsrHypothesis,
    Correct,
    ItemSpec,
    MatchConfig,
    NoMatch,
    match,
)
from socratic_ai_tutor.tutoring.domain import Grade

BRAVE = ItemSpec(("brave", "braver", "bravest"), ("brave", "브레이브"))
SURE, UNSURE = 0.9, 0.4


def heard(text: str, confidence: float = SURE) -> list[AsrHypothesis]:
    return [AsrHypothesis(RedactedText(text), confidence)]


@pytest.mark.parametrize(("text", "grade", "band", "score"), [
    ("Brave!", Grade.CONFIDENT, BAND_EXACT, 1.0),
    ("bravest", Grade.CONFIDENT, BAND_EXACT, 1.0),
    ("The little bird was brave", Grade.CONFIDENT, BAND_EXACT, 1.0),
    ("Bwave!", Grade.CONFIDENT, BAND_TOLERANT, 0.925),
    ("bravu", Grade.CONFIDENT, BAND_TOLERANT, 0.94),
    ("브레이브", Grade.CONFIDENT, BAND_APPROVED, 1.0),
    ("brive", Grade.DOUBTFUL, BAND_WIDE, 0.75),
])
def test_an_answer_that_says_the_word_is_correct_with_its_grade(text: str, grade: Grade, band: str, score: float) -> None:
    found = match(heard(text), BRAVE)
    assert isinstance(found, Correct)
    assert (found.grade, found.band) == (grade, band)
    assert found.score == pytest.approx(score)
    assert found.confidence == SURE


@pytest.mark.parametrize("text", ["Blah", "cave", "grave", "rave", "grab", "I like bread", "용감한", "Happy?", "I don't know", "dog"])
def test_an_answer_that_does_not_is_no_match(text: str) -> None:
    assert match(heard(text), BRAVE) == NoMatch(low_confidence=False)


def test_the_right_word_on_a_hypothesis_below_the_threshold_is_doubtful_never_confident() -> None:
    found = match(heard("Brave!", UNSURE), BRAVE)
    assert isinstance(found, Correct) and found.grade is Grade.DOUBTFUL and found.band == BAND_EXACT and found.confidence == UNSURE


def test_the_confidence_threshold_is_inclusive() -> None:
    assert isinstance(match(heard("Brave", 0.6), BRAVE), Correct)
    assert match(heard("Brave", 0.6), BRAVE).grade is Grade.CONFIDENT  # type: ignore[union-attr]
    assert match(heard("Brave", 0.59), BRAVE).grade is Grade.DOUBTFUL  # type: ignore[union-attr]
    config = MatchConfig(confidence_threshold=0.8)
    assert match(heard("Brave", 0.7), BRAVE, config).grade is Grade.DOUBTFUL  # type: ignore[union-attr]
    assert match(heard("Brave", 0.8), BRAVE, config).grade is Grade.CONFIDENT  # type: ignore[union-attr]


def test_the_tolerance_is_inclusive_and_the_wide_tolerance_decides_what_is_a_near_miss() -> None:
    strict = ItemSpec(("brave",), tolerance=0.925, wide_tolerance=0.9)
    assert match(heard("bwave"), strict).grade is Grade.CONFIDENT  # type: ignore[union-attr]  (0.925 reaches 0.925)
    narrower = ItemSpec(("brave",), tolerance=0.93, wide_tolerance=0.9)
    found = match(heard("bwave"), narrower)
    assert isinstance(found, Correct) and found.grade is Grade.DOUBTFUL and found.band == BAND_WIDE
    assert match(heard("bwave"), ItemSpec(("brave",), tolerance=0.99, wide_tolerance=0.93)) == NoMatch(low_confidence=False)
    assert isinstance(match(heard("bwave"), ItemSpec(("brave",), tolerance=0.99, wide_tolerance=0.925)), Correct)  # inclusive too


def test_a_non_match_says_whether_the_recognizer_was_unsure() -> None:
    assert match(heard("Blah", UNSURE), BRAVE) == NoMatch(low_confidence=True)
    assert match(heard("Blah", 0.6), BRAVE) == NoMatch(low_confidence=False)  # at the threshold is sure enough
    assert match(heard("Blah", 0.59), BRAVE) == NoMatch(low_confidence=True)
    assert match([], BRAVE) == NoMatch(low_confidence=True)


def test_the_n_best_list_is_read_and_a_confident_hypothesis_beats_a_doubtful_one() -> None:
    n_best = [AsrHypothesis(RedactedText("brave"), 0.3), AsrHypothesis(RedactedText("Bwave"), 0.9), AsrHypothesis(RedactedText("bravest"), 0.2)]
    found = match(n_best, BRAVE)
    assert isinstance(found, Correct) and found.grade is Grade.CONFIDENT and found.band == BAND_TOLERANT and found.confidence == 0.9
    assert match([AsrHypothesis(RedactedText("Blah"), 0.9), AsrHypothesis(RedactedText("brave"), 0.5)], BRAVE).grade is Grade.DOUBTFUL  # type: ignore[union-attr]
    # among equally graded hypotheses the closer one is reported, then the surer one
    two = [AsrHypothesis(RedactedText("bwave"), 0.9), AsrHypothesis(RedactedText("brave"), 0.7)]
    assert match(two, BRAVE).band == BAND_EXACT  # type: ignore[union-attr]
    tie = [AsrHypothesis(RedactedText("brave"), 0.7), AsrHypothesis(RedactedText("brave"), 0.9)]
    assert match(tie, BRAVE).confidence == 0.9  # type: ignore[union-attr]


def test_a_hypothesis_below_the_threshold_that_says_the_word_beats_none_at_all() -> None:
    found = match([AsrHypothesis(RedactedText("Blah"), 0.9), AsrHypothesis(RedactedText("brave"), 0.2)], BRAVE)
    assert isinstance(found, Correct) and found.grade is Grade.DOUBTFUL


def test_a_phrase_is_found_as_consecutive_words() -> None:
    kind = ItemSpec(("kind of",))
    assert isinstance(match(heard("it is kind of fun"), kind), Correct)
    assert match(heard("kind and of"), kind) == NoMatch(low_confidence=False)


def test_a_korean_word_matches_only_an_approved_form_exactly() -> None:
    assert isinstance(match(heard("브레이브"), BRAVE), Correct)
    assert match(heard("브레이"), BRAVE) == NoMatch(low_confidence=False)
    assert match(heard("용감한, brave!"), BRAVE).grade is Grade.CONFIDENT  # type: ignore[union-attr]  (code-switching)


def test_a_hypothesis_is_redacted_text_and_a_confidence() -> None:
    with pytest.raises(ValueError, match="^a hypothesis is redacted text and a confidence in \\[0, 1\\]$"):
        AsrHypothesis("brave", 0.5)  # type: ignore[arg-type]
    for bad in (-0.1, 1.1, True, float("nan")):
        with pytest.raises(ValueError, match="^a hypothesis is redacted text and a confidence in \\[0, 1\\]$"):
            AsrHypothesis(RedactedText("brave"), bad)  # type: ignore[arg-type]
    assert AsrHypothesis(RedactedText("brave"), 0.0).confidence == 0.0
    assert AsrHypothesis(RedactedText("brave"), 1.0).confidence == 1.0
    assert "brave" not in repr(AsrHypothesis(RedactedText("brave"), 0.5))


def test_the_configuration_is_validated() -> None:
    for bad in (-0.1, 1.1, True):
        with pytest.raises(ValueError, match="^the confidence threshold lies in \\[0, 1\\]$"):
            MatchConfig(confidence_threshold=bad)  # type: ignore[arg-type]
    assert MatchConfig().confidence_threshold == 0.6
    with pytest.raises(ValueError, match="^an item has forms and tolerances"):
        ItemSpec(())
    for narrow, wide in ((0.5, 0.6), (1.1, 0.5), (0.8, -0.1)):
        with pytest.raises(ValueError, match="^an item has forms and tolerances"):
            ItemSpec(("brave",), tolerance=narrow, wide_tolerance=wide)
    assert ItemSpec(("brave",), tolerance=1.0, wide_tolerance=0.0).tolerance == 1.0


def test_an_item_spec_normalizes_and_deduplicates_its_forms() -> None:
    spec = ItemSpec(("Brave", "brave", "BRAVER"), ("Brave", "브레이브!", "브레이브"))
    assert spec.forms == ("brave", "braver") and spec.approved == ("brave", "브레이브")


def test_an_item_spec_is_made_from_a_plan_word_and_from_a_published_item() -> None:
    leak = LeakSpec("brave", ("braver",), (), ("브레이브",))
    plain = ItemSpec.from_leak(leak)
    assert plain.forms == ("brave", "braver") and plain.approved == ("브레이브",) and (plain.tolerance, plain.wide_tolerance) == (0.8, 0.6)
    item = PublishedItem(ItemRef("w-brave", 1), leak, "brave means ...", ("e",), ("s",), ("h1", "h2", "h3"),
                         Pronunciation(("brayv",), ("브레이브", "beureibeu"), 0.9, 0.7), None, {}, (5, 5), "pilot-1")
    published = ItemSpec.from_published(item)
    assert published.forms == ("brave", "braver")
    assert published.approved == ("brayv", "브레이브", "beureibeu")
    assert (published.tolerance, published.wide_tolerance) == (0.9, 0.7)
    assert isinstance(match(heard("beureibeu"), published), Correct)
