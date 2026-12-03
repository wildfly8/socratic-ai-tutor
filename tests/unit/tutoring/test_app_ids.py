"""T045: deterministic command ids (TUT-D3, TUT-P2 S-P2.1): a function of the causing input only, stable across processes."""

from __future__ import annotations

import hashlib
import subprocess
import sys

import pytest

from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.tutoring.application import ids

SEP = "\x1f"


def digest(*fields: str) -> str:
    return hashlib.sha256(SEP.join(fields).encode("utf-8")).hexdigest()


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_id_is_the_sha256_of_the_fields_joined_by_the_separator() -> None:
    assert ids.command_id("s-1", "resp", "u-1") == digest("s-1", "resp", "u-1")


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_ids_of_every_kind_of_command_are_functions_of_their_inputs() -> None:
    assert ids.start_id("s-1") == digest("s-1", "start", "s-1")
    assert ids.response_id("s-1", "u-1") == digest("s-1", "resp", "u-1")
    assert ids.move_id("s-1", "c-1", 0) == digest("s-1", "move", "c-1", "0")
    assert ids.move_id("s-1", "c-1") == ids.move_id("s-1", "c-1", 0)
    assert ids.resume_id("s-1", "conn-1") == digest("s-1", "resume", "conn-1")
    assert ids.pause_id("s-1", "conn-1") == digest("s-1", "pause", "conn-1")
    assert ids.end_id("s-1", "GuardianStopped") == digest("s-1", "end", "GuardianStopped")
    assert ids.silence_utterance_id("p-7") == "silence-p-7"


@pytest.mark.invariant("TUT-P2", "unit")
def test_every_input_and_the_kind_changes_the_id_and_the_order_matters() -> None:
    base = ids.response_id("s-1", "u-1")
    assert len({base, ids.response_id("s-2", "u-1"), ids.response_id("s-1", "u-2"), ids.command_id("s-1", "move", "u-1"),
                ids.command_id("s-1", "u-1", "resp")}) == 5
    assert ids.move_id("s-1", "c-1", 0) != ids.move_id("s-1", "c-1", 1)
    assert ids.command_id("a", "b", "cd") != ids.command_id("a", "bc", "d")  # the separator keeps fields apart


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_id_is_valid_on_the_wire_and_in_storage() -> None:
    for made in (ids.start_id("s-1"), ids.response_id("s-1", "u-1"), ids.move_id("s-1", ids.start_id("s-1")), ids.resume_id("s", "c")):
        assert is_valid_id(made) and len(made) == 64


@pytest.mark.invariant("TUT-P2", "unit")
@pytest.mark.parametrize("fields", [("", "resp", "u"), ("s", "", "u"), ("s", "resp", ""), ("s\x1fx", "resp", "u"), ("s", "r" * 201, "u")])
def test_a_field_that_is_empty_too_long_or_holds_the_separator_is_refused(fields: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="^a command id is made of short non-empty texts$"):
        ids.command_id(*fields)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_field_of_two_hundred_characters_is_still_accepted() -> None:
    assert ids.command_id("s", "r" * 200, "u") == digest("s", "r" * 200, "u")


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_field_that_is_not_text_is_refused() -> None:
    with pytest.raises(ValueError, match="^a command id is made of short non-empty texts$"):
        ids.command_id("s", "resp", 7)  # type: ignore[arg-type]


@pytest.mark.invariant("TUT-P2", "unit")
@pytest.mark.parametrize("ordinal", [-1, True, 1.5, "0"])
def test_an_ordinal_is_a_whole_number_from_zero(ordinal: object) -> None:
    with pytest.raises(ValueError, match="^an ordinal is a whole number from 0$"):
        ids.move_id("s-1", "c-1", ordinal)  # type: ignore[arg-type]


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_ids_are_stable_across_processes() -> None:
    """No `hash()`, no ordering of a set: another process, another hash seed, the same id."""
    code = "from socratic_ai_tutor.tutoring.application import ids; print(ids.response_id('s-1', 'u-1'), ids.move_id('s-1', 'c-1'))"
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": "src", "PYTHONHASHSEED": "12345", "PATH": ""})
    assert ran.stdout.split() == [ids.response_id("s-1", "u-1"), ids.move_id("s-1", "c-1")]
