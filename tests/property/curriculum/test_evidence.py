"""The evidence of the evidence (specs/003-curriculum T102): the builders, the catalogue of defects, the strategies and the oracles of the
curriculum's property tests are themselves checked, against the code and against each other, before any invariant is argued from them.

* every content the builders make publishes, and the oracles agree;
* every defect of the catalogue is refused by the predicate it says, with the problem it says, and the oracles agree on the predicate;
* every place where a concealed term may be said stays leak-free;
* the code's forbidden sets, units and text roles are the oracles' (so that "the code agrees with the oracle" below means something);
* every state the J strategies draw satisfies J, and every command they draw can be made.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.inquiry import (
    InquiryContent,
    Status,
    approval_gaps,
    completeness,
    leak_gaps,
    licence_gaps,
    publication_gaps,
    readability_gaps,
)
from tests.property.curriculum import oracles
from tests.property.curriculum.builders import (
    INQUIRY_ID,
    TEACHING_PRE_ROLES,
    TEXT_FIELDS,
    allowed_sayings,
    build_content,
    catalogue,
    evidence_defects,
    full_evidence,
)
from tests.property.curriculum.strategies import commands, contents, evidence, j2_states, scenarios


def shapes() -> list[tuple[int, tuple[int, ...], bool, bool]]:
    return [(claims, order, minors, extras) for claims in range(1, 5) for order in itertools.permutations(range(claims))
            for minors in (False, True) for extras in (False, True)]


def gaps_of(content: InquiryContent) -> list[tuple[str, list]]:
    approvals, verdicts = full_evidence(content)
    return publication_gaps(content, INQUIRY_ID, approvals, verdicts)


# --- the builders --------------------------------------------------------------------------------------------------------------


def test_every_content_the_builders_make_publishes_and_the_oracles_agree() -> None:
    for claims, order, minors, extras in shapes():
        content = build_content(claims, order=order, minors=minors, extras=extras)
        approvals, verdicts = full_evidence(content)
        assert gaps_of(content) == [], (claims, order, minors, extras)
        assert oracles.oracle_first_failure(content, INQUIRY_ID, approvals, verdicts) is None, (claims, order, minors, extras)


def test_the_builders_refuse_what_they_cannot_make() -> None:
    with pytest.raises(ValueError):
        build_content(0)
    with pytest.raises(ValueError):
        build_content(5)
    with pytest.raises(ValueError):
        build_content(3, order=[0, 1, 1])


def test_the_claims_are_taught_in_the_order_asked_and_a_claim_is_first_where_it_is_taught() -> None:
    content = build_content(3, order=[2, 0, 1])
    assert [q.claim_id for q in content.teaching] == ["c3", "c1", "c2"]
    assert content.first_positions == {"c3": 1, "c1": 2, "c2": 3}
    assert {q.question_id for q in content.teaching} == {"q1", "q2", "q3"}


def test_the_four_invented_topics_share_no_concealed_form() -> None:
    content = build_content(4)
    forms = [{form.lower() for spec in claim.concealed for form in spec.forms} for claim in content.claims]
    assert all(not (a & b) for a, b in itertools.combinations(forms, 2))


# --- the catalogue -------------------------------------------------------------------------------------------------------------


def test_the_catalogue_names_every_role_and_every_position() -> None:
    content = build_content(3, order=[1, 2, 0])
    names = {defect.name for defect in catalogue(content)}
    for position in (1, 2, 3):
        for field in TEACHING_PRE_ROLES:
            assert f"leak.q{position}.{field}" in names
            assert f"leak.q{position}.{field}.alias" in names and f"leak.q{position}.{field}.inflection" in names
        for field in TEXT_FIELDS:
            assert f"missing.q{position}.{field}" in names
    for position in (1, 2):  # the explanation of the last question may say every term
        assert f"leak.q{position}.explanation" in names and f"leak.q{position}.acknowledge" in names
    assert "leak.q3.explanation" not in names and "leak.q3.acknowledge" not in names
    assert {"leak.title", "leak.fallback.frame", "leak.fallback.probe", "leak.fallback.wrap_up", "leak.fallback.re_engage"} <= names
    assert "leak.fallback.summarise" not in names  # the summary may state any term
    assert {"licence.unknown", "provenance.malformed", "provenance.missing", "missing.for_minors", "shared.term",
            "prerequisite.itself", "long.spoken_sentences", "long.spoken_words", "long.explanation", "long.fallback"} <= names


def test_a_content_without_extras_has_no_defects_about_what_it_lacks() -> None:
    names = {defect.name for defect in catalogue(build_content(2, extras=False))}
    assert not any(name.startswith(("options.", "leak.x", "leak.y", "leak.material")) for name in names)
    assert not any(name.startswith("shared.") for name in {d.name for d in catalogue(build_content(1))})


@given(scenarios(defective=True))
def test_every_defect_is_refused_by_its_predicate_with_its_problem_and_the_oracle_agrees(scenario) -> None:
    defect, content = scenario.defect, scenario.content
    assert defect is not None and content != scenario.base
    approvals, verdicts = full_evidence(content)
    gaps = publication_gaps(content, INQUIRY_ID, approvals, verdicts)
    assert gaps and gaps[0][0] == defect.predicate, (defect.name, [name for name, _ in gaps])
    assert (defect.code, defect.where) in {(p.code, p.where) for p in dict(gaps)[defect.predicate]}, (defect.name, dict(gaps)[defect.predicate])
    assert oracles.oracle_first_failure(content, INQUIRY_ID, approvals, verdicts) == defect.predicate, defect.name


@given(scenarios(defective=True))
def test_a_defect_breaks_one_predicate_and_leaves_the_others_clean(scenario) -> None:
    """A defect breaks the one predicate it names and no other; the one exception is the spec's own: an empty text is incomplete and, having no
    sentence, not readable either (`Readable` wants one to three sentences)."""
    defect, content = scenario.defect, scenario.content
    failing = {name for name, _ in gaps_of(content)}
    empty_text = defect.name.startswith("missing.") and defect.name != "missing.for_minors"
    assert failing == {defect.predicate} | ({"unreadable"} if empty_text else set()), (defect.name, failing)


@given(scenarios())
def test_the_code_and_the_oracles_say_the_same_about_every_content(scenario) -> None:
    content = scenario.content
    assert {p.where for p in leak_gaps(content)} == oracles.oracle_leaks(content)
    assert (completeness(content, INQUIRY_ID) == []) == oracles.oracle_complete(content, INQUIRY_ID)
    assert (readability_gaps(content) == []) == oracles.oracle_readable(content)
    assert (licence_gaps(content) == []) == oracles.oracle_licensed(content)


# --- the places where a concealed term may be said -----------------------------------------------------------------------------------


@given(contents(), st.data())
def test_a_concealed_term_said_where_it_may_be_said_is_no_leak(content, data) -> None:
    saying, apply = data.draw(st.sampled_from(allowed_sayings(content)), label="where")
    after = apply(content)
    assert after != content, saying
    assert leak_gaps(after) == [] and oracles.oracle_leak_free(after), saying
    assert gaps_of(after) == [], saying


# --- the evidence defects ------------------------------------------------------------------------------------------------------------


@given(contents(), st.data())
def test_evidence_that_is_short_by_one_thing_leaves_the_content_unapproved(content, data) -> None:
    name = data.draw(st.sampled_from(sorted(evidence_defects(content))), label="defect")
    approvals, verdicts = evidence_defects(content)[name]
    gaps = publication_gaps(content, INQUIRY_ID, approvals, verdicts)
    assert [code for code, _ in gaps] == ["unapproved"], name
    codes = {p.code for p in gaps[0][1]}
    assert codes <= ({"unapproved"} if name.startswith("approval") else {"not_preapproved"}), (name, codes)
    assert oracles.oracle_first_failure(content, INQUIRY_ID, approvals, verdicts) == "unapproved"
    assert approval_gaps(content, *full_evidence(content)) == []


@given(scenarios(), st.data())
def test_the_code_and_the_oracles_agree_on_the_first_failure_of_any_content_with_any_evidence(scenario, data) -> None:
    content = scenario.content
    approvals, verdicts = data.draw(evidence(content), label="evidence")
    gaps = publication_gaps(content, INQUIRY_ID, approvals, verdicts)
    expected = oracles.oracle_first_failure(content, INQUIRY_ID, approvals, verdicts)
    assert (gaps[0][0] if gaps else None) == expected
    assert (approval_gaps(content, approvals, verdicts) == []) == oracles.oracle_approved(content, approvals, verdicts)


# --- the oracles' own reading of the data model ---------------------------------------------------------------------------------------


@given(scenarios())
def test_the_forbidden_sets_the_units_and_the_roles_of_the_code_are_the_oracles(scenario) -> None:
    content = scenario.content
    said = oracles.oracle_texts(content)
    assert {item.text_id for item in content.text_items} == set(said)
    for item in content.text_items:
        assert frozenset(item.forbidden) == said[item.text_id].forbidden, item.text_id
        assert item.readability == said[item.text_id].readability, item.text_id
        assert item.preapproved == said[item.text_id].spoken, item.text_id
        assert item.text == said[item.text_id].text, item.text_id
    assert {unit.unit_id for unit in content.units} == oracles.oracle_unit_ids(content)


def test_the_oracles_matcher_reads_words_and_allow_patterns() -> None:
    spec = build_content(1).claims[0].concealed[0]  # forms: evidence, evidential, evidentially; allow-pattern: evidence of absence
    assert oracles.oracle_states("The EVIDENCE is thin.", spec)
    assert oracles.oracle_states("an evidentially odd case", spec)
    assert not oracles.oracle_states("The evidences are thin.", spec)
    assert not oracles.oracle_states("Absence of evidence of absence is not it.", spec)
    assert not oracles.oracle_states("There is evidence of absence here.", spec)
    assert oracles.oracle_states("There is evidence of absence and evidence here.", spec)


def test_the_oracle_of_the_text_hash_is_the_codes() -> None:
    content = build_content(2)
    _, verdicts = full_evidence(content)
    assert {v.text_hash for v in verdicts} == {sha256_hex(said.text) for said in oracles.oracle_texts(content).values() if said.spoken}


# --- the J strategies ------------------------------------------------------------------------------------------------------------------


@given(j2_states(), st.data())
def test_every_state_the_strategy_draws_satisfies_j_and_every_command_it_draws_can_be_made(state, data) -> None:
    assert oracles.j2(state) and oracles.j3(state)
    command = data.draw(commands(state))
    assert command is not None
    frozen = state.status in (Status.PUBLISHED, Status.RETIRED)
    assert (state.published_hash is not None) == frozen


def test_the_catalogue_of_evidence_defects_covers_stale_missing_and_unspoken() -> None:
    names = set(evidence_defects(build_content(2)))
    assert names == {"approval.none", "approval.stale", "approval.all_missing", "verdict.none", "verdict.all_missing"}
