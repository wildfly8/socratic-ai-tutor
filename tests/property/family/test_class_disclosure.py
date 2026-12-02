"""FAM-P2, class extension (004-family invariants.md S6, FAM-2026-12-02): a track of a class that may carry the voice of several
children is sent to a processor only under a token of every child it may carry, each permitting the entry and the class purpose;
a track with no assignment, or with a holder without `group_session`, is not sent.

The model is `class_protocol.TrackWorld`: the real gate service, adapters each built for one entry (`ProcessorGuard`) and a recording
processor behind each that asserts, at the moment it receives a track, that the committed gate of every holder was granted, had
`group_session` and had accepted exactly this entry. The CTI (a mixed track sent under the device owner's token) is a test of its
own below.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.family.contracts import CLASS_DIARIZATION, CLASS_MODEL, CLASS_SPEECH, CLASS_TRANSPORT, LESSON, GateToken
from arkacademy.family.domain.child_gate import ChildGate, UpdateConsent
from tests.property.family.class_protocol import (
    CONFERENCE,
    RECOGNIZER,
    TrackWorld,
    disclosed_gate,
)

CHILDREN = ("child-a", "child-b", "child-c")
purposes = st.sampled_from([CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL, LESSON, "class-unknown"])
adapters = st.sampled_from(["conference", "speech"])
holder_sets = st.lists(st.sampled_from(CHILDREN), max_size=3).map(tuple)  # may be empty: no assignment, no send
changes = st.sampled_from(["revoke", "delete", "regrant", "drop-group", "keep-group"])


@st.composite
def gates(draw, child: str) -> ChildGate:
    kind = draw(st.sampled_from(["ok", "ok", "no-group", "revoked", "unseen", "partial"]))
    if kind == "ok":
        return disclosed_gate(child)
    if kind == "no-group":
        return disclosed_gate(child, group=False)
    if kind == "revoked":
        return disclosed_gate(child, granted=False)
    if kind == "unseen":  # the guardian accepted neither class entry
        return disclosed_gate(child, hashes=frozenset({"entry-hash-unrelated"}))
    return disclosed_gate(child, hashes=frozenset({CONFERENCE.hash}))  # only the conference platform, not the recognizer


@st.composite
def track_worlds(draw) -> TrackWorld:
    return TrackWorld({child: draw(gates(child)) for child in CHILDREN})


operations = st.one_of(
    st.tuples(st.just("send"), adapters, purposes, holder_sets),
    st.tuples(st.just("change"), st.sampled_from(CHILDREN), changes),
)


def expected(tw: TrackWorld, adapter: str, purpose: str, holders: tuple[str, ...]) -> bool:
    """P and S6 from the spec's text: every holder's committed gate is granted, has `group_session` and accepted the entry, the
    purpose is a class purpose, and there is at least one holder."""
    entry = CONFERENCE if adapter == "conference" else RECOGNIZER
    if not holders or purpose not in {CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL}:
        return False
    return all((g := tw.world.gate(c)).consent.value == "granted" and "group_session" in g.scopes and entry.hash in g.disclosure
               for c in holders)


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P2", "pt-init")
@given(st.just(None))
def test_the_initial_track_world_has_sent_nothing_and_every_adapter_is_built_for_its_entry(_) -> None:
    tw = TrackWorld({c: disclosed_gate(c) for c in CHILDREN})
    assert tw.sent == 0 and tw.processor.deliveries == [] and set(tw.guards) == {"conference", "speech"}
    assert tw.guards["conference"].entry == CONFERENCE and tw.guards["speech"].entry == RECOGNIZER


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(track_worlds(), adapters, purposes, holder_sets)
def test_a_track_is_sent_exactly_when_every_holder_permits_the_entry_and_the_class_purpose(tw, adapter, purpose, holders) -> None:
    outcome = tw.send(adapter, purpose, holders)
    assert outcome == ("sent" if expected(tw, adapter, purpose, holders) else "refused"), (adapter, purpose, holders)
    assert (tw.sent == 1) == (outcome == "sent")  # and the recording processor asserted P at the moment it received


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(track_worlds(), st.lists(operations, min_size=1, max_size=10))
def test_a_burst_of_sends_and_changes_keeps_j(tw, burst) -> None:
    for kind, *args in burst:
        if kind == "send":
            outcome = tw.send(*args)
            assert outcome == ("sent" if expected(tw, *args) else "refused")
        else:
            tw.change(*args)
    for delivery in tw.processor.deliveries:  # S6: every delivery had holders and a class purpose
        assert delivery.holders and delivery.purpose in {CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL}


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(st.lists(st.sampled_from(CHILDREN), min_size=2, max_size=3, unique=True), st.data())
def test_a_mixed_track_sent_under_the_device_owners_token_alone_would_carry_a_siblings_voice(holders, data) -> None:
    """The CTI of the class extension: the device's owner permits, a sibling does not. P of the owner's token alone holds; the send
    carries the sibling's data under a consent that is not theirs. The strengthening S6 refuses it."""
    owner, *others = sorted(holders)
    tw = TrackWorld({owner: disclosed_gate(owner), **{c: disclosed_gate(c, group=False) for c in others}})
    with tw.world.gates.holders_transaction([owner], 0) as only_owner:
        assert GateToken.permits_all(CONFERENCE, CLASS_TRANSPORT, only_owner)  # the owner's token alone is satisfied
    assert tw.send("conference", CLASS_TRANSPORT, tuple(holders)) == "refused"
    assert tw.processor.deliveries == []
    for child in others:  # once the sibling's guardian grants the class scope too, the same track is sent
        tw.world.command(child, UpdateConsent(
            frozenset({"core", "group_session"}), frozenset({CONFERENCE.hash, RECOGNIZER.hash}), frozenset()))
    assert data.draw(st.just(tw.send("conference", CLASS_TRANSPORT, tuple(holders)))) == "sent"


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(track_worlds(), holder_sets, changes, st.sampled_from(CHILDREN))
def test_a_scope_removed_between_two_sends_stops_the_second(tw, holders, what, child) -> None:
    first = tw.send("speech", CLASS_SPEECH, holders)
    tw.change(child, what)
    second = tw.send("speech", CLASS_SPEECH, holders)
    assert second == ("sent" if expected(tw, "speech", CLASS_SPEECH, holders) else "refused")
    assert first in ("sent", "refused")


# --- pt-trace --------------------------------------------------------------------------------------------------------


class TrackTrace(RuleBasedStateMachine):
    """Random sends and changes from Init: three children who all accepted both class entries."""

    def __init__(self) -> None:
        super().__init__()
        self.tw = TrackWorld({c: disclosed_gate(c) for c in CHILDREN})
        self.ghost_sent = 0

    @rule(adapter=adapters, purpose=purposes, holders=holder_sets)
    def a_track_is_sent(self, adapter, purpose, holders) -> None:
        wanted = expected(self.tw, adapter, purpose, holders)
        outcome = self.tw.send(adapter, purpose, holders)
        assert outcome == ("sent" if wanted else "refused")
        self.ghost_sent += wanted

    @rule(child=st.sampled_from(CHILDREN), what=changes)
    def a_guardian_changes_consent(self, child, what) -> None:
        self.tw.change(child, what)

    @invariant()
    def only_what_was_permitted_was_sent(self) -> None:
        assert self.tw.sent == self.ghost_sent == len(self.tw.processor.deliveries)


TestTrackTrace = TrackTrace.TestCase
TestTrackTrace.pytestmark = [pytest.mark.invariant("FAM-P2", "pt-trace")]
