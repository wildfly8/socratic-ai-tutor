"""The pilot protocol and its lock: the named edge cases of OUT-I1, the refusals with their exact messages, the logs that are not
ours, and what makes content lockable. Synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction

import pytest

from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.claims import ItemSets, QuestionsPerClaim
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content, draft_endpoints
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.schedule import DayWindow
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, draft_state, locked_state, owner, synthetic_content

LOCK = P.Lock(owner(OwnerAction.LOCK_PROTOCOL, "owner-msg-7"), at(2))


def lock(content: P.ProtocolContent | None = None) -> P.ProtocolState:
    state = P.fold([P.ProtocolDrafted("pilot-synthetic", content or synthetic_content())])
    events = P.decide(state, LOCK)
    assert not isinstance(events, Rejection)
    return P.fold([P.ProtocolDrafted("pilot-synthetic", content or synthetic_content()), *events])


def refused(outcome, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail)


# --- OUT-I1 ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I1", "unit")
def test_an_amendment_after_the_lock_cannot_change_the_primary_endpoint() -> None:
    state = lock()
    refused(P.decide(state, P.Amend(date(2027, 1, 20), "lower the learning threshold", affects_primary=True)),
            "amendment_affects_primary", "no change after the lock may alter the primary decision")
    events = P.decide(state, P.Amend(date(2027, 1, 20), "the owner moved a blackout day"))
    assert events == (P.ProtocolAmended(date(2027, 1, 20), "the owner moved a blackout day", False),)
    amended = P.evolve(state, events[0])
    assert amended.amendments == (P.Amendment(date(2027, 1, 20), "the owner moved a blackout day", False),)
    assert amended.content == state.content and amended.locked_hash == state.locked_hash  # the primary endpoint is untouched
    assert amended.content.endpoint("SC-OUT-4") == state.content.endpoint("SC-OUT-4")


@pytest.mark.invariant("OUT-I1", "unit")
def test_a_locked_protocol_is_never_edited() -> None:
    state = lock()
    tweaked = dataclasses.replace(state.content, endpoints=tuple(
        dataclasses.replace(e, threshold=Fraction(1, 2)) if e.endpoint_id == "SC-OUT-1" else e for e in state.content.endpoints))
    refused(P.decide(state, P.Edit(tweaked)), "protocol_locked", "a locked protocol is never edited")
    refused(P.decide(state, P.Edit(state.content)), "protocol_locked", "a locked protocol is never edited")  # even a repeat


@pytest.mark.invariant("OUT-I1", "unit")
def test_locking_records_the_hash_of_the_content_and_the_owners_reference() -> None:
    content = synthetic_content()
    state = lock(content)
    assert state.status is P.Status.LOCKED and state.locked_hash == P.content_hash(content) == oracles.oracle_hash(content)
    assert state.locked_ref == "owner-msg-7" and state.version == 2
    assert P.decide(state, LOCK) == ()  # locking again changes nothing


@pytest.mark.invariant("OUT-I1", "unit")
def test_locking_runs_only_on_the_owners_word() -> None:
    state = draft_state(synthetic_content())
    for word in (None, owner(OwnerAction.ENROLL), owner(OwnerAction.ISSUE_DECISION)):
        refused(P.decide(state, P.Lock(word, at())), "owner_word_required", "locking the protocol runs only on the owner's word")
    refused(P.decide(lock(), P.Lock(None, at())), "owner_word_required", "locking the protocol runs only on the owner's word")  # a repeat too


@pytest.mark.invariant("OUT-I1", "unit")
def test_the_draft_of_the_pilot_protocol_md_cannot_be_locked_even_on_the_owners_word() -> None:
    state = draft_state(draft_content())
    refused(P.decide(state, LOCK), "content_incomplete",
            "threshold_not_ratified,randomization_invalid,item_sets_invalid,schedule_invalid,price_invalid")


@pytest.mark.invariant("OUT-I1", "unit")
def test_a_closed_protocol_cannot_be_locked_again_or_amended() -> None:
    closed = P.evolve(lock(), P.ProtocolClosed(at(30)))
    refused(P.decide(closed, LOCK), "protocol_closed", "the protocol is closed")
    refused(P.decide(closed, P.Amend(date(2027, 2, 20), "late")), "protocol_closed", "the protocol is closed")
    refused(P.decide(closed, P.Edit(closed.content)), "protocol_locked", "a locked protocol is never edited")
    assert P.decide(closed, P.Close(at(31))) == ()


def test_a_draft_is_amended_by_editing_not_by_amendment_and_is_not_closed() -> None:
    state = draft_state(synthetic_content())
    refused(P.decide(state, P.Amend(date(2027, 1, 20), "x")), "not_locked", "only a locked protocol is amended; a draft is edited")
    refused(P.decide(state, P.Close(at())), "not_locked", "a draft is not closed")


def test_a_draft_is_edited_and_a_repeated_edit_changes_nothing() -> None:
    state = draft_state(synthetic_content())
    other = synthetic_content(tweak=2)
    events = P.decide(state, P.Edit(other))
    assert events == (P.ProtocolEdited(other),)
    edited = P.evolve(state, events[0])
    assert edited.content == other and edited.version == 2 and edited.status is P.Status.DRAFT
    assert P.decide(edited, P.Edit(other)) == ()


def test_the_first_command_drafts_the_protocol_and_a_repeat_changes_nothing() -> None:
    content = synthetic_content()
    assert P.decide(None, P.Draft("pilot-synthetic", content)) == (P.ProtocolDrafted("pilot-synthetic", content),)
    state = draft_state(content)
    assert P.decide(state, P.Draft("pilot-synthetic", synthetic_content(tweak=1))) == ()  # the draft is already there
    refused(P.decide(state, P.Draft("pilot-other", content)), "protocol_exists", "another protocol is already drafted")
    for command in (P.Edit(content), LOCK, P.Amend(date(2027, 1, 20), "x"), P.Close(at())):
        refused(P.decide(None, command), "no_such_protocol", "the protocol is not drafted")


def test_the_locked_protocol_closes_once() -> None:
    state = lock()
    events = P.decide(state, P.Close(at(30)))
    assert events == (P.ProtocolClosed(at(30)),)
    closed = P.evolve(state, events[0])
    assert closed.status is P.Status.CLOSED and closed.locked_hash == state.locked_hash and closed.version == 3
    assert P.decide(closed, P.Close(at(40))) == ()


# --- logs that this aggregate did not produce ---------------------------------------------------------------------------------


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    content = synthetic_content()
    drafted = P.ProtocolDrafted("pilot-synthetic", content)
    good_lock = P.ProtocolLocked(P.content_hash(content), "owner-msg-1", at())
    bad = [
        [P.ProtocolEdited(content)],  # no draft yet
        [drafted, drafted],
        [drafted, P.ProtocolLocked("0" * 64, "owner-msg-1", at())],  # a hash that is not the content's
        [drafted, good_lock, P.ProtocolEdited(content)],  # an edit after the lock
        [drafted, good_lock, P.ProtocolLocked(P.content_hash(content), "owner-msg-1", at())],  # locked twice
        [drafted, good_lock, P.ProtocolAmended(date(2027, 1, 20), "x", True)],  # an amendment that touches the primary decision
        [drafted, P.ProtocolAmended(date(2027, 1, 20), "x", False)],  # an amendment before the lock
        [drafted, P.ProtocolClosed(at())],  # closed before the lock
        [drafted, good_lock, P.ProtocolClosed(at()), P.ProtocolClosed(at())],
    ]
    for log in bad:
        with pytest.raises(P.ProtocolLogError, match="^the log is not one that the protocol's commands produce$"):
            P.fold(log)
    assert P.fold([drafted, good_lock]).locked_hash == P.content_hash(content)
    assert P.fold([]) is None


# --- the hash ---------------------------------------------------------------------------------------------------------------------


def test_the_hash_changes_with_any_field_of_the_content() -> None:
    base = synthetic_content()
    changed = [
        dataclasses.replace(base, version=2),
        dataclasses.replace(base, randomization_seed=8),
        dataclasses.replace(base, target_enrolled=19),
        dataclasses.replace(base, analysis=dataclasses.replace(base.analysis, seed=1)),
        dataclasses.replace(base, eligibility=dataclasses.replace(base.eligibility, bands=("adult", "minor"))),
        dataclasses.replace(base, rule=dataclasses.replace(base.rule, tolerance=Fraction(1, 5))),
        dataclasses.replace(base, endpoints=draft_endpoints()),
        dataclasses.replace(base, item_sets=ItemSets()),
        dataclasses.replace(base, item_sets=dataclasses.replace(base.item_sets, c=base.item_sets.c[:1])),
        dataclasses.replace(base, randomization=base.randomization[::-1]),
        dataclasses.replace(base, questions_per_claim=QuestionsPerClaim(3, 1)),
        dataclasses.replace(base, blind_review_percent=25),
        dataclasses.replace(base, target_monthly_price_cents=1),
        dataclasses.replace(base, schedule=dataclasses.replace(base.schedule, blackout=(date(2027, 2, 2),))),
        dataclasses.replace(base, schedule=dataclasses.replace(base.schedule, utc_offset_minutes=60)),
    ]
    hashes = {P.content_hash(c) for c in (base, *changed)}
    assert len(hashes) == len(changed) + 1
    assert P.content_hash(base) == P.content_hash(synthetic_content())  # and the same content has the same hash every time


# --- what makes content lockable ----------------------------------------------------------------------------------------------


def test_complete_ratified_content_has_no_problem() -> None:
    assert synthetic_content().lock_problems() == ()


@pytest.mark.parametrize("change, problem", [
    (lambda c: dataclasses.replace(c, endpoints=draft_endpoints()), "threshold_not_ratified"),
    (lambda c: dataclasses.replace(c, randomization=(*c.randomization[:-4], "A", "A", "A", "B")), "randomization_invalid"),
    (lambda c: dataclasses.replace(c, randomization=()), "randomization_invalid"),
    (lambda c: dataclasses.replace(c, item_sets=ItemSets()), "item_sets_invalid"),
    (lambda c: dataclasses.replace(c, item_sets=dataclasses.replace(c.item_sets, c=(*c.item_sets.c, c.item_sets.a[0].ref.inquiry))),
     "item_sets_invalid"),
    (lambda c: dataclasses.replace(c, schedule=dataclasses.replace(c.schedule, delay_window_start=14)), "schedule_invalid"),
    (lambda c: dataclasses.replace(c, schedule=dataclasses.replace(c.schedule, enrollment=None)), "schedule_invalid"),
    (lambda c: dataclasses.replace(c, analysis=dataclasses.replace(c.analysis, draws=0)), "analysis_invalid"),
    (lambda c: dataclasses.replace(c, analysis=dataclasses.replace(c.analysis, interval_percent=100)), "analysis_invalid"),
    (lambda c: dataclasses.replace(c, analysis=dataclasses.replace(c.analysis, interval_percent=0)), "analysis_invalid"),
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, learning_endpoint="SC-OUT-404")), "no_primary_endpoint"),
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, learning_endpoint="SC-OUT-1")), "no_primary_endpoint"),  # not mandatory
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, learning_endpoint="SC-OUT-4b")), "no_primary_endpoint"),  # not primary
])
def test_each_flaw_of_the_content_is_a_problem_of_its_own(change, problem: str) -> None:
    assert change(synthetic_content()).lock_problems() == (problem,)


@pytest.mark.parametrize("judged", sorted(P.RULE_ENDPOINTS))
def test_an_endpoint_that_the_decision_rule_judges_cannot_be_left_out_given_another_role_or_only_reported(judged: str) -> None:
    """acceptance-criteria.md: five guardrails and the primary groups. A protocol without the safety guardrail would lock, and a decision on it would
    ignore safety, so the lock refuses it (the rule judges what is in the content, and what is not there is judged by nobody)."""
    content = synthetic_content()
    role = P.RULE_ENDPOINTS[judged]
    left_out = tuple(e for e in content.endpoints if e.endpoint_id != judged)
    assert dataclasses.replace(content, endpoints=left_out).lock_problems() == ("rule_endpoints_missing",)
    other = P.Role.SECONDARY if role is not P.Role.SECONDARY else P.Role.PRIMARY
    regraded = tuple(dataclasses.replace(e, role=other) if e.endpoint_id == judged else e for e in content.endpoints)
    assert dataclasses.replace(content, endpoints=regraded).lock_problems() == ("rule_endpoints_missing",)
    reported = tuple(dataclasses.replace(e, op=P.Op.REPORTED, threshold=None) if e.endpoint_id == judged else e for e in content.endpoints)
    assert dataclasses.replace(content, endpoints=reported).lock_problems() == ("rule_endpoints_missing",)


def test_the_endpoints_the_rule_judges_are_the_five_guardrails_and_the_seven_primary_shares_of_its_groups() -> None:
    guardrails = {i for i, role in P.RULE_ENDPOINTS.items() if role is P.Role.GUARDRAIL}
    primaries = {i for i, role in P.RULE_ENDPOINTS.items() if role is P.Role.PRIMARY}
    assert guardrails == {"SC-OUT-2a", "SC-OUT-3a", "SC-OUT-7", "SC-OUT-8", "SC-OUT-9"}
    assert primaries == {"SC-OUT-1", "SC-OUT-3b", "SC-OUT-3c1", "SC-OUT-3c2", "SC-OUT-5", "SC-OUT-6a", "SC-OUT-6b"}
    assert set(P.RULE_ENDPOINTS) == {e.endpoint_id for e in draft_endpoints() if e.role is not P.Role.SECONDARY and not e.mandatory}
    for endpoint in draft_endpoints():  # the draft of pilot-protocol.md names every one of them, with the role the rule gives it
        if endpoint.endpoint_id in P.RULE_ENDPOINTS:
            assert endpoint.role is P.RULE_ENDPOINTS[endpoint.endpoint_id] and endpoint.op is not P.Op.REPORTED


@pytest.mark.parametrize("change, problem", [
    (lambda c: dataclasses.replace(c, eligibility=P.Eligibility(())), "eligibility_invalid"),
    (lambda c: dataclasses.replace(c, eligibility=P.Eligibility(("adult", "adult"))), "eligibility_invalid"),
    (lambda c: dataclasses.replace(c, eligibility=P.Eligibility(("adult", "teen"))), "eligibility_invalid"),
    (lambda c: dataclasses.replace(c, eligibility=P.Eligibility(("",))), "eligibility_invalid"),
    (lambda c: dataclasses.replace(c, questions_per_claim=QuestionsPerClaim(0, 1)), "assessment_invalid"),
    (lambda c: dataclasses.replace(c, questions_per_claim=QuestionsPerClaim(2, -1)), "assessment_invalid"),
    (lambda c: dataclasses.replace(c, blind_review_percent=101), "assessment_invalid"),
    (lambda c: dataclasses.replace(c, blind_review_percent=-1), "assessment_invalid"),
    (lambda c: dataclasses.replace(c, target_monthly_price_cents=0), "price_invalid"),
    (lambda c: dataclasses.replace(c, target_monthly_price_cents=None), "price_invalid"),
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, tolerance=Fraction(-1, 10))), "rule_invalid"),
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, tolerance=Fraction(11, 10))), "rule_invalid"),
    (lambda c: dataclasses.replace(c, rule=dataclasses.replace(c.rule, max_missed_groups=-1)), "rule_invalid"),
    (lambda c: dataclasses.replace(c, schedule=dataclasses.replace(c.schedule, teaching=DayWindow(1, 13))), "schedule_invalid"),
    (lambda c: dataclasses.replace(c, schedule=dataclasses.replace(c.schedule, teaching=DayWindow(1, 15))), "schedule_invalid"),
])
def test_content_that_could_never_be_used_is_not_lockable(change, problem: str) -> None:
    """A locked protocol is never edited (OUT-I1), so what cannot work must be caught before the lock: nobody eligible, no `choice` question for a
    claim, no price for SC-OUT-9's ceiling, a rule that can never say go, a teaching window that is not the fourteen days that SC-OUT-5 counts (OUT-D18)."""
    assert change(synthetic_content()).lock_problems() == (problem,)


