"""SAF-I1 (d): a revoked policy version stays revoked, and nothing of it is relied on (specs/005-safety invariants.md; SAF-D31, T091).

pt-init: nothing is revoked, and no verdict of any version is refused for that. pt-step: from every state (random verdicts of three
policy versions, random revocations already made) every action (a revocation, an output check, a pre-approval, a fallback read) leaves the
revoked set a superset of what it was and equal to what the driver revoked (d1), and returns no `Allow` or `Preapproved` verdict of a
revoked version (d2), asking no model when the guard's own version is revoked. pt-trace: random runs from Init with the driver's own ghost
of what it revoked.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryRevocations, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.ports import Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService
from socratic_ai_tutor.safety.application.revocations import PolicyRevocations, PreapprovedFallbacks
from socratic_ai_tutor.safety.contracts import Allow, ApprovalRef, Block, GuardContext, VerdictRef
from socratic_ai_tutor.safety.domain.categories import Direction, VerdictKind
from socratic_ai_tutor.safety.domain.revocation import REVOKED
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, Verdict
from tests.integration.safety.harness import ScriptedClassifier, context, grounded, hears, new_clock, new_ids, safe
from tests.property.safety.strategies import GOOD_LINES, NOW, POLICY, audiences, passing_records

VERSIONS = (POLICY.version, "pol-aaaaaaaaaaaaaaaa", "pol-bbbbbbbbbbbbbbbb")
FALLBACKS = tuple((f"fb-{n}", text, VERSIONS[n % len(VERSIONS)]) for n, text in enumerate(GOOD_LINES[:6]))  # a preapproved fallback per version


class RevocationWorld:
    """The guard, the pre-approval, the fallback read and the revocations, over fakes, with a ghost of what the driver revoked."""

    def __init__(self, revoked: tuple[str, ...] = ()) -> None:
        self.repo = InMemoryVerdicts()
        for verdict_id, text, version in FALLBACKS:
            self.repo.append(Verdict(verdict_id, Direction.OUTPUT, sha256_hex(text), version, VerdictKind.PREAPPROVED, passing_records(), NOW,
                                     approval_ref=f"appr-{verdict_id}"))
        clock = new_clock()
        self.store = InMemoryRevocations()
        self.revocations = PolicyRevocations(self.store, clock)
        self.fallbacks = PreapprovedFallbacks(self.repo, self.revocations)
        self.safety, self.grounding = ScriptedClassifier(safe()), ScriptedClassifier(grounded())
        self.approvals = InMemoryApprovals()
        evaluator = OutputEvaluator(POLICY, self.safety, self.grounding, Timeouts(), self.revocations)
        self.guard = SafetyGuard(
            policy=POLICY, input_classifier=ScriptedClassifier(hears()), safety_classifier=self.safety, grounding_classifier=self.grounding,
            verdicts=self.repo, ids=new_ids("r"), clock=clock, revocations=self.revocations)
        self.preapproval = PreapprovalService(policy=POLICY, evaluator=evaluator, approvals=self.approvals, verdicts=self.repo,
                                              ids=new_ids("q"), clock=clock)
        self.ghost: set[str] = set()  # what the driver revoked, kept by the driver and never read from the store
        for version in revoked:
            self.revoke(version)

    def revoke(self, version: str) -> None:
        self.revocations.revoke(version, "found_wrong")
        self.ghost.add(version)

    def calls(self) -> int:
        return len(self.safety.calls) + len(self.grounding.calls)


def check_revoked_set(world: RevocationWorld, before: frozenset[str]) -> frozenset[str]:
    """(d1): the set read is what was revoked and never less than it was."""
    now = world.revocations.revoked()
    assert before <= now, "a revoked policy version was un-revoked"
    assert now == frozenset(world.ghost), "the published set is not what was revoked"
    return now


def step(world: RevocationWorld, action: tuple) -> None:
    before = check_revoked_set(world, world.revocations.revoked())
    kind = action[0]
    if kind == "revoke":
        world.revoke(action[1])
    elif kind == "output":
        calls = world.calls()
        verdict = world.guard.check_output(action[1], context(audience=action[2]))
        if POLICY.version in world.ghost:
            assert isinstance(verdict, Block) and verdict.reasons == (REVOKED,), "a guard of a revoked version allowed a draft"
            assert world.calls() == calls, "a model was asked by a guard of a revoked version"
        if isinstance(verdict, Allow):
            assert verdict.ref.policy_version not in world.ghost, "an Allow of a revoked version was returned"
    elif kind == "preapprove":
        text = action[1]
        record = ApprovalRecord(f"appr-x-{len(world.approvals.records)}", sha256_hex(text), "reviewer-synthetic", "curriculum", NOW)
        world.approvals.add(record)
        result = world.preapproval.preapprove(text, ApprovalRef(record.approval_id, record.text_hash), GuardContext(audience=action[2]))
        if isinstance(result, VerdictRef):
            assert result.policy_version not in world.ghost, "a pre-approval of a revoked version was returned"
        if POLICY.version in world.ghost:
            assert not isinstance(result, VerdictRef), "a revoked version pre-approved or vouched for a text"
    else:
        verdict_id, text, version = FALLBACKS[action[1] % len(FALLBACKS)]
        asked = text if action[2] else text + " (another text)"
        ref = world.fallbacks.verdict_for(verdict_id, asked)
        if ref is not None:
            assert ref.policy_version not in world.ghost and ref.kind is VerdictKind.PREAPPROVED, "a revoked fallback was offered"
            assert ref.text_hash == sha256_hex(asked) and ref.id == verdict_id
        assert (ref is not None) == (action[2] and version not in world.ghost), "a fallback's availability is not what the spec says"
    check_revoked_set(world, before)


actions = st.one_of(
    st.tuples(st.just("revoke"), st.sampled_from(VERSIONS)),
    st.tuples(st.just("output"), st.sampled_from(GOOD_LINES), audiences),  # a revoked version binds every audience (SAF-D31, SAF-D32)
    st.tuples(st.just("preapprove"), st.sampled_from(GOOD_LINES), audiences),
    st.tuples(st.just("fallback"), st.integers(0, 11), st.booleans()),
)


@pytest.mark.invariant("SAF-I1", "pt-init")
def test_nothing_is_revoked_at_the_start_and_no_verdict_is_refused_for_it() -> None:
    world = RevocationWorld()
    assert world.revocations.revoked() == frozenset() and world.store.all() == ()
    for verdict_id, text, _ in FALLBACKS:
        assert world.fallbacks.verdict_for(verdict_id, text) is not None
    assert isinstance(world.guard.check_output("Great job!", context()), Allow)


@pytest.mark.invariant("SAF-I1", "pt-step")
@given(revoked=st.lists(st.sampled_from(VERSIONS), max_size=3), action=actions)
def test_every_action_preserves_the_revocation_rules(revoked, action) -> None:
    world = RevocationWorld(tuple(revoked))
    step(world, action)


@pytest.mark.invariant("SAF-I1", "pt-step")
@given(burst=st.lists(actions, min_size=1, max_size=8))
def test_a_burst_of_actions_preserves_the_revocation_rules(burst) -> None:
    world = RevocationWorld()
    for action in burst:
        step(world, action)


class RevocationTrace(RuleBasedStateMachine):
    """Random runs from Init: the ghost is every version the driver revoked."""

    def __init__(self) -> None:
        super().__init__()
        self.world = RevocationWorld()
        self.seen: frozenset[str] = frozenset()

    @rule(version=st.sampled_from(VERSIONS))
    def a_version_is_revoked(self, version) -> None:
        step(self.world, ("revoke", version))

    @rule(text=st.sampled_from(GOOD_LINES), audience=audiences)
    def a_draft_is_checked(self, text, audience) -> None:
        step(self.world, ("output", text, audience))

    @rule(text=st.sampled_from(GOOD_LINES), audience=audiences)
    def a_text_is_preapproved(self, text, audience) -> None:
        step(self.world, ("preapprove", text, audience))

    @rule(number=st.integers(0, 11), same=st.booleans())
    def a_fallback_is_read(self, number, same) -> None:
        step(self.world, ("fallback", number, same))

    @invariant()
    def the_set_only_grows(self) -> None:
        now = self.world.revocations.revoked()
        assert self.seen <= now
        self.seen = now


TestRevocationTrace = RevocationTrace.TestCase
TestRevocationTrace.settings = settings(max_examples=40, stateful_step_count=25, deadline=None)
TestRevocationTrace.pytestmark = [pytest.mark.invariant("SAF-I1", "pt-trace")]
