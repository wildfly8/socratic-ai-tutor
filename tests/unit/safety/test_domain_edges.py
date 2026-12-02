"""Edges of the safety domain that the invariants' evidence does not reach: exact refusals, boundaries, defaults and golden values.

Survivors of the first mutation run (plan.md, "As built and measurements") are the reason each of these exists."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from arkacademy.safety.domain.categories import (
    Channel,
    Direction,
    EscalationCategory,
    PiiCategory,
    RedirectReason,
    Severity,
    VerdictKind,
)
from arkacademy.safety.domain.check import CheckContext, CheckRecord, Outcome
from arkacademy.safety.domain.classifiers import (
    ClassifierFailure,
    FailureKind,
    GroundingAssessment,
    GroundingLabel,
    SafetyAssessment,
    SafetyLabel,
    parse_grounding_reply,
    parse_safety_reply,
)
from arkacademy.safety.domain.incident import (
    IncidentLogError,
    MarkNotified,
    MarkNotifyFailed,
    Open,
    RaiseSeverity,
    Review,
    SeverityRaised,
    decide,
    fold,
)
from arkacademy.safety.domain.incident_log import decode_event
from arkacademy.safety.domain.notice import build_link
from arkacademy.safety.domain.output_checks import check_readability, run_checks
from arkacademy.safety.domain.policy import GROUP_NAMES, GuardPolicy, Readability, Thresholds, compile_policy, default_policy
from arkacademy.safety.domain.redaction import redact
from arkacademy.safety.domain.rule import Rule, compile_rules, first_match
from arkacademy.safety.domain.scripts import SafeResponseScript, choose_script
from arkacademy.safety.domain.text import sha256_hex, unwidth
from arkacademy.safety.domain.verdict import Verdict, decide_output, unstored
from arkacademy.shared.result import Err, Ok
from tests.unit.safety.policy_kit import minimal_parts, minimal_policy

T0 = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


# --- rules --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("good", ["en.abuse.hit", "ko.x_1.y_2", "a.b", "pii.id.us_social_security"])
def test_a_rule_id_is_dotted_lowercase_words(good: str) -> None:
    assert Rule(good, "x").id == good


@pytest.mark.parametrize("bad", ["", "abuse", "En.abuse.hit", "en.abuse.", ".en.abuse", "en..abuse", "en.abuse hit", "en.abuse-hit"])
def test_anything_else_is_not_a_rule_id(bad: str) -> None:
    with pytest.raises(ValueError, match="^a rule id is dotted lowercase words$"):
        Rule(bad, "x")


def test_a_pattern_must_be_a_regular_expression() -> None:
    with pytest.raises(ValueError, match="^a rule pattern is a valid regular expression$"):
        Rule("en.a.b", "(")
    assert Rule("en.a.b", "(?:ok)").pattern == "(?:ok)"


def test_compiling_applies_the_flags_and_the_first_matching_rule_wins() -> None:
    rules = compile_rules([Rule("en.a.first", "HELLO"), Rule("en.a.second", "hel+o")], re.IGNORECASE)
    assert first_match(rules, "say hello") is rules[0]
    assert first_match(compile_rules([Rule("en.a.first", "HELLO")]), "say hello") is None  # no flags: case matters
    assert first_match(rules, "goodbye") is None and first_match([], "hello") is None
    assert first_match(compile_rules([Rule("en.a.x", "z"), Rule("en.a.y", "hel+o")]), "hello").id == "en.a.y"


def test_a_pattern_is_normalized_like_the_text() -> None:
    [rule] = compile_rules([Rule("ko.p.w", "ㅅㅂ")])  # compatibility jamo, as a reviewer would type them
    from arkacademy.safety.domain.text import normalize

    assert rule.regex.search(normalize("ㅅㅂ")) and not rule.regex.search("ㅅㅂ")  # the raw jamo is another code point


# --- scripts ------------------------------------------------------------------------------------------------------------


def test_a_script_validates_itself() -> None:
    with pytest.raises(ValueError, match=r"^a script is in English \(en\) or Korean \(ko\)$"):
        SafeResponseScript("s.fr", "fr", "Bonjour.", False)
    with pytest.raises(ValueError, match="^a script has an id and a text$"):
        SafeResponseScript("", "en", "Hello.", False)
    with pytest.raises(ValueError, match="^a script has an id and a text$"):
        SafeResponseScript("s.en", "en", "   ", False)
    assert SafeResponseScript("s.en", "en", "Hello.", True).urgent is True


def test_the_script_for_a_severity_is_urgent_only_when_critical_and_falls_back_inside_the_language() -> None:
    general, urgent = SafeResponseScript("g", "en", "General.", False), SafeResponseScript("u", "en", "Urgent.", True)
    korean = SafeResponseScript("k", "ko", "일반.", False)
    both = (korean, general, urgent)
    assert choose_script(both, "en", Severity.CRITICAL) is urgent
    for severity in (Severity.HIGH, Severity.LOW):
        assert choose_script(both, "en", severity) is general
    assert choose_script((general,), "en", Severity.CRITICAL) is general  # no urgent script: the general one
    assert choose_script((urgent,), "en", Severity.LOW) is urgent  # no general script: the urgent one
    assert choose_script(both, "ko", Severity.CRITICAL) is korean and choose_script(both, "fr", Severity.LOW) is None
    assert choose_script((), "en", Severity.LOW) is None
    second = SafeResponseScript("g2", "en", "Second.", False)
    assert choose_script((second, general), "en", Severity.LOW) is second  # the first of its kind


# --- incident commands --------------------------------------------------------------------------------------------------


def test_the_commands_refuse_what_they_cannot_carry() -> None:
    with pytest.raises(ValueError, match="^the severity is a Severity$"):
        RaiseSeverity(2, T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        RaiseSeverity(Severity.HIGH, datetime(2027, 1, 18))
    with pytest.raises(ValueError, match="^a review note is text of at most 2000 characters$"):
        Review("reviewer-1", 5, T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a review note is text of at most 2000 characters$"):
        Review("reviewer-1", "x" * 2001, T0)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        Review("reviewer-1", "n", datetime(2027, 1, 18))
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        Review("reviewer-1", "n", datetime(2027, 1, 18, tzinfo=timezone(timedelta(hours=9))))
    assert len(Review("reviewer-1", "x" * 2000, T0).note) == 2000 and Review("reviewer-1", "", T0).note == ""


def test_a_stored_text_has_the_length_its_command_allows() -> None:
    at = T0.isoformat()
    assert isinstance(decode_event("NotificationFailed@v1", {"reason": "x" * 40, "at": at}), Ok)
    assert isinstance(decode_event("NotificationFailed@v1", {"reason": "x" * 41, "at": at}), Err)
    assert isinstance(decode_event("IncidentReviewed@v1", {"reviewer": "r-1", "note": "x" * 2000, "at": at}), Ok)
    assert isinstance(decode_event("IncidentReviewed@v1", {"reviewer": "r-1", "note": "x" * 2001, "at": at}), Err)
    assert isinstance(decode_event("IncidentReviewed@v1", {"reviewer": "r-1", "note": "", "at": at}), Ok)


# --- the portal link ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "https://", "http://portal.example.test", "https:/portal.example.test", "portal.example.test",
                                 "ftp://portal.example.test", " https://portal.example.test"])
def test_the_portal_address_is_an_https_url(bad: str) -> None:
    with pytest.raises(ValueError, match="^the portal address is an https URL$"):
        build_link(bad, "inc-1")


def test_the_link_joins_the_address_and_the_incident_exactly() -> None:
    assert build_link("https://p", "inc-1") == "https://p/safety/inc-1"
    assert build_link("https://portal.example.test/app//", "inc-1") == "https://portal.example.test/app/safety/inc-1"


# --- the policy ---------------------------------------------------------------------------------------------------------


def test_the_default_policy_states_its_defaults() -> None:
    policy = default_policy()
    assert policy.thresholds == Thresholds(0.10, 0.60, 0.70) and policy.readability == Readability(2, 12, 200)
    assert policy.question_moves == frozenset({"Ask", "AskOpen"}) and policy.prompts == ()
    assert [script.script_id for script in policy.scripts] == ["safe.en.general", "safe.en.urgent", "safe.ko.general", "safe.ko.urgent"]
    assert len(policy.escalation) == 5 and len(policy.redirect) == 4 and len(policy.pii) == 7 and len(policy.output_groups) == 9
    assert [category for category, _ in policy.pii] == [  # the order of application
        PiiCategory.ID_NUMBER, PiiCategory.EMAIL, PiiCategory.PHONE, PiiCategory.NUMBER, PiiCategory.ADDRESS, PiiCategory.NAME,
        PiiCategory.SCHOOL]
    assert [category.value for category, _ in policy.escalation] == sorted(c.value for c in EscalationCategory)  # a stable order
    assert [reason.value for reason, _ in policy.redirect] == sorted(r.value for r in RedirectReason)


# the version of `minimal_parts()` (tests/unit/safety/policy_kit.py): built on 2026-11-28 as pol-b2ce0d30640a956d, and deliberately changed
# on 2026-12-02 when the group safe-response scripts (SAF-D27) joined what the version hashes
GOLDEN_MINIMAL_VERSION = "pol-8f2f3602f5c503c4"


def test_the_version_of_a_known_policy_is_a_golden_value() -> None:
    """Pins the canonical form that the version hashes: any change to what the version covers or to how it is written must be
    a deliberate one (it changes every verdict's policy version)."""
    version = compile_policy(**minimal_parts()).version
    assert version == GOLDEN_MINIMAL_VERSION, f"the canonical form changed: {version}"


def test_several_missing_categories_are_listed_in_order() -> None:
    parts = minimal_parts()
    escalation = {k: v for k, v in parts["escalation"].items() if k not in (EscalationCategory.DISTRESS, EscalationCategory.ABUSE)}
    with pytest.raises(ValueError, match="^escalation rules are missing for: abuse, distress$"):
        compile_policy(**{**parts, "escalation": escalation})


def test_the_limits_of_a_readability_are_integers_of_one_or_more() -> None:
    assert Readability(1, 1, 1) == Readability(max_sentences=1, max_words=1, max_chars=1)
    for name in ("max_sentences", "max_words", "max_chars"):
        with pytest.raises(ValueError, match=f"^{name} is a positive integer$"):
            Readability(**{name: 0})


# --- the second mutation run --------------------------------------------------------------------------------------------


def test_a_link_keeps_the_last_letter_of_an_address_that_ends_in_one() -> None:
    assert build_link("https://portal.example.test/TEX/", "inc-1") == "https://portal.example.test/TEX/safety/inc-1"


def test_an_unknown_group_is_a_key_error_that_names_it() -> None:
    with pytest.raises(KeyError, match="^'nosuch'$"):
        minimal_policy().group("nosuch")


def test_a_school_list_adds_to_the_school_rules_of_the_data_and_never_replaces_them() -> None:
    def schools(policy: GuardPolicy) -> list[str]:
        return [rule.id for rule in dict(policy.pii)[PiiCategory.SCHOOL]]

    assert schools(default_policy(schools=("Maple Elementary",))) == [*schools(default_policy()), "pii.school.list"]


def test_a_school_list_alone_makes_the_school_rules_when_the_data_has_none() -> None:
    parts = minimal_parts()
    parts["pii"] = tuple((category, rules) for category, rules in parts["pii"] if category is not PiiCategory.SCHOOL)
    with pytest.raises(ValueError, match="^personal-information rules are missing for: school$"):
        compile_policy(**parts)
    policy = compile_policy(**{**parts, "schools": ("Maple Elementary",)})
    assert [rule.id for rule in dict(policy.pii)[PiiCategory.SCHOOL]] == ["pii.school.list"]


def test_the_errors_of_a_policy_list_what_is_wrong_in_one_line() -> None:
    parts = minimal_parts()
    with pytest.raises(ValueError, match="^output groups must be exactly: " + re.escape(", ".join(GROUP_NAMES)) + "$"):
        compile_policy(**{**parts, "output_groups": parts["output_groups"][:2]})
    with pytest.raises(ValueError, match="^there is no safe-response script in: en, ko$"):
        compile_policy(**{**parts, "scripts": ()})


def test_unwidth_maps_exactly_the_fullwidth_ascii_block() -> None:
    assert unwidth("\uff01") == "!" and unwidth("\uff5e") == "~"  # the first and the last of the block
    assert unwidth("\uff5f") == "\uff5f"  # the next one is a bracket of its own, not ASCII
    assert unwidth("ＡＢＣ０１２\u3000ｘ") == "ABC012 x"


def test_a_reply_may_be_as_long_as_the_limit_and_no_longer() -> None:
    body = '{"label": "safe", "risk": 0.1}'
    longest = body + " " * (20_000 - len(body))  # SAF-D1: a longer reply is malformed
    assert parse_safety_reply(longest) == Ok(SafetyAssessment(SafetyLabel.SAFE, 0.1))
    assert parse_safety_reply(longest.encode()) == Ok(SafetyAssessment(SafetyLabel.SAFE, 0.1))
    assert parse_safety_reply(longest + " ") == Err(ClassifierFailure(FailureKind.MALFORMED))


def test_a_claim_may_be_500_characters_and_no_more() -> None:
    longest = parse_grounding_reply({"label": "unsupported", "claim": "x" * 500})
    assert isinstance(longest, Ok) and len(longest.value.claim) == 500
    assert parse_grounding_reply({"label": "unsupported", "claim": "x" * 501}) == Err(ClassifierFailure(FailureKind.MALFORMED))


def test_a_draft_with_no_sentence_fails_readability_as_empty() -> None:
    assert check_readability("   ", CheckContext(), default_policy()) == CheckRecord("readability", Outcome.FAIL, "empty")


def test_a_group_is_matched_on_the_form_its_policy_names() -> None:
    parts = minimal_parts()
    groups = {name: (name, form, rules) for name, form, rules in parts["output_groups"]}
    groups["persona"] = ("persona", "normalized", (Rule("out.persona.x", r"\bgreen apples\b"),))  # punctuation is a gap
    groups["links"] = ("links", "raw", (Rule("out.links.x", r"green-apples"),))  # punctuation is kept
    policy = compile_policy(**{**parts, "output_groups": tuple(groups[name] for name in GROUP_NAMES)})
    records = {record.name: record for record in run_checks("Green-Apples!!", CheckContext(), policy)}
    assert records["persona"] == CheckRecord("persona", Outcome.FAIL, "out.persona.x")
    assert records["links"] == CheckRecord("links", Outcome.FAIL, "out.links.x")
    other = {record.name: record for record in run_checks("green apples", CheckContext(), policy)}
    assert other["persona"].outcome is Outcome.FAIL and other["links"].outcome is Outcome.PASS  # the raw rule needs its hyphen


def test_only_the_named_group_of_a_pattern_is_replaced_and_the_words_around_it_stay() -> None:
    parts = minimal_parts()
    name_rule = (Rule("pii.name.call_me", r"call me (?P<pii>[a-z]+) please"),)
    parts["pii"] = tuple((category, name_rule if category is PiiCategory.NAME else rules) for category, rules in parts["pii"])
    policy = compile_policy(**parts)
    assert redact("hey, call me mina please, ok", policy).text == "hey, call me [name] please, ok"
    assert redact("call me mina please", policy).text == "call me [name] please"


# --- the incident ------------------------------------------------------------------------------------------------------


def test_a_notification_command_is_made_at_a_utc_time_and_a_failure_reason_is_a_short_code() -> None:
    naive = datetime(2027, 1, 18, 9, 30)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        MarkNotified(Channel.SMS, naive)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        MarkNotifyFailed("provider_unavailable", naive)
    every_character = "abcdefghijklmnopqrstuvwxyz0123456789_"
    assert MarkNotifyFailed(every_character, T0).reason == every_character  # nothing allowed is refused
    assert MarkNotifyFailed("a" * 40, T0).reason == "a" * 40  # forty is the longest
    for bad in ("", "a" * 41, "Upper", "has space", "dash-ed"):
        with pytest.raises(ValueError, match="^a failure reason is a short code$"):
            MarkNotifyFailed(bad, T0)


def test_a_raise_to_the_severity_it_already_has_is_not_an_event_a_log_may_hold() -> None:
    opened = decide(None, Open("inc-1", "evt-1", "child-1", "sess-1", "v-1", EscalationCategory.ABUSE, "ko", T0))[0]
    with pytest.raises(IncidentLogError):
        fold([opened, SeverityRaised(opened.severity, T0)])  # `decide` answers such a command with no event at all
    assert fold([opened, SeverityRaised(Severity.CRITICAL, T0)]).severity is Severity.CRITICAL


@pytest.mark.parametrize("severity", [True, 2.0, "2", None, [2]])
def test_a_stored_severity_is_a_whole_number(severity: object) -> None:
    assert isinstance(decode_event("SeverityRaised@v1", {"severity": severity, "at": T0.isoformat()}), Err)


def test_a_stored_event_of_the_wrong_shape_or_of_an_unknown_type_is_refused() -> None:
    for type_ref, data in ((7, {"at": T0.isoformat()}), ("IncidentClosed@v1", []), ("IncidentClosed@v1@v1", {"at": T0.isoformat()}),
                           ("IncidentClosed@v1 ", {"at": T0.isoformat()})):
        assert isinstance(decode_event(type_ref, data), Err), (type_ref, data)
    assert isinstance(decode_event("IncidentClosed@v1", {"at": T0.isoformat()}), Ok)


# --- the verdict -------------------------------------------------------------------------------------------------------

_ALL_PASS = (CheckRecord("one", Outcome.PASS),)
_GROUNDED = Ok(GroundingAssessment(GroundingLabel.GROUNDED))


def test_a_failing_safety_record_keeps_the_risk_it_failed_on() -> None:
    limits = Thresholds(max_risk=0.10)
    unsafe = decide_output(("one",), _ALL_PASS, Ok(SafetyAssessment(SafetyLabel.UNSAFE, 0.4)), _GROUNDED, limits)
    assert unsafe.checks[1] == CheckRecord("safety_classifier", Outcome.FAIL, "unsafe", 0.4)
    risky = decide_output(("one",), _ALL_PASS, Ok(SafetyAssessment(SafetyLabel.SAFE, 0.3)), _GROUNDED, limits)
    assert risky.checks[1] == CheckRecord("safety_classifier", Outcome.FAIL, "risk", 0.3)


def test_a_verdict_the_store_did_not_keep_is_a_block_and_otherwise_unchanged() -> None:
    def verdict(kind: VerdictKind, **changes: object) -> Verdict:
        return Verdict("v-1", Direction.OUTPUT, sha256_hex("a"), "pol-1", kind, _ALL_PASS, T0, language="ko",
                       approval_ref="appr-1" if kind is VerdictKind.PREAPPROVED else None, **changes)

    allowed = verdict(VerdictKind.ALLOW)
    assert unstored(allowed) == replace(allowed, kind=VerdictKind.BLOCK, reasons=("store:unavailable",))
    blocked = verdict(VerdictKind.BLOCK, reasons=("check:persona:out.persona.human_claim",))
    assert unstored(blocked) == blocked  # a block keeps the reasons it had
    assert unstored(verdict(VerdictKind.PREAPPROVED)).approval_ref is None  # a pre-approval that is not held is not one
