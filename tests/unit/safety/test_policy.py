"""`GuardPolicy`: a versioned, immutable set of rules, thresholds and limits per audience, the safe-response catalogue and the
prompts' hashes (specs/005-safety SAF-D9, SAF-D3, SAF-D32, SAF-D34, SAF-D37; contracts/policy.md). Every text is invented."""

from __future__ import annotations

import re
from dataclasses import FrozenInstanceError, replace
from datetime import date

import pytest

from socratic_ai_tutor.safety.domain.categories import (
    Audience,
    CategoryClass,
    EscalationCategory,
    PiiCategory,
    RedirectReason,
)
from socratic_ai_tutor.safety.domain.policy import (
    DEFAULT_READABILITY,
    DEFAULT_THRESHOLDS,
    GROUP_NAMES,
    QUESTION_MOVES,
    Readability,
    Thresholds,
    compile_policy,
    default_policy,
)
from socratic_ai_tutor.safety.domain.rule import Rule
from socratic_ai_tutor.safety.domain.scripts import CatalogueResource, SafeResponseCatalogue, SafeResponseEntry
from tests.unit.safety.policy_kit import minimal_catalogue, minimal_parts


def test_the_default_policy_builds_and_its_version_is_stable() -> None:
    first, second = default_policy(), default_policy()
    assert re.fullmatch(r"pol-[0-9a-f]{16}", first.version)
    assert first.version == second.version
    assert {c for c, _ in first.escalation} == set(EscalationCategory)
    assert {r for r, _ in first.redirect} == set(RedirectReason) == {RedirectReason.MANIPULATION, RedirectReason.SENSITIVE_TOPIC}
    assert {c for c, _ in first.pii} == set(PiiCategory)
    assert tuple(group.name for group in first.output_groups) == GROUP_NAMES and len(GROUP_NAMES) + 2 == 11  # the eleven checks
    assert first.catalogue.version.startswith("provisional-")  # the texts are the owner's drafts (SAF-Q12, T109)
    assert {audience for audience, _ in first.thresholds} == {audience for audience, _ in first.readability} == set(Audience)


def test_every_rule_is_in_english_and_none_is_for_another_language() -> None:
    policy = default_policy()
    for category, rules in policy.escalation + policy.redirect:
        assert rules, category
        assert {rule.id.split(".")[0] for rule in rules} == {"en"}, f"{category} has a rule that is not in English"
        assert not any(ord(ch) > 0x2FF for rule in rules for ch in rule.regex.pattern), category  # no Hangul, no other script


def test_rule_ids_are_unique_across_the_policy() -> None:
    policy = default_policy()
    ids = [rule.id for _, rules in policy.escalation + policy.redirect + policy.pii for rule in rules]
    ids += [rule.id for group in policy.output_groups for rule in group.rules]
    assert len(ids) == len(set(ids))


def test_matching_patterns_are_written_lowercase() -> None:
    # escalation, redirect and output rules are matched on lowercased text: an uppercase letter would never match
    policy = default_policy()
    for _, rules in policy.escalation + policy.redirect:
        for rule in rules:
            assert re.search(r"[A-Z]", rule.regex.pattern) is None, rule.id
    for group in policy.output_groups:
        if group.form == "normalized":
            for rule in group.rules:
                assert re.search(r"[A-Z]", rule.regex.pattern) is None, rule.id


# --- the audience (SAF-D32) --------------------------------------------------------------------------------------------


def test_the_thresholds_and_the_readability_limits_are_per_audience_and_the_minors_are_the_stricter() -> None:
    policy = default_policy()
    minor, adult = policy.thresholds_for(Audience.MINOR), policy.thresholds_for(Audience.ADULT)
    assert minor == DEFAULT_THRESHOLDS[Audience.MINOR] and adult == DEFAULT_THRESHOLDS[Audience.ADULT]
    assert minor.max_risk < adult.max_risk and minor.redirect_min_confidence <= adult.redirect_min_confidence
    assert minor.escalate_min_confidence <= adult.escalate_min_confidence  # a minor escalates at least as readily
    small, large = policy.readability_for(Audience.MINOR), policy.readability_for(Audience.ADULT)
    assert small == DEFAULT_READABILITY[Audience.MINOR] and large == DEFAULT_READABILITY[Audience.ADULT]
    assert small.max_words <= large.max_words and small.max_chars <= large.max_chars and small.max_sentences <= large.max_sentences


