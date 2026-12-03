"""The assessment session: the scripted envelope, neutrality, the leak check, the locked order, scoring and the refusals with their
exact messages (OUT-I2, OUT-I4). Synthetic words and answers only."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.exposure import Exposure, SessionFact
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import CHILD, answer_for, at, expressive_item, receptive_item

ITEMS = (receptive_item(0), expressive_item(1), receptive_item(2))
BRAVE = LeakSpec("brave", variants=("braver",), transliterations=("브레이브",))
CLOCK = at(days=21)


def begun(kind: AssessmentKind = AssessmentKind.PRE, items=ITEMS) -> A.AssessmentSession:
    outcome = A.decide(None, A.Begin("assessment-synthetic-1", CHILD, kind, items, CLOCK))
    assert not isinstance(outcome, Rejection)
    state = A.fold(outcome)
    assert state is not None
    return state


def apply(session: A.AssessmentSession, command) -> A.AssessmentSession:
    outcome = A.decide(session, command)
    assert not isinstance(outcome, Rejection), outcome
    for event in outcome:
        session = A.evolve(session, event)
    return session


def refused(outcome, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail)


def t(seconds: int) -> datetime:
    return CLOCK + timedelta(seconds=seconds)


def run_through(session: A.AssessmentSession, *, kinds=("answered", "wrong", "doubtful"), exposure=None) -> A.AssessmentSession:
    clock = 0
    for i, item in enumerate(session.items):
        clock += 10
        session = apply(session, A.Prompt(i, t(clock), exposure))
        session = apply(session, A.RecordResponse(answer_for(item, i, kind=kinds[i % len(kinds)]), t(clock + 1)))
        session = apply(session, A.Acknowledge(i, t(clock + 2)))
    return apply(session, A.End(t(clock + 3)))


# --- OUT-I2 ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I2", "unit")
def test_correct_and_wrong_answers_get_identical_acknowledgements() -> None:
    heard = []
    for kind in ("answered", "wrong"):
        session = begun()
        session = apply(session, A.Prompt(0, t(1)))
        session = apply(session, A.RecordResponse(answer_for(ITEMS[0], 0, kind=kind), t(2)))
        session = apply(session, A.Acknowledge(0, t(3)))
        heard.append(session.moves[-1])
    assert heard[0].text == heard[1].text == "Thank you."


@pytest.mark.invariant("OUT-I2", "unit")
def test_the_acknowledgement_after_item_i_is_the_ith_of_the_list_cycling() -> None:
    assert [A.ack_text(i) for i in range(9)] == [A.ACKS[i % len(A.ACKS)] for i in range(9)]
    assert A.ack_text(0) == A.ACKS[0] and A.ack_text(len(A.ACKS)) == A.ACKS[0] and A.ack_text(len(A.ACKS) + 1) == A.ACKS[1]
    session = run_through(begun())
    assert [m.text for m in session.moves if isinstance(m, A.Acknowledged)] == [A.ack_text(0), A.ack_text(1), A.ack_text(2)]


@pytest.mark.invariant("OUT-I2", "unit")
def test_the_acknowledgement_is_a_function_of_the_index_alone_by_type() -> None:
    """S2: `ack_text` takes one `int` and nothing else, so an answer cannot reach it."""
    parameters = inspect.signature(A.ack_text).parameters
    assert list(parameters) == ["index"] and parameters["index"].annotation in (int, "int")
    command = inspect.signature(A.Acknowledge).parameters
    assert list(command) == ["index", "at"]  # the command carries an index and a time: no response, no correctness


@pytest.mark.invariant("OUT-I2", "unit")
def test_no_acknowledgement_praises_corrects_or_hints() -> None:
    assert len(A.ACKS) >= 2 and len(set(A.ACKS)) == len(A.ACKS)
    evaluative = ("good", "great", "right", "correct", "wrong", "well done", "nice", "excellent", "try again", "yes", "no", "perfect", "smart")
    for line in A.ACKS:
        assert not any(word in line.lower() for word in evaluative), line


@pytest.mark.invariant("OUT-I2", "unit")
def test_the_session_ends_only_after_every_item_has_a_response_and_the_last_is_acknowledged() -> None:
    session = begun()
    refused(A.decide(session, A.End(t(1))), "items_remaining", "every item needs a response before the session ends")
    clock = 1
    for i, item in enumerate(ITEMS):
        clock += 10
        session = apply(session, A.Prompt(i, t(clock)))
        refused(A.decide(session, A.End(t(clock + 1))), "items_remaining", "every item needs a response before the session ends")
        session = apply(session, A.RecordResponse(answer_for(item, i, kind="none"), t(clock + 2)))
        if i == len(ITEMS) - 1:
            refused(A.decide(session, A.End(t(clock + 3))), "acknowledgement_due", "the last response is acknowledged before the session ends")
        session = apply(session, A.Acknowledge(i, t(clock + 4)))
    ended = apply(session, A.End(t(100)))
    assert ended.status is A.Status.ENDED and isinstance(ended.moves[-1], A.Ended) and len(ended.responses) == 3


@pytest.mark.invariant("OUT-I2", "unit")
def test_an_item_is_repeated_at_most_once_and_only_while_it_is_being_asked() -> None:
    session = begun()
    refused(A.decide(session, A.Repeat(0, t(1))), "nothing_to_repeat", "only the item being asked is repeated")  # nothing asked yet
    session = apply(session, A.Prompt(0, t(2)))
    refused(A.decide(session, A.Repeat(1, t(3))), "nothing_to_repeat", "only the item being asked is repeated")
    session = apply(session, A.Repeat(0, t(3)))
    assert session.moves[-1] == A.Repeated(0, ITEMS[0].prompt, t(3))
    refused(A.decide(session, A.Repeat(0, t(4))), "repeat_used", "an item is repeated at most once")
    session = apply(session, A.RecordResponse(answer_for(ITEMS[0], 0), t(5)))
    refused(A.decide(session, A.Repeat(0, t(6))), "nothing_to_repeat", "only the item being asked is repeated")  # answered
    session = apply(session, A.Acknowledge(0, t(7)))
    session = apply(session, A.Prompt(1, t(8)))
    assert not isinstance(A.decide(session, A.Repeat(1, t(9))), Rejection)  # the next item has its own repeat


@pytest.mark.invariant("OUT-I2", "unit")
def test_items_are_asked_in_their_locked_order_each_once() -> None:
    session = begun()
    refused(A.decide(session, A.Prompt(1, t(1))), "prompt_out_of_order", "items are asked in their locked order")
    refused(A.decide(session, A.Prompt(-1, t(1))), "prompt_out_of_order", "items are asked in their locked order")
    session = apply(session, A.Prompt(0, t(1)))
    refused(A.decide(session, A.Prompt(0, t(2))), "prompt_not_due", "the item being asked is answered first")  # once, not twice
    refused(A.decide(session, A.Prompt(1, t(2))), "prompt_not_due", "the item being asked is answered first")
    session = apply(session, A.RecordResponse(answer_for(ITEMS[0], 0), t(3)))
    refused(A.decide(session, A.Prompt(1, t(4))), "prompt_not_due", "the item being asked is answered first")  # acknowledge first
    session = apply(session, A.Acknowledge(0, t(5)))
    refused(A.decide(session, A.Prompt(0, t(6))), "prompt_out_of_order", "items are asked in their locked order")
    assert A.decide(session, A.Prompt(1, t(6))) == (A.Prompted(1, ITEMS[1].prompt, t(6)),)


@pytest.mark.invariant("OUT-I2", "unit")
def test_there_is_no_prompt_after_the_last_item() -> None:
    session = begun(items=(ITEMS[0],))
    session = apply(apply(apply(session, A.Prompt(0, t(1))), A.RecordResponse(answer_for(ITEMS[0], 0), t(2))), A.Acknowledge(0, t(3)))
    refused(A.decide(session, A.Prompt(1, t(4))), "no_more_items", "every item has been asked")


@pytest.mark.invariant("OUT-I2", "unit")
@pytest.mark.parametrize("prompt", [
    "What do we call someone who is brave?",  # the word itself
    "What do we call someone who is BRAVE?",  # in capitals
    "What do we call someone who is bråve?",  # with an accent
    "What do we call someone who is bra​ve?",  # with a zero-width space inside
    "Who is braver than the rest?",  # a variant
    "Spell it with me: b-r-a-v-e",  # spelled out
    "b r a v e is what we call it",  # spelled out with spaces
    "브레이브한 사람을 뭐라고 할까요?",  # a Hangul transliteration at the start of a word
])
def test_an_expressive_prompt_that_says_its_target_word_is_refused(prompt: str) -> None:
    item = A.Item(receptive_item(5).word, A.ItemType.EXPRESSIVE, prompt, leak_spec=BRAVE)
    refused(A.decide(None, A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, (ITEMS[0], item), CLOCK)),
            "expressive_prompt_leaks", "an expressive prompt says its own target word")


@pytest.mark.invariant("OUT-I2", "unit")
def test_a_description_that_does_not_say_the_word_and_a_receptive_prompt_that_must_are_both_fine() -> None:
    item = A.Item(receptive_item(5).word, A.ItemType.EXPRESSIVE, "What do we call someone who tries even when they are scared?",
                  leak_spec=BRAVE)
    receptive = A.Item(receptive_item(5).word, A.ItemType.RECEPTIVE, "Which picture shows brave?", receptive_item(5).choices,
                       receptive_item(5).target_id)
    assert not isinstance(A.decide(None, A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, (item, receptive), CLOCK)), Rejection)


@pytest.mark.invariant("OUT-I2", "unit")
def test_the_session_has_begun_with_its_items_and_a_repeat_of_begin_changes_nothing() -> None:
    session = begun()
    assert (session.session_id, session.child_id, session.kind, session.items, session.version) == \
        ("assessment-synthetic-1", CHILD, AssessmentKind.PRE, ITEMS, 1)
    assert A.decide(session, A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, ITEMS, t(5))) == ()
    for other in (A.Begin("assessment-synthetic-1", "child-other", AssessmentKind.PRE, ITEMS, CLOCK),
                  A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.POST, ITEMS, CLOCK)):
        refused(A.decide(session, other), "session_exists", "the session id is taken")


# --- the other refusals --------------------------------------------------------------------------------------------------------


def test_a_session_needs_items_and_well_formed_ones() -> None:
    refused(A.decide(None, A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, (), CLOCK)), "no_items", "an assessment has items")
    for bad in (
        A.Item(receptive_item(0).word, A.ItemType.RECEPTIVE, "Which?", receptive_item(0).choices[:3], receptive_item(0).choices[1]),
        A.Item(receptive_item(0).word, A.ItemType.EXPRESSIVE, "Describe.", leak_spec=None),
    ):
        refused(A.decide(None, A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, (bad,), CLOCK)), "item_malformed",
                "an item is not a well-formed receptive or expressive probe")


def test_the_problems_of_an_item_are_named() -> None:
    good = receptive_item(0)
    assert good.problems() == () and expressive_item(1).problems() == ()
    pics = good.choices
    assert A.Item(good.word, A.ItemType.RECEPTIVE, " ", pics, pics[0]).problems() == ("prompt_empty",)
    assert A.Item(good.word, A.ItemType.RECEPTIVE, "Which?", pics[:3], pics[0]).problems() == ("receptive_choices",)
    assert A.Item(good.word, A.ItemType.RECEPTIVE, "Which?", (*pics[:3], pics[0]), pics[0]).problems() == ("receptive_choices",)  # a picture twice
    assert A.Item(good.word, A.ItemType.RECEPTIVE, "Which?", pics, "pic-stranger").problems() == ("receptive_choices",)
    assert A.Item(good.word, A.ItemType.RECEPTIVE, "Which?", pics, None).problems() == ("receptive_choices",)
    spec = LeakSpec("calm")
    assert A.Item(good.word, A.ItemType.EXPRESSIVE, "Describe.", leak_spec=spec).problems() == ()
    assert A.Item(good.word, A.ItemType.EXPRESSIVE, "Describe.", pics, leak_spec=spec).problems() == ("expressive_shape",)
    assert A.Item(good.word, A.ItemType.EXPRESSIVE, "Describe.", target_id="x", leak_spec=spec).problems() == ("expressive_shape",)
    assert A.Item(good.word, A.ItemType.EXPRESSIVE, "Describe.").problems() == ("expressive_shape",)


def test_a_response_answers_the_item_being_asked_with_a_shape_that_item_can_have() -> None:
    session = apply(begun(), A.Prompt(0, t(1)))
    refused(A.decide(session, A.RecordResponse(answer_for(ITEMS[1], 1), t(2))), "no_open_prompt", "a response answers the item being asked")
    refused(A.decide(session, A.RecordResponse(A.Response(0, A.Outcome.ANSWERED, choice_id="pic-stranger"), t(2))), "response_does_not_fit",
            "the response is not one this item can have")
    refused(A.decide(session, A.RecordResponse(answer_for(ITEMS[1], 0), t(2))), "response_does_not_fit",
            "the response is not one this item can have")  # an expressive answer to a receptive item
    refused(A.decide(begun(), A.RecordResponse(answer_for(ITEMS[0], 0), t(2))), "no_open_prompt", "a response answers the item being asked")


def test_the_acknowledgement_follows_the_response_of_the_same_item() -> None:
    session = apply(begun(), A.Prompt(0, t(1)))
    refused(A.decide(session, A.Acknowledge(0, t(2))), "no_ack_due", "the acknowledgement follows the response")
    session = apply(session, A.RecordResponse(answer_for(ITEMS[0], 0), t(2)))
    refused(A.decide(session, A.Acknowledge(1, t(3))), "no_ack_due", "the acknowledgement follows the response")
    refused(A.decide(session, A.Acknowledge(-1, t(3))), "no_ack_due", "the acknowledgement follows the response")
    refused(A.decide(begun(), A.Acknowledge(0, t(3))), "no_ack_due", "the acknowledgement follows the response")


def test_time_moves_forward_within_a_session() -> None:
    session = apply(begun(), A.Prompt(0, t(10)))
    refused(A.decide(session, A.Repeat(0, t(9))), "time_went_back", "time moves forward within a session")
    assert not isinstance(A.decide(session, A.Repeat(0, t(10))), Rejection)  # the same instant is not going back


def test_a_child_who_stops_ends_the_session_as_withdrawn_and_nothing_follows() -> None:
    session = apply(apply(begun(), A.Prompt(0, t(1))), A.Withdraw("child_stopped", t(2)))
    assert session.status is A.Status.WITHDRAWN and session.scores() == () and session.cursor == 0
    assert A.decide(session, A.Withdraw("guardian", t(3))) == ()
    for command in (A.Prompt(0, t(3)), A.Repeat(0, t(3)), A.RecordResponse(answer_for(ITEMS[0], 0), t(3)), A.Acknowledge(0, t(3)), A.End(t(3))):
        refused(A.decide(session, command), "session_over", "the assessment is over")
    ended = run_through(begun())
    refused(A.decide(ended, A.Withdraw("child_stopped", t(99))), "session_over", "the assessment has ended")
    refused(A.decide(ended, A.Prompt(0, t(99))), "session_over", "the assessment is over")
    refused(A.decide(None, A.Prompt(0, t(1))), "no_such_session", "the session has not begun")
    refused(A.decide(None, A.Withdraw("child_stopped", t(1))), "no_such_session", "the session has not begun")


def test_a_withdrawal_may_come_before_the_time_of_the_last_move() -> None:
    session = apply(begun(), A.Prompt(0, t(10)))
    assert not isinstance(A.decide(session, A.Withdraw("child_stopped", t(9))), Rejection)  # the child's stop is never refused for its time


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not an assessment command$"):
        A.decide(begun(), object())  # type: ignore[arg-type]


# --- OUT-I4 in the session ----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "unit")
def test_a_word_exposed_six_days_ago_is_postponed_and_one_exposed_seven_days_ago_is_given() -> None:
    now = at(days=30)
    word = ITEMS[0].word.item_id
    session = begun(AssessmentKind.DELAYED)
    six = Exposure((SessionFact("lesson-1", frozenset({word}), frozenset(), now - timedelta(days=8), now - timedelta(days=6)),))
    refused(A.decide(session, A.Prompt(0, now, six)), "delayed_item_too_soon", "the word was exposed less than seven days ago")
    seven = Exposure((SessionFact("lesson-1", frozenset({word}), frozenset(), now - timedelta(days=8), now - timedelta(days=7)),))
    assert A.decide(session, A.Prompt(0, now, seven)) == (A.Prompted(0, ITEMS[0].prompt, now),)
    just_short = Exposure((SessionFact("lesson-1", frozenset({word}), frozenset(), now - timedelta(days=8),
                                       now - timedelta(days=7) + timedelta(seconds=1)),))
    refused(A.decide(session, A.Prompt(0, now, just_short)), "delayed_item_too_soon", "the word was exposed less than seven days ago")


@pytest.mark.invariant("OUT-I4", "unit")
def test_a_delayed_item_is_never_given_without_the_exposure_read_in_its_own_transaction() -> None:
    refused(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, at(days=30))), "exposure_unknown",
            "a delayed item is given on the exposure index of its own transaction")
    assert A.decide(begun(AssessmentKind.PRE), A.Prompt(0, at(days=30))) == (A.Prompted(0, ITEMS[0].prompt, at(days=30)),)  # no index needed


@pytest.mark.invariant("OUT-I4", "unit")
def test_an_open_lesson_that_has_the_word_postpones_the_item_and_a_concealing_one_does_not() -> None:
    now = at(days=30)
    word = ITEMS[0].word.item_id
    session = begun(AssessmentKind.DELAYED)
    paused = Exposure((SessionFact("lesson-1", frozenset({word}), frozenset(), now - timedelta(days=20), None),))  # open, paused for days
    refused(A.decide(session, A.Prompt(0, now, paused)), "delayed_item_too_soon", "the word was exposed less than seven days ago")
    concealing = Exposure((SessionFact("lesson-1", frozenset({word}), frozenset({word}), now - timedelta(days=20), None),))
    assert not isinstance(A.decide(session, A.Prompt(0, now, concealing)), Rejection)


@pytest.mark.invariant("OUT-I4", "unit")
def test_an_index_of_closed_lessons_only_lets_an_item_through_that_breaks_p() -> None:
    """The counterexample to induction of OUT-I4: a paused lesson that has the word is not in an index built from closed lessons."""
    now = at(days=30)
    word = ITEMS[0].word.item_id
    paused = SessionFact("lesson-1", frozenset({word}), frozenset(), now - timedelta(days=20), None)
    stale = Exposure(())  # what an index of closed lessons holds: nothing
    session = apply(begun(AssessmentKind.DELAYED), A.Prompt(0, now, stale))  # accepted, because the index is stale ...
    from tests.property.outcomes import oracles

    assert not oracles.j4(session, [paused])  # ... and P is broken: the lesson resumes tomorrow and says the word
    assert isinstance(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, now, Exposure((paused,)))), Rejection)  # S1: open counts as now


@pytest.mark.invariant("OUT-I4", "unit")
def test_other_words_exposure_does_not_postpone_this_word() -> None:
    now = at(days=30)
    other = Exposure((SessionFact("lesson-1", frozenset({"w-99"}), frozenset(), now - timedelta(days=2), now - timedelta(days=1)),))
    assert not isinstance(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, now, other)), Rejection)


# --- scoring ------------------------------------------------------------------------------------------------------------------


def test_scoring_an_item_by_what_the_child_did() -> None:
    receptive, expressive = ITEMS[0], ITEMS[1]
    assert A.score(0, receptive, answer_for(receptive, 0, kind="answered")) == A.ItemScore(0, receptive.word, A.ItemType.RECEPTIVE, True, False)
    assert A.score(0, receptive, answer_for(receptive, 0, kind="wrong")).correct is False
    for kind in ("refused", "none"):
        assert A.score(0, receptive, answer_for(receptive, 0, kind=kind)) == A.ItemScore(0, receptive.word, A.ItemType.RECEPTIVE, False, False)
        assert A.score(1, expressive, answer_for(expressive, 1, kind=kind)) == A.ItemScore(1, expressive.word, A.ItemType.EXPRESSIVE, False, False)
    assert A.score(1, expressive, answer_for(expressive, 1, kind="answered")) == A.ItemScore(1, expressive.word, A.ItemType.EXPRESSIVE, True, False)
    assert A.score(1, expressive, answer_for(expressive, 1, kind="wrong")) == A.ItemScore(1, expressive.word, A.ItemType.EXPRESSIVE, False, False)
    # a doubtful transcript never counts as learned, and goes to an educator who is blind to condition
    assert A.score(1, expressive, answer_for(expressive, 1, kind="doubtful")) == A.ItemScore(1, expressive.word, A.ItemType.EXPRESSIVE, False, True)


def test_only_a_session_that_ended_has_scores() -> None:
    ended = run_through(begun())
    assert [(s.index, s.correct, s.needs_review) for s in ended.scores()] == [(0, True, False), (1, False, False), (2, False, False)] or \
        [(s.index, s.correct) for s in ended.scores()] == [(0, True), (1, False), (2, False)]
    assert begun().scores() == ()
    assert apply(begun(), A.Withdraw("child_stopped", t(1))).scores() == ()
    running = apply(begun(), A.Prompt(0, t(1)))
    assert running.scores() == ()


def test_a_response_has_the_shape_its_outcome_and_item_allow() -> None:
    receptive, expressive = ITEMS[0], ITEMS[1]
    text = RedactedText("synthetic words")
    assert A.Response(0, A.Outcome.ANSWERED, choice_id=receptive.choices[0]).fits(receptive)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id="pic-stranger").fits(receptive)
    assert not A.Response(0, A.Outcome.ANSWERED).fits(receptive)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=receptive.choices[0], transcript=text).fits(receptive)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=receptive.choices[0], grade=A.Grade.CORRECT).fits(receptive)
    assert A.Response(1, A.Outcome.ANSWERED, transcript=text, grade=A.Grade.DOUBTFUL).fits(expressive)
    assert not A.Response(1, A.Outcome.ANSWERED, transcript=text).fits(expressive)
    assert not A.Response(1, A.Outcome.ANSWERED, grade=A.Grade.CORRECT).fits(expressive)
    assert not A.Response(1, A.Outcome.ANSWERED, choice_id="x", transcript=text, grade=A.Grade.CORRECT).fits(expressive)
    for outcome in (A.Outcome.REFUSED, A.Outcome.NO_RESPONSE):
        assert A.Response(0, outcome).fits(receptive) and A.Response(1, outcome).fits(expressive)
        assert not A.Response(0, outcome, choice_id=receptive.choices[0]).fits(receptive)
        assert not A.Response(1, outcome, transcript=text).fits(expressive)
        assert not A.Response(1, outcome, grade=A.Grade.CORRECT).fits(expressive)


def test_a_childs_words_never_appear_in_a_repr() -> None:
    response = A.Response(1, A.Outcome.ANSWERED, transcript=RedactedText("synthetic secret words"), grade=A.Grade.CORRECT)
    assert "secret" not in repr(response) and "secret" not in repr(apply(apply(begun(), A.Prompt(0, t(1))), A.Withdraw("child_stopped", t(2))))


# --- the locked order and the blind sample --------------------------------------------------------------------------------------


def test_the_order_of_a_childs_items_is_a_function_of_the_locked_inputs_alone() -> None:
    items = tuple(receptive_item(n) for n in range(6))
    first = A.order_items(items, "hash-1", 3, AssessmentKind.PRE)
    assert sorted(first, key=lambda i: i.word.item_id) == list(items) and len(first) == 6
    assert A.order_items(items, "hash-1", 3, AssessmentKind.PRE) == first
    assert A.order_items(tuple(reversed(items)), "hash-1", 3, AssessmentKind.PRE) == first  # not of the order they are given in
    others = {A.order_items(items, h, s, k) for h, s, k in (("hash-2", 3, AssessmentKind.PRE), ("hash-1", 4, AssessmentKind.PRE),
                                                           ("hash-1", 3, AssessmentKind.POST), ("hash-1", 3, AssessmentKind.DELAYED))}
    assert len(others | {first}) > 2  # the protocol, the child and the test each change the order


def test_the_blind_review_sample_is_deterministic_and_a_percentage() -> None:
    assert not any(A.blind_review_sampled("assessment-1", i, 0) for i in range(50))
    assert all(A.blind_review_sampled("assessment-1", i, 100) for i in range(50))
    assert [A.blind_review_sampled("assessment-1", i, 20) for i in range(60)] == [A.blind_review_sampled("assessment-1", i, 20) for i in range(60)]
    share = sum(A.blind_review_sampled(f"assessment-{n}", i, 20) for n in range(40) for i in range(25)) / 1000
    assert 0.15 < share < 0.25
    assert [i for i in range(60) if A.blind_review_sampled("assessment-1", i, 20)] == [i for i in range(60) if A.blind_review_sampled("assessment-1", i, 20)]
    assert all(A.blind_review_sampled("assessment-1", i, 30) for i in range(60) if A.blind_review_sampled("assessment-1", i, 20))  # monotone


def test_the_blind_review_sample_is_a_fixed_function_of_the_session_the_item_and_the_percent_with_its_boundaries_pinned() -> None:
    """Each pair was found by hashing `<session>:<index>` with SHA-256 and reading the digest as a hexadecimal number modulo 100: the value is the share
    at which the item enters the sample, so the item is in it for every percent above the value and in none at or below it."""
    for session, index, value in (("id-16", 16, 0), ("id-264", 12, 19), ("id-26", 8, 20), ("id-22", 4, 37), ("id-39", 3, 99)):
        assert not A.blind_review_sampled(session, index, value) and A.blind_review_sampled(session, index, value + 1), (session, index)
        assert not any(A.blind_review_sampled(session, index, percent) for percent in range(0, value + 1))
        assert all(A.blind_review_sampled(session, index, percent) for percent in range(value + 1, 101))
    assert A.blind_review_sampled("id-39", 3, 100) and not A.blind_review_sampled("id-39", 3, 99)  # the last share: 99 is in only at 100


# --- logs that this aggregate did not produce ---------------------------------------------------------------------------------


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    begun_event = A.Begun("assessment-synthetic-1", CHILD, AssessmentKind.PRE, ITEMS, CLOCK)
    prompted = A.Prompted(0, ITEMS[0].prompt, t(1))
    response = A.ResponseRecorded(answer_for(ITEMS[0], 0), t(2))
    bad = [
        [prompted],  # not begun
        [begun_event, begun_event],
        [begun_event, A.Prompted(1, ITEMS[1].prompt, t(1))],  # out of order
        [begun_event, prompted, prompted],  # asked twice
        [begun_event, A.Repeated(0, ITEMS[0].prompt, t(1))],  # nothing asked
        [begun_event, prompted, A.ResponseRecorded(answer_for(ITEMS[1], 1), t(2))],  # another item's response
        [begun_event, A.ResponseRecorded(answer_for(ITEMS[0], 0), t(2))],  # no prompt
        [begun_event, prompted, response, A.Acknowledged(1, "x", t(3))],  # another item's acknowledgement
        [begun_event, prompted, A.Acknowledged(0, "Thank you.", t(3))],  # acknowledged before the response
        [begun_event, A.Ended(t(1))],  # ended with nothing asked
        [begun_event, A.Withdrawn("child_stopped", t(1)), A.Prompted(0, ITEMS[0].prompt, t(2))],  # a move after the child stopped
        [begun_event, A.Withdrawn("child_stopped", t(1)), A.Withdrawn("child_stopped", t(2))],
    ]
    for log in bad:
        with pytest.raises(A.AssessmentLogError, match="^the log is not one that the assessment's commands produce$"):
            A.fold(log)
    assert A.fold([]) is None
    assert A.fold([begun_event, prompted, response]).phase is A.Phase.ACK_DUE


def test_every_move_at_the_end_of_the_items_is_refused_in_the_log_too() -> None:
    session = run_through(begun())
    one = (session.items[0],)
    short = A.fold([A.Begun("a-1", CHILD, AssessmentKind.PRE, one, CLOCK), A.Prompted(0, one[0].prompt, t(1)),
                    A.ResponseRecorded(answer_for(one[0], 0), t(2)), A.Acknowledged(0, "Thank you.", t(3))])
    assert short.cursor == 1 and short.phase is A.Phase.PROMPT_DUE
    for event in (A.Prompted(1, "x", t(4)),):
        with pytest.raises(A.AssessmentLogError):
            A.evolve(short, event)  # no second item


# --- values and commands refuse what is malformed -----------------------------------------------------------------------------


def test_assessment_commands_are_made_at_utc_times_with_ids() -> None:
    naive = datetime(2027, 1, 1)
    seoul = datetime(2027, 1, 1, 9, tzinfo=timezone(timedelta(hours=9)))
    makers = (
        lambda w: A.Begin("assessment-synthetic-1", CHILD, AssessmentKind.PRE, ITEMS, w), lambda w: A.Prompt(0, w), lambda w: A.Repeat(0, w),
        lambda w: A.RecordResponse(answer_for(ITEMS[0], 0), w), lambda w: A.Acknowledge(0, w), lambda w: A.End(w),
        lambda w: A.Withdraw("child_stopped", w),
    )
    for make in makers:
        for bad in (naive, seoul):
            with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
                make(bad)
        assert make(datetime(2027, 1, 1, tzinfo=UTC)) is not None
    with pytest.raises(ValueError, match="^a session id is a short identifier$"):
        A.Begin("not an id", CHILD, AssessmentKind.PRE, ITEMS, CLOCK)
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        A.Begin("assessment-synthetic-1", "not an id", AssessmentKind.PRE, ITEMS, CLOCK)
    with pytest.raises(ValueError, match="^a withdrawal reason is a short identifier$"):
        A.Withdraw("a reason with spaces", CLOCK)


def test_a_session_that_ended_with_fewer_responses_than_items_has_no_scores_and_says_so() -> None:
    """J forbids it (S1): `scores` zips items and responses strictly, so a state that breaks J is an error and not a short list of scores."""
    ended = run_through(begun())
    assert len(ended.scores()) == len(ended.items)
    corrupt = A.AssessmentSession(ended.session_id, ended.child_id, ended.kind, ended.items, A.Status.ENDED, A.Phase.PROMPT_DUE, ended.moves,
                                  ended.responses[:-1], ended.last_at, ended.version)
    with pytest.raises(ValueError, match="zip"):
        corrupt.scores()
    longer = A.AssessmentSession(ended.session_id, ended.child_id, ended.kind, ended.items[:-1], A.Status.ENDED, A.Phase.PROMPT_DUE, ended.moves,
                                 ended.responses, ended.last_at, ended.version)
    with pytest.raises(ValueError, match="zip"):
        longer.scores()


def test_a_withdrawal_keeps_its_reason_and_every_event_of_a_session_adds_one_to_its_version() -> None:
    session = begun()
    assert session.version == 1
    events = A.decide(session, A.Withdraw("child_stopped", at(days=21, minutes=1)))
    assert events == (A.Withdrawn("child_stopped", at(days=21, minutes=1)),)
    assert A.evolve(session, events[0]).version == 2 and A.evolve(session, events[0]).last_at == at(days=21, minutes=1)
    log: list[A.Event] = [A.Begun(session.session_id, CHILD, AssessmentKind.PRE, ITEMS, CLOCK)]
    state = A.fold(log)
    clock = CLOCK
    for index, item in enumerate(ITEMS):
        clock += timedelta(seconds=10)
        for event in (A.Prompted(index, item.prompt, clock), A.ResponseRecorded(answer_for(item, index), clock), A.Acknowledged(index, A.ack_text(index), clock)):
            log.append(event)
            state = A.evolve(state, event)
            assert state.version == len(log)  # one more for each event, from 1 at `Begun`
    assert A.fold(log) == state
