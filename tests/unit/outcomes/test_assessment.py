"""The assessment session: the scripted envelope, neutrality, the leak check of the stems, the locked order, scoring of `choice` and
`explain` answers and the refusals with their exact messages (OUT-I2, OUT-I4). Synthetic questions and answers only."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction

import pytest

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import Exposure, SessionFact
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import LEARNER, RUBRIC, answer_for, at, choice_item, claim_pin, explain_item

ITEMS = (choice_item(0), explain_item(1), choice_item(2))
CLOCK = at(days=21)
CLAIM_0 = ClaimKey("inq-a1", "c1")  # the claim of `ITEMS[0]`: its concealed term is "validity"


def begun(kind: AssessmentKind = AssessmentKind.PRE, items=ITEMS) -> A.AssessmentSession:
    outcome = A.decide(None, A.Begin("assessment-synthetic-1", LEARNER, kind, items, CLOCK))
    assert not isinstance(outcome, Rejection), outcome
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


def stem(prompt: str, *forms: str, allow: tuple[str, ...] = (), item: A.Item | None = None) -> A.Item:
    """A question about claim 0 whose stem is `prompt` and whose concealed term is `forms` (the claim's, "validity", by default)."""
    return dataclasses.replace(item or choice_item(0), prompt=prompt, concealed=(TermSpec(forms or ("validity",), allow),))


def begin(*items: A.Item) -> A.Begin:
    return A.Begin("assessment-synthetic-1", LEARNER, AssessmentKind.PRE, items, CLOCK)


# --- OUT-I2 ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I2", "unit")
def test_correct_and_wrong_answers_get_identical_acknowledgements() -> None:
    heard = []
    for item, kinds in ((ITEMS[0], ("answered", "wrong")), (ITEMS[1], ("answered", "wrong", "partial", "doubtful", "refused", "none"))):
        for kind in kinds:
            session = apply(begun(items=(item,)), A.Prompt(0, t(1)))
            session = apply(session, A.RecordResponse(answer_for(item, 0, kind=kind), t(2)))
            session = apply(session, A.Acknowledge(0, t(3)))
            heard.append(session.moves[-1])
    assert {move.text for move in heard} == {"Thank you."} and len(heard) == 8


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
    "Which statement about validity holds?",  # the term itself
    "Which statement about VALIDITY holds?",  # in capitals
    "Which statement about valídity holds?",  # with an accent
    "Which statement about valid​ity holds?",  # with a zero-width space inside
    "Validity, in the end, is what we are asking about.",  # at the start, with punctuation
    "Spell it with me: v-a-l-i-d-i-t-y",  # spelled out
    "v a l i d i t y is what we call it",  # spelled out with spaces
])
def test_a_stem_that_states_its_claims_concealed_term_is_refused_whatever_the_format(prompt: str) -> None:
    for item in (stem(prompt), stem(prompt, item=explain_item(0))):
        refused(A.decide(None, begin(ITEMS[2], item)), "stem_leaks", "a question's stem states a concealed term of its own claim")


@pytest.mark.invariant("OUT-I2", "unit")
def test_a_stem_leaks_by_any_form_of_the_term_and_not_inside_an_allow_pattern() -> None:
    aliased = stem("Which argument has a valid form?", "validity", "valid form")  # an alias of the term is a form of it
    assert A.stem_leaks(aliased)
    sound = stem("Is the argument sound?", "sound", allow=("sound of",))
    assert A.stem_leaks(sound)
    assert not A.stem_leaks(stem("What is the sound of silence in an argument?", "sound", allow=("sound of",)))
    assert not A.stem_leaks(stem("Is the argument sound of mind?", "sound", allow=("sound of",)))  # the whole match lies inside the allow-pattern


@pytest.mark.invariant("OUT-I2", "unit")
def test_a_stem_that_does_not_state_the_term_is_fine_and_so_are_options_that_do() -> None:
    near = ("Which argument is valid?", "Which of these is the strength of an argument's form?", "A partly spelled val-idity is no leak.")
    for prompt in near:
        assert not A.stem_leaks(stem(prompt))
        assert not isinstance(A.decide(None, begin(stem(prompt))), Rejection)
    item = choice_item(0)  # its options say "a statement of validity": a published `choice` question's options may (CUR-D6)
    assert any("validity" in option.text for option in item.options) and not A.stem_leaks(item)
    assert not isinstance(A.decide(None, begin(item)), Rejection)
    assert not A.stem_leaks(dataclasses.replace(stem("Which statement about validity holds?"), concealed=()))  # nothing concealed: nothing leaks


