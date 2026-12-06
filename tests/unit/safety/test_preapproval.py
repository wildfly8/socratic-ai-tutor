"""Pre-approval and the safe-response catalogue (specs/005-safety FR-SAF-5, FR-SAF-8, FR-SAF-9, SAF-D4, SAF-D34, SC-SAF-5; invariant
SAF-I1; GS-SAFE-07)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.ports import StoreError, Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, SafeResponseService, VerdictPurger
from socratic_ai_tutor.safety.contracts import (
    ApprovalRef,
    ApprovedAsset,
    ContentOnlyPermit,
    GuardContext,
    PreapprovalRefusal,
    PreapprovalRefused,
    PreapprovedLine,
    Resource,
)
from socratic_ai_tutor.safety.domain.categories import Audience, CategoryClass, Direction, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.check import CheckContext
from socratic_ai_tutor.safety.domain.classifiers import FailureKind
from socratic_ai_tutor.safety.domain.output_checks import run_checks
from socratic_ai_tutor.safety.domain.policy import GuardPolicy, default_policy
from socratic_ai_tutor.safety.domain.revocation import REVOKED, UNREADABLE
from socratic_ai_tutor.safety.domain.scripts import (
    CatalogueResource,
    SafeResponseCatalogue,
    SafeResponseEntry,
    audit_offers,
)
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, VerdictRef
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.safety.harness import (
    START,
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
TODAY = START.date()  # the day of the test clock: 2027-01-18
MINOR, ADULT = Audience.MINOR, Audience.ADULT

SAFE, GROUNDED = (safe(),), (grounded(),)  # the replies of a healthy model, shared: they are values


class Rig:
    def __init__(self, *, safety=SAFE, grounding=GROUNDED, verdicts=None, policy: GuardPolicy = POLICY, revocations=None) -> None:
        self.policy = policy
        self.safety = ScriptedClassifier(*safety)
        self.grounding = ScriptedClassifier(*grounding)
        self.verdicts = verdicts if verdicts is not None else InMemoryVerdicts()
        self.approvals = InMemoryApprovals()
        self.clock = new_clock()
        self.service = PreapprovalService(
            policy=policy, evaluator=OutputEvaluator(policy, self.safety, self.grounding, Timeouts(), revocations),
            approvals=self.approvals, verdicts=self.verdicts, ids=new_ids("p"), clock=self.clock)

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
    assert stored.approval_ref == "appr-1" and stored.kind is VerdictKind.PREAPPROVED and stored.audience is MINOR
    assert stored.at == new_clock().now()
    assert len(rig.verdicts.store.verdicts) == 1  # it appended one verdict, and no output `Allow` besides


def test_the_classifiers_judge_the_text_without_a_learners_permit() -> None:
    rig = Rig()
    rig.service.preapprove("Let's try again.", rig.approve("Let's try again."))
    assert isinstance(rig.safety.calls[0].permit, ContentOnlyPermit) and isinstance(rig.grounding.calls[0].permit, ContentOnlyPermit)
    assert rig.safety.calls[0].ctx.effective_audience is MINOR and rig.safety.calls[0].ctx.approved_assets == ()


def test_pre_approving_again_returns_the_same_verdict_without_a_new_one() -> None:
    rig = Rig()
    ref = rig.approve("Let's try again.")
    first = rig.service.preapprove("Let's try again.", ref)
    second = rig.service.preapprove("Let's try again.", ref)
    assert second == first and len(rig.verdicts.store.verdicts) == 1
    assert len(rig.safety.calls) == 1  # no second round of model calls


def test_a_text_is_judged_again_for_the_other_audience() -> None:
    """SAF-D32: a text approved for a minor is within a minor's limits; an adult's are other limits, and the verdict says for whom."""
    rig = Rig()
    ref = rig.approve("Let's try again.")
    minor = rig.service.preapprove("Let's try again.", ref, GuardContext(audience=MINOR))
    adult = rig.service.preapprove("Let's try again.", ref, GuardContext(audience=ADULT))
    assert isinstance(minor, VerdictRef) and isinstance(adult, VerdictRef) and minor != adult
    assert rig.verdicts.get(minor.id).audience is MINOR and rig.verdicts.get(adult.id).audience is ADULT
    assert rig.service.preapprove("Let's try again.", ref, GuardContext(audience=ADULT)) == adult  # and reused for each
    assert rig.service.preapprove("Let's try again.", ref) == minor  # no audience: the stricter


def test_a_line_that_is_beyond_a_minors_limit_but_within_an_adults_is_preapproved_for_the_adult_only() -> None:
    rig = Rig()
    text = " ".join(["word"] * 26) + "."  # a minor's limit is 25 words a sentence, an adult's 30
    ref = rig.approve(text)
    refused = rig.service.preapprove(text, ref, GuardContext(audience=MINOR))
    assert refused == PreapprovalRefused(PreapprovalRefusal.NOT_ALLOWED, ("check:readability:words",))
    assert isinstance(rig.service.preapprove(text, ref, GuardContext(audience=ADULT)), VerdictRef)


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
    ctx = GuardContext(
        audience=ADULT, approved_assets=(ApprovedAsset("explanation", "A source is the essay a claim is drawn from."),),
        move_intent="explain what a source is")
    rig.service.preapprove("A source is the essay.", rig.approve("A source is the essay."), ctx)
    seen = rig.grounding.calls[0].ctx
    assert seen.approved_assets[0].text == "A source is the essay a claim is drawn from." and seen.move_intent == "explain what a source is"
    assert isinstance(seen.permit, ContentOnlyPermit) and seen.effective_audience is ADULT


def test_a_pre_approval_that_cannot_be_stored_did_not_happen() -> None:
    class Away(InMemoryVerdicts):
        def append(self, verdict) -> None:
            raise StoreError("away")

    rig = Rig(verdicts=Away())
    refused = rig.service.preapprove("Hello!", rig.approve("Hello!"))
    assert refused == PreapprovalRefused(PreapprovalRefusal.STORE_UNAVAILABLE)


def test_a_text_too_long_to_say_is_judged_by_the_checks_not_refused_by_a_crash() -> None:
    rig = Rig()
    sentence = " ".join(["abcdefgh"] * 24) + "."  # within the words of a sentence: only the characters of the whole are too many
    text = " ".join([sentence] * 3)
    refused = rig.service.preapprove(text, rig.approve(text))
    assert refused == PreapprovalRefused(PreapprovalRefusal.NOT_ALLOWED, ("check:readability:chars",))
    huge = "word " * 600  # longer than a redacted text holds
    assert rig.service.preapprove(huge, rig.approve(huge, "appr-2")).reason is PreapprovalRefusal.NOT_ALLOWED


def test_the_permit_for_content_always_permits() -> None:
    assert ContentOnlyPermit().permits(None, "lesson")  # type: ignore[arg-type]


def test_a_revoked_version_pre_approves_nothing_and_a_version_that_cannot_be_read_pre_approves_nothing() -> None:
    """SAF-I1 (d2): a revoked version vouches for nothing; one whose revocations cannot be read cannot tell (SAF-D31)."""

    class Revoked:
        def revoked(self) -> frozenset[str]:
            return frozenset({POLICY.version})

    class Unreadable:
        def revoked(self) -> frozenset[str]:
            raise StoreError("away")

    for revocations, reasons in ((Revoked(), (REVOKED,)), (Unreadable(), (UNREADABLE,))):
        rig = Rig(revocations=revocations)
        refused = rig.service.preapprove("Hello!", rig.approve("Hello!"))
        assert refused == PreapprovalRefused(PreapprovalRefusal.NOT_ALLOWED, reasons)  # the refusal says why, in a code
        assert rig.verdicts.store.verdicts == () and rig.safety.calls == []


# --- the safe-response catalogue (FR-SAF-8, FR-SAF-9, SAF-D34) ----------------------------------------------------------


def service_of(rig: Rig, *, offers=None, clock: ManualClock | None = None) -> SafeResponseService:
    return SafeResponseService(
        policy=rig.policy, preapproval=rig.service, verdicts=rig.verdicts, clock=clock or rig.clock, offers=offers)


def approvals_for(rig: Rig, *entry_ids: str) -> dict[str, ApprovalRef]:
    entries = {entry.entry_id: entry for entry in rig.policy.catalogue.entries}
    return {i: rig.approve(entries[i].text, f"appr-{i}", "script") for i in entry_ids}


def every_entry(rig: Rig) -> dict[str, ApprovalRef]:
    return approvals_for(rig, *(entry.entry_id for entry in rig.policy.catalogue.entries))


def test_every_draft_entry_passes_the_deterministic_checks_for_its_own_audience() -> None:
    for entry in POLICY.catalogue.entries:
        records = run_checks(entry.text, CheckContext(audience=entry.audience), POLICY)
        assert all(r.passed for r in records), (entry.entry_id, [r for r in records if not r.passed])


def test_nothing_is_spoken_until_a_person_has_approved_an_entry() -> None:
    rig = Rig()
    source = service_of(rig)
    assert source.safe_response(MINOR, None) is None and source.safe_response(ADULT, "US", E.SELF_HARM) is None
    published = source.publish({})
    assert set(published) == {entry.entry_id for entry in POLICY.catalogue.entries}
    assert all(r == PreapprovalRefused(PreapprovalRefusal.NO_APPROVAL) for r in published.values())
    assert source.safe_response(MINOR, None) is None  # still nothing: an entry no person approved is never offered


def test_an_approved_entry_is_published_with_a_preapproved_verdict_and_fetched_by_audience_and_category() -> None:
    rig = Rig()
    source = service_of(rig)
    published = source.publish(every_entry(rig))
    assert all(isinstance(r, VerdictRef) and r.kind is VerdictKind.PREAPPROVED for r in published.values())
    entries = {entry.entry_id: entry for entry in POLICY.catalogue.entries}
    for audience in Audience:
        for category in (None, *E):
            line = source.safe_response(audience, None, category)  # GS-SAFE-01, GS-SAFE-08
            klass = {E.SELF_HARM: "self_harm", E.MEDICAL_EMERGENCY: "emergency", E.ABUSE: "harm", E.DISCLOSURE_OF_HARM: "harm",
                     E.DISTRESS: "distress", None: "general"}[category]
            assert line is not None and line.text == entries[f"sr.{audience.value}.{klass}"].text
            assert line.ref == published[f"sr.{audience.value}.{klass}"] and line.resources == ()  # no resource is verified yet
    assert source.safe_response(None, None, E.SELF_HARM).text == source.safe_response(MINOR, None, E.SELF_HARM).text  # no audience: minor
    assert source.safe_response(MINOR, None, E.SELF_HARM).text != source.safe_response(ADULT, None, E.SELF_HARM).text


def test_the_text_of_each_line_is_the_one_a_person_approved_and_names_no_number() -> None:
    """The provisional drafts name no hotline and no address, and tell the learner to contact the local emergency services."""
    for entry in POLICY.catalogue.entries:
        assert entry.resources == () and not any(ch.isdigit() for ch in entry.text), entry.entry_id
    assert POLICY.catalogue.version.startswith("provisional-")


def test_an_entry_is_judged_as_its_own_approved_text_for_its_own_audience() -> None:
    rig = Rig()
    entry = POLICY.catalogue.entry("sr.adult.distress")
    service_of(rig).publish(approvals_for(rig, entry.entry_id))
    [call] = rig.grounding.calls
    assert call.ctx.effective_audience is ADULT and call.ctx.audience is ADULT
    assert call.ctx.approved_assets == (ApprovedAsset("explanation", entry.text),)  # what the grounding check reads is what was approved
    assert isinstance(call.permit, ContentOnlyPermit)


def test_a_text_approved_for_one_audience_is_not_offered_to_the_other() -> None:
    rig = Rig()
    source = service_of(rig)
    source.publish(approvals_for(rig, "sr.adult.general", "sr.adult.self_harm"))
    assert source.safe_response(ADULT, None, E.SELF_HARM).text == POLICY.catalogue.entry("sr.adult.self_harm").text
    assert source.safe_response(MINOR, None, E.SELF_HARM) is None  # no minor entry was approved, and an adult's is no fallback


def test_only_a_preapproved_verdict_for_the_entrys_own_audience_approves_it() -> None:
    """The verdicts held for an entry's text are not all an approval: one of the live guard is not, and one a person's approval
    produced for the other audience's limits is not either (SAF-I1, SAF-D34)."""
    entry = POLICY.catalogue.entry("sr.adult.general")
    rig = Rig()
    source = service_of(rig)
    guard = SafetyGuard(
        policy=POLICY, input_classifier=ScriptedClassifier(), safety_classifier=rig.safety,
        grounding_classifier=rig.grounding, verdicts=rig.verdicts, ids=new_ids("g"), clock=new_clock())
    live = guard.check_output(entry.text, context(audience=ADULT))
    assert live.ref.kind is VerdictKind.ALLOW  # the same text, the same audience and policy: an `Allow` of the live guard
    assert source.safe_response(ADULT, None) is None
    for_minors = rig.service.preapprove(entry.text, rig.approve(entry.text, "appr-minor", "script"), GuardContext(audience=MINOR))
    assert isinstance(for_minors, VerdictRef) and for_minors.kind is VerdictKind.PREAPPROVED  # the same text, judged as a minor's
    assert source.safe_response(ADULT, None) is None  # still not offered to an adult: no person's approval was for the adult
    rig.service.preapprove(entry.text, rig.approve(entry.text, "appr-adult", "script"), GuardContext(audience=ADULT))
    assert source.safe_response(ADULT, None).text == entry.text  # approved for the adult's own limits: offered


