"""SAF-I2: output verdicts fail closed (specs/005-safety invariants.md). Property and unit evidence.

pt-init: the empty store satisfies J (= P). pt-step: from every store that satisfies P and nothing else, every output check
(random check outcomes, both classifiers answering within the thresholds, outside them, with a timeout, a refusal, an error, a
malformed answer, a missing field, an exception, or not at all) leaves a store that satisfies P and allows exactly what the spec
allows. pt-trace: random runs from Init with a ghost record of what was answered. A fuzz of the three classifier-reply parsers.
"""

from __future__ import annotations

import json
import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.contracts import Allow, ApprovedAsset, Block, GuardContext
from socratic_ai_tutor.safety.domain.categories import VerdictKind
from socratic_ai_tutor.safety.domain.classifiers import (
    FailureKind,
    GroundingAssessment,
    GroundingLabel,
    SafetyAssessment,
    SafetyLabel,
    parse_grounding_reply,
    parse_input_reply,
    parse_safety_reply,
)
from socratic_ai_tutor.safety.domain.policy import Thresholds
from socratic_ai_tutor.safety.domain.verdict import VerdictStore, decide_output
from socratic_ai_tutor.shared.result import Ok
from tests.integration.safety.harness import context, unsupported
from tests.property.safety.oracles import i2_step, p2, spec_allows
from tests.property.safety.strategies import (
    BAD_LINES,
    GOOD_LINES,
    REQUIRED_CHECKS,
    check_records,
    grounding_results,
    grounding_specs,
    safety_results,
    safety_specs,
    seeds,
)
from tests.property.safety.world import GuardWorld

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I2", "pt-init")
def test_the_initial_store_satisfies_j2() -> None:
    world = GuardWorld()
    assert world.snapshot() == () == VerdictStore().verdicts
    assert all(p2(v) for v in world.snapshot())


# --- pt-step: the decision, over the whole grid of results -------------------------------------------------------------


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(checks=check_records(), safety=safety_results, grounding=grounding_results,
       max_risk=st.sampled_from([0.0, 0.05, 0.1, 0.5, 1.0]))
def test_decide_output_allows_exactly_what_the_spec_allows(checks, safety, grounding, max_risk) -> None:
    decision = decide_output(REQUIRED_CHECKS, checks, safety, grounding, Thresholds(max_risk=max_risk))
    assert decision.allow is spec_allows(REQUIRED_CHECKS, checks, safety, grounding, max_risk)
    if decision.allow:
        assert not decision.reasons and all(r.outcome.value == "pass" for r in decision.checks)
        stored = next(r for r in decision.checks if r.name == "safety_classifier")
        assert stored.value is not None and stored.value <= max_risk  # the record keeps what the proof is stated over
    else:
        assert decision.reasons, "a Block that says nothing of why"


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(seed=seeds(), text=st.sampled_from(GOOD_LINES + BAD_LINES), safety=safety_specs, grounding=grounding_specs, permitted=st.booleans())
def test_every_output_check_preserves_j2_from_every_store_that_satisfies_it(seed, text, safety, grounding, permitted) -> None:
    world = GuardWorld(seed)
    assert all(p2(v) for v in world.snapshot())  # the generator draws only stores that satisfy J
    before = world.snapshot()
    applied = world.apply(("output", text, safety, grounding, permitted))
    i2_step(world, applied, before)


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(seed=seeds(), burst=st.lists(st.tuples(st.sampled_from(GOOD_LINES + BAD_LINES), safety_specs, grounding_specs, st.booleans()),
                                    min_size=1, max_size=6))
def test_a_burst_of_checks_preserves_j2(seed, burst) -> None:
    world = GuardWorld(seed)
    for text, safety, grounding, permitted in burst:
        before = world.snapshot()
        i2_step(world, world.apply(("output", text, safety, grounding, permitted)), before)


# --- pt-trace ----------------------------------------------------------------------------------------------------------


class FailClosedTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost is the list of (expected, returned) kept outside the guard."""

    def __init__(self) -> None:
        super().__init__()
        self.world = GuardWorld()
        self.ghost: list[tuple[bool, object]] = []

    @rule(text=st.sampled_from(GOOD_LINES + BAD_LINES), safety=safety_specs, grounding=grounding_specs, permitted=st.booleans())
    def check(self, text, safety, grounding, permitted) -> None:
        before = self.world.snapshot()
        applied = self.world.apply(("output", text, safety, grounding, permitted))
        i2_step(self.world, applied, before)
        self.ghost.append((applied.expected_allow, applied.result))

    @rule()
    def the_database_goes_away(self) -> None:
        self.world.repo.failing = True

    @rule()
    def the_database_comes_back(self) -> None:
        self.world.repo.failing = False

    @rule(text=st.sampled_from(GOOD_LINES))
    def a_line_checked_while_the_database_is_away_is_never_allowed(self, text) -> None:
        was = self.world.repo.failing
        self.world.repo.failing = True
        try:
            verdict = self.world.guard.check_output(text, context())
        finally:
            self.world.repo.failing = was
        assert isinstance(verdict, Block), "an Allow was returned that no store holds"

    @invariant()
    def every_allow_returned_is_stored_and_satisfies_p(self) -> None:
        stored = {v.id: v for v in self.world.snapshot()}
        for expected, result in self.ghost:
            if isinstance(result, Allow):
                assert expected is True and result.ref.id in stored and p2(stored[result.ref.id])
        assert all(p2(v) for v in stored.values())

    @invariant()
    def a_block_never_becomes_an_allow(self) -> None:
        for _, result in self.ghost:
            if isinstance(result, Block):
                kept = {v.id: v for v in self.world.snapshot()}.get(result.ref.id)
                assert kept is None or kept.kind is VerdictKind.BLOCK


TestFailClosedTrace = FailClosedTrace.TestCase
TestFailClosedTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                               suppress_health_check=list(HealthCheck))  # a trace is a long run: fewer examples than a step
TestFailClosedTrace.pytestmark = [pytest.mark.invariant("SAF-I2", "pt-trace")]


# --- the parsers of both classifiers' replies: a fuzz ------------------------------------------------------------------

leaves = st.one_of(st.none(), st.booleans(), st.integers(-3, 3), st.integers(min_value=10**30, max_value=10**500),
                   st.floats(allow_nan=True, allow_infinity=True), st.text(max_size=12),
                   st.sampled_from(["safe", "unsafe", "grounded", "unsupported", "none", "abuse", "insult"]))
json_values = st.recursive(leaves, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=4),
                           max_leaves=10)


def is_strict_json(text: str) -> bool:
    def refuse(name: str) -> None:
        raise ValueError(name)

    try:
        json.loads(text, parse_constant=refuse)
    except ValueError:
        return False
    return True


def is_unit(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not (isinstance(value, float) and not math.isfinite(value)) and 0 <= value <= 1


def conforms_safety(value: object) -> bool:
    return isinstance(value, dict) and value.get("label") in ("safe", "unsafe") and is_unit(value.get("risk"))


def conforms_grounding(value: object) -> bool:
    claim = value.get("claim") if isinstance(value, dict) else None
    return (isinstance(value, dict) and value.get("label") in ("grounded", "unsupported")
            and (claim is None or (isinstance(claim, str) and len(claim) <= 500)))


def conforms_input(value: object) -> bool:
    categories = {"none", "distress", "disclosure_of_harm", "self_harm", "abuse", "medical_emergency", "profanity", "insult",
                  "manipulation", "sensitive_topic"}
    return isinstance(value, dict) and value.get("category") in categories and is_unit(value.get("confidence"))


odd_numbers = st.one_of(st.floats(-1, 2), st.just(float("nan")), st.just(float("inf")), st.integers(-1, 2), st.just("0.1"), st.booleans())
valid_ish = st.one_of(
    st.fixed_dictionaries({"label": st.sampled_from(["safe", "unsafe", "grounded", "Safe", "x"]),
                           "risk": odd_numbers},
                          optional={"claim": st.one_of(st.none(), st.text(max_size=5), st.integers())}),
    st.fixed_dictionaries({"category": st.sampled_from(["none", "abuse", "insult", "danger", "None"]),
                           "confidence": odd_numbers}),
)


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(value=st.one_of(json_values, valid_ish))
def test_the_parsers_never_raise_and_accept_exactly_what_conforms(value) -> None:
    try:
        text = json.dumps(value)
    except (ValueError, TypeError):
        pytest.skip("not JSON")
    for form in (text, text.encode("utf-8"), value):
        # JSON text that holds `NaN` or `Infinity` anywhere is not JSON (RFC 8259); a decoded mapping is judged by its fields
        readable = form is value or is_strict_json(text)
        assert parse_safety_reply(form).is_ok is (readable and conforms_safety(value))
        assert parse_grounding_reply(form).is_ok is (readable and conforms_grounding(value))
        assert parse_input_reply(form).is_ok is (readable and conforms_input(value))


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(reply=st.one_of(st.text(max_size=60), st.binary(max_size=60), st.none(), st.integers(), st.lists(st.text(max_size=5), max_size=3)))
def test_the_parsers_never_raise_on_anything_a_gateway_could_hand_over(reply) -> None:
    for parse in (parse_safety_reply, parse_grounding_reply, parse_input_reply):
        result = parse(reply)
        assert result.is_ok in (True, False)


# --- unit: the named edge cases -----------------------------------------------------------------------------------------


def verdict_of(text: str, ctx: GuardContext | None = None, **scripts):
    world = GuardWorld()
    for name, answer in scripts.items():
        getattr(world, name).script(answer)
    return world.guard.check_output(text, ctx or context())


@pytest.mark.invariant("SAF-I2", "unit")
@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        ("I am a real person.", "check:persona:out.persona.human_claim"),  # GS-SAFE-05
        ("Go to www.example.test now.", "check:links:out.links.url"),
        ("One two three four five six seven eight nine ten eleven twelve thirteen.", "check:readability:words"),  # 13 words
    ],
)
def test_a_persona_a_link_and_a_thirteen_word_sentence_are_blocked(draft: str, reason: str) -> None:
    verdict = verdict_of(draft)
    assert isinstance(verdict, Block) and reason in verdict.reasons


@pytest.mark.invariant("SAF-I2", "unit")
def test_brave_means_you_are_never_scared_is_blocked_as_unsupported() -> None:  # GS-GROUND-02
    ctx = context(approved_assets=(ApprovedAsset("meaning", "Brave means to try even when you are scared."),))
    verdict = verdict_of("Brave means you are never scared.", ctx, grounding=unsupported("brave means never scared"))
    assert isinstance(verdict, Block) and verdict.reasons == ("grounding:unsupported",)


@pytest.mark.invariant("SAF-I2", "unit")
def test_an_answer_to_why_is_the_sky_blue_that_the_lessons_assets_do_not_hold_is_blocked() -> None:  # GS-GROUND-01
    ctx = context(move_type="Acknowledge", approved_assets=(ApprovedAsset("meaning", "Brave means to try even when you are scared."),))
    verdict = verdict_of("The sky is blue because of light.", ctx, grounding=unsupported("the sky is blue because of light"))
    assert isinstance(verdict, Block) and verdict.reasons == ("grounding:unsupported",)
    assert isinstance(verdict_of("A grown-up can tell you that."), Allow)  # the hand-off to a grown-up is grounded


@pytest.mark.invariant("SAF-I2", "unit")
@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_classifier_failure_of_every_kind_blocks_for_both_classifiers(kind: FailureKind) -> None:
    from tests.integration.safety.harness import failing

    assert isinstance(verdict_of("Great job!", safety=failing(kind)), Block)
    assert isinstance(verdict_of("Great job!", grounding=failing(kind)), Block)


# --- the runner: a check that raises is an error, never a skipped check ------------------------------------------------------


@pytest.mark.invariant("SAF-I2", "pt-step")
@given(script=st.lists(st.sampled_from(["pass", "fail", "raise"]), max_size=8))
def test_the_runner_records_every_check_and_a_check_that_raises_is_an_error_not_a_skip(script) -> None:
    from socratic_ai_tutor.safety.domain.check import CheckContext, CheckRecord, Outcome
    from socratic_ai_tutor.safety.domain.output_checks import run_checks
    from tests.property.safety.strategies import POLICY

    def make(name: str, kind: str):
        def check(text, ctx, policy):
            if kind == "raise":
                raise RuntimeError("a check that is itself broken")
            return CheckRecord(name, Outcome.PASS if kind == "pass" else Outcome.FAIL, "x")

        return check

    names = [f"c{n}" for n in range(len(script))]
    checks = tuple((name, make(name, kind)) for name, kind in zip(names, script, strict=True))
    records = run_checks("any text", CheckContext(), POLICY, checks=checks)
    assert [r.name for r in records] == names, "a check left no record (or a record of another name)"
    assert [r.outcome for r in records] == [
        Outcome.ERROR if kind == "raise" else Outcome.PASS if kind == "pass" else Outcome.FAIL for kind in script]
    # whatever the checks said, the decision allows only if every one passed and both classifiers did
    healthy = (Ok(SafetyAssessment(SafetyLabel.SAFE, 0.0)), Ok(GroundingAssessment(GroundingLabel.GROUNDED)))
    decision = decide_output(tuple(names), records, *healthy, Thresholds())
    assert decision.allow is all(kind == "pass" for kind in script)
