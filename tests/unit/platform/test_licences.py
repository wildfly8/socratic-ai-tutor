"""The licence gate's rule over invented metadata (specs/009-platform PLT-D38, FR-PLT-23, SC-PLT-12, T122; constitution Dependency Rule 4).

The rule: a distribution of the runtime closure whose licence is not permissive passes only if it is listed, with the exact licence
text of its installed metadata, and its listed parent is in the closure and requires it. It fails for an unlisted one, for a listed one
whose text changed (a new licence is a new review), for a listed one that has left the closure (the list does not rot), for an entry
that lacks its decision, reason or review condition, and always for a GPL or AGPL licence, listed or not. Each failure has its own test
here, over metadata invented for the test, as `test_the_licence_check_would_catch_the_azure_speech_sdk` does for a proprietary SDK; the
real closure and the real list are read by `tests/architecture/test_import_contracts.py`.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from socratic_ai_tutor.platform.domain.licences import (
    COPYLEFT,
    FORBIDDEN,
    PERMISSIVE,
    REQUIRED_FIELDS,
    Distribution,
    check_licences,
    is_permitted,
    normalise,
    refused,
    requirement_name,
)

REASON = "the driver of the checkpointer; a service that is not distributed; used unmodified"
CONDITION = "any distribution outside the owner's own deployments needs legal review first"


def dist(name: str, licence: str = "MIT", *requires: str) -> Distribution:
    return Distribution(name, licence, frozenset(requires))


def entry(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "distribution": "libfoo",
        "licence": "LGPL-3.0-only",
        "parent": "app",
        "decision": "PLT-D38",
        "reason": REASON,
        "review_condition": CONDITION,
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not None}


def closure(**licences: str) -> list[Distribution]:
    """`app` (MIT) requires `libfoo`, with the licence given for it, and `libbar` (BSD-3-Clause)."""
    return [dist("app", "MIT", "libfoo", "libbar"), dist("libfoo", licences.get("libfoo", "LGPL-3.0-only")), dist("libbar", "BSD-3-Clause")]


# --- the licence patterns --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("licence", ["MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "MPL-2.0", "PSF-2.0", "Unlicense", "CC0-1.0",
                                     "Zlib", "HPND", "License :: OSI Approved :: MIT License", "MIT | License :: OSI Approved :: MIT License"])
def test_a_permissive_licence_is_permitted(licence: str) -> None:
    assert is_permitted(licence)


@pytest.mark.parametrize("licence", ["", "LGPL-3.0-only", "LGPL-2.1-or-later", "GPL-3.0-only", "AGPL-3.0-or-later", "GNU General Public License v3",
                                     "GNU Affero General Public License", "Proprietary", "License :: Other/Proprietary License", "Commercial",
                                     "MIT OR GPL-2.0-or-later", "SSPL-1.0", "BUSL-1.1"])
def test_any_other_licence_is_not_permitted(licence: str) -> None:
    assert not is_permitted(licence)


def test_the_two_patterns_are_the_repositorys_own_and_lgpl_is_not_gpl() -> None:
    assert PERMISSIVE.flags & 2 and FORBIDDEN.flags & 2  # re.IGNORECASE
    assert FORBIDDEN.search("GPL-3.0-only") and FORBIDDEN.search("AGPL-3.0-or-later") and FORBIDDEN.search("gnu general public license")
    assert FORBIDDEN.search("Proprietary") and FORBIDDEN.search("Commercial") and FORBIDDEN.search("GNU Affero")
    assert FORBIDDEN.search("LGPL-3.0-only") is None  # a lesser licence is not forbidden: it is refused unless named, and can be named
    assert PERMISSIVE.search("LGPL-3.0-only") is None
    assert PERMISSIVE.search("MITRE") is None and PERMISSIVE.search("permit") is None  # whole words only


def test_copyleft_is_the_gpl_and_the_agpl_alone() -> None:
    assert COPYLEFT.flags & 2  # re.IGNORECASE
    for text in ("GPL-3.0-only", "gpl-2.0", "AGPL-3.0-or-later", "GNU General Public License v3", "GNU Affero General Public License"):
        assert COPYLEFT.search(text), text
    for text in ("LGPL-3.0-only", "MIT", "Proprietary", "Commercial", "GNU Lesser General Public License v3 (LGPLv3)", "GPLv3"):
        assert COPYLEFT.search(text) is None, text


def test_names_are_compared_the_way_pip_does() -> None:
    assert normalise("Psycopg_Pool") == "psycopg-pool" == normalise("psycopg.pool") == normalise("psycopg--pool")
    assert requirement_name('psycopg-pool>=3.2.0; python_version >= "3.9"') == "psycopg-pool"
    assert requirement_name("psycopg[binary,pool] (>=3.2)") == "psycopg"
    assert requirement_name("  Typing_Extensions>=4.7") == "typing-extensions"
    assert requirement_name("pkg==1.0") == "pkg" and requirement_name("pkg~=1.0") == "pkg" and requirement_name("pkg!=1.0") == "pkg"


# --- the rule ---------------------------------------------------------------------------------------------------------------


def test_a_closure_of_permissive_licences_needs_no_exception() -> None:
    assert check_licences([dist("app", "MIT", "libbar"), dist("libbar", "Apache-2.0")], []) == ()


def test_a_listed_distribution_with_its_exact_text_and_a_parent_that_requires_it_passes() -> None:
    assert check_licences(closure(), [entry()]) == ()


def test_an_unlisted_distribution_outside_the_rule_fails() -> None:
    assert check_licences(closure(), []) == ("unlisted:libfoo",)


def test_an_entry_for_another_distribution_does_not_list_this_one() -> None:
    other = entry(distribution="libother")
    assert check_licences(closure(), [other]) == ("left-the-closure:libother", "unlisted:libfoo")


def test_a_distribution_with_no_licence_information_is_unlisted() -> None:
    assert check_licences(closure(libfoo=""), []) == ("unlisted:libfoo",)


def test_a_listed_distribution_whose_licence_text_changed_fails() -> None:
    assert check_licences(closure(libfoo="LGPL-3.0-or-later"), [entry()]) == ("licence-changed:libfoo",)


def test_a_listed_distribution_whose_text_became_permissive_also_fails_the_text_must_equal() -> None:
    assert check_licences(closure(libfoo="MIT"), [entry()]) == ("licence-changed:libfoo",)


def test_the_text_is_compared_exactly_not_by_prefix_or_case() -> None:
    assert check_licences(closure(libfoo="lgpl-3.0-only"), [entry()]) == ("licence-changed:libfoo",)
    assert check_licences(closure(libfoo="LGPL-3.0-only | License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)"), [entry()]) == (
        "licence-changed:libfoo",
    )
    assert check_licences(closure(libfoo=" LGPL-3.0-only"), [entry()]) == ("licence-changed:libfoo",)


def test_a_listed_distribution_that_has_left_the_closure_fails() -> None:
    gone = [dist("app", "MIT", "libbar"), dist("libbar", "BSD-3-Clause")]
    assert check_licences(gone, [entry()]) == ("left-the-closure:libfoo",)


def test_a_listed_distribution_whose_parent_is_not_in_the_closure_fails() -> None:
    assert check_licences(closure(), [entry(parent="langgraph-checkpoint-postgres")]) == ("parent-not-in-closure:libfoo",)


def test_a_listed_distribution_whose_parent_no_longer_requires_it_fails() -> None:
    no_longer = [dist("app", "MIT", "libbar"), dist("libfoo", "LGPL-3.0-only"), dist("libbar", "BSD-3-Clause")]
    assert check_licences(no_longer, [entry()]) == ("parent-does-not-require:libfoo",)


def test_a_parent_that_requires_it_under_another_spelling_of_the_name_counts() -> None:
    spelled = [dist("app", "MIT", "Lib_Foo", "libbar"), dist("lib-foo", "LGPL-3.0-only"), dist("libbar", "BSD-3-Clause")]
    assert check_licences(spelled, [entry(distribution="LIB.FOO")]) == ()


def test_the_parent_is_found_by_its_normalised_name_too() -> None:
    assert check_licences(closure(), [entry(parent="APP")]) == ()


@pytest.mark.parametrize("field", ["decision", "reason", "review_condition"])
def test_an_entry_without_its_decision_reason_or_condition_fails(field: str) -> None:
    assert check_licences(closure(), [entry(**{field: None})]) == (f"incomplete:libfoo:{field}",)


@pytest.mark.parametrize("field", ["decision", "reason", "review_condition"])
@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_an_entry_whose_decision_reason_or_condition_is_blank_fails(field: str, blank: str) -> None:
    assert check_licences(closure(), [entry(**{field: blank})]) == (f"incomplete:libfoo:{field}",)


@pytest.mark.parametrize("field", ["licence", "parent"])
def test_an_entry_without_its_licence_or_parent_fails(field: str) -> None:
    assert check_licences(closure(), [entry(**{field: None})]) == (f"incomplete:libfoo:{field}",)


def test_an_entry_without_a_distribution_fails_and_is_named_by_its_place_in_the_list() -> None:
    assert check_licences(closure(), [entry(), entry(distribution=None)]) == ("incomplete:entry-2:distribution",)


def test_an_entry_without_a_distribution_leaves_the_distribution_unlisted() -> None:
    assert check_licences(closure(), [entry(distribution=None)]) == ("incomplete:entry-1:distribution", "unlisted:libfoo")


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_a_field_that_is_not_text_is_malformed(field: str) -> None:
    problems = check_licences(closure(), [entry(**{field: ["LGPL-3.0-only"]})])
    assert f"malformed:{'libfoo' if field != 'distribution' else 'entry-1'}:{field}" in problems


def test_a_field_the_rule_does_not_know_fails_so_that_a_typo_or_a_wider_match_cannot_hide() -> None:
    assert check_licences(closure(), [entry(match=".*")]) == ("unknown-field:libfoo:match",)
    assert check_licences(closure(), [entry(licence_text="LGPL-3.0-only")]) == ("unknown-field:libfoo:licence_text",)


def test_the_entry_with_a_flaw_is_not_also_reported_for_what_it_would_have_matched() -> None:
    assert check_licences(closure(libfoo="LGPL-3.0-or-later"), [entry(reason="")]) == ("incomplete:libfoo:reason",)


@pytest.mark.parametrize("licence", ["GPL-3.0-only", "GPL-2.0-or-later", "AGPL-3.0-or-later", "GNU General Public License v3 (GPLv3)", "GNU Affero General Public License v3"])
def test_a_gpl_or_agpl_licence_is_never_excepted_even_when_it_is_listed_with_its_exact_text(licence: str) -> None:
    assert check_licences(closure(libfoo=licence), [entry(licence=licence)]) == ("copyleft:libfoo",)


@pytest.mark.parametrize("licence", ["GPL-3.0-only", "AGPL-3.0-or-later", "GNU General Public License v3 (GPLv3)"])
def test_a_gpl_or_agpl_licence_fails_when_it_is_not_listed_either(licence: str) -> None:
    assert check_licences(closure(libfoo=licence), []) == ("copyleft:libfoo",)


def test_a_gpl_licence_fails_when_the_entry_lists_another_text() -> None:
    assert check_licences(closure(libfoo="GPL-3.0-only"), [entry()]) == ("copyleft:libfoo", "licence-changed:libfoo")


def test_an_entry_that_lists_a_gpl_text_for_a_distribution_that_is_not_in_the_closure_fails_for_both() -> None:
    gone = [dist("app", "MIT")]
    assert check_licences(gone, [entry(licence="AGPL-3.0-or-later")]) == ("copyleft:libfoo", "left-the-closure:libfoo")


def test_an_entry_for_a_distribution_whose_licence_is_permissive_is_not_an_exception() -> None:
    assert check_licences(closure(libfoo="MIT"), [entry(licence="MIT")]) == ("not-an-exception:libfoo",)


def test_two_entries_for_one_distribution_fail() -> None:
    assert check_licences(closure(), [entry(), entry(reason="another")]) == ("duplicate:libfoo",)


def test_the_same_distribution_under_two_spellings_is_a_duplicate() -> None:
    assert check_licences(closure(), [entry(), entry(distribution="LIBFOO")]) == ("duplicate:libfoo",)


def test_every_problem_is_reported_in_one_sorted_run() -> None:
    mixed = [
        dist("app", "MIT", "libfoo", "libbar", "libbaz", "libqux"),
        dist("libfoo", "LGPL-3.0-or-later"),  # listed with another text
        dist("libbar", "GPL-3.0-only"),  # copyleft
        dist("libbaz", "Proprietary"),  # not listed
        dist("libqux", "MIT"),
    ]
    entries = [entry(), entry(distribution="libgone", parent="app")]
    assert check_licences(mixed, entries) == ("copyleft:libbar", "left-the-closure:libgone", "licence-changed:libfoo", "unlisted:libbaz")


def test_refused_names_the_distributions_the_rule_refuses_by_their_normalised_names() -> None:
    assert refused(closure()) == frozenset({"libfoo"})
    assert refused([dist("app"), dist("Psycopg_Pool", "LGPL-3.0-only"), dist("psycopg", "LGPL-3.0-only"), dist("x", "Apache-2.0")]) == frozenset(
        {"psycopg", "psycopg-pool"}
    )
    assert refused([dist("app"), dist("x", "Apache-2.0")]) == frozenset()


def test_a_distribution_is_what_the_test_reads_from_installed_metadata() -> None:
    d = Distribution("psycopg", "LGPL-3.0-only", frozenset({"typing-extensions"}))
    assert (d.name, d.licence, d.requires) == ("psycopg", "LGPL-3.0-only", frozenset({"typing-extensions"}))
    assert Distribution("a", "MIT").requires == frozenset()


def test_the_required_fields_are_the_six_of_the_decision() -> None:
    assert REQUIRED_FIELDS == ("distribution", "licence", "parent", "decision", "reason", "review_condition")


def test_the_rule_reads_a_table_of_any_mapping_type() -> None:
    table: Mapping[str, object] = entry()
    assert check_licences(closure(), [table]) == ()