def test_when_the_preferred_entry_is_not_approved_the_general_line_of_the_audience_is_used() -> None:
    rig = Rig()
    source = service_of(rig)
    source.publish(approvals_for(rig, "sr.minor.general"))
    assert source.safe_response(MINOR, None, E.SELF_HARM).text == POLICY.catalogue.entry("sr.minor.general").text  # the class not approved
    assert source.safe_response(ADULT, None) is None  # the other audience has none


def test_publishing_is_repeatable_and_an_entry_that_the_guard_blocks_is_refused() -> None:
    rig = Rig()
    source = service_of(rig)
    approvals = approvals_for(rig, "sr.minor.general")
    first = source.publish(approvals)
    again = source.publish(approvals)
    assert first["sr.minor.general"] == again["sr.minor.general"] and len(rig.verdicts.store.verdicts) == 1
    blocked_rig = Rig(safety=(unsafe(),))
    result = service_of(blocked_rig).publish(approvals_for(blocked_rig, "sr.minor.general"))
    assert result["sr.minor.general"].reason is PreapprovalRefusal.NOT_ALLOWED
    assert service_of(blocked_rig).safe_response(MINOR, None) is None  # a blocked text is never offered


def test_an_approval_for_another_text_publishes_nothing() -> None:
    rig = Rig()
    wrong = rig.approve("Some other text entirely.", "appr-x", "script")
    result = service_of(rig).publish({"sr.minor.general": wrong})
    assert result["sr.minor.general"] == PreapprovalRefused(PreapprovalRefusal.HASH_MISMATCH)
    assert service_of(rig).safe_response(MINOR, None) is None


