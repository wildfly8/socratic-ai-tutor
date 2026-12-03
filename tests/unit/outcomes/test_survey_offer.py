"""Surveys and the offer's record: the instruments as data, the validation of answers, the survey log's one command, the offer's state machine with its
seven-day window (specs/008-outcomes FR-OUT-6, FR-OUT-12, OUT-D12, SC-OUT-11; T034, T037). Synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import SurveyRow
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import at, owner

# --- the instruments ---------------------------------------------------------------------------------------------------------------


def test_the_instruments_are_data_with_no_family_facing_text() -> None:
    assert set(S.INSTRUMENTS) == {"week1", "end"} and S.INSTRUMENTS["week1"] is S.WEEK1 and S.INSTRUMENTS["end"] is S.END
    for instrument in (S.WEEK1, S.END):
        qids = [q.qid for q in instrument.questions]
        assert len(set(qids)) == len(qids)
        for question in instrument.questions:
            assert question.wording_ref == f"survey.{instrument.instrument_id}.{question.qid}"  # a reference, never wording (OUT-D20)
            assert " " not in question.wording_ref
    assert [q.qid for q in S.WEEK1.questions if q.required] == ["satisfaction", "would_continue"]
    assert {q.qid for q in S.END.questions} >= {"satisfaction", "would_continue", "recommend", "outside_exposure", *S.PRICE_ORDER}
    assert [q.qtype for q in S.END.questions if q.qid in S.PRICE_ORDER] == [S.QType.PRICE] * 4 and S.PRICE_ORDER[0] == "price_too_cheap"
    assert len(set(S.PARENT_INTERVIEW_TOPICS)) == len(S.PARENT_INTERVIEW_TOPICS) >= 8 and len(set(S.TEACHER_INTERVIEW_TOPICS)) == 5


GOOD_END = {"satisfaction": 5, "would_continue": True, "recommend": 9, "price_too_cheap": 2000, "price_cheap": 5000, "price_expensive": 15000,
            "price_too_expensive": 30000, "outside_exposure": False}


def test_valid_answers_have_no_problem_and_the_open_answer_is_optional() -> None:
    assert S.validate(S.END, GOOD_END) == () and S.validate(S.END, {**GOOD_END, "open_feedback": "text"}) == ()
    assert S.validate(S.WEEK1, {"satisfaction": 1, "would_continue": False}) == ()


@pytest.mark.parametrize("answers, problems", [
    ({}, ["satisfaction:missing", "would_continue:missing"]),
    ({"satisfaction": 0, "would_continue": True}, ["satisfaction:invalid"]),
    ({"satisfaction": 6, "would_continue": True}, ["satisfaction:invalid"]),
    ({"satisfaction": True, "would_continue": True}, ["satisfaction:invalid"]),
    ({"satisfaction": 3.0, "would_continue": True}, ["satisfaction:invalid"]),
    ({"satisfaction": 3, "would_continue": 1}, ["would_continue:invalid"]),
    ({"satisfaction": 3, "would_continue": True, "open_feedback": "x" * 2001}, ["open_feedback:invalid"]),
    ({"satisfaction": 3, "would_continue": True, "open_feedback": 5}, ["open_feedback:invalid"]),
    ({"satisfaction": 3, "would_continue": True, "mood": "fine"}, ["unknown_question"]),
])
def test_answers_that_do_not_fit_the_week_one_survey_say_why_without_quoting_them(answers, problems) -> None:
    assert list(S.validate(S.WEEK1, answers)) == problems


def test_the_scales_have_their_ends_and_prices_must_rise() -> None:
    for value, ok in ((-1, False), (0, True), (10, True), (11, False)):
        assert (S.validate(S.END, {**GOOD_END, "recommend": value}) == ()) is ok
    assert S.validate(S.END, {**GOOD_END, "price_too_cheap": 0}) == ("price_too_cheap:invalid",)
    assert S.validate(S.END, {**GOOD_END, "price_cheap": 2000}) == ("prices_not_increasing",)  # equal is not rising
    assert S.validate(S.END, {**GOOD_END, "price_too_expensive": 100}) == ("prices_not_increasing",)
    assert S.validate(S.END, {**GOOD_END, "price_cheap": True}) == ("price_cheap:invalid",)  # a boolean is not a price
    assert S.validate(S.END, {k: v for k, v in GOOD_END.items() if k != "outside_exposure"}) == ("outside_exposure:missing",)
    assert S.validate(S.END, {**GOOD_END, "outside_exposure": "no"}) == ("outside_exposure:invalid",)


def test_the_analysis_row_of_a_response_holds_only_its_scored_answers() -> None:
    row = S.to_row("p-1", S.END, {**GOOD_END, "open_feedback": "a private remark"})
    assert row == SurveyRow("p-1", "end", 5, True, 9, (2000, 5000, 15000, 30000), False)
    assert "private" not in repr(row)
    week = S.to_row("p-2", S.WEEK1, {"satisfaction": 2, "would_continue": False})
    assert week == SurveyRow("p-2", "week1", 2, False, None, None, None)
    assert S.to_row("p-3", S.END, {**GOOD_END, "price_cheap": "x"}).prices is None and S.to_row("p-3", S.END, {}).satisfaction is None


def test_a_guardian_answers_each_survey_once_and_a_repeat_of_the_same_answers_is_a_no_op() -> None:
    first = S.submit((), "end", GOOD_END, at())
    assert first == (S.SurveySubmitted("end", tuple(sorted(GOOD_END.items())), at()),)
    assert S.submit(first, "end", GOOD_END, at(days=1)) == ()
    assert S.submit(first, "end", {**GOOD_END, "satisfaction": 4}, at(days=1)) == Rejection("already_submitted", "a survey is answered once")
    assert S.submit(first, "week1", {"satisfaction": 3, "would_continue": True}, at(days=1))[0].instrument_id == "week1"  # another survey is another
    assert S.submit((), "midway", {}, at()) == Rejection("unknown_instrument", "there is no such survey")
    assert S.submit((), "end", {"satisfaction": 9}, at()).code == "answers_invalid"
    assert S.submit((), "end", {}, at()).detail.startswith("satisfaction:missing,would_continue:missing")


# --- the offer's record -----------------------------------------------------------------------------------------------------------


MADE = at(days=29)
WORD_OFFER, WORD_IMPORT = owner(OwnerAction.RECORD_OFFER, "owner-msg-5"), owner(OwnerAction.IMPORT_ACCEPTANCE, "owner-msg-6")


def made(terms: str = "terms-1") -> O.Offer:
    events = O.decide(None, O.RecordOffer("child-synthetic-1", terms, MADE, WORD_OFFER))
    assert not isinstance(events, Rejection)
    return O.fold(events)


def refused(outcome, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail)


def test_an_offer_is_recorded_on_the_owners_word_with_a_window_of_seven_days() -> None:
    events = O.decide(None, O.RecordOffer("child-synthetic-1", "terms-1", MADE, WORD_OFFER))
    assert events == (O.OfferRecorded("child-synthetic-1", "terms-1", MADE, MADE + timedelta(days=7), "owner-msg-5"),)
    offer = O.evolve(None, events[0])
    assert (offer.status, offer.closes_at, offer.resolved_at, offer.billing_ref) == (O.OfferStatus.OPEN, MADE + O.OFFER_WINDOW, None, None)
    for word in (None, WORD_IMPORT, owner(OwnerAction.ENROLL)):
        refused(O.decide(None, O.RecordOffer("child-synthetic-1", "terms-1", MADE, word)), "owner_word_required", "an offer to families runs only on the owner's word")


def test_one_offer_per_child_and_a_repeat_changes_nothing() -> None:
    offer = made()
    assert O.decide(offer, O.RecordOffer("child-synthetic-1", "terms-1", MADE, WORD_OFFER)) == ()
    refused(O.decide(offer, O.RecordOffer("child-synthetic-1", "terms-2", MADE, WORD_OFFER)), "offer_exists", "one offer per child")
    refused(O.decide(offer, O.RecordOffer("child-synthetic-1", "terms-1", MADE + timedelta(days=1), WORD_OFFER)), "offer_exists", "one offer per child")


@pytest.mark.parametrize("delay, accepted", [(timedelta(0), True), (timedelta(days=3), True), (timedelta(days=7), True),
                                              (timedelta(days=7, seconds=1), False), (timedelta(days=8), False)])
def test_an_acceptance_counts_only_inside_the_seven_days_and_the_last_instant_is_inside(delay: timedelta, accepted: bool) -> None:
    outcome = O.decide(made(), O.ImportAcceptance("billing-1", MADE + delay, WORD_IMPORT))
    if accepted:
        assert outcome == (O.AcceptanceImported("billing-1", MADE + delay),)
    else:
        refused(outcome, "window_closed", "the offer's seven days are over")


def test_an_acceptance_cannot_precede_the_offer_and_needs_an_offer_and_the_owners_word() -> None:
    refused(O.decide(made(), O.ImportAcceptance("billing-1", MADE - timedelta(seconds=1), WORD_IMPORT)), "before_offer", "an acceptance cannot precede the offer")
    refused(O.decide(None, O.ImportAcceptance("billing-1", MADE, WORD_IMPORT)), "no_offer", "no offer was made to this child")
    for word in (None, WORD_OFFER):
        refused(O.decide(made(), O.ImportAcceptance("billing-1", MADE, word)), "owner_word_required",
                "importing what the billing recorded runs only on the owner's word")
        refused(O.decide(made(), O.ImportDecline(MADE, word)), "owner_word_required", "importing what the billing recorded runs only on the owner's word")


def test_an_accepted_offer_is_resolved_and_the_same_acceptance_again_is_a_no_op() -> None:
    accepted = O.evolve(made(), O.AcceptanceImported("billing-1", MADE + timedelta(days=2)))
    assert (accepted.status, accepted.resolved_at, accepted.billing_ref) == (O.OfferStatus.ACCEPTED, MADE + timedelta(days=2), "billing-1")
    assert O.decide(accepted, O.ImportAcceptance("billing-1", MADE + timedelta(days=3), WORD_IMPORT)) == ()
    refused(O.decide(accepted, O.ImportAcceptance("billing-2", MADE + timedelta(days=3), WORD_IMPORT)), "already_resolved", "the offer is resolved")
    refused(O.decide(accepted, O.ImportDecline(MADE + timedelta(days=3), WORD_IMPORT)), "already_resolved", "the offer is resolved")
    refused(O.decide(accepted, O.Expire(MADE + timedelta(days=9))), "already_resolved", "the offer is resolved")


def test_a_declined_offer_is_resolved() -> None:
    declined = O.evolve(made(), O.DeclineImported(MADE + timedelta(days=1)))
    assert (declined.status, declined.resolved_at) == (O.OfferStatus.DECLINED, MADE + timedelta(days=1))
    assert O.decide(declined, O.ImportDecline(MADE + timedelta(days=2), WORD_IMPORT)) == ()
    refused(O.decide(declined, O.ImportAcceptance("billing-1", MADE + timedelta(days=2), WORD_IMPORT)), "already_resolved", "the offer is resolved")
    refused(O.decide(declined, O.Expire(MADE + timedelta(days=9))), "already_resolved", "the offer is resolved")
    refused(O.decide(None, O.ImportDecline(MADE, WORD_IMPORT)), "no_offer", "no offer was made to this child")
    assert O.decide(made(), O.ImportDecline(MADE + timedelta(days=30), WORD_IMPORT)) == (O.DeclineImported(MADE + timedelta(days=30)),)  # a decline is a fact at any time


def test_a_window_that_nobody_accepted_in_expires_after_its_last_instant() -> None:
    refused(O.decide(made(), O.Expire(MADE + timedelta(days=7))), "window_open", "the offer's seven days are not over")
    refused(O.decide(made(), O.Expire(MADE + timedelta(days=3))), "window_open", "the offer's seven days are not over")
    events = O.decide(made(), O.Expire(MADE + timedelta(days=7, seconds=1)))
    assert events == (O.OfferExpired(MADE + timedelta(days=7, seconds=1)),)
    expired = O.evolve(made(), events[0])
    assert (expired.status, expired.resolved_at) == (O.OfferStatus.EXPIRED, MADE + timedelta(days=7, seconds=1))
    assert O.decide(expired, O.Expire(MADE + timedelta(days=9))) == ()
    refused(O.decide(expired, O.ImportAcceptance("billing-1", MADE + timedelta(days=9), WORD_IMPORT)), "already_resolved", "the offer is resolved")
    refused(O.decide(expired, O.ImportDecline(MADE + timedelta(days=9), WORD_IMPORT)), "already_resolved", "the offer is resolved")
    refused(O.decide(None, O.Expire(MADE)), "no_offer", "no offer was made to this child")


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    recorded = O.OfferRecorded("child-synthetic-1", "terms-1", MADE, MADE + timedelta(days=7), "owner-msg-5")
    accepted = O.AcceptanceImported("billing-1", MADE)
    for log in ([accepted], [recorded, recorded], [recorded, accepted, accepted], [recorded, O.DeclineImported(MADE), O.OfferExpired(MADE)],
                [O.OfferExpired(MADE)]):
        with pytest.raises(O.OfferLogError, match="^the log is not one that the offer's commands produce$"):
            O.fold(log)
    assert O.fold([]) is None and O.fold([recorded, accepted]).status is O.OfferStatus.ACCEPTED


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not an offer command$"):
        O.decide(made(), object())  # type: ignore[arg-type]


def test_offer_commands_are_made_at_utc_times_with_references() -> None:
    naive = datetime(2027, 2, 9)
    for make in (lambda: O.RecordOffer("child-synthetic-1", "terms-1", naive, None), lambda: O.ImportAcceptance("billing-1", naive, None),
                 lambda: O.ImportDecline(naive, None), lambda: O.Expire(naive)):
        with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
            make()
        assert make is not None
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        O.RecordOffer("not an id", "terms-1", MADE, None)
    with pytest.raises(ValueError, match="^the reference of the offer's terms is a short identifier$"):
        O.RecordOffer("child-synthetic-1", "terms 1", MADE, None)
    with pytest.raises(ValueError, match="^the reference of the billing record is a short identifier$"):
        O.ImportAcceptance("billing 1", MADE, None)
    assert O.RecordOffer("child-synthetic-1", "terms-1", datetime(2027, 2, 9, tzinfo=UTC), None).made_at.tzinfo is UTC
