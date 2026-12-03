"""Pinned forms (specs/007-evaluation EVL-P2): the key of a recording and the limits of the canonical form must not drift silently."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.evaluation.application.ports import ModelRequest
from socratic_ai_tutor.evaluation.application.recordings import request_hash
from socratic_ai_tutor.evaluation.domain.canonical import canonical_json, is_json


def test_the_key_of_a_recording_is_pinned_so_that_recorded_replies_stay_reachable() -> None:
    assert request_hash(ModelRequest("route-a", "model-b", "sys", "usr", "schema-c", "high")) == "ad5351f84d66f1945f9335c074b09cfa7161a78751f8c78f1b65fb5b1c92d598"


def test_every_field_of_a_request_changes_its_key() -> None:
    base = ["route-a", "model-b", "sys", "usr", "schema-c", "high"]
    keys = {request_hash(ModelRequest(*base))}
    for i in range(6):
        changed = [*base]
        changed[i] = "other"
        keys.add(request_hash(ModelRequest(*changed)))
    assert len(keys) == 7


def nested(depth: int) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


def test_the_nesting_limit_is_forty_for_lists_and_objects_from_depth_zero() -> None:
    assert is_json(nested(40)) and not is_json(nested(41))
    obj: object = 1
    for _ in range(40):
        obj = {"k": obj}
    assert is_json(obj) and not is_json({"k": obj})
    assert is_json(nested(40), 0) and not is_json(nested(40), 1)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
def test_a_number_that_is_not_finite_has_no_canonical_form(bad: float) -> None:
    with pytest.raises(ValueError):
        canonical_json(bad)
    with pytest.raises(ValueError):
        canonical_json([bad])
