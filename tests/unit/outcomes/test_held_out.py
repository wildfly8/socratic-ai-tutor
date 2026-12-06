"""Held-out confinement as pure functions (OUT-P1 S1 and S3): the held-out claims at each schedule boundary and the sessions the delay-window
job must end. Synthetic claims only."""

from __future__ import annotations

import dataclasses

import pytest

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey, ClaimPin
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.held_out import held_out_claims, lessons_to_end
from tests.property.outcomes.strategies import A_ROWS, ALL_CLAIMS, B_ROWS, at, claim_pin, synthetic_content

CONTENT = synthetic_content(size=3)  # A: inq-a1/c1, inq-a1/c2, inq-a2/c1; B: inq-b1/c1, inq-b1/c2, inq-b2/c1; C: the inquiries inq-c1, inq-c2
A_PINS = frozenset(claim_pin(r[0], r[1]) for r in A_ROWS[:3])
B_PINS = frozenset(claim_pin(r[0], r[1]) for r in B_ROWS[:3])
A_KEYS = frozenset(ALL_CLAIMS[:3])
B_KEYS = frozenset(ALL_CLAIMS[3:6])
C_KEYS = frozenset(ALL_CLAIMS[6:])


def enrollment(arm: str = "A", **changes) -> E.Enrollment:
    base = E.Enrollment(1, "learner-synthetic-1", "participant-1", arm, "typical", 1, None, at())
    return dataclasses.replace(base, **changes)


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_held_out_set_at_each_schedule_boundary() -> None:
    enrolled = enrollment("A")  # taught A, held out B
    assert held_out_claims(CONTENT, enrolled) == B_PINS  # from the enrollment, through teaching: U
    opened = dataclasses.replace(enrolled, window_opened_at=at(days=15))
    assert held_out_claims(CONTENT, opened) == A_PINS | B_PINS  # the delay window: U and T
    completed = dataclasses.replace(opened, status=E.EnrollmentStatus.COMPLETED, ended_at=at(days=30))
    assert held_out_claims(CONTENT, completed) == frozenset()  # the delayed test is complete: released
    other = enrollment("B")  # taught B, held out A
    assert held_out_claims(CONTENT, other) == A_PINS
    assert held_out_claims(CONTENT, dataclasses.replace(other, window_opened_at=at(days=15))) == A_PINS | B_PINS


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_claims_of_set_c_are_never_held_out() -> None:
    """C is taught and never assessed: it is the only content of a session in the delay window, so it is in no held-out set."""
    for arm in ("A", "B"):
        for opened in (None, at(days=15)):
            held = held_out_claims(CONTENT, enrollment(arm, window_opened_at=opened))
            assert {ClaimKey.of(pin) for pin in held}.isdisjoint(C_KEYS)


@pytest.mark.invariant("OUT-P1", "unit")
def test_a_learner_who_is_not_in_the_pilot_has_no_held_out_claims() -> None:
    assert held_out_claims(CONTENT, None) == frozenset()
    withdrawn = enrollment("A", status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(days=3), withdrawn_reason="learner_stopped")
    assert held_out_claims(CONTENT, withdrawn) == frozenset()  # the confinement ends with the study (OUT-D16)
    withdrawn_in_the_window = dataclasses.replace(withdrawn, window_opened_at=at(days=15))
    assert held_out_claims(CONTENT, withdrawn_in_the_window) == frozenset()


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_held_out_claims_are_the_pins_of_the_protocol_as_it_pinned_them() -> None:
    held = held_out_claims(CONTENT, enrollment("A"))
    assert all(isinstance(pin, ClaimPin) for pin in held)
    assert {(pin.inquiry.inquiry_id, pin.inquiry.version, pin.claim_id) for pin in held} == {(r[0], 1, r[1]) for r in B_ROWS[:3]}
    assert {pin.inquiry.content_hash for pin in held} == {claim_pin(r[0], r[1]).inquiry.content_hash for r in B_ROWS[:3]}


def session(session_id: str, claims: set[ClaimKey], concealed: frozenset[ClaimKey] | set[ClaimKey] = frozenset(), *, closed: bool = False) -> SessionFact:
    return SessionFact(session_id, frozenset(claims), frozenset(concealed), at(days=5), at(days=6) if closed else None)


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_sessions_to_end_are_the_open_ones_that_do_not_conceal_every_taught_claim() -> None:
    taught = tuple(sorted(A_PINS, key=lambda pin: (pin.inquiry.inquiry_id, pin.claim_id)))
    first, others = ALL_CLAIMS[0], ALL_CLAIMS[6]
    sessions = [
        session("s-plan-has-a-taught-claim", {first, others}),  # the plan holds a taught claim, not concealed
        session("s-only-c-claims", {others, ALL_CLAIMS[7]}),  # no taught claim in the plan, but nothing conceals them: it could state one
        session("s-conceals-some", {others}, {ALL_CLAIMS[0], ALL_CLAIMS[1]}),  # conceals two of the three
        session("s-conceals-all", {others}, A_KEYS),  # a session started in the window: safe
        session("s-conceals-all-and-more", {others}, A_KEYS | B_KEYS),
        session("s-closed", {first}, closed=True),  # already closed: nothing to end
    ]
    assert lessons_to_end(sessions, taught) == ("s-conceals-some", "s-only-c-claims", "s-plan-has-a-taught-claim")
    assert lessons_to_end([], taught) == ()
    assert lessons_to_end(sessions, ()) == ()  # nothing is taught, nothing to conceal


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_sessions_to_end_are_named_by_inquiry_and_claim_not_by_version() -> None:
    taught = (claim_pin("inq-a1", "c1", version=2),)  # the protocol pinned version 2, the session froze version 1's claim
    key = ClaimKey("inq-a1", "c1")
    assert lessons_to_end([session("s-1", {key})], taught) == ("s-1",)
    assert lessons_to_end([session("s-1", {key}, {key})], taught) == ()
    assert lessons_to_end([session("s-1", {key}, {ClaimKey("inq-a1", "c2")})], taught) == ("s-1",)  # another claim concealed: not this one


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_sessions_to_end_come_in_a_fixed_order_and_every_one_is_named_once() -> None:
    taught = tuple(A_PINS)
    sessions = [session(name, {ALL_CLAIMS[6]}) for name in ("s-c", "s-a", "s-b")]
    assert lessons_to_end(sessions, taught) == ("s-a", "s-b", "s-c")
    assert lessons_to_end(reversed(sessions), taught) == ("s-a", "s-b", "s-c")
    assert lessons_to_end(iter(sessions), iter(taught)) == ("s-a", "s-b", "s-c")  # any iterables
