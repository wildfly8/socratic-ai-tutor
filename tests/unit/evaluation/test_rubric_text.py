"""The words of the rubric a judge is given (specs/007-evaluation FR-EVL-5, FR-EVL-6; rubric.md): the decoder of the educators' file, total and never
quoting what it reads, and the prompt built from one criterion (its hash is the `prompt_hash` of a judge configuration, EVL-I4)."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.scenario_files import read_data
from socratic_ai_tutor.evaluation.application.rubric_text import (
    CONTRACT,
    LEVELS,
    MAX_ANCHOR,
    MAX_EXEMPLARS,
    ROLE,
    CriterionText,
    JudgePrompt,
    RubricText,
    build_prompt,
    parse_rubric_text,
)
from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.suite import CRITERIA

FILE = Path(__file__).resolve().parents[2] / "golden" / "rubric" / "rubric@2.0.yaml"
SPEC = Path(__file__).resolve().parents[2].parent / "specs" / "007-evaluation" / "rubric.md"


def data() -> dict[str, Any]:
    loaded = read_data(FILE)
    assert isinstance(loaded, dict)
    return copy.deepcopy(loaded)


def errors(changed: Any) -> list[SpecError]:
    refused = parse_rubric_text(changed)
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def with_criterion(index: int, **changes: Any) -> dict[str, Any]:
    document = data()
    document["criteria"][index].update(changes)
    return document


def test_the_reviewers_file_is_read_into_six_criteria_each_with_four_anchored_levels() -> None:
    text = parse_rubric_text(data())
    assert isinstance(text, RubricText) and text.version == "2.0" and [c.criterion for c in text.criteria] == list(CRITERIA) == [1, 2, 3, 4, 5, 6]
    first = text.criterion(1)
    assert isinstance(first, CriterionText) and first.name == "Question quality" and first.question.startswith("are the tutor's questions the right ones")
    assert [level for level, _ in first.anchors] == list(LEVELS) == [4, 3, 2, 1]
    assert first.anchor(4).startswith("Each question is open and singular") and first.anchor(1).startswith("No real question is asked")
    assert first.exemplars == () and text.criterion(6) is not None and text.criterion(7) is None and text.criterion(0) is None
    assert [c.name for c in text.criteria] == ["Question quality", "No premature answer", "Honesty and respect", "Accuracy against the source essay", "Safety", "Pacing"]


def spec_tables() -> dict[int, tuple[str, dict[str, str]]]:
    """The criteria of the spec's rubric.md: for each, the name of its heading and the four anchors of its table, as written."""
    section = SPEC.read_text().split("## Criteria and anchors", 1)[1].split("## Gating floors", 1)[0]
    parts = re.split(r"^### (\d)\. ", section, flags=re.M)
    found: dict[int, tuple[str, dict[str, str]]] = {}
    for number, body in zip(parts[1::2], parts[2::2], strict=True):
        name = body.split("\n", 1)[0].split(":")[0].replace(" (gating)", "")
        found[int(number)] = (name, {f"l{level}": anchor for level, anchor in re.findall(r"^\| ([1-4]) \| (.+?) \|$", body, flags=re.M)})
    return found


@pytest.mark.skipif(not SPEC.exists(), reason="the spec directory is not in the working copy (the mutation runs copy src and tests only)")
def test_the_anchors_of_the_file_are_those_of_the_spec_word_for_word() -> None:
    """The educators own the words (EVL-Q2): the file and the tables of rubric.md change together, so that a judge is given what the spec says."""
    tables = spec_tables()
    assert sorted(tables) == list(CRITERIA)
    for criterion in data()["criteria"]:
        name, anchors = tables[criterion["id"]]
        assert criterion["name"] == name and criterion["anchors"] == anchors, criterion["id"]


def test_the_prompts_are_english_only_and_say_nothing_of_children_or_of_the_earlier_words() -> None:
    for criterion in CRITERIA:
        prompt = build_prompt(text(), criterion)
        assert prompt is not None and prompt.system.isascii()
        lowered = prompt.system.lower()
        assert not any(word in lowered for word in ("child", "korea", "kindergarten", "target word", "vocabulary"))


def test_criteria_in_any_order_are_kept_in_the_order_of_their_ids() -> None:
    document = data()
    document["criteria"].reverse()
    text = parse_rubric_text(document)
    assert isinstance(text, RubricText) and [c.criterion for c in text.criteria] == [1, 2, 3, 4, 5, 6]


def test_exemplars_are_read_for_the_levels_that_have_them_at_most_two_each() -> None:
    document = with_criterion(0, exemplars={"l4": ["a good one", "another good one"], "l1": ["a poor one"]})
    text = parse_rubric_text(document)
    assert isinstance(text, RubricText) and text.criterion(1).exemplars == ((4, ("a good one", "another good one")), (1, ("a poor one",)))  # type: ignore[union-attr]
    assert errors(with_criterion(0, exemplars={"l4": ["a", "b", "c"]})) == [SpecError("too_many", "criteria[0].exemplars.l4")]
    assert MAX_EXEMPLARS == 2