def test_the_edges_of_what_is_usable_are_usable() -> None:
    content = synthetic_content()
    edges = [dataclasses.replace(content, eligibility=P.Eligibility(("minor",))),
             dataclasses.replace(content, eligibility=P.Eligibility(("adult", "minor"))),
             dataclasses.replace(content, questions_per_claim=QuestionsPerClaim(1, 0)),
             dataclasses.replace(content, blind_review_percent=0), dataclasses.replace(content, blind_review_percent=100),
             dataclasses.replace(content, target_monthly_price_cents=1),
             dataclasses.replace(content, rule=dataclasses.replace(content.rule, tolerance=Fraction(0), max_missed_groups=0)),
             dataclasses.replace(content, rule=dataclasses.replace(content.rule, tolerance=Fraction(1)))]
    assert [c.lock_problems() for c in edges] == [()] * len(edges)


def test_reported_endpoints_need_no_ratification_and_every_other_one_does() -> None:
    content = synthetic_content()
    one = tuple(dataclasses.replace(e, ratified=False) if e.endpoint_id == "SC-OUT-9" else e for e in content.endpoints)
    assert dataclasses.replace(content, endpoints=one).lock_problems() == ("threshold_not_ratified",)
    reported = tuple(dataclasses.replace(e, ratified=False) if e.op is P.Op.REPORTED else e for e in content.endpoints)
    assert dataclasses.replace(content, endpoints=reported).lock_problems() == ()


