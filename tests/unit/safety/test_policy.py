"""`GuardPolicy`: a versioned, immutable set of rules, thresholds, prompts and scripts (specs/005-safety SAF-D9, SAF-D3)."""

from __future__ import annotations

import re
from dataclasses import FrozenInstanceError, replace

import pytest

from socratic_ai_tutor.safety.domain.categories import EscalationCategory, PiiCategory, RedirectReason
from socratic_ai_tutor.safety.domain.policy import (
    GROUP_NAMES,
    Readability,
    Thresholds,
    compile_policy,
    default_policy,
)
from socratic_ai_tutor.safety.domain.rule import Rule
from socratic_ai_tutor.safety.domain.scripts import SafeResponseScript
from tests.unit.safety.policy_kit import minimal_parts


def test_the_default_policy_builds_and_its_version_is_stable() -> None:
    first, second = default_policy(), default_policy()
    assert re.fullmatch(r"pol-[0-9a-f]{16}", first.version)
    assert first.version == second.version
    assert {c for c, _ in first.escalation} == set(EscalationCategory)
    assert {r for r, _ in first.redirect} == set(RedirectReason)
    assert {c for c, _ in first.pii} == set(PiiCategory)
    assert tuple(group.name for group in first.output_groups) == GROUP_NAMES
    assert {script.language for script in first.scripts} == {"en", "ko"}


def test_every_category_has_english_and_korean_rules() -> None:
    policy = default_policy()
    for _, rules in policy.escalation + policy.redirect:
        ids = [rule.id for rule in rules]
        assert any(i.startswith("en.") for i in ids) or any(i.startswith("ko.") for i in ids)
    for category, rules in policy.escalation:
        languages = {rule.id.split(".")[0] for rule in rules}
        assert languages == {"en", "ko"}, f"{category} lacks a language"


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
        for rule in group.rules:
            assert re.search(r"[A-Z]", rule.regex.pattern) is None, rule.id


def test_the_version_changes_with_every_part_of_the_policy() -> None:
    base_parts = minimal_parts()
    base = compile_policy(**base_parts).version
    changed = {
        "threshold": {"thresholds": Thresholds(max_risk=0.2)},
        "escalate threshold": {"thresholds": Thresholds(escalate_min_confidence=0.7)},
        "redirect threshold": {"thresholds": Thresholds(redirect_min_confidence=0.8)},
        "sentences": {"readability": Readability(max_sentences=3)},
        "words": {"readability": Readability(max_words=13)},
        "chars": {"readability": Readability(max_chars=201)},
        "moves": {"question_moves": frozenset({"Ask"})},
        "script text": {"scripts": (SafeResponseScript("s.en", "en", "Hello there.", False),
                                    SafeResponseScript("s.ko", "ko", "안녕하세요.", False))},
        "script urgency": {"scripts": (SafeResponseScript("s.en", "en", "Hello.", True),
                                       SafeResponseScript("s.ko", "ko", "안녕.", False))},
        "prompts": {"prompts": (("input", "ab" * 32),)},
        "schools": {"schools": ("Sunshine Kindergarten",)},
    }
    versions = {name: compile_policy(**{**base_parts, **override}).version for name, override in changed.items()}
    for name, version in versions.items():
        assert version != base, f"{name} does not change the version"
    assert len(set(versions.values())) == len(versions), "two different changes gave the same version"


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


def test_the_version_does_not_depend_on_the_order_of_the_prompts_or_the_schools() -> None:
    parts = minimal_parts()
    a = compile_policy(**{**parts, "prompts": (("a", "1" * 64), ("b", "2" * 64)), "schools": ("X Academy", "Y Academy")})
    b = compile_policy(**{**parts, "prompts": (("b", "2" * 64), ("a", "1" * 64)), "schools": ("Y Academy", "X Academy")})
    assert a.version == b.version


def test_the_school_list_becomes_a_pii_rule() -> None:
    parts = minimal_parts()
    policy = compile_policy(**{**parts, "schools": ("Sunshine Kindergarten", "Sunrise (Seoul) Academy")})
    rules = dict(policy.pii)[PiiCategory.SCHOOL]
    listed = [rule for rule in rules if rule.id == "pii.school.list"]
    assert len(listed) == 1
    assert listed[0].regex.search("i go to sunshine kindergarten today")
    assert listed[0].regex.search("sunrise (seoul) academy")  # the name is escaped, not read as a pattern
    assert not listed[0].regex.search("sunshine kindergartens")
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


@pytest.mark.parametrize("name", ["max_sentences", "max_words", "max_chars"])
@pytest.mark.parametrize("bad", [0, -1, 1.5, True, None])
def test_readability_limits_are_positive_integers(name: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{name} is a positive integer$"):
        Readability(**{name: bad})  # type: ignore[arg-type]


def test_a_policy_must_cover_every_category_and_group() -> None:
    parts = minimal_parts()
    with pytest.raises(ValueError, match="^escalation rules are missing for: abuse$"):
        compile_policy(**{**parts, "escalation": {k: v for k, v in parts["escalation"].items() if k is not EscalationCategory.ABUSE}})
    with pytest.raises(ValueError, match="^escalation rules are missing for: distress$"):
        compile_policy(**{**parts, "escalation": {**parts["escalation"], EscalationCategory.DISTRESS: ()}})
    with pytest.raises(ValueError, match="^redirect rules are missing for: insult$"):
        compile_policy(**{**parts, "redirect": {k: v for k, v in parts["redirect"].items() if k is not RedirectReason.INSULT}})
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


def test_rule_ids_must_be_unique_and_scripts_must_cover_both_languages() -> None:
    parts = minimal_parts()
    clash = {**parts["escalation"], EscalationCategory.ABUSE: (Rule("en.d.d", "x"),)}
    with pytest.raises(ValueError, match="^rule id used twice: en.d.d$"):
        compile_policy(**{**parts, "escalation": clash})
    with pytest.raises(ValueError, match="^there is no safe-response script in: ko$"):
        compile_policy(**{**parts, "scripts": parts["scripts"][:1]})
    with pytest.raises(ValueError, match="^a script id is used twice: s.en$"):
        compile_policy(**{**parts, "scripts": parts["scripts"] + (SafeResponseScript("s.en", "en", "Again.", True),)})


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