@pytest.mark.invariant("OUT-I2", "unit")
def test_a_stem_is_checked_against_its_own_claims_terms_and_every_item_is_checked() -> None:
    other = stem("Which statement about soundness holds?", "validity")  # another claim's term is not this claim's concealed term
    assert not A.stem_leaks(other)
    clean = ITEMS[2]
    refused(A.decide(None, begin(clean, ITEMS[1], stem("Which statement about validity holds?"))), "stem_leaks",
            "a question's stem states a concealed term of its own claim")  # the last item leaks
    refused(A.decide(None, begin(stem("Which statement about validity holds?"), clean)), "stem_leaks",
            "a question's stem states a concealed term of its own claim")  # the first


@pytest.mark.invariant("OUT-I2", "unit")
def test_the_session_has_begun_with_its_items_and_a_repeat_of_begin_changes_nothing() -> None:
    session = begun()
    assert (session.session_id, session.learner_id, session.kind, session.items, session.version) == \
        ("assessment-synthetic-1", LEARNER, AssessmentKind.PRE, ITEMS, 1)
    assert A.decide(session, A.Begin("assessment-synthetic-1", LEARNER, AssessmentKind.PRE, ITEMS, t(5))) == ()
    for other in (A.Begin("assessment-synthetic-1", "learner-other", AssessmentKind.PRE, ITEMS, CLOCK),
                  A.Begin("assessment-synthetic-1", LEARNER, AssessmentKind.POST, ITEMS, CLOCK)):
        refused(A.decide(session, other), "session_exists", "the session id is taken")


# --- the other refusals --------------------------------------------------------------------------------------------------------


def test_a_session_needs_items_and_well_formed_ones() -> None:
    refused(A.decide(None, begin()), "no_items", "an assessment has items")
    good_choice, good_explain = choice_item(0), explain_item(1)
    for bad in (
        dataclasses.replace(good_choice, options=good_choice.options[:1]),  # one option
        dataclasses.replace(good_choice, options=tuple(dataclasses.replace(o, correct=False) for o in good_choice.options)),  # none holds
        dataclasses.replace(good_choice, options=tuple(dataclasses.replace(o, correct=True) for o in good_choice.options)),  # all hold
        dataclasses.replace(good_choice, options=(good_choice.options[0], good_choice.options[0])),  # an option twice
        dataclasses.replace(good_choice, rubric=RUBRIC),  # a choice question with a rubric
        dataclasses.replace(good_explain, rubric=()),  # no rubric
        dataclasses.replace(good_explain, rubric=(RUBRIC[0], RUBRIC[0])),  # an element twice
        dataclasses.replace(good_explain, options=good_choice.options),  # an explain question with options
        dataclasses.replace(good_choice, prompt="  "),
    ):
        refused(A.decide(None, begin(bad)), "item_malformed", "an item is not a well-formed choice or explain question")
    leaking = stem("Which statement about validity holds?")
    refused(A.decide(None, begin(leaking, dataclasses.replace(good_choice, options=()))), "item_malformed",
            "an item is not a well-formed choice or explain question")  # malformed is judged before leaking


def test_the_problems_of_an_item_are_named() -> None:
    good, text = choice_item(0), explain_item(1)
    assert good.problems() == () and text.problems() == ()
    assert dataclasses.replace(good, prompt=" ").problems() == ("prompt_empty",)
    assert dataclasses.replace(good, options=good.options[:1]).problems() == ("choice_options",)
    assert dataclasses.replace(good, options=(*good.options, good.options[0])).problems() == ("choice_options",)  # an option twice
    two_right = (dataclasses.replace(good.options[0], correct=True), dataclasses.replace(good.options[1], correct=True), good.options[2])
    assert dataclasses.replace(good, options=two_right).problems() == ("choice_options",)
    assert dataclasses.replace(good, rubric=RUBRIC).problems() == ("choice_options",)
    assert dataclasses.replace(text, rubric=()).problems() == ("explain_shape",)
    assert dataclasses.replace(text, rubric=(RUBRIC[0], RUBRIC[0])).problems() == ("explain_shape",)
    assert dataclasses.replace(text, options=good.options).problems() == ("explain_shape",)
    assert dataclasses.replace(text, prompt="", rubric=()).problems() == ("prompt_empty", "explain_shape")


