"""The YAML subset the authoring files use (003-curriculum CUR-D7): block mappings and sequences, scalars, comments, quoted
strings, literal and folded blocks, short flow lists. Anything else is a typed error that names a line and never quotes it."""

from __future__ import annotations

import contextlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.adapters.yaml_lite import YamlError, load


def test_a_mapping_with_scalars_of_every_kind() -> None:
    text = """
# a comment line
name: brave          # a trailing comment
version: 3
tolerance: 0.8
negative: -2
on: true
off: false
nothing: null
tilde: ~
korean: 용감한
colon: "a: b # not a comment"
single: 'it''s'
empty:
"""
    assert load(text) == {"name": "brave", "version": 3, "tolerance": 0.8, "negative": -2, "on": True, "off": False,
                          "nothing": None, "tilde": None, "korean": "용감한", "colon": "a: b # not a comment",
                          "single": "it's", "empty": None}


def test_nested_mappings_and_sequences() -> None:
    text = """
item: w-brave
pronunciation:
  accepted:
    - brave
    - braive
  tolerance: 0.8
steps:
  - kind: narrate
    item: w-brave@1
  - kind: elicit
    attached: [a, b]
  -
    kind: recap
words:
- one
- two
"""
    assert load(text) == {
        "item": "w-brave",
        "pronunciation": {"accepted": ["brave", "braive"], "tolerance": 0.8},
        "steps": [{"kind": "narrate", "item": "w-brave@1"}, {"kind": "elicit", "attached": ["a", "b"]}, {"kind": "recap"}],
        "words": ["one", "two"],
    }


def test_quoted_strings_keep_their_characters_and_double_quotes_have_escapes() -> None:
    assert load('a: "tab\\there \\"quoted\\" \\\\ back \\n new"') == {"a": 'tab\there "quoted" \\ back \n new'}
    assert load("a: 'single # kept'") == {"a": "single # kept"}
    assert load('"quoted key": 1') == {"quoted key": 1}
    assert load('a: "ü 용감한"') == {"a": "ü 용감한"}


def test_literal_and_folded_blocks() -> None:
    text = "story: |\n  A little bird\n  was scared.\n\n  It tried.\nnext: >\n  folded\n  into one\nlast: end\n"
    assert load(text) == {"story": "A little bird\nwas scared.\n\nIt tried.\n", "next": "folded into one\n", "last": "end"}
    assert load("a: |\n  x\nb: |-\n  y\n") == {"a": "x\n", "b": "y"}


def test_flow_lists_hold_scalars_and_may_be_empty() -> None:
    assert load("a: [1, 'two', three, \"f, o\", ]\nb: []\nc: {}\nd: [브레이브, 바나나]") == {
        "a": [1, "two", "three", "f, o"], "b": [], "c": {}, "d": ["브레이브", "바나나"]}


def test_a_document_that_is_empty_or_only_comments_is_null() -> None:
    assert load("") is None and load("# nothing\n\n") is None and load("---\n") is None


def test_a_leading_document_marker_and_windows_line_ends_are_accepted() -> None:
    assert load("---\r\na: 1\r\nb:\r\n  - x\r\n") == {"a": 1, "b": ["x"]}


@pytest.mark.parametrize(
    ("text", "line", "reason"),
    [
        ("a: 1\n\tb: 2", 2, "tabs are not allowed in indentation"),
        ("a: 1\na: 2", 2, "a key appears twice"),
        ("a: &x 1", 1, "anchors, aliases and tags are not supported"),
        ("a: *x", 1, "anchors, aliases and tags are not supported"),
        ("a: !tag x", 1, "anchors, aliases and tags are not supported"),
        ("a: 1\n---\nb: 2", 2, "only one document is supported"),
        ("a: 1\n  b: 2", 2, "unexpected indentation"),
        ("a:\n    b: 1\n  c: 2", 3, "unexpected indentation"),
        ("a: 'unclosed", 1, "a quoted string is not closed"),
        ('a: "unclosed', 1, "a quoted string is not closed"),
        ('a: "bad \\q escape"', 1, "unknown escape in a quoted string"),
        ("a: [1, 2", 1, "a flow list is not closed"),
        ("a: {b: 1}", 1, "flow mappings are not supported"),
        ("just text", 1, "a line is a key and a value, or a list item"),
        ("- a\nb: 1", 2, "a list and a mapping are mixed"),
        ("a: 1\n- b", 2, "a list and a mapping are mixed"),
        ("a: [[1]]", 1, "nested flow lists are not supported"),
        (": value", 1, "a key is missing"),
        ("a: |\nb: 1", 1, "a block scalar needs indented lines"),
        ("? complex", 1, "a line is a key and a value, or a list item"),
    ],
)
def test_unsupported_or_malformed_input_is_a_typed_error_that_names_the_line(text: str, line: int, reason: str) -> None:
    with pytest.raises(YamlError) as caught:
        load(text)
    assert str(caught.value) == f"line {line}: {reason}"


@given(st.text(max_size=120))
def test_the_reader_is_total_and_its_errors_never_quote_the_input(text: str) -> None:
    try:
        load(text)
    except YamlError as error:
        message = str(error)
        assert message.startswith("line ") and all(len(word) < 60 for word in message.split())
        assert "secret-token-xyz" not in message


@given(st.text(alphabet="ab:- #'\"[],|>\n  ", max_size=80))
def test_the_reader_is_total_on_yaml_shaped_noise(text: str) -> None:
    with contextlib.suppress(YamlError):
        load(text)