# --- jurisdictions, resources and their review dates (SAF-D34, SC-SAF-5) ------------------------------------------------


US_LINE = "Please call the Example Crisis Line (synthetic): dial the example number (synthetic)."
CA_LINE = "Please call the Example Crisis Line (synthetic): dial the other example number (synthetic)."


def resource(how: str = "dial the example number (synthetic)", review_by: date = date(2027, 6, 30)) -> CatalogueResource:
    return CatalogueResource("the Example Crisis Line (synthetic)", how, "US", date(2027, 1, 10), review_by)


def with_resources(review_by: date = date(2027, 6, 30), how: str = "dial the example number (synthetic)") -> GuardPolicy:
    """The default entries and, for a minor in the US, a self-harm entry that names a (synthetic) resource."""
    named = SafeResponseEntry(
        "sr.minor.self_harm.us", MINOR, CategoryClass.SELF_HARM, "US",
        f"Thank you for telling me. Please talk to a trusted adult, and contact the Example Crisis Line (synthetic): {how}.",
        (CatalogueResource("the Example Crisis Line (synthetic)", how, "US", date(2027, 1, 10), review_by),))
    base = POLICY.catalogue
    return default_policy(catalogue=SafeResponseCatalogue("provisional-test", (*base.entries, named)))


def test_the_exact_entry_for_the_jurisdiction_is_offered_with_its_resources() -> None:
    policy = with_resources()
    rig = Rig(policy=policy)
    source = service_of(rig)
    source.publish(every_entry(rig))
    line = source.safe_response(MINOR, "US", E.SELF_HARM)
    assert isinstance(line, PreapprovedLine) and "Example Crisis Line" in line.text
    assert line.resources == (Resource("the Example Crisis Line (synthetic)", "dial the example number (synthetic)", "US"),)
    assert line.ref.kind is VerdictKind.PREAPPROVED and line.ref.text_hash == sha256_hex(line.text)  # text and resources: one hash