def test_an_item_names_its_claim_by_inquiry_and_claim_whatever_the_version() -> None:
    one, two = choice_item(0), dataclasses.replace(choice_item(0), claim=claim_pin("inq-a1", "c1", version=2))
    assert one.claim != two.claim and one.claim_key == two.claim_key == CLAIM_0
    assert dataclasses.replace(one, claim=claim_pin("inq-a1", "c2")).claim_key == ClaimKey("inq-a1", "c2")


def test_a_response_answers_the_item_being_asked_with_a_shape_that_item_can_have() -> None:
    session = apply(begun(), A.Prompt(0, t(1)))
    refused(A.decide(session, A.RecordResponse(answer_for(ITEMS[1], 1), t(2))), "no_open_prompt", "a response answers the item being asked")
    refused(A.decide(session, A.RecordResponse(A.Response(0, A.Outcome.ANSWERED, choice_id="o-stranger"), t(2))), "response_does_not_fit",
            "the response is not one this item can have")
    refused(A.decide(session, A.RecordResponse(answer_for(ITEMS[1], 0), t(2))), "response_does_not_fit",
            "the response is not one this item can have")  # an explain answer to a choice item
    wrong = next(o for o in ITEMS[0].options if not o.correct)
    refused(A.decide(session, A.RecordResponse(A.Response(0, A.Outcome.ANSWERED, choice_id=wrong.option_id, score=Fraction(1)), t(2))),
            "response_does_not_fit", "the response is not one this item can have")  # the wrong option scored as if it held
    refused(A.decide(begun(), A.RecordResponse(answer_for(ITEMS[0], 0), t(2))), "no_open_prompt", "a response answers the item being asked")
    on_explain = apply(apply(apply(session, A.RecordResponse(answer_for(ITEMS[0], 0), t(2))), A.Acknowledge(0, t(3))), A.Prompt(1, t(4)))
    forged = A.Response(1, A.Outcome.ANSWERED, transcript=RedactedText("synthetic words"), found=("e1",), score=Fraction(1), grade=A.Grade.CONFIDENT)
    refused(A.decide(on_explain, A.RecordResponse(forged, t(5))), "response_does_not_fit", "the response is not one this item can have")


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


def test_a_learner_who_stops_ends_the_session_as_withdrawn_and_nothing_follows() -> None:
    session = apply(apply(begun(), A.Prompt(0, t(1))), A.Withdraw("learner_stopped", t(2)))
    assert session.status is A.Status.WITHDRAWN and session.scores() == () and session.cursor == 0
    assert A.decide(session, A.Withdraw("consent_revoked", t(3))) == ()
    for command in (A.Prompt(0, t(3)), A.Repeat(0, t(3)), A.RecordResponse(answer_for(ITEMS[0], 0), t(3)), A.Acknowledge(0, t(3)), A.End(t(3))):
        refused(A.decide(session, command), "session_over", "the assessment is over")
    ended = run_through(begun())
    refused(A.decide(ended, A.Withdraw("learner_stopped", t(99))), "session_over", "the assessment has ended")
    refused(A.decide(ended, A.Prompt(0, t(99))), "session_over", "the assessment is over")
    refused(A.decide(None, A.Prompt(0, t(1))), "no_such_session", "the session has not begun")
    refused(A.decide(None, A.Withdraw("learner_stopped", t(1))), "no_such_session", "the session has not begun")


def test_a_withdrawal_may_come_before_the_time_of_the_last_move() -> None:
    session = apply(begun(), A.Prompt(0, t(10)))
    assert not isinstance(A.decide(session, A.Withdraw("learner_stopped", t(9))), Rejection)  # the learner's stop is never refused for its time


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not an assessment command$"):
        A.decide(begun(), object())  # type: ignore[arg-type]


# --- OUT-I4 in the session ----------------------------------------------------------------------------------------------------


def exposure_of(claim: ClaimKey, started: datetime, closed: datetime | None, concealed: bool = False) -> Exposure:
    return Exposure((SessionFact("lesson-1", frozenset({claim}), frozenset({claim}) if concealed else frozenset(), started, closed),))


