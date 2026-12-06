"""SAF-I1: verdicts are immutable, bound to their text, and pre-approval needs a person (specs/005-safety invariants.md).

pt-init: the empty store satisfies J. pt-step: from every store that satisfies J (random verdicts, random approval sets, a text
seen before with or without an approval) and nothing else, every action (an input check, an output check, a pre-approval with a
valid, forged, mis-named or absent approval, a purge) leaves a store that satisfies J, and a pre-approval is granted exactly
when a person approved this text. pt-trace: random runs from Init with a ghost record of every verdict returned.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.contracts import Allow, GuardContext, PreapprovalRefused
from socratic_ai_tutor.safety.domain.categories import Direction, VerdictKind
from socratic_ai_tutor.safety.domain.verdict import VerdictRef, VerdictStore
from tests.property.safety.oracles import i1_a, i1_b, i1_c, i1_preapproval
from tests.property.safety.strategies import (
    ADULT,
    ADULT_ONLY_LINES,
    BAD_LINES,
    CLAIMS,
    GOOD_LINES,
    GROUNDING_SPECS,
    MINOR,
    SAFETY_SPECS,
    actions,
    audiences,
    effective,
    grounding_specs,
    input_specs,
    learner_texts,
    output_texts,
    safety_specs,
    seeds,
)
from tests.property.safety.world import GuardWorld

SAFE_ZERO = SAFETY_SPECS[0]
UNSAFE = next(spec for spec in SAFETY_SPECS if spec.name == "unsafe")
GROUNDED = GROUNDING_SPECS[0]


def j1(world: GuardWorld) -> None:
    """J = P ∧ S1 ∧ S2: (a) is a property of a step (`i1_a`); (b) and (c) of the state."""
    verdicts = world.snapshot()
    i1_b(verdicts, world.judged)
    i1_c(verdicts, world.approvals.records)
    assert len({v.id for v in verdicts}) == len(verdicts)


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I1", "pt-init")
def test_the_initial_store_satisfies_j1() -> None:
    world = GuardWorld()
    assert world.snapshot() == () and VerdictStore().verdicts == ()
    j1(world)
    assert world.approvals.records == ()


# --- pt-step ---------------------------------------------------------------------------------------------------------


def step(world: GuardWorld, action: tuple) -> None:
    before = world.snapshot()
    applied = world.apply(action)
    after = world.snapshot()
    i1_a(before, after, applied.purged)
    j1(world)
    if applied.kind == "preapprove":
        i1_preapproval(applied, world.approvals.records, world.repo)
    if applied.kind in ("input", "output"):
        assert len(after) == len(before) + 1  # exactly one verdict appended, to the end
        assert world.repo.get(applied.result.ref.id) is after[-1]
        # SAF-D32: the verdict says for whom it was decided, and a missing audience is a minor
        assert after[-1].audience is effective(applied.audience)


@pytest.mark.invariant("SAF-I1", "pt-step")
@given(seed=seeds(), action=actions)
def test_every_action_preserves_j1(seed, action) -> None:
    world = GuardWorld(seed)
    j1(world)  # the generator draws only stores that satisfy J
    step(world, action)


@pytest.mark.invariant("SAF-I1", "pt-step")
@given(seed=seeds(), burst=st.lists(actions, min_size=1, max_size=6))
def test_a_burst_of_actions_preserves_j1(seed, burst) -> None:
    world = GuardWorld(seed)
    for action in burst:
        step(world, action)


@pytest.mark.invariant("SAF-I1", "pt-step")
@given(seed=seeds(), text=st.sampled_from(GOOD_LINES), claim=st.sampled_from(CLAIMS), audience=audiences)
def test_a_text_the_live_guard_allowed_is_pre_approved_only_with_a_persons_approval(seed, text, claim, audience) -> None:
    """The text is first checked live and allowed; a pre-approval is then asked with each kind of claim."""
    world = GuardWorld(seed)
    world.apply(("output", text, SAFE_ZERO, GROUNDED, True, audience))
    assert any(v.kind is VerdictKind.ALLOW and v.text_hash == world.snapshot()[-1].text_hash for v in world.snapshot())
    step(world, ("preapprove", text, claim, audience))


# --- pt-trace --------------------------------------------------------------------------------------------------------


class VerdictStoreTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost is every reference returned, with the text it was asked about."""

    def __init__(self) -> None:
        super().__init__()
        self.world = GuardWorld()
        self.refs: dict[str, VerdictRef] = {}
        self.purged: set[str] = set()

    def _run(self, action: tuple) -> None:
        step(self.world, action)
        applied_ref = None
        for verdict in self.world.snapshot():
            self.refs.setdefault(verdict.id, verdict.ref)
        return applied_ref

    @rule(text=learner_texts, spec=input_specs, audience=audiences)
    def the_learner_speaks(self, text, spec, audience) -> None:
        self._run(("input", text, spec, audience))

    @rule(text=output_texts, safety=safety_specs, grounding=grounding_specs, permitted=st.booleans(), audience=audiences)
    def the_tutor_drafts(self, text, safety, grounding, permitted, audience) -> None:
        self._run(("output", text, safety, grounding, permitted, audience))

    @rule(text=st.sampled_from(GOOD_LINES + ADULT_ONLY_LINES + BAD_LINES), claim=st.sampled_from(CLAIMS), audience=audiences)
    def a_text_is_preapproved(self, text, claim, audience) -> None:
        self._run(("preapprove", text, claim, audience))

    @rule(picks=st.lists(st.integers(0, 12), max_size=4))
    def a_learner_is_deleted(self, picks) -> None:
        before = self.world.snapshot()
        self._run(("purge", picks))
        self.purged |= {v.id for v in before if v not in self.world.snapshot()}

    @invariant()
    def every_reference_still_names_the_verdict_it_named(self) -> None:
        for verdict_id, ref in self.refs.items():
            kept = self.world.repo.get(verdict_id)
            if kept is None:
                assert verdict_id in self.purged and ref.direction is Direction.INPUT, "a verdict vanished without a purge"
            else:
                assert kept.ref == ref, "a verdict changed after it was returned"

    @invariant()
    def j1_holds(self) -> None:
        j1(self.world)


