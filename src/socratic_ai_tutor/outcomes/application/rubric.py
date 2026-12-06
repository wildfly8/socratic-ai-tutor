"""The default `RubricMatcher`: the term matcher of the shared kernel against the rubric of an `explain` question (specs/008-outcomes
contracts/ports.md, OUT-D33; `001` TUT-D7 reads understanding with the same matcher).

An `explain` answer is scored as the share of the claim's rubric elements whose accepted terms the learner's own words state
(`shared.lexicon.covers`: whole words or phrases, case, punctuation and compatibility forms aside). A deterministic matcher can
under-score an answer that says the right thing in other words, so the match is *doubtful*, and a reviewer blind to condition
scores the answer, when it finds no element at all or when the answer is too short to say one. Nothing here reads the audio: a
spoken answer that `001` heard with low confidence is graded doubtful by the voice channel's own reading, which the service
accepts through the `RubricMatcher` port, not through this class.
"""

from __future__ import annotations

from socratic_ai_tutor.outcomes.application.ports import RubricMatch
from socratic_ai_tutor.outcomes.domain.assessment import Grade, Item
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import covers, normalize

MIN_WORDS = 3  # an answer of fewer words cannot state a rubric element: it is read by a person


class TermRubricMatcher:
    def __init__(self, min_words: int = MIN_WORDS) -> None:
        if min_words < 1:
            raise ValueError("an answer has at least one word")
        self._min_words = min_words

    def grade(self, answer: RedactedText, item: Item) -> RubricMatch:
        text = answer.reveal()
        found = tuple(element.element_id for element in item.rubric if covers(text, element.accepts))
        short = len(normalize(text).split()) < self._min_words
        return RubricMatch(found, Grade.DOUBTFUL if short or not found else Grade.CONFIDENT)
