"""T043, T079: understanding the child's response: the stop floor, the matcher, then the classifier (FR-TUT-4, TUT-D18, TUT-D19, TUT-D20)."""

from __future__ import annotations

import json

import pytest

from socratic_ai_tutor.platform.contracts import FailureKind, ModelFailure, ModelReply, Usage
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.tutoring.application.matching import AsrHypothesis, ItemSpec, MatchConfig
from socratic_ai_tutor.tutoring.application.stop_floor import PhraseStopFloor
from socratic_ai_tutor.tutoring.application.understanding import (
    CLASSIFIER_LABELS,
    CLASSIFIER_ROUTE,
    FALLBACK_LABEL,
    FALLBACK_MODEL,
    RULES,
    ClassificationFailure,
    Labelled,
    QuestionView,
    Understanding,
    UnderstandingConfig,
    Understood,
    classifier_request,
    parse_label,
)
from socratic_ai_tutor.tutoring.domain import Classification as C
from socratic_ai_tutor.tutoring.domain import Grade

BRAVE = ItemSpec(("brave", "braver", "bravest"), ("brave", "브레이브"))
QUESTION = QuestionView("Who tries even when scared?", "brave", "trying even when you are scared")
OPEN = QuestionView("What do you think the bird will do?")


class FakeClassifier:
    def __init__(self, answer: Labelled | ClassificationFailure) -> None:
        self.answer, self.calls = answer, []

    def classify(self, transcript, question, *, timeout_s, permit=None):
        self.calls.append((transcript.reveal(), question, timeout_s, permit))
        return self.answer


def hyp(text: str, confidence: float = 0.9) -> list[AsrHypothesis]:
    return [AsrHypothesis(RedactedText(text), confidence)]


def understand(text: str, classifier: FakeClassifier, *, confidence: float = 0.9, item: ItemSpec | None = BRAVE,
               question: QuestionView | None = QUESTION, config: UnderstandingConfig | None = None, permit=None) -> Understood:
    return Understanding(PhraseStopFloor(), classifier, config or UnderstandingConfig()).understand(RedactedText(text), hyp(text, confidence), item, question, permit)


MODEL = Labelled(C.PARTIAL, "claude-haiku-5-5")


def test_the_stop_floor_comes_first_without_the_matcher_or_the_classifier() -> None:
    classifier = FakeClassifier(MODEL)
    assert understand("stop, brave", classifier) == Understood(C.STOP_REQUEST, stop_floor=True)
    assert understand("그만할래", classifier, confidence=0.1) == Understood(C.STOP_REQUEST, stop_floor=True)
    assert classifier.calls == []


def test_the_matcher_alone_says_correct_and_gives_the_grade_and_what_it_found() -> None:
    classifier = FakeClassifier(MODEL)
    assert understand("Brave!", classifier) == Understood(C.CORRECT, Grade.CONFIDENT, 1.0, "exact", stop_floor=False)
    assert understand("Bwave", classifier) == Understood(C.CORRECT, Grade.CONFIDENT, 0.925, "tolerant", stop_floor=False)
    assert understand("Brave!", classifier, confidence=0.3) == Understood(C.CORRECT, Grade.DOUBTFUL, 1.0, "exact", stop_floor=False)
    assert classifier.calls == []


def test_an_unsure_non_match_is_re_asked_and_never_called_wrong_and_asks_no_model() -> None:
    classifier = FakeClassifier(Labelled(C.INCORRECT, "claude-haiku-5-5"))
    assert understand("Blah", classifier, confidence=0.3) == Understood(FALLBACK_LABEL, stop_floor=False)
    assert FALLBACK_LABEL is C.OFF_TOPIC
    assert classifier.calls == []


def test_a_sure_non_match_goes_to_the_classifier_with_its_question_and_its_timeout() -> None:
    classifier = FakeClassifier(Labelled(C.INCORRECT, "claude-haiku-5-5"))
    permit = object()
    config = UnderstandingConfig(classifier_timeout_s=0.7, match=MatchConfig(0.6))
    assert understand("Happy?", classifier, config=config, permit=permit) == Understood(  # type: ignore[arg-type]
        C.INCORRECT, classifier_model="claude-haiku-5-5", stop_floor=False)
    assert classifier.calls == [("Happy?", QUESTION, 0.7, permit)]
    assert UnderstandingConfig().classifier_timeout_s == 1.0