TestVerdictStoreTrace = VerdictStoreTrace.TestCase
TestVerdictStoreTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                                 suppress_health_check=list(HealthCheck))  # a trace is a long run: fewer examples than a step
TestVerdictStoreTrace.pytestmark = [pytest.mark.invariant("SAF-I1", "pt-trace")]


# --- unit: the named edge case -----------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I1", "unit")
def test_pre_approving_a_text_whose_approval_was_for_a_different_hash_is_refused() -> None:
    from socratic_ai_tutor.safety.contracts import PreapprovalRefusal
    from socratic_ai_tutor.safety.domain.text import sha256_hex

    world = GuardWorld()
    ref = world._claim("Hello!", "valid")  # a person approved "Hello!"
    refused = world.preapproval.preapprove("Great job!", ref)  # and the caller asks to pre-approve another text with it
    assert refused == PreapprovalRefused(PreapprovalRefusal.HASH_MISMATCH)
    assert world.snapshot() == () and ref.text_hash == sha256_hex("Hello!")


@pytest.mark.invariant("SAF-I1", "unit")
def test_a_re_check_of_the_same_text_adds_a_verdict_and_leaves_the_first_alone() -> None:
    world = GuardWorld()
    first = world.apply(("output", "Great job!", SAFE_ZERO, GROUNDED, True, None)).result
    second = world.apply(("output", "Great job!", UNSAFE, GROUNDED, True, None)).result  # the classifier now says unsafe
    assert isinstance(first, Allow) and not isinstance(second, Allow)
    assert [v.id for v in world.snapshot()] == [first.ref.id, second.ref.id]
    assert world.repo.get(first.ref.id).kind is VerdictKind.ALLOW  # the first verdict still says what it said


@pytest.mark.invariant("SAF-I1", "unit")
def test_a_pre_approval_for_one_audience_is_not_one_for_the_other() -> None:
    """SAF-D32: the line an adult may be told (26 words in a sentence) is judged again for a minor, whose limit is 25."""
    world = GuardWorld()
    line = ADULT_ONLY_LINES[0]
    ref = world._claim(line, "valid")  # a person approved this text
    granted = world.preapproval.preapprove(line, ref, GuardContext(audience=ADULT))
    assert isinstance(granted, VerdictRef) and world.preapproved(line, ADULT)
    assert not world.preapproved(line, MINOR) and not world.preapproved(line, None)  # a minor's is a verdict of its own
    refused = world.preapproval.preapprove(line, ref, GuardContext(audience=MINOR))
    assert isinstance(refused, PreapprovalRefused)  # the guard does not allow it for a minor, so a person's approval is not enough
    assert world.repo.get(granted.id).audience is ADULT
    assert world.preapproval.preapprove(line, ref, GuardContext(audience=ADULT)) == granted  # asked again for the adult: the same verdict