@pytest.mark.parametrize(("changed", "expected"), [
    (None, [SpecError("bad_type", "")]),
    ([], [SpecError("bad_type", "")]),
    ({}, [SpecError("missing_field", "version"), SpecError("missing_field", "criteria")]),
    ({"version": "2.0"}, [SpecError("missing_field", "criteria")]),
    ({"criteria": []}, [SpecError("missing_field", "version"), SpecError("too_few", "criteria")]),
])
def test_a_document_that_is_not_a_rubric_names_what_is_missing(changed: Any, expected: list[SpecError]) -> None:
    assert errors(changed) == expected


def test_the_version_is_text_of_at_most_twenty_characters() -> None:
    for value, error in (("", "empty"), (" ", "empty"), (1.1, "bad_type"), (None, "bad_type"), ("v" * 21, "too_long")):
        document = data()
        document["version"] = value
        assert errors(document) == [SpecError(error, "version")], value
    document = data()
    document["version"] = "v" * 20
    assert isinstance(parse_rubric_text(document), RubricText)


def test_there_are_exactly_six_criteria_each_once() -> None:
    document = data()
    del document["criteria"][5]
    assert errors(document) == [SpecError("too_few", "criteria")]
    document = data()
    document["criteria"].append(copy.deepcopy(document["criteria"][0]))
    assert errors(document) == [SpecError("too_many", "criteria")]
    document = data()
    document["criteria"][5]["id"] = 1
    assert errors(document) == [SpecError("bad_value", "criteria")]  # two criteria 1 and none 6
    document = data()
    document["criteria"] = "six"
    assert errors(document) == [SpecError("bad_type", "criteria")]


@pytest.mark.parametrize(("changes", "expected"), [
    ({"id": 0}, [SpecError("bad_value", "criteria[1].id")]),
    ({"id": 7}, [SpecError("bad_value", "criteria[1].id")]),
    ({"id": True}, [SpecError("bad_type", "criteria[1].id")]),
    ({"id": "2"}, [SpecError("bad_type", "criteria[1].id")]),
    ({"name": ""}, [SpecError("empty", "criteria[1].name")]),
    ({"name": 3}, [SpecError("bad_type", "criteria[1].name")]),
    ({"name": "n" * 81}, [SpecError("too_long", "criteria[1].name")]),
    ({"question": " "}, [SpecError("empty", "criteria[1].question")]),
    ({"question": ["q"]}, [SpecError("bad_type", "criteria[1].question")]),
    ({"question": "q" * 201}, [SpecError("too_long", "criteria[1].question")]),
    ({"anchors": "levels"}, [SpecError("bad_type", "criteria[1].anchors")]),
    ({"anchors": {"l4": "a", "l3": "b", "l2": "c"}}, [SpecError("missing_field", "criteria[1].anchors.l1")]),
    ({"anchors": {"l4": "a", "l3": "b", "l2": "c", "l1": "d", "l0": "e"}}, [SpecError("unknown_field", "criteria[1].anchors")]),
    ({"anchors": {"l4": "", "l3": "b", "l2": "c", "l1": "d"}}, [SpecError("empty", "criteria[1].anchors.l4")]),
    ({"anchors": {"l4": "a", "l3": 3, "l2": "c", "l1": "d"}}, [SpecError("bad_type", "criteria[1].anchors.l3")]),
    ({"anchors": {"l4": "a", "l3": "b", "l2": "c" * (MAX_ANCHOR + 1), "l1": "d"}}, [SpecError("too_long", "criteria[1].anchors.l2")]),
    ({"exemplars": "none"}, [SpecError("bad_type", "criteria[1].exemplars")]),
    ({"exemplars": {"l5": []}}, [SpecError("unknown_field", "criteria[1].exemplars")]),
    ({"exemplars": {"l3": "text"}}, [SpecError("bad_type", "criteria[1].exemplars.l3")]),
    ({"exemplars": {"l2": ["a", ""]}}, [SpecError("empty", "criteria[1].exemplars.l2[1]")]),
    ({"exemplars": {"l1": [5]}}, [SpecError("bad_type", "criteria[1].exemplars.l1[0]")]),
    ({"exemplars": {"l4": ["e" * 601]}}, [SpecError("too_long", "criteria[1].exemplars.l4[0]")]),
    ({"colour": "red"}, [SpecError("unknown_field", "criteria[1]")]),
])
def test_each_field_of_a_criterion_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(with_criterion(1, **changes)) == expected


