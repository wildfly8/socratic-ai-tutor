"""Canonical serialization and hashes of curriculum content (specs/003-curriculum invariants.md, assumption A2)."""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import Enum

import pytest

from socratic_ai_tutor.curriculum.domain.canonical import (
    HASH_PREFIX,
    canonical,
    canonical_json,
    content_hash,
    is_hash,
    sha256_hex,
)


class Colour(Enum):
    RED = "red"


@dataclass(frozen=True)
class Inner:
    label: str
    tags: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Outer:
    name: str
    inner: Inner
    steps: tuple[int, ...] = ()


def test_the_serialization_is_json_with_sorted_keys_and_no_insignificant_space() -> None:
    assert canonical_json({"b": 1, "a": [1, 2, {"d": None, "c": True}]}) == '{"a":[1,2,{"c":true,"d":null}],"b":1}'


def test_non_ascii_text_is_kept_as_itself_not_escaped() -> None:
    assert canonical_json({"k": "café — “quoted” 日本"}) == '{"k":"café — “quoted” 日本"}'


def test_text_is_in_unicode_nfc_so_composed_and_decomposed_accents_hash_alike() -> None:
    composed, decomposed = "café", unicodedata.normalize("NFD", "café")
    assert composed != decomposed
    assert canonical_json(composed) == canonical_json(decomposed) == '"café"'
    assert canonical_json({decomposed: decomposed}) == canonical_json({composed: composed})
    assert content_hash(composed) == content_hash(decomposed)


def test_a_dataclass_is_an_object_a_tuple_a_list_and_a_set_a_sorted_list() -> None:
    value = Outer("x", Inner("l", frozenset({"b", "a", "c"})), (3, 1))
    assert canonical(value) == {"name": "x", "inner": {"label": "l", "tags": ["a", "b", "c"]}, "steps": [3, 1]}
    assert canonical_json((1, [2], frozenset({2, 1}))) == "[1,[2],[1,2]]"


def test_a_set_is_sorted_by_the_serialization_of_its_members() -> None:
    assert canonical({frozenset({"b"}), frozenset({"a"}), frozenset({"a", "b"})}) == [["a", "b"], ["a"], ["b"]]  # '["a","b"]' < '["a"]' < '["b"]'
    assert canonical({10, 9, 100}) == [10, 100, 9]  # by the serialization ("10" < "100" < "9"), not by value


def test_an_enum_is_its_value_and_a_time_is_its_iso_string() -> None:
    assert canonical(Colour.RED) == "red"
    assert canonical(datetime(2026, 12, 3, 9, 30, tzinfo=UTC)) == "2026-12-03T09:30:00+00:00"
    assert canonical(datetime(2026, 12, 3, 9, 30, tzinfo=timezone(timedelta(hours=-8)))) == "2026-12-03T09:30:00-08:00"


def test_booleans_integers_floats_and_none_are_kept_apart() -> None:
    assert canonical_json([True, 1, 1.5, None, False, 0]) == "[true,1,1.5,null,false,0]"
    assert content_hash(True) != content_hash(1)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_number_that_is_not_finite_is_refused(bad: float) -> None:
    with pytest.raises(ValueError):
        canonical(bad)
    with pytest.raises(ValueError):
        canonical_json({"x": [bad]})


def test_a_mapping_key_that_is_not_text_and_a_type_that_cannot_be_hashed_are_refused() -> None:
    with pytest.raises(TypeError):
        canonical({1: "x"})
    with pytest.raises(TypeError):
        canonical(object())
    with pytest.raises(TypeError):
        canonical(Inner)  # a class is not a value
    with pytest.raises(TypeError):
        canonical(b"bytes")


def test_the_text_hash_is_the_bare_lower_case_sha256_of_the_utf8_bytes() -> None:
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_hex("café") == hashlib.sha256("café".encode()).hexdigest()
    assert sha256_hex("") == hashlib.sha256(b"").hexdigest()


def test_the_text_hash_is_total_a_lone_surrogate_is_hashed_as_it_stands() -> None:
    digest = sha256_hex("a\ud800b")
    assert len(digest) == 64 and digest == sha256_hex("a\ud800b") and digest != sha256_hex("ab")


def test_the_text_hash_does_not_normalize_but_the_content_hash_does() -> None:
    composed, decomposed = "café", unicodedata.normalize("NFD", "café")
    assert sha256_hex(composed) != sha256_hex(decomposed)  # `005-safety` hashes the bytes of the text as said
    assert content_hash(composed) == content_hash(decomposed)


def test_a_content_hash_is_sha256_prefixed_and_the_hash_of_the_canonical_json() -> None:
    value = {"b": [1, 2], "a": "x"}
    assert content_hash(value) == HASH_PREFIX + sha256_hex('{"a":"x","b":[1,2]}')
    assert is_hash(content_hash(value))


def test_the_same_content_gives_the_same_hash_whatever_order_it_was_built_in() -> None:
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})
    assert content_hash(Inner("l", frozenset({"a", "b"}))) == content_hash(Inner("l", frozenset({"b", "a"})))


def test_a_change_to_any_field_gives_another_hash() -> None:
    base = Outer("x", Inner("l", frozenset({"a"})), (1, 2))
    others = [Outer("y", base.inner, base.steps), Outer("x", Inner("m", base.inner.tags), base.steps),
              Outer("x", Inner("l", frozenset({"a", "b"})), base.steps), Outer("x", base.inner, (2, 1)), Outer("x", base.inner, (1,))]
    assert len({content_hash(base), *(content_hash(other) for other in others)}) == len(others) + 1


@pytest.mark.parametrize(("value", "expected"), [
    ("sha256:" + "0" * 64, True), ("sha256:" + "f" * 64, True), ("sha256:" + "0123456789abcdef" * 4, True),
    ("sha256:" + "0" * 63, False), ("sha256:" + "0" * 65, False), ("sha256:" + "G" * 64, False), ("sha256:" + "A" * 64, False),
    ("sha1:" + "0" * 64, False), ("0" * 64, False), ("", False), (None, False), (7, False), ("sha256:" + "0" * 64 + "\n", False),
])
def test_what_is_a_hash(value: object, expected: bool) -> None:
    assert is_hash(value) is expected