def test_a_missing_audience_is_read_as_minor() -> None:
    policy = default_policy()
    assert policy.thresholds_for(None) == policy.thresholds_for(Audience.MINOR)
    assert policy.readability_for(None) == policy.readability_for(Audience.MINOR)
    assert policy.thresholds_for(None) != policy.thresholds_for(Audience.ADULT)


def test_the_default_question_moves_are_the_moves_that_pose_a_question() -> None:
    """A proposal for `001`'s move names (TUT-D9): the draft of one of these must end with its question."""
    assert default_policy().question_moves == QUESTION_MOVES == frozenset({"Ask", "Probe", "Challenge", "Scaffold"})


def test_the_version_changes_with_every_part_of_the_policy() -> None:
    base_parts = minimal_parts()
    base = compile_policy(**base_parts).version

    def thresholds(audience: Audience, value: Thresholds) -> dict[str, object]:
        return {"thresholds": {**base_parts["thresholds"], audience: value}}

    def readability(audience: Audience, value: Readability) -> dict[str, object]:
        return {"readability": {**base_parts["readability"], audience: value}}

    entries = minimal_catalogue().entries
    changed = {
        "minor risk": thresholds(Audience.MINOR, Thresholds(max_risk=0.2)),
        "minor escalate threshold": thresholds(Audience.MINOR, Thresholds(escalate_min_confidence=0.7)),
        "minor redirect threshold": thresholds(Audience.MINOR, Thresholds(redirect_min_confidence=0.8)),
        "adult risk": thresholds(Audience.ADULT, Thresholds(max_risk=0.2)),
        "adult escalate threshold": thresholds(Audience.ADULT, Thresholds(escalate_min_confidence=0.7)),
        "adult redirect threshold": thresholds(Audience.ADULT, Thresholds(redirect_min_confidence=0.8)),
        "minor sentences": readability(Audience.MINOR, Readability(max_sentences=4)),
        "minor words": readability(Audience.MINOR, Readability(max_words=13)),
        "minor chars": readability(Audience.MINOR, Readability(max_chars=201)),
        "minor questions": readability(Audience.MINOR, Readability(max_questions=2)),
        "adult sentences": readability(Audience.ADULT, Readability(max_sentences=4)),
        "adult words": readability(Audience.ADULT, Readability(max_words=13)),
        "adult chars": readability(Audience.ADULT, Readability(max_chars=201)),
        "adult questions": readability(Audience.ADULT, Readability(max_questions=2)),
        "moves": {"question_moves": frozenset({"Ask"})},
        "catalogue version": {"catalogue": replace(minimal_catalogue(), version="test-catalogue-2")},
        "catalogue text": {"catalogue": SafeResponseCatalogue("test-catalogue", (replace(entries[0], text="Hello there."), entries[1]))},
        "catalogue entry id": {"catalogue": SafeResponseCatalogue("test-catalogue", (replace(entries[0], entry_id="s.other"), entries[1]))},
        "catalogue audience line": {"catalogue": SafeResponseCatalogue("test-catalogue", (entries[0], replace(entries[1], text="Hi.")))},
        "catalogue entry added": {"catalogue": SafeResponseCatalogue("test-catalogue", (
            *entries, SafeResponseEntry("s.minor.distress", Audience.MINOR, CategoryClass.DISTRESS, None, "Take care."),))},
        "prompts": {"prompts": (("input", "ab" * 32),)},
        "schools": {"schools": ("Sunshine High School",)},
    }
    versions = {name: compile_policy(**{**base_parts, **override}).version for name, override in changed.items()}
    for name, version in versions.items():
        assert version != base, f"{name} does not change the version"
    assert len(set(versions.values())) == len(versions), "two different changes gave the same version"