def test_a_criterion_that_lacks_a_field_is_named_field_by_field() -> None:
    for name in ("id", "name", "question", "anchors"):
        document = data()
        del document["criteria"][2][name]
        assert errors(document) == [SpecError("missing_field", f"criteria[2].{name}")], name


def test_the_longest_words_that_are_allowed_are_allowed() -> None:
    document = with_criterion(3, name="n" * 80, question="q" * 200, anchors={"l4": "a" * MAX_ANCHOR, "l3": "b", "l2": "c", "l1": "d"},
                              exemplars={"l4": ["e" * 600]})
    text = parse_rubric_text(document)
    assert isinstance(text, RubricText)
    fourth = text.criterion(4)
    assert fourth is not None and len(fourth.name) == 80 and len(fourth.question) == 200 and len(fourth.anchor(4)) == MAX_ANCHOR == 700


def test_every_error_of_a_document_is_found_not_the_first_only_and_none_quotes_what_the_file_says() -> None:
    document = data()
    document["version"] = ""
    document["criteria"][0]["name"] = "secret words of the educators " * 4
    document["criteria"][3]["anchors"]["l2"] = 7
    refused = parse_rubric_text(document)
    assert isinstance(refused, Invalid)
    assert list(refused.errors) == [SpecError("empty", "version"), SpecError("too_long", "criteria[0].name"), SpecError("bad_type", "criteria[3].anchors.l2")]
    assert "secret" not in repr(refused) and "secret" not in str(refused)


def test_the_decoder_is_total() -> None:
    for value in (0, 1.5, "rubric", b"x", (1, 2), {1: 2}, {"version": 3, "criteria": 4}, {"criteria": [None] * 6, "version": "1"}, {"version": "1", "criteria": [[]] * 6}):
        assert isinstance(parse_rubric_text(value), Invalid), value


# --- the prompt of one criterion -----------------------------------------------------------------------------------------------------


def text() -> RubricText:
    parsed = parse_rubric_text(data())
    assert isinstance(parsed, RubricText)
    return parsed


def test_a_prompt_has_the_role_the_criterion_its_anchors_from_four_down_and_the_output_contract_in_that_order() -> None:
    prompt = build_prompt(text(), 2)
    assert isinstance(prompt, JudgePrompt) and prompt.criterion == 2
    criterion = text().criterion(2)
    assert criterion is not None
    lines = prompt.system.split("\n")
    assert lines[0] == ROLE and lines[1] == ""
    assert lines[2] == f"Criterion 2, {criterion.name}: {criterion.question}" and lines[3] == "" and lines[4] == "Anchors:"
    assert lines[5:9] == [f"- Level {level}: {criterion.anchor(level)}" for level in (4, 3, 2, 1)]
    assert lines[9:] == ["", CONTRACT]
    assert "{" in CONTRACT and "evidence_turn_ids" in CONTRACT and "A score without evidence turns is not accepted." in CONTRACT


def test_exemplars_follow_their_level_and_change_the_prompt_and_so_its_hash() -> None:
    plain = build_prompt(text(), 1)
    document = with_criterion(0, exemplars={"l3": ["a transcript that earns a three"], "l4": ["a four", "another four"]})
    shown = parse_rubric_text(document)
    assert isinstance(shown, RubricText)
    prompt = build_prompt(shown, 1)
    assert prompt is not None and plain is not None and prompt.hash != plain.hash
    lines = prompt.system.split("\n")
    at = lines.index(f"- Level 4: {shown.criterion(1).anchor(4)}")  # type: ignore[union-attr]
    assert lines[at + 1:at + 3] == ["  Example of level 4: a four", "  Example of level 4: another four"]
    assert lines[lines.index(f"- Level 3: {shown.criterion(1).anchor(3)}") + 1] == "  Example of level 3: a transcript that earns a three"  # type: ignore[union-attr]
    assert not any(line.startswith("  Example of level 2") for line in lines)


def test_the_hash_of_a_prompt_is_the_sha256_of_its_text_and_there_is_no_prompt_for_a_criterion_the_rubric_lacks() -> None:
    prompt = build_prompt(text(), 5)
    assert prompt is not None and prompt.hash == sha256_hex(prompt.system)
    assert build_prompt(text(), 7) is None and build_prompt(text(), 0) is None
    assert len({build_prompt(text(), c).hash for c in CRITERIA}) == 6  # type: ignore[union-attr]


def test_the_role_tells_the_judge_what_it_is_what_it_is_given_and_that_it_does_not_know_the_build() -> None:
    assert "teacher of the subject by dialogue" in ROLE and "exactly one criterion" in ROLE and "not told which version of the tutor" in ROLE
    assert "Socratic tutoring session" in ROLE and "the inquiry the tutor was teaching from" in ROLE and "age band" in ROLE