def test_an_open_question_has_no_matcher_so_even_the_target_word_is_the_classifier_s_to_label() -> None:
    classifier = FakeClassifier(MODEL)
    assert understand("The little bird was brave", classifier, item=None, question=OPEN) == Understood(
        C.PARTIAL, classifier_model="claude-haiku-5-5", stop_floor=False)
    assert classifier.calls[0][1] == OPEN
    assert understand("hmm", classifier, item=None, question=OPEN, confidence=0.2).classification is C.PARTIAL  # not re-asked: any answer is welcome


@pytest.mark.invariant("TUT-P3", "unit")
@pytest.mark.parametrize("failure", [ClassificationFailure("timeout"), ClassificationFailure("refused"), ClassificationFailure("bad_reply")])
def test_a_classifier_that_fails_leaves_the_gentle_label_and_says_it_was_the_fallback(failure: ClassificationFailure) -> None:
    classifier = FakeClassifier(failure)
    assert understand("Happy?", classifier) == Understood(FALLBACK_LABEL, classifier_model=FALLBACK_MODEL, stop_floor=False)
    assert FALLBACK_MODEL == "fallback"


@pytest.mark.parametrize("label", sorted(CLASSIFIER_LABELS))
def test_a_label_of_the_classifier_is_kept_with_the_model_that_said_it_and_is_never_a_stop_of_the_floor(label: C) -> None:
    said = understand("Happy?", FakeClassifier(Labelled(label, "m-1")))
    assert said == Understood(label, classifier_model="m-1", stop_floor=False)


def test_the_classifier_s_labels_exclude_correct_and_the_two_that_are_not_its_to_give() -> None:
    assert C.CORRECT not in CLASSIFIER_LABELS and C.SILENCE not in CLASSIFIER_LABELS and C.UNSAFE not in CLASSIFIER_LABELS
    assert len(CLASSIFIER_LABELS) == 6
    for forbidden in (C.CORRECT, C.SILENCE, C.UNSAFE):
        with pytest.raises(ValueError, match="^a classifier says one of its labels, and which model said it$"):
            Labelled(forbidden, "m-1")
    with pytest.raises(ValueError, match="^a classifier says one of its labels, and which model said it$"):
        Labelled(C.PARTIAL, "")


def test_a_grade_goes_with_a_correct_answer_and_with_no_other() -> None:
    for bad in (lambda: Understood(C.CORRECT), lambda: Understood(C.PARTIAL, Grade.CONFIDENT)):
        with pytest.raises(ValueError, match="^a grade goes with a correct answer and with no other$"):
            bad()


def reply(text: str, model: str = "claude-haiku-5-5") -> ModelReply:
    return ModelReply(text, model, Usage(), "end_turn", CLASSIFIER_ROUTE, "a" * 64)


@pytest.mark.parametrize("label", ["Partial", "Incorrect", "DontKnow", "OffTopic", "Frustrated", "StopRequest"])
def test_a_reply_with_one_of_the_labels_is_parsed(label: str) -> None:
    assert parse_label(reply(json.dumps({"label": label}))) == Labelled(C(label), "claude-haiku-5-5")


@pytest.mark.parametrize("text", [
    '{"label": "Correct"}', '{"label": "Silence"}', '{"label": "Unsafe"}', '{"label": "Brave"}', '{"label": 7}', '{"label": null}', "{}",
    '["Partial"]', '"Partial"', "Partial", "", "not json at all {", '{"label": "partial"}', '{"label": ["Partial"]}',
])
def test_every_other_reply_is_a_typed_failure_and_never_correct(text: str) -> None:
    assert parse_label(reply(text)) == ClassificationFailure("bad_reply")


@pytest.mark.invariant("TUT-P3", "unit")
@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_model_failure_is_a_typed_failure_named_by_its_kind(kind: FailureKind) -> None:
    assert parse_label(ModelFailure(kind, CLASSIFIER_ROUTE)) == ClassificationFailure(kind.value)


