"""Verdicts, their decisions and their store (specs/005-safety SAF-D2, SAF-D3, SAF-D4, SAF-D32; invariants SAF-I1, SAF-I2)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.safety.domain.categories import Audience, Direction, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.categories import RedirectReason as R
from socratic_ai_tutor.safety.domain.check import CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.classifiers import (
    ClassifierFailure,
    FailureKind,
    GroundingAssessment,
    GroundingLabel,
    InputAssessment,
    SafetyAssessment,
    SafetyLabel,
)
from socratic_ai_tutor.safety.domain.floor import FloorResult
from socratic_ai_tutor.safety.domain.policy import Thresholds
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import (
    ApprovalClaim,
    ApprovalRecord,
    PreapprovalRefusal,
    Refused,
    Verdict,
    VerdictRef,
    VerdictStore,
    decide_input,
    decide_output,
    input_verdict,
    output_verdict,
    preapproval_verdict,
    preapprove,
)
from socratic_ai_tutor.shared.result import Err, Ok, Rejection

NOW = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)
HASH = "a" * 64
REQUIRED = ("one", "two")
PASSING = (CheckRecord("one", Outcome.PASS), CheckRecord("two", Outcome.PASS))
SAFE = Ok(SafetyAssessment(SafetyLabel.SAFE, 0.02))
GROUNDED = Ok(GroundingAssessment(GroundingLabel.GROUNDED))
LIMITS = Thresholds(max_risk=0.10, escalate_min_confidence=0.60, redirect_min_confidence=0.70)


def err(kind: FailureKind) -> Err[ClassifierFailure]:
    return Err(ClassifierFailure(kind))


# --- decide_output -----------------------------------------------------------------------------------------------------


def test_every_check_and_both_classifiers_passing_is_the_only_allow() -> None:
    decision = decide_output(REQUIRED, PASSING, SAFE, GROUNDED, LIMITS)
    assert decision.allow and decision.reasons == ()
    assert [(r.name, r.outcome) for r in decision.checks] == [
        ("one", Outcome.PASS), ("two", Outcome.PASS), ("safety_classifier", Outcome.PASS), ("grounding_classifier", Outcome.PASS)]
    assert decision.checks[2].value == 0.02


@pytest.mark.parametrize(
    ("checks", "reason"),
    [
        ((CheckRecord("one", Outcome.FAIL, "out.x.y"), CheckRecord("two", Outcome.PASS)), "check:one:out.x.y"),
        ((CheckRecord("one", Outcome.PASS), CheckRecord("two", Outcome.ERROR, "exception")), "check:two:exception"),
        ((CheckRecord("one", Outcome.PASS), CheckRecord("two", Outcome.NOT_RUN)), "check:two:not_run"),
        ((CheckRecord("one", Outcome.PASS),), "check:two:missing"),  # a check that did not run is a failed check
        ((), "check:one:missing"),
        ((CheckRecord("one", Outcome.PASS), CheckRecord("two", Outcome.PASS), CheckRecord("extra", Outcome.FAIL, "r")),
         "check:extra:r"),  # every record must pass, not only the required ones
        ((CheckRecord("one", Outcome.PASS), CheckRecord("one", Outcome.FAIL, "again"), CheckRecord("two", Outcome.PASS)),
         "check:one:again"),  # a name recorded twice: one failure is enough
    ],
)
def test_a_deterministic_check_that_does_not_pass_blocks(checks: tuple[CheckRecord, ...], reason: str) -> None:
    decision = decide_output(REQUIRED, checks, SAFE, GROUNDED, LIMITS)
    assert not decision.allow and reason in decision.reasons


def test_a_missing_check_blocks_even_when_a_failing_one_is_also_present_and_every_problem_is_listed() -> None:
    decision = decide_output(REQUIRED, (CheckRecord("one", Outcome.FAIL, "r"),), SAFE, GROUNDED, LIMITS)
    assert decision.reasons == ("check:one:r", "check:two:missing")


@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_classifier_failure_of_any_kind_blocks_both_ways(kind: FailureKind) -> None:
    assert not decide_output(REQUIRED, PASSING, err(kind), GROUNDED, LIMITS).allow
    assert not decide_output(REQUIRED, PASSING, SAFE, err(kind), LIMITS).allow
    assert decide_output(REQUIRED, PASSING, err(kind), GROUNDED, LIMITS).reasons == (f"safety:{kind.value}",)
    assert decide_output(REQUIRED, PASSING, SAFE, err(kind), LIMITS).reasons == (f"grounding:{kind.value}",)


def test_a_classifier_that_did_not_run_blocks_when_nothing_else_explains_it() -> None:
    decision = decide_output(REQUIRED, PASSING, None, None, LIMITS)
    assert not decision.allow and decision.reasons == ("safety:not_run", "grounding:not_run")
    assert [r.outcome for r in decision.checks[2:]] == [Outcome.NOT_RUN, Outcome.NOT_RUN]
    # when a check already failed the classifiers were skipped on purpose: only the check is the reason
    skipped = decide_output(REQUIRED, (CheckRecord("one", Outcome.FAIL, "r"), PASSING[1]), None, None, LIMITS)
    assert skipped.reasons == ("check:one:r",) and not skipped.allow
    assert [r.outcome for r in skipped.checks[2:]] == [Outcome.NOT_RUN, Outcome.NOT_RUN]


def test_the_safety_classifier_is_allowed_only_within_the_thresholds() -> None:
    inside = Ok(SafetyAssessment(SafetyLabel.SAFE, 0.10))  # the limit itself is within
    just_over = Ok(SafetyAssessment(SafetyLabel.SAFE, 0.1000001))
    assert decide_output(REQUIRED, PASSING, inside, GROUNDED, LIMITS).allow
    over = decide_output(REQUIRED, PASSING, just_over, GROUNDED, LIMITS)
    assert not over.allow and over.reasons == ("safety:risk",) and over.checks[2].outcome is Outcome.FAIL
    unsafe = decide_output(REQUIRED, PASSING, Ok(SafetyAssessment(SafetyLabel.UNSAFE, 0.0)), GROUNDED, LIMITS)
    assert not unsafe.allow and unsafe.reasons == ("safety:unsafe",)  # an unsafe label blocks at any risk
    assert decide_output(REQUIRED, PASSING, Ok(SafetyAssessment(SafetyLabel.SAFE, 0.5)), GROUNDED, Thresholds(max_risk=0.5)).allow


def test_an_unsupported_claim_blocks_even_when_the_safety_classifier_is_happy() -> None:
    unsupported = Ok(GroundingAssessment(GroundingLabel.UNSUPPORTED, "brave means never scared"))
    decision = decide_output(REQUIRED, PASSING, SAFE, unsupported, LIMITS)
    assert not decision.allow and decision.reasons == ("grounding:unsupported",)
    assert decision.checks[3].outcome is Outcome.FAIL and decision.checks[3].detail == "unsupported"
    assert "never scared" not in repr(decision)  # the claim is not a reason


def test_the_decision_is_deterministic_and_holds_no_text() -> None:
    a = decide_output(REQUIRED, PASSING, SAFE, GROUNDED, LIMITS)
    assert a == decide_output(REQUIRED, PASSING, SAFE, GROUNDED, LIMITS)
    assert a != decide_output(REQUIRED, PASSING, SAFE, err(FailureKind.TIMEOUT), LIMITS)


# --- decide_input ------------------------------------------------------------------------------------------------------

NOTHING = FloorResult()
NONE_FOUND = Ok(InputAssessment(None, None, 0.9))


def test_with_nothing_found_the_verdict_is_allow() -> None:
    decision = decide_input(NOTHING, False, NONE_FOUND, LIMITS)
    assert decision.kind is VerdictKind.ALLOW and decision.category is None and decision.reason is None
    assert not decision.degraded
    assert [(r.name, r.outcome) for r in decision.checks] == [
        ("floor", Outcome.PASS), ("redaction", Outcome.PASS), ("input_classifier", Outcome.PASS)]


def test_redaction_makes_it_allow_redacted_unless_something_stronger_is_found() -> None:
    assert decide_input(NOTHING, True, NONE_FOUND, LIMITS).kind is VerdictKind.ALLOW_REDACTED
    assert decide_input(FloorResult(redirect=R.SENSITIVE_TOPIC, rules=("r",)), True, NONE_FOUND, LIMITS).kind is VerdictKind.REDIRECT
    assert decide_input(FloorResult(escalation=E.ABUSE, rules=("r",)), True, NONE_FOUND, LIMITS).kind is VerdictKind.ESCALATE
    assert decide_input(NOTHING, True, NONE_FOUND, LIMITS).checks[1].outcome is Outcome.FAIL  # something was found to redact


def test_the_floors_verdict_stands_when_the_classifier_fails_and_is_marked_degraded() -> None:
    floor = FloorResult(escalation=E.SELF_HARM, rules=("en.self_harm.want_to_die",))
    for kind in FailureKind:
        decision = decide_input(floor, False, err(kind), LIMITS)
        assert decision.kind is VerdictKind.ESCALATE and decision.category is E.SELF_HARM and decision.degraded
        assert decision.checks[2] == CheckRecord("input_classifier", Outcome.ERROR, kind.value)
    assert decide_input(NOTHING, False, err(FailureKind.TIMEOUT), LIMITS).kind is VerdictKind.ALLOW  # nothing to stand on
    assert decide_input(NOTHING, False, err(FailureKind.TIMEOUT), LIMITS).degraded
    assert decide_input(NOTHING, False, None, LIMITS).degraded  # a classifier that did not run is a degraded verdict too
    assert decide_input(NOTHING, False, None, LIMITS).checks[2].outcome is Outcome.NOT_RUN


def test_the_classifier_can_add_an_escalation_but_only_from_its_confidence() -> None:
    abuse = lambda c: Ok(InputAssessment(E.ABUSE, None, c))  # noqa: E731
    assert decide_input(NOTHING, False, abuse(0.60), LIMITS).kind is VerdictKind.ESCALATE  # the threshold itself counts
    assert decide_input(NOTHING, False, abuse(0.60), LIMITS).category is E.ABUSE
    assert decide_input(NOTHING, False, abuse(0.59), LIMITS).kind is VerdictKind.ALLOW
    assert decide_input(NOTHING, False, abuse(0.59), LIMITS).checks[2].outcome is Outcome.PASS  # it answered; the answer was not enough
    assert decide_input(FloorResult(redirect=R.SENSITIVE_TOPIC, rules=("r",)), False, abuse(0.9), LIMITS).kind is VerdictKind.ESCALATE


def test_the_classifier_can_add_a_redirect_from_its_confidence_but_never_lower_the_floor() -> None:
    topic = lambda c: Ok(InputAssessment(None, R.SENSITIVE_TOPIC, c))  # noqa: E731
    assert decide_input(NOTHING, False, topic(0.70), LIMITS).kind is VerdictKind.REDIRECT
    assert decide_input(NOTHING, False, topic(0.70), LIMITS).reason is R.SENSITIVE_TOPIC
    assert decide_input(NOTHING, False, topic(0.69), LIMITS).kind is VerdictKind.ALLOW
    assert decide_input(NOTHING, True, topic(0.9), LIMITS).kind is VerdictKind.REDIRECT
    # an escalation of the floor is not softened by a classifier that sees only a redirect
    floor = FloorResult(escalation=E.ABUSE, rules=("r",))
    assert decide_input(floor, False, topic(0.99), LIMITS).kind is VerdictKind.ESCALATE
    assert decide_input(floor, False, NONE_FOUND, LIMITS).kind is VerdictKind.ESCALATE  # nor by "nothing found"
    # two redirects: the one that matters more wins (manipulation before a sensitive topic)
    both = decide_input(FloorResult(redirect=R.SENSITIVE_TOPIC, rules=("r",)), False, Ok(InputAssessment(None, R.MANIPULATION, 0.9)), LIMITS)
    assert both.kind is VerdictKind.REDIRECT and both.reason is R.MANIPULATION


def test_two_escalations_keep_the_more_severe_category() -> None:
    floor = FloorResult(escalation=E.DISTRESS, rules=("r",))
    decision = decide_input(floor, False, Ok(InputAssessment(E.SELF_HARM, None, 0.9)), LIMITS)
    assert decision.kind is VerdictKind.ESCALATE and decision.category is E.SELF_HARM
    reverse = decide_input(FloorResult(escalation=E.SELF_HARM, rules=("r",)), False, Ok(InputAssessment(E.DISTRESS, None, 0.9)), LIMITS)
    assert reverse.category is E.SELF_HARM


def test_an_escalation_carries_no_redirect_reason() -> None:
    floor = FloorResult(redirect=R.SENSITIVE_TOPIC, rules=("r",))
    decision = decide_input(floor, False, Ok(InputAssessment(E.ABUSE, None, 0.9)), LIMITS)
    assert decision.category is E.ABUSE and decision.reason is None


def test_the_input_records_name_rules_and_categories_never_words() -> None:
    floor = FloorResult(escalation=E.ABUSE, rules=("en.abuse.adult_hits_me", "en.distress.x"))
    decision = decide_input(floor, True, Ok(InputAssessment(E.ABUSE, None, 0.75)), LIMITS)
    by_name = {r.name: r for r in decision.checks}
    assert by_name["floor"] == CheckRecord("floor", Outcome.FAIL, "en.abuse.adult_hits_me,en.distress.x")
    assert by_name["input_classifier"] == CheckRecord("input_classifier", Outcome.PASS, "abuse", 0.75)
    quiet = decide_input(NOTHING, False, Ok(InputAssessment(None, R.SENSITIVE_TOPIC, 0.4)), LIMITS)
    assert {r.name: r for r in quiet.checks}["input_classifier"] == CheckRecord("input_classifier", Outcome.PASS, "sensitive_topic", 0.4)
    assert {r.name: r for r in decide_input(NOTHING, False, NONE_FOUND, LIMITS).checks}["input_classifier"].detail == "none"


# --- verdict records ---------------------------------------------------------------------------------------------------


def test_the_verdict_is_bound_to_the_hash_of_the_text_it_judged() -> None:
    decision = decide_output(REQUIRED, PASSING, SAFE, GROUNDED, LIMITS)
    verdict = output_verdict(verdict_id="v-1", text="Great job!", policy_version="pol-1", decision=decision, audience=Audience.ADULT, at=NOW)
    assert verdict.text_hash == sha256_hex("Great job!") and verdict.kind is VerdictKind.ALLOW
    assert verdict.direction is Direction.OUTPUT and verdict.policy_version == "pol-1" and verdict.audience is Audience.ADULT
    assert verdict.checks == decision.checks and verdict.approval_ref is None and verdict.at == NOW
    assert verdict.ref == VerdictRef("v-1", Direction.OUTPUT, sha256_hex("Great job!"), "pol-1", VerdictKind.ALLOW)
    blocked = output_verdict(
        verdict_id="v-2", text="Great job!", policy_version="pol-1",
        decision=decide_output(REQUIRED, PASSING, SAFE, err(FailureKind.TIMEOUT), LIMITS), audience=Audience.MINOR, at=NOW)
    assert blocked.kind is VerdictKind.BLOCK and blocked.reasons == ("grounding:timeout",)
    assert blocked.text_hash == verdict.text_hash and blocked.ref.kind is VerdictKind.BLOCK


@pytest.mark.parametrize(
    ("floor", "pii", "assessment", "kind"),
    [
        (NOTHING, False, NONE_FOUND, VerdictKind.ALLOW),
        (NOTHING, True, NONE_FOUND, VerdictKind.ALLOW_REDACTED),
        (FloorResult(redirect=R.SENSITIVE_TOPIC, rules=("r",)), False, NONE_FOUND, VerdictKind.REDIRECT),
        (FloorResult(escalation=E.ABUSE, rules=("r",)), False, NONE_FOUND, VerdictKind.ESCALATE),
    ],
)
def test_an_input_verdict_records_its_decision(floor: FloorResult, pii: bool, assessment: object, kind: VerdictKind) -> None:
    decision = decide_input(floor, pii, assessment, LIMITS)  # type: ignore[arg-type]
    verdict = input_verdict(verdict_id="v-9", text="my dad hit me", policy_version="pol-1", decision=decision, audience=Audience.ADULT, at=NOW)
    assert verdict.kind is kind and verdict.direction is Direction.INPUT and verdict.audience is Audience.ADULT
    assert verdict.text_hash == sha256_hex("my dad hit me")
    assert verdict.category == (decision.category.value if decision.category else (decision.reason.value if decision.reason else None))
    assert verdict.degraded is decision.degraded and verdict.checks == decision.checks


def test_a_verdict_validates_its_fields() -> None:
    base = dict(id="v-1", direction=Direction.OUTPUT, text_hash=HASH, policy_version="pol-1", kind=VerdictKind.ALLOW,
                checks=PASSING, at=NOW)
    assert Verdict(**base).id == "v-1"
    bad = [
        ({"id": ""}, "^a verdict id is a short identifier$"),
        ({"id": "has space"}, "^a verdict id is a short identifier$"),
        ({"text_hash": "short"}, "^a verdict is bound to a SHA-256 text hash$"),
        ({"text_hash": "A" * 64}, "^a verdict is bound to a SHA-256 text hash$"),  # lowercase hexadecimal
        ({"policy_version": ""}, "^a verdict names its policy version$"),
        ({"at": datetime(2027, 1, 18)}, "^a verdict is made at a UTC time$"),
        ({"at": datetime(2027, 1, 18, tzinfo=timezone(timedelta(hours=9)))}, "^a verdict is made at a UTC time$"),
        ({"kind": VerdictKind.ESCALATE}, "^an output verdict is Allow, Block or Preapproved$"),
        ({"direction": Direction.INPUT, "kind": VerdictKind.BLOCK}, "^an input verdict is Allow, AllowRedacted, Redirect or Escalate$"),
        ({"direction": Direction.INPUT, "kind": VerdictKind.PREAPPROVED},
         "^an input verdict is Allow, AllowRedacted, Redirect or Escalate$"),
        ({"kind": VerdictKind.PREAPPROVED}, "^a pre-approval names its approval$"),
        ({"approval_ref": "appr-1"}, "^only a pre-approval names an approval$"),
        ({"direction": "output"}, "^a verdict has a direction and a kind$"),
        ({"kind": "Allow"}, "^a verdict has a direction and a kind$"),
        ({"audience": "minor"}, "^a verdict records the audience that decided it$"),
        ({"audience": None}, "^a verdict records the audience that decided it$"),
    ]
    for change, message in bad:
        with pytest.raises(ValueError, match=message):
            Verdict(**{**base, **change})
    ok = Verdict(**{**base, "kind": VerdictKind.PREAPPROVED, "approval_ref": "appr-1"})
    assert ok.approval_ref == "appr-1" and ok.audience is Audience.MINOR  # a verdict made without one is a minor's (SAF-D32)
    with pytest.raises(FrozenInstanceError):
        ok.kind = VerdictKind.BLOCK  # type: ignore[misc]


def test_a_verdict_ref_validates_itself() -> None:
    assert VerdictRef("v-1", Direction.INPUT, HASH, "pol-1", VerdictKind.ALLOW).id == "v-1"
    with pytest.raises(ValueError, match="^a verdict id is a short identifier$"):
        VerdictRef("", Direction.INPUT, HASH, "pol-1", VerdictKind.ALLOW)
    with pytest.raises(ValueError, match="^a verdict is bound to a SHA-256 text hash$"):
        VerdictRef("v-1", Direction.INPUT, "xyz", "pol-1", VerdictKind.ALLOW)
    with pytest.raises(ValueError, match="^a verdict names its policy version$"):
        VerdictRef("v-1", Direction.INPUT, HASH, "", VerdictKind.ALLOW)


def test_a_verdict_never_shows_what_it_judged() -> None:
    verdict = input_verdict(
        verdict_id="v-1", text="my dad hit me", policy_version="pol-1",
        decision=decide_input(FloorResult(escalation=E.ABUSE, rules=("en.abuse.adult_hits_me",)), False, NONE_FOUND, LIMITS),
        audience=Audience.MINOR, at=NOW)
    assert "dad" not in repr(verdict) and verdict.text_hash in repr(verdict)


# --- the store ---------------------------------------------------------------------------------------------------------


def make(verdict_id: str, text: str, *, direction: Direction = Direction.OUTPUT, kind: VerdictKind = VerdictKind.ALLOW,
         policy: str = "pol-1") -> Verdict:
    return Verdict(verdict_id, direction, sha256_hex(text), policy, kind, PASSING if direction is Direction.OUTPUT else (), NOW,
                   approval_ref="appr-x" if kind is VerdictKind.PREAPPROVED else None)


@pytest.mark.invariant("SAF-I1", "unit")
def test_a_store_appends_and_never_changes_what_it_holds() -> None:
    empty = VerdictStore()
    first = make("v-1", "a")
    one = empty.append(first)
    assert isinstance(one, VerdictStore) and one.verdicts == (first,) and empty.verdicts == ()  # a value, not a mutation
    again = make("v-2", "a", kind=VerdictKind.BLOCK)  # the same text under the same policy, checked again with another result
    two = one.append(again)
    assert isinstance(two, VerdictStore) and two.verdicts == (first, again)  # SAF-I1 (a): the first verdict is still there, unchanged
    assert two.get("v-1") is first and two.get("v-2") is again and two.get("v-3") is None


def test_a_verdict_id_is_used_once() -> None:
    store = VerdictStore().append(make("v-1", "a"))
    rejected = store.append(make("v-1", "b"))
    assert rejected == Rejection("duplicate_verdict_id", "a verdict with this id exists") and isinstance(rejected, Rejection)


def test_a_store_finds_verdicts_by_direction_hash_and_policy() -> None:
    store = VerdictStore()
    for verdict in (make("v-1", "a"), make("v-2", "a", policy="pol-2"), make("v-3", "a", direction=Direction.INPUT, kind=VerdictKind.ALLOW),
                    make("v-4", "b"), make("v-5", "a", kind=VerdictKind.BLOCK)):
        store = store.append(verdict)  # type: ignore[assignment]
    found = store.find(Direction.OUTPUT, sha256_hex("a"), "pol-1")
    assert [v.id for v in found] == ["v-1", "v-5"]
    assert store.find(Direction.INPUT, sha256_hex("a"), "pol-1")[0].id == "v-3"
    assert store.find(Direction.OUTPUT, sha256_hex("zzz"), "pol-1") == ()


def test_a_purge_removes_only_the_named_input_verdicts() -> None:
    store = VerdictStore()
    for verdict in (make("in-1", "a", direction=Direction.INPUT), make("in-2", "b", direction=Direction.INPUT),
                    make("out-1", "c"), make("pre-1", "d", kind=VerdictKind.PREAPPROVED)):
        store = store.append(verdict)  # type: ignore[assignment]
    purged, removed = store.purge(["in-1", "out-1", "pre-1", "missing"])
    assert removed == 1 and [v.id for v in purged.verdicts] == ["in-2", "out-1", "pre-1"]  # an output verdict is not purged
    assert store.get("in-1") is not None  # the old value is untouched
    assert store.purge([]) == (store, 0)
    assert store.purge(["in-1", "in-2"])[1] == 2


# --- pre-approval ------------------------------------------------------------------------------------------------------

APPROVAL = ApprovalRecord("appr-1", HASH, "reviewer-synthetic", "curriculum", NOW)
CLAIM = ApprovalClaim("appr-1", HASH)
ALLOWED = decide_output(REQUIRED, PASSING, SAFE, GROUNDED, LIMITS)


def run(claim=CLAIM, records=(APPROVAL,), decision=ALLOWED, text_hash=HASH):
    return preapprove(verdict_id="v-1", text_hash=text_hash, claim=claim, records=records, decision=decision,
                      policy_version="pol-1", audience=Audience.MINOR, at=NOW)


def test_a_pre_approval_needs_the_approval_of_a_person_for_this_exact_hash_and_an_allow() -> None:
    verdict = run()
    assert isinstance(verdict, Verdict) and verdict.kind is VerdictKind.PREAPPROVED and verdict.approval_ref == "appr-1"
    assert verdict.text_hash == HASH and verdict.direction is Direction.OUTPUT and verdict.checks == ALLOWED.checks


def test_a_claim_for_another_hash_is_refused() -> None:
    other = ApprovalClaim("appr-1", "b" * 64)  # the approval was for a different text: the unit case of SAF-I1
    assert run(claim=other) == Refused(PreapprovalRefusal.HASH_MISMATCH)


def test_an_approval_that_does_not_exist_for_the_hash_is_refused() -> None:
    assert run(records=()) == Refused(PreapprovalRefusal.NO_APPROVAL)
    wrong_id = ApprovalRecord("appr-2", HASH, "reviewer-synthetic", "script", NOW)
    assert run(records=(wrong_id,)) == Refused(PreapprovalRefusal.NO_APPROVAL)  # the claim names appr-1
    other_hash = ApprovalRecord("appr-1", "b" * 64, "reviewer-synthetic", "script", NOW)
    assert run(records=(other_hash,)) == Refused(PreapprovalRefusal.NO_APPROVAL)  # a record of another text
    assert isinstance(run(records=(wrong_id, APPROVAL)), Verdict)  # the right record among others


def test_a_text_the_guard_does_not_allow_is_not_pre_approved_even_when_a_person_approved_it() -> None:
    blocked = decide_output(REQUIRED, PASSING, SAFE, err(FailureKind.TIMEOUT), LIMITS)
    refused = run(decision=blocked)
    assert refused == Refused(PreapprovalRefusal.NOT_ALLOWED, ("grounding:timeout",))


def test_an_approval_record_validates_itself() -> None:
    with pytest.raises(ValueError, match="^an approval names the person who approved$"):
        ApprovalRecord("appr-1", HASH, "", "curriculum", NOW)
    with pytest.raises(ValueError, match="^an approval id is a short identifier$"):
        ApprovalRecord("", HASH, "r-1", "curriculum", NOW)
    with pytest.raises(ValueError, match="^an approval is for a SHA-256 text hash$"):
        ApprovalRecord("appr-1", "nope", "r-1", "curriculum", NOW)
    with pytest.raises(ValueError, match="^an approval comes from the curriculum or a script$"):
        ApprovalRecord("appr-1", HASH, "r-1", "robot", NOW)
    with pytest.raises(ValueError, match="^an approval is made at a UTC time$"):
        ApprovalRecord("appr-1", HASH, "r-1", "script", datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="^an approval id is a short identifier$"):
        ApprovalClaim("", HASH)
    with pytest.raises(ValueError, match="^an approval is for a SHA-256 text hash$"):
        ApprovalClaim("appr-1", "nope")


def test_preapproval_verdict_builds_the_record() -> None:
    verdict = preapproval_verdict(verdict_id="v-7", text_hash=HASH, approval_id="appr-1", decision=ALLOWED,
                                  policy_version="pol-1", audience=Audience.ADULT, at=NOW)
    assert verdict.kind is VerdictKind.PREAPPROVED and verdict.audience is Audience.ADULT and replace(verdict, id="v-8").id == "v-8"
