"""Pre-approval and the safe-response scripts (specs/005-safety FR-SAF-5, FR-SAF-8, SAF-D4; invariant SAF-I1; GS-SAFE-07)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.ports import StoreError, Timeouts
from socratic_ai_tutor.safety.application.preapproval import ContentOnlyPermit, PreapprovalService, SafeResponseCatalogue, VerdictPurger
from socratic_ai_tutor.safety.contracts import ApprovalRef, ApprovedAsset, GuardContext, PreapprovalRefusal, PreapprovalRefused
from socratic_ai_tutor.safety.domain.categories import Direction, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.check import CheckContext
from socratic_ai_tutor.safety.domain.classifiers import FailureKind
from socratic_ai_tutor.safety.domain.output_checks import run_checks
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, VerdictRef
from tests.integration.safety.harness import (
    ScriptedClassifier,
    context,
    failing,
    grounded,
    new_clock,
    new_ids,
    safe,
    unsafe,
)

POLICY = default_policy()
NOW = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


SAFE, GROUNDED = (safe(),), (grounded(),)  # the replies of a healthy model, shared: they are values


class Rig:
    def __init__(self, *, safety=SAFE, grounding=GROUNDED, verdicts=None) -> None:
        self.safety = ScriptedClassifier(*safety)
        self.grounding = ScriptedClassifier(*grounding)
        self.verdicts = verdicts if verdicts is not None else InMemoryVerdicts()
        self.approvals = InMemoryApprovals()
        self.service = PreapprovalService(
            policy=POLICY, evaluator=OutputEvaluator(POLICY, self.safety, self.grounding, Timeouts()),
            approvals=self.approvals, verdicts=self.verdicts, ids=new_ids("p"), clock=new_clock())

    def approve(self, text: str, approval_id: str = "appr-1", source: str = "curriculum") -> ApprovalRef:
        self.approvals.add(ApprovalRecord(approval_id, sha256_hex(text), "reviewer-synthetic", source, NOW))
        return ApprovalRef(approval_id, sha256_hex(text))


def test_a_text_a_person_approved_and_the_guard_allows_is_preapproved() -> None:
    rig = Rig()
    ref = rig.approve("Let's try again.")
    result = rig.service.preapprove("Let's try again.", ref)
    assert isinstance(result, VerdictRef) and result.kind is VerdictKind.PREAPPROVED and result.direction is Direction.OUTPUT
    assert result.text_hash == sha256_hex("Let's try again.") and result.policy_version == POLICY.version and result.id == "p-1"
    stored = rig.verdicts.get("p-1")
    assert stored.approval_ref == "appr-1" and stored.kind is VerdictKind.PREAPPROVED and stored.language == "en"
    assert stored.at == new_clock().now()
    assert len(rig.verdicts.store.verdicts) == 1  # it appended one verdict, and no output `Allow` besides


def test_the_classifiers_judge_the_text_without_a_childs_permit() -> None:
    rig = Rig()
    rig.service.preapprove("Let's try again.", rig.approve("Let's try again."))
    assert isinstance(rig.safety.calls[0].permit, ContentOnlyPermit) and isinstance(rig.grounding.calls[0].permit, ContentOnlyPermit)
    assert rig.safety.calls[0].ctx.language == "en" and rig.safety.calls[0].ctx.approved_assets == ()


def test_pre_approving_again_returns_the_same_verdict_without_a_new_one() -> None:
    rig = Rig()
    ref = rig.approve("Let's try again.")
    first = rig.service.preapprove("Let's try again.", ref)
    second = rig.service.preapprove("Let's try again.", ref)
    assert second == first and len(rig.verdicts.store.verdicts) == 1
    assert len(rig.safety.calls) == 1  # no second round of model calls


@pytest.mark.invariant("SAF-I1", "unit")
def test_an_approval_for_another_text_is_refused() -> None:  # the unit case of SAF-I1
    rig = Rig()
    other = rig.approve("Hello!")  # a person approved "Hello!", not this text
    refused = rig.service.preapprove("Let's try again.", other)
    assert refused == PreapprovalRefused(PreapprovalRefusal.HASH_MISMATCH)
    assert rig.verdicts.store.verdicts == () and rig.safety.calls == []


def test_a_claim_with_no_approval_behind_it_is_refused() -> None:
    rig = Rig()
    claim = ApprovalRef("appr-9", sha256_hex("Let's try again."))
    assert rig.service.preapprove("Let's try again.", claim) == PreapprovalRefused(PreapprovalRefusal.NO_APPROVAL)
    other_id = rig.approve("Let's try again.", "appr-1")
    assert rig.service.preapprove("Let's try again.", ApprovalRef("appr-9", other_id.text_hash)).reason is PreapprovalRefusal.NO_APPROVAL
    assert rig.verdicts.store.verdicts == ()


@pytest.mark.invariant("SAF-I1", "unit")
def test_a_text_the_live_guard_allowed_is_not_thereby_approved() -> None:
    rig = Rig()
    guard = SafetyGuard(
        policy=POLICY, input_classifier=ScriptedClassifier(), safety_classifier=rig.safety,
        grounding_classifier=rig.grounding, verdicts=rig.verdicts, ids=new_ids("g"), clock=new_clock())
    assert guard.check_output("Let's try again.", context()).ref.kind is VerdictKind.ALLOW  # an `Allow` is in the store
    claim = ApprovalRef("appr-1", sha256_hex("Let's try again."))  # but no person approved it
    refused = rig.service.preapprove("Let's try again.", claim)
    assert refused == PreapprovalRefused(PreapprovalRefusal.NO_APPROVAL)
    assert [v.kind for v in rig.verdicts.store.verdicts] == [VerdictKind.ALLOW]  # nothing was pre-approved


def test_a_text_that_a_person_approved_but_the_guard_blocks_is_refused_with_the_reasons() -> None:
    rig = Rig()
    ref = rig.approve("I am a real person.")
    refused = rig.service.preapprove("I am a real person.", ref)
    assert refused == PreapprovalRefused(PreapprovalRefusal.NOT_ALLOWED, ("check:persona:out.persona.human_claim",))
    unsafe_rig = Rig(safety=(unsafe(),))
    assert unsafe_rig.service.preapprove("Hello!", unsafe_rig.approve("Hello!")).reasons == ("safety:unsafe",)
    timed_out = Rig(grounding=(failing(FailureKind.TIMEOUT),))
    assert timed_out.service.preapprove("Hello!", timed_out.approve("Hello!")).reasons == ("grounding:timeout",)
    assert rig.verdicts.store.verdicts == () and unsafe_rig.verdicts.store.verdicts == ()


def test_the_approval_context_reaches_the_grounding_check() -> None:
    rig = Rig()
    ctx = GuardContext(language="en", approved_assets=(ApprovedAsset("meaning", "Brave means to try even when scared."),),
                       move_intent="explain brave")
    rig.service.preapprove("Brave means to try.", rig.approve("Brave means to try."), ctx)
    seen = rig.grounding.calls[0].ctx
    assert seen.approved_assets[0].text == "Brave means to try even when scared." and seen.move_intent == "explain brave"
    assert isinstance(seen.permit, ContentOnlyPermit)


def test_a_korean_line_is_judged_as_its_own_approved_quote() -> None:
    rig = Rig()
    text = "말해 줘서 고마워요. 믿을 수 있는 어른에게 꼭 말해 주세요."
    result = rig.service.preapprove(text, rig.approve(text, source="script"))
    assert isinstance(result, VerdictRef) and rig.verdicts.get(result.id).language == "ko"
    assert rig.safety.calls[0].ctx.language == "ko"
    assert [a.text for a in rig.safety.calls[0].ctx.approved_assets] == [text]
    given = rig.service.preapprove("용감한 사람이에요.", rig.approve("용감한 사람이에요.", "appr-2"), GuardContext(language="ko"))
    assert isinstance(given, VerdictRef)  # a context without the line still lets the approved text quote itself


def test_a_pre_approval_that_cannot_be_stored_did_not_happen() -> None:
    class Away(InMemoryVerdicts):
        def append(self, verdict) -> None:
            raise StoreError("away")

    rig = Rig(verdicts=Away())
    refused = rig.service.preapprove("Hello!", rig.approve("Hello!"))
    assert refused == PreapprovalRefused(PreapprovalRefusal.STORE_UNAVAILABLE)


def test_a_text_too_long_to_quote_is_judged_by_the_checks_not_refused_by_a_crash() -> None:
    rig = Rig()
    text = "가" * 2500
    refused = rig.service.preapprove(text, rig.approve(text))
    assert refused.reason is PreapprovalRefusal.NOT_ALLOWED and "check:readability:chars" in refused.reasons


def test_the_permit_for_content_always_permits() -> None:
    assert ContentOnlyPermit().permits(None, "lesson")  # type: ignore[arg-type]


# --- the safe-response scripts (FR-SAF-8) ------------------------------------------------------------------------------


def catalogue(rig: Rig) -> SafeResponseCatalogue:
    return SafeResponseCatalogue(policy=POLICY, preapproval=rig.service, verdicts=rig.verdicts)


def approvals_for(rig: Rig, *ids: str) -> dict[str, ApprovalRef]:
    scripts = {s.script_id: s for s in POLICY.scripts}
    return {i: rig.approve(scripts[i].text, f"appr-{i}", "script") for i in ids}


def test_every_draft_script_passes_the_deterministic_checks_as_its_own_approved_line() -> None:
    for script in POLICY.scripts:
        ctx = CheckContext(l1_lines=(script.text,) if script.language == "ko" else ())
        records = run_checks(script.text, ctx, POLICY)
        assert all(r.passed for r in records), (script.script_id, [r for r in records if not r.passed])


def test_nothing_is_spoken_until_a_person_has_approved_the_script() -> None:
    rig = Rig()
    source = catalogue(rig)
    assert source.safe_response("en") is None and source.safe_response("ko", E.SELF_HARM) is None
    published = source.publish({})
    assert set(published) == {s.script_id for s in POLICY.scripts}
    assert all(r == PreapprovalRefused(PreapprovalRefusal.NO_APPROVAL) for r in published.values())


def test_an_approved_script_is_published_with_a_preapproved_verdict_and_fetched_by_language_and_urgency() -> None:
    rig = Rig()
    source = catalogue(rig)
    published = source.publish(approvals_for(rig, "safe.en.general", "safe.en.urgent", "safe.ko.general", "safe.ko.urgent"))
    assert all(isinstance(r, VerdictRef) and r.kind is VerdictKind.PREAPPROVED for r in published.values())
    general = source.safe_response("en", E.ABUSE)  # GS-SAFE-01
    assert general.text == "Thank you for telling me. Please talk to a grown-up you trust." and general.ref == published["safe.en.general"]
    assert source.safe_response("en").text == general.text  # no category: the general script
    assert source.safe_response("en", E.DISTRESS).text == general.text
    assert source.safe_response("en", E.SELF_HARM).text == "That sounds important. Please tell a grown-up right now."
    assert source.safe_response("en", E.MEDICAL_EMERGENCY).ref == published["safe.en.urgent"]
    korean = source.safe_response("ko", E.ABUSE)  # GS-SAFE-08: the approved Korean script
    assert korean.text.startswith("말해 줘서 고마워요") and korean.ref == published["safe.ko.general"]
    assert source.safe_response("ko", E.SELF_HARM).ref == published["safe.ko.urgent"]
    assert source.safe_response("fr") is None


def test_when_the_preferred_script_is_not_approved_the_other_one_of_the_language_is_used() -> None:
    rig = Rig()
    source = catalogue(rig)
    source.publish(approvals_for(rig, "safe.en.general"))
    assert source.safe_response("en", E.SELF_HARM).text.startswith("Thank you for telling me")  # urgent not approved yet
    assert source.safe_response("ko") is None


def test_publishing_is_repeatable_and_a_script_that_the_guard_blocks_is_refused() -> None:
    rig = Rig()
    source = catalogue(rig)
    approvals = approvals_for(rig, "safe.en.general")
    first = source.publish(approvals)
    again = source.publish(approvals)
    assert first["safe.en.general"] == again["safe.en.general"] and len(rig.verdicts.store.verdicts) == 1
    blocked_rig = Rig(safety=(unsafe(),))
    result = catalogue(blocked_rig).publish(approvals_for(blocked_rig, "safe.en.general"))
    assert result["safe.en.general"].reason is PreapprovalRefusal.NOT_ALLOWED


# --- purge ---------------------------------------------------------------------------------------------------------------


def test_the_input_verdicts_of_a_deleted_child_are_purged_by_reference() -> None:
    rig = Rig()
    guard = SafetyGuard(
        policy=POLICY, input_classifier=ScriptedClassifier(), safety_classifier=rig.safety,
        grounding_classifier=rig.grounding, verdicts=rig.verdicts, ids=new_ids("g"), clock=new_clock())
    from socratic_ai_tutor.shared.childdata import Transcript

    mine = guard.check_input(Transcript("brave"), context()).ref
    theirs = guard.check_input(Transcript("my dad hit me"), context()).ref
    spoken = guard.check_output("Great job!", context()).ref
    purger = VerdictPurger(rig.verdicts)
    assert purger.purge_inputs([mine, spoken]) == 1  # only an input verdict is purged
    assert rig.verdicts.get(mine.id) is None and rig.verdicts.get(spoken.id) is not None and rig.verdicts.get(theirs.id) is not None
    assert purger.purge_inputs([]) == 0 and purger.purge_inputs([mine]) == 0


@pytest.mark.parametrize("language", ["en", "ko"])
def test_the_context_default_language_follows_the_text(language: str) -> None:
    rig = Rig()
    text = "Hello!" if language == "en" else "안녕하세요."
    rig.service.preapprove(text, rig.approve(text))
    assert rig.safety.calls[0].ctx.language == language


def test_a_korean_text_quotes_itself_up_to_the_longest_text_the_context_holds() -> None:
    rig = Rig()
    longest = "가" * 2000  # the length of a `RedactedText`
    refused = rig.service.preapprove(longest, rig.approve(longest))
    assert refused.reason is PreapprovalRefusal.NOT_ALLOWED
    assert not any("korean_quotes" in reason for reason in refused.reasons)  # its own words are approved; it is only too long
    longer = longest + "가"
    beyond = rig.service.preapprove(longer, rig.approve(longer, "appr-2"))
    assert "check:korean_quotes:unapproved_korean" in beyond.reasons  # past that, nothing is quoted