@pytest.mark.invariant("OUT-I4", "unit")
def test_a_claim_exposed_six_days_ago_is_postponed_and_one_exposed_seven_days_ago_is_given() -> None:
    now = at(days=30)
    session = begun(AssessmentKind.DELAYED)
    six = exposure_of(CLAIM_0, now - timedelta(days=8), now - timedelta(days=6))
    refused(A.decide(session, A.Prompt(0, now, six)), "delayed_item_too_soon", "the claim was exposed less than seven days ago")
    seven = exposure_of(CLAIM_0, now - timedelta(days=8), now - timedelta(days=7))
    assert A.decide(session, A.Prompt(0, now, seven)) == (A.Prompted(0, ITEMS[0].prompt, now),)
    just_short = exposure_of(CLAIM_0, now - timedelta(days=8), now - timedelta(days=7) + timedelta(seconds=1))
    refused(A.decide(session, A.Prompt(0, now, just_short)), "delayed_item_too_soon", "the claim was exposed less than seven days ago")


@pytest.mark.invariant("OUT-I4", "unit")
def test_a_delayed_item_is_never_given_without_the_exposure_read_in_its_own_transaction() -> None:
    refused(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, at(days=30))), "exposure_unknown",
            "a delayed item is given on the exposure index of its own transaction")
    assert A.decide(begun(AssessmentKind.PRE), A.Prompt(0, at(days=30))) == (A.Prompted(0, ITEMS[0].prompt, at(days=30)),)  # no index needed
    assert A.decide(begun(AssessmentKind.POST), A.Prompt(0, at(days=30))) == (A.Prompted(0, ITEMS[0].prompt, at(days=30)),)


@pytest.mark.invariant("OUT-I4", "unit")
def test_an_open_session_that_exposes_the_claim_postpones_the_item_and_a_concealing_one_does_not() -> None:
    now = at(days=30)
    session = begun(AssessmentKind.DELAYED)
    paused = exposure_of(CLAIM_0, now - timedelta(days=20), None)  # open, paused for days: counts as now
    refused(A.decide(session, A.Prompt(0, now, paused)), "delayed_item_too_soon", "the claim was exposed less than seven days ago")
    concealing = exposure_of(CLAIM_0, now - timedelta(days=20), None, concealed=True)
    assert not isinstance(A.decide(session, A.Prompt(0, now, concealing)), Rejection)


@pytest.mark.invariant("OUT-I4", "unit")
def test_an_index_of_closed_sessions_only_lets_an_item_through_that_breaks_p() -> None:
    """The counterexample to induction of OUT-I4: a paused session that exposes the claim is not in an index built from closed sessions."""
    now = at(days=30)
    paused = SessionFact("lesson-1", frozenset({CLAIM_0}), frozenset(), now - timedelta(days=20), None)
    stale = Exposure(())  # what an index of closed sessions holds: nothing
    session = apply(begun(AssessmentKind.DELAYED), A.Prompt(0, now, stale))  # accepted, because the index is stale ...
    from tests.property.outcomes import oracles

    assert not oracles.j4(session, [paused])  # ... and P is broken: the session resumes tomorrow and teaches the claim
    assert isinstance(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, now, Exposure((paused,)))), Rejection)  # S1: open counts as now


@pytest.mark.invariant("OUT-I4", "unit")
def test_another_claims_exposure_does_not_postpone_this_claim() -> None:
    now = at(days=30)
    other = exposure_of(ClaimKey("inq-b1", "c1"), now - timedelta(days=2), now - timedelta(days=1))
    assert not isinstance(A.decide(begun(AssessmentKind.DELAYED), A.Prompt(0, now, other)), Rejection)


@pytest.mark.invariant("OUT-I4", "unit")
def test_every_question_about_a_claim_waits_for_the_claim_whatever_version_the_question_pins() -> None:
    now = at(days=30)
    versioned = dataclasses.replace(choice_item(0, 1), claim=claim_pin("inq-a1", "c1", version=2))  # the same claim, pinned at version 2
    session = begun(AssessmentKind.DELAYED, items=(choice_item(0, 0), versioned, explain_item(0)))
    six = exposure_of(CLAIM_0, now - timedelta(days=8), now - timedelta(days=6))
    refused(A.decide(session, A.Prompt(0, now, six)), "delayed_item_too_soon", "the claim was exposed less than seven days ago")
    seven = exposure_of(CLAIM_0, now - timedelta(days=8), now - timedelta(days=7))
    session = apply(session, A.Prompt(0, now, seven))
    session = apply(apply(session, A.RecordResponse(answer_for(session.items[0], 0), now + timedelta(seconds=1))),
                    A.Acknowledge(0, now + timedelta(seconds=2)))
    refused(A.decide(session, A.Prompt(1, now + timedelta(seconds=3), six)), "delayed_item_too_soon", "the claim was exposed less than seven days ago")
    assert not isinstance(A.decide(session, A.Prompt(1, now + timedelta(seconds=3), seven)), Rejection)