@pytest.mark.parametrize("arms, target, usable", [
    (tuple("AABB"), 4, True),
    (tuple("AABBABBA"), 8, True),
    (tuple("AABBABBA"), 5, True),  # longer than the target is fine: spare numbers
    (tuple("AABB"), 5, False),  # shorter than the target
    (tuple("AABB"), 0, False),
    (tuple("AABBA"), 4, False),  # not a whole number of blocks
    (tuple("AAAB"), 4, False),  # a block of three of one arm
    ((*tuple("AABBAABB")[:7], "C"), 8, False),  # an arm that is neither A nor B
    (tuple("AAAABBBB"), 8, False),  # balanced overall, not block by block
    ((), 1, False),
])
def test_a_randomization_list_is_blocks_of_four_with_two_of_each_arm_and_at_least_the_target(arms, target, usable) -> None:
    assert P.balanced(arms, target) is usable


def test_the_decision_rule_names_an_endpoint_and_the_others_are_judged_by_group() -> None:
    content = synthetic_content()
    primary = content.endpoint("SC-OUT-4")
    assert primary is not None and primary.mandatory and primary.role is P.Role.PRIMARY and primary.interval_floor == Fraction(0)
    assert content.endpoint("nope") is None
    groups = {e.group for e in content.endpoints if e.role is P.Role.PRIMARY and not e.mandatory}
    assert groups == {"SC-OUT-1", "SC-OUT-3", "SC-OUT-5", "SC-OUT-6"}


