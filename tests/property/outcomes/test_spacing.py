"""OUT-I4: a delayed item is given only seven days after the claim's last exposure (specs/008-outcomes invariants.md).

pt-init: a delayed session that has begun satisfies J, whatever sessions the learner has had. pt-step: from every delayed session and
set of sessions that satisfy J together (sessions that are closed, open or paused for days, that conceal the claim or do not, that
started before or after the items already given) and nothing else, a prompt at any time is accepted exactly when the claim's last
exposure is seven days old (open sessions counting as now), and the state after it, and after a session starts or closes, still
satisfies J. pt-trace: random session starts, closes, time passing and prompts, with the authoritative index as the ghost record.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import Exposure, SessionFact
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import (
    LEARNER,
    answer_for,
    at,
    delayed_items,
    delayed_worlds,
    exposure_sessions,
    prompt_times,
)

CLAIMS = sorted({ClaimKey.of(item.claim) for item in delayed_items(5)})


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "pt-init")
@given(exposure_sessions(list(CLAIMS), latest_start_day=45), st.integers(1, 5))
def test_a_delayed_session_that_has_begun_satisfies_j4_whatever_sessions_the_learner_has_had(ledger, count) -> None:
    outcome = A.decide(None, A.Begin("assessment-synthetic-d", LEARNER, A.AssessmentKind.DELAYED, delayed_items(count), at(days=40)))
    assert not isinstance(outcome, Rejection)
    session = A.fold(outcome)
    assert session is not None and oracles.j4(session, ledger) and oracles.j2(session) and session.moves == ()


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_prompt_is_accepted_exactly_when_the_claims_last_exposure_is_seven_days_old(world, data: st.DataObject) -> None:
    session, ledger = world
    assert oracles.j4(session, ledger) and oracles.j2(session)  # the generator draws only J states
    if session.cursor >= len(session.items):
        return
    now = data.draw(prompt_times(session, ledger))
    claim = ClaimKey.of(session.items[session.cursor].claim)
    command = A.Prompt(session.cursor, now, Exposure(ledger))
    outcome = A.decide(session, command)
    due = oracles.spaced(ledger, (claim.inquiry_id, claim.claim_id), now)
    assert (not isinstance(outcome, Rejection)) is due, (claim, now, ledger)
    if isinstance(outcome, Rejection):
        assert outcome.code == "delayed_item_too_soon"
        return
    new = session
    for event in outcome:
        new = A.evolve(new, event)
    assert oracles.j4(new, ledger) and oracles.j2(new)
    assert [m for m in new.moves if isinstance(m, A.Prompted)][-1] == A.Prompted(session.cursor, session.items[session.cursor].prompt, now)


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_session_that_starts_or_closes_afterwards_does_not_break_j4(world, data: st.DataObject) -> None:
    """A session starts after every item already given (the clock is monotone and the index is read in the item's own transaction),
    or an open session closes: P about the items already given is not disturbed."""
    session, ledger = world
    latest = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None],
                  *[s.closed_at for s in ledger if s.closed_at is not None]])
    later = latest + timedelta(minutes=data.draw(st.integers(1, 3000)))
    claims = frozenset(data.draw(st.lists(st.sampled_from(CLAIMS), min_size=1, max_size=3)))
    concealed = frozenset(data.draw(st.lists(st.sampled_from(sorted(claims)), max_size=len(claims))))
    started = (*ledger, SessionFact("session-new", claims, concealed, later))
    assert oracles.j4(session, started)
    opened = [s for s in started if s.closed_at is None]
    if opened:
        victim = data.draw(st.sampled_from(opened))
        closed = tuple(replace(s, closed_at=later + timedelta(minutes=5)) if s.session_id == victim.session_id else s for s in started)
        assert oracles.j4(session, closed)


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_open_sessions_postpone_the_item_however_old_they_are(world, data: st.DataObject) -> None:
    """S1: an open session counts as exposure now. The mutant that ignores open sessions gives the item while a paused session that
    has the claim is still open."""
    session, ledger = world
    if session.cursor >= len(session.items):
        return
    claim = ClaimKey.of(session.items[session.cursor].claim)
    now = data.draw(prompt_times(session, ledger))
    paused = SessionFact("session-paused", frozenset({claim}), frozenset(), session.last_at - timedelta(days=data.draw(st.integers(1, 30))), None)
    outcome = A.decide(session, A.Prompt(session.cursor, now, Exposure((*ledger, paused))))
    assert isinstance(outcome, Rejection) and outcome.code == "delayed_item_too_soon"


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_the_seven_days_run_from_the_close_of_the_session_not_from_its_start(world, data: st.DataObject) -> None:
    """The mutant that measures from the start gives the item while a session that started long ago closed a day ago."""
    session, ledger = world
    if session.cursor >= len(session.items):
        return
    claim = ClaimKey.of(session.items[session.cursor].claim)
    floor = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None]])
    now = floor + timedelta(days=data.draw(st.integers(8, 20)))
    long_ago = SessionFact("session-long", frozenset({claim}), frozenset(), now - timedelta(days=20), now - timedelta(days=data.draw(st.integers(0, 6))))
    recent = Exposure((long_ago,))
    outcome = A.decide(session, A.Prompt(session.cursor, now, recent))
    assert isinstance(outcome, Rejection)
    assert oracles.last_exposure([long_ago], (claim.inquiry_id, claim.claim_id), now) == long_ago.closed_at


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_session_that_conceals_the_claim_is_not_exposure_and_one_that_does_not_conceal_it_is(world, data: st.DataObject) -> None:
    """S2: only a session that does not conceal the claim exposes it. The mutant that never looks at `heldOut` ignores every session
    that has the claim; the other mutant counts them all."""
    session, _ = world
    if session.cursor >= len(session.items):
        return
    claim = ClaimKey.of(session.items[session.cursor].claim)
    now = session.last_at + timedelta(days=data.draw(st.integers(1, 20)))
    closed = now - timedelta(days=data.draw(st.integers(0, 6)))
    exposing = SessionFact("session-1", frozenset({claim}), frozenset(), closed - timedelta(minutes=10), closed)
    concealing = replace(exposing, concealed=frozenset({claim}))
    assert isinstance(A.decide(session, A.Prompt(session.cursor, now, Exposure((exposing,)))), Rejection)
    assert not isinstance(A.decide(session, A.Prompt(session.cursor, now, Exposure((concealing,)))), Rejection)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class SpacingTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost ledger is the authoritative index of the learner's sessions, kept outside the aggregate; every
    prompt carries the index as read at that moment, as the administration's own transaction reads it (OUT-I4 A3)."""

    def __init__(self) -> None:
        super().__init__()
        self.items = delayed_items(4)
        self.now = at(days=30)
        self.session = A.fold(A.decide(None, A.Begin("assessment-synthetic-d", LEARNER, A.AssessmentKind.DELAYED, self.items, self.now)))
        self.log: list = [A.Begun("assessment-synthetic-d", LEARNER, A.AssessmentKind.DELAYED, self.items, self.now)]
        self.ghost: list[SessionFact] = []  # every session, as it really is
        self.given: list[tuple[ClaimKey, object]] = []  # ghost: (claim, time) of each item given

    def _apply(self, command) -> bool:
        outcome = A.decide(self.session, command)
        if isinstance(outcome, Rejection):
            return False
        for event in outcome:
            self.log.append(event)
            self.session = A.evolve(self.session, event)
        return True

    @rule(days=st.integers(0, 9), hours=st.sampled_from([0, 5, 23]))
    def time_passes(self, days: int, hours: int) -> None:
        self.now += timedelta(days=days, hours=hours)

    @rule(claims=st.lists(st.sampled_from(CLAIMS[:4]), min_size=1, max_size=3, unique=True), conceals=st.booleans())
    def a_session_starts(self, claims: list[ClaimKey], conceals: bool) -> None:
        self.now += timedelta(minutes=1)
        self.ghost.append(SessionFact(f"session-{len(self.ghost)}", frozenset(claims), frozenset(claims) if conceals else frozenset(), self.now))

    @precondition(lambda self: any(s.closed_at is None for s in self.ghost))
    @rule(data=st.data())
    def a_session_closes(self, data) -> None:
        self.now += timedelta(minutes=1)
        victim = data.draw(st.sampled_from([s.session_id for s in self.ghost if s.closed_at is None]))
        self.ghost = [replace(s, closed_at=self.now) if s.session_id == victim else s for s in self.ghost]

    @precondition(lambda self: self.session.status is A.Status.RUNNING and self.session.cursor < len(self.items))
    @rule()
    def the_next_item_is_asked(self) -> None:
        cursor, item = self.session.cursor, self.items[self.session.cursor]
        if self.session.phase is not A.Phase.PROMPT_DUE:
            return
        claim = ClaimKey.of(item.claim)
        due = oracles.spaced(self.ghost, (claim.inquiry_id, claim.claim_id), self.now)
        accepted = self._apply(A.Prompt(cursor, self.now, Exposure(tuple(self.ghost))))
        assert accepted is due
        if accepted:
            self.given.append((claim, self.now))
            assert self._apply(A.RecordResponse(answer_for(item, cursor), self.now))
            assert self._apply(A.Acknowledge(cursor, self.now))

    @invariant()
    def j4_holds(self) -> None:
        assert oracles.j4(self.session, self.ghost) and oracles.j2(self.session)

    @invariant()
    def every_item_given_had_a_claim_whose_last_exposure_was_seven_days_old(self) -> None:
        """P, read off the ghost: for each item given, no session that had started then and that exposed the claim was open or closed
        within the seven days before."""
        for claim, when in self.given:
            for s in self.ghost:
                if s.started_at <= when and s.exposes(claim):
                    assert s.closed_at is not None and s.closed_at <= when - timedelta(days=7)

    @invariant()
    def rehydration_gives_the_same_session(self) -> None:
        assert A.fold(self.log) == self.session


TestSpacingTrace = SpacingTrace.TestCase
TestSpacingTrace.pytestmark = [pytest.mark.invariant("OUT-I4", "pt-trace")]