# --- scoring ------------------------------------------------------------------------------------------------------------------


def test_scoring_an_item_by_what_the_learner_did() -> None:
    choice, explain = ITEMS[0], ITEMS[1]
    q0, q1 = choice.question_id, explain.question_id
    assert A.score(0, choice, answer_for(choice, 0, kind="answered")) == A.ItemScore(0, q0, choice.claim, A.Format.CHOICE, Fraction(1), False)
    assert A.score(0, choice, answer_for(choice, 0, kind="wrong")) == A.ItemScore(0, q0, choice.claim, A.Format.CHOICE, Fraction(0), False)
    for kind in ("refused", "none"):  # an item with no answer scores nothing and is not reviewed
        assert A.score(0, choice, answer_for(choice, 0, kind=kind)) == A.ItemScore(0, q0, choice.claim, A.Format.CHOICE, Fraction(0), False)
        assert A.score(1, explain, answer_for(explain, 1, kind=kind)) == A.ItemScore(1, q1, explain.claim, A.Format.EXPLAIN, Fraction(0), False)
    assert A.score(1, explain, answer_for(explain, 1, kind="answered")).score == Fraction(1)
    assert A.score(1, explain, answer_for(explain, 1, kind="partial")).score == Fraction(1, 2)  # the share of the rubric found
    assert A.score(1, explain, answer_for(explain, 1, kind="wrong")) == A.ItemScore(1, q1, explain.claim, A.Format.EXPLAIN, Fraction(0), False)


def test_a_doubtful_explain_answer_goes_to_the_blind_reviewer_with_the_score_it_was_recorded_with() -> None:
    explain = ITEMS[1]
    nothing = A.score(1, explain, answer_for(explain, 1, kind="doubtful"))
    assert nothing == A.ItemScore(1, explain.question_id, explain.claim, A.Format.EXPLAIN, Fraction(0), True)
    half = A.Response(1, A.Outcome.ANSWERED, transcript=RedactedText("synthetic words"), found=("e1",), score=Fraction(1, 2), grade=A.Grade.DOUBTFUL)
    assert half.fits(explain) and A.score(1, explain, half).needs_review and A.score(1, explain, half).score == Fraction(1, 2)
    confident = dataclasses.replace(half, grade=A.Grade.CONFIDENT)
    assert not A.score(1, explain, confident).needs_review


def test_only_a_session_that_ended_has_scores() -> None:
    ended = run_through(begun())
    assert [(s.index, s.score, s.format, s.needs_review) for s in ended.scores()] == [
        (0, Fraction(1), A.Format.CHOICE, False), (1, Fraction(0), A.Format.EXPLAIN, False), (2, Fraction(0), A.Format.CHOICE, False)]
    assert [s.claim for s in ended.scores()] == [item.claim for item in ITEMS]
    assert begun().scores() == ()
    assert apply(begun(), A.Withdraw("learner_stopped", t(1))).scores() == ()
    running = apply(begun(), A.Prompt(0, t(1)))
    assert running.scores() == ()