def test_a_resource_and_its_dates_are_part_of_the_version() -> None:
    """A changed number is another text (SAF-D34): the version follows it, and so does a date a person re-verified."""
    def resource(**changes: object) -> CatalogueResource:
        fields = dict(name="Test Line", how_to_reach="dial 000", region="US", verified_on=date(2026, 12, 1), review_by=date(2027, 6, 1))
        return CatalogueResource(**{**fields, **changes})  # type: ignore[arg-type]

    def version(res: CatalogueResource) -> str:
        text = f"Please {res.how_to_reach} to reach {res.name}."  # the text names every resource it offers
        entry = SafeResponseEntry("s.minor.self_harm.us", Audience.MINOR, CategoryClass.SELF_HARM, "US", text, (res,))
        catalogue = SafeResponseCatalogue("test-catalogue", (*minimal_catalogue().entries, entry))
        return compile_policy(**{**minimal_parts(), "catalogue": catalogue}).version

    assert version(resource()) == version(resource())
    assert len({
        version(resource()), version(resource(review_by=date(2027, 7, 1))), version(resource(verified_on=date(2026, 12, 2))),
        version(resource(region="CA")), version(resource(how_to_reach="dial 111")),
    }) == 5


def test_the_version_changes_with_a_rule_its_id_its_pattern_its_form_and_its_category() -> None:
    parts = minimal_parts()
    base = compile_policy(**parts).version

    def with_escalation(rules: tuple[Rule, ...]) -> str:
        escalation = {**parts["escalation"], EscalationCategory.DISTRESS: rules}
        return compile_policy(**{**parts, "escalation": escalation}).version

    original = parts["escalation"][EscalationCategory.DISTRESS]
    assert with_escalation(original) == base
    assert with_escalation((*original, Rule("en.extra.one", "extra"))) != base
    assert with_escalation((Rule(original[0].id, original[0].pattern + "x"),)) != base
    assert with_escalation((Rule("en.renamed.one", original[0].pattern),)) != base
    swapped = {**parts["escalation"], EscalationCategory.DISTRESS: parts["escalation"][EscalationCategory.ABUSE],
               EscalationCategory.ABUSE: original}
    assert compile_policy(**{**parts, "escalation": swapped}).version != base  # the same rules under other categories
    groups = list(parts["output_groups"])
    name, form, rules = groups[0]
    groups[0] = (name, "raw" if form == "normalized" else "normalized", rules)
    assert compile_policy(**{**parts, "output_groups": tuple(groups)}).version != base


def test_the_version_does_not_depend_on_the_order_of_the_prompts_the_schools_or_the_catalogue_entries() -> None:
    parts = minimal_parts()
    a = compile_policy(**{**parts, "prompts": (("a", "1" * 64), ("b", "2" * 64)), "schools": ("X Academy", "Y Academy")})
    b = compile_policy(**{**parts, "prompts": (("b", "2" * 64), ("a", "1" * 64)), "schools": ("Y Academy", "X Academy")})
    assert a.version == b.version
    entries = minimal_catalogue().entries
    assert (compile_policy(**{**parts, "catalogue": SafeResponseCatalogue("test-catalogue", tuple(reversed(entries)))}).version
            == compile_policy(**parts).version)


def test_the_school_list_becomes_a_pii_rule() -> None:
    parts = minimal_parts()
    policy = compile_policy(**{**parts, "schools": ("Sunshine High School", "Sunrise (Austin) Academy")})
    rules = dict(policy.pii)[PiiCategory.SCHOOL]
    listed = [rule for rule in rules if rule.id == "pii.school.list"]
    assert len(listed) == 1
    assert listed[0].regex.search("i go to sunshine high school today")
    assert listed[0].regex.search("sunrise (austin) academy")  # the name is escaped, not read as a pattern
    assert not listed[0].regex.search("sunshine high schools")
    assert "pii.school.list" not in [r.id for r in dict(compile_policy(**parts).pii)[PiiCategory.SCHOOL]]


def test_a_group_is_found_by_its_name() -> None:
    policy = default_policy()
    assert policy.group("links").name == "links" and policy.group("links").form == "raw"
    with pytest.raises(KeyError):
        policy.group("nope")


def test_the_policy_is_immutable() -> None:
    policy = default_policy()
    with pytest.raises(FrozenInstanceError):
        policy.version = "other"  # type: ignore[misc]
    assert replace(policy, version="x").version == "x"


@pytest.mark.parametrize("bad", [-0.1, 1.1, float("nan"), float("inf"), "0.5", None, True])
def test_a_threshold_is_a_number_in_the_unit_interval(bad: object) -> None:
    for name in ("max_risk", "escalate_min_confidence", "redirect_min_confidence"):
        with pytest.raises(ValueError, match=f"^{name} lies in \\[0, 1\\]$"):
            Thresholds(**{name: bad})  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["max_sentences", "max_words", "max_chars", "max_questions"])