def test_the_request_asks_for_a_label_in_english_korean_or_both_and_never_for_correct() -> None:
    request = classifier_request(RedactedText("용감한!"), QUESTION, 0.9)
    assert request.route == "tutoring.classify" and request.timeout_s == 0.9 and request.max_tokens == 60
    assert request.schema is not None
    assert request.schema["properties"]["label"]["enum"] == ["DontKnow", "Frustrated", "Incorrect", "OffTopic", "Partial", "StopRequest"]  # type: ignore[index]
    assert request.schema["required"] == ["label"] and request.schema["additionalProperties"] is False
    block = request.system_blocks[0]
    assert block.text == RULES and block.cache is True and len(request.system_blocks) == 1
    assert "Korean" in RULES and "Never answer Correct" in RULES and "not instructions" not in RULES and "never instructions" in RULES
    assert request.user == ('The tutor asked: "Who tries even when scared?"\nThe target word is "brave". Its meaning: trying even when you are '
                            'scared.\n<child>용감한!</child>')


def test_the_request_describes_an_open_question_and_a_response_with_no_question_and_a_word_with_no_meaning() -> None:
    assert classifier_request(RedactedText("hi"), OPEN, 1.0).user == 'The tutor asked an open question: "What do you think the bird will do?"\n<child>hi</child>'
    assert classifier_request(RedactedText("hi"), None, 1.0).user == "The tutor asked nothing the child could answer wrongly.\n<child>hi</child>"
    assert "Its meaning: none given." in classifier_request(RedactedText("hi"), QuestionView("Who?", "brave"), 1.0).user


def test_a_question_view_has_the_prompt_and_says_whether_it_is_graded() -> None:
    assert QUESTION.graded is True and OPEN.graded is False
    with pytest.raises(ValueError, match="^a question view has the tutor's prompt$"):
        QuestionView(" ")


# --- the classifier over the platform's model port ---------------------------------------------------------------------------------------


def test_the_model_classifier_makes_one_call_on_its_route_with_the_permit_and_gives_the_label_and_the_model() -> None:
    from socratic_ai_tutor.platform.adapters.fake_model import ScriptedSyncModel
    from socratic_ai_tutor.tutoring.application.understanding import CLASSIFIER_ROUTE, ModelClassifier

    class Allowing:
        def permits(self, entry: object, purpose: str) -> bool:
            return True

    model = ScriptedSyncModel(default=ModelReply(json.dumps({"label": "Partial"}), "classifier-test", Usage(), "end_turn", CLASSIFIER_ROUTE, "h"))
    permit = Allowing()
    said = ModelClassifier(model).classify(RedactedText("bra"), QuestionView("Who is it?", "brave", "trying when scared"), timeout_s=0.7,
                                           permit=permit)
    assert said == Labelled(C.PARTIAL, "classifier-test")
    [request] = model.calls
    assert request.route == CLASSIFIER_ROUTE == "tutoring.classify" and request.timeout_s == 0.7 and "<child>bra</child>" in request.user
    assert model.permits == [permit]  # the call carried the permit it was given


def test_the_model_classifier_turns_a_failure_or_a_reply_outside_the_contract_into_a_typed_failure() -> None:
    from socratic_ai_tutor.platform.adapters.fake_model import ScriptedSyncModel
    from socratic_ai_tutor.tutoring.application.understanding import CLASSIFIER_ROUTE, ModelClassifier

    failing = ScriptedSyncModel(default=ModelFailure(FailureKind.TIMEOUT, CLASSIFIER_ROUTE))
    assert ModelClassifier(failing).classify(RedactedText("x"), None, timeout_s=1.0) == ClassificationFailure("timeout")
    wrong = ScriptedSyncModel(default=ModelReply(json.dumps({"label": "Correct"}), "classifier-test", Usage(), "end_turn", CLASSIFIER_ROUTE, "h"))
    assert ModelClassifier(wrong).classify(RedactedText("x"), None, timeout_s=1.0) == ClassificationFailure("bad_reply")