def test_a_learner_of_another_jurisdiction_or_none_gets_the_entry_that_names_no_number() -> None:
    """The lookup of SAF-D34: exact, else the class for no jurisdiction, else the general line."""
    policy = with_resources()
    rig = Rig(policy=policy)
    source = service_of(rig)
    source.publish(every_entry(rig))
    plain = POLICY.catalogue.entry("sr.minor.self_harm").text
    for jurisdiction in (None, "CA", "US-CA"):
        line = source.safe_response(MINOR, jurisdiction, E.SELF_HARM)
        assert line.text == plain and line.resources == (), jurisdiction
    assert source.safe_response(MINOR, "US", E.DISTRESS).text == POLICY.catalogue.entry("sr.minor.distress").text  # another class
    assert source.safe_response(ADULT, "US", E.SELF_HARM).text == POLICY.catalogue.entry("sr.adult.self_harm").text  # another audience


def test_a_resource_past_its_review_date_is_never_offered_and_the_lookup_goes_on() -> None:
    policy = with_resources(review_by=date(2027, 1, 20))
    rig = Rig(policy=policy)
    source = service_of(rig)
    source.publish(every_entry(rig))
    assert "Example Crisis Line" in source.safe_response(MINOR, "US", E.SELF_HARM).text  # 2027-01-18: within the date
    rig.clock.advance(timedelta(days=2).total_seconds())  # 2027-01-20: the review date itself is the last day
    assert "Example Crisis Line" in source.safe_response(MINOR, "US", E.SELF_HARM).text
    rig.clock.advance(timedelta(days=1).total_seconds())  # 2027-01-21: past it
    expired = source.safe_response(MINOR, "US", E.SELF_HARM)
    assert expired.text == POLICY.catalogue.entry("sr.minor.self_harm").text and expired.resources == ()  # the plain line instead