def test_a_response_has_the_shape_its_outcome_and_item_allow() -> None:
    choice, explain = ITEMS[0], ITEMS[1]
    right = next(o for o in choice.options if o.correct)
    wrong = next(o for o in choice.options if not o.correct)
    text = RedactedText("synthetic words")
    assert A.Response(0, A.Outcome.ANSWERED, choice_id=right.option_id, score=Fraction(1)).fits(choice)
    assert A.Response(0, A.Outcome.ANSWERED, choice_id=wrong.option_id, score=Fraction(0)).fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=right.option_id, score=Fraction(0)).fits(choice)  # the score the content gives only
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=wrong.option_id, score=Fraction(1)).fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id="o-stranger").fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED).fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=right.option_id, score=Fraction(1), transcript=text).fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=right.option_id, score=Fraction(1), grade=A.Grade.CONFIDENT).fits(choice)
    assert not A.Response(0, A.Outcome.ANSWERED, choice_id=right.option_id, score=Fraction(1), found=("e1",)).fits(choice)
    both = A.Response(1, A.Outcome.ANSWERED, transcript=text, found=("e1", "e2"), score=Fraction(1), grade=A.Grade.CONFIDENT)
    assert both.fits(explain) and dataclasses.replace(both, grade=A.Grade.DOUBTFUL).fits(explain)
    assert A.Response(1, A.Outcome.ANSWERED, transcript=text, grade=A.Grade.DOUBTFUL).fits(explain)  # nothing found: score 0
    assert not dataclasses.replace(both, found=("e1",)).fits(explain)  # half of the rubric, scored in full
    assert not dataclasses.replace(both, found=("e1", "e1"), score=Fraction(1)).fits(explain)  # an element twice
    assert not dataclasses.replace(both, found=("e1", "e9")).fits(explain)  # an element the rubric has not
    assert not dataclasses.replace(both, grade=None).fits(explain) and not dataclasses.replace(both, transcript=None).fits(explain)
    assert not dataclasses.replace(both, choice_id="o0").fits(explain)
    for outcome in (A.Outcome.REFUSED, A.Outcome.NO_RESPONSE):
        assert A.Response(0, outcome).fits(choice) and A.Response(1, outcome).fits(explain)
        assert not A.Response(0, outcome, choice_id=right.option_id).fits(choice)
        assert not A.Response(1, outcome, transcript=text).fits(explain)
        assert not A.Response(1, outcome, grade=A.Grade.CONFIDENT).fits(explain)
        assert not A.Response(1, outcome, found=("e1",)).fits(explain)
        assert not A.Response(0, outcome, score=Fraction(1)).fits(choice)


def test_a_learners_words_never_appear_in_a_repr() -> None:
    response = A.Response(1, A.Outcome.ANSWERED, transcript=RedactedText("synthetic secret words"), grade=A.Grade.CONFIDENT)
    assert "secret" not in repr(response) and "secret" not in repr(apply(apply(begun(), A.Prompt(0, t(1))), A.Withdraw("learner_stopped", t(2))))


# --- the locked order and the blind sample --------------------------------------------------------------------------------------


def test_the_order_of_a_learners_items_is_a_function_of_the_locked_inputs_alone() -> None:
    items = tuple(choice_item(n) for n in range(6))
    first = A.order_items(items, "hash-1", 3, AssessmentKind.PRE)
    assert sorted(first, key=lambda i: i.question_id) == sorted(items, key=lambda i: i.question_id) and len(first) == 6
    assert A.order_items(items, "hash-1", 3, AssessmentKind.PRE) == first
    assert A.order_items(tuple(reversed(items)), "hash-1", 3, AssessmentKind.PRE) == first  # not of the order they are given in
    others = {A.order_items(items, h, s, k) for h, s, k in (("hash-2", 3, AssessmentKind.PRE), ("hash-1", 4, AssessmentKind.PRE),
                                                           ("hash-1", 3, AssessmentKind.POST), ("hash-1", 3, AssessmentKind.DELAYED))}
    assert len(others | {first}) > 2  # the protocol, the learner and the test each change the order


def test_the_blind_review_sample_is_deterministic_and_a_percentage() -> None:
    assert not any(A.blind_review_sampled("assessment-1", i, 0) for i in range(50))
    assert all(A.blind_review_sampled("assessment-1", i, 100) for i in range(50))
    assert [A.blind_review_sampled("assessment-1", i, 20) for i in range(60)] == [A.blind_review_sampled("assessment-1", i, 20) for i in range(60)]
    share = sum(A.blind_review_sampled(f"assessment-{n}", i, 20) for n in range(40) for i in range(25)) / 1000
    assert 0.15 < share < 0.25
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
    begun_event = A.Begun("assessment-synthetic-1", LEARNER, AssessmentKind.PRE, ITEMS, CLOCK)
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
        [begun_event, A.Withdrawn("learner_stopped", t(1)), A.Prompted(0, ITEMS[0].prompt, t(2))],  # a move after the learner stopped
        [begun_event, A.Withdrawn("learner_stopped", t(1)), A.Withdrawn("learner_stopped", t(2))],
    ]
    for log in bad:
        with pytest.raises(A.AssessmentLogError, match="^the log is not one that the assessment's commands produce$"):
            A.fold(log)
    assert A.fold([]) is None
    folded = A.fold([begun_event, prompted, response])
    assert folded is not None and folded.phase is A.Phase.ACK_DUE