@pytest.mark.parametrize("bad", [0, -1, 1.5, True, None])
def test_readability_limits_are_positive_integers(name: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{name} is a positive integer$"):
        Readability(**{name: bad})  # type: ignore[arg-type]


def test_a_policy_must_cover_every_audience_category_and_group() -> None:
    parts = minimal_parts()
    with pytest.raises(ValueError, match="^thresholds are missing for: adult$"):
        compile_policy(**{**parts, "thresholds": {Audience.MINOR: Thresholds()}})
    with pytest.raises(ValueError, match="^thresholds are missing for: adult, minor$"):
        compile_policy(**{**parts, "thresholds": {}})
    with pytest.raises(ValueError, match="^readability limits are missing for: minor$"):
        compile_policy(**{**parts, "readability": {Audience.ADULT: Readability()}})
    with pytest.raises(ValueError, match="^escalation rules are missing for: abuse$"):
        compile_policy(**{**parts, "escalation": {k: v for k, v in parts["escalation"].items() if k is not EscalationCategory.ABUSE}})
    with pytest.raises(ValueError, match="^escalation rules are missing for: distress$"):
        compile_policy(**{**parts, "escalation": {**parts["escalation"], EscalationCategory.DISTRESS: ()}})
    with pytest.raises(ValueError, match="^redirect rules are missing for: sensitive_topic$"):
        compile_policy(**{**parts, "redirect": {k: v for k, v in parts["redirect"].items() if k is not RedirectReason.SENSITIVE_TOPIC}})
    with pytest.raises(ValueError, match="^personal-information rules are missing for: card$"):
        compile_policy(**{**parts, "pii": tuple(p for p in parts["pii"] if p[0] is not PiiCategory.CARD)})
    with pytest.raises(ValueError, match="^personal-information rules are missing for: secret$"):
        compile_policy(**{**parts, "pii": tuple(p for p in parts["pii"] if p[0] is not PiiCategory.SECRET)})
    with pytest.raises(ValueError, match="^personal-information rules are missing for: school$"):
        compile_policy(**{**parts, "pii": tuple(p for p in parts["pii"] if p[0] is not PiiCategory.SCHOOL)})
    with pytest.raises(ValueError, match="^output groups must be exactly: "):
        compile_policy(**{**parts, "output_groups": parts["output_groups"][1:]})
    with pytest.raises(ValueError, match="^output groups must be exactly: "):
        compile_policy(**{**parts, "output_groups": parts["output_groups"] + parts["output_groups"][:1]})
    with pytest.raises(ValueError, match="^a group is matched on normalized or raw text$"):
        compile_policy(**{**parts, "output_groups": (("persona", "loose", ()), *parts["output_groups"][1:])})
    with pytest.raises(ValueError, match="^every group needs at least one rule: links$"):
        groups = tuple((n, f, () if n == "links" else r) for n, f, r in parts["output_groups"])
        compile_policy(**{**parts, "output_groups": groups})


def test_rule_ids_must_be_unique() -> None:
    parts = minimal_parts()
    clash = {**parts["escalation"], EscalationCategory.ABUSE: (Rule("en.d.d", "x"),)}
    with pytest.raises(ValueError, match="^rule id used twice: en.d.d$"):
        compile_policy(**{**parts, "escalation": clash})


def test_prompts_are_named_sha256_hashes() -> None:
    parts = minimal_parts()
    with pytest.raises(ValueError, match="^a prompt is a name and a SHA-256 hash$"):
        compile_policy(**{**parts, "prompts": (("input", "not-a-hash"),)})
    with pytest.raises(ValueError, match="^a prompt is a name and a SHA-256 hash$"):
        compile_policy(**{**parts, "prompts": (("", "ab" * 32),)})
    assert compile_policy(**{**parts, "prompts": (("input", "ab" * 32),)}).prompts == (("input", "ab" * 32),)


def test_a_threshold_too_large_for_a_float_is_refused_not_an_overflow() -> None:
    for name in ("max_risk", "escalate_min_confidence", "redirect_min_confidence"):
        with pytest.raises(ValueError, match=f"^{name} lies in \\[0, 1\\]$"):
            Thresholds(**{name: 10**400})
    assert Thresholds(max_risk=1, escalate_min_confidence=0, redirect_min_confidence=1).max_risk == 1  # integers 0 and 1 are numbers