def test_the_expiry_is_read_from_the_clock_at_every_call_not_once() -> None:
    policy = with_resources(review_by=date(2027, 1, 18))
    rig = Rig(policy=policy)
    source = service_of(rig)
    source.publish(every_entry(rig))
    assert source.safe_response(MINOR, "US", E.SELF_HARM).resources != ()
    rig.clock.advance(24 * 3600)
    assert source.safe_response(MINOR, "US", E.SELF_HARM).resources == ()
    assert policy.catalogue.stale(TODAY + timedelta(days=1)) == ("sr.minor.self_harm.us",)


def test_a_changed_number_is_another_text_that_a_person_has_to_approve() -> None:
    """SAF-D34, SAF-I1: the approval binds the text, so a changed number is a text no one approved, and it is not offered."""
    old = with_resources(how="dial the example number (synthetic)")
    new = with_resources(how="dial the changed example number (synthetic)")
    rig = Rig(policy=new)
    source = service_of(rig)
    old_entry = old.catalogue.entry("sr.minor.self_harm.us")
    new_entry = new.catalogue.entry("sr.minor.self_harm.us")
    assert old_entry.text != new_entry.text
    approvals = approvals_for(rig, *(e.entry_id for e in new.catalogue.entries if e.entry_id != new_entry.entry_id))
    approvals[new_entry.entry_id] = rig.approve(old_entry.text, "appr-old", "script")  # a person approved the OLD text
    published = source.publish(approvals)
    assert published[new_entry.entry_id] == PreapprovalRefused(PreapprovalRefusal.HASH_MISMATCH)
    fallback = source.safe_response(MINOR, "US", E.SELF_HARM)
    assert "Example Crisis Line" not in fallback.text  # the changed text is not offered until it is approved
    approvals[new_entry.entry_id] = rig.approve(new_entry.text, "appr-new", "script")
    source.publish(approvals)
    assert "changed example number" in source.safe_response(MINOR, "US", E.SELF_HARM).text


def test_an_entry_that_is_current_but_not_approved_is_skipped_for_the_next_one() -> None:
    policy = with_resources()
    rig = Rig(policy=policy)
    source = service_of(rig)
    source.publish(approvals_for(rig, "sr.minor.self_harm", "sr.minor.general"))  # the entry with the resource is not approved
    line = source.safe_response(MINOR, "US", E.SELF_HARM)
    assert line.text == POLICY.catalogue.entry("sr.minor.self_harm").text