# --- values and commands refuse what is malformed -----------------------------------------------------------------------------


def test_an_endpoint_has_a_threshold_unless_it_is_only_reported() -> None:
    with pytest.raises(ValueError, match="^a reported endpoint has no threshold and every other endpoint has one$"):
        P.Endpoint("SC-OUT-X", P.Role.SECONDARY, P.Op.REPORTED, Fraction(1), "g")
    with pytest.raises(ValueError, match="^a reported endpoint has no threshold and every other endpoint has one$"):
        P.Endpoint("SC-OUT-X", P.Role.SECONDARY, P.Op.GE, None, "g")
    with pytest.raises(ValueError, match="^an endpoint id is a short identifier$"):
        P.Endpoint("not an id", P.Role.SECONDARY, P.Op.GE, Fraction(1), "g")
    with pytest.raises(ValueError, match="^an endpoint group is a short identifier$"):
        P.Endpoint("SC-OUT-X", P.Role.SECONDARY, P.Op.GE, Fraction(1), "not a group")


def test_commands_are_made_at_utc_times_and_amendments_say_why() -> None:
    naive = datetime(2027, 1, 1)
    seoul = datetime(2027, 1, 1, 9, tzinfo=timezone(timedelta(hours=9)))
    for bad in (naive, seoul):
        for make in (lambda bad=bad: P.Lock(None, bad), lambda bad=bad: P.Close(bad)):
            with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
                make()
    for reason in ("", "   ", "x" * 501):
        with pytest.raises(ValueError, match="^an amendment says why, in at most 500 characters$"):
            P.Amend(date(2027, 1, 20), reason)
    assert P.Amend(date(2027, 1, 20), "x" * 500).reason == "x" * 500
    with pytest.raises(ValueError, match="^a protocol id is a short identifier$"):
        P.Draft("not an id", synthetic_content())


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not a protocol command$"):
        P.decide(locked_state(synthetic_content()), object())  # type: ignore[arg-type]


# --- the declared age bands -----------------------------------------------------------------------------------------------------


def test_the_pilot_admits_the_bands_the_owner_names_and_a_band_the_gate_does_not_know_is_invalid() -> None:
    assert (P.BAND_ADULT, P.BAND_MINOR) == ("adult", "minor") and sorted(P.BANDS) == ["adult", "minor"]
    adults = P.Eligibility()
    assert adults.bands == ("adult",) and adults.admits("adult") and not adults.admits("minor") and not adults.admits("") and adults.valid()
    both = P.Eligibility(["adult", "minor"])  # type: ignore[arg-type]
    assert both.bands == ("adult", "minor") and both.admits("minor") and both.valid()
    assert not P.Eligibility(()).valid() and not P.Eligibility(("adult", "adult")).valid() and not P.Eligibility(("adult", "senior")).valid()