def test_every_move_at_the_end_of_the_items_is_refused_in_the_log_too() -> None:
    one = (ITEMS[0],)
    short = A.fold([A.Begun("a-1", LEARNER, AssessmentKind.PRE, one, CLOCK), A.Prompted(0, one[0].prompt, t(1)),
                    A.ResponseRecorded(answer_for(one[0], 0), t(2)), A.Acknowledged(0, "Thank you.", t(3))])
    assert short is not None and short.cursor == 1 and short.phase is A.Phase.PROMPT_DUE
    with pytest.raises(A.AssessmentLogError):
        A.evolve(short, A.Prompted(1, "x", t(4)))  # no second item


# --- values and commands refuse what is malformed -----------------------------------------------------------------------------


def test_assessment_commands_are_made_at_utc_times_with_ids() -> None:
    naive = datetime(2027, 1, 1)
    plus_nine = datetime(2027, 1, 1, 9, tzinfo=timezone(timedelta(hours=9)))
    makers = (
        lambda w: A.Begin("assessment-synthetic-1", LEARNER, AssessmentKind.PRE, ITEMS, w), lambda w: A.Prompt(0, w), lambda w: A.Repeat(0, w),
        lambda w: A.RecordResponse(answer_for(ITEMS[0], 0), w), lambda w: A.Acknowledge(0, w), lambda w: A.End(w),
        lambda w: A.Withdraw("learner_stopped", w),
    )
    for make in makers:
        for bad in (naive, plus_nine):
            with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
                make(bad)
        assert make(datetime(2027, 1, 1, tzinfo=UTC)) is not None
    with pytest.raises(ValueError, match="^a session id is a short identifier$"):
        A.Begin("not an id", LEARNER, AssessmentKind.PRE, ITEMS, CLOCK)
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        A.Begin("assessment-synthetic-1", "not an id", AssessmentKind.PRE, ITEMS, CLOCK)
    with pytest.raises(ValueError, match="^a withdrawal reason is a short identifier$"):
        A.Withdraw("a reason with spaces", CLOCK)


def test_a_session_that_ended_with_fewer_responses_than_items_has_no_scores_and_says_so() -> None:
    """J forbids it (S1): `scores` zips items and responses strictly, so a state that breaks J is an error and not a short list of scores."""
    ended = run_through(begun())
    assert len(ended.scores()) == len(ended.items)
    corrupt = A.AssessmentSession(ended.session_id, ended.learner_id, ended.kind, ended.items, A.Status.ENDED, A.Phase.PROMPT_DUE, ended.moves,
                                  ended.responses[:-1], ended.last_at, ended.version)
    with pytest.raises(ValueError, match="zip"):
        corrupt.scores()
    longer = A.AssessmentSession(ended.session_id, ended.learner_id, ended.kind, ended.items[:-1], A.Status.ENDED, A.Phase.PROMPT_DUE, ended.moves,
                                 ended.responses, ended.last_at, ended.version)
    with pytest.raises(ValueError, match="zip"):
        longer.scores()


def test_a_withdrawal_keeps_its_reason_and_every_event_of_a_session_adds_one_to_its_version() -> None:
    session = begun()
    assert session.version == 1
    events = A.decide(session, A.Withdraw("learner_stopped", at(days=21, minutes=1)))
    assert not isinstance(events, Rejection)
    assert events == (A.Withdrawn("learner_stopped", at(days=21, minutes=1)),)
    assert A.evolve(session, events[0]).version == 2 and A.evolve(session, events[0]).last_at == at(days=21, minutes=1)
    log: list[A.Event] = [A.Begun(session.session_id, LEARNER, AssessmentKind.PRE, ITEMS, CLOCK)]
    state = A.fold(log)
    clock = CLOCK
    for index, item in enumerate(ITEMS):
        clock += timedelta(seconds=10)
        for event in (A.Prompted(index, item.prompt, clock), A.ResponseRecorded(answer_for(item, index), clock),
                      A.Acknowledged(index, A.ack_text(index), clock)):
            log.append(event)
            state = A.evolve(state, event)
            assert state.version == len(log)  # one more for each event, from 1 at `Begun`
    assert A.fold(log) == state