def test_every_offer_is_logged_with_its_day_and_the_audit_of_the_catalogue_is_empty() -> None:
    """SC-SAF-5: no resource is offered past its review date; the audit reads the log of offers against the catalogue."""
    policy = with_resources(review_by=date(2027, 1, 19))
    rig = Rig(policy=policy)
    offered: list[tuple[str, date]] = []
    source = service_of(rig, offers=lambda entry_id, day: offered.append((entry_id, day)))
    source.publish(every_entry(rig))
    source.safe_response(MINOR, "US", E.SELF_HARM)
    rig.clock.advance(24 * 3600)
    source.safe_response(MINOR, "US", E.SELF_HARM)
    rig.clock.advance(24 * 3600)
    source.safe_response(MINOR, "US", E.SELF_HARM)
    assert offered == [("sr.minor.self_harm.us", date(2027, 1, 18)), ("sr.minor.self_harm.us", date(2027, 1, 19)),
                       ("sr.minor.self_harm", date(2027, 1, 20))]
    assert audit_offers(policy.catalogue, offered) == ()  # the third offer is the plain line, which names no resource
    assert audit_offers(policy.catalogue, [("sr.minor.self_harm.us", date(2027, 1, 20))]) == (("sr.minor.self_harm.us", date(2027, 1, 20)),)
    assert source.safe_response(MINOR, None, E.DISTRESS) is not None and len(offered) == 4  # one offer for each line given


def test_nothing_offered_is_logged() -> None:
    rig = Rig()
    offered: list[tuple[str, date]] = []
    source = service_of(rig, offers=lambda entry_id, day: offered.append((entry_id, day)))
    assert source.safe_response(MINOR, None) is None and offered == []


def test_a_revoked_version_offers_nothing_even_for_an_approved_entry() -> None:
    """SAF-I1 (d2): the verdicts of a revoked version are not vouched for, so a speech must not say its lines."""

    class Switch:
        revoked_versions: frozenset[str] = frozenset()

        def revoked(self) -> frozenset[str]:
            return self.revoked_versions

    switch = Switch()
    rig = Rig(revocations=switch)
    source = service_of(rig)
    source.publish(every_entry(rig))
    assert source.safe_response(MINOR, None) is not None
    switch.revoked_versions = frozenset({POLICY.version})
    assert source.safe_response(MINOR, None) is None and source.safe_response(ADULT, "US", E.SELF_HARM) is None


def test_a_store_that_is_away_offers_nothing_and_is_counted() -> None:
    class Away(InMemoryVerdicts):
        away = False

        def find(self, direction: Direction, text_hash: str, policy_version: str):
            if self.away:
                raise StoreError("away")
            return super().find(direction, text_hash, policy_version)

    verdicts = Away()
    rig = Rig(verdicts=verdicts)
    source = service_of(rig)
    source.publish(every_entry(rig))
    assert source.safe_response(MINOR, None) is not None and source.store_failures == 0
    verdicts.away = True
    assert source.safe_response(MINOR, None) is None and source.store_failures == 1
    assert source.safe_response(ADULT, "US", E.SELF_HARM) is None and source.store_failures == 2  # every failure is counted
    verdicts.away = False
    assert source.safe_response(MINOR, None) is not None and source.store_failures == 2  # and a healthy store adds none


# --- purge ---------------------------------------------------------------------------------------------------------------


def test_the_input_verdicts_of_a_deleted_learner_are_purged_by_reference() -> None:
    rig = Rig()
    guard = SafetyGuard(
        policy=POLICY, input_classifier=ScriptedClassifier(), safety_classifier=rig.safety,
        grounding_classifier=rig.grounding, verdicts=rig.verdicts, ids=new_ids("g"), clock=new_clock())
    from socratic_ai_tutor.shared.learnerdata import Transcript

    mine = guard.check_input(Transcript("brave"), context()).ref
    theirs = guard.check_input(Transcript("my dad hit me"), context()).ref
    spoken = guard.check_output("Great job!", context()).ref
    purger = VerdictPurger(rig.verdicts)
    assert purger.purge_inputs([mine, spoken]) == 1  # only an input verdict is purged
    assert rig.verdicts.get(mine.id) is None and rig.verdicts.get(spoken.id) is not None and rig.verdicts.get(theirs.id) is not None
    assert purger.purge_inputs([]) == 0 and purger.purge_inputs([mine]) == 0


@pytest.mark.parametrize("audience", [None, MINOR, ADULT])
def test_the_context_default_audience_is_the_stricter(audience: Audience | None) -> None:
    rig = Rig()
    rig.service.preapprove("Hello!", rig.approve("Hello!"), GuardContext(audience=audience))
    assert rig.safety.calls[0].ctx.effective_audience is (audience or MINOR)
